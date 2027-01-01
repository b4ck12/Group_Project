"""Stage 3 and Stage 4 stop curation, editing, removal, and adaptation tools."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
import logging
import sys
from typing import Any, Callable, Dict, List, Literal, Optional

from pydantic import ValidationError

from app.ai_agents.grounding.geo_clustering import GeoClusteringService
from app.ai_agents.grounding.map_verifier import (
    MapVerifierService,
    PlaceCandidateInput,
    VerificationStatus,
    is_valid_place_id,
)
from app.ai_agents.persistence import (
    AgentPlanPersistenceService,
    ensure_real_backup_options,
    ensure_real_candidate_options,
    get_overview_role,
    is_fixed_checkout_stop,
    is_ota_hotel_ref_id,
    is_transport_ref_id,
)
from app.ai_agents.schemas import NextStopCurationOutput, NextStopInputSchema
from app.ai_agents.shared_helpers import (
    VN_TIMEZONE,
    db_plan_stop_to_dto as _db_plan_stop_to_dto,
    normalize_sort_dt as _normalize_sort_dt,
    parse_vn_iso_datetime as _parse_vn_iso_datetime,
    to_decimal as _to_decimal,
    to_vn_datetime as _to_vn_local,
)
from app.ai_agents.state import AgentMessageDTO, AgentState, PlaceStopDTO
from app.ai_agents.stop_guards import (
    check_day_time_non_overlap,
    check_trip_wide_place_uniqueness,
    compute_preceding_hop_metrics,
    enforce_half_day_distance_guard,
    resolve_target_stop,
    user_requested_late_night_dining as _user_requested_late_night_dining,
    validate_stop_local_time_guards as _validate_stop_local_time_guards,
    verify_or_hydrate_stop_tier2,
)
from app.ai_agents.toolkits.common import (
    _INACTIVE_STOP_STATUSES,
    _hydrate_stop_from_cached_hotel,
    _load_active_db_stops,
    _match_cached_hotel_entry,
    _normalize_enum_str,
    _normalize_next_stop_output_payload,
    _parse_optional_backups,
    _parse_optional_candidates,
    _queue_room_ui_broadcast,
    _sanitize_decimal_field,
)
from app.ai_agents.tools import (
    FunctionTool,
    build_model_schema_tool_definition,
    format_tool_definition,
)
from app.models.enums import StopCategory, StopStatus, TimeSlot, TransportMode
from app.services.routing_and_reviews_service import GeoMasterService

logger = logging.getLogger(__name__)


def _resolve_load_active_db_stops():
    pkg = sys.modules.get("app.ai_agents.toolkits")
    return getattr(pkg, "_load_active_db_stops", _load_active_db_stops)


def build_commit_next_stop_tool(
    *,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
    geo_service: Optional[GeoMasterService] = None,
) -> FunctionTool:
    """Validating single-stop commit gate for Progressive Phase 2 Curation (Issues 55, 56, 61, 63)."""
    verifier = map_verifier or MapVerifierService(require_verified_hours=False)
    clustering = geo_clustering or GeoClusteringService(
        geo_service=geo_service or GeoMasterService(),
        category_aware=True,
    )
    valid_categories = ", ".join(c.value for c in StopCategory)
    valid_slots = ", ".join(s.value for s in TimeSlot)
    description = (
        "Validate and commit ONE next chronological PlanStop onto AgentState without modifying "
        "confirmed stops. Runs +07:00 time/uniqueness guards, Tier-2 map check, Tier-3 category-/OSRM "
        "Distance Guard, budget check, and seeds 2-3 real nearby `candidate_options`."
    )
    tool_def = build_model_schema_tool_definition(
        name="commit_next_stop",
        description=description,
        model_cls=NextStopInputSchema,
    )

    async def _commit_next_stop(state: AgentState, output: Dict[str, Any]) -> Dict[str, Any]:
        if not state.macro_locked:
            raise ValueError("Progressive stop curation requires macro_locked=True.")
        if state.final_locked:
            raise ValueError("Cannot curate new stops because the itinerary is already final-locked.")

        normalized_output = _normalize_next_stop_output_payload(output)
        try:
            draft = NextStopCurationOutput.model_validate(normalized_output)
        except ValidationError as exc:
            concise_errors = [
                f"{'.'.join(str(p) for p in err.get('loc', ()))}: {err.get('msg')}"
                for err in exc.errors()[:6]
            ]
            raise ValueError(
                "Schema validation failed for `commit_next_stop`. "
                f"Allowed StopCategory: [{valid_categories}]; Allowed TimeSlot: [{valid_slots}]. "
                "Fix these exact fields and retry: " + "; ".join(concise_errors)
            ) from exc

        # Issue 114: Enforce requested_target_day deterministically when the user clicked
        # '+ Tìm điểm tiếp theo' on a specific Day tab.
        raw_req_day = state.get_turn_value("requested_target_day")
        if raw_req_day is not None:
            try:
                req_day_int: Optional[int] = int(raw_req_day)
            except (TypeError, ValueError):
                req_day_int = None
            if req_day_int is not None and req_day_int >= 1 and draft.stop.day_number != req_day_int:
                raise ValueError(
                    f"Day lock violation: the user requested a stop on Day {req_day_int} "
                    f"(requested_target_day={req_day_int}), but you attempted to commit a stop on "
                    f"Day {draft.stop.day_number}. Schedule this stop strictly inside a free "
                    f"non-overlapping window on Day {req_day_int}, or call `ask_user` if Day "
                    f"{req_day_int} genuinely has no valid time window left."
                )

        active_existing = [
            s for s in state.plan_stops if s.stop_status not in _INACTIVE_STOP_STATUSES
        ]
        is_checkout_anchor = (
            draft.stop.category == StopCategory.HOTEL
            and is_fixed_checkout_stop(draft.stop.metadata, draft.stop.slot_title)
        )
        is_grounded_transport = draft.stop.category == StopCategory.TRANSPORT

        # Issue 60 & 95: Enforce trip-wide cross-day place_ref_id uniqueness across ALL active stops,
        # exempting Day N fixed hotel check-out which intentionally reuses the Day 1 hotel place_ref_id.
        if not is_checkout_anchor:
            check_trip_wide_place_uniqueness(
                draft.stop,
                active_existing,
                hint="Do NOT repeat venues across days — pick a genuinely different real venue for this slot.",
            )

        same_day_active = [
            s for s in active_existing if s.day_number == draft.stop.day_number
        ]

        def _is_boundary_anchor(stop_obj: PlaceStopDTO) -> bool:
            if is_fixed_checkout_stop(stop_obj.metadata, stop_obj.slot_title):
                return True
            ov_r = get_overview_role(stop_obj.metadata)
            if ov_r in ("hotel_booking", "return_flight"):
                return True
            return False

        boundary_same_day = [s for s in same_day_active if _is_boundary_anchor(s)]
        non_boundary_same_day = [s for s in same_day_active if not _is_boundary_anchor(s)]

        # Issue 74 & 94: On the very first Day 1 curation of an intercity trip, deterministically
        # construct Mốc #1 (TRANSPORT, SELECTED_AFTER_VOTE) from the pre-computed live route
        # honoring any user-stated `preferred_departure_hhmm` (unless draft.stop is itself Mốc #1 TRANSPORT).
        pending_intercity_route = (
            state.get_turn_value("pending_intercity_departure_route")
            if len(active_existing) == 0
            and draft.stop.day_number == 1
            and not is_grounded_transport
            else None
        )
        departure_stop: Optional[PlaceStopDTO] = None
        if isinstance(pending_intercity_route, dict) and pending_intercity_route.get("origin_city"):
            dep_duration_min = max(15, int(pending_intercity_route.get("duration_minutes") or 60))
            stop2_start_vn = _to_vn_local(draft.stop.start_time)
            if draft.departure_start_time is not None:
                dep_start_vn = _to_vn_local(draft.departure_start_time)
            else:
                earliest_allowed = datetime.combine(
                    draft.stop.stop_date, time(4, 0), tzinfo=VN_TIMEZONE
                )
                inferred_start = stop2_start_vn - timedelta(minutes=dep_duration_min)
                pref_hhmm = pending_intercity_route.get("preferred_departure_hhmm")
                default_h, default_m = 7, 0
                if isinstance(pref_hhmm, str) and ":" in pref_hhmm:
                    try:
                        p_h, p_m = pref_hhmm.strip().split(":", 1)
                        cand_h, cand_m = int(p_h), int(p_m[:2])
                        if 4 <= cand_h <= 23 and 0 <= cand_m <= 59:
                            default_h, default_m = cand_h, cand_m
                    except ValueError:
                        pass
                default_start = datetime.combine(
                    draft.stop.stop_date, time(default_h, default_m), tzinfo=VN_TIMEZONE
                )
                dep_start_vn = (
                    default_start
                    if isinstance(pref_hhmm, str) and ":" in pref_hhmm and (default_start + timedelta(minutes=dep_duration_min)) <= stop2_start_vn
                    else max(earliest_allowed, min(inferred_start, default_start))
                )
            dep_end_vn = dep_start_vn + timedelta(minutes=dep_duration_min)
            if dep_start_vn.hour < 12:
                dep_slot = TimeSlot.MORNING
            elif dep_start_vn.hour < 18:
                dep_slot = TimeSlot.AFTERNOON
            else:
                dep_slot = TimeSlot.EVENING

            origin_label = str(pending_intercity_route["origin_city"]).strip()
            dest_label = str(
                pending_intercity_route.get("destination") or state.destination or ""
            ).strip()
            dist_km_val = float(pending_intercity_route.get("distance_km") or 0.0)
            dur_text = str(
                pending_intercity_route.get("duration_text") or f"{dep_duration_min} phút"
            )
            raw_tmode = str(pending_intercity_route.get("transport_mode") or "CAR").upper()
            tmode_enum = (
                TransportMode(raw_tmode)
                if raw_tmode in TransportMode._value2member_map_
                else TransportMode.CAR
            )
            raw_olat = pending_intercity_route.get("origin_lat")
            raw_olng = pending_intercity_route.get("origin_lng")
            dep_lat = (
                float(raw_olat)
                if isinstance(raw_olat, (int, float)) and -90.0 <= float(raw_olat) <= 90.0
                else draft.stop.lat
            )
            dep_lng = (
                float(raw_olng)
                if isinstance(raw_olng, (int, float)) and -180.0 <= float(raw_olng) <= 180.0
                else draft.stop.lng
            )
            dep_note = (
                draft.departure_note.strip()[:500]
                if isinstance(draft.departure_note, str) and draft.departure_note.strip()
                else f"Khởi hành từ {origin_label} đi {dest_label} (~{dist_km_val:.1f} km, khoảng {dur_text})."
            )
            departure_stop = PlaceStopDTO(
                day_number=1,
                stop_date=draft.stop.stop_date,
                time_slot=dep_slot,
                order_index=1,
                start_time=dep_start_vn,
                end_time=dep_end_vn,
                duration_minutes=dep_duration_min,
                slot_title="Khởi hành & Di chuyển",
                place_name=f"{origin_label} → {dest_label}"[:255],
                place_ref_id=f"intercity-departure-{state.event_id[:8]}-d1",
                address=f"{origin_label} → {dest_label}"[:500],
                category=StopCategory.TRANSPORT,
                lat=dep_lat,
                lng=dep_lng,
                estimated_cost=Decimal("0"),
                cost_per_person=Decimal("0"),
                transport_mode=tmode_enum,
                transit_duration_minutes=dep_duration_min,
                transit_distance_km=round(dist_km_val, 2),
                transit_cost=Decimal("0"),
                stop_status=StopStatus.SELECTED_AFTER_VOTE,
                is_initial_stop=True,
                is_finalized_stop=False,
                candidate_options=[],
                backup_options=[],
                note=dep_note,
            )
            departure_stop = _validate_stop_local_time_guards(
                departure_stop,
                prev_same_day_stop=None,
                allow_late_night_dining=True,
            )

        next_order_idx = (
            2
            if departure_stop is not None
            else max((s.order_index for s in same_day_active), default=0) + 1
        )
        candidate_stop = draft.stop.model_copy(
            update={
                "order_index": next_order_idx,
                "stop_status": (
                    StopStatus.SELECTED_AFTER_VOTE
                    if is_checkout_anchor
                    else StopStatus.VOTING_OPEN
                ),
                "is_initial_stop": True,
                "is_finalized_stop": False,
            }
        )

        # Issue 61, 74, 95 & 100: Gap-aware Asia/Ho_Chi_Minh (+07:00) chronological & non-overlap guards.
        # Allow filling intra-day free windows BEFORE pre-anchored boundary blocks (e.g., 08:45–14:00 before
        # Day 1 14:00 hotel check-in, or Day N morning before 11:00 check-out / afternoon before return_flight - 90m),
        # while enforcing strict chronological progression within regular stops and zero overlap with any stop!
        cand_end_preview = _to_vn_local(candidate_stop.end_time)

        if departure_stop is not None:
            prev_same_day_stop = departure_stop
        elif non_boundary_same_day:
            # Find boundary blocks strictly AFTER candidate_stop; if inserting in a gap before a boundary,
            # only enforce chronological ordering against non-boundary stops in or before that gap.
            has_boundary_after = any(
                _to_vn_local(b.start_time) >= cand_end_preview for b in boundary_same_day
            )
            if has_boundary_after:
                earlier_non_boundary = [
                    s
                    for s in non_boundary_same_day
                    if _to_vn_local(s.start_time) < cand_end_preview
                ]
                prev_same_day_stop = (
                    max(earlier_non_boundary, key=lambda s: (_normalize_sort_dt(s.end_time), s.order_index))
                    if earlier_non_boundary
                    else None
                )
            else:
                prev_same_day_stop = max(
                    non_boundary_same_day,
                    key=lambda s: (_normalize_sort_dt(s.end_time), s.order_index),
                )
        else:
            prev_same_day_stop = None

        candidate_stop = _validate_stop_local_time_guards(
            candidate_stop,
            prev_same_day_stop=prev_same_day_stop,
            allow_late_night_dining=_user_requested_late_night_dining(state) or is_grounded_transport,
        )

        if same_day_active and not is_checkout_anchor:
            check_day_time_non_overlap(
                candidate_stop.start_time,
                candidate_stop.end_time,
                same_day_active,
                day_number=candidate_stop.day_number,
                candidate_place_name=candidate_stop.place_name,
                is_grounded_transport=is_grounded_transport,
                check_return_flight_buffer=True,
                hint="Schedule this stop strictly inside a free non-overlapping window.",
            )

        # Tier-2 live map & opening-hours check on THAT 1 destination stop only:
        # - Issue 94: Grounded intercity TRANSPORT legs (outbound/return flights or road legs) bypass MapVerifier.
        # - Issue 95: Fixed Day N HOTEL check-out reuses Day 1 hotel coords & bypasses MapVerifier / Distance Guard.
        # - Issue 91: StopCategory.HOTEL matching cached_hotel_pool accepts canonical OTA hotel IDs directly.
        if is_checkout_anchor:
            day1_hotel = next(
                (
                    s
                    for s in active_existing
                    if s.category == StopCategory.HOTEL
                    and not is_fixed_checkout_stop(s.metadata, s.slot_title)
                ),
                None,
            )
            co_meta = dict(candidate_stop.metadata or {})
            co_meta["fixed_anchor"] = True
            co_meta["is_hotel_checkout"] = True
            co_meta.setdefault("slot_title", "Trả phòng & dọn đồ")
            grounded_stop = candidate_stop.model_copy(
                update={
                    "slot_title": candidate_stop.slot_title or "Trả phòng & dọn đồ",
                    "place_name": day1_hotel.place_name if day1_hotel else candidate_stop.place_name,
                    "place_ref_id": day1_hotel.place_ref_id if day1_hotel else candidate_stop.place_ref_id,
                    "address": day1_hotel.address if day1_hotel else candidate_stop.address,
                    "lat": day1_hotel.lat if day1_hotel else candidate_stop.lat,
                    "lng": day1_hotel.lng if day1_hotel else candidate_stop.lng,
                    "estimated_cost": Decimal("0"),
                    "cost_per_person": Decimal("0"),
                    "transit_cost": Decimal("0"),
                    "stop_status": StopStatus.SELECTED_AFTER_VOTE,
                    "candidate_options": [],
                    "backup_options": [],
                    "metadata": co_meta,
                }
            )
        elif is_grounded_transport:
            # Issue 94 & 97: Keep real per-person flight fare on the stop card (never show "Miễn phí");
            # double-counting is prevented in the running-budget sum below instead of zeroing estimated_cost.
            grounded_stop = candidate_stop.model_copy(
                update={
                    "backup_options": [],
                }
            )
        else:
            grounded_stop = await verify_or_hydrate_stop_tier2(
                candidate_stop,
                state=state,
                verifier=verifier,
                match_cached_hotel_fn=_match_cached_hotel_entry,
                hydrate_hotel_fn=_hydrate_stop_from_cached_hotel,
                rejection_hint="Choose another real venue from search_places, search_hotels, or cached_poi_pool and retry.",
            )

        # Tier-3 Distance Guard ONLY against already-confirmed/active DESTINATION stops in the same (day_number, half_day)
        last_guard_hop = None
        if not is_grounded_transport and not is_checkout_anchor:
            last_guard_hop = await enforce_half_day_distance_guard(
                grounded_stop,
                same_day_active,
                clustering=clustering,
                group_size=state.group_size,
                extra_hint=(
                    "Keep dining/cafe/shopping stops within <= 2.5 km & <= 20 min, and attractions "
                    "within <= 30 min road time (<= 12 km), or schedule far landmarks as a solo MORNING stop."
                ),
            )

        # Derive transit hop metrics from immediately preceding chronological DESTINATION stop on the same day
        if not is_grounded_transport and not is_checkout_anchor:
            hop = await compute_preceding_hop_metrics(
                grounded_stop,
                same_day_active,
                clustering=clustering,
                group_size=state.group_size,
                exclude_fixed_checkout=True,
                precomputed_hop=last_guard_hop,
            )
            if hop is not None:
                grounded_stop = grounded_stop.model_copy(
                    update={
                        "transport_mode": hop.transport_mode,
                        "transit_duration_minutes": hop.duration_minutes,
                        "transit_distance_km": hop.road_distance_km,
                        "transit_cost": hop.transit_cost,
                    }
                )
            elif departure_stop is not None:
                # First destination stop right after Mốc #1: intercity leg is already displayed on Mốc #1
                grounded_stop = grounded_stop.model_copy(
                    update={
                        "transit_duration_minutes": 0,
                        "transit_distance_km": 0.0,
                        "transit_cost": Decimal("0"),
                    }
                )

        # Pre-populate 2-3 real nearby (<= 2.5 km) votable candidate_options & real backup_options
        if not is_checkout_anchor:
            used_place_ids = {s.place_ref_id for s in active_existing if s.place_ref_id}
            if is_grounded_transport:
                # Keep supplied flight/transit candidate_options verbatim (with start_time/end_time), zero backups
                grounded_stop = grounded_stop.model_copy(update={"backup_options": []})
            else:
                filtered_backups = [
                    b
                    for b in (grounded_stop.backup_options or [])
                    if b.place_ref_id not in used_place_ids
                ]
                grounded_stop = grounded_stop.model_copy(update={"backup_options": filtered_backups})
                ensured_candidates = ensure_real_candidate_options(
                    grounded_stop,
                    excluded_place_ref_ids=used_place_ids,
                )
                grounded_stop = grounded_stop.model_copy(
                    update={"candidate_options": ensured_candidates}
                )
                hotel_or_poi_pool = (
                    state.cached_hotel_pool
                    if grounded_stop.category == StopCategory.HOTEL
                    and state.cached_hotel_pool
                    else (state.cached_poi_pool or None)
                )
                ensured_backups = ensure_real_backup_options(
                    grounded_stop,
                    excluded_place_ref_ids=used_place_ids,
                    cached_poi_pool=hotel_or_poi_pool,
                )
                grounded_stop = grounded_stop.model_copy(
                    update={"backup_options": ensured_backups}
                )

        # Running-budget check across already-committed stops + this new stop.
        # Issue 97: Exclude StopCategory.TRANSPORT estimated_cost when `transit_info` already holds
        # intercity transit budget so displaying real flight fares on cards never double-counts budget.
        transit_cost = (
            state.transit_info.total_transit_cost
            if state.transit_info and not state.transit_info.is_prebooked
            else Decimal("0")
        )
        exclude_transport_fares = transit_cost > Decimal("0")
        already_committed_cost = transit_cost + sum(
            (
                (Decimal("0") if (exclude_transport_fares and s.category == StopCategory.TRANSPORT) else s.estimated_cost)
                + s.transit_cost
                for s in active_existing
            ),
            Decimal("0"),
        )
        new_stop_cost_for_budget = (
            Decimal("0")
            if (exclude_transport_fares and grounded_stop.category == StopCategory.TRANSPORT)
            else grounded_stop.estimated_cost
        )
        new_running_cost = (
            already_committed_cost + new_stop_cost_for_budget + grounded_stop.transit_cost
        )
        budget_limit = state.effective_total_budget()
        if (
            budget_limit is not None
            and budget_limit > Decimal("0")
            and new_running_cost > (budget_limit * Decimal("1.05"))
            and not draft.over_budget_warning
        ):
            overrun = new_running_cost - budget_limit
            raise ValueError(
                f"Adding '{grounded_stop.place_name}' brings running total to "
                f"{int(new_running_cost):,} VND, exceeding user budget ({int(budget_limit):,} VND) "
                f"by {int(overrun):,} VND (>5%). Pick a cheaper real venue or set over_budget_warning."
            )

        # Append cleanly without touching existing confirmed stops
        if departure_stop is not None:
            state.plan_stops = [*state.plan_stops, departure_stop, grounded_stop]
        else:
            state.plan_stops = [*state.plan_stops, grounded_stop]
        state.running_cost = new_running_cost
        state.pending_questions = []
        state.missing_fields = []
        state.suggested_options = []
        state.set_turn_value("last_curated_stop", grounded_stop.model_dump(mode="json"))
        if departure_stop is not None:
            state.set_turn_value("last_curated_departure_stop", departure_stop.model_dump(mode="json"))
        state.user_desires = {
            **(state.user_desires or {}),
            "is_day_complete": bool(draft.is_day_complete),
            "is_itinerary_complete": bool(draft.is_itinerary_complete),
        }
        state.messages.append(AgentMessageDTO(role="assistant", content=draft.summary))
        result_payload: Dict[str, Any] = {
            "status": "committed",
            "day_number": grounded_stop.day_number,
            "order_index": grounded_stop.order_index,
            "place_name": grounded_stop.place_name,
            "place_ref_id": grounded_stop.place_ref_id,
            "candidates_count": len(grounded_stop.candidate_options),
            "running_cost": str(new_running_cost),
            "is_day_complete": bool(draft.is_day_complete),
            "is_itinerary_complete": bool(draft.is_itinerary_complete),
            "over_budget_warning": draft.over_budget_warning,
            "summary": draft.summary,
        }
        if departure_stop is not None:
            result_payload["departure_stop"] = {
                "order_index": departure_stop.order_index,
                "place_name": departure_stop.place_name,
                "start_time": departure_stop.start_time.isoformat(timespec="seconds"),
                "end_time": departure_stop.end_time.isoformat(timespec="seconds"),
                "transport_mode": departure_stop.transport_mode.value,
                "distance_km": departure_stop.transit_distance_km,
                "duration_minutes": departure_stop.transit_duration_minutes,
            }
        return result_payload

    return FunctionTool(
        func=_commit_next_stop,
        name="commit_next_stop",
        description=description,
        tool_definition=tool_def,
    )



def build_add_stop_candidate_option_tool(
    session_factory: Optional[Callable[[], Any]] = None,
) -> FunctionTool:
    """Guarded tool to append 1-5 verified real options into a stop's candidate_options before final_locked (Issues 45, 65)."""
    description = (
        "Add 1-5 real venue, hotel, or flight options (from `search_places`, `search_hotels`, "
        "or `search_flights`) into a stop's `candidate_options` for the SAME slot in one call "
        "before final lock (auto-reopens confirmed stops to `VOTING_OPEN`)."
    )
    tool_def = format_tool_definition(
        name="add_stop_candidate_option",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "candidates": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 5,
                    "description": "1-5 candidate options to append to the target stop.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "place_name": {"type": "string"},
                            "place_ref_id": {"type": "string"},
                            "category": {
                                "type": "string",
                                "enum": [
                                    "ATTRACTION",
                                    "RESTAURANT",
                                    "CAFE",
                                    "HOTEL",
                                    "ENTERTAINMENT",
                                    "TRANSPORT",
                                    "SHOPPING",
                                    "OTHER",
                                ],
                            },
                            "address": {"type": "string"},
                            "lat": {"type": "number"},
                            "lng": {"type": "number"},
                            "estimated_cost": {"type": "number", "description": "VND (>= 0)."},
                            "reason": {"type": "string"},
                            "start_time": {
                                "type": "string",
                                "description": "+07:00 ISO start (flights/scheduled).",
                            },
                            "end_time": {
                                "type": "string",
                                "description": "+07:00 ISO end (flights/scheduled).",
                            },
                            "duration_minutes": {"type": "integer"},
                        },
                        "required": ["place_name", "place_ref_id"],
                    },
                },
                "stop_id": {"type": "string"},
                "target_place_ref_id": {"type": "string"},
                "target_place_name": {"type": "string"},
                "day_number": {"type": "integer"},
                "order_index": {"type": "integer"},
            },
            "required": ["candidates"],
        },
    )

    async def add_stop_candidate_option(
        state: AgentState,
        candidates: Optional[List[Dict[str, Any]]] = None,
        place_name: Optional[str] = None,
        place_ref_id: Optional[str] = None,
        category: Optional[str] = None,
        address: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        estimated_cost: Optional[float] = None,
        reason: Optional[str] = None,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        duration_minutes: Optional[int] = None,
        stop_id: Optional[str] = None,
        target_place_ref_id: Optional[str] = None,
        target_place_name: Optional[str] = None,
        day_number: Optional[int] = None,
        order_index: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not state.macro_locked:
            raise ValueError(
                "Cannot add stop candidates before the macro plan is locked by the Host."
            )
        if state.final_locked:
            raise ValueError(
                "Cannot add stop candidates because the plan is already final-locked."
            )
        if session_factory is None:
            raise ValueError("Database session_factory is required to persist stop candidates.")

        if candidates is not None:
            if not isinstance(candidates, list) or not candidates:
                raise ValueError("candidates must be a non-empty list of 1-5 options.")
            parsed_candidates: List[Dict[str, Any]] = []
            for idx, item in enumerate(candidates[:5]):
                if not isinstance(item, dict):
                    raise ValueError(f"candidates[{idx}] must be an object.")
                ref = str(item.get("place_ref_id") or "").strip()
                name = str(item.get("place_name") or "").strip()
                if not ref or not name:
                    raise ValueError(
                        f"candidates[{idx}] requires non-empty place_name and place_ref_id; "
                        "call `search_places`, `search_hotels`, or `search_flights` first."
                    )
                entry = dict(item)
                if entry.get("start_time"):
                    entry["start_time"] = _parse_vn_iso_datetime(
                        str(entry["start_time"]), f"candidates[{idx}].start_time"
                    )
                if entry.get("end_time"):
                    entry["end_time"] = _parse_vn_iso_datetime(
                        str(entry["end_time"]), f"candidates[{idx}].end_time"
                    )
                parsed_candidates.append(entry)
            async with session_factory() as db_session:
                res = await AgentPlanPersistenceService.add_stop_candidate_options_in_room(
                    db_session,
                    state.event_id,
                    candidates=parsed_candidates,
                    stop_id=stop_id,
                    target_place_ref_id=target_place_ref_id,
                    target_place_name=target_place_name,
                    day_number=day_number,
                    order_index=order_index,
                )
        else:
            if not place_ref_id or not place_ref_id.strip():
                raise ValueError(
                    "place_ref_id is required; call `search_places`, `search_hotels`, or `search_flights` first."
                )
            if not place_name or not place_name.strip():
                raise ValueError("place_name is required.")
            parsed_start = _parse_vn_iso_datetime(start_time, "start_time") if start_time else None
            parsed_end = _parse_vn_iso_datetime(end_time, "end_time") if end_time else None
            async with session_factory() as db_session:
                res = await AgentPlanPersistenceService.add_stop_candidate_option_in_room(
                    db_session,
                    state.event_id,
                    place_name=place_name,
                    place_ref_id=place_ref_id,
                    category=category,
                    address=address,
                    lat=lat,
                    lng=lng,
                    estimated_cost=estimated_cost,
                    reason=reason,
                    start_time=parsed_start,
                    end_time=parsed_end,
                    duration_minutes=duration_minutes,
                    stop_id=stop_id,
                    target_place_ref_id=target_place_ref_id,
                    target_place_name=target_place_name,
                    day_number=day_number,
                    order_index=order_index,
                )

        ws_action = (
            "stop_reopened_with_candidate"
            if res.get("reopened")
            else "stop_candidate_suggested"
        )
        _queue_room_ui_broadcast(
            state,
            "plan:updated",
            {
                "action": ws_action,
                "plan_id": res["plan_id"],
                "stop_id": res["stop_id"],
                "day_number": res.get("day_number"),
                "overview_role": res.get("overview_role"),
                "added_candidate_id": res["added_candidate_id"],
                "added_candidate_ids": res.get("added_candidate_ids") or [res["added_candidate_id"]],
                "reopened": bool(res.get("reopened")),
            },
        )
        return {
            "status": "reopened_and_added" if res.get("reopened") else "added",
            **res,
        }

    return FunctionTool(
        func=add_stop_candidate_option,
        name="add_stop_candidate_option",
        description=description,
        tool_definition=tool_def,
    )



def build_insert_plan_stop_tool(
    session_factory: Optional[Callable[[], Any]] = None,
    *,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
    geo_service: Optional[GeoMasterService] = None,
) -> FunctionTool:
    """Guarded tool to insert a brand-new VOTING_OPEN PlanStop into a free non-overlapping gap (Issue 64)."""
    verifier = map_verifier or MapVerifierService(require_verified_hours=False)
    clustering = geo_clustering or GeoClusteringService(
        geo_service=geo_service or GeoMasterService(),
        category_aware=True,
    )
    description = (
        "Insert a new `VOTING_OPEN` stop into a free non-overlapping gap before final lock "
        "(validates +07:00 time, uniqueness, Tier-2/3 guards, and re-indexes `1..N`)."
    )
    tool_def = format_tool_definition(
        name="insert_plan_stop",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "day_number": {"type": "integer"},
                "stop_date": {"type": "string", "description": "YYYY-MM-DD (inferred if omitted)."},
                "time_slot": {"type": "string", "enum": ["MORNING", "AFTERNOON", "EVENING"]},
                "start_time": {"type": "string", "description": "+07:00 ISO start."},
                "end_time": {"type": "string", "description": "+07:00 ISO end."},
                "slot_title": {"type": "string", "description": "2-6 word Vietnamese activity title (not venue name)."},
                "place_name": {"type": "string"},
                "place_ref_id": {"type": "string"},
                "category": {
                    "type": "string",
                    "enum": ["ATTRACTION", "RESTAURANT", "CAFE", "HOTEL", "ENTERTAINMENT", "TRANSPORT", "SHOPPING", "OTHER"],
                },
                "address": {"type": "string"},
                "lat": {"type": "number"},
                "lng": {"type": "number"},
                "estimated_cost": {"type": "number", "description": "Total group VND (>= 0)."},
                "overview_role": {
                    "type": "string",
                    "enum": ["outbound_flight", "return_flight", "hotel_booking"],
                    "description": "Stage 3 Overview ('Tổng Quan') logistics role.",
                },
                "note": {"type": "string"},
                "candidate_options": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "place_name": {"type": "string"},
                            "place_ref_id": {"type": "string"},
                            "category": {"type": "string"},
                            "address": {"type": "string"},
                            "lat": {"type": "number"},
                            "lng": {"type": "number"},
                            "estimated_cost": {"type": "number"},
                            "distance_km": {"type": "number"},
                            "description": {"type": "string"},
                        },
                        "required": ["place_name", "place_ref_id"],
                    },
                },
                "backup_options": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "place_name": {"type": "string"},
                            "place_ref_id": {"type": "string"},
                            "category": {"type": "string"},
                            "estimated_cost": {"type": "number"},
                            "distance_km": {"type": "number"},
                        },
                        "required": ["place_name", "place_ref_id"],
                    },
                },
            },
            "required": [
                "day_number",
                "time_slot",
                "start_time",
                "end_time",
                "place_name",
                "place_ref_id",
                "category",
                "address",
                "lat",
                "lng",
            ],
        },
    )

    async def insert_plan_stop(
        state: AgentState,
        day_number: int,
        time_slot: str,
        start_time: str,
        end_time: str,
        place_name: str,
        place_ref_id: str,
        category: str,
        address: str,
        lat: float,
        lng: float,
        stop_date: Optional[str] = None,
        slot_title: Optional[str] = None,
        estimated_cost: Optional[Any] = 0,
        overview_role: Optional[Literal["outbound_flight", "return_flight", "hotel_booking"]] = None,
        note: Optional[str] = None,
        candidate_options: Optional[List[Dict[str, Any]]] = None,
        backup_options: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if not state.macro_locked:
            raise ValueError("Cannot insert a new stop before the macro plan is locked by the Host.")
        if state.final_locked:
            raise ValueError("Cannot insert a new stop because the itinerary is already final-locked.")
        if session_factory is None:
            raise ValueError("Database session_factory is required to insert a PlanStop.")

        norm_cat = _normalize_enum_str(category)
        if norm_cat not in StopCategory._value2member_map_:
            raise ValueError(
                f"Invalid category '{category}'. Allowed: {[c.value for c in StopCategory]}."
            )
        cat_enum = StopCategory(norm_cat)

        clean_ref = (place_ref_id or "").strip()
        clean_overview_role = (overview_role or "").strip().lower() or None
        if clean_overview_role not in (None, "outbound_flight", "return_flight", "hotel_booking"):
            raise ValueError(
                "overview_role must be one of 'outbound_flight', 'return_flight', or 'hotel_booking'."
            )
        is_flight_or_transport = cat_enum == StopCategory.TRANSPORT or clean_overview_role in (
            "outbound_flight",
            "return_flight",
        )
        is_ota_hotel_ref = cat_enum == StopCategory.HOTEL and is_ota_hotel_ref_id(clean_ref)
        if not clean_ref or (not is_flight_or_transport and not is_ota_hotel_ref and not is_valid_place_id(clean_ref)):
            raise ValueError(
                f"Invalid `place_ref_id='{place_ref_id}'`. Call `search_places` first and use its exact real `place_id`."
            )

        norm_slot = _normalize_enum_str(time_slot)
        if norm_slot not in TimeSlot._value2member_map_:
            raise ValueError(
                f"Invalid time_slot '{time_slot}'. Allowed: {[s.value for s in TimeSlot]}."
            )
        slot_enum = TimeSlot(norm_slot)

        start_dt = _parse_vn_iso_datetime(start_time, "start_time")
        end_dt = _parse_vn_iso_datetime(end_time, "end_time")
        if end_dt <= start_dt:
            raise ValueError("end_time must be strictly after start_time.")
        duration_min = max(1, int((end_dt - start_dt).total_seconds() // 60))

        parsed_stop_date = (
            date.fromisoformat(stop_date.strip()[:10])
            if isinstance(stop_date, str) and stop_date.strip()
            else start_dt.date()
        )
        cost_dec = _to_decimal(_sanitize_decimal_field(estimated_cost)) or Decimal("0")

        parsed_cands = _parse_optional_candidates(
            candidate_options, day_number=int(day_number), fallback_category=cat_enum
        )
        parsed_backups = _parse_optional_backups(backup_options, fallback_category=cat_enum)

        stop_metadata: Dict[str, Any] = {}
        if isinstance(slot_title, str) and slot_title.strip():
            stop_metadata["slot_title"] = slot_title.strip()[:120]
        if clean_overview_role:
            stop_metadata["overview_role"] = clean_overview_role
            if clean_overview_role == "outbound_flight":
                stop_metadata["flight_leg"] = "outbound"
                stop_metadata["price_unit"] = "per_person"
            elif clean_overview_role == "return_flight":
                stop_metadata["flight_leg"] = "return"
                stop_metadata["price_unit"] = "per_person"
            elif clean_overview_role == "hotel_booking":
                stop_metadata["price_unit"] = "total_stay"

        candidate_dto = PlaceStopDTO(
            day_number=int(day_number),
            stop_date=parsed_stop_date,
            time_slot=slot_enum,
            order_index=1,
            start_time=start_dt,
            end_time=end_dt,
            duration_minutes=duration_min,
            slot_title=(
                slot_title.strip()[:120]
                if isinstance(slot_title, str) and slot_title.strip()
                else None
            ),
            place_name=place_name.strip()[:255],
            place_ref_id=clean_ref[:255],
            address=address.strip()[:500],
            category=cat_enum,
            lat=float(lat),
            lng=float(lng),
            estimated_cost=cost_dec,
            transport_mode=(
                TransportMode.FLIGHT
                if clean_overview_role in ("outbound_flight", "return_flight")
                else TransportMode.TAXI_GRAB
            ),
            stop_status=StopStatus.VOTING_OPEN,
            is_initial_stop=True,
            is_finalized_stop=False,
            candidate_options=parsed_cands,
            backup_options=parsed_backups,
            note=note.strip()[:500] if isinstance(note, str) and note.strip() else None,
            metadata=stop_metadata,
        )

        # Round 8 local +07:00 date, time-slot, and pre-dawn dining guards (mid-day insert: no append-only prev_end)
        candidate_dto = _validate_stop_local_time_guards(
            candidate_dto,
            prev_same_day_stop=None,
            allow_late_night_dining=_user_requested_late_night_dining(state),
        )

        _plan, db_active_stops = await _resolve_load_active_db_stops()(session_factory, state.event_id)
        existing_dtos = [
            _db_plan_stop_to_dto(row, destination=state.destination) for row in db_active_stops
        ]

        # Trip-wide cross-day place_ref_id uniqueness
        check_trip_wide_place_uniqueness(candidate_dto, existing_dtos)

        # Non-overlap check against all active stops on target day_number
        same_day_dtos = [s for s in existing_dtos if s.day_number == candidate_dto.day_number]
        check_day_time_non_overlap(
            start_dt,
            end_dt,
            same_day_dtos,
            day_number=candidate_dto.day_number,
            hint="Choose a free gap or call `update_open_stop` to shift the conflicting open stop first.",
        )

        # Tier-2 live map & opening-hours check (bypass for TRANSPORT / Overview flight legs / OTA hotels)
        if is_flight_or_transport or is_ota_hotel_ref:
            grounded_stop = candidate_dto
        else:
            grounded_stop = await verify_or_hydrate_stop_tier2(
                candidate_dto,
                state=state,
                verifier=verifier,
                rejection_hint="Pick another real venue from search_places.",
            )

        # Tier-3 category-/OSRM-aware Distance Guard against same-(day_number, half_day) DESTINATION neighbors
        await enforce_half_day_distance_guard(
            grounded_stop,
            same_day_dtos,
            clustering=clustering,
            group_size=state.group_size,
        )

        # Compute transit metrics from immediately preceding chronological DESTINATION stop on the same day
        hop = await compute_preceding_hop_metrics(
            grounded_stop,
            same_day_dtos,
            clustering=clustering,
            group_size=state.group_size,
        )
        if hop is not None:
            grounded_stop = grounded_stop.model_copy(
                update={
                    "transport_mode": hop.transport_mode,
                    "transit_duration_minutes": hop.duration_minutes,
                    "transit_distance_km": hop.road_distance_km,
                    "transit_cost": hop.transit_cost,
                }
            )

        used_place_ids = {s.place_ref_id for s in existing_dtos if s.place_ref_id}
        filtered_backups = [
            b for b in (grounded_stop.backup_options or []) if b.place_ref_id not in used_place_ids
        ]
        grounded_stop = grounded_stop.model_copy(update={"backup_options": filtered_backups})
        ensured_cands = ensure_real_candidate_options(
            grounded_stop, excluded_place_ref_ids=used_place_ids
        )
        grounded_stop = grounded_stop.model_copy(update={"candidate_options": ensured_cands})

        async with session_factory() as db_session:
            res = await AgentPlanPersistenceService.insert_plan_stop_in_room(
                db_session,
                state.event_id,
                grounded_stop,
            )

        _queue_room_ui_broadcast(
            state,
            "plan:updated",
            {
                "action": "stop_inserted",
                "plan_id": res["plan_id"],
                "stop_id": res["stop_id"],
                "day_number": res["day_number"],
                "order_index": res["order_index"],
            },
        )
        return {"status": "inserted", **res}

    return FunctionTool(
        func=insert_plan_stop,
        name="insert_plan_stop",
        description=description,
        tool_definition=tool_def,
    )


def build_update_open_stop_tool(
    session_factory: Optional[Callable[[], Any]] = None,
    *,
    map_verifier: Optional[MapVerifierService] = None,
    geo_clustering: Optional[GeoClusteringService] = None,
    geo_service: Optional[GeoMasterService] = None,
) -> FunctionTool:
    """Guarded tool to reschedule and/or replace an unconfirmed VOTING_OPEN stop (Issue 64)."""
    verifier = map_verifier or MapVerifierService(require_verified_hours=False)
    clustering = geo_clustering or GeoClusteringService(
        geo_service=geo_service or GeoMasterService(),
        category_aware=True,
    )
    description = (
        "Reschedule or replace a `VOTING_OPEN` stop before final lock (on confirmed stops, allows "
        "time/title-only shifts while keeping venue & status intact). Validates +07:00 guards, "
        "non-overlap, uniqueness, Tier-2/3, and re-indexes `1..N`."
    )
    tool_def = format_tool_definition(
        name="update_open_stop",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "stop_id": {"type": "string"},
                "target_place_ref_id": {"type": "string"},
                "target_place_name": {"type": "string"},
                "day_number": {"type": "integer"},
                "order_index": {"type": "integer"},
                "stop_date": {"type": "string", "description": "YYYY-MM-DD."},
                "time_slot": {"type": "string", "enum": ["MORNING", "AFTERNOON", "EVENING"]},
                "start_time": {"type": "string", "description": "+07:00 ISO start."},
                "end_time": {"type": "string", "description": "+07:00 ISO end."},
                "slot_title": {"type": "string", "description": "2-6 word Vietnamese activity title."},
                "place_name": {"type": "string"},
                "place_ref_id": {"type": "string"},
                "category": {
                    "type": "string",
                    "enum": ["ATTRACTION", "RESTAURANT", "CAFE", "HOTEL", "ENTERTAINMENT", "TRANSPORT", "SHOPPING", "OTHER"],
                },
                "address": {"type": "string"},
                "lat": {"type": "number"},
                "lng": {"type": "number"},
                "estimated_cost": {"type": "number", "description": "Total group VND (>= 0)."},
                "note": {"type": "string"},
                "candidate_options": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "place_name": {"type": "string"},
                            "place_ref_id": {"type": "string"},
                            "category": {"type": "string"},
                            "address": {"type": "string"},
                            "lat": {"type": "number"},
                            "lng": {"type": "number"},
                            "estimated_cost": {"type": "number"},
                            "distance_km": {"type": "number"},
                            "description": {"type": "string"},
                            "start_time": {"type": "string"},
                            "end_time": {"type": "string"},
                            "duration_minutes": {"type": "integer"},
                        },
                        "required": ["place_name", "place_ref_id"],
                    },
                },
                "backup_options": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "place_name": {"type": "string"},
                            "place_ref_id": {"type": "string"},
                            "category": {"type": "string"},
                            "estimated_cost": {"type": "number"},
                            "distance_km": {"type": "number"},
                        },
                        "required": ["place_name", "place_ref_id"],
                    },
                },
            },
            "required": [],
        },
    )

    async def update_open_stop(
        state: AgentState,
        stop_id: Optional[str] = None,
        target_place_ref_id: Optional[str] = None,
        target_place_name: Optional[str] = None,
        day_number: Optional[int] = None,
        order_index: Optional[int] = None,
        stop_date: Optional[str] = None,
        time_slot: Optional[str] = None,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        slot_title: Optional[str] = None,
        place_name: Optional[str] = None,
        place_ref_id: Optional[str] = None,
        category: Optional[str] = None,
        address: Optional[str] = None,
        lat: Optional[float] = None,
        lng: Optional[float] = None,
        estimated_cost: Optional[Any] = None,
        note: Optional[str] = None,
        candidate_options: Optional[List[Dict[str, Any]]] = None,
        backup_options: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        if not state.macro_locked:
            raise ValueError("Cannot update stops before the macro plan is locked by the Host.")
        if state.final_locked:
            raise ValueError("Cannot update open stops because the itinerary is already final-locked.")
        if session_factory is None:
            raise ValueError("Database session_factory is required to update an open PlanStop.")

        _plan, db_active_stops = await _resolve_load_active_db_stops()(session_factory, state.event_id)
        if not db_active_stops:
            raise ValueError("No active stops exist in this plan.")

        target_row = resolve_target_stop(
            db_active_stops,
            stop_id=stop_id,
            target_place_ref_id=target_place_ref_id,
            target_place_name=target_place_name,
            day_number=day_number,
            order_index=order_index,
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
        if target_row.stop_status == StopStatus.SELECTED_AFTER_VOTE:
            if has_venue_or_candidate_change:
                raise ValueError(
                    f"Stop '{target_row.place_name}' is already confirmed ({target_row.stop_status.value}) "
                    "and venue/candidate changes are blocked via `update_open_stop`. Call "
                    "`add_stop_candidate_option` to add a new alternative and reopen voting, or ask "
                    "the Host to click 'Mở lại chọn'. Schedule-time-only adjustments (`start_time`, "
                    "`end_time`, `time_slot`, `stop_date`, `slot_title`) are allowed while keeping "
                    "the stop confirmed."
                )
        elif target_row.stop_status != StopStatus.VOTING_OPEN:
            raise ValueError(
                f"Stop '{target_row.place_name}' has status ({target_row.stop_status.value}) "
                "and cannot be modified with `update_open_stop`."
            )

        base_dto = _db_plan_stop_to_dto(target_row, destination=state.destination)
        new_start_dt = (
            _parse_vn_iso_datetime(start_time, "start_time")
            if start_time is not None
            else base_dto.start_time
        )
        new_end_dt = (
            _parse_vn_iso_datetime(end_time, "end_time")
            if end_time is not None
            else base_dto.end_time
        )
        if new_end_dt <= new_start_dt:
            raise ValueError("end_time must be strictly after start_time.")
        new_duration_min = max(1, int((new_end_dt - new_start_dt).total_seconds() // 60))

        new_stop_date = (
            date.fromisoformat(stop_date.strip()[:10])
            if isinstance(stop_date, str) and stop_date.strip()
            else (new_start_dt.date() if start_time is not None else base_dto.stop_date)
        )

        new_slot_enum = base_dto.time_slot
        if time_slot is not None:
            norm_slot = _normalize_enum_str(time_slot)
            if norm_slot not in TimeSlot._value2member_map_:
                raise ValueError(
                    f"Invalid time_slot '{time_slot}'. Allowed: {[s.value for s in TimeSlot]}."
                )
            new_slot_enum = TimeSlot(norm_slot)

        new_cat_enum = base_dto.category
        if category is not None:
            norm_cat = _normalize_enum_str(category)
            if norm_cat not in StopCategory._value2member_map_:
                raise ValueError(
                    f"Invalid category '{category}'. Allowed: {[c.value for c in StopCategory]}."
                )
            new_cat_enum = StopCategory(norm_cat)

        venue_changed = any(
            val is not None for val in (place_name, place_ref_id, lat, lng, address)
        )
        new_ref = (place_ref_id.strip() if isinstance(place_ref_id, str) and place_ref_id.strip() else base_dto.place_ref_id)
        is_transport_update = new_cat_enum == StopCategory.TRANSPORT
        is_ota_hotel_update = new_cat_enum == StopCategory.HOTEL and is_ota_hotel_ref_id(new_ref)
        if (
            place_ref_id is not None
            and not is_valid_place_id(new_ref)
            and not (is_transport_update and is_transport_ref_id(new_ref))
            and not is_ota_hotel_update
        ):
            raise ValueError(
                f"Invalid `place_ref_id='{place_ref_id}'`. Call `search_places`, `search_hotels`, or `search_flights` first and use its real ID."
            )

        new_cost_dec = (
            _to_decimal(_sanitize_decimal_field(estimated_cost))
            if estimated_cost is not None
            else base_dto.estimated_cost
        ) or Decimal("0")

        parsed_cands = (
            _parse_optional_candidates(
                candidate_options,
                day_number=base_dto.day_number,
                fallback_category=new_cat_enum,
            )
            if candidate_options is not None
            else None
        )
        parsed_backups = (
            _parse_optional_backups(backup_options, fallback_category=new_cat_enum)
            if backup_options is not None
            else None
        )

        merged_dto = base_dto.model_copy(
            update={
                "stop_date": new_stop_date,
                "time_slot": new_slot_enum,
                "start_time": new_start_dt,
                "end_time": new_end_dt,
                "duration_minutes": new_duration_min,
                "place_name": (
                    place_name.strip()[:255]
                    if isinstance(place_name, str) and place_name.strip()
                    else base_dto.place_name
                ),
                "place_ref_id": new_ref[:255],
                "address": (
                    address.strip()[:500]
                    if isinstance(address, str) and address.strip()
                    else base_dto.address
                ),
                "category": new_cat_enum,
                "lat": float(lat) if lat is not None else base_dto.lat,
                "lng": float(lng) if lng is not None else base_dto.lng,
                "estimated_cost": new_cost_dec,
                "note": (
                    note.strip()[:500]
                    if isinstance(note, str)
                    else base_dto.note
                ),
                "candidate_options": parsed_cands if parsed_cands is not None else base_dto.candidate_options,
                "backup_options": parsed_backups if parsed_backups is not None else base_dto.backup_options,
            }
        )

        # Round 8 local +07:00 date, time-slot, and pre-dawn dining guards
        merged_dto = _validate_stop_local_time_guards(
            merged_dto,
            prev_same_day_stop=None,
            allow_late_night_dining=_user_requested_late_night_dining(state) or is_transport_update,
        )

        other_rows = [s for s in db_active_stops if s.id != target_row.id]
        other_dtos = [_db_plan_stop_to_dto(row, destination=state.destination) for row in other_rows]

        # Trip-wide cross-day uniqueness if place_ref_id changed
        if merged_dto.place_ref_id != base_dto.place_ref_id:
            check_trip_wide_place_uniqueness(merged_dto, other_dtos)

        # Non-overlap check against all OTHER active stops on the same day
        other_same_day = [s for s in other_dtos if s.day_number == merged_dto.day_number]
        check_day_time_non_overlap(
            new_start_dt,
            new_end_dt,
            other_same_day,
            day_number=merged_dto.day_number,
        )

        grounded_dto = merged_dto
        if venue_changed and not is_transport_update:
            grounded_dto = await verify_or_hydrate_stop_tier2(
                merged_dto,
                state=state,
                verifier=verifier,
                allow_ota_hotel_ref=is_ota_hotel_update,
                match_cached_hotel_fn=(
                    _match_cached_hotel_entry if new_cat_enum == StopCategory.HOTEL else None
                ),
                hydrate_hotel_fn=(
                    _hydrate_stop_from_cached_hotel if new_cat_enum == StopCategory.HOTEL else None
                ),
            )

        if venue_changed or time_slot is not None:
            await enforce_half_day_distance_guard(
                grounded_dto,
                other_same_day,
                clustering=clustering,
                group_size=state.group_size,
            )

        # Recompute transit hop metrics from immediately preceding chronological DESTINATION stop if schedule or venue changed
        updated_tmode: Optional[TransportMode] = None
        updated_tdur: Optional[int] = None
        updated_tdist: Optional[float] = None
        updated_tcost: Optional[Decimal] = None
        if (venue_changed or start_time is not None) and grounded_dto.category != StopCategory.TRANSPORT:
            hop = await compute_preceding_hop_metrics(
                grounded_dto,
                other_same_day,
                clustering=clustering,
                group_size=state.group_size,
            )
            if hop is not None:
                updated_tmode = hop.transport_mode
                updated_tdur = hop.duration_minutes
                updated_tdist = hop.road_distance_km
                updated_tcost = hop.transit_cost

        serialized_cands: Optional[List[Dict[str, Any]]] = None
        if parsed_cands is not None:
            if is_transport_update:
                # Issue 99: Preserve flight candidate_options verbatim (with per-flight times & fares)
                serialized_cands = [c.model_dump(mode="json") for c in parsed_cands]
            else:
                used_other_refs = {s.place_ref_id for s in other_dtos if s.place_ref_id}
                ensured = ensure_real_candidate_options(
                    grounded_dto.model_copy(update={"candidate_options": parsed_cands}),
                    excluded_place_ref_ids=used_other_refs,
                )
                serialized_cands = [c.model_dump(mode="json") for c in ensured]
        elif venue_changed and parsed_backups and not is_transport_update:
            used_other_refs = {s.place_ref_id for s in other_dtos if s.place_ref_id}
            ensured = ensure_real_candidate_options(
                grounded_dto.model_copy(update={"candidate_options": [], "backup_options": parsed_backups}),
                excluded_place_ref_ids=used_other_refs,
            )
            if ensured:
                serialized_cands = [c.model_dump(mode="json") for c in ensured]

        serialized_backups: Optional[List[Dict[str, Any]]] = (
            [b.model_dump(mode="json") for b in parsed_backups]
            if parsed_backups is not None
            else None
        )

        async with session_factory() as db_session:
            res = await AgentPlanPersistenceService.update_open_stop_in_room(
                db_session,
                state.event_id,
                stop_id=target_row.id,
                stop_date=grounded_dto.stop_date,
                start_time=grounded_dto.start_time,
                end_time=grounded_dto.end_time,
                time_slot=grounded_dto.time_slot,
                slot_title=(
                    slot_title.strip()[:120]
                    if isinstance(slot_title, str) and slot_title.strip()
                    else None
                ),
                place_name=grounded_dto.place_name if venue_changed else None,
                place_ref_id=grounded_dto.place_ref_id if venue_changed else None,
                address=grounded_dto.address if venue_changed else None,
                category=grounded_dto.category if category is not None else None,
                lat=grounded_dto.lat if venue_changed else None,
                lng=grounded_dto.lng if venue_changed else None,
                estimated_cost=grounded_dto.estimated_cost if estimated_cost is not None else None,
                note=grounded_dto.note if note is not None else None,
                candidate_options=serialized_cands,
                backup_options=serialized_backups,
                transport_mode=updated_tmode,
                transit_duration_minutes=updated_tdur,
                transit_distance_km=updated_tdist,
                transit_cost=updated_tcost,
            )

        _queue_room_ui_broadcast(
            state,
            "plan:updated",
            {
                "action": "stop_updated",
                "plan_id": res["plan_id"],
                "stop_id": res["stop_id"],
                "day_number": res["day_number"],
                "order_index": res["order_index"],
                "overview_role": res.get("overview_role"),
            },
        )
        return {"status": "updated", **res}

    return FunctionTool(
        func=update_open_stop,
        name="update_open_stop",
        description=description,
        tool_definition=tool_def,
    )


def build_remove_open_stop_tool(
    session_factory: Optional[Callable[[], Any]] = None,
) -> FunctionTool:
    """Guarded Stage 3 chat tool to cancel/remove an unconfirmed VOTING_OPEN stop (Issue 101)."""
    description = (
        "Remove an unconfirmed `VOTING_OPEN` stop in Stage 3 and re-index remaining stops `1..N`. "
        "Protects confirmed stops and logistics anchors."
    )
    tool_def = format_tool_definition(
        name="remove_open_stop",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "stop_id": {"type": "string"},
                "target_place_name": {"type": "string"},
                "target_place_ref_id": {"type": "string"},
                "day_number": {"type": "integer"},
                "order_index": {"type": "integer"},
                "reason": {"type": "string"},
            },
        },
    )

    async def remove_open_stop(
        state: AgentState,
        stop_id: Optional[str] = None,
        target_place_name: Optional[str] = None,
        target_place_ref_id: Optional[str] = None,
        day_number: Optional[int] = None,
        order_index: Optional[int] = None,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not state.macro_locked:
            raise ValueError("Cannot remove stops before the macro plan is locked by the Host.")
        if state.final_locked:
            raise ValueError("Cannot remove stops because the itinerary is already final-locked.")
        if session_factory is None:
            raise ValueError("Database session_factory is required to remove a PlanStop.")

        async with session_factory() as db_session:
            res = await AgentPlanPersistenceService.remove_plan_stop_in_room(
                db_session,
                state.event_id,
                stop_id=stop_id,
                target_place_ref_id=target_place_ref_id,
                target_place_name=target_place_name,
                day_number=day_number,
                order_index=order_index,
                allow_confirmed=False,
            )

        _queue_room_ui_broadcast(
            state,
            "plan:updated",
            {
                "action": "stop_removed",
                "plan_id": res["plan_id"],
                "stop_id": res["removed_stop_id"],
                "day_number": res["day_number"],
            },
        )
        return {
            "status": "removed",
            "reason": (reason or "").strip() or None,
            **res,
        }

    return FunctionTool(
        func=remove_open_stop,
        name="remove_open_stop",
        description=description,
        tool_definition=tool_def,
    )


def build_adapt_finalized_stop_tool(
    session_factory: Optional[Callable[[], Any]] = None,
    map_verifier: Optional[MapVerifierService] = None,
) -> FunctionTool:
    """Guarded tool for on-trip single-stop adaptation (`v2 FINALIZED -> v3 ONGOING`) from chat (Issue 53)."""
    verifier = map_verifier
    description = (
        "Non-destructively replace ONE stop on a finalized/ongoing trip (cloning `v2 -> v3 ONGOING`) "
        "with a real venue within 2.5 km from `search_places`."
    )
    tool_def = format_tool_definition(
        name="adapt_finalized_stop",
        description=description,
        parameters={
            "type": "object",
            "properties": {
                "new_place_name": {"type": "string"},
                "new_place_ref_id": {"type": "string"},
                "change_reason": {"type": "string"},
                "address": {"type": "string"},
                "lat": {"type": "number"},
                "lng": {"type": "number"},
                "estimated_cost": {"type": "number", "description": "VND (>= 0)."},
                "category": {
                    "type": "string",
                    "enum": ["ATTRACTION", "RESTAURANT", "CAFE", "HOTEL", "ENTERTAINMENT", "TRANSPORT", "SHOPPING", "OTHER"],
                },
                "note": {"type": "string"},
                "stop_id": {"type": "string"},
                "target_place_ref_id": {"type": "string"},
                "target_place_name": {"type": "string"},
                "day_number": {"type": "integer"},
                "order_index": {"type": "integer"},
            },
            "required": ["new_place_name", "new_place_ref_id", "change_reason"],
        },
    )

    async def adapt_finalized_stop(
        state: AgentState,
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
    ) -> Dict[str, Any]:
        if not state.final_locked:
            raise ValueError(
                "Cannot run on-trip adaptation because the itinerary is not final-locked yet. "
                "Use `add_stop_candidate_option` during voting instead."
            )
        clean_ref_id = (new_place_ref_id or "").strip()
        if not is_valid_place_id(clean_ref_id):
            raise ValueError(
                f"Invalid `new_place_ref_id='{new_place_ref_id}'`. "
                "Call `search_places` first and copy the exact real `place_id`."
            )

        verified_name = new_place_name.strip()
        verified_ref_id = clean_ref_id
        verified_address = address
        verified_lat = lat
        verified_lng = lng
        if verifier is not None:
            candidate = PlaceCandidateInput(
                place_name=verified_name,
                place_ref_id=verified_ref_id,
                address=verified_address,
                destination=state.destination,
                category=category,
                lat=verified_lat,
                lng=verified_lng,
            )
            ver = await verifier.verify_place(candidate)
            if not ver.is_verified or ver.status not in (
                VerificationStatus.VERIFIED,
                VerificationStatus.UNVERIFIED_HOURS,
            ):
                reasons = "; ".join(ver.rejection_reasons) or ver.status.value
                raise ValueError(
                    f"Tier-2 verification rejected '{verified_name}' [{ver.status.value}]: {reasons}"
                )
            verified_name = ver.verified_name or verified_name
            verified_ref_id = ver.verified_place_id or verified_ref_id
            verified_address = ver.verified_address or verified_address
            verified_lat = ver.verified_lat if ver.verified_lat is not None else verified_lat
            verified_lng = ver.verified_lng if ver.verified_lng is not None else verified_lng

        if session_factory is None:
            raise ValueError("Database session_factory is required to persist on-trip adaptation.")
        async with session_factory() as db_session:
            res = await AgentPlanPersistenceService.adapt_finalized_stop_in_room(
                db_session,
                state.event_id,
                new_place_name=verified_name,
                new_place_ref_id=verified_ref_id,
                change_reason=change_reason,
                address=verified_address,
                lat=verified_lat,
                lng=verified_lng,
                estimated_cost=estimated_cost,
                category=category,
                note=note,
                stop_id=stop_id,
                target_place_ref_id=target_place_ref_id,
                target_place_name=target_place_name,
                day_number=day_number,
                order_index=order_index,
            )
        _queue_room_ui_broadcast(
            state,
            "plan:updated",
            {
                "action": "stop_adapted",
                "plan_id": res["plan_id"],
                "cloned_plan_id": res.get("cloned_plan_id"),
                "version_number": res["version_number"],
                "previous_stop_id": res["previous_stop_id"],
                "new_stop_id": res["new_stop_id"],
            },
        )
        return {
            "status": "adapted",
            **res,
        }

    return FunctionTool(
        func=adapt_finalized_stop,
        name="adapt_finalized_stop",
        description=description,
        tool_definition=tool_def,
    )

