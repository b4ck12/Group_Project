"""
Vote Service for TASK-304 & TASK-305:
- TASK-304: Candidate Stop Voting (free voting/like, atomic upsert, non-locking)
- TASK-305: Host-driven Stop Lock & Progressive Unlock + Quick Auto-Lock All Stops
Owner: Ta Quang Huy (Backend Core Dev & Two-Stage Consensus Architect).
"""

import asyncio
import logging
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_agents.grounding.map_verifier import haversine_km
from app.ai_agents.persistence import (
    _reindex_day_stops_chronologically,
    backfill_stop_backup_options_on_lock,
    get_overview_role,
    is_fixed_anchor_stop,
    is_fixed_checkout_stop,
    is_luggage_drop_stop,
)
from app.models.enums import EventRole, PlanStatus, StopCategory, StopStatus, TimeSlot, TransportMode
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.models.user import User
from app.models.vote import PlanVote
from app.schemas.consensus import (
    AutoLockPlanStopsResponse,
    CandidateVoteSummary,
    StopVoteRequest,
    StopVoteResponse,
)
from app.services.flight_service import _VN_AIRPORT_COORDS, resolve_airport_iata
from app.services.routing_and_reviews_service import GeoMasterService

logger = logging.getLogger(__name__)

QUORUM_THRESHOLD = 0.60
_VN_TZ = timezone(timedelta(hours=7))


async def _estimate_arrival_to_hotel_transfer_minutes(
    locked_arrival: PlanStop,
    locked_hotel: PlanStop,
    *,
    geo_service: Optional[GeoMasterService] = None,
) -> int:
    """Estimate realistic transfer minutes from Day 1 arrival point/airport to hotel (Issue 109).

    Uses live GeoMasterService road routing with tight fail-open Haversine fallback (bounded 15..180 min),
    plus a 25-minute deplaning & baggage-claim buffer for FLIGHT arrivals.
    """
    is_flight = locked_arrival.transport_mode == TransportMode.FLIGHT or get_overview_role(
        locked_arrival.metadata_
    ) == "outbound_flight"
    deplane_buffer = 25 if is_flight else 0

    h_lat = float(locked_hotel.lat) if locked_hotel.lat is not None else 0.0
    h_lng = float(locked_hotel.lng) if locked_hotel.lng is not None else 0.0
    has_hotel_coords = (h_lat != 0.0 or h_lng != 0.0)

    arr_coords: Optional[tuple[float, float]] = None
    if is_flight:
        arr_meta = locked_arrival.metadata_ if isinstance(locked_arrival.metadata_, dict) else {}
        dest_iata = str(arr_meta.get("destination_iata") or "").strip().upper()
        if not dest_iata and locked_arrival.address and "→" in locked_arrival.address:
            dest_part = locked_arrival.address.split("→", 1)[1].strip()
            dest_iata = resolve_airport_iata(dest_part, allow_nearest_hub=True) or ""
        if dest_iata and dest_iata in _VN_AIRPORT_COORDS:
            arr_coords = _VN_AIRPORT_COORDS[dest_iata]
    if arr_coords is None:
        a_lat = float(locked_arrival.lat) if locked_arrival.lat is not None else 0.0
        a_lng = float(locked_arrival.lng) if locked_arrival.lng is not None else 0.0
        if a_lat != 0.0 or a_lng != 0.0:
            arr_coords = (a_lat, a_lng)

    if not has_hotel_coords or arr_coords is None:
        return 30 + deplane_buffer if is_flight else 30

    straight_km = haversine_km(arr_coords[0], arr_coords[1], h_lat, h_lng)
    # If arrival coords already coincide with destination/hotel area (< 0.5 km), keep a crisp local transfer
    if straight_km < 0.5:
        return 15 + deplane_buffer

    road_minutes: Optional[int] = None
    try:
        geo = geo_service or GeoMasterService()
        route_resp = await asyncio.wait_for(
            geo.compute_route(
                f"{arr_coords[0]},{arr_coords[1]}",
                f"{h_lat},{h_lng}",
                mode="driving",
                near_lat=arr_coords[0],
                near_lng=arr_coords[1],
            ),
            timeout=2.5,
        )
        if route_resp.duration_minutes is not None and route_resp.duration_minutes > 0:
            road_minutes = int(round(float(route_resp.duration_minutes)))
    except Exception as exc:
        logger.debug("Arrival-to-hotel route lookup fell back to Haversine: %s", exc)

    if road_minutes is None:
        # Mode-aware Haversine road estimate (~32 km/h urban <= 25km, ~48 km/h highway > 25km, 1.3x road factor)
        road_km = straight_km * 1.3
        speed_kmh = 48.0 if straight_km > 25.0 else 32.0
        road_minutes = int(round((road_km / speed_kmh) * 60.0))

    clamped_road = max(15, min(180, road_minutes))
    return clamped_road + deplane_buffer


