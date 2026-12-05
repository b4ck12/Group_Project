"""
Plan Service for TASK-306: Final Plan Confirmation & Auto-Clone Snapshot (Consensus Checkpoint 2).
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


class PlanService:
    """Service layer for plan snapshotting, final lock, and versioned cloning."""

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
        cloned_stops: List[PlanStop] = []
        for old_stop in valid_stops:
            cloned_stop = PlanStop(
                id=str(uuid.uuid4()),
                plan_id=v2_id,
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
                stop_status=StopStatus.FINALIZED_LOCKED,
                is_initial_stop=False,
                is_finalized_stop=True,
                locked_at=now,
                up_votes=old_stop.up_votes or 0,
                down_votes=old_stop.down_votes or 0,
                candidate_options=old_stop.candidate_options,
                selected_candidate_id=old_stop.selected_candidate_id,
                backup_options=old_stop.backup_options,
                note=old_stop.note,
                metadata_=old_stop.metadata_,
            )
            cloned_stops.append(cloned_stop)

        v2.stops = cloned_stops
        event.final_locked = True

        db.add(v2)
        await db.commit()
        return v2
