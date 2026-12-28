"""
Plan Service for TASK-306 & TASK-307:
- TASK-306: Final Plan Confirmation & Auto-Clone Snapshot (v1 -> v2 FINALIZED)
- TASK-307: Living Itinerary Dynamic Adaptation & On-Trip Auto-Clone (v2 -> v3 ONGOING)
Owner: Ta Quang Huy (Backend Core Dev & Two-Stage Consensus Architect).
"""

import asyncio
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, List, Optional

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import PlanStatus, StopCategory, StopStatus
from app.models.event import Event
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.schemas.consensus import StopAdaptationRequest, StopAdaptationResponse
from app.schemas.plan import (
    PlanCloneRequest,
    PlanCreate,
    PlanStatusTransitionRequest,
    RecommendedDishItem,
    StopDishesResponse,
)

ALLOWED_STATUS_TRANSITIONS: dict[PlanStatus, set[PlanStatus]] = {
    PlanStatus.INITIAL: {PlanStatus.VOTING, PlanStatus.ARCHIVED},
    PlanStatus.DRAFT: {PlanStatus.INITIAL, PlanStatus.VOTING, PlanStatus.ARCHIVED},
    PlanStatus.VOTING: {PlanStatus.FINALIZED, PlanStatus.ARCHIVED},
    PlanStatus.FINALIZED: {PlanStatus.ONGOING, PlanStatus.COMPLETED, PlanStatus.ARCHIVED},
    PlanStatus.ONGOING: {PlanStatus.COMPLETED, PlanStatus.ARCHIVED},
    PlanStatus.COMPLETED: {PlanStatus.ARCHIVED},
    PlanStatus.ARCHIVED: set(),
    PlanStatus.CONFIRMED: {PlanStatus.ONGOING, PlanStatus.COMPLETED, PlanStatus.ARCHIVED},
}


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
        places_svc: Optional[Any] = None,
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
        event = event_res.scalar_one_or_none()
        if not event:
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
        existing_backups = list(target_old_stop.backup_options or [])
        remaining_backups = [
            b
            for b in existing_backups
            if not (
                isinstance(b, dict)
                and (
                    b.get("place_ref_id") == request.new_place_ref_id
                    or b.get("place_name") == request.new_place_name
                )
            )
        ]

        # Resolve true coordinates & address for the replacement venue so map pins & Google Maps links update
        def _clean_addr(val: Optional[str]) -> Optional[str]:
            if not isinstance(val, str):
                return None
            cleaned = val.strip()
            if not cleaned or cleaned.lower().startswith("cách điểm gốc"):
                return None
            return cleaned

        def _valid_coord(lat_v: Any, lng_v: Any) -> bool:
            try:
                lf, gf = float(lat_v), float(lng_v)
            except (TypeError, ValueError):
                return False
            return abs(lf) <= 90.0 and abs(gf) <= 180.0 and not (lf == 0.0 and gf == 0.0)

        same_venue = (
            (request.new_place_name or "").strip().lower()
            == (target_old_stop.place_name or "").strip().lower()
        )
        resolved_address = _clean_addr(request.address)
        resolved_lat = request.lat if _valid_coord(request.lat, request.lng) else None
        resolved_lng = request.lng if _valid_coord(request.lat, request.lng) else None

        # Discard stale coordinates if caller accidentally passed the old venue's exact coordinates for a different venue
        if (
            not same_venue
            and resolved_lat is not None
            and resolved_lng is not None
            and target_old_stop.lat is not None
            and target_old_stop.lng is not None
            and abs(float(resolved_lat) - float(target_old_stop.lat)) < 1e-6
            and abs(float(resolved_lng) - float(target_old_stop.lng)) < 1e-6
        ):
            resolved_lat = None
            resolved_lng = None

        # Match against stored backup_options & candidate_options first
        req_ref = (request.new_place_ref_id or "").strip()
        req_name_low = (request.new_place_name or "").strip().lower()
        for pool in (existing_backups, list(target_old_stop.candidate_options or [])):
            if resolved_address and resolved_lat is not None and resolved_lng is not None:
                break
            for item in pool:
                if not isinstance(item, dict):
                    continue
                item_ref = str(item.get("place_ref_id") or "").strip()
                item_name = str(item.get("place_name") or "").strip().lower()
                if (req_ref and item_ref == req_ref) or (req_name_low and item_name == req_name_low):
                    if not resolved_address:
                        resolved_address = _clean_addr(item.get("address"))
                    if (resolved_lat is None or resolved_lng is None) and _valid_coord(
                        item.get("lat"), item.get("lng")
                    ):
                        resolved_lat = float(item["lat"])
                        resolved_lng = float(item["lng"])
                    break

        # Best-effort Places lookup (supports both official Google Places API key AND keyless GGMapsWebAdapter)
        def _is_places_provider_ready(svc: Any) -> bool:
            if svc is None:
                return False
            # Never make live network calls during unit tests unless a mock/fake service is explicitly injected
            if os.getenv("PYTEST_CURRENT_TEST") and type(svc).__name__ == "GooglePlacesService":
                return False
            raw_key = getattr(svc, "api_key", None)
            has_key = isinstance(raw_key, str) and bool(raw_key.strip()) and not raw_key.strip().lower().startswith(
                ("your_", "your-", "<", "replace_", "changeme", "placeholder")
            )
            return bool(
                has_key
                or getattr(svc, "use_web_client", False)
                or getattr(svc, "web_fallback_enabled", False)
            )

        resolved_place_ref_id = request.new_place_ref_id
        if _is_places_provider_ready(places_svc) and (
            resolved_lat is None or resolved_lng is None or not resolved_address
        ):
            looks_like_place_id = bool(
                req_ref
                and not req_ref.startswith("user_")
                and req_ref.lower() != req_name_low
                and (" " not in req_ref)
            )
            if looks_like_place_id and hasattr(places_svc, "get_place_details"):
                try:
                    details = await asyncio.wait_for(
                        places_svc.get_place_details(req_ref), timeout=10.0
                    )
                    if details is not None:
                        if not resolved_address:
                            resolved_address = _clean_addr(getattr(details, "address", None))
                        if (resolved_lat is None or resolved_lng is None) and _valid_coord(
                            getattr(details, "lat", None), getattr(details, "lng", None)
                        ):
                            resolved_lat = float(details.lat)
                            resolved_lng = float(details.lng)
                except Exception:
                    pass

            if (resolved_lat is None or resolved_lng is None or not resolved_address) and hasattr(
                places_svc, "search_places"
            ):
                dest_hint = (event.destination or event.location or "").strip()
                search_kw = (
                    f"{request.new_place_name} {dest_hint}".strip()
                    if dest_hint and dest_hint.lower() not in req_name_low
                    else request.new_place_name.strip()
                )
                search_attempts = [
                    {
                        "keyword": search_kw,
                        "lat": float(target_old_stop.lat) if target_old_stop.lat is not None else None,
                        "lng": float(target_old_stop.lng) if target_old_stop.lng is not None else None,
                        "radius": 20000,
                    },
                    {"keyword": search_kw},
                ]
                for kwargs in search_attempts:
                    try:
                        search_res = await asyncio.wait_for(
                            places_svc.search_places(**kwargs), timeout=10.0
                        )
                        results_list = list(getattr(search_res, "results", None) or [])
                        # Prefer first result with valid coordinates
                        best_poi = next(
                            (
                                p
                                for p in results_list
                                if _valid_coord(getattr(p, "lat", None), getattr(p, "lng", None))
                            ),
                            results_list[0] if results_list else None,
                        )
                        if best_poi is not None:
                            if not resolved_address:
                                resolved_address = _clean_addr(getattr(best_poi, "address", None))
                            if (resolved_lat is None or resolved_lng is None) and _valid_coord(
                                getattr(best_poi, "lat", None), getattr(best_poi, "lng", None)
                            ):
                                resolved_lat = float(best_poi.lat)
                                resolved_lng = float(best_poi.lng)
                            best_pid = getattr(best_poi, "place_id", None)
                            if (not looks_like_place_id) and isinstance(best_pid, str) and best_pid.strip():
                                resolved_place_ref_id = best_pid.strip()
                            if resolved_lat is not None and resolved_lng is not None:
                                break
                    except Exception:
                        continue

        if same_venue:
            if not resolved_address:
                resolved_address = target_old_stop.address
            if resolved_lat is None:
                resolved_lat = target_old_stop.lat
            if resolved_lng is None:
                resolved_lng = target_old_stop.lng

        new_stop = PlanStop(
            id=new_stop_id,
            plan_id=target_plan_id,
            day_number=target_old_stop.day_number,
            stop_date=target_old_stop.stop_date,
            time_slot=target_old_stop.time_slot,
            order_index=target_old_stop.order_index,
            place_name=request.new_place_name,
            place_ref_id=resolved_place_ref_id,
            address=resolved_address,
            lat=resolved_lat,
            lng=resolved_lng,
            category=request.category or target_old_stop.category,
            start_time=target_old_stop.start_time,
            end_time=target_old_stop.end_time,
            duration_minutes=target_old_stop.duration_minutes,
            estimated_cost=(
                request.estimated_cost
                if request.estimated_cost is not None
                else target_old_stop.estimated_cost
            ),
            transport_mode=target_old_stop.transport_mode,
            transit_duration_minutes=target_old_stop.transit_duration_minutes,
            transit_distance_km=target_old_stop.transit_distance_km,
            transit_cost=target_old_stop.transit_cost,
            note=request.note or target_old_stop.note,
            backup_options=remaining_backups,
            stop_status=StopStatus.ADAPTED_ON_TRIP,
            is_initial_stop=False,
            is_finalized_stop=False,
            change_reason=request.change_reason,
        )

        # Issue 52: INSERT new_stop (and newly cloned v3) and flush FIRST before updating
        # self-referential FK target_old_stop.replaced_by_stop_id on PostgreSQL.
        db.add(new_stop)
        await db.flush()

        target_old_stop.stop_status = StopStatus.SKIPPED_ON_TRIP
        target_old_stop.replaced_by_stop_id = new_stop_id
        target_old_stop.change_reason = request.change_reason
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

    @staticmethod
    async def create_plan_version(
        db: AsyncSession,
        event_id: str,
        plan_in: PlanCreate,
        created_by_id: Optional[str] = None,
    ) -> Plan:
        """Create a new INITIAL plan version for an event room."""
        event_res = await db.execute(select(Event).where(Event.id == event_id))
        if not event_res.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Event room not found")

        max_res = await db.execute(
            select(func.max(Plan.version_number)).where(Plan.event_id == event_id)
        )
        current_max = int(max_res.scalar_one_or_none() or 0)
        next_version = (current_max + 1) if current_max > 0 else max(1, plan_in.version_number)

        if plan_in.is_active:
            await db.execute(
                update(Plan)
                .where(Plan.event_id == event_id, Plan.is_active.is_(True))
                .values(is_active=False)
            )

        now = datetime.now(timezone.utc)
        new_plan = Plan(
            id=str(uuid.uuid4()),
            event_id=event_id,
            version_number=next_version,
            parent_plan_id=plan_in.parent_plan_id,
            title=plan_in.title,
            status=PlanStatus.INITIAL,
            is_ai_generated=plan_in.is_ai_generated,
            is_active=plan_in.is_active,
            total_budget=(
                float(plan_in.total_budget) if plan_in.total_budget is not None else None
            ),
            created_by_id=created_by_id,
            change_summary=plan_in.change_summary,
            created_at=now,
        )
        new_plan.stops = []
        db.add(new_plan)
        await db.commit()
        return new_plan

    @staticmethod
    async def clone_plan_version(
        db: AsyncSession,
        event_id: str,
        plan_id: str,
        request: PlanCloneRequest,
        actor_user_id: Optional[str] = None,
    ) -> Plan:
        """Non-destructively deep-copy an existing plan version and its active stops."""
        event_res = await db.execute(select(Event).where(Event.id == event_id))
        if not event_res.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Event room not found")

        plan_res = await db.execute(
            select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
        )
        source = plan_res.scalar_one_or_none()
        if not source:
            raise HTTPException(status_code=404, detail="Plan not found for this event")

        max_res = await db.execute(
            select(func.max(Plan.version_number)).where(Plan.event_id == event_id)
        )
        next_version = int(max_res.scalar_one_or_none() or source.version_number) + 1

        stops_res = await db.execute(
            select(PlanStop)
            .where(
                PlanStop.plan_id == source.id,
                PlanStop.stop_status != StopStatus.REJECTED_IN_VOTE,
            )
            .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
        )
        source_stops = list(stops_res.scalars().all())

        now = datetime.now(timezone.utc)
        source.is_active = False

        cloned_id = str(uuid.uuid4())
        target_status = request.target_status
        locked_at = (
            now if target_status in (PlanStatus.VOTING, PlanStatus.FINALIZED) else None
        )
        cloned = Plan(
            id=cloned_id,
            event_id=event_id,
            version_number=next_version,
            parent_plan_id=source.id,
            title=request.title or source.title,
            status=target_status,
            is_ai_generated=source.is_ai_generated,
            is_active=True,
            total_budget=source.total_budget,
            created_by_id=actor_user_id or source.created_by_id,
            macro_roadmap=source.macro_roadmap,
            change_summary=request.change_summary,
            locked_at=locked_at,
            created_at=now,
        )

        target_stop_status = (
            StopStatus.FINALIZED_LOCKED
            if target_status == PlanStatus.FINALIZED
            else StopStatus.ONGOING_ACTIVE
            if target_status == PlanStatus.ONGOING
            else StopStatus.VOTING_OPEN
            if target_status == PlanStatus.VOTING
            else StopStatus.INITIAL_PROPOSED
        )
        cloned.stops = [
            _clone_stop_for_plan(
                old_stop,
                cloned_id,
                stop_status=target_stop_status,
                is_finalized_stop=(target_status == PlanStatus.FINALIZED),
                locked_at=locked_at or old_stop.locked_at,
            )
            for old_stop in source_stops
        ]
        db.add(cloned)
        await db.commit()
        return cloned

    @staticmethod
    async def transition_plan_status(
        db: AsyncSession,
        event_id: str,
        plan_id: str,
        transition: PlanStatusTransitionRequest,
    ) -> Plan:
        """Transition a plan's lifecycle status according to `ALLOWED_STATUS_TRANSITIONS`."""
        event_res = await db.execute(select(Event).where(Event.id == event_id))
        if not event_res.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Event room not found")

        plan_res = await db.execute(
            select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
        )
        plan = plan_res.scalar_one_or_none()
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found for this event")

        if plan.status != transition.status:
            allowed = ALLOWED_STATUS_TRANSITIONS.get(plan.status, set())
            if transition.status not in allowed:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Invalid plan status transition: "
                        f"{plan.status.value} -> {transition.status.value}"
                    ),
                )
            plan.status = transition.status
            if transition.status in (PlanStatus.VOTING, PlanStatus.FINALIZED):
                plan.locked_at = datetime.now(timezone.utc)

        if transition.change_summary is not None:
            plan.change_summary = transition.change_summary[:500]

        await db.commit()

        stops_res = await db.execute(
            select(PlanStop)
            .where(PlanStop.plan_id == plan.id)
            .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
        )
        plan.stops = list(stops_res.scalars().all())
        return plan

    @staticmethod
    def evaluate_stop_dishes(
        stop: PlanStop,
        dietary_notes: List[str],
    ) -> StopDishesResponse:
        """Return in-venue recommended dishes annotated with group dietary compatibility."""
        dishes: List[RecommendedDishItem] = []
        raw_dishes = stop.recommended_dishes or []
        for entry in raw_dishes:
            if isinstance(entry, RecommendedDishItem):
                dishes.append(entry.model_copy())
            elif isinstance(entry, dict):
                try:
                    dishes.append(RecommendedDishItem.model_validate(entry))
                except Exception:
                    continue

        if not dishes and stop.category in (StopCategory.RESTAURANT, StopCategory.CAFE):
            if stop.category == StopCategory.CAFE:
                dishes = [
                    RecommendedDishItem(
                        dish_name="Cà phê sữa đá",
                        estimated_price=Decimal("35000"),
                        tags=["Đặc sản", "Không cay"],
                        dietary_match=True,
                    ),
                    RecommendedDishItem(
                        dish_name="Trà đào cam sả",
                        estimated_price=Decimal("45000"),
                        tags=["Ăn chay được", "Không cay"],
                        dietary_match=True,
                    ),
                ]
            else:
                dishes = [
                    RecommendedDishItem(
                        dish_name="Món đặc sản bản địa",
                        estimated_price=Decimal("85000"),
                        tags=["Đặc sản"],
                        dietary_match=True,
                    ),
                    RecommendedDishItem(
                        dish_name="Lẩu / cuốn rau củ chay",
                        estimated_price=Decimal("120000"),
                        tags=["Ăn chay được", "Không cay"],
                        dietary_match=True,
                    ),
                ]

        normalized_notes = " ".join(note.lower() for note in dietary_notes)
        wants_veg = any(k in normalized_notes for k in ("chay", "vegetarian", "vegan"))
        no_seafood = any(
            k in normalized_notes
            for k in ("dị ứng hải sản", "allergic seafood", "seafood allergy", "no seafood")
        )
        no_spicy = any(k in normalized_notes for k in ("không cay", "kiêng cay", "no spicy"))

        evaluated: List[RecommendedDishItem] = []
        for dish in dishes:
            haystack = f"{dish.dish_name} {' '.join(dish.tags)}".lower()
            is_match = dish.dietary_match
            if wants_veg and not any(k in haystack for k in ("chay", "vegetarian", "vegan")):
                is_match = False
            if no_seafood and any(
                k in haystack for k in ("hải sản", "tôm", "cua", "mực", "nghêu", "seafood")
            ):
                is_match = False
            if no_spicy and "cay" in haystack and "không cay" not in haystack:
                is_match = False
            evaluated.append(dish.model_copy(update={"dietary_match": is_match}))

        return StopDishesResponse(
            stop_id=stop.id,
            place_name=stop.place_name,
            recommended_dishes=evaluated,
            dietary_notes_applied=dietary_notes,
        )