def _parse_candidate_datetime(raw: Any) -> Optional[datetime]:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=_VN_TZ)
    if isinstance(raw, str) and raw.strip():
        try:
            dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=_VN_TZ)
        except ValueError:
            return None
    return None


def _sync_candidate_to_stop(stop: PlanStop, winning_opt: Optional[Dict[str, Any]]) -> None:
    """Đồng bộ thông tin địa điểm được chọn (tên, Place ID, tọa độ, chi phí, khung giờ, ghi chú, slot_title) lên PlanStop (Issues 94, 97)."""
    if not winning_opt:
        return
    stop.place_name = winning_opt.get("place_name", stop.place_name)
    if winning_opt.get("place_ref_id") is not None:
        stop.place_ref_id = winning_opt["place_ref_id"]
    if winning_opt.get("address") is not None:
        stop.address = winning_opt["address"]
    if winning_opt.get("lat") is not None:
        stop.lat = winning_opt["lat"]
    if winning_opt.get("lng") is not None:
        stop.lng = winning_opt["lng"]
    if winning_opt.get("estimated_cost") is not None:
        stop.estimated_cost = winning_opt["estimated_cost"]
    parsed_start = _parse_candidate_datetime(winning_opt.get("start_time"))
    parsed_end = _parse_candidate_datetime(winning_opt.get("end_time"))
    if parsed_start is not None:
        stop.start_time = parsed_start
        vn_hour = parsed_start.astimezone(_VN_TZ).hour
        if vn_hour < 12:
            stop.time_slot = TimeSlot.MORNING
        elif vn_hour < 18:
            stop.time_slot = TimeSlot.AFTERNOON
        else:
            stop.time_slot = TimeSlot.EVENING
    if parsed_end is not None:
        stop.end_time = parsed_end
    raw_dur = winning_opt.get("duration_minutes")
    if isinstance(raw_dur, (int, float)) and int(raw_dur) > 0:
        stop.duration_minutes = int(raw_dur)
    elif parsed_start is not None and parsed_end is not None and parsed_end > parsed_start:
        stop.duration_minutes = max(1, int(round((parsed_end - parsed_start).total_seconds() / 60)))

    # Issue 97: Sync winning candidate description -> stop.note and strip pre-vote "Chọn " from slot_title
    win_desc = winning_opt.get("description")
    if isinstance(win_desc, str) and win_desc.strip():
        existing_note = (stop.note or "").strip()
        is_voting_prompt_note = (
            not existing_note
            or existing_note.lower().startswith("chọn ")
            or "bình chọn" in existing_note.lower()
        )
        if stop.category in (StopCategory.TRANSPORT, StopCategory.HOTEL) or is_voting_prompt_note:
            stop.note = win_desc.strip()[:500]

    raw_meta = stop.metadata_ if isinstance(stop.metadata_, dict) else {}
    raw_slot_title = raw_meta.get("slot_title")
    if isinstance(raw_slot_title, str) and raw_slot_title.strip().lower().startswith("chọn "):
        next_meta = dict(raw_meta)
        stripped = raw_slot_title.strip()[5:].strip()
        lowered_stripped = stripped.lower()
        if stop.category == StopCategory.HOTEL and any(
            tok in lowered_stripped for tok in ("chỗ lưu trú", "khách sạn", "nơi ở", "lưu trú")
        ):
            next_meta["slot_title"] = "Nhận phòng & nghỉ ngơi"
        elif stripped:
            next_meta["slot_title"] = stripped[0].upper() + stripped[1:]
        stop.metadata_ = next_meta


def _parse_hhmm_parts(raw: Any, default_h: int = 12, default_m: int = 0) -> tuple[int, int]:
    if isinstance(raw, str):
        parts = raw.strip().split(":")
        if len(parts) == 2:
            try:
                h = int(parts[0])
                m = int(parts[1][:2])
                if 0 <= h <= 23 and 0 <= m <= 59:
                    return h, m
            except ValueError:
                pass
    return default_h, default_m


_DEFAULT_HOTEL_FALLBACK_NOTE = (
    "Chỗ nghỉ chưa công bố giờ nhận/trả phòng trên OTA nên đang xếp tạm chuẩn 14:00 nhận phòng / "
    "12:00 trả phòng — xác nhận lại với lễ tân khi đặt nhé."
)


def _to_vn_dt_safe(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=_VN_TZ)
    return dt.astimezone(_VN_TZ)


