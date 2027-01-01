"""Macro proposal, day-theme, confirmed-facts, checklist, and chat persistence operations."""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Sequence
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_agents.persistence.enrichment import (
    _normalize_theme_title,
    _serialize_days_overview_to_roadmap,
)
from app.ai_agents.state import AgentState
from app.models.chat_message import ChatMessage
from app.models.checklist import ChecklistItem
from app.models.enums import ChatMessageType, ChatRole, PlanStatus
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.room_state import RoomLiveState
from app.models.user import User


class MacroPersistenceMixin:
    """Macro draft, proposals, confirmed facts, checklist, and chat DB operations."""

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
        explicit_title = str(state.get_turn_value("macro_plan_title") or "").strip()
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
            budget_str = MacroPersistenceMixin._format_vnd_compact(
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
        plan = await MacroPersistenceMixin._resolve_or_create_plan(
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
        explicit_macro_title = str(state.get_turn_value("macro_plan_title") or "").strip()
        current_title = str(plan.title or "").strip()
        is_generic_title = (
            not current_title
            or "(AI Draft)" in current_title
            or current_title in ("AI Itinerary Draft", "Khung lịch trình chuyến đi")
            or current_title.endswith(("· Khung lịch trình", " Itinerary"))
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
                prop_a = MacroPersistenceMixin._build_proposal_from_roadmap(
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
        await MacroPersistenceMixin._assert_stage1_group_readiness(db, event_id, rls)

        proposals: List[Dict[str, Any]] = [
            dict(p) for p in (rls.proposals_json or []) if isinstance(p, dict) and p.get("key")
        ]
        # Seed Option A from active plan.macro_roadmap if proposals_json has not been seeded yet
        if not proposals and plan is not None and plan.macro_roadmap:
            seeded_a = MacroPersistenceMixin._build_proposal_from_roadmap(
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
                MacroPersistenceMixin._format_vnd_compact(Decimal(str(plan.total_budget)))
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
        await MacroPersistenceMixin._assert_stage1_group_readiness(db, event_id, rls)

        proposals: List[Dict[str, Any]] = [
            dict(p) for p in (rls.proposals_json or []) if isinstance(p, dict) and p.get("key")
        ]
        if not proposals and plan is not None and plan.macro_roadmap:
            seeded_a = MacroPersistenceMixin._build_proposal_from_roadmap(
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
                        budget_label = MacroPersistenceMixin._format_vnd_compact(per_dec)
                        target_budget_mode = "per_person"
                except Exception:
                    pass
            elif state.total_budget is not None and state.total_budget > Decimal("0"):
                if raw_budget_mode == "per_person" and state.group_size and state.group_size >= 1:
                    per_dec = (state.total_budget / Decimal(state.group_size)).quantize(Decimal("1"))
                    budget_label = MacroPersistenceMixin._format_vnd_compact(per_dec)
                    target_budget_mode = "per_person"
                else:
                    budget_label = MacroPersistenceMixin._format_vnd_compact(state.total_budget)
                    target_budget_mode = raw_budget_mode if raw_budget_mode in ("per_person", "total") else "total"

            if budget_label and prep.get("budget") != budget_label:
                prep["budget"] = budget_label
                prep_changed = True
            if target_budget_mode and prep.get("budgetMode") != target_budget_mode:
                prep["budgetMode"] = target_budget_mode
                prep_changed = True

            raw_last_updated = state.get_turn_value("last_updated_facts")
            last_updated = raw_last_updated if isinstance(raw_last_updated, dict) else {}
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
                derived_window = MacroPersistenceMixin._format_available_window_from_dates(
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
