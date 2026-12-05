"""
Plan Service for TASK-306 & TASK-307:
- TASK-306: Final Plan Confirmation & Auto-Clone Snapshot (v1 -> v2 FINALIZED)
- TASK-307: Living Itinerary Dynamic Adaptation & On-Trip Auto-Clone (v2 -> v3 ONGOING)
Owner: Ta Quang Huy (Backend Core Dev & Two-Stage Consensus Architect).
"""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import PlanStatus, StopStatus
from app.models.event import Event
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.schemas.consensus import StopAdaptationRequest, StopAdaptationResponse


def _clone_stop_for_plan(
    old_stop: PlanStop,
    target_plan_id: str,
    *,
    stop_status: StopStatus,
    is_finalized_stop: bool,
    locked_at: Optional[datetime],
) -> PlanStop:
    """Deep-copy 1 bản ghi PlanStop sang plan_id mới (tạo dòng mới, không ghi đè stop cũ)."""
    return PlanStop(
        id=str(uuid.uuid4()),
        plan_id=target_plan_id,
        day_number=old_stop.day_number,
        stop_date=old_stop.stop_date,
        time_slot=old_stop.time_slot,
        order_index=old_stop.order_index,
        place_name=old_stop.place_name,
        place_ref_id=old_stop.place_ref_id,
        address=old_stop.address,
        lat=old_stop.lat,
        lng=old_stop.lng,
        category=old_stop.category,
        start_time=old_stop.start_time,
        end_time=old_stop.end_time,
        duration_minutes=old_stop.duration_minutes,
        estimated_cost=old_stop.estimated_cost,
        transport_mode=old_stop.transport_mode,
        transit_duration_minutes=old_stop.transit_duration_minutes,
        transit_distance_km=old_stop.transit_distance_km,
        transit_cost=old_stop.transit_cost,
        recommended_dishes=old_stop.recommended_dishes,
        stop_status=stop_status,
        is_initial_stop=False,
        is_finalized_stop=is_finalized_stop,
        locked_at=locked_at,
        up_votes=old_stop.up_votes or 0,
        down_votes=old_stop.down_votes or 0,
        candidate_options=old_stop.candidate_options,
        selected_candidate_id=old_stop.selected_candidate_id,
        backup_options=old_stop.backup_options,
        note=old_stop.note,
        metadata_=old_stop.metadata_,
    )