async def _sync_overview_logistics_anchors(
    db: AsyncSession,
    *,
    event_id: str,
    plan: Plan,
    locked_stop: PlanStop,
    now: datetime,
) -> None:
    """Idempotently sync Day 1 check-in, early-arrival luggage drop, and Day N check-out regardless of lock order (Issues 95 & 100)."""
    if is_fixed_anchor_stop(locked_stop.metadata_):
        return
    if locked_stop.category not in (StopCategory.HOTEL, StopCategory.TRANSPORT):
        return

    try:
        # 1. If locking a hotel_booking / Day 1 HOTEL, promote winning candidate's OTA metadata onto stop.metadata_
        if locked_stop.category == StopCategory.HOTEL:
            raw_meta = dict(locked_stop.metadata_ or {}) if isinstance(locked_stop.metadata_, dict) else {}
            cand_meta_map = raw_meta.get("hotel_candidates_meta")
            win_meta: Optional[Dict[str, Any]] = None
            if isinstance(cand_meta_map, dict):
                sel_id = locked_stop.selected_candidate_id
                if sel_id and isinstance(cand_meta_map.get(sel_id), dict):
                    win_meta = cand_meta_map[sel_id]
                elif locked_stop.place_ref_id and isinstance(cand_meta_map.get(locked_stop.place_ref_id), dict):
                    win_meta = cand_meta_map[locked_stop.place_ref_id]
            if isinstance(win_meta, dict):
                for m_key in (
                    "check_in_time",
                    "check_out_time",
                    "check_in_out_is_default",
                    "amenities",
                    "phone",
                    "booking_url",
                    "price_per_night",
                    "total_price",
                    "rooms_count",
                    "nights",
                    "provider",
                ):
                    if win_meta.get(m_key) is not None:
                        raw_meta[m_key] = win_meta[m_key]
            raw_meta["slot_title"] = "Nhận phòng & nghỉ ngơi"
            locked_stop.metadata_ = raw_meta

        # 2. Load Event + active stops for this plan to sync anchors order-independently
        ev_res = await db.execute(select(Event).where(Event.id == event_id))
        event = ev_res.scalar_one_or_none()
        roadmap = plan.macro_roadmap if isinstance(plan.macro_roadmap, list) else []
        max_roadmap_day = max(
            (
                int(item.get("day") or item.get("day_number") or idx)
                for idx, item in enumerate(roadmap, start=1)
                if isinstance(item, dict)
            ),
            default=1,
        )
        span_days = 1
        start_date_val: Optional[date] = None
        end_date_val: Optional[date] = None
        if isinstance(event, Event) and event.start_date and event.end_date:
            s_d = event.start_date.date() if isinstance(event.start_date, datetime) else event.start_date
            e_d = event.end_date.date() if isinstance(event.end_date, datetime) else event.end_date
            if e_d >= s_d:
                span_days = (e_d - s_d).days + 1
                start_date_val = s_d
                end_date_val = e_d
        total_days = max(1, max_roadmap_day, span_days)

        all_active_res = await db.execute(
            select(PlanStop).where(
                PlanStop.plan_id == plan.id,
                PlanStop.stop_status.not_in(
                    [StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE]
                ),
            )
        )
        active_stops = [s for s in all_active_res.scalars().all() if isinstance(s, PlanStop)]
        # Ensure current locked_stop is present (unit tests with mocked db.execute may omit it)
        if all(s.id != locked_stop.id for s in active_stops):
            active_stops.append(locked_stop)

        # Find locked Day 1 (or primary) HOTEL stop
        locked_hotel = next(
            (
                s
                for s in active_stops
                if s.category == StopCategory.HOTEL
                and s.stop_status == StopStatus.SELECTED_AFTER_VOTE
                and not is_fixed_anchor_stop(s.metadata_)
                and (get_overview_role(s.metadata_) == "hotel_booking" or int(s.day_number or 1) == 1)
            ),
            None,
        )
        if locked_hotel is None:
            return

        # Find locked Day 1 arrival TRANSPORT stop (outbound_flight or road departure)
        locked_arrival = next(
            (
                s
                for s in active_stops
                if int(s.day_number or 1) == 1
                and s.category == StopCategory.TRANSPORT
                and s.stop_status == StopStatus.SELECTED_AFTER_VOTE
                and get_overview_role(s.metadata_) != "return_flight"
            ),
            None,
        )

        hotel_meta = dict(locked_hotel.metadata_ or {}) if isinstance(locked_hotel.metadata_, dict) else {}
        ci_raw = hotel_meta.get("check_in_time")
        co_raw = hotel_meta.get("check_out_time")
        is_default_times = bool(
            hotel_meta.get("check_in_out_is_default", not (bool(ci_raw) and bool(co_raw)))
        )
        ci_h, ci_m = (14, 0) if is_default_times else _parse_hhmm_parts(ci_raw, default_h=14, default_m=0)
        co_h, co_m = (12, 0) if is_default_times else _parse_hhmm_parts(co_raw, default_h=12, default_m=0)
        ci_label = f"{ci_h:02d}:{ci_m:02d}"
        co_label = f"{co_h:02d}:{co_m:02d}"
        hotel_meta["check_in_time"] = ci_label
        hotel_meta["check_out_time"] = co_label
        hotel_meta["check_in_out_is_default"] = is_default_times
        hotel_meta["slot_title"] = "Nhận phòng & nghỉ ngơi"
        locked_hotel.metadata_ = hotel_meta

        # Transparent fallback disclosure on hotel stop note when OTA omits check-in/out times
        if is_default_times:
            existing_h_note = (locked_hotel.note or "").strip()
            if "14:00" not in existing_h_note or "lễ tân" not in existing_h_note.lower():
                locked_hotel.note = (
                    f"{existing_h_note} {_DEFAULT_HOTEL_FALLBACK_NOTE}".strip()[:500]
                    if existing_h_note
                    else _DEFAULT_HOTEL_FALLBACK_NOTE
                )

        # Resolve Day 1 date
        d1_date = (
            locked_hotel.stop_date
            or (locked_arrival.stop_date if locked_arrival is not None else None)
            or start_date_val
            or now.astimezone(_VN_TZ).date()
        )
        if locked_hotel.stop_date is None:
            locked_hotel.stop_date = d1_date

        desired_ci_start = datetime.combine(d1_date, time(ci_h, ci_m), tzinfo=_VN_TZ)
        day1_stops = [s for s in active_stops if int(s.day_number or 1) == 1]
        existing_luggage = next(
            (s for s in day1_stops if is_luggage_drop_stop(s.metadata_)),
            None,
        )

        # Sync early-arrival luggage drop & check-in time when Day 1 arrival is locked (Issue 109)
        if locked_arrival is not None and locked_arrival.end_time is not None:
            arr_end_vn = _to_vn_dt_safe(locked_arrival.end_time)
            transfer_minutes = await _estimate_arrival_to_hotel_transfer_minutes(
                locked_arrival, locked_hotel
            )
            estimated_hotel_arrival = arr_end_vn + timedelta(minutes=transfer_minutes)
            if estimated_hotel_arrival > desired_ci_start:
                desired_ci_start = estimated_hotel_arrival

            if estimated_hotel_arrival <= desired_ci_start - timedelta(minutes=60):
                lug_start = estimated_hotel_arrival
                lug_end = lug_start + timedelta(minutes=30)
                lug_slot = TimeSlot.MORNING if lug_start.hour < 12 else TimeSlot.AFTERNOON
                lug_note = (
                    f"Ghé lễ tân {locked_hotel.place_name} gửi hành lý (ước tính ~{transfer_minutes} phút "
                    f"di chuyển từ điểm đến/sân bay) trước khi đi ăn/tham quan; "
                    f"quay lại nhận phòng lúc {ci_label} (gọi trước lễ tân để xác nhận gửi đồ)."
                )
                lug_meta = {
                    "slot_title": "Gửi hành lý tại khách sạn",
                    "fixed_anchor": True,
                    "is_luggage_drop": True,
                    "check_in_time": ci_label,
                    "check_in_out_is_default": is_default_times,
                    "transfer_minutes": transfer_minutes,
                }
                if existing_luggage is not None:
                    existing_luggage.place_name = locked_hotel.place_name
                    existing_luggage.place_ref_id = locked_hotel.place_ref_id
                    existing_luggage.address = locked_hotel.address
                    existing_luggage.lat = locked_hotel.lat
                    existing_luggage.lng = locked_hotel.lng
                    existing_luggage.stop_date = d1_date
                    existing_luggage.time_slot = lug_slot
                    existing_luggage.start_time = lug_start
                    existing_luggage.end_time = lug_end
                    existing_luggage.duration_minutes = 30
                    existing_luggage.estimated_cost = 0.0
                    existing_luggage.note = lug_note
                    existing_luggage.metadata_ = lug_meta
                else:
                    new_lug = PlanStop(
                        id=str(uuid.uuid4()),
                        plan_id=plan.id,
                        day_number=1,
                        stop_date=d1_date,
                        time_slot=lug_slot,
                        order_index=len(day1_stops) + 1,
                        place_name=locked_hotel.place_name,
                        place_ref_id=locked_hotel.place_ref_id,
                        address=locked_hotel.address,
                        lat=locked_hotel.lat,
                        lng=locked_hotel.lng,
                        category=StopCategory.HOTEL,
                        start_time=lug_start,
                        end_time=lug_end,
                        duration_minutes=30,
                        estimated_cost=0.0,
                        transport_mode=locked_hotel.transport_mode,
                        transit_duration_minutes=0,
                        transit_distance_km=0.0,
                        transit_cost=0.0,
                        stop_status=StopStatus.SELECTED_AFTER_VOTE,
                        locked_at=now,
                        is_initial_stop=True,
                        is_finalized_stop=False,
                        recommended_dishes=[],
                        candidate_options=[],
                        selected_candidate_id=None,
                        backup_options=[],
                        note=lug_note,
                        metadata_=lug_meta,
                    )
                    db.add(new_lug)
                    day1_stops.append(new_lug)
            elif existing_luggage is not None:
                # Estimated hotel arrival is within 60 minutes of check-in -> drop stale luggage anchor
                await db.delete(existing_luggage)
                day1_stops = [s for s in day1_stops if s.id != existing_luggage.id]

        # Align Day 1 hotel check-in slot only when hotel_booking or when no custom check-in time was set yet
        if get_overview_role(locked_hotel.metadata_) == "hotel_booking" or locked_hotel.start_time is None:
            locked_hotel.start_time = desired_ci_start
            locked_hotel.end_time = desired_ci_start + timedelta(minutes=60)
            locked_hotel.duration_minutes = 60
            locked_hotel.time_slot = (
                TimeSlot.MORNING
                if desired_ci_start.hour < 12
                else TimeSlot.AFTERNOON
                if desired_ci_start.hour < 18
                else TimeSlot.EVENING
            )

        _reindex_day_stops_chronologically(day1_stops)

        # 3. Upsert fixed Day N check-out anchor for multi-day trips
        if total_days >= 2 and int(locked_hotel.day_number or 1) < total_days:
            if end_date_val is None and d1_date is not None:
                end_date_val = d1_date + timedelta(days=total_days - int(locked_hotel.day_number or 1))
            if end_date_val is None:
                end_date_val = now.astimezone(_VN_TZ).date() + timedelta(days=total_days - 1)

            co_end_dt = datetime.combine(end_date_val, time(co_h, co_m), tzinfo=_VN_TZ)
            co_start_dt = co_end_dt - timedelta(minutes=60)
            co_slot = TimeSlot.MORNING if co_start_dt.hour < 12 else TimeSlot.AFTERNOON
            co_note = (
                f"Trả phòng & dọn đồ tại {locked_hotel.place_name} trước {co_label}. "
                + (_DEFAULT_HOTEL_FALLBACK_NOTE if is_default_times else "")
            ).strip()
            co_meta = {
                "slot_title": "Trả phòng & dọn đồ",
                "fixed_anchor": True,
                "is_hotel_checkout": True,
                "check_out_time": co_label,
                "check_in_out_is_default": is_default_times,
            }

            day_n_stops = [s for s in active_stops if int(s.day_number or 1) == total_days]
            existing_co = next(
                (s for s in day_n_stops if is_fixed_checkout_stop(s.metadata_)),
                None,
            )
            if existing_co is not None:
                existing_co.place_name = locked_hotel.place_name
                existing_co.place_ref_id = locked_hotel.place_ref_id
                existing_co.address = locked_hotel.address
                existing_co.lat = locked_hotel.lat
                existing_co.lng = locked_hotel.lng
                existing_co.stop_date = end_date_val
                existing_co.time_slot = co_slot
                existing_co.start_time = co_start_dt
                existing_co.end_time = co_end_dt
                existing_co.duration_minutes = 60
                existing_co.estimated_cost = 0.0
                existing_co.note = co_note
                existing_co.metadata_ = co_meta
            else:
                checkout_stop = PlanStop(
                    id=str(uuid.uuid4()),
                    plan_id=plan.id,
                    day_number=total_days,
                    stop_date=end_date_val,
                    time_slot=co_slot,
                    order_index=len(day_n_stops) + 1,
                    place_name=locked_hotel.place_name,
                    place_ref_id=locked_hotel.place_ref_id,
                    address=locked_hotel.address,
                    lat=locked_hotel.lat,
                    lng=locked_hotel.lng,
                    category=StopCategory.HOTEL,
                    start_time=co_start_dt,
                    end_time=co_end_dt,
                    duration_minutes=60,
                    estimated_cost=0.0,
                    transport_mode=locked_hotel.transport_mode,
                    transit_duration_minutes=0,
                    transit_distance_km=0.0,
                    transit_cost=0.0,
                    stop_status=StopStatus.SELECTED_AFTER_VOTE,
                    locked_at=now,
                    is_initial_stop=True,
                    is_finalized_stop=False,
                    recommended_dishes=[],
                    candidate_options=[],
                    selected_candidate_id=None,
                    backup_options=[],
                    note=co_note,
                    metadata_=co_meta,
                )
                db.add(checkout_stop)
                day_n_stops.append(checkout_stop)
            _reindex_day_stops_chronologically(day_n_stops)
    except Exception:
        pass


