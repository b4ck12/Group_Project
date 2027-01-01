"""Stage 3 and Stage 4 PlanStop append, insert, update, remove, candidate, and adaptation DB ops."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import sys
from typing import Any, Dict, List, Optional, Tuple
import uuid

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_agents.grounding.geo_clustering import DEFAULT_MAX_RADIUS_KM
from app.ai_agents.grounding.map_verifier import haversine_km
from app.ai_agents.persistence.enrichment import (
    _INACTIVE_STOP_STATUSES,
    _check_stop_time_non_overlap,
    _reindex_day_stops_chronologically,
    ensure_real_backup_options,
    ensure_real_candidate_options,
    get_overview_role,
    is_fixed_anchor_stop,
    is_overview_logistics_stop,
)
from app.ai_agents.persistence.macro_ops import MacroPersistenceMixin
from app.ai_agents.shared_helpers import to_vn_datetime as _to_vn_aware
from app.ai_agents.state import AgentState, PlaceStopDTO
from app.ai_agents.stop_guards import resolve_target_stop
from app.models.enums import PlanStatus, StopCategory, StopStatus, TimeSlot, TransportMode
from app.models.event import Event
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.stop import PlanStop
from app.models.vote import PlanVote
from app.schemas.consensus import CandidateOption, StopAdaptationRequest
from app.services.plan_service import PlanService


def _resolve_plan_service():
    pkg = sys.modules.get("app.ai_agents.persistence")
    return getattr(pkg, "PlanService", PlanService)


class StopPersistenceMixin:
    """Stage 3/4 stop append, insert, update, delete, candidate, and adapt DB operations."""

    @staticmethod
    async def add_stop_candidate_options_in_room(
        db: AsyncSession,
        event_id: str,
        *,
        candidates: List[Dict[str, Any]],
        stop_id: Optional[str] = None,
        target_place_ref_id: Optional[str] = None,
        target_place_name: Optional[str] = None,
        day_number: Optional[int] = None,
        order_index: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Insert 1-5 verified alternative options into a stop's candidate_options in one transaction."""
        if not isinstance(candidates, list) or not candidates:
            raise ValueError("At least one candidate option is required.")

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

        target_stop = resolve_target_stop(
            stops_rows,
            stop_id=stop_id,
            target_place_ref_id=target_place_ref_id,
            target_place_name=target_place_name,
            day_number=day_number,
            order_index=order_index,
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

        existing_ref_ids = {
            str(opt.get("place_ref_id") or "").strip()
            for opt in options
            if isinstance(opt, dict) and str(opt.get("place_ref_id") or "").strip()
        }
        default_cat = (
            target_stop.category.value
            if hasattr(target_stop.category, "value")
            else StopCategory.OTHER.value
        )

        added_candidate_ids: List[str] = []
        added_place_names: List[str] = []
        skipped: List[Dict[str, str]] = []

        for raw_item in candidates[:5]:
            if not isinstance(raw_item, dict):
                skipped.append({"reason": "invalid_candidate_object"})
                continue
            item_name = str(raw_item.get("place_name") or "").strip()[:255]
            item_ref = str(raw_item.get("place_ref_id") or "").strip()[:255]
            if not item_name or not item_ref:
                skipped.append(
                    {
                        "place_name": item_name,
                        "place_ref_id": item_ref,
                        "reason": "missing_place_name_or_ref_id",
                    }
                )
                continue
            if item_ref in existing_ref_ids:
                skipped.append(
                    {
                        "place_name": item_name,
                        "place_ref_id": item_ref,
                        "reason": "duplicate_candidate",
                    }
                )
                continue

            raw_cat = raw_item.get("category")
            cat_val = (
                raw_cat.strip().upper()
                if isinstance(raw_cat, str)
                and raw_cat.strip().upper() in StopCategory._value2member_map_
                else default_cat
            )
            raw_addr = raw_item.get("address")
            raw_lat = raw_item.get("lat")
            raw_lng = raw_item.get("lng")
            raw_cost = raw_item.get("estimated_cost")
            raw_reason = raw_item.get("reason")
            raw_start = raw_item.get("start_time")
            raw_end = raw_item.get("end_time")
            raw_dur = raw_item.get("duration_minutes")

            cand_id = f"cand_{uuid.uuid4().hex[:8]}"
            new_cand_entry: Dict[str, Any] = {
                "candidate_id": cand_id,
                "place_name": item_name,
                "place_ref_id": item_ref,
                "category": cat_val,
                "address": raw_addr.strip()[:500]
                if isinstance(raw_addr, str) and raw_addr.strip()
                else None,
                "lat": float(raw_lat) if raw_lat is not None else None,
                "lng": float(raw_lng) if raw_lng is not None else None,
                "estimated_cost": float(raw_cost)
                if raw_cost is not None and float(raw_cost) >= 0
                else 0.0,
                "description": raw_reason.strip()[:500]
                if isinstance(raw_reason, str) and raw_reason.strip()
                else None,
                "votes": [],
            }
            if raw_start is not None:
                new_cand_entry["start_time"] = _to_vn_aware(raw_start).isoformat(
                    timespec="seconds"
                )
            if raw_end is not None:
                new_cand_entry["end_time"] = _to_vn_aware(raw_end).isoformat(
                    timespec="seconds"
                )
            if raw_dur is not None and int(raw_dur) > 0:
                new_cand_entry["duration_minutes"] = int(raw_dur)
            elif raw_start is not None and raw_end is not None and raw_end > raw_start:
                new_cand_entry["duration_minutes"] = max(
                    1,
                    int(
                        round(
                            (_to_vn_aware(raw_end) - _to_vn_aware(raw_start)).total_seconds()
                            / 60
                        )
                    ),
                )

            options.append(new_cand_entry)
            existing_ref_ids.add(item_ref)
            added_candidate_ids.append(cand_id)
            added_place_names.append(item_name)

        if not added_candidate_ids:
            reasons = ", ".join(
                f"{s.get('place_name') or s.get('place_ref_id') or 'item'}: {s.get('reason')}"
                for s in skipped
            )
            raise ValueError(
                f"No new candidates were added to stop '{target_stop.place_name}' ({reasons or 'invalid input'})."
            )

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
            "added_candidate_id": added_candidate_ids[0],
            "added_candidate_ids": added_candidate_ids,
            "added_count": len(added_candidate_ids),
            "place_name": added_place_names[0],
            "added_place_names": added_place_names,
            "skipped": skipped,
            "candidates_count": len(options),
            "reopened": reopened,
            "stop_status": (
                target_stop.stop_status.value
                if hasattr(target_stop.stop_status, "value")
                else str(target_stop.stop_status)
            ),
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
        """Insert a single verified alternative place into a stop's candidate_options before final_locked."""
        return await StopPersistenceMixin.add_stop_candidate_options_in_room(
            db,
            event_id,
            candidates=[
                {
                    "place_name": place_name,
                    "place_ref_id": place_ref_id,
                    "category": category,
                    "address": address,
                    "lat": lat,
                    "lng": lng,
                    "estimated_cost": estimated_cost,
                    "reason": reason,
                    "start_time": start_time,
                    "end_time": end_time,
                    "duration_minutes": duration_minutes,
                }
            ],
            stop_id=stop_id,
            target_place_ref_id=target_place_ref_id,
            target_place_name=target_place_name,
            day_number=day_number,
            order_index=order_index,
        )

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

        target_stop = resolve_target_stop(
            all_active_stops,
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

        target_stop = resolve_target_stop(
            all_active_stops,
            stop_id=stop_id,
            target_place_ref_id=target_place_ref_id,
            target_place_name=target_place_name,
            day_number=day_number,
            order_index=order_index,
            match_slot_title=True,
            not_found_message=(
                "Could not identify the target stop to remove. Specify stop_id, target_place_ref_id, "
                "target_place_name, or (day_number, order_index)."
            ),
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
    async def append_curated_stop_to_plan(
        db: AsyncSession,
        event_id: str,
        state: AgentState,
        new_stop_dto: PlaceStopDTO,
        *,
        plan_id: Optional[str] = None,
    ) -> Tuple[Plan, PlanStop]:
        """Append ONLY one newly curated stop (`VOTING_OPEN`) without touching existing stops (Issue 55)."""
        plan = await MacroPersistenceMixin._resolve_or_create_plan(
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
                    state.cached_hotel_pool
                    if new_stop_dto.category == StopCategory.HOTEL
                    and state.cached_hotel_pool
                    else (state.cached_poi_pool or None)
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

        active_names = ", ".join(
            f"Ngày {s.day_number} #{s.order_index}: {s.place_name}" for s in stops_rows[:12]
        )
        target_stop = resolve_target_stop(
            stops_rows,
            stop_id=stop_id,
            target_place_ref_id=target_place_ref_id,
            target_place_name=target_place_name,
            day_number=day_number,
            order_index=order_index,
            not_found_message=f"Could not identify the target stop to adapt. Active stops: {active_names}.",
        )

        clean_new_ref = new_place_ref_id.strip()[:255]
        if clean_new_ref and clean_new_ref == (target_stop.place_ref_id or "").strip():
            raise ValueError(
                "Replacement stop must differ from the target stop being replaced."
            )

        if (
            lat is not None
            and lng is not None
            and target_stop.lat is not None
            and target_stop.lng is not None
        ):
            dist_km = haversine_km(
                float(target_stop.lat),
                float(target_stop.lng),
                float(lat),
                float(lng),
            )
            if dist_km > DEFAULT_MAX_RADIUS_KM:
                raise ValueError(
                    f"Replacement stop '{new_place_name}' is {dist_km:.2f} km from "
                    f"'{target_stop.place_name}' (exceeds {DEFAULT_MAX_RADIUS_KM} km Distance Guard). "
                    "Search closer venues within 2.5 km and retry."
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
        adapt_res = await _resolve_plan_service().adapt_stop_on_trip(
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