class PlanService:
    """Service layer for plan snapshotting, final lock, and on-trip adaptation."""

    @staticmethod
    async def final_lock_and_clone_snapshot(
        db: AsyncSession,
        event_id: str,
        plan_id: str,
        host_user_id: Optional[str] = None,
    ) -> Plan:
        """
        Đóng băng bản Plan v1 (VOTING) và deep-copy thành bản Plan v2 (FINALIZED) bất biến:
        - Đặt v1.is_active = False (giữ nguyên toàn bộ stop cũ làm lịch sử).
        - Tạo Plan v2 mới (version_number + 1, parent_plan_id = v1.id, status = FINALIZED).
        - INSERT mới toàn bộ các PlanStop hợp lệ sang v2 (is_finalized_stop = True, FINALIZED_LOCKED).
        - Đặt event.final_locked = True.
        """
        # 1. Kiểm tra Event tồn tại
        event_res = await db.execute(select(Event).where(Event.id == event_id))
        event = event_res.scalar_one_or_none()
        if not event:
            raise HTTPException(status_code=404, detail="Event room not found")

        # 2. Kiểm tra Plan v1 tồn tại và thuộc Event này (chống IDOR)
        plan_res = await db.execute(
            select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
        )
        v1 = plan_res.scalar_one_or_none()
        if not v1:
            raise HTTPException(status_code=404, detail="Plan not found for this event")

        # 3. State Guard: chỉ cho final-lock khi Event chưa khóa chốt và Plan đang ở VOTING
        if event.final_locked:
            raise HTTPException(
                status_code=400,
                detail="Cannot final-lock plan: event is already final-locked",
            )
        if v1.status != PlanStatus.VOTING:
            raise HTTPException(
                status_code=400,
                detail="Plan must be in VOTING status before final-lock",
            )

        # 4. Lấy các PlanStop hợp lệ của v1 (bỏ qua các stop đã bị loại REJECTED_IN_VOTE)
        stops_res = await db.execute(
            select(PlanStop)
            .where(
                PlanStop.plan_id == v1.id,
                PlanStop.stop_status != StopStatus.REJECTED_IN_VOTE,
            )
            .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
        )
        valid_stops = list(stops_res.scalars().all())

        # Tính tổng ngân sách dự kiến cho bản v2 từ các stop hợp lệ (nếu có)
        total_budget = Decimal("0")
        has_cost = False
        for s in valid_stops:
            if s.estimated_cost is not None:
                total_budget += Decimal(str(s.estimated_cost))
                has_cost = True
            if s.transit_cost is not None:
                total_budget += Decimal(str(s.transit_cost))
                has_cost = True
        final_budget = total_budget if has_cost else v1.total_budget

        now = datetime.now(timezone.utc)

        # 5. Đóng băng bản v1 (không sửa/xóa các stop cũ của v1)
        v1.is_active = False
        v1.locked_at = now

        # 6. Tạo bản Plan v2 mới (FINALIZED) trỏ parent_plan_id về v1
        v2_id = str(uuid.uuid4())
        v2 = Plan(
            id=v2_id,
            event_id=event_id,
            version_number=v1.version_number + 1,
            parent_plan_id=v1.id,
            title=v1.title,
            status=PlanStatus.FINALIZED,
            is_ai_generated=v1.is_ai_generated,
            is_active=True,
            total_budget=final_budget,
            created_by_id=host_user_id or v1.created_by_id,
            macro_roadmap=v1.macro_roadmap,
            change_summary="Finalized consensus snapshot",
            locked_at=now,
            created_at=now,
        )

        # 7. Deep-Copy: INSERT mới các PlanStop sang v2 (tuyệt đối không UPDATE plan_id của stop cũ)
        v2.stops = [
            _clone_stop_for_plan(
                old_stop,
                v2_id,
                stop_status=StopStatus.FINALIZED_LOCKED,
                is_finalized_stop=True,
                locked_at=now,
            )
            for old_stop in valid_stops
        ]
        event.final_locked = True

        db.add(v2)
        await db.commit()
        return v2

    @staticmethod
    async def adapt_stop_on_trip(
        db: AsyncSession,
        event_id: str,
        plan_id: str,
        stop_id: str,
        request: StopAdaptationRequest,
        actor_user_id: Optional[str] = None,
    ) -> StopAdaptationResponse:
        """
        Thích ứng lịch trình thực tế (TASK-307):
        - Nếu Plan đang ở FINALIZED (v2): đóng băng v2, tự động clone v2 -> v3 (ONGOING)
          để giữ nguyên bản v2 bất biến.
        - Nếu Plan đã ở ONGOING (v3): cập nhật trực tiếp trên v3.
        - Đánh dấu stop cũ SKIPPED_ON_TRIP + trỏ replaced_by_stop_id sang stop mới (ADAPTED_ON_TRIP).
        """
        # 1. Kiểm tra Event & Plan tồn tại (chống IDOR)
        event_res = await db.execute(select(Event).where(Event.id == event_id))
        if not event_res.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Event room not found")

        plan_res = await db.execute(
            select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
        )
        plan = plan_res.scalar_one_or_none()
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found for this event")

        # 2. State Guard: chỉ cho adapt khi Plan đã FINALIZED (v2) hoặc đang ONGOING (v3)
        if plan.status not in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
            raise HTTPException(
                status_code=400,
                detail="On-trip adaptation is only allowed on FINALIZED or ONGOING plans",
            )

        # 3. Kiểm tra PlanStop cần thay thế tồn tại trong Plan này
        stop_res = await db.execute(
            select(PlanStop).where(PlanStop.id == stop_id, PlanStop.plan_id == plan_id)
        )
        source_stop = stop_res.scalar_one_or_none()
        if not source_stop:
            raise HTTPException(status_code=404, detail="PlanStop not found in this plan")

        now = datetime.now(timezone.utc)
        # ID của Plan v3 vừa được clone ra (giữ None nếu đang sửa trực tiếp trên v3 ONGOING)
        cloned_plan_id: Optional[str] = None
        # ID của bản Plan sẽ nhận điểm dừng mới (mặc định là plan hiện tại; đổi sang v3 nếu vừa clone)
        target_plan_id = plan.id
        # Đối tượng PlanStop sẽ bị đánh dấu SKIPPED_ON_TRIP (mặc định là source_stop; đổi sang bản sao trên v3 nếu vừa clone)
        target_old_stop = source_stop

        # 4. Nếu Plan đang ở FINALIZED (v2) -> Deep-copy v2 thành v3 (ONGOING) trước khi sửa
        if plan.status == PlanStatus.FINALIZED:
            plan.is_active = False

            v3_id = str(uuid.uuid4())
            v3 = Plan(
                id=v3_id,
                event_id=event_id,
                version_number=plan.version_number + 1,
                parent_plan_id=plan.id,
                title=plan.title,
                status=PlanStatus.ONGOING,
                is_ai_generated=plan.is_ai_generated,
                is_active=True,
                total_budget=plan.total_budget,
                created_by_id=actor_user_id or plan.created_by_id,
                macro_roadmap=plan.macro_roadmap,
                change_summary=request.change_reason,
                locked_at=now,
                created_at=now,
            )

            # Lấy toàn bộ điểm dừng của bản chốt v2 theo thứ tự ngày & thứ tự điểm dừng
            v2_stops_res = await db.execute(
                select(PlanStop)
                .where(PlanStop.plan_id == plan.id)
                .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
            )
            v2_stops = list(v2_stops_res.scalars().all())

            # Deep-copy từng stop của v2 sang v3 (tạo dòng mới hoàn toàn để giữ v2 bất biến)
            cloned_stops: List[PlanStop] = []
            target_old_stop = None
            for old_s in v2_stops:
                cloned_s = _clone_stop_for_plan(
                    old_s,
                    v3_id,
                    stop_status=StopStatus.ONGOING_ACTIVE,
                    is_finalized_stop=False,
                    locked_at=old_s.locked_at,
                )
                cloned_stops.append(cloned_s)
                # Bắt đúng bản sao trên v3 tương ứng với stop_id cần đổi (tránh sửa nhầm stop gốc trên v2)
                if old_s.id == stop_id:
                    target_old_stop = cloned_s

            # Gắn danh sách stop mới vào v3 và chuyển mục tiêu ghi nhận thay đổi sang v3
            v3.stops = cloned_stops
            db.add(v3)
            cloned_plan_id = v3_id
            target_plan_id = v3_id

        # 5. Tạo PlanStop mới (ADAPTED_ON_TRIP) và đánh dấu stop cũ SKIPPED_ON_TRIP trên v3
        new_stop_id = str(uuid.uuid4())
        new_stop = PlanStop(
            id=new_stop_id,
            plan_id=target_plan_id,
            day_number=target_old_stop.day_number,
            stop_date=target_old_stop.stop_date,
            time_slot=target_old_stop.time_slot,
            order_index=target_old_stop.order_index,
            place_name=request.new_place_name,
            place_ref_id=request.new_place_ref_id,
            category=target_old_stop.category,
            estimated_cost=target_old_stop.estimated_cost,
            stop_status=StopStatus.ADAPTED_ON_TRIP,
            is_initial_stop=False,
            is_finalized_stop=False,
            change_reason=request.change_reason,
        )

        target_old_stop.stop_status = StopStatus.SKIPPED_ON_TRIP
        target_old_stop.replaced_by_stop_id = new_stop_id
        target_old_stop.change_reason = request.change_reason

        db.add(new_stop)
        await db.commit()

        return StopAdaptationResponse(
            previous_stop_id=target_old_stop.id,
            new_stop_id=new_stop_id,
            new_place_name=request.new_place_name,
            new_place_ref_id=request.new_place_ref_id,
            stop_status=StopStatus.ADAPTED_ON_TRIP,
            replaced_by_stop_id=new_stop_id,
            change_reason=request.change_reason,
            cloned_plan_id=cloned_plan_id,
            updated_at=now,
        )