async def _maybe_auto_anchor_hotel_checkout(
    db: AsyncSession,
    *,
    event_id: str,
    plan: Plan,
    locked_hotel_stop: PlanStop,
    now: datetime,
) -> None:
    """Backward-compatible wrapper delegating to idempotent `_sync_overview_logistics_anchors` (Issues 95 & 100)."""
    await _sync_overview_logistics_anchors(
        db,
        event_id=event_id,
        plan=plan,
        locked_stop=locked_hotel_stop,
        now=now,
    )


class VoteService:
    """Service layer for candidate stop voting, Host lock, and quick auto-lock."""

    @staticmethod
    async def _get_voting_plan_or_400(
        db: AsyncSession, event_id: str, plan_id: str
    ) -> Plan:
        """Kiểm tra Event/Plan tồn tại (chống IDOR) và đảm bảo Plan đang ở trạng thái VOTING."""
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

        if event.final_locked or plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
            raise HTTPException(
                status_code=400,
                detail="Cannot vote or lock stops: plan is already finalized or event is final-locked",
            )
        if plan.status != PlanStatus.VOTING:
            raise HTTPException(
                status_code=400,
                detail="Action is only allowed when the plan is in VOTING status",
            )
        return plan

    @staticmethod
    async def _tally_stop_votes(
        db: AsyncSession, stop: PlanStop
    ) -> List[CandidateVoteSummary]:
        """Đếm số phiếu và gom danh sách người đã vote cho từng ứng viên của 1 PlanStop."""
        # 3. Kiểm tra candidate_id gửi lên có nằm trong danh sách ứng viên của trạm không
        options = stop.candidate_options or []
        votes_res = await db.execute(
            select(PlanVote, User.full_name)
            .outerjoin(User, PlanVote.user_id == User.id)
            .where(PlanVote.stop_id == stop.id)
        )
        rows = votes_res.all()

        counts_by_cand: Dict[str, List[str]] = {}
        for vote_row, full_name in rows:
            voter_label = full_name or vote_row.user_id
            counts_by_cand.setdefault(vote_row.candidate_id, []).append(voter_label)

        return [
            CandidateVoteSummary(
                candidate_id=opt["candidate_id"],
                place_name=opt.get("place_name", ""),
                votes_count=len(counts_by_cand.get(opt["candidate_id"], [])),
                voters=counts_by_cand.get(opt["candidate_id"], []),
            )
            for opt in options
        ]

    @staticmethod
    async def cast_candidate_vote(
        db: AsyncSession,
        event_id: str,
        plan_id: str,
        stop_id: str,
        user_id: str,
        vote_in: StopVoteRequest,
    ) -> StopVoteResponse:
        """
        Thành viên bấm vote / like tự do cho ứng viên của 1 PlanStop.
        Không tự động khóa cứng để thành viên có thể thoải mái đổi ý trước khi Host chốt.
        """
        # 1. Kiểm tra Event/Plan tồn tại và Plan đang ở trạng thái VOTING
        await VoteService._get_voting_plan_or_400(db, event_id, plan_id)

        # 2. Kiểm tra PlanStop tồn tại và thuộc đúng Plan này (chống IDOR)
        stop_res = await db.execute(
            select(PlanStop).where(PlanStop.id == stop_id, PlanStop.plan_id == plan_id)
        )
        stop = stop_res.scalar_one_or_none()
        if not stop:
            raise HTTPException(status_code=404, detail="PlanStop not found in this plan")

        # 3. Kiểm tra candidate_id gửi lên có nằm trong danh sách ứng viên của trạm không
        options = stop.candidate_options or []
        matched_candidate = next(
            (opt for opt in options if opt.get("candidate_id") == vote_in.candidate_id),
            None,
        )
        if not matched_candidate:
            raise HTTPException(
                status_code=400,
                detail=f"Candidate '{vote_in.candidate_id}' is not a valid option for this stop",
            )

        candidate_name = matched_candidate.get("place_name", "")

        # Atomic UPSERT theo (stop_id, user_id) để thành viên đổi ý thoải mái & chống race condition
        upsert_stmt = (
            pg_insert(PlanVote)
            .values(
                id=str(uuid.uuid4()),
                stop_id=stop_id,
                user_id=user_id,
                candidate_id=vote_in.candidate_id,
                candidate_name=candidate_name,
                comment=vote_in.comment,
                created_at=datetime.now(timezone.utc),
            )
            .on_conflict_do_update(
                constraint="uq_stop_user_vote",
                set_={
                    "candidate_id": vote_in.candidate_id,
                    "candidate_name": candidate_name,
                    "comment": vote_in.comment,
                },
            )
        )
        await db.execute(upsert_stmt)
        await db.commit()

        # 5. Đếm lại tổng số phiếu & danh sách người vote cho từng ứng viên
        candidates_summary = await VoteService._tally_stop_votes(db, stop)

        # Chỉ tính quorum_reached làm tín hiệu gợi ý cho Host (không tự động khóa trạm)
        eligible_res = await db.execute(
            select(func.count(EventMember.id)).where(
                EventMember.event_id == event_id,
                EventMember.role.in_([EventRole.HOST, EventRole.MEMBER]),
            )
        )
        eligible_voters_count = eligible_res.scalar_one() or 0
        quorum_reached = False
        if eligible_voters_count > 0 and candidates_summary:
            top_candidate = max(candidates_summary, key=lambda c: c.votes_count)
            quorum_reached = (
                top_candidate.votes_count / eligible_voters_count
            ) >= QUORUM_THRESHOLD

        return StopVoteResponse(
            stop_id=stop.id,
            selected_candidate_id=stop.selected_candidate_id,
            quorum_reached=quorum_reached,
            stop_status=stop.stop_status,
            next_unlocked_stop_id=None,
            candidates=candidates_summary,
        )

    @staticmethod
    async def lock_stop_selection(
        db: AsyncSession,
        event_id: str,
        plan_id: str,
        stop_id: str,
        candidate_id: Optional[str] = None,
    ) -> StopVoteResponse:
        """
        Host bấm chốt 1 điểm dừng (chọn candidate_id hoặc lấy quán nhiều vote nhất)
        và mở khóa tuần tự sang điểm dừng tiếp theo.
        """
        # 1. Kiểm tra Event/Plan tồn tại và Plan đang ở trạng thái VOTING
        plan = await VoteService._get_voting_plan_or_400(db, event_id, plan_id)

        # 2. Kiểm tra PlanStop tồn tại và thuộc đúng Plan này (chống IDOR)
        stop_res = await db.execute(
            select(PlanStop).where(PlanStop.id == stop_id, PlanStop.plan_id == plan_id)
        )
        stop = stop_res.scalar_one_or_none()
        if not stop:
            raise HTTPException(status_code=404, detail="PlanStop not found in this plan")

        # 3. Kiểm tra candidate_id gửi lên có nằm trong danh sách ứng viên của trạm không
        options = stop.candidate_options or []
        # 5. Đếm lại tổng số phiếu & danh sách người vote cho từng ứng viên
        candidates_summary = await VoteService._tally_stop_votes(db, stop)

        # Xác định ứng viên được Host chốt
        chosen_candidate_id = candidate_id
        if chosen_candidate_id:
            if options and not any(
                o.get("candidate_id") == chosen_candidate_id for o in options
            ):
                raise HTTPException(
                    status_code=400,
                    detail=f"Candidate '{chosen_candidate_id}' is not a valid option for this stop",
                )
        elif candidates_summary:
            top_candidate = max(candidates_summary, key=lambda c: c.votes_count)
            chosen_candidate_id = top_candidate.candidate_id
        elif options:
            chosen_candidate_id = options[0].get("candidate_id")

        now = datetime.now(timezone.utc)
        stop.selected_candidate_id = chosen_candidate_id
        stop.stop_status = StopStatus.SELECTED_AFTER_VOTE
        stop.locked_at = now

        winning_opt = next(
            (o for o in options if o.get("candidate_id") == chosen_candidate_id),
            None,
        )
        _sync_candidate_to_stop(stop, winning_opt)
        backfill_stop_backup_options_on_lock(stop)
        await _sync_overview_logistics_anchors(
            db,
            event_id=event_id,
            plan=plan,
            locked_stop=stop,
            now=now,
        )

        # Mở khóa trạm kế tiếp gần nhất đang ở INITIAL_PROPOSED sang VOTING_OPEN
        next_stop_res = await db.execute(
            select(PlanStop)
            .where(
                PlanStop.plan_id == plan_id,
                PlanStop.stop_status == StopStatus.INITIAL_PROPOSED,
                or_(
                    PlanStop.day_number > stop.day_number,
                    and_(
                        PlanStop.day_number == stop.day_number,
                        PlanStop.order_index > stop.order_index,
                    ),
                ),
            )
            .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
            .limit(1)
        )
        next_stop = next_stop_res.scalar_one_or_none()
        next_unlocked_stop_id = None
        if next_stop:
            next_stop.stop_status = StopStatus.VOTING_OPEN
            next_unlocked_stop_id = next_stop.id

        await db.commit()

        return StopVoteResponse(
            stop_id=stop.id,
            selected_candidate_id=stop.selected_candidate_id,
            quorum_reached=True,
            stop_status=stop.stop_status,
            next_unlocked_stop_id=next_unlocked_stop_id,
            candidates=candidates_summary,
        )

    @staticmethod
    async def auto_lock_all_stops(
        db: AsyncSession,
        event_id: str,
        plan_id: str,
    ) -> AutoLockPlanStopsResponse:
        """
        Tạo nhanh một lượt full lộ trình: Host bấm chốt nhanh toàn bộ các PlanStop chưa chốt.
        Mỗi trạm sẽ tự chọn ứng viên nhiều vote nhất (hoặc ứng viên đầu tiên nếu chưa có vote),
        sau đó nhóm vẫn có thể chỉnh sửa/swap từng trạm nếu có thay đổi đột xuất.
        """
        plan = await VoteService._get_voting_plan_or_400(db, event_id, plan_id)

        stops_res = await db.execute(
            select(PlanStop)
            .where(
                PlanStop.plan_id == plan_id,
                PlanStop.stop_status.in_(
                    [StopStatus.INITIAL_PROPOSED, StopStatus.VOTING_OPEN]
                ),
            )
            .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
        )
        pending_stops = list(stops_res.scalars().all())
        if not pending_stops:
            return AutoLockPlanStopsResponse(
                plan_id=plan_id,
                locked_stops_count=0,
                locked_stop_ids=[],
            )

        stop_ids = [s.id for s in pending_stops]
        votes_res = await db.execute(
            select(PlanVote).where(PlanVote.stop_id.in_(stop_ids))
        )
        all_votes = list(votes_res.scalars().all())

        # Đếm số phiếu theo từng (stop_id -> {candidate_id: count})
        vote_counts_by_stop: Dict[str, Dict[str, int]] = {}
        for v in all_votes:
            cand_map = vote_counts_by_stop.setdefault(v.stop_id, {})
            cand_map[v.candidate_id] = cand_map.get(v.candidate_id, 0) + 1

        now = datetime.now(timezone.utc)
        locked_ids: List[str] = []

        # Duyệt từng trạm chưa chốt: ưu tiên ứng viên nhiều vote nhất, chưa có vote thì lấy ứng viên đầu tiên
        for stop in pending_stops:
            options = stop.candidate_options or []
            cand_counts = vote_counts_by_stop.get(stop.id, {})
            chosen_opt = None
            if options:
                chosen_opt = max(
                    options,
                    key=lambda o: cand_counts.get(o.get("candidate_id", ""), 0),
                )
                stop.selected_candidate_id = chosen_opt.get("candidate_id")
                _sync_candidate_to_stop(stop, chosen_opt)
            backfill_stop_backup_options_on_lock(stop)

            stop.stop_status = StopStatus.SELECTED_AFTER_VOTE
            stop.locked_at = now
            locked_ids.append(stop.id)

        for stop in pending_stops:
            if stop.category in (StopCategory.HOTEL, StopCategory.TRANSPORT):
                await _sync_overview_logistics_anchors(
                    db,
                    event_id=event_id,
                    plan=plan,
                    locked_stop=stop,
                    now=now,
                )

        await db.commit()

        return AutoLockPlanStopsResponse(
            plan_id=plan_id,
            locked_stops_count=len(locked_ids),
            locked_stop_ids=locked_ids,
        )

    @staticmethod
    async def list_plan_votes(
        db: AsyncSession,
        event_id: str,
        plan_id: str,
    ) -> List[PlanVote]:
        # Verify Plan belongs to Event (IDOR protection)
        plan_res = await db.execute(
            select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
        )
        plan = plan_res.scalar_one_or_none()
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found for this event")

        votes_res = await db.execute(
            select(PlanVote)
            .join(PlanStop, PlanVote.stop_id == PlanStop.id)
            .where(PlanStop.plan_id == plan_id)
            .order_by(PlanVote.created_at.asc())
        )
        return list(votes_res.scalars().all())
