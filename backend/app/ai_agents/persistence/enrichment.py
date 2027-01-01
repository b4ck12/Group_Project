"""Stop-role predicates, chronological reindexing, and candidate/backup enrichment helpers."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.ai_agents.grounding.map_verifier import haversine_km, is_valid_place_id
from app.ai_agents.shared_helpers import (
    chronological_stop_key as _chronological_stop_key,
    to_vn_datetime as _to_vn_aware,  # noqa: F401
)
from app.ai_agents.state import PlaceStopDTO
from app.ai_agents.stop_guards import (
    OVERVIEW_LOGISTICS_ROLES,  # noqa: F401
    check_day_time_non_overlap,
    get_overview_role,
    is_fixed_checkout_stop,
)
from app.models.enums import StopCategory, StopStatus
from app.models.stop import PlanStop
from app.schemas.consensus import BackupOption, CandidateOption

_INACTIVE_STOP_STATUSES = (StopStatus.SKIPPED_ON_TRIP, StopStatus.REJECTED_IN_VOTE)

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
    check_day_time_non_overlap(
        candidate_start,
        candidate_end,
        other_stops,
        day_number=day_number,
        hint="Pick a free non-overlapping gap or shift the open stop first with `update_open_stop`.",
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


_OTA_HOTEL_ID_PREFIXES = ("agoda:", "google_hotels:", "ivivu:", "airbnb:")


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
    return lowered.startswith(("flight-", "intercity-"))


def is_overview_logistics_stop(metadata: Any) -> bool:
    return get_overview_role(metadata) is not None


def is_luggage_drop_stop(metadata: Any = None, slot_title: Optional[str] = None) -> bool:
    """Return True if stop metadata marks a fixed early-arrival luggage-drop anchor (Issue 100)."""
    if isinstance(metadata, dict) and metadata.get("is_luggage_drop"):
        return True
    if isinstance(slot_title, str) and "gửi hành lý" in slot_title.lower():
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
