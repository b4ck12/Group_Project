"""Persistence bridge mapping validated AI agent outputs into core SQLAlchemy tables."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple
import uuid

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_agents.grounding.map_verifier import haversine_km, is_valid_place_id
from app.ai_agents.schemas import SingleStopAdaptationOutput
from app.ai_agents.state import AgentState, PlaceStopDTO
from app.models.chat_message import ChatMessage
from app.models.checklist import ChecklistItem
from app.models.enums import (
    ChatMessageType,
    ChatRole,
    PlanStatus,
    StopCategory,
    StopStatus,
    TimeSlot,
    TransportMode,
)
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.models.user import User
from app.models.vote import PlanVote
from app.schemas.consensus import (
    BackupOption,
    CandidateOption,
    StopAdaptationRequest,
    StopAdaptationResponse,
)
from app.services.plan_service import PlanService

_INACTIVE_STOP_STATUSES = (StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE)
_VN_TIMEZONE = timezone(timedelta(hours=7))
_TIME_SLOT_RANK = {
    TimeSlot.MORNING: 0,
    TimeSlot.AFTERNOON: 1,
    TimeSlot.EVENING: 2,
}


def _to_vn_aware(dt: datetime) -> datetime:
    """Convert aware datetime to Asia/Ho_Chi_Minh (+07:00); interpret naive as +07:00."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=_VN_TIMEZONE)
    return dt.astimezone(_VN_TIMEZONE)


def _reindex_day_stops_chronologically(day_stops: List[PlanStop]) -> List[PlanStop]:
    """Sort active stops on a single day chronologically by start_time and assign order_index 1..N."""
    sorted_stops = sorted(day_stops, key=_chronological_stop_key)
    for idx, stop in enumerate(sorted_stops, start=1):
        stop.order_index = idx
    return sorted_stops


def _check_stop_time_non_overlap(
    candidate_start: datetime,
    candidate_end: datetime,
    other_stops: Sequence[PlanStop],
    *,
    day_number: int,
) -> None:
    """Reject strict time-window overlaps against neighboring active stops on the same day (Issue 64)."""
    start_vn = _to_vn_aware(candidate_start)
    end_vn = _to_vn_aware(candidate_end)
    if end_vn <= start_vn:
        raise ValueError("end_time must be strictly after start_time.")

    for other in other_stops:
        if other.start_time is None or other.end_time is None:
            continue
        other_start = _to_vn_aware(other.start_time)
        other_end = _to_vn_aware(other.end_time)
        # Touching boundaries (e.g. 15:30 == 15:30) are allowed; strict interior intersection is rejected.
        if start_vn < other_end and other_start < end_vn:
            raise ValueError(
                f"Time overlap on Day {day_number}: requested window "
                f"{start_vn.strftime('%H:%M')}–{end_vn.strftime('%H:%M')} (+07:00) overlaps with "
                f"Stop #{other.order_index} '{other.place_name}' "
                f"({other_start.strftime('%H:%M')}–{other_end.strftime('%H:%M')} +07:00). "
                "Pick a free non-overlapping gap or shift the open stop first with `update_open_stop`."
            )


def _normalize_theme_title(title: Any) -> str:
    return " ".join(str(title or "").lower().split())


def _serialize_days_overview_to_roadmap(
    days_overview: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    roadmap_sync: List[Dict[str, Any]] = []
    for d in days_overview:
        if not isinstance(d, dict):
            continue
        opts = [o for o in (d.get("themeOptions") or []) if isinstance(o, dict)]
        first_opt = opts[0] if opts else {}
        roadmap_sync.append(
            {
                "day": int(d.get("day") or len(roadmap_sync) + 1),
                "theme": first_opt.get("themeTitle") or d.get("title") or f"Ngày {len(roadmap_sync) + 1}",
                "summary": first_opt.get("mainMission") or d.get("desc") or "",
                "theme_options": [
                    {
                        "id": o.get("id"),
                        "theme_title": o.get("themeTitle"),
                        "main_mission": o.get("mainMission"),
                        "votes": list(o.get("votes") or []),
                        "dislikes": list(o.get("dislikes") or []),
                    }
                    for o in opts
                ],
            }
        )
    return roadmap_sync


def _chronological_stop_key(stop: Any) -> Tuple[int, Tuple[int, float], int, int]:
    start_dt = getattr(stop, "start_time", None)
    if isinstance(start_dt, datetime):
        aware = _to_vn_aware(start_dt)
        time_key = (0, aware.timestamp())
    else:
        time_key = (1, 0.0)
    slot = getattr(stop, "time_slot", None)
    return (
        int(getattr(stop, "day_number", 1) or 1),
        time_key,
        _TIME_SLOT_RANK.get(slot, 9),
        int(getattr(stop, "order_index", 0) or 0),
    )


_OTA_HOTEL_ID_PREFIXES = ("agoda:", "google_hotels:", "ivivu:", "airbnb:")
OVERVIEW_LOGISTICS_ROLES = ("outbound_flight", "return_flight", "hotel_booking")


def is_ota_hotel_ref_id(place_ref_id: Optional[str]) -> bool:
    """Return True for canonical OTA hotel IDs emitted by `search_hotels` (Issue 91)."""
    if not isinstance(place_ref_id, str):
        return False
    lowered = place_ref_id.strip().lower()
    return any(lowered.startswith(prefix) and len(lowered) > len(prefix) for prefix in _OTA_HOTEL_ID_PREFIXES)


def is_transport_ref_id(place_ref_id: Optional[str]) -> bool:
    """Return True for canonical grounded flight/intercity transport refs (Issues 94, 99)."""
    if not isinstance(place_ref_id, str):
        return False
    lowered = place_ref_id.strip().lower()
    return lowered.startswith("flight-") or lowered.startswith("intercity-")


def get_overview_role(metadata: Any) -> Optional[str]:
    """Return normalized Stage 3 overview logistics role if present (Issue 100)."""
    if not isinstance(metadata, dict):
        return None
    raw = metadata.get("overview_role")
    if isinstance(raw, str):
        cleaned = raw.strip().lower()
        if cleaned in OVERVIEW_LOGISTICS_ROLES:
            return cleaned
    return None


def is_overview_logistics_stop(metadata: Any) -> bool:
    return get_overview_role(metadata) is not None


def is_luggage_drop_stop(metadata: Any = None, slot_title: Optional[str] = None) -> bool:
    """Return True if stop metadata marks a fixed early-arrival luggage-drop anchor (Issue 100)."""
    if isinstance(metadata, dict) and metadata.get("is_luggage_drop"):
        return True
    if isinstance(slot_title, str) and "gửi hành lý" in slot_title.lower():
        return True
    return False


def is_fixed_checkout_stop(metadata: Any = None, slot_title: Optional[str] = None) -> bool:
    """Return True if stop metadata marks a fixed check-out / non-swappable anchor (Issues 95, 96)."""
    if isinstance(metadata, dict):
        if metadata.get("is_hotel_checkout") or (
            metadata.get("fixed_anchor") and not metadata.get("is_luggage_drop")
        ):
            return True
    if isinstance(slot_title, str) and "trả phòng" in slot_title.lower():
        return True
    return False


def is_fixed_anchor_stop(metadata: Any = None, slot_title: Optional[str] = None) -> bool:
    """Return True for any auto-anchored fixed hotel boundary (luggage drop or check-out)."""
    if isinstance(metadata, dict) and metadata.get("fixed_anchor"):
        return True
    return is_fixed_checkout_stop(metadata, slot_title) or is_luggage_drop_stop(metadata, slot_title)


def _is_valid_grounded_ref_id(place_ref_id: Optional[str], category: Optional[StopCategory] = None) -> bool:
    if not place_ref_id:
        return False
    if is_valid_place_id(place_ref_id):
        return True
    if category == StopCategory.HOTEL and is_ota_hotel_ref_id(place_ref_id):
        return True
    if category == StopCategory.TRANSPORT and is_transport_ref_id(place_ref_id):
        return True
    return False


def _pool_entry_matches_category(entry_category: Any, target_category: StopCategory) -> bool:
    if not isinstance(entry_category, str) or not entry_category.strip():
        return True
    norm = entry_category.strip().upper()
    target = target_category.value
    if norm == target:
        return True
    if target in (StopCategory.RESTAURANT, StopCategory.CAFE) and norm in ("RESTAURANT", "CAFE", "FOOD"):
        return True
    if target in (StopCategory.ATTRACTION, StopCategory.ENTERTAINMENT) and norm in (
        "ATTRACTION",
        "ENTERTAINMENT",
        "SIGHTSEEING",
    ):
        return True
    return False


def ensure_real_candidate_options(
    stop_dto: PlaceStopDTO,
    *,
    excluded_place_ref_ids: Optional[set[str]] = None,
) -> List[CandidateOption]:
    """Ensure curated stops expose real votable `candidate_options` without fabricating venues (Issues 54, 60, 91).

    - If the LLM already supplied `candidate_options`, ensure the primary stop is present as Candidate #1
      and strip any alternative candidates whose `place_ref_id` is already scheduled in `excluded_place_ref_ids`.
    - Otherwise, if `backup_options` contains real nearby venues (`is_valid_place_id` or OTA hotel ID and `<= 2.5 km`)
      not in `excluded_place_ref_ids`, seed Candidate #1 (primary stop) + up to 2 real backups so `👍`
      group voting works immediately.
    """
    excluded = {pid for pid in (excluded_place_ref_ids or set()) if pid and pid != stop_dto.place_ref_id}
    existing = [
        c
        for c in (stop_dto.candidate_options or [])
        if c.place_name and c.place_ref_id and c.place_ref_id not in excluded
    ]
    primary_cand = CandidateOption(
        candidate_id=f"cand-d{stop_dto.day_number}-{stop_dto.order_index}-1",
        place_name=stop_dto.place_name,
        place_ref_id=stop_dto.place_ref_id,
        category=stop_dto.category,
        address=stop_dto.address,
        lat=stop_dto.lat,
        lng=stop_dto.lng,
        estimated_cost=float(stop_dto.estimated_cost or Decimal("0")),
        distance_km=0.0,
        description=stop_dto.note,
        votes=[],
    )

    if existing:
        has_primary = any(c.place_ref_id == stop_dto.place_ref_id for c in existing)
        combined = existing if has_primary else [primary_cand, *existing]
        # Deduplicate by place_ref_id preserving order
        seen_refs: set[str] = set()
        deduped: List[CandidateOption] = []
        for cand in combined:
            if cand.place_ref_id in seen_refs:
                continue
            seen_refs.add(cand.place_ref_id)
            deduped.append(cand)
        return deduped[:4]

    real_backups = [
        b
        for b in (stop_dto.backup_options or [])
        if b.place_name
        and b.place_ref_id
        and b.place_ref_id != stop_dto.place_ref_id
        and b.place_ref_id not in excluded
        and _is_valid_grounded_ref_id(b.place_ref_id, stop_dto.category)
        and float(b.distance_km) <= 2.5
    ]
    if not real_backups:
        return []

    seeded: List[CandidateOption] = [primary_cand]
    seen_refs = {stop_dto.place_ref_id}
    for idx, backup in enumerate(real_backups[:2], start=2):
        if backup.place_ref_id in seen_refs:
            continue
        seen_refs.add(backup.place_ref_id)
        seeded.append(
            CandidateOption(
                candidate_id=f"cand-d{stop_dto.day_number}-{stop_dto.order_index}-{idx}",
                place_name=backup.place_name,
                place_ref_id=backup.place_ref_id,
                category=backup.category,
                address=backup.address,
                lat=backup.lat,
                lng=backup.lng,
                estimated_cost=float(backup.estimated_cost or 0.0),
                distance_km=float(backup.distance_km),
                description=f"Phương án thay thế gần đó (~{float(backup.distance_km):.1f} km)",
                votes=[],
            )
        )
    return seeded if len(seeded) >= 2 else []


def ensure_real_backup_options(
    stop_dto: PlaceStopDTO,
    *,
    excluded_place_ref_ids: Optional[set[str]] = None,
    cached_poi_pool: Optional[Sequence[Dict[str, Any]]] = None,
    max_backups: int = 2,
) -> List[BackupOption]:
    """Backfill 1-2 distinct real nearby `backup_options` (with address/lat/lng) for destination stops (Issue 96)."""
    if stop_dto.category == StopCategory.TRANSPORT or is_fixed_checkout_stop(
        getattr(stop_dto, "metadata", None),
        getattr(stop_dto, "slot_title", None),
    ):
        return []

    excluded = {pid for pid in (excluded_place_ref_ids or set()) if pid}
    if stop_dto.place_ref_id:
        excluded.add(stop_dto.place_ref_id)

    cand_by_ref: Dict[str, CandidateOption] = {
        c.place_ref_id: c
        for c in (stop_dto.candidate_options or [])
        if c.place_ref_id
    }
    pool_by_ref: Dict[str, Dict[str, Any]] = {
        str(p.get("place_id") or p.get("place_ref_id")): p
        for p in (cached_poi_pool or [])
        if isinstance(p, dict) and (p.get("place_id") or p.get("place_ref_id"))
    }

    base_lat = float(stop_dto.lat) if stop_dto.lat is not None else None
    base_lng = float(stop_dto.lng) if stop_dto.lng is not None else None
    radius_limit_km = (
        8.0
        if stop_dto.category in (StopCategory.ATTRACTION, StopCategory.ENTERTAINMENT)
        else 3.5
    )

    def _compute_dist(lat_val: Optional[float], lng_val: Optional[float], raw_dist: Optional[float]) -> float:
        if (
            base_lat is not None
            and base_lng is not None
            and lat_val is not None
            and lng_val is not None
            and (lat_val != 0.0 or lng_val != 0.0)
        ):
            return round(haversine_km(base_lat, base_lng, lat_val, lng_val), 2)
        if isinstance(raw_dist, (int, float)) and raw_dist >= 0:
            return round(float(raw_dist), 2)
        return 0.0

    results: List[BackupOption] = []
    seen_refs: set[str] = set()

    # 1. Preserve valid existing backup_options, enriching address/lat/lng from candidates or POI pool
    for b in stop_dto.backup_options or []:
        ref = (b.place_ref_id or "").strip()
        if not ref or ref in excluded or ref in seen_refs:
            continue
        if not _is_valid_grounded_ref_id(ref, stop_dto.category):
            continue
        cand_match = cand_by_ref.get(ref)
        pool_match = pool_by_ref.get(ref)
        addr = (
            b.address
            or (cand_match.address if cand_match else None)
            or (str(pool_match.get("address") or "").strip() if pool_match else None)
            or None
        )
        lat_v = (
            b.lat
            if b.lat is not None
            else (
                cand_match.lat
                if cand_match and cand_match.lat is not None
                else (
                    float(pool_match["lat"])
                    if pool_match and pool_match.get("lat") is not None
                    else None
                )
            )
        )
        lng_v = (
            b.lng
            if b.lng is not None
            else (
                cand_match.lng
                if cand_match and cand_match.lng is not None
                else (
                    float(pool_match["lng"])
                    if pool_match and pool_match.get("lng") is not None
                    else None
                )
            )
        )
        dist_km = _compute_dist(lat_v, lng_v, b.distance_km)
        results.append(
            BackupOption(
                option_index=len(results) + 2,
                place_name=b.place_name,
                place_ref_id=ref,
                category=b.category or stop_dto.category,
                estimated_cost=float(b.estimated_cost or 0.0),
                distance_km=dist_km,
                address=addr,
                lat=lat_v,
                lng=lng_v,
            )
        )
        seen_refs.add(ref)

    # 2. Backfill from unselected real candidate_options ONLY when no valid backup_options exist yet
    if len(results) == 0:
        for cand in stop_dto.candidate_options or []:
            if len(results) >= max_backups:
                break
            ref = (cand.place_ref_id or "").strip()
            if not ref or ref in excluded or ref in seen_refs:
                continue
            if not _is_valid_grounded_ref_id(ref, stop_dto.category):
                continue
            dist_km = _compute_dist(cand.lat, cand.lng, cand.distance_km)
            results.append(
                BackupOption(
                    option_index=len(results) + 2,
                    place_name=cand.place_name,
                    place_ref_id=ref,
                    category=cand.category or stop_dto.category,
                    estimated_cost=float(cand.estimated_cost or 0.0),
                    distance_km=dist_km,
                    address=cand.address,
                    lat=cand.lat,
                    lng=cand.lng,
                )
            )
            seen_refs.add(ref)

    # 3. Backfill from unused compatible nearby entries in cached_poi_pool if still empty
    if len(results) == 0 and cached_poi_pool:
        ranked_pool: List[Tuple[float, BackupOption]] = []
        for entry in cached_poi_pool:
            if not isinstance(entry, dict):
                continue
            ref = str(entry.get("place_id") or entry.get("place_ref_id") or "").strip()
            name = str(entry.get("name") or entry.get("place_name") or "").strip()
            if not ref or not name or ref in excluded or ref in seen_refs:
                continue
            if not _is_valid_grounded_ref_id(ref, stop_dto.category):
                continue
            if not _pool_entry_matches_category(entry.get("search_category") or entry.get("category"), stop_dto.category):
                continue
            lat_raw = entry.get("lat")
            lng_raw = entry.get("lng")
            if lat_raw is None or lng_raw is None:
                continue
            try:
                lat_f = float(lat_raw)
                lng_f = float(lng_raw)
            except (TypeError, ValueError):
                continue
            if lat_f == 0.0 and lng_f == 0.0:
                continue
            dist_km = _compute_dist(lat_f, lng_f, None)
            if dist_km > radius_limit_km:
                continue
            est_cost_raw = (
                entry.get("price_per_night")
                or entry.get("parsed_price_vnd")
                or entry.get("estimated_cost")
                or float(stop_dto.estimated_cost or Decimal("0"))
            )
            try:
                est_cost_f = max(0.0, float(est_cost_raw or 0.0))
            except (TypeError, ValueError):
                est_cost_f = 0.0
            ranked_pool.append(
                (
                    dist_km,
                    BackupOption(
                        option_index=2,
                        place_name=name[:255],
                        place_ref_id=ref[:255],
                        category=stop_dto.category,
                        estimated_cost=est_cost_f,
                        distance_km=dist_km,
                        address=str(entry.get("address") or "").strip() or None,
                        lat=lat_f,
                        lng=lng_f,
                    ),
                )
            )
        ranked_pool.sort(key=lambda item: item[0])
        for _dist, b_opt in ranked_pool:
            if len(results) >= max_backups:
                break
            if b_opt.place_ref_id in seen_refs:
                continue
            results.append(b_opt.model_copy(update={"option_index": len(results) + 2}))
            seen_refs.add(b_opt.place_ref_id)

    # Re-index cleanly 2..N
    return [b.model_copy(update={"option_index": idx}) for idx, b in enumerate(results[:3], start=2)]


def backfill_stop_backup_options_on_lock(stop: PlanStop, *, max_backups: int = 2) -> None:
    """When Host locks a destination stop, remove the winning venue from `backup_options` and
    backfill unselected real `candidate_options` (carrying address/lat/lng) into `backup_options` (Issue 96).
    """
    if stop.category == StopCategory.TRANSPORT or is_fixed_checkout_stop(stop.metadata_):
        return

    winning_ref = (stop.place_ref_id or "").strip()
    winning_name_norm = (stop.place_name or "").strip().lower()
    raw_cands = [c for c in (stop.candidate_options or []) if isinstance(c, dict)]
    cand_by_ref = {
        str(c.get("place_ref_id") or "").strip(): c
        for c in raw_cands
        if c.get("place_ref_id")
    }

    base_lat = float(stop.lat) if stop.lat is not None else None
    base_lng = float(stop.lng) if stop.lng is not None else None

    def _dist(lat_v: Any, lng_v: Any, raw_d: Any) -> float:
        try:
            if (
                base_lat is not None
                and base_lng is not None
                and lat_v is not None
                and lng_v is not None
                and (float(lat_v) != 0.0 or float(lng_v) != 0.0)
            ):
                return round(haversine_km(base_lat, base_lng, float(lat_v), float(lng_v)), 2)
        except (TypeError, ValueError):
            pass
        try:
            if raw_d is not None and float(raw_d) >= 0:
                return round(float(raw_d), 2)
        except (TypeError, ValueError):
            pass
        return 0.0

    cleaned: List[Dict[str, Any]] = []
    seen_refs: set[str] = set()
    if winning_ref:
        seen_refs.add(winning_ref)

    for item in stop.backup_options or []:
        if not isinstance(item, dict):
            continue
        ref = str(item.get("place_ref_id") or "").strip()
        name = str(item.get("place_name") or "").strip()
        if not name or (ref and ref in seen_refs) or (not ref and name.lower() == winning_name_norm):
            continue
        cand_match = cand_by_ref.get(ref) if ref else None
        addr = item.get("address") or (cand_match.get("address") if cand_match else None)
        lat_v = item.get("lat") if item.get("lat") is not None else (cand_match.get("lat") if cand_match else None)
        lng_v = item.get("lng") if item.get("lng") is not None else (cand_match.get("lng") if cand_match else None)
        cleaned.append(
            {
                "option_index": len(cleaned) + 2,
                "place_name": name,
                "place_ref_id": ref or name,
                "category": item.get("category")
                or (stop.category.value if hasattr(stop.category, "value") else str(stop.category or StopCategory.OTHER.value)),
                "estimated_cost": float(item.get("estimated_cost") or 0.0),
                "distance_km": _dist(lat_v, lng_v, item.get("distance_km")),
                "address": addr,
                "lat": float(lat_v) if lat_v is not None else None,
                "lng": float(lng_v) if lng_v is not None else None,
            }
        )
        if ref:
            seen_refs.add(ref)

    if len(cleaned) < max_backups:
        for cand in raw_cands:
            if len(cleaned) >= max_backups:
                break
            ref = str(cand.get("place_ref_id") or "").strip()
            name = str(cand.get("place_name") or "").strip()
            if not ref or not name or ref in seen_refs or name.lower() == winning_name_norm:
                continue
            if not _is_valid_grounded_ref_id(ref, stop.category):
                continue
            lat_v = cand.get("lat")
            lng_v = cand.get("lng")
            cleaned.append(
                {
                    "option_index": len(cleaned) + 2,
                    "place_name": name,
                    "place_ref_id": ref,
                    "category": cand.get("category")
                    or (stop.category.value if hasattr(stop.category, "value") else str(stop.category or StopCategory.OTHER.value)),
                    "estimated_cost": float(cand.get("estimated_cost") or 0.0),
                    "distance_km": _dist(lat_v, lng_v, cand.get("distance_km")),
                    "address": cand.get("address"),
                    "lat": float(lat_v) if lat_v is not None else None,
                    "lng": float(lng_v) if lng_v is not None else None,
                }
            )
            seen_refs.add(ref)

    for idx, entry in enumerate(cleaned[:3], start=2):
        entry["option_index"] = idx
    stop.backup_options = cleaned[:3]


class AgentPlanPersistenceService:
    """Writes validated AI Agent drafts, curated stops, adaptations, and replies to `core.*`."""

    @staticmethod
    async def _resolve_or_create_plan(
        db: AsyncSession,
        event_id: str,
        state: AgentState,
        *,
        plan_id: Optional[str] = None,
    ) -> Plan:
        """Load `plan_id` or the latest active plan for `event_id`, creating v1 if missing."""
        if plan_id:
            res = await db.execute(
                select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
            )
            plan = res.scalar_one_or_none()
            if plan is not None:
                return plan

        active_res = await db.execute(
            select(Plan)
            .where(Plan.event_id == event_id, Plan.is_active.is_(True))
            .order_by(Plan.version_number.desc())
            .limit(1)
        )
        plan = active_res.scalar_one_or_none()
        if plan is not None:
            return plan

        max_res = await db.execute(
            select(func.max(Plan.version_number)).where(Plan.event_id == event_id)
        )
        next_version = int(max_res.scalar_one_or_none() or 0) + 1
        now = datetime.now(timezone.utc)
        explicit_title = str((state.user_desires or {}).get("macro_plan_title") or "").strip()
        fallback_title = (
            explicit_title
            or (f"{state.destination} · Khung lịch trình" if state.destination else "Khung lịch trình chuyến đi")
        )
        new_plan = Plan(
            id=str(uuid.uuid4()),
            event_id=event_id,
            version_number=next_version,
            title=fallback_title[:200],
            status=PlanStatus.INITIAL,
            is_ai_generated=True,
            is_active=True,
            total_budget=(
                float(state.budget_breakdown.total_budget)
                if state.budget_breakdown is not None
                else float(state.running_cost) if state.running_cost > Decimal("0") else None
            ),
            created_at=now,
        )
        db.add(new_plan)
        await db.flush()
        return new_plan

    @staticmethod
    def _build_proposal_from_roadmap(
        plan: Plan,
        destination: Optional[str] = None,
        existing_proposal: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        roadmap = list(plan.macro_roadmap or [])
        if not roadmap:
            return None
        prev_days_by_num = {
            int(d.get("day")): d
            for d in (existing_proposal.get("daysOverview") or [])
            if isinstance(d, dict) and d.get("day") is not None
        } if isinstance(existing_proposal, dict) else {}

        days_overview: List[Dict[str, Any]] = []
        for idx, raw in enumerate(roadmap, start=1):
            if not isinstance(raw, dict):
                continue
            day_num = int(raw.get("day") or raw.get("day_number") or idx)
            theme_text = str(raw.get("theme") or raw.get("title") or f"Chủ đề Ngày {day_num}").strip()
            desc_text = str(
                raw.get("summary") or raw.get("description") or raw.get("main_mission") or f"Lịch trình trọng tâm cho Ngày {day_num}."
            ).strip()
            prev_day = prev_days_by_num.get(day_num)
            raw_opts = raw.get("theme_options") if isinstance(raw.get("theme_options"), list) else []
            theme_options: List[Dict[str, Any]] = []
            if raw_opts:
                for o_idx, opt in enumerate(raw_opts, start=1):
                    if not isinstance(opt, dict):
                        continue
                    opt_id = str(opt.get("id") or f"ai-d{day_num}-opt{o_idx}")
                    theme_options.append(
                        {
                            "id": opt_id,
                            "themeTitle": str(opt.get("theme_title") or opt.get("themeTitle") or opt.get("theme") or theme_text),
                            "mainMission": str(opt.get("main_mission") or opt.get("mainMission") or opt.get("summary") or desc_text),
                            "votes": list(opt.get("votes") or []),
                            "dislikes": list(opt.get("dislikes") or []),
                        }
                    )
            else:
                prev_opts = prev_day.get("themeOptions") if isinstance(prev_day, dict) and isinstance(prev_day.get("themeOptions"), list) else []
                if prev_opts:
                    theme_options = [dict(o) for o in prev_opts if isinstance(o, dict)]
                else:
                    theme_options = [
                        {
                            "id": f"ai-d{day_num}-opt1",
                            "themeTitle": theme_text,
                            "mainMission": desc_text,
                            "votes": [],
                            "dislikes": [],
                        }
                    ]
            days_overview.append(
                {
                    "day": day_num,
                    "title": f"Ngày {day_num} · {theme_text}",
                    "desc": desc_text,
                    "selectedThemeId": (
                        prev_day.get("selectedThemeId")
                        if isinstance(prev_day, dict) and prev_day.get("selectedThemeId")
                        else theme_options[0]["id"]
                    ),
                    "themeOptions": theme_options,
                }
            )

        highlights = [
            f"{d['title']} — {d['desc']}" if d.get("desc") else d["title"]
            for d in days_overview
        ]
        budget_str = "Theo ngân sách nhóm"
        if plan.total_budget is not None and float(plan.total_budget) > 0:
            budget_str = AgentPlanPersistenceService._format_vnd_compact(
                Decimal(str(plan.total_budget))
            )
        clean_existing_title = (
            str((existing_proposal or {}).get("title") or "").replace("(AI Draft)", "").strip()
        )
        clean_plan_title = str(plan.title or "").replace("(AI Draft)", "").strip()
        return {
            "key": "A",
            "title": clean_existing_title
            or clean_plan_title
            or (f"{destination} · Lộ trình đề xuất" if destination else "Lộ trình đề xuất"),
            "tag": (existing_proposal or {}).get("tag") or "TripMate AI · Đề xuất",
            "estCost": (existing_proposal or {}).get("estCost") or budget_str,
            "vibe": (existing_proposal or {}).get("vibe")
            or f"{len(days_overview)} ngày · Đã kiểm duyệt ngân sách & nhịp độ",
            "stopsCount": max(len(days_overview) * 3, 3),
            "highlights": highlights,
            "daysOverview": days_overview,
            "votes": list((existing_proposal or {}).get("votes") or []),
            "dislikes": list((existing_proposal or {}).get("dislikes") or []),
        }

    @staticmethod
    async def sync_macro_draft_to_plan(
        db: AsyncSession,
        event_id: str,
        state: AgentState,
        *,
        plan_id: Optional[str] = None,
    ) -> Plan:
        """Persist Phase 1 `daily_themes` and budget ceiling onto `core.plans.macro_roadmap`."""
        plan = await AgentPlanPersistenceService._resolve_or_create_plan(
            db, event_id, state, plan_id=plan_id
        )
        roadmap_items: List[Dict[str, Any]] = []
        for t in state.daily_themes:
            dumped = t.model_dump(mode="json")
            dumped["theme_options"] = [
                {
                    "id": f"ai-d{t.day}-opt1",
                    "theme_title": t.theme,
                    "main_mission": t.summary or f"Lịch trình trọng tâm cho Ngày {t.day}.",
                    "votes": [],
                    "dislikes": [],
                }
            ]
            roadmap_items.append(dumped)
        plan.macro_roadmap = roadmap_items
        plan.is_ai_generated = True
        explicit_macro_title = str((state.user_desires or {}).get("macro_plan_title") or "").strip()
        current_title = str(plan.title or "").strip()
        is_generic_title = (
            not current_title
            or "(AI Draft)" in current_title
            or current_title in ("AI Itinerary Draft", "Khung lịch trình chuyến đi")
            or current_title.endswith("· Khung lịch trình")
            or current_title.endswith(" Itinerary")
        )
        if explicit_macro_title:
            plan.title = explicit_macro_title[:200]
        elif is_generic_title and state.daily_themes:
            first_theme = str(state.daily_themes[0].theme or "").strip()
            if first_theme:
                dest_prefix = str(state.destination or "").strip()
                if dest_prefix and dest_prefix.lower() not in first_theme.lower():
                    plan.title = f"{dest_prefix} · {first_theme}"[:200]
                else:
                    plan.title = first_theme[:200]
        elif "(AI Draft)" in current_title:
            plan.title = current_title.replace("(AI Draft)", "").strip() or "Khung lịch trình chuyến đi"
        if state.budget_breakdown is not None:
            plan.total_budget = float(state.budget_breakdown.total_budget)
        elif state.running_cost > Decimal("0"):
            plan.total_budget = float(state.running_cost)
        try:
            rls_res = await db.execute(
                select(RoomLiveState).where(RoomLiveState.event_id == event_id)
            )
            rls = rls_res.scalar_one_or_none()
            if rls is not None:
                if not rls.plan_stage or rls.plan_stage == "empty":
                    rls.plan_stage = "proposals"
                existing_props = [
                    dict(p) for p in (rls.proposals_json or []) if isinstance(p, dict)
                ]
                existing_a = next((p for p in existing_props if p.get("key") == "A"), None)
                prop_a = AgentPlanPersistenceService._build_proposal_from_roadmap(
                    plan, destination=state.destination, existing_proposal=existing_a
                )
                if prop_a is not None:
                    rls.proposals_json = [
                        prop_a,
                        *[p for p in existing_props if p.get("key") != "A"],
                    ]
                rls.updated_at = datetime.now(timezone.utc)
        except Exception:
            pass
        await db.commit()
        return plan

    @staticmethod
    async def _assert_stage1_group_readiness(
        db: AsyncSession,
        event_id: str,
        rls: RoomLiveState,
    ) -> None:
        """Block Stage 1 ('empty') -> Stage 2 ('proposals') transition until N/N members are ready (Issue 67)."""
        if (rls.plan_stage or "empty") not in ("", "empty"):
            return
        member_rows = (
            await db.execute(
                select(EventMember, User)
                .outerjoin(User, EventMember.user_id == User.id)
                .where(EventMember.event_id == event_id)
            )
        ).all()
        if not member_rows:
            return
        ready_map = (
            rls.ready_members_json
            if isinstance(rls.ready_members_json, dict)
            else {}
        )
        unready_names = [
            (getattr(user, "full_name", None) if user is not None else None)
            or "Thành viên"
            for em, user in member_rows
            if not bool(ready_map.get(em.user_id, False))
        ]
        if unready_names:
            names_str = ", ".join(unready_names)
            raise ValueError(
                f"Chưa thể tạo hướng đi ở giai đoạn 'Chủ đề & Hướng đi' vì vẫn còn "
                f"{len(unready_names)}/{len(member_rows)} thành viên chưa bấm "
                f"'Xác nhận sẵn sàng' ({names_str}). Hãy nhắc thành viên bấm "
                f"'Xác nhận sẵn sàng' và nhấn 'Gọi @TripMate tìm & tính ngày giờ' trước."
            )

    @staticmethod
    async def upsert_macro_proposal_in_room(
        db: AsyncSession,
        event_id: str,
        *,
        title: str,
        vibe: str,
        tag: Optional[str] = None,
        est_cost: Optional[str] = None,
        daily_themes: Optional[List[Dict[str, Any]]] = None,
        proposal_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Append or update a votable macro direction option in Phần 1 · Hướng đi tổng thể (Issue 45)."""
        ev_res = await db.execute(select(Event).where(Event.id == event_id))
        event = ev_res.scalar_one_or_none()
        if event is None:
            raise ValueError(f"Event room '{event_id}' not found.")
        if event.macro_locked or event.final_locked:
            raise ValueError(
                "Cannot add or edit macro proposals because the macro plan is already locked by the Host."
            )

        plan_res = await db.execute(
            select(Plan)
            .where(Plan.event_id == event_id)
            .order_by(Plan.is_active.desc(), Plan.version_number.desc())
            .limit(1)
        )
        plan = plan_res.scalar_one_or_none()

        rls_res = await db.execute(
            select(RoomLiveState).where(RoomLiveState.event_id == event_id)
        )
        rls = rls_res.scalar_one_or_none()
        if rls is None:
            raise ValueError(f"RoomLiveState for event '{event_id}' not found.")
        await AgentPlanPersistenceService._assert_stage1_group_readiness(db, event_id, rls)

        proposals: List[Dict[str, Any]] = [
            dict(p) for p in (rls.proposals_json or []) if isinstance(p, dict) and p.get("key")
        ]
        # Seed Option A from active plan.macro_roadmap if proposals_json has not been seeded yet
        if not proposals and plan is not None and plan.macro_roadmap:
            seeded_a = AgentPlanPersistenceService._build_proposal_from_roadmap(
                plan, destination=event.destination
            )
            if seeded_a is not None:
                proposals.append(seeded_a)

        clean_key = (proposal_key or "").strip().upper()
        if not clean_key or clean_key == "NEW":
            used_keys = {str(p.get("key", "")).upper() for p in proposals}
            for candidate_letter in ("A", "B", "C", "D", "E", "F"):
                if candidate_letter not in used_keys:
                    clean_key = candidate_letter
                    break
            else:
                clean_key = f"P{len(proposals) + 1}"

        existing_idx = next(
            (i for i, p in enumerate(proposals) if str(p.get("key", "")).upper() == clean_key),
            None,
        )
        existing = proposals[existing_idx] if existing_idx is not None else {}

        # Build daysOverview from daily_themes (or inherit structure from existing/Option A)
        days_overview: List[Dict[str, Any]] = []
        if daily_themes:
            for idx, dt in enumerate(daily_themes, start=1):
                if not isinstance(dt, dict):
                    continue
                day_num = int(dt.get("day") or dt.get("day_number") or idx)
                theme_title = str(
                    dt.get("theme") or dt.get("theme_title") or dt.get("title") or f"Chủ đề Ngày {day_num}"
                ).strip()
                mission = str(
                    dt.get("summary") or dt.get("main_mission") or dt.get("desc") or f"Lịch trình trọng tâm cho Ngày {day_num}."
                ).strip()
                opt_id = f"{clean_key.lower()}-d{day_num}-opt1"
                days_overview.append(
                    {
                        "day": day_num,
                        "title": f"Ngày {day_num} · {theme_title}",
                        "desc": mission,
                        "selectedThemeId": opt_id,
                        "themeOptions": [
                            {
                                "id": opt_id,
                                "themeTitle": theme_title,
                                "mainMission": mission,
                                "votes": [],
                                "dislikes": [],
                            }
                        ],
                    }
                )
        elif existing.get("daysOverview"):
            days_overview = [dict(d) for d in existing["daysOverview"] if isinstance(d, dict)]
        elif proposals and proposals[0].get("daysOverview"):
            # Clone day skeleton so Phần 2 still renders cleanly when switching to this direction
            for d in proposals[0]["daysOverview"]:
                if not isinstance(d, dict):
                    continue
                day_num = int(d.get("day") or 1)
                base_title = str(d.get("title") or f"Ngày {day_num}").replace(f"Ngày {day_num} · ", "")
                base_desc = str(d.get("desc") or "")
                opt_id = f"{clean_key.lower()}-d{day_num}-opt1"
                days_overview.append(
                    {
                        "day": day_num,
                        "title": f"Ngày {day_num} · {base_title}",
                        "desc": base_desc,
                        "selectedThemeId": opt_id,
                        "themeOptions": [
                            {
                                "id": opt_id,
                                "themeTitle": base_title,
                                "mainMission": base_desc,
                                "votes": [],
                                "dislikes": [],
                            }
                        ],
                    }
                )

        highlights = [
            f"{d['title']} — {d['desc']}" if d.get("desc") else d["title"]
            for d in days_overview
        ] or [vibe.strip()]

        default_cost = (
            est_cost.strip()
            if isinstance(est_cost, str) and est_cost.strip()
            else existing.get("estCost")
            or (proposals[0].get("estCost") if proposals else None)
            or (
                AgentPlanPersistenceService._format_vnd_compact(Decimal(str(plan.total_budget)))
                if plan is not None and plan.total_budget and float(plan.total_budget) > 0
                else "Theo ngân sách nhóm"
            )
        )

        new_entry: Dict[str, Any] = {
            "key": clean_key,
            "title": title.strip()[:255],
            "tag": (tag.strip() if isinstance(tag, str) and tag.strip() else existing.get("tag") or "@TripMate AI đề xuất")[:120],
            "estCost": default_cost,
            "vibe": vibe.strip()[:500],
            "stopsCount": max(len(days_overview) * 3, 3),
            "highlights": highlights,
            "daysOverview": days_overview,
            "votes": list(existing.get("votes") or []),
            "dislikes": list(existing.get("dislikes") or []),
        }

        if existing_idx is not None:
            proposals[existing_idx] = new_entry
            action = "updated"
        else:
            proposals.append(new_entry)
            action = "added"

        roadmap_sync = _serialize_days_overview_to_roadmap(days_overview)

        # Issue 58: Automatically create an active draft Plan (v1 INITIAL) when upsert_macro_proposal
        # runs from chat on a room that has no Plan record yet, so Host Macro Lock always has a real plan_id.
        if plan is None:
            plan = Plan(
                id=str(uuid.uuid4()),
                event_id=event_id,
                version_number=1,
                title=new_entry["title"],
                status=PlanStatus.INITIAL,
                is_ai_generated=True,
                is_active=True,
                total_budget=(
                    float(event.total_budget) if event.total_budget is not None else None
                ),
                macro_roadmap=roadmap_sync or None,
                created_at=datetime.now(timezone.utc),
            )
            db.add(plan)
            await db.flush()
        elif clean_key == "A" and roadmap_sync and (daily_themes or not plan.macro_roadmap):
            plan.macro_roadmap = roadmap_sync

        rls.proposals_json = list(proposals)
        if not rls.plan_stage or rls.plan_stage == "empty":
            rls.plan_stage = "proposals"
        rls.updated_at = datetime.now(timezone.utc)
        await db.commit()
        return {
            "action": action,
            "proposal_key": clean_key,
            "proposals": proposals,
            "proposals_count": len(proposals),
            "plan_id": plan.id,
            "plan_stage": rls.plan_stage,
        }

    @staticmethod
    async def upsert_day_theme_option_in_room(
        db: AsyncSession,
        event_id: str,
        *,
        day_number: int,
        theme_title: str,
        main_mission: Optional[str] = None,
        proposal_key: Optional[str] = None,
        replace_option_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Append or update a votable theme option under Phần 2 · Chủ đề từng ngày (Issue 45)."""
        if day_number < 1 or day_number > 30:
            raise ValueError("day_number must be between 1 and 30.")
        clean_title = theme_title.strip()[:255]
        if not clean_title:
            raise ValueError("theme_title must be non-empty.")
        clean_mission = (
            main_mission.strip()[:500]
            if isinstance(main_mission, str) and main_mission.strip()
            else f"Trọng tâm Ngày {day_number}: {clean_title}."
        )

        ev_res = await db.execute(select(Event).where(Event.id == event_id))
        event = ev_res.scalar_one_or_none()
        if event is None:
            raise ValueError(f"Event room '{event_id}' not found.")
        if event.macro_locked or event.final_locked:
            raise ValueError(
                "Cannot add or edit day themes because the macro plan is already locked by the Host."
            )

        plan_res = await db.execute(
            select(Plan)
            .where(Plan.event_id == event_id)
            .order_by(Plan.is_active.desc(), Plan.version_number.desc())
            .limit(1)
        )
        plan = plan_res.scalar_one_or_none()

        rls_res = await db.execute(
            select(RoomLiveState).where(RoomLiveState.event_id == event_id)
        )
        rls = rls_res.scalar_one_or_none()
        if rls is None:
            raise ValueError(f"RoomLiveState for event '{event_id}' not found.")
        await AgentPlanPersistenceService._assert_stage1_group_readiness(db, event_id, rls)

        proposals: List[Dict[str, Any]] = [
            dict(p) for p in (rls.proposals_json or []) if isinstance(p, dict) and p.get("key")
        ]
        if not proposals and plan is not None and plan.macro_roadmap:
            seeded_a = AgentPlanPersistenceService._build_proposal_from_roadmap(
                plan, destination=event.destination
            )
            if seeded_a is not None:
                proposals.append(seeded_a)

        if not proposals:
            raise ValueError(
                "No macro proposal exists yet in this room. Create a macro proposal first before adding day themes."
            )

        target_key = (proposal_key or "A").strip().upper()
        prop_idx = next(
            (i for i, p in enumerate(proposals) if str(p.get("key", "")).upper() == target_key),
            0,
        )
        prop = dict(proposals[prop_idx])
        resolved_key = str(prop.get("key") or "A").upper()
        days_overview: List[Dict[str, Any]] = [
            dict(d) for d in (prop.get("daysOverview") or []) if isinstance(d, dict)
        ]

        day_idx = next(
            (i for i, d in enumerate(days_overview) if int(d.get("day") or 0) == day_number),
            None,
        )
        if day_idx is None:
            new_opt_id = f"{resolved_key.lower()}-d{day_number}-opt1"
            days_overview.append(
                {
                    "day": day_number,
                    "title": f"Ngày {day_number} · {clean_title}",
                    "desc": clean_mission,
                    "selectedThemeId": new_opt_id,
                    "themeOptions": [
                        {
                            "id": new_opt_id,
                            "themeTitle": clean_title,
                            "mainMission": clean_mission,
                            "votes": [],
                            "dislikes": [],
                        }
                    ],
                }
            )
            days_overview.sort(key=lambda d: int(d.get("day") or 1))
            option_id = new_opt_id
            action = "added"
        else:
            day_obj = dict(days_overview[day_idx])
            opts: List[Dict[str, Any]] = [
                dict(o) for o in (day_obj.get("themeOptions") or []) if isinstance(o, dict)
            ]
            if not opts:
                base_title = str(day_obj.get("title") or f"Chủ đề Ngày {day_number}").replace(
                    f"Ngày {day_number} · ", ""
                )
                opts.append(
                    {
                        "id": f"{resolved_key.lower()}-d{day_number}-opt1",
                        "themeTitle": base_title,
                        "mainMission": str(day_obj.get("desc") or ""),
                        "votes": [],
                        "dislikes": [],
                    }
                )

            if replace_option_id:
                rep_idx = next(
                    (i for i, o in enumerate(opts) if str(o.get("id")) == replace_option_id),
                    None,
                )
                if rep_idx is None:
                    raise ValueError(f"Theme option '{replace_option_id}' not found on Day {day_number}.")
                opts[rep_idx] = {
                    **opts[rep_idx],
                    "themeTitle": clean_title,
                    "mainMission": clean_mission,
                }
                option_id = str(opts[rep_idx]["id"])
                action = "updated"
            else:
                # Issue 57: Prevent appending exact duplicate day theme titles (normalized) on the same day.
                normalized_new = _normalize_theme_title(clean_title)
                duplicate_opt = next(
                    (
                        o
                        for o in opts
                        if _normalize_theme_title(o.get("themeTitle") or o.get("theme_title"))
                        == normalized_new
                    ),
                    None,
                )
                if duplicate_opt is not None:
                    dup_id = str(duplicate_opt.get("id") or "")
                    raise ValueError(
                        f"Theme option '{clean_title}' already exists on Day {day_number} "
                        f"(option_id='{dup_id}'). Propose a genuinely distinct alternative theme "
                        f"for group voting, or pass replace_option_id='{dup_id}' to update it."
                    )
                existing_ids = {str(o.get("id")) for o in opts}
                seq = len(opts) + 1
                option_id = f"{resolved_key.lower()}-d{day_number}-opt{seq}"
                while option_id in existing_ids:
                    seq += 1
                    option_id = f"{resolved_key.lower()}-d{day_number}-opt{seq}"
                opts.append(
                    {
                        "id": option_id,
                        "themeTitle": clean_title,
                        "mainMission": clean_mission,
                        "votes": [],
                        "dislikes": [],
                    }
                )
                action = "added"

            day_obj["themeOptions"] = opts
            if not day_obj.get("selectedThemeId"):
                day_obj["selectedThemeId"] = opts[0]["id"]
            days_overview[day_idx] = day_obj

        prop["daysOverview"] = days_overview
        proposals[prop_idx] = prop

        # Issue 58 safeguard: If a legacy proposal existed without a Plan row yet, create one cleanly.
        if plan is None:
            plan = Plan(
                id=str(uuid.uuid4()),
                event_id=event_id,
                version_number=1,
                title=str(prop.get("title") or event.name or "AI Itinerary Draft")[:255],
                status=PlanStatus.INITIAL,
                is_ai_generated=True,
                is_active=True,
                total_budget=(
                    float(event.total_budget) if event.total_budget is not None else None
                ),
                macro_roadmap=_serialize_days_overview_to_roadmap(days_overview) or None,
                created_at=datetime.now(timezone.utc),
            )
            db.add(plan)
            await db.flush()
        elif resolved_key == "A":
            roadmap = [dict(r) for r in (plan.macro_roadmap or []) if isinstance(r, dict)]
            target_day_obj = next(
                (d for d in days_overview if int(d.get("day") or 0) == day_number),
                None,
            )
            if target_day_obj is not None:
                serialized_opts = [
                    {
                        "id": o.get("id"),
                        "theme_title": o.get("themeTitle"),
                        "main_mission": o.get("mainMission"),
                        "votes": list(o.get("votes") or []),
                        "dislikes": list(o.get("dislikes") or []),
                    }
                    for o in (target_day_obj.get("themeOptions") or [])
                ]
                rm_idx = next(
                    (
                        i
                        for i, item in enumerate(roadmap)
                        if int(item.get("day") or item.get("day_number") or 0) == day_number
                    ),
                    None,
                )
                if rm_idx is not None:
                    roadmap[rm_idx]["theme_options"] = serialized_opts
                else:
                    roadmap.append(
                        {
                            "day": day_number,
                            "theme": clean_title,
                            "summary": clean_mission,
                            "theme_options": serialized_opts,
                        }
                    )
                plan.macro_roadmap = list(roadmap)

        rls.proposals_json = list(proposals)
        if not rls.plan_stage or rls.plan_stage == "empty":
            rls.plan_stage = "proposals"
        rls.updated_at = datetime.now(timezone.utc)
        await db.commit()
        return {
            "action": action,
            "proposal_key": resolved_key,
            "day_number": day_number,
            "option_id": option_id,
            "theme_title": clean_title,
            "proposals": proposals,
            "plan_id": plan.id if plan is not None else None,
            "plan_stage": rls.plan_stage,
        }

    @staticmethod
    async def add_stop_candidate_option_in_room(
        db: AsyncSession,
        event_id: str,
        *,
        place_name: str,
        place_ref_id: str,
        category: Optional[str] = None,
        address: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        estimated_cost: Optional[float] = None,
        reason: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        duration_minutes: Optional[int] = None,
        stop_id: Optional[str] = None,
        target_place_ref_id: Optional[str] = None,
        target_place_name: Optional[str] = None,
        day_number: Optional[int] = None,
        order_index: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Insert a verified alternative place into a stop's candidate_options before final_locked (Issue 45)."""
        ev_res = await db.execute(select(Event).where(Event.id == event_id))
        event = ev_res.scalar_one_or_none()
        if event is None:
            raise ValueError(f"Event room '{event_id}' not found.")
        if not event.macro_locked:
            raise ValueError(
                "Cannot add stop candidates yet because the macro plan has not been locked by the Host."
            )
        if event.final_locked:
            raise ValueError(
                "Cannot add stop candidates because the itinerary is already final-locked."
            )

        plan_res = await db.execute(
            select(Plan)
            .where(Plan.event_id == event_id)
            .order_by(Plan.is_active.desc(), Plan.version_number.desc())
            .limit(1)
        )
        plan = plan_res.scalar_one_or_none()
        if plan is None:
            raise ValueError("No active plan found for this event.")
        if plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
            raise ValueError("Cannot add stop candidates on a finalized or ongoing plan.")

        stops_rows = (
            await db.execute(
                select(PlanStop)
                .where(
                    PlanStop.plan_id == plan.id,
                    PlanStop.stop_status.not_in(_INACTIVE_STOP_STATUSES),
                )
                .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
            )
        ).scalars().all()
        if not stops_rows:
            raise ValueError("No curated stops exist yet in this plan.")

        target_stop: Optional[PlanStop] = None
        if stop_id:
            target_stop = next((s for s in stops_rows if s.id == stop_id), None)
        if target_stop is None and target_place_ref_id:
            target_stop = next(
                (s for s in stops_rows if s.place_ref_id == target_place_ref_id), None
            )
        if target_stop is None and day_number is not None and order_index is not None:
            target_stop = next(
                (
                    s
                    for s in stops_rows
                    if s.day_number == day_number and s.order_index == order_index
                ),
                None,
            )
        if target_stop is None and target_place_name:
            needle = target_place_name.strip().lower()
            target_stop = next(
                (s for s in stops_rows if needle in (s.place_name or "").lower()),
                None,
            )
        if target_stop is None:
            raise ValueError(
                "Could not identify the target stop. Specify stop_id, target_place_ref_id, "
                "target_place_name, or (day_number, order_index)."
            )

        options: List[Dict[str, Any]] = [
            dict(c) for c in (target_stop.candidate_options or []) if isinstance(c, dict)
        ]
        if not options and target_stop.place_name:
            orig_id = f"orig_{str(target_stop.id)[:8]}"
            orig_cat = (
                target_stop.category.value
                if hasattr(target_stop.category, "value")
                else str(target_stop.category or StopCategory.OTHER.value)
            )
            options.append(
                {
                    "candidate_id": orig_id,
                    "place_name": target_stop.place_name,
                    "place_ref_id": target_stop.place_ref_id or orig_id,
                    "category": orig_cat,
                    "address": target_stop.address,
                    "lat": float(target_stop.lat) if target_stop.lat is not None else None,
                    "lng": float(target_stop.lng) if target_stop.lng is not None else None,
                    "estimated_cost": float(target_stop.estimated_cost)
                    if target_stop.estimated_cost is not None
                    else 0.0,
                    "description": target_stop.note,
                    "votes": [],
                }
            )

        cand_id = f"cand_{uuid.uuid4().hex[:8]}"
        cat_val = (
            category.strip().upper()
            if isinstance(category, str) and category.strip().upper() in StopCategory._value2member_map_
            else (
                target_stop.category.value
                if hasattr(target_stop.category, "value")
                else StopCategory.OTHER.value
            )
        )
        new_cand_entry: Dict[str, Any] = {
            "candidate_id": cand_id,
            "place_name": place_name.strip()[:255],
            "place_ref_id": place_ref_id.strip()[:255],
            "category": cat_val,
            "address": address.strip()[:500] if isinstance(address, str) and address.strip() else None,
            "lat": float(lat) if lat is not None else None,
            "lng": float(lng) if lng is not None else None,
            "estimated_cost": float(estimated_cost) if estimated_cost is not None and estimated_cost >= 0 else 0.0,
            "description": reason.strip()[:500] if isinstance(reason, str) and reason.strip() else None,
            "votes": [],
        }
        if start_time is not None:
            new_cand_entry["start_time"] = _to_vn_aware(start_time).isoformat(timespec="seconds")
        if end_time is not None:
            new_cand_entry["end_time"] = _to_vn_aware(end_time).isoformat(timespec="seconds")
        if duration_minutes is not None and int(duration_minutes) > 0:
            new_cand_entry["duration_minutes"] = int(duration_minutes)
        elif start_time is not None and end_time is not None and end_time > start_time:
            new_cand_entry["duration_minutes"] = max(
                1, int(round((_to_vn_aware(end_time) - _to_vn_aware(start_time)).total_seconds() / 60))
            )
        options.append(new_cand_entry)
        target_stop.candidate_options = list(options)
        # Issue 65: Before final_locked, adding a new candidate to an already-confirmed stop
        # automatically reopens it to VOTING_OPEN so the UI expands all options for voting & re-confirmation.
        reopened = False
        if not event.final_locked and target_stop.stop_status == StopStatus.SELECTED_AFTER_VOTE:
            target_stop.stop_status = StopStatus.VOTING_OPEN
            target_stop.locked_at = None
            reopened = True
        await db.commit()
        return {
            "plan_id": plan.id,
            "stop_id": target_stop.id,
            "day_number": target_stop.day_number,
            "order_index": target_stop.order_index,
            "overview_role": get_overview_role(target_stop.metadata_),
            "target_place_name": target_stop.place_name,
            "added_candidate_id": cand_id,
            "place_name": place_name.strip()[:255],
            "candidates_count": len(options),
            "reopened": reopened,
            "stop_status": (
                target_stop.stop_status.value
                if hasattr(target_stop.stop_status, "value")
                else str(target_stop.stop_status)
            ),
        }

    @staticmethod
    async def insert_plan_stop_in_room(
        db: AsyncSession,
        event_id: str,
        new_stop_dto: PlaceStopDTO,
        *,
        plan_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Insert a new VOTING_OPEN PlanStop into a non-overlapping gap and re-index the day chronologically (Issue 64)."""
        ev_res = await db.execute(select(Event).where(Event.id == event_id))
        event = ev_res.scalar_one_or_none()
        if event is None:
            raise ValueError(f"Event room '{event_id}' not found.")
        if not event.macro_locked:
            raise ValueError(
                "Cannot insert a new stop before the macro plan is locked by the Host."
            )
        if event.final_locked:
            raise ValueError(
                "Cannot insert a new stop because the itinerary is already final-locked."
            )

        if plan_id:
            plan_res = await db.execute(
                select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
            )
        else:
            plan_res = await db.execute(
                select(Plan)
                .where(Plan.event_id == event_id)
                .order_by(Plan.is_active.desc(), Plan.version_number.desc())
                .limit(1)
            )
        plan = plan_res.scalar_one_or_none()
        if plan is None:
            raise ValueError("No active plan found for this event.")
        if plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
            raise ValueError("Cannot insert a stop on a finalized or ongoing plan.")

        all_active_stops = list(
            (
                await db.execute(
                    select(PlanStop)
                    .where(
                        PlanStop.plan_id == plan.id,
                        PlanStop.stop_status.not_in(_INACTIVE_STOP_STATUSES),
                    )
                    .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
                )
            )
            .scalars()
            .all()
        )

        # Trip-wide cross-day place_ref_id uniqueness
        dup = next(
            (
                s
                for s in all_active_stops
                if s.place_ref_id and s.place_ref_id == new_stop_dto.place_ref_id
            ),
            None,
        )
        if dup is not None:
            raise ValueError(
                f"Venue '{new_stop_dto.place_name}' ({new_stop_dto.place_ref_id}) is already scheduled "
                f"on Day {dup.day_number} (Stop #{dup.order_index}). Pick a distinct real venue."
            )

        day_num = int(new_stop_dto.day_number or 1)
        same_day_stops = [s for s in all_active_stops if int(s.day_number or 1) == day_num]
        _check_stop_time_non_overlap(
            new_stop_dto.start_time,
            new_stop_dto.end_time,
            same_day_stops,
            day_number=day_num,
        )

        used_place_ids = {s.place_ref_id for s in all_active_stops if s.place_ref_id}
        create_dto = new_stop_dto.to_plan_stop_create()
        ensured_candidates = ensure_real_candidate_options(
            new_stop_dto,
            excluded_place_ref_ids=used_place_ids,
        )
        if not ensured_candidates:
            ensured_candidates = [
                CandidateOption(
                    candidate_id=f"cand-d{day_num}-{uuid.uuid4().hex[:6]}-1",
                    place_name=new_stop_dto.place_name,
                    place_ref_id=new_stop_dto.place_ref_id,
                    category=new_stop_dto.category,
                    address=new_stop_dto.address,
                    lat=new_stop_dto.lat,
                    lng=new_stop_dto.lng,
                    estimated_cost=float(new_stop_dto.estimated_cost or Decimal("0")),
                    distance_km=0.0,
                    description=new_stop_dto.note,
                    votes=[],
                )
            ]
        ensured_backups = ensure_real_backup_options(
            new_stop_dto.model_copy(update={"candidate_options": ensured_candidates}),
            excluded_place_ref_ids=used_place_ids,
        )

        db_stop = PlanStop(
            id=str(uuid.uuid4()),
            plan_id=plan.id,
            day_number=day_num,
            stop_date=create_dto.stop_date,
            time_slot=create_dto.time_slot,
            order_index=len(same_day_stops) + 1,
            place_name=create_dto.place_name,
            place_ref_id=create_dto.place_ref_id,
            address=create_dto.address,
            lat=create_dto.lat,
            lng=create_dto.lng,
            category=create_dto.category,
            start_time=create_dto.start_time,
            end_time=create_dto.end_time,
            duration_minutes=create_dto.duration_minutes,
            estimated_cost=create_dto.estimated_cost,
            transport_mode=create_dto.transport_mode,
            transit_duration_minutes=create_dto.transit_duration_minutes,
            transit_distance_km=create_dto.transit_distance_km,
            transit_cost=create_dto.transit_cost,
            stop_status=StopStatus.VOTING_OPEN,
            is_initial_stop=True,
            is_finalized_stop=False,
            recommended_dishes=[
                d.model_dump(mode="json") for d in new_stop_dto.recommended_dishes
            ],
            candidate_options=[c.model_dump(mode="json") for c in ensured_candidates],
            selected_candidate_id=None,
            backup_options=[b.model_dump(mode="json") for b in ensured_backups],
            note=create_dto.note,
            metadata_=create_dto.metadata_,
        )
        db.add(db_stop)

        sorted_day_stops = _reindex_day_stops_chronologically([*same_day_stops, db_stop])

        try:
            rls_res = await db.execute(
                select(RoomLiveState).where(RoomLiveState.event_id == event_id)
            )
            rls = rls_res.scalar_one_or_none()
            if rls is not None and rls.plan_stage in (None, "", "empty", "proposals"):
                rls.plan_stage = "detailed"
                rls.updated_at = datetime.now(timezone.utc)
        except Exception:
            pass

        await db.commit()
        return {
            "plan_id": plan.id,
            "stop_id": db_stop.id,
            "day_number": day_num,
            "order_index": db_stop.order_index,
            "slot_title": (
                (db_stop.metadata_ or {}).get("slot_title")
                if isinstance(db_stop.metadata_, dict)
                else None
            ),
            "place_name": db_stop.place_name,
            "place_ref_id": db_stop.place_ref_id,
            "start_time": _to_vn_aware(db_stop.start_time).isoformat(timespec="seconds")
            if db_stop.start_time
            else None,
            "end_time": _to_vn_aware(db_stop.end_time).isoformat(timespec="seconds")
            if db_stop.end_time
            else None,
            "stop_status": db_stop.stop_status.value,
            "candidates_count": len(ensured_candidates),
            "day_order": [
                {
                    "stop_id": s.id,
                    "order_index": s.order_index,
                    "place_name": s.place_name,
                    "start_time": _to_vn_aware(s.start_time).strftime("%H:%M")
                    if s.start_time
                    else None,
                    "end_time": _to_vn_aware(s.end_time).strftime("%H:%M")
                    if s.end_time
                    else None,
                    "stop_status": (
                        s.stop_status.value if hasattr(s.stop_status, "value") else str(s.stop_status)
                    ),
                }
                for s in sorted_day_stops
            ],
        }

    @staticmethod
    async def update_open_stop_in_room(
        db: AsyncSession,
        event_id: str,
        *,
        stop_id: Optional[str] = None,
        target_place_ref_id: Optional[str] = None,
        target_place_name: Optional[str] = None,
        day_number: Optional[int] = None,
        order_index: Optional[int] = None,
        stop_date: Optional[date] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        time_slot: Optional[TimeSlot] = None,
        slot_title: Optional[str] = None,
        place_name: Optional[str] = None,
        place_ref_id: Optional[str] = None,
        address: Optional[str] = None,
        category: Optional[StopCategory] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        estimated_cost: Optional[Decimal] = None,
        note: Optional[str] = None,
        candidate_options: Optional[List[Dict[str, Any]]] = None,
        backup_options: Optional[List[Dict[str, Any]]] = None,
        transport_mode: Optional[TransportMode] = None,
        transit_duration_minutes: Optional[int] = None,
        transit_distance_km: Optional[float] = None,
        transit_cost: Optional[Decimal] = None,
        plan_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Reschedule and/or replace an unconfirmed VOTING_OPEN stop without mutating confirmed stops (Issue 64)."""
        ev_res = await db.execute(select(Event).where(Event.id == event_id))
        event = ev_res.scalar_one_or_none()
        if event is None:
            raise ValueError(f"Event room '{event_id}' not found.")
        if not event.macro_locked:
            raise ValueError(
                "Cannot update stops before the macro plan is locked by the Host."
            )
        if event.final_locked:
            raise ValueError(
                "Cannot update open stops because the itinerary is already final-locked."
            )

        if plan_id:
            plan_res = await db.execute(
                select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
            )
        else:
            plan_res = await db.execute(
                select(Plan)
                .where(Plan.event_id == event_id)
                .order_by(Plan.is_active.desc(), Plan.version_number.desc())
                .limit(1)
            )
        plan = plan_res.scalar_one_or_none()
        if plan is None:
            raise ValueError("No active plan found for this event.")
        if plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
            raise ValueError("Cannot update stops on a finalized or ongoing plan.")

        all_active_stops = list(
            (
                await db.execute(
                    select(PlanStop)
                    .where(
                        PlanStop.plan_id == plan.id,
                        PlanStop.stop_status.not_in(_INACTIVE_STOP_STATUSES),
                    )
                    .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
                )
            )
            .scalars()
            .all()
        )
        if not all_active_stops:
            raise ValueError("No active stops exist in this plan.")

        target_stop: Optional[PlanStop] = None
        if stop_id:
            target_stop = next((s for s in all_active_stops if s.id == stop_id), None)
        if target_stop is None and target_place_ref_id:
            target_stop = next(
                (s for s in all_active_stops if s.place_ref_id == target_place_ref_id), None
            )
        if target_stop is None and day_number is not None and order_index is not None:
            target_stop = next(
                (
                    s
                    for s in all_active_stops
                    if s.day_number == day_number and s.order_index == order_index
                ),
                None,
            )
        if target_stop is None and target_place_name:
            needle = target_place_name.strip().lower()
            target_stop = next(
                (s for s in all_active_stops if needle in (s.place_name or "").lower()),
                None,
            )
        if target_stop is None:
            raise ValueError(
                "Could not identify the target stop. Specify stop_id, target_place_ref_id, "
                "target_place_name, or (day_number, order_index)."
            )

        has_venue_or_candidate_change = any(
            val is not None
            for val in (
                place_name,
                place_ref_id,
                address,
                category,
                lat,
                lng,
                estimated_cost,
                candidate_options,
                backup_options,
            )
        )
        # Issue 70: Before final_locked, allow schedule-time/title-only rescheduling on confirmed
        # SELECTED_AFTER_VOTE stops while preserving SELECTED_AFTER_VOTE and the confirmed venue.
        # Venue/candidate replacement on confirmed stops remains strictly blocked until reopened.
        if target_stop.stop_status == StopStatus.SELECTED_AFTER_VOTE:
            if has_venue_or_candidate_change:
                raise ValueError(
                    f"Stop '{target_stop.place_name}' has status '{target_stop.stop_status.value}' "
                    "and is already confirmed — venue/candidate edits are not allowed via "
                    "`update_open_stop`. To propose an alternative venue and reopen voting, call "
                    "`add_stop_candidate_option` or ask the Host to click 'Mở lại chọn' first. "
                    "Schedule-time-only updates (`start_time`, `end_time`, `time_slot`, `stop_date`, "
                    "`slot_title`) are allowed while keeping the stop confirmed."
                )
        elif target_stop.stop_status != StopStatus.VOTING_OPEN:
            raise ValueError(
                f"Stop '{target_stop.place_name}' has status '{target_stop.stop_status.value}' "
                "and cannot be modified with `update_open_stop`."
            )

        other_active = [s for s in all_active_stops if s.id != target_stop.id]
        if place_ref_id and place_ref_id.strip() != (target_stop.place_ref_id or ""):
            dup = next(
                (
                    s
                    for s in other_active
                    if s.place_ref_id and s.place_ref_id == place_ref_id.strip()
                ),
                None,
            )
            if dup is not None:
                raise ValueError(
                    f"Venue '{place_name or place_ref_id}' ({place_ref_id}) is already scheduled "
                    f"on Day {dup.day_number} (Stop #{dup.order_index}). Pick a distinct real venue."
                )

        effective_start = start_time or target_stop.start_time
        effective_end = end_time or target_stop.end_time
        target_day_num = int(target_stop.day_number or 1)
        other_same_day = [s for s in other_active if int(s.day_number or 1) == target_day_num]
        if effective_start is not None and effective_end is not None:
            _check_stop_time_non_overlap(
                effective_start,
                effective_end,
                other_same_day,
                day_number=target_day_num,
            )
            start_vn = _to_vn_aware(effective_start)
            end_vn = _to_vn_aware(effective_end)
            target_stop.start_time = start_vn
            target_stop.end_time = end_vn
            target_stop.duration_minutes = max(
                1, int((end_vn - start_vn).total_seconds() // 60)
            )
            if stop_date is not None:
                target_stop.stop_date = stop_date
            elif start_time is not None:
                target_stop.stop_date = start_vn.date()
        elif stop_date is not None:
            target_stop.stop_date = stop_date

        if time_slot is not None:
            target_stop.time_slot = time_slot

        if slot_title is not None and slot_title.strip():
            next_meta = dict(target_stop.metadata_ or {}) if isinstance(target_stop.metadata_, dict) else {}
            next_meta["slot_title"] = slot_title.strip()[:120]
            target_stop.metadata_ = next_meta

        venue_changed = False
        if place_name is not None and place_name.strip():
            target_stop.place_name = place_name.strip()[:255]
            venue_changed = True
        if place_ref_id is not None and place_ref_id.strip():
            target_stop.place_ref_id = place_ref_id.strip()[:255]
            venue_changed = True
        if address is not None and address.strip():
            target_stop.address = address.strip()[:500]
        if category is not None:
            target_stop.category = category
        if lat is not None:
            target_stop.lat = float(lat)
        if lng is not None:
            target_stop.lng = float(lng)
        if estimated_cost is not None:
            target_stop.estimated_cost = float(estimated_cost)
        if note is not None:
            target_stop.note = note.strip()[:500] if note.strip() else None
        if transport_mode is not None:
            target_stop.transport_mode = transport_mode
        if transit_duration_minutes is not None:
            target_stop.transit_duration_minutes = transit_duration_minutes
        if transit_distance_km is not None:
            target_stop.transit_distance_km = transit_distance_km
        if transit_cost is not None:
            target_stop.transit_cost = float(transit_cost)

        if candidate_options is not None:
            target_stop.candidate_options = list(candidate_options)
            target_stop.selected_candidate_id = None
        elif venue_changed:
            target_stop.selected_candidate_id = None
            target_stop.candidate_options = [
                {
                    "candidate_id": f"cand-d{target_day_num}-{uuid.uuid4().hex[:6]}-1",
                    "place_name": target_stop.place_name,
                    "place_ref_id": target_stop.place_ref_id,
                    "category": (
                        target_stop.category.value
                        if hasattr(target_stop.category, "value")
                        else str(target_stop.category or StopCategory.OTHER.value)
                    ),
                    "address": target_stop.address,
                    "lat": float(target_stop.lat) if target_stop.lat is not None else None,
                    "lng": float(target_stop.lng) if target_stop.lng is not None else None,
                    "estimated_cost": float(target_stop.estimated_cost or 0.0),
                    "distance_km": 0.0,
                    "description": target_stop.note,
                    "votes": [],
                }
            ]

        if backup_options is not None:
            target_stop.backup_options = list(backup_options)

        sorted_day_stops = _reindex_day_stops_chronologically([*other_same_day, target_stop])
        await db.commit()
        return {
            "plan_id": plan.id,
            "stop_id": target_stop.id,
            "day_number": target_day_num,
            "order_index": target_stop.order_index,
            "overview_role": get_overview_role(target_stop.metadata_),
            "slot_title": (
                (target_stop.metadata_ or {}).get("slot_title")
                if isinstance(target_stop.metadata_, dict)
                else None
            ),
            "place_name": target_stop.place_name,
            "place_ref_id": target_stop.place_ref_id,
            "time_slot": (
                target_stop.time_slot.value
                if hasattr(target_stop.time_slot, "value")
                else str(target_stop.time_slot)
            ),
            "start_time": _to_vn_aware(target_stop.start_time).isoformat(timespec="seconds")
            if target_stop.start_time
            else None,
            "end_time": _to_vn_aware(target_stop.end_time).isoformat(timespec="seconds")
            if target_stop.end_time
            else None,
            "stop_status": target_stop.stop_status.value,
            "candidates_count": len(target_stop.candidate_options or []),
            "day_order": [
                {
                    "stop_id": s.id,
                    "order_index": s.order_index,
                    "place_name": s.place_name,
                    "start_time": _to_vn_aware(s.start_time).strftime("%H:%M")
                    if s.start_time
                    else None,
                    "end_time": _to_vn_aware(s.end_time).strftime("%H:%M")
                    if s.end_time
                    else None,
                    "stop_status": (
                        s.stop_status.value if hasattr(s.stop_status, "value") else str(s.stop_status)
                    ),
                }
                for s in sorted_day_stops
            ],
        }

    @staticmethod
    async def remove_plan_stop_in_room(
        db: AsyncSession,
        event_id: str,
        *,
        stop_id: Optional[str] = None,
        target_place_ref_id: Optional[str] = None,
        target_place_name: Optional[str] = None,
        day_number: Optional[int] = None,
        order_index: Optional[int] = None,
        allow_confirmed: bool = False,
        plan_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Remove a single Stage 3 stop and re-index remaining active stops on that day 1..N (Issue 101)."""
        ev_res = await db.execute(select(Event).where(Event.id == event_id))
        event = ev_res.scalar_one_or_none()
        if event is None:
            raise ValueError(f"Event room '{event_id}' not found.")
        if not event.macro_locked:
            raise ValueError("Cannot remove stops before the macro plan is locked by the Host.")
        if event.final_locked:
            raise ValueError("Cannot remove stops because the itinerary is already final-locked.")

        if plan_id:
            plan_res = await db.execute(
                select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
            )
        else:
            plan_res = await db.execute(
                select(Plan)
                .where(Plan.event_id == event_id)
                .order_by(Plan.is_active.desc(), Plan.version_number.desc())
                .limit(1)
            )
        plan = plan_res.scalar_one_or_none()
        if plan is None:
            raise ValueError("No active plan found for this event.")
        if plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
            raise ValueError("Cannot remove stops on a finalized or ongoing plan.")

        all_active_stops = list(
            (
                await db.execute(
                    select(PlanStop)
                    .where(
                        PlanStop.plan_id == plan.id,
                        PlanStop.stop_status.not_in(_INACTIVE_STOP_STATUSES),
                    )
                    .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
                )
            )
            .scalars()
            .all()
        )
        if not all_active_stops:
            raise ValueError("No active stops exist in this plan.")

        target_stop: Optional[PlanStop] = None
        if stop_id:
            target_stop = next((s for s in all_active_stops if s.id == stop_id), None)
        if target_stop is None and target_place_ref_id:
            target_stop = next(
                (s for s in all_active_stops if s.place_ref_id == target_place_ref_id), None
            )
        if target_stop is None and day_number is not None and order_index is not None:
            target_stop = next(
                (
                    s
                    for s in all_active_stops
                    if int(s.day_number or 1) == int(day_number)
                    and int(s.order_index or 0) == int(order_index)
                ),
                None,
            )
        if target_stop is None and target_place_name:
            needle = target_place_name.strip().lower()
            target_stop = next(
                (
                    s
                    for s in all_active_stops
                    if needle in (s.place_name or "").lower()
                    or needle in str((s.metadata_ or {}).get("slot_title") or "").lower()
                ),
                None,
            )
        if target_stop is None:
            raise ValueError(
                "Could not identify the target stop to remove. Specify stop_id, target_place_ref_id, "
                "target_place_name, or (day_number, order_index)."
            )

        meta = target_stop.metadata_ if isinstance(target_stop.metadata_, dict) else {}
        if get_overview_role(meta) is not None or is_fixed_anchor_stop(meta):
            raise ValueError(
                f"Stop '{target_stop.place_name}' is a protected trip logistics anchor "
                "(flight, hotel booking, luggage drop, or hotel checkout) and cannot be deleted. "
                "Use `update_open_stop` or `add_stop_candidate_option` to change its options instead."
            )

        if target_stop.stop_status == StopStatus.SELECTED_AFTER_VOTE:
            if not allow_confirmed:
                raise ValueError(
                    f"Stop '{target_stop.place_name}' is already confirmed (SELECTED_AFTER_VOTE) "
                    "and protected from AI deletion. Ask the Host to click 'Mở lại chọn' or delete "
                    "the stop directly with the 'Xóa điểm' button."
                )
        elif target_stop.stop_status not in (StopStatus.VOTING_OPEN, StopStatus.INITIAL_PROPOSED):
            raise ValueError(
                f"Stop '{target_stop.place_name}' has status '{target_stop.stop_status.value}' "
                "and cannot be removed."
            )

        removed_id = target_stop.id
        removed_name = target_stop.place_name
        removed_day = int(target_stop.day_number or 1)

        await db.execute(delete(PlanVote).where(PlanVote.stop_id == removed_id))
        await db.execute(
            update(PlanStop)
            .where(PlanStop.replaced_by_stop_id == removed_id)
            .values(replaced_by_stop_id=None)
        )
        await db.delete(target_stop)

        remaining_day_stops = [
            s
            for s in all_active_stops
            if s.id != removed_id and int(s.day_number or 1) == removed_day
        ]
        sorted_day_stops = _reindex_day_stops_chronologically(remaining_day_stops)
        await db.commit()

        return {
            "plan_id": plan.id,
            "removed_stop_id": removed_id,
            "removed_place_name": removed_name,
            "day_number": removed_day,
            "remaining_day_stops_count": len(sorted_day_stops),
            "day_order": [
                {
                    "stop_id": s.id,
                    "order_index": s.order_index,
                    "place_name": s.place_name,
                    "start_time": _to_vn_aware(s.start_time).strftime("%H:%M")
                    if s.start_time
                    else None,
                    "end_time": _to_vn_aware(s.end_time).strftime("%H:%M")
                    if s.end_time
                    else None,
                    "stop_status": (
                        s.stop_status.value if hasattr(s.stop_status, "value") else str(s.stop_status)
                    ),
                }
                for s in sorted_day_stops
            ],
        }

    @staticmethod
    async def sync_micro_stops_to_plan(
        db: AsyncSession,
        event_id: str,
        state: AgentState,
        *,
        plan_id: Optional[str] = None,
    ) -> Tuple[Plan, int]:
        """Persist Phase 2 curated `PlaceStopDTO` entries onto `core.plan_stops` for a draft plan."""
        plan = await AgentPlanPersistenceService._resolve_or_create_plan(
            db, event_id, state, plan_id=plan_id
        )
        if plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
            raise ValueError("Cannot overwrite stops on a finalized or ongoing plan.")

        # Clear unfinalized AI draft stops before inserting the freshly curated batch.
        await db.execute(
            delete(PlanStop).where(
                PlanStop.plan_id == plan.id,
                PlanStop.stop_status == StopStatus.INITIAL_PROPOSED,
            )
        )

        target_status = (
            StopStatus.VOTING_OPEN if state.macro_locked else StopStatus.INITIAL_PROPOSED
        )
        sorted_plan_stops = sorted(state.plan_stops, key=_chronological_stop_key)
        per_day_order: Dict[int, int] = {}
        inserted_stops: List[PlanStop] = []
        for stop_dto in sorted_plan_stops:
            create_dto = stop_dto.to_plan_stop_create()
            day_num = int(create_dto.day_number or 1)
            monotonic_idx = per_day_order.get(day_num, 1)
            per_day_order[day_num] = monotonic_idx + 1
            ensured_candidates = ensure_real_candidate_options(
                stop_dto.model_copy(update={"order_index": monotonic_idx})
            )
            db_stop = PlanStop(
                id=str(uuid.uuid4()),
                plan_id=plan.id,
                day_number=day_num,
                stop_date=create_dto.stop_date,
                time_slot=create_dto.time_slot,
                order_index=monotonic_idx,
                place_name=create_dto.place_name,
                place_ref_id=create_dto.place_ref_id,
                address=create_dto.address,
                lat=create_dto.lat,
                lng=create_dto.lng,
                category=create_dto.category,
                start_time=create_dto.start_time,
                end_time=create_dto.end_time,
                duration_minutes=create_dto.duration_minutes,
                estimated_cost=create_dto.estimated_cost,
                transport_mode=create_dto.transport_mode,
                transit_duration_minutes=create_dto.transit_duration_minutes,
                transit_distance_km=create_dto.transit_distance_km,
                transit_cost=create_dto.transit_cost,
                stop_status=target_status,
                is_initial_stop=True,
                is_finalized_stop=False,
                recommended_dishes=[
                    d.model_dump(mode="json") for d in stop_dto.recommended_dishes
                ],
                candidate_options=[
                    c.model_dump(mode="json") for c in ensured_candidates
                ],
                selected_candidate_id=stop_dto.selected_candidate_id,
                backup_options=[b.model_dump(mode="json") for b in stop_dto.backup_options],
                note=create_dto.note,
                metadata_=create_dto.metadata_,
            )
            db.add(db_stop)
            inserted_stops.append(db_stop)

        if state.daily_themes:
            plan.macro_roadmap = [t.model_dump(mode="json") for t in state.daily_themes]
        if state.running_cost > Decimal("0"):
            plan.total_budget = float(state.running_cost)
        plan.is_ai_generated = True
        try:
            rls_res = await db.execute(
                select(RoomLiveState).where(RoomLiveState.event_id == event_id)
            )
            rls = rls_res.scalar_one_or_none()
            if rls is not None and rls.plan_stage in (None, "", "empty", "proposals"):
                rls.plan_stage = "detailed"
                rls.updated_at = datetime.now(timezone.utc)
        except Exception:
            pass
        await db.commit()
        return plan, len(inserted_stops)

    @staticmethod
    async def append_curated_stop_to_plan(
        db: AsyncSession,
        event_id: str,
        state: AgentState,
        new_stop_dto: PlaceStopDTO,
        *,
        plan_id: Optional[str] = None,
    ) -> Tuple[Plan, PlanStop]:
        """Append ONLY one newly curated stop (`VOTING_OPEN`) without touching existing stops (Issue 55)."""
        plan = await AgentPlanPersistenceService._resolve_or_create_plan(
            db, event_id, state, plan_id=plan_id
        )
        if plan.status in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
            raise ValueError("Cannot append stops to a finalized or ongoing plan.")

        existing_day_res = await db.execute(
            select(PlanStop)
            .where(
                PlanStop.plan_id == plan.id,
                PlanStop.day_number == int(new_stop_dto.day_number or 1),
                PlanStop.stop_status.not_in(_INACTIVE_STOP_STATUSES),
            )
            .order_by(PlanStop.order_index.asc())
        )
        existing_day_stops = list(existing_day_res.scalars().all())
        next_order_idx = max((int(s.order_index or 0) for s in existing_day_stops), default=0) + 1

        create_dto = new_stop_dto.to_plan_stop_create()
        day_num = int(create_dto.day_number or 1)
        ov_role = get_overview_role(create_dto.metadata_)
        is_confirmed_anchor = (
            new_stop_dto.stop_status == StopStatus.SELECTED_AFTER_VOTE
            and (
                new_stop_dto.category == StopCategory.TRANSPORT
                or is_fixed_anchor_stop(create_dto.metadata_, getattr(new_stop_dto, "slot_title", None))
            )
        )
        if is_confirmed_anchor:
            ensured_candidates = []
        elif ov_role in ("outbound_flight", "return_flight", "hotel_booking") and new_stop_dto.candidate_options:
            # Issue 100: Preserve pre-seeded real flight / OTA hotel candidate options verbatim (with times & fares)
            ensured_candidates = list(new_stop_dto.candidate_options)
        else:
            ensured_candidates = ensure_real_candidate_options(
                new_stop_dto.model_copy(update={"order_index": next_order_idx})
            )
        ensured_backups = (
            []
            if (is_confirmed_anchor or new_stop_dto.category == StopCategory.TRANSPORT)
            else ensure_real_backup_options(
                new_stop_dto.model_copy(
                    update={
                        "order_index": next_order_idx,
                        "candidate_options": ensured_candidates,
                    }
                ),
                cached_poi_pool=(
                    state.user_desires.get("cached_hotel_pool")
                    if new_stop_dto.category == StopCategory.HOTEL
                    and isinstance(state.user_desires, dict)
                    and state.user_desires.get("cached_hotel_pool")
                    else (
                        state.user_desires.get("cached_poi_pool")
                        if isinstance(state.user_desires, dict)
                        else None
                    )
                ),
            )
        )
        db_stop = PlanStop(
            id=str(uuid.uuid4()),
            plan_id=plan.id,
            day_number=day_num,
            stop_date=create_dto.stop_date,
            time_slot=create_dto.time_slot,
            order_index=next_order_idx,
            place_name=create_dto.place_name,
            place_ref_id=create_dto.place_ref_id,
            address=create_dto.address,
            lat=create_dto.lat,
            lng=create_dto.lng,
            category=create_dto.category,
            start_time=create_dto.start_time,
            end_time=create_dto.end_time,
            duration_minutes=create_dto.duration_minutes,
            estimated_cost=create_dto.estimated_cost,
            transport_mode=create_dto.transport_mode,
            transit_duration_minutes=create_dto.transit_duration_minutes,
            transit_distance_km=create_dto.transit_distance_km,
            transit_cost=create_dto.transit_cost,
            stop_status=(
                StopStatus.SELECTED_AFTER_VOTE
                if is_confirmed_anchor
                else StopStatus.VOTING_OPEN
            ),
            locked_at=datetime.now(timezone.utc) if is_confirmed_anchor else None,
            is_initial_stop=True,
            is_finalized_stop=False,
            recommended_dishes=[
                d.model_dump(mode="json") for d in new_stop_dto.recommended_dishes
            ],
            candidate_options=[
                c.model_dump(mode="json") for c in ensured_candidates
            ],
            selected_candidate_id=new_stop_dto.selected_candidate_id,
            backup_options=[]
            if (is_confirmed_anchor or new_stop_dto.category == StopCategory.TRANSPORT)
            else [b.model_dump(mode="json") for b in ensured_backups],
            note=create_dto.note,
            metadata_=create_dto.metadata_,
        )
        db.add(db_stop)
        if existing_day_stops and db_stop.start_time is not None and all(
            s.start_time is not None for s in existing_day_stops
        ):
            db_start_vn = _to_vn_aware(db_stop.start_time)
            needs_reindex = any(
                is_fixed_anchor_stop(getattr(s, "metadata_", None))
                or is_overview_logistics_stop(getattr(s, "metadata_", None))
                or _to_vn_aware(s.start_time) > db_start_vn
                for s in existing_day_stops
                if s.start_time is not None
            )
            if needs_reindex:
                _reindex_day_stops_chronologically([*existing_day_stops, db_stop])

        if state.daily_themes and not plan.macro_roadmap:
            plan.macro_roadmap = [t.model_dump(mode="json") for t in state.daily_themes]
        plan.is_ai_generated = True
        try:
            rls_res = await db.execute(
                select(RoomLiveState).where(RoomLiveState.event_id == event_id)
            )
            rls = rls_res.scalar_one_or_none()
            if rls is not None and rls.plan_stage in (None, "", "empty", "proposals"):
                rls.plan_stage = "detailed"
                rls.updated_at = datetime.now(timezone.utc)
        except Exception:
            pass
        await db.commit()
        return plan, db_stop

    @staticmethod
    async def sync_single_stop_adaptation_to_plan(
        db: AsyncSession,
        event_id: str,
        adaptation: SingleStopAdaptationOutput,
        *,
        plan_id: Optional[str] = None,
        actor_user_id: Optional[str] = None,
    ) -> Optional[StopAdaptationResponse]:
        """Apply an AI single-stop adaptation via `PlanService.adapt_stop_on_trip` (v2 -> v3)."""
        if plan_id:
            plan_res = await db.execute(
                select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
            )
        else:
            plan_res = await db.execute(
                select(Plan)
                .where(
                    Plan.event_id == event_id,
                    Plan.is_active.is_(True),
                    Plan.status.in_((PlanStatus.FINALIZED, PlanStatus.ONGOING)),
                )
                .order_by(Plan.version_number.desc())
                .limit(1)
            )
        plan = plan_res.scalar_one_or_none()
        if plan is None or plan.status not in (PlanStatus.FINALIZED, PlanStatus.ONGOING):
            return None

        stop_res = await db.execute(
            select(PlanStop)
            .where(
                PlanStop.plan_id == plan.id,
                PlanStop.place_ref_id == adaptation.target_place_ref_id,
                PlanStop.stop_status.not_in(_INACTIVE_STOP_STATUSES),
            )
            .limit(1)
        )
        target_stop = stop_res.scalar_one_or_none()
        if target_stop is None:
            return None

        return await PlanService.adapt_stop_on_trip(
            db=db,
            event_id=event_id,
            plan_id=plan.id,
            stop_id=target_stop.id,
            request=adaptation.to_stop_adaptation_request(),
            actor_user_id=actor_user_id,
        )

    @staticmethod
    async def adapt_finalized_stop_in_room(
        db: AsyncSession,
        event_id: str,
        *,
        new_place_name: str,
        new_place_ref_id: str,
        change_reason: str,
        address: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        estimated_cost: Optional[float] = None,
        category: Optional[str] = None,
        note: Optional[str] = None,
        stop_id: Optional[str] = None,
        target_place_ref_id: Optional[str] = None,
        target_place_name: Optional[str] = None,
        day_number: Optional[int] = None,
        order_index: Optional[int] = None,
        actor_user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Non-destructively replace one stop on a FINALIZED/ONGOING plan (v2 -> v3 ONGOING) (Issue 53)."""
        ev_res = await db.execute(select(Event).where(Event.id == event_id))
        event = ev_res.scalar_one_or_none()
        if event is None:
            raise ValueError(f"Event room '{event_id}' not found.")
        if not event.final_locked:
            raise ValueError(
                "This room is not final-locked yet. Use `add_stop_candidate_option` during voting instead."
            )

        plan_res = await db.execute(
            select(Plan)
            .where(
                Plan.event_id == event_id,
                Plan.is_active.is_(True),
                Plan.status.in_((PlanStatus.FINALIZED, PlanStatus.ONGOING)),
            )
            .order_by(Plan.version_number.desc())
            .limit(1)
        )
        plan = plan_res.scalar_one_or_none()
        if plan is None:
            raise ValueError("No active FINALIZED or ONGOING plan found for this event.")

        stops_rows = (
            await db.execute(
                select(PlanStop)
                .where(
                    PlanStop.plan_id == plan.id,
                    PlanStop.stop_status.not_in(_INACTIVE_STOP_STATUSES),
                )
                .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
            )
        ).scalars().all()
        if not stops_rows:
            raise ValueError("No active stops found in the finalized plan.")

        target_stop: Optional[PlanStop] = None
        if stop_id:
            target_stop = next((s for s in stops_rows if s.id == stop_id), None)
        if target_stop is None and target_place_ref_id:
            target_stop = next(
                (s for s in stops_rows if s.place_ref_id == target_place_ref_id), None
            )
        if target_stop is None and day_number is not None and order_index is not None:
            target_stop = next(
                (
                    s
                    for s in stops_rows
                    if s.day_number == day_number and s.order_index == order_index
                ),
                None,
            )
        if target_stop is None and target_place_name:
            needle = target_place_name.strip().lower()
            target_stop = next(
                (s for s in stops_rows if needle in (s.place_name or "").lower()),
                None,
            )
        if target_stop is None:
            active_names = ", ".join(
                f"Ngày {s.day_number} #{s.order_index}: {s.place_name}" for s in stops_rows[:12]
            )
            raise ValueError(
                f"Could not identify the target stop to adapt. Active stops: {active_names}."
            )

        resolved_category: Optional[StopCategory] = None
        if isinstance(category, str) and category.strip().upper() in StopCategory._value2member_map_:
            resolved_category = StopCategory(category.strip().upper())

        req = StopAdaptationRequest(
            new_place_name=new_place_name.strip()[:255],
            new_place_ref_id=new_place_ref_id.strip()[:255],
            change_reason=change_reason.strip()[:500],
            address=address.strip()[:500] if isinstance(address, str) and address.strip() else None,
            lat=float(lat) if lat is not None else None,
            lng=float(lng) if lng is not None else None,
            estimated_cost=float(estimated_cost) if estimated_cost is not None and estimated_cost >= 0 else None,
            category=resolved_category,
            note=note.strip()[:500] if isinstance(note, str) and note.strip() else None,
        )
        previous_name = target_stop.place_name
        previous_version = int(plan.version_number or 2)
        adapt_res = await PlanService.adapt_stop_on_trip(
            db=db,
            event_id=event_id,
            plan_id=plan.id,
            stop_id=target_stop.id,
            request=req,
            actor_user_id=actor_user_id,
        )
        new_version = (
            previous_version + 1 if adapt_res.cloned_plan_id else previous_version
        )
        return {
            "plan_id": adapt_res.cloned_plan_id or plan.id,
            "cloned_plan_id": adapt_res.cloned_plan_id,
            "version_number": new_version,
            "previous_stop_id": adapt_res.previous_stop_id,
            "previous_place_name": previous_name,
            "new_stop_id": adapt_res.new_stop_id,
            "new_place_name": adapt_res.new_place_name,
            "new_place_ref_id": adapt_res.new_place_ref_id,
            "change_reason": adapt_res.change_reason,
        }

    @staticmethod
    def _format_vnd_compact(amount: Decimal) -> str:
        rounded = int(amount.quantize(Decimal("1")))
        return f"{rounded:,}đ".replace(",", ".")

    @staticmethod
    def _format_available_window_from_dates(
        start_d: Optional[date],
        end_d: Optional[date],
    ) -> Optional[str]:
        """Format concrete start/end dates into a clean Vietnamese `prep_state.availableWindow` label (Issue 81)."""
        if start_d is None:
            return None
        if end_d is None or end_d <= start_d:
            return start_d.strftime("%d/%m/%Y")
        if start_d.year == end_d.year:
            return f"{start_d.strftime('%d/%m')} – {end_d.strftime('%d/%m/%Y')}"
        return f"{start_d.strftime('%d/%m/%Y')} – {end_d.strftime('%d/%m/%Y')}"

    @staticmethod
    async def sync_confirmed_facts_to_room(
        db: AsyncSession,
        event_id: str,
        state: AgentState,
    ) -> Optional[Dict[str, Any]]:
        """Persist confirmed partial trip facts from `update_trip_facts` back to core.events & prep_state (Issues 16, 44).

        Returns the updated `prep_state` dict when persisted (for immediate WebSocket broadcast),
        or `None` if nothing changed.
        """
        event_res = await db.execute(select(Event).where(Event.id == event_id))
        event = event_res.scalar_one_or_none()
        if event is None:
            return None

        changed = False
        if state.destination and event.destination != state.destination:
            event.destination = state.destination[:255]
            changed = True
        if state.scope is not None and event.scope != state.scope:
            event.scope = state.scope
            changed = True
        if state.total_budget is not None and state.total_budget > Decimal("0"):
            if event.total_budget is None or Decimal(str(event.total_budget)) != state.total_budget:
                event.total_budget = float(state.total_budget)
                changed = True
        if state.start_date is not None:
            start_dt = datetime.combine(state.start_date, time(0, 0), tzinfo=timezone.utc)
            if event.start_date is None or event.start_date.date() != state.start_date:
                event.start_date = start_dt
                changed = True
        if state.end_date is not None:
            end_dt = datetime.combine(state.end_date, time(23, 59), tzinfo=timezone.utc)
            if event.end_date is None or event.end_date.date() != state.end_date:
                event.end_date = end_dt
                changed = True

        rls_res = await db.execute(
            select(RoomLiveState).where(RoomLiveState.event_id == event_id)
        )
        rls = rls_res.scalar_one_or_none()
        updated_prep: Optional[Dict[str, Any]] = None
        if rls is not None:
            desires = state.user_desires or {}
            prep = dict(rls.prep_state_json or {})
            prep_changed = False

            if state.destination and prep.get("dest") != state.destination:
                prep["dest"] = state.destination
                prep_changed = True
            if state.origin_city and prep.get("originCity") != state.origin_city:
                prep["originCity"] = state.origin_city
                prep_changed = True
            if state.transit_info is not None:
                if prep.get("transitMode") != state.transit_info.transit_mode:
                    prep["transitMode"] = state.transit_info.transit_mode
                    prep_changed = True
                if prep.get("isTransitPrebooked") != bool(state.transit_info.is_prebooked):
                    prep["isTransitPrebooked"] = bool(state.transit_info.is_prebooked)
                    prep_changed = True
                if state.transit_info.carrier_hint and prep.get("transitNote") != state.transit_info.carrier_hint:
                    prep["transitNote"] = state.transit_info.carrier_hint
                    prep_changed = True
            else:
                if isinstance(desires.get("is_transit_prebooked"), bool):
                    if prep.get("isTransitPrebooked") != desires["is_transit_prebooked"]:
                        prep["isTransitPrebooked"] = desires["is_transit_prebooked"]
                        prep_changed = True
                if desires.get("transit_note") and prep.get("transitNote") != desires["transit_note"]:
                    prep["transitNote"] = str(desires["transit_note"])
                    prep_changed = True

            dur = desires.get("duration_days")
            if not isinstance(dur, int) and state.start_date and state.end_date and state.end_date >= state.start_date:
                dur = (state.end_date - state.start_date).days + 1
            if isinstance(dur, int) and dur >= 1:
                formatted_days = f"{dur} ngày {max(0, dur - 1)} đêm" if dur > 1 else "1 ngày"
                if prep.get("days") != formatted_days:
                    prep["days"] = formatted_days
                    prep_changed = True

            # Budget + budgetMode sync (Issue 44)
            raw_per_person = desires.get("budget_per_person_vnd")
            raw_budget_mode = desires.get("budget_mode")
            budget_label: Optional[str] = None
            target_budget_mode: Optional[str] = None
            if raw_per_person is not None:
                try:
                    per_dec = Decimal(str(raw_per_person))
                    if per_dec > Decimal("0"):
                        budget_label = AgentPlanPersistenceService._format_vnd_compact(per_dec)
                        target_budget_mode = "per_person"
                except Exception:
                    pass
            elif state.total_budget is not None and state.total_budget > Decimal("0"):
                if raw_budget_mode == "per_person" and state.group_size and state.group_size >= 1:
                    per_dec = (state.total_budget / Decimal(state.group_size)).quantize(Decimal("1"))
                    budget_label = AgentPlanPersistenceService._format_vnd_compact(per_dec)
                    target_budget_mode = "per_person"
                else:
                    budget_label = AgentPlanPersistenceService._format_vnd_compact(state.total_budget)
                    target_budget_mode = raw_budget_mode if raw_budget_mode in ("per_person", "total") else "total"

            if budget_label and prep.get("budget") != budget_label:
                prep["budget"] = budget_label
                prep_changed = True
            if target_budget_mode and prep.get("budgetMode") != target_budget_mode:
                prep["budgetMode"] = target_budget_mode
                prep_changed = True

            last_updated = (
                desires.get("last_updated_facts")
                if isinstance(desires.get("last_updated_facts"), dict)
                else {}
            )
            dates_updated_without_window = (
                ("start_date" in last_updated or "end_date" in last_updated)
                and "available_window" not in last_updated
            )
            avail = desires.get("available_window")
            clean_avail = avail.strip() if isinstance(avail, str) and avail.strip() else ""
            if clean_avail and not dates_updated_without_window:
                if prep.get("availableWindow") != clean_avail:
                    prep["availableWindow"] = clean_avail
                    prep_changed = True
            elif state.start_date is not None and (
                not str(prep.get("availableWindow") or "").strip()
                or dates_updated_without_window
            ):
                derived_window = AgentPlanPersistenceService._format_available_window_from_dates(
                    state.start_date,
                    state.end_date,
                )
                if derived_window and prep.get("availableWindow") != derived_window:
                    prep["availableWindow"] = derived_window
                    prep_changed = True

            theme_val = desires.get("theme")
            if isinstance(theme_val, str) and theme_val.strip() and prep.get("theme") != theme_val.strip():
                prep["theme"] = theme_val.strip()
                prep_changed = True

            # Issue 93 & 99: Sync Overview transport-agnostic time windows, airline, rooms, & lodging prefs
            for d_key, p_key in (
                ("outbound_time_window", "outboundTimeWindow"),
                ("return_time_window", "returnTimeWindow"),
                ("flight_trip_type", "flightTripType"),
                ("hotel_preference", "hotelPreference"),
                ("preferred_airline", "preferredAirline"),
            ):
                val = desires.get(d_key)
                if isinstance(val, str) and val.strip() and prep.get(p_key) != val.strip():
                    prep[p_key] = val.strip()
                    prep_changed = True
            if isinstance(desires.get("rooms_count"), int) and 1 <= desires["rooms_count"] <= 30:
                if prep.get("roomsCount") != desires["rooms_count"]:
                    prep["roomsCount"] = desires["rooms_count"]
                    prep_changed = True
            if isinstance(desires.get("is_hotel_prebooked"), bool):
                if prep.get("isHotelPrebooked") != desires["is_hotel_prebooked"]:
                    prep["isHotelPrebooked"] = desires["is_hotel_prebooked"]
                    prep_changed = True

            # Issue 107: Persist explicit user/agent-stated traveler count (`groupSize`) separately from DB room voters
            if state.group_size is not None and 1 <= int(state.group_size) <= 100:
                if "group_size" in last_updated or prep.get("groupSize") is not None:
                    if prep.get("groupSize") != int(state.group_size):
                        prep["groupSize"] = int(state.group_size)
                        prep_changed = True

            if prep_changed:
                rls.prep_state_json = prep
                rls.updated_at = datetime.now(timezone.utc)
                changed = True
            if changed:
                updated_prep = dict(prep)

        if changed:
            event.updated_at = datetime.now(timezone.utc)
            await db.commit()
            return updated_prep if updated_prep is not None else {}
        return None

    @staticmethod
    async def list_checklist_items_in_room(
        db: AsyncSession,
        event_id: str,
    ) -> List[Dict[str, Any]]:
        """List all persisted checklist items for a room ordered by created_at ascending (Issue 85)."""
        ev_res = await db.execute(select(Event.id).where(Event.id == event_id))
        if ev_res.scalar_one_or_none() is None:
            raise ValueError(f"Event room '{event_id}' not found.")
        res = await db.execute(
            select(ChecklistItem)
            .where(ChecklistItem.event_id == event_id)
            .order_by(ChecklistItem.created_at.asc())
        )
        items = list(res.scalars().all())
        return [
            {
                "id": item.id,
                "title": item.title,
                "category": item.category or "Chung",
                "is_checked": bool(item.is_checked),
                "assigned_to_user_id": item.assigned_to_user_id,
            }
            for item in items
        ]

    @staticmethod
    async def upsert_checklist_items_in_room(
        db: AsyncSession,
        event_id: str,
        items: Sequence[Dict[str, Any]],
        *,
        actor_user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create or update checklist items in `core.checklist_items` with normalized-title deduplication (Issue 85)."""
        ev_res = await db.execute(select(Event.id).where(Event.id == event_id))
        if ev_res.scalar_one_or_none() is None:
            raise ValueError(f"Event room '{event_id}' not found.")
        if not items:
            raise ValueError("items must contain at least one checklist item.")

        existing_res = await db.execute(
            select(ChecklistItem)
            .where(ChecklistItem.event_id == event_id)
            .order_by(ChecklistItem.created_at.asc())
        )
        existing_items = list(existing_res.scalars().all())
        by_norm_title: Dict[str, ChecklistItem] = {
            " ".join(it.title.lower().split()): it for it in existing_items if it.title
        }

        created: List[Dict[str, Any]] = []
        updated: List[Dict[str, Any]] = []
        skipped_duplicates: List[str] = []

        for raw in items[:30]:
            if not isinstance(raw, dict):
                continue
            raw_title = str(raw.get("title") or "").strip()
            if not raw_title:
                continue
            clean_title = raw_title[:255]
            norm_key = " ".join(clean_title.lower().split())
            raw_cat = raw.get("category")
            clean_cat = (
                str(raw_cat).strip()[:100]
                if isinstance(raw_cat, str) and raw_cat.strip()
                else None
            )
            raw_checked = raw.get("is_checked")

            existing = by_norm_title.get(norm_key)
            if existing is not None:
                mutated = False
                if isinstance(raw_checked, bool) and bool(existing.is_checked) != raw_checked:
                    existing.is_checked = raw_checked
                    mutated = True
                if clean_cat and (existing.category or "") != clean_cat:
                    existing.category = clean_cat
                    mutated = True
                if mutated:
                    updated.append(
                        {
                            "id": existing.id,
                            "title": existing.title,
                            "category": existing.category or "Chung",
                            "is_checked": bool(existing.is_checked),
                        }
                    )
                else:
                    skipped_duplicates.append(existing.title)
                continue

            new_item = ChecklistItem(
                id=str(uuid.uuid4()),
                event_id=event_id,
                title=clean_title,
                category=clean_cat or "Chung",
                is_checked=bool(raw_checked) if isinstance(raw_checked, bool) else False,
                assigned_to_user_id=None,
                created_by_id=actor_user_id,
                created_at=datetime.now(timezone.utc),
            )
            db.add(new_item)
            by_norm_title[norm_key] = new_item
            created.append(
                {
                    "id": new_item.id,
                    "title": new_item.title,
                    "category": new_item.category or "Chung",
                    "is_checked": bool(new_item.is_checked),
                }
            )

        if created or updated:
            await db.commit()

        return {
            "created": created,
            "updated": updated,
            "skipped_duplicates": skipped_duplicates,
            "total_items": len(by_norm_title),
        }

    @staticmethod
    async def persist_agent_chat_reply(
        db: AsyncSession,
        event_id: str,
        content: str,
        *,
        message_type: ChatMessageType = ChatMessageType.AGENT_QA,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ChatMessage:
        """Persist an AI assistant reply into `core.chat_messages`."""
        msg = ChatMessage(
            id=str(uuid.uuid4()),
            event_id=event_id,
            user_id=None,
            role=ChatRole.AI,
            message_type=message_type,
            content=content,
            metadata_=metadata,
            created_at=datetime.now(timezone.utc),
        )
        db.add(msg)
        await db.commit()
        return msg
