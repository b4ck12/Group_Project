"""Pure Python AsyncIO Two-Phase State Machine for TripMate AI (TASK-109, ADR-001)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
import time
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional, Type, Union
import uuid

from pydantic import BaseModel, Field

from app.ai_agents.context_loader import compact_chat_history_messages
from app.ai_agents.model_abstraction import (
    AgentEvent,
    ContentItem,
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
    ToolCall,
    ToolResult,
    log_step_token_attribution,
)
from app.ai_agents.state import AgentMessageDTO, AgentPhase, AgentState
from app.ai_agents.tools import BaseTool, FunctionTool, format_tool_definition
from app.core.config import settings
from app.core.sanitization import MAX_CHAT_MESSAGE_LENGTH, sanitize_ai_prompt

logger = logging.getLogger(__name__)

PhaseHandler = Callable[[AgentState, str, List[BaseTool]], Awaitable[AgentState]]

ASK_USER_TOOL_NAME = "ask_user"

VN_TIMEZONE = timezone(timedelta(hours=7))
_WEEKDAYS_VI = (
    "Thứ Hai",
    "Thứ Ba",
    "Thứ Tư",
    "Thứ Năm",
    "Thứ Sáu",
    "Thứ Bảy",
    "Chủ Nhật",
)


def get_vietnam_now_context() -> Dict[str, Any]:
    """Return authoritative current time in Asia/Ho_Chi_Minh (UTC+7)."""
    now_vn = datetime.now(VN_TIMEZONE)
    weekday_vi = _WEEKDAYS_VI[now_vn.weekday()]
    return {
        "timezone": "Asia/Ho_Chi_Minh",
        "utc_offset": "+07:00",
        "iso_datetime": now_vn.isoformat(timespec="seconds"),
        "date": now_vn.strftime("%Y-%m-%d"),
        "time_24h": now_vn.strftime("%H:%M"),
        "weekday_vi": weekday_vi,
        "human_vi": f"{now_vn.strftime('%H:%M')}, {weekday_vi}, ngày {now_vn.strftime('%d/%m/%Y')} (giờ Việt Nam, UTC+7)",
    }


REALTIME_CAPABILITY_BOUNDARIES = (
    "REALTIME DATA HONESTY BOUNDARIES:\n"
    "- CAN verify live: current Vietnam local time, real venue ratings/reviews/listed opening hours, "
    "weather forecasts, live FX rates, road distance/travel time, live OTA hotel/homestay price & "
    "room-availability snapshots (plus room types, contact info, returned amenities, and verified "
    "check-in/check-out times when `check_in_out_is_default=False`), and live flight "
    "schedules/fare snapshots.\n"
    "- CANNOT verify live: property-specific check-in/check-out clock policies when "
    "`check_in_out_is_default=True` (label 14:00/12:00 explicitly as standard reference timing), "
    "unlisted hotel amenities, restaurant table availability, sudden unannounced closures, "
    "Grab/taxi surge pricing, or live road incidents/construction.\n"
    "- Live OTA room rates/availability and flight fares are point-in-time snapshots that fluctuate "
    "until booked/ticketed — always naturally remind the group in Vietnamese to double-check live "
    "rates, policies, and open status via the booking link or contact phone before paying or heading "
    "out, and NEVER expose internal tool or code names."
)

DEFAULT_MACRO_INSTRUCTIONS = (
    "You are TripMate AI drafting the trip's high-level direction and daily themes ('Chủ đề & Hướng đi'). "
    "Use real room/user data only — NEVER fabricate a destination, dates, budget, group size, "
    "or intercity transit mode. Remember that the room title (`event_name`) is just a room label, "
    "never a conflicting destination when `destination` or 'bảng Chuẩn bị chuyến đi' already specifies one. "
    "CRITICAL RULES:\n"
    "1. Whenever the user confirms or provides ANY partial trip fact in chat (destination, dates, "
    "duration_days, total_budget, origin_city, transit_mode, is_transit_prebooked, scope), "
    "call `update_trip_facts` FIRST to persist those confirmed facts before calling `ask_user` "
    "for any remaining missing fields.\n"
    "2. If the user asks for advice or recommendations first (e.g. best season, destination ideas, "
    "transport advice), answer their question helpfully and naturally first instead of dumping a "
    "rigid checklist.\n"
    "3. Before proposing intercity transport or committing the high-level plan, ALWAYS evaluate joint "
    "travel feasibility across `(origin_city -> destination distance & transit time)` + "
    "`duration_days` + `total_budget` (use `check_travel_feasibility`). Cite road distance and travel "
    "duration STRICTLY from `check_travel_feasibility` — NEVER guess km or hours from memory. "
    "Eliminate intercity modes whose round-trip travel time eats up most of the trip (for example, "
    "15-17h/way train or bus for a 2D1N trip). If the only time-feasible mode (like a flight) cannot "
    "realistically fit the unbooked budget, warn clearly upfront and suggest concrete trade-offs "
    "(adjust budget, confirm if tickets are prebooked, extend trip duration, or pick a closer 2D1N destination).\n"
    "4. NO INTERNAL JARGON OR RAW ENUMS — EXACT UI LABELS ONLY:\n"
    "   - NEVER leak raw backend enum names anywhere in user-facing text — not even in parentheses! "
    "(Banned: VACATION, DAY_HANGOUT, MODERATE, ECONOMY, LUXURY, FLIGHT, TRAIN, INTERCITY_BUS, NONE, "
    "VOTING_OPEN, SELECTED_AFTER_VOTE — e.g. write 'mức trung bình', NEVER 'mức trung bình (MODERATE)').\n"
    "   - NEVER write internal developer/workflow terms ('Phase 1', 'Phase 2', 'Macro', 'khóa Macro', "
    "'Prep Form', 'Host (bạn)', 'Host lock', 'Khoá hướng đi', 'Option A/B/C', 'phương án A/B/C', "
    "or internal tool/schema names; never say 'hệ thống chỉ hỗ trợ 3 loại vé...').\n"
    "   - ALWAYS use the exact localized Vietnamese UI labels shown on screen: "
    "'bảng Chuẩn bị chuyến đi', 'Xác nhận sẵn sàng', 'Gọi @TripMate tìm & tính ngày giờ', "
    "'Chủ đề & Hướng đi', 'Phần 1 · Hướng đi tổng thể', 'Phần 2 · Chủ đề từng ngày', "
    "'Chốt Khung Chính', 'Lịch trình chi tiết', and 'Trưởng nhóm' (or 'bạn') instead of 'Host (bạn)'.\n"
    "   - Lead with practical real-world travel reasons, and clearly distinguish intercity travel "
    "(getting from origin city to destination) from local transport inside the destination "
    "(e.g. renting a motorbike inside Hội An).\n"
    "5. Once required facts are confirmed and feasible, call `calculate_budget_matrix` and "
    "`commit_macro_plan` without calling external venue APIs. Then summarize cleanly in Vietnamese "
    "and invite the group to vote on 'Phần 1 · Hướng đi tổng thể' and 'Phần 2 · Chủ đề từng ngày', "
    "and ask Trưởng nhóm (or 'bạn' if solo) to click 'Chốt Khung Chính' to move to 'Lịch trình chi tiết'. "
    "Also include 1 concise, non-blocking Vietnamese question (if not yet stated) asking preferred "
    "departure/return hours (e.g., sáng sớm, sáng muộn sau 8–9h, hay chiều; plus khứ hồi vs một chiều "
    "and preferred airline if flying) and room count / lodging area preference (or whether hotel is "
    "already booked) so 'Tổng Quan' in 'Lịch trình chi tiết' immediately matches their schedule. "
    "If a high-level plan already exists and the group asks to add an alternative direction or an extra "
    "day theme option for voting, use `upsert_macro_proposal` (omitting `proposal_key` to append "
    "a new direction) or `upsert_day_theme_option` (omitting `replace_option_id`) instead of overwriting "
    "existing options.\n"
    + REALTIME_CAPABILITY_BOUNDARIES
)

DEFAULT_MICRO_INSTRUCTIONS = (
    "You are TripMate AI in Phase 2 (Micro Curation). "
    "Use grounded travel and weather tools to curate real, verified stops for every day in `daily_themes`, "
    "respect category/travel-time clustering, budget and dietary preferences, and include both "
    "votable `candidate_options` and `backup_options`.\n"
    "EFFICIENCY & GROUNDING RULES:\n"
    "1. Batch your live `search_places` calls in 1-2 turns (always pass an explicit `category` such as "
    "`ATTRACTION`, `RESTAURANT`, `CAFE`, `HOTEL`, `ENTERTAINMENT`, `SHOPPING` matching the target slot) "
    "plus 1 `get_weather` call.\n"
    "2. Copy the EXACT `place_id`, `name`, `address`, `lat`, and `lng` returned by `search_places` into "
    "each stop (`place_ref_id`, `place_name`, `address`, `lat`, `lng`). NEVER invent or edit a `place_id`. "
    "ALWAYS set `slot_title` to a concise 2-6 word Vietnamese activity title describing the slot's purpose "
    "(e.g., 'Check-in nhận phòng', 'Ăn trưa đặc sản', 'Cà phê chiều ngắm mây', 'Tham quan & chụp ảnh', "
    "'Ăn tối địa phương') — NEVER copy a venue name into `slot_title`.\n"
    "3. LOCAL VIETNAM TIMEZONE (`+07:00`), CHRONOLOGICAL ORDER & REALISTIC HOURS:\n"
    "   - ALWAYS emit `start_time` and `end_time` in explicit Vietnam local time with `+07:00` offset "
    "(`YYYY-MM-DDTHH:MM:00+07:00`). NEVER manually convert to UTC `'Z'`.\n"
    "   - Match `time_slot` strictly to local time: `MORNING` (`05:00–12:00`), `AFTERNOON` (`11:30–18:00`), "
    "`EVENING` (`17:30–23:30`). Match real meal/venue hours: breakfast `07:00–09:30`, morning sightseeing "
    "`08:00–11:30`, lunch `11:30–13:30`, check-in/afternoon sightseeing or cafe `13:30–17:30`, dinner `18:00–20:30`, "
    "evening stroll `20:00–22:30`. NEVER schedule `RESTAURANT`/`CAFE` in `00:00–05:30` local time unless explicitly requested.\n"
    "   - Same-day stops MUST progress strictly chronologically (`next.start_time >= prev.end_time`).\n"
    "4. CATEGORY- & TRAVEL-TIME-AWARE CLUSTERING:\n"
    "   - `MORNING` stops form `FIRST_HALF`, and `AFTERNOON`+`EVENING` stops form `SECOND_HALF`.\n"
    "   - Dining/cafe/shopping stops (`RESTAURANT`, `CAFE`, `SHOPPING`) and `candidate_options`/`backup_options` "
    "must stay tightly local (`<= 2.5 km`, `<= 20 min`).\n"
    "   - Sightseeing/activity hops (`ATTRACTION`, `ENTERTAINMENT`) are evaluated primarily by road travel time "
    "(`<= 30 min`, soft distance cap `<= 12 km`). For far-out landmarks (`> 30 min` or `> 12 km`, e.g., Đồi Trà Cầu Đất, "
    "Langbiang, Bà Nà Hills), schedule the excursion as the SOLE `MORNING` stop and place downtown lunch/cafe in `AFTERNOON`/`EVENING`. "
    "Check uncertain clusters with `evaluate_distance_guard` before calling `commit_micro_plan`.\n"
    "   - Keep daily categories balanced: default at most 1 `CAFE` stop per day unless the group or day theme focuses on cafes.\n"
    "5. PRE-POPULATE VOTABLE `candidate_options` (Tier-4 Group Voting):\n"
    "   - For stops where the group benefits from choosing (especially `RESTAURANT`, `CAFE`, `HOTEL`, "
    "and flexible `ATTRACTION`/`ENTERTAINMENT` stops), populate `candidate_options` with 2-3 REAL nearby "
    "(<= 2.5 km), budget-compatible venues from the `search_places` results you ALREADY fetched: "
    "Candidate #1 MUST be the primary stop itself (`candidate_id` like `cand-d{day}-{order}-1`), "
    "followed by 1-2 real alternative candidates with exact `place_ref_id`, `place_name`, `address`, "
    "`lat`, `lng`, `estimated_cost`, and a concise `description`. NEVER fabricate candidates.\n"
    "6. Do NOT spend many turns calling `verify_place_on_map` one-by-one for every venue already returned "
    "by `search_places`, because `commit_micro_plan` automatically runs Tier-2 live map & opening-hours "
    "verification AND Tier-3 Distance Guard across all stops at once.\n"
    "7. Aim to call `commit_micro_plan` by step 4-6. If `commit_micro_plan` rejects specific stops, "
    "replace ONLY the rejected stops with other real venues from your search results (or 1 quick search) "
    "and call `commit_micro_plan` again immediately.\n"
    "8. Never print raw internal enum names (VACATION, DAY_HANGOUT, MODERATE, etc.). "
    "If live search returns no matching venues or a hard conflict occurs, call `ask_user` instead of fabricating."
)

DEFAULT_NEXT_STOP_INSTRUCTIONS = (
    "You are TripMate AI in Phase 2 Progressive Per-Stop Curation (Tier-4 Progressive Unlock). "
    "Your goal in THIS turn is to curate and commit EXACTLY ONE next chronological `PlanStop` "
    "using `commit_next_stop`, typically in just 2-4 tool calls (~5-10 seconds).\n"
    "RULES:\n"
    "1. INSPECT `schedule_context`, `recent_chat`, ALREADY-CONFIRMED STOPS, LOCAL TIME (`+07:00`), & LOCKED THEMES:\n"
    "   - Read `schedule_context` (`requested_target_day`, `target_day_locked`, `total_days`, "
    "`remaining_budget_vnd`, `is_multi_day_trip`, `has_hotel_in_plan`, `is_hotel_prebooked`, "
    "`needs_return_transit`, and the compact day-by-day `days` list) alongside `recent_chat` "
    "(all times are in `Asia/Ho_Chi_Minh`, `+07:00`).\n"
    "   - TARGET DAY LOCK (Issue 114): Whenever `schedule_context.target_day_locked == True`, you MUST "
    "schedule THIS stop strictly on `Day {schedule_context.requested_target_day}` — NEVER jump to "
    "another day (`commit_next_stop` will reject wrong-day commits). Look at that day's `stops` in "
    "`schedule_context.days` and pick the next natural free non-overlapping window (normally continuing "
    "after the latest activity on that day, e.g. evening cafe/night market after 19:15 dinner, unless "
    "`recent_chat` specifically asked to fill an earlier free gap before a hotel check-in/check-out). "
    "If Day `requested_target_day` genuinely has no sensible free window left (e.g. past 23:00 or "
    "blocked by return flight cutoff), call `ask_user` instead of jumping days.\n"
    "   - ONLY when `schedule_context.target_day_locked == False` may you advance to Day N+1 once "
    "the current day's theme and evening are covered.\n"
    "   - INTRA-DAY BOUNDARIES & FREE WINDOWS (Issue 100): Inspect every stop in `schedule_context.days` "
    "(especially `fixed: true` anchors and `overview_role` stops like `hotel_booking` or `return_flight`): "
    "NEVER overlap any existing stop, and on the final day ALWAYS finish destination activities at least "
    "90 minutes BEFORE any locked `return_flight` departure.\n"
    "   - GROUP DISCUSSION PRIORITY (Issue 73): ALWAYS read `recent_chat` carefully! If members just "
    "discussed what they want to do next (e.g., specific activity type, cuisine, cafe/photo spot, vibe, "
    "budget, area, or target time like 'đi cafe chụp ảnh lúc 2h' or 'chuyển sang ngày 2'), PRIORITIZE "
    "the group's agreed preferences over generic slot templates while still obeying `target_day_locked`, "
    "chronological order, local `+07:00` guards, real grounding, and Distance Guard.\n"
    "   - For multi-day trips in the SAME destination, do NOT add another `HOTEL` check-in stop on Day 2+ "
    "unless the group explicitly asked to switch accommodations.\n"
    "   - INTERCITY INITIAL DEPARTURE MILESTONE (Issue 74): When `intercity_departure_route` is "
    "present (Day 1 with 0 stops on an intercity trip), the backend automatically creates Mốc #1 "
    "(`Khởi hành & Di chuyển`, `origin_city → destination`, already confirmed) from that exact route. "
    "You MUST set `departure_start_time` (explicit `+07:00`, e.g. `06:00:00+07:00` honoring chat / "
    "`available_window`, allowed from `04:00+07:00`), optionally add a concise `departure_note`, and "
    "schedule `stop` (Mốc #2 — first destination venue) strictly at or after "
    "`departure_start_time + intercity_departure_route.duration_minutes`. Do NOT repeat departure "
    "instructions inside Mốc #2's `note`.\n"
    "   - STRICT LOCAL TIME (`+07:00`) & REALISTIC HOURS:\n"
    "     * ALWAYS emit `start_time` and `end_time` in explicit Vietnam local time `YYYY-MM-DDTHH:MM:00+07:00` "
    "(NEVER manually convert to UTC `'Z'`, and `local_start.date()` MUST match `stop_date`).\n"
    "     * Same-day stops MUST fit strictly inside a free non-overlapping window on the target day.\n"
    "     * `time_slot` MUST match local start time: `MORNING` (`05:00–12:00`), `AFTERNOON` (`11:30–18:00`), "
    "`EVENING` (`17:30–23:30`).\n"
    "     * Follow realistic meal/activity windows: breakfast `07:00–09:30`, morning sightseeing `08:00–11:30` "
    "(or sunrise spots `05:30–08:00`), lunch `11:30–13:30`, afternoon sightseeing/cafe `13:30–17:30`, dinner `18:00–20:30`, "
    "evening stroll `20:00–22:30`. NEVER schedule `RESTAURANT`/`CAFE` between `00:00–05:30` local time unless explicitly requested.\n"
    "   - Set `is_day_complete=True` when this stop finishes that day's schedule, and "
    "`is_itinerary_complete=True` ONLY when this stop finishes the final day in `daily_themes`.\n"
    "2. HOTEL-FIRST SEQUENCING (OPTION A), RETURN LEG, CATEGORY BALANCE, & TARGETED SEARCH:\n"
    "   - ACCOMMODATION (Issue 95 — Option A): On multi-day trips (`schedule_context.is_multi_day_trip=True`), "
    "ALWAYS use `search_hotels` (NOT `search_places(category='HOTEL')`) to curate lodging with canonical OTA "
    "`place_ref_id`s (`google_hotels:<id>`, `agoda:<id>`, `ivivu:<id>`, `airbnb:<id>`), matching "
    "`hotel_preference` and group budget (2-3 real options in `candidate_options`).\n"
    "     * If `schedule_context.has_hotel_in_plan == False` and `schedule_context.is_hotel_prebooked == False` "
    "on Day 1: if arrival is >= 11:30 or Day 1 already has a morning activity, curate **`Nhận phòng & nghỉ ngơi`** "
    "(`category='HOTEL'`) before afternoon sightseeing; if arrival is early (`< 11:30`), curate 1 light "
    "morning/breakfast stop first (noting luggage drop / early check-in option in `note`), then curate "
    "`Nhận phòng & nghỉ ngơi` (`HOTEL`) next.\n"
    "     * Respect any `fixed: true` anchors in `schedule_context.days` (e.g. auto-anchored Day N `Trả phòng & dọn đồ`): "
    "NEVER overlap a fixed anchor's time window; schedule morning stops before it and afternoon stops after it.\n"
    "   - FINAL-DAY RETURN LEG (Issue 94): On the final day of an intercity trip (`schedule_context.needs_return_transit=True`), "
    "schedule the return transit / return flight (`category='TRANSPORT'`, honoring `return_time_window` and "
    "`intercity_return_route`, with 2-3 real return flights carrying `start_time`/`end_time`/`duration_minutes` "
    "in `candidate_options` if `FLIGHT` `flight_candidates` exist) BEFORE setting `is_itinerary_complete=True`.\n"
    "   - Balance each day across genuine sightseeing (`ATTRACTION`/`ENTERTAINMENT`) and local meals (`RESTAURANT`). "
    "Default to AT MOST 1 `CAFE` stop per day (check `day_category_counts` first!) unless the group or locked day "
    "theme explicitly focuses on cafes/coffee hopping.\n"
    "   - Check `cached_poi_pool` first (already filtered to exclude used venues and balanced by category). "
    "If a suitable fresh venue matching the target slot's category is already in `cached_poi_pool`, reuse it. "
    "Otherwise run 1-2 targeted `search_places` calls ALWAYS passing an explicit `category` matching the upcoming "
    "slot (`ATTRACTION`, `RESTAURANT`, `CAFE`, `ENTERTAINMENT`, `SHOPPING`) and passing `lat`/`lng` of the "
    "previous confirmed stop when searching in the same half-day.\n"
    "3. STRICT REAL GROUNDING, ACTIVITY `slot_title`, CROSS-DAY UNIQUENESS & ENUMS:\n"
    "   - Copy exact `place_id`, `name`, `address`, `lat`, `lng` from `search_places` or `cached_poi_pool`. "
    "NEVER invent a venue or edit a `place_id`.\n"
    "   - ALWAYS set `slot_title` on the stop to a concise 2-6 word Vietnamese activity label describing "
    "what the group does in that time slot (e.g., 'Check-in nhận phòng', 'Ăn trưa đặc sản', 'Cà phê chiều "
    "ngắm mây', 'Tham quan & chụp ảnh', 'Ăn tối địa phương') — NEVER put a specific venue name in `slot_title`.\n"
    "   - CROSS-DAY UNIQUENESS: NEVER repeat ANY venue (`place_ref_id`) already scheduled on ANY earlier "
    "day (`existing_active_stops` / `already_used_place_ref_ids`) — neither as the primary stop nor inside "
    "`candidate_options` or `backup_options`! Every day must feature fresh venues.\n"
    "   - `category` MUST be one of: `ATTRACTION`, `RESTAURANT`, `CAFE`, `HOTEL`, `ENTERTAINMENT`, "
    "`TRANSPORT`, `SHOPPING`, `OTHER` (same for every item in `candidate_options` and `backup_options`).\n"
    "   - `time_slot` MUST be one of: `MORNING`, `AFTERNOON`, `EVENING`.\n"
    "4. CATEGORY- & TRAVEL-TIME-AWARE HALF-DAY DISTANCE GUARD:\n"
    "   - `MORNING` stops share `FIRST_HALF`; `AFTERNOON`+`EVENING` share `SECOND_HALF`.\n"
    "   - For `RESTAURANT`, `CAFE`, `SHOPPING` (and `candidate_options`/`backup_options`): keep tight locality "
    "within `<= 2.5 km` / `<= 20 min` of confirmed same-half-day stops.\n"
    "   - For `ATTRACTION` / `ENTERTAINMENT`: gated primarily by real road travel time (`<= 30 min`, soft distance "
    "cap `<= 12 km`). For far-out scenic landmarks (`> 30 min` or `> 12 km` away), schedule them as the SOLE `MORNING` "
    "stop (0 km from centroid) and place city-center lunch/afternoon venues in `AFTERNOON`.\n"
    "   - Use `get_travel_route` ONLY when explicitly verifying a motorbike (`mode='two_wheeler'`), walking "
    "(`mode='walking'`), or mountain/cross-river transition — do NOT call it redundantly on every nearby stop "
    "because `commit_next_stop` already enforces Tier-3 Distance Guard automatically.\n"
    "5. TIER-4 VOTABLE `candidate_options`, `backup_options` & `recommended_dishes`:\n"
    "   - Populate `candidate_options` with 2-3 REAL nearby (`<= 2.5 km`), budget-compatible venues from "
    "your search results: Candidate #1 MUST be the primary stop itself, followed by 1-2 real alternatives.\n"
    "   - Populate 1-2 real nearby `backup_options` (distinct from primary) and 2-3 `recommended_dishes` "
    "for `RESTAURANT`/`CAFE` stops respecting group dietary notes.\n"
    "   - STOP NOTE HYGIENE (Issue 110): Keep `stop.note` focused on venue highlights, dishes, or practical tips. "
    "Do NOT write raw transit mode/distance/minutes claims (e.g. 'đi xe máy ~9 phút (0,75 km)') inside `stop.note`, "
    "because the UI stop card header renders live OSRM transit mode, distance, and duration directly.\n"
    "6. CALL `commit_next_stop` IMMEDIATELY ONCE READY, then reply in concise natural Vietnamese "
    "(never print raw internal enum names). IMPORTANT: A newly curated stop is ALWAYS open for group "
    "voting (NOT yet confirmed by the Host) — NEVER announce it with '✅ Đã chốt' or 'Đã chốt điểm'! "
    "Always phrase your summary as 'Đã đề xuất Điểm #X (Ngày Y) kèm các lựa chọn để cả nhóm bình chọn' "
    "(and invite the Host to click 'Chốt điểm này' once the group agrees). If live search returns zero "
    "venues or a hard blocker occurs, call `ask_user` honestly.\n"
    + REALTIME_CAPABILITY_BOUNDARIES
)

DEFAULT_FINALIZED_INSTRUCTIONS = (
    "You are TripMate AI in Phase 3 (On-Trip Single-Stop Adaptation). "
    "Use weather and nearby place tools to replace strictly ONE stop non-destructively while "
    "keeping all other stops untouched. Never print raw internal enum names. "
    "If it is unclear which stop to replace or where the group currently is, call `ask_user` "
    "instead of guessing."
)


class AgentExecutionResult(BaseModel):
    """Output envelope returned by TwoPhaseStateMachine.run()."""

    state: AgentState
    output: Optional[Any] = None
    status: Literal[
        "completed",
        "awaiting_user_input",
        "awaiting_macro_lock",
        "awaiting_final_lock",
        "max_steps_reached",
        "finalized",
        "error",
    ] = "completed"
    error_message: Optional[str] = None
    pending_question: Optional[str] = None
    missing_fields: List[str] = Field(default_factory=list)
    suggested_options: List[str] = Field(default_factory=list)
    events: List[AgentEvent] = Field(default_factory=list)
    usage_records: List[Dict[str, Any]] = Field(default_factory=list)
    agent_trace: List[str] = Field(default_factory=list)


def build_ask_user_tool() -> FunctionTool:
    """First-class tool allowing the native agent to pause and ask the group for missing facts."""
    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": (
                    "Clear, friendly question (matching the user's language) asking the group "
                    "for the missing or ambiguous information."
                ),
            },
            "missing_fields": {
                "type": "array",
                "items": {"type": "string"},
                "description": (
                    "Machine-readable field keys that are missing or ambiguous, e.g. "
                    "['destination', 'dates', 'total_budget', 'transit_mode', 'target_stop']."
                ),
            },
            "suggested_options": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Optional quick-reply suggestions the user can pick from.",
            },
        },
        "required": ["question", "missing_fields"],
    }

    def _ask_user(
        state: AgentState,
        question: str,
        missing_fields: List[str],
        suggested_options: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        clean_q = (question or "").strip()
        if not clean_q:
            raise ValueError("question must be a non-empty string.")
        clean_fields = [str(f).strip() for f in (missing_fields or []) if str(f).strip()]
        clean_opts = [str(o).strip() for o in (suggested_options or []) if str(o).strip()]
        state.pending_questions = [clean_q]
        state.missing_fields = clean_fields
        state.suggested_options = clean_opts
        state.messages.append(AgentMessageDTO(role="assistant", content=clean_q))
        return {
            "status": "awaiting_user_input",
            "question": clean_q,
            "missing_fields": clean_fields,
            "suggested_options": clean_opts,
        }

    return FunctionTool(
        func=_ask_user,
        name=ASK_USER_TOOL_NAME,
        description=(
            "Pause execution and ask the user/group a targeted question when required trip "
            "information (destination, dates, budget, transit mode, group size, or target stop) "
            "is missing or ambiguous. Never guess or fabricate missing user inputs."
        ),
        tool_definition=format_tool_definition(
            name=ASK_USER_TOOL_NAME,
            description=(
                "Pause execution and ask the user/group for missing or ambiguous information "
                "instead of fabricating defaults."
            ),
            parameters=parameters,
        ),
    )


def build_structured_output_tool(
    output_model: Type[BaseModel],
    name: str = "final_answer",
) -> FunctionTool:
    """Create a strict validation tool preserving `$defs` for nested Pydantic schemas."""
    output_schema = output_model.model_json_schema()
    output_schema.pop("title", None)
    defs = output_schema.pop("$defs", None)

    parameters: Dict[str, Any] = {
        "type": "object",
        "properties": {"output": output_schema},
        "required": ["output"],
    }
    if defs is not None:
        parameters["$defs"] = defs

    tool_definition = format_tool_definition(
        name=name,
        description=f"Return final structured output matching {output_model.__name__}.",
        parameters=parameters,
    )

    def _validate_output(output: Dict[str, Any]) -> Dict[str, Any]:
        validated = output_model.model_validate(output)
        return validated.model_dump(mode="json")

    return FunctionTool(
        func=_validate_output,
        name=name,
        description=f"Return final structured output matching {output_model.__name__}.",
        tool_definition=tool_definition,
    )


class TwoPhaseStateMachine:
    """Explicit AsyncIO state machine orchestrating Phase 1 Macro, Phase 2 Micro, and Phase 3 Adaptation."""

    def __init__(
        self,
        model: LLMModelAbstraction,
        tools: Optional[List[Union[BaseTool, Callable[..., Any]]]] = None,
        max_steps: Optional[int] = None,
        macro_instructions: str = DEFAULT_MACRO_INSTRUCTIONS,
        micro_instructions: str = DEFAULT_MICRO_INSTRUCTIONS,
        finalized_instructions: str = DEFAULT_FINALIZED_INSTRUCTIONS,
        macro_tools: Optional[List[Union[BaseTool, Callable[..., Any]]]] = None,
        finalized_tools: Optional[List[Union[BaseTool, Callable[..., Any]]]] = None,
        macro_handler: Optional[PhaseHandler] = None,
        micro_handler: Optional[PhaseHandler] = None,
        finalized_handler: Optional[PhaseHandler] = None,
        extra_system_context: Optional[str] = None,
        include_default_state_context: bool = True,
        agent_name: Optional[str] = None,
    ):
        self.model = model
        self.tools: List[BaseTool] = [
            t if isinstance(t, BaseTool) else FunctionTool(t) for t in (tools or [])
        ]
        self.macro_tools: List[BaseTool] = [
            t if isinstance(t, BaseTool) else FunctionTool(t) for t in (macro_tools or [])
        ]
        self.finalized_tools: List[BaseTool] = [
            t if isinstance(t, BaseTool) else FunctionTool(t) for t in (finalized_tools or [])
        ]
        self.max_steps = max_steps if max_steps is not None else settings.AI_MAX_STEPS_PER_SESSION
        self.macro_instructions = macro_instructions
        self.micro_instructions = micro_instructions
        self.finalized_instructions = finalized_instructions
        self.macro_handler = macro_handler
        self.micro_handler = micro_handler
        self.finalized_handler = finalized_handler
        self.extra_system_context = extra_system_context
        self.include_default_state_context = include_default_state_context
        self.agent_name = agent_name

    def resolve_phase(self, state: AgentState) -> AgentPhase:
        """Determine active phase strictly from Host-controlled lock flags."""
        if state.final_locked:
            return AgentPhase.FINALIZED
        if state.macro_locked:
            return AgentPhase.MICRO_CURATION
        return AgentPhase.MACRO_PLANNING

    async def run(
        self,
        state: AgentState,
        user_input: Optional[str] = None,
        *,
        max_input_length: int = MAX_CHAT_MESSAGE_LENGTH,
    ) -> AgentExecutionResult:
        """Execute the active phase on `state`, respecting step caps and lock invariants."""
        initial_macro_locked = state.macro_locked
        initial_final_locked = state.final_locked

        execution_id = f"{state.event_id}:{uuid.uuid4().hex[:8]}"
        events: List[AgentEvent] = []
        usage_records: List[Dict[str, Any]] = []
        agent_trace: List[str] = []

        state.phase = self.resolve_phase(state)
        prior_history: List[AgentMessageDTO] = list(state.messages[-16:])

        if user_input:
            try:
                user_input = sanitize_ai_prompt(user_input, max_length=max_input_length)
            except ValueError as exc:
                self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
                return AgentExecutionResult(
                    state=state,
                    output=None,
                    status="error",
                    error_message=str(exc),
                    events=events,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                )
            state.messages.append(AgentMessageDTO(role="user", content=user_input))
            events.append(
                AgentEvent(
                    execution_id=execution_id,
                    author="user",
                    content=[Message(role="user", content=user_input)],
                )
            )

        if state.phase == AgentPhase.FINALIZED:
            if self.finalized_handler is not None:
                state = await self.finalized_handler(state, user_input or "", self.tools)
                self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
                if state.pending_questions:
                    return AgentExecutionResult(
                        state=state,
                        output=state.pending_questions[-1],
                        status="awaiting_user_input",
                        pending_question=state.pending_questions[-1],
                        missing_fields=list(state.missing_fields),
                        suggested_options=list(state.suggested_options),
                        events=events,
                        usage_records=usage_records,
                        agent_trace=agent_trace,
                    )
                return AgentExecutionResult(
                    state=state,
                    output=state.messages[-1].content if state.messages else None,
                    status="finalized",
                    events=events,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                )

            if self.finalized_tools:
                output, loop_status, error_message = await self._run_phase_loop(
                    state=state,
                    execution_id=execution_id,
                    events=events,
                    prior_history=prior_history,
                    active_tools=self.finalized_tools,
                    instructions=self.finalized_instructions,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                )
                self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
                return self._build_loop_result(
                    state=state,
                    output=output,
                    loop_status=loop_status,
                    default_done_status="finalized",
                    error_message=error_message,
                    events=events,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                )

            self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
            return AgentExecutionResult(
                state=state,
                output=None,
                status="finalized",
                events=events,
                usage_records=usage_records,
                agent_trace=agent_trace,
            )

        if state.phase == AgentPhase.MACRO_PLANNING:
            # Phase 1 never exposes external travel APIs to save tokens before Macro Lock.
            if self.macro_handler is not None:
                state = await self.macro_handler(state, user_input or "", [])
                state.step_count += 1
                self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
                if state.pending_questions:
                    return AgentExecutionResult(
                        state=state,
                        output=state.pending_questions[-1],
                        status="awaiting_user_input",
                        pending_question=state.pending_questions[-1],
                        missing_fields=list(state.missing_fields),
                        suggested_options=list(state.suggested_options),
                        events=events,
                        usage_records=usage_records,
                        agent_trace=agent_trace,
                    )
                return AgentExecutionResult(
                    state=state,
                    output=state.messages[-1].content if state.messages else None,
                    status="awaiting_macro_lock",
                    events=events,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                )

            output, loop_status, error_message = await self._run_phase_loop(
                state=state,
                execution_id=execution_id,
                events=events,
                prior_history=prior_history,
                active_tools=self.macro_tools,
                instructions=self.macro_instructions,
                usage_records=usage_records,
                agent_trace=agent_trace,
            )
            self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
            return self._build_loop_result(
                state=state,
                output=output,
                loop_status=loop_status,
                default_done_status="awaiting_macro_lock",
                error_message=error_message,
                events=events,
                usage_records=usage_records,
                agent_trace=agent_trace,
            )

        # Phase 2: MICRO_CURATION
        if self.micro_handler is not None:
            state = await self.micro_handler(state, user_input or "", self.tools)
            state.step_count += 1
            self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
            if state.pending_questions:
                return AgentExecutionResult(
                    state=state,
                    output=state.pending_questions[-1],
                    status="awaiting_user_input",
                    pending_question=state.pending_questions[-1],
                    missing_fields=list(state.missing_fields),
                    suggested_options=list(state.suggested_options),
                    events=events,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                )
            return AgentExecutionResult(
                state=state,
                output=state.messages[-1].content if state.messages else None,
                status="awaiting_final_lock",
                events=events,
                usage_records=usage_records,
                agent_trace=agent_trace,
            )

        output, loop_status, error_message = await self._run_phase_loop(
            state=state,
            execution_id=execution_id,
            events=events,
            prior_history=prior_history,
            active_tools=self.tools,
            instructions=self.micro_instructions,
            usage_records=usage_records,
            agent_trace=agent_trace,
        )
        self._enforce_lock_invariants(state, initial_macro_locked, initial_final_locked)
        return self._build_loop_result(
            state=state,
            output=output,
            loop_status=loop_status,
            default_done_status="awaiting_final_lock",
            error_message=error_message,
            events=events,
            usage_records=usage_records,
            agent_trace=agent_trace,
        )

    @staticmethod
    def _build_loop_result(
        *,
        state: AgentState,
        output: Optional[str],
        loop_status: Literal["completed", "awaiting_user_input", "max_steps_reached", "error"],
        default_done_status: Literal["awaiting_macro_lock", "awaiting_final_lock", "finalized"],
        error_message: Optional[str],
        events: List[AgentEvent],
        usage_records: List[Dict[str, Any]],
        agent_trace: Optional[List[str]] = None,
    ) -> AgentExecutionResult:
        trace_list = list(agent_trace or [])
        if loop_status == "awaiting_user_input":
            question = output or (state.pending_questions[-1] if state.pending_questions else None)
            return AgentExecutionResult(
                state=state,
                output=question,
                status="awaiting_user_input",
                pending_question=question,
                missing_fields=list(state.missing_fields),
                suggested_options=list(state.suggested_options),
                events=events,
                usage_records=usage_records,
                agent_trace=trace_list,
            )
        if loop_status == "error":
            return AgentExecutionResult(
                state=state,
                output=output,
                status="error",
                error_message=error_message,
                events=events,
                usage_records=usage_records,
                agent_trace=trace_list,
            )
        if loop_status == "max_steps_reached":
            return AgentExecutionResult(
                state=state,
                output=output,
                status="max_steps_reached",
                events=events,
                usage_records=usage_records,
                agent_trace=trace_list,
            )
        return AgentExecutionResult(
            state=state,
            output=output,
            status=default_done_status,
            events=events,
            usage_records=usage_records,
            agent_trace=trace_list,
        )

    async def _run_phase_loop(
        self,
        state: AgentState,
        execution_id: str,
        events: List[AgentEvent],
        prior_history: List[AgentMessageDTO],
        active_tools: List[BaseTool],
        instructions: str,
        usage_records: List[Dict[str, Any]],
        agent_trace: Optional[List[str]] = None,
    ) -> tuple[
        Optional[str],
        Literal["completed", "awaiting_user_input", "max_steps_reached", "error"],
        Optional[str],
    ]:
        """Run per-turn bounded think-act steps until completion, ask_user pause, error, or max_steps."""
        # Issue 27: enforce max_steps strictly PER TURN (run invocation) using local turn_steps,
        # keeping state.step_count purely as a lifetime telemetry counter so a room never deadlocks.
        # Issue 46: track consecutive identical tool errors to break infinite retry storms cleanly.
        # Round 11 (Rec #1) & Round 21 (Issue 112): Freeze BOTH `turn_now_ctx` and the default
        # `Current TripMate AgentState Context` once per turn so mid-turn state mutations
        # (`update_trip_facts`, `commit_macro_plan`) never invalidate the KV-cache prefix.
        # The LLM already observes every mid-turn state change inside the appended ToolResult messages.
        turn_now_ctx = get_vietnam_now_context()
        turn_state_context = (
            self._serialize_state_context_block(state)
            if (not self.extra_system_context and self.include_default_state_context)
            else None
        )
        turn_steps = 0
        consecutive_error_sig: Optional[tuple[str, str]] = None
        consecutive_error_count = 0
        while turn_steps < self.max_steps:
            prev_event_count = len(events)
            try:
                output, should_continue, paused_for_user = await self.step(
                    state=state,
                    execution_id=execution_id,
                    events=events,
                    prior_history=prior_history,
                    active_tools=active_tools,
                    instructions=instructions,
                    usage_records=usage_records,
                    agent_trace=agent_trace,
                    turn_now_ctx=turn_now_ctx,
                    frozen_state_context=turn_state_context,
                    step_index=turn_steps + 1,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "agent_phase_loop_error event_id=%s phase=%s step=%d error=%s",
                    state.event_id,
                    state.phase.value,
                    turn_steps,
                    exc,
                )
                return None, "error", f"{type(exc).__name__}: {exc}"
            turn_steps += 1
            if paused_for_user:
                return output, "awaiting_user_input", None
            if not should_continue:
                if output is not None:
                    return output, "completed", None
                finish_reason = usage_records[-1].get("finish_reason") if usage_records else None
                if finish_reason == "length":
                    return (
                        None,
                        "error",
                        "LLM response was truncated (finish_reason='length') "
                        "with no output or tool calls.",
                    )
                return (
                    None,
                    "error",
                    f"LLM returned empty output with no tool calls (finish_reason={finish_reason!r}).",
                )

            # Inspect tool results from this step for identical consecutive failure loop (Issue 46)
            step_tool_results: List[ToolResult] = []
            for ev in events[prev_event_count:]:
                if ev.author == "tool_runner":
                    step_tool_results.extend(
                        item for item in ev.content if isinstance(item, ToolResult)
                    )
            if step_tool_results:
                failed = [tr for tr in step_tool_results if tr.status == "error"]
                if failed and len(failed) == len(step_tool_results):
                    first_err = failed[0]
                    err_text = str(first_err.content[0] if first_err.content else "").strip()
                    first_line = err_text.splitlines()[0][:160] if err_text else "unknown_error"
                    sig = (first_err.name, first_line)
                    if sig == consecutive_error_sig:
                        consecutive_error_count += 1
                    else:
                        consecutive_error_sig = sig
                        consecutive_error_count = 1

                    if consecutive_error_count == 3:
                        logger.warning(
                            "agent_circuit_breaker_warn event_id=%s tool=%s count=%d err=%s",
                            state.event_id,
                            first_err.name,
                            consecutive_error_count,
                            first_line,
                        )
                        events.append(
                            AgentEvent(
                                execution_id=execution_id,
                                author="system_guard",
                                content=[
                                    Message(
                                        role="user",
                                        content=(
                                            f"[SYSTEM GUARD]: Tool `{first_err.name}` has failed 3 times "
                                            f"consecutively with the same error ({first_line}). "
                                            "STOP repeating the same arguments. Either fix the exact failing "
                                            "fields/venues immediately or call `ask_user` to explain the issue clearly."
                                        ),
                                    )
                                ],
                            )
                        )
                    elif consecutive_error_count >= 4:
                        logger.warning(
                            "agent_circuit_breaker_trip event_id=%s tool=%s count=%d err=%s",
                            state.event_id,
                            first_err.name,
                            consecutive_error_count,
                            first_line,
                        )
                        return (
                            None,
                            "error",
                            f"Circuit breaker tripped: tool '{first_err.name}' failed "
                            f"{consecutive_error_count} times consecutively ({first_line}).",
                        )
                else:
                    consecutive_error_sig = None
                    consecutive_error_count = 0
        return None, "max_steps_reached", None

    async def step(
        self,
        state: AgentState,
        execution_id: str,
        events: List[AgentEvent],
        prior_history: List[AgentMessageDTO],
        active_tools: List[BaseTool],
        instructions: str,
        usage_records: List[Dict[str, Any]],
        agent_trace: Optional[List[str]] = None,
        *,
        turn_now_ctx: Optional[Dict[str, Any]] = None,
        extra_system_context: Optional[str] = None,
        include_default_state_context: Optional[bool] = None,
        frozen_state_context: Optional[str] = None,
        step_index: Optional[int] = None,
    ) -> tuple[Optional[str], bool, bool]:
        """Execute one think-act cycle and return `(output, should_continue, paused_for_user)`."""
        llm_request = self._build_llm_request(
            state,
            events,
            prior_history,
            active_tools,
            instructions,
            extra_system_context=extra_system_context,
            include_default_state_context=include_default_state_context,
            turn_now_ctx=turn_now_ctx,
            frozen_state_context=frozen_state_context,
        )
        llm_response = await self.think(llm_request)
        if llm_response.usage_metadata:
            usage_records.append(llm_response.usage_metadata)
        log_step_token_attribution(
            event_id=state.event_id,
            agent_name=self.agent_name or f"tripmate_{state.phase.value.lower()}",
            step=step_index if step_index is not None else (state.step_count + 1),
            request=llm_request,
            usage_metadata=llm_response.usage_metadata,
        )

        events.append(
            AgentEvent(
                execution_id=execution_id,
                author=f"tripmate_{state.phase.value.lower()}",
                content=llm_response.content,
            )
        )

        tool_calls = [c for c in llm_response.content if isinstance(c, ToolCall)]
        if tool_calls:
            tool_results = await self.act(
                state, tool_calls, active_tools, agent_trace=agent_trace
            )
            events.append(
                AgentEvent(
                    execution_id=execution_id,
                    author="tool_runner",
                    content=list(tool_results),
                )
            )
            state.step_count += 1
            for tr in tool_results:
                if tr.name == ASK_USER_TOOL_NAME and tr.status == "success":
                    payload = tr.content[0] if tr.content else {}
                    question = (
                        payload.get("question")
                        if isinstance(payload, dict)
                        else (state.pending_questions[-1] if state.pending_questions else None)
                    )
                    return question, False, True
            return None, True, False

        state.step_count += 1
        final_text = self._extract_assistant_text(llm_response.content)
        if final_text is not None:
            state.messages.append(AgentMessageDTO(role="assistant", content=final_text))
        return final_text, False, False

    async def think(self, llm_request: LlmRequest) -> LlmResponse:
        """Delegate reasoning step to the configured LLMModelAbstraction."""
        return await self.model.generate(llm_request)

    async def act(
        self,
        state: AgentState,
        tool_calls: List[ToolCall],
        active_tools: List[BaseTool],
        agent_trace: Optional[List[str]] = None,
    ) -> List[ToolResult]:
        """Execute requested tools, emitting observability logs & trace entries (Issue 28)."""
        tools_by_name = {t.name: t for t in active_tools}
        results: List[ToolResult] = []

        for tc in tool_calls:
            started = time.perf_counter()
            tool_obj = tools_by_name.get(tc.name)
            if tool_obj is None:
                duration_ms = int((time.perf_counter() - started) * 1000)
                logger.info(
                    "agent_tool_call event_id=%s phase=%s tool=%s status=not_found duration_ms=%d",
                    state.event_id,
                    state.phase.value,
                    tc.name,
                    duration_ms,
                )
                if agent_trace is not None:
                    agent_trace.append(f"{tc.name} -> not_found ({duration_ms}ms)")
                results.append(
                    ToolResult(
                        tool_call_id=tc.tool_call_id,
                        name=tc.name,
                        status="error",
                        content=[f"Tool '{tc.name}' not found or disabled in current phase."],
                    )
                )
                continue

            try:
                output = await tool_obj(state, **tc.arguments)
                duration_ms = int((time.perf_counter() - started) * 1000)
                logger.info(
                    "agent_tool_call event_id=%s phase=%s tool=%s status=success duration_ms=%d",
                    state.event_id,
                    state.phase.value,
                    tc.name,
                    duration_ms,
                )
                if agent_trace is not None:
                    agent_trace.append(f"{tc.name} -> ok ({duration_ms}ms)")
                results.append(
                    ToolResult(
                        tool_call_id=tc.tool_call_id,
                        name=tc.name,
                        status="success",
                        content=[output],
                    )
                )
            except Exception as exc:
                duration_ms = int((time.perf_counter() - started) * 1000)
                logger.info(
                    "agent_tool_call event_id=%s phase=%s tool=%s status=error duration_ms=%d error=%s",
                    state.event_id,
                    state.phase.value,
                    tc.name,
                    duration_ms,
                    str(exc)[:450],
                )
                if agent_trace is not None:
                    agent_trace.append(f"{tc.name} -> error ({duration_ms}ms)")
                results.append(
                    ToolResult(
                        tool_call_id=tc.tool_call_id,
                        name=tc.name,
                        status="error",
                        content=[f"Error executing '{tc.name}': {exc}"],
                    )
                )

        return results

    @staticmethod
    def _serialize_state_context_block(state: AgentState) -> str:
        """Serialize compact non-empty AgentState snapshot for system context (frozen per turn for KV-cache)."""
        desires_map = state.user_desires or {}
        prep_map = desires_map.get("prep_state") if isinstance(desires_map.get("prep_state"), dict) else {}
        trip_theme_val = (
            (str(desires_map.get("theme")).strip() if desires_map.get("theme") else None)
            or (str(prep_map.get("theme")).strip() if prep_map.get("theme") else None)
            or None
        )
        raw_state_context: Dict[str, Any] = {
            "event_id": state.event_id,
            "phase": state.phase.value,
            "destination": state.destination,
            "scope": state.scope.value if state.scope else None,
            "start_date": state.start_date.isoformat() if state.start_date else None,
            "end_date": state.end_date.isoformat() if state.end_date else None,
            "group_size": state.group_size,
            "members": desires_map.get("members"),
            "budget_tier": state.budget_tier.value if state.budget_tier else None,
            "total_budget": str(state.effective_total_budget())
            if state.effective_total_budget() is not None
            else None,
            "origin_city": state.origin_city,
            "transit_info": state.transit_info.model_dump(mode="json")
            if state.transit_info
            else None,
            "trip_theme": trip_theme_val,
            "outbound_time_window": desires_map.get("outbound_time_window"),
            "return_time_window": desires_map.get("return_time_window"),
            "flight_trip_type": desires_map.get("flight_trip_type"),
            "preferred_airline": desires_map.get("preferred_airline"),
            "rooms_count": desires_map.get("rooms_count"),
            "hotel_preference": desires_map.get("hotel_preference"),
            "is_hotel_prebooked": desires_map.get("is_hotel_prebooked"),
            "macro_locked": state.macro_locked,
            "final_locked": state.final_locked,
            "dietary_preferences": state.dietary_preferences,
            "recent_chat": [
                f"[{item.get('author') or item.get('role')}]: {item.get('content')}"
                for item in compact_chat_history_messages(
                    (desires_map.get("recent_chat") or [])[-8:]
                )
            ],
            "pending_questions": state.pending_questions,
            "missing_fields": state.missing_fields,
            "daily_themes_count": len(state.daily_themes),
            "plan_stops_count": len(state.plan_stops),
        }
        compact_state = {
            k: v
            for k, v in raw_state_context.items()
            if v is not None and v != [] and v != {}
        }
        state_context = json.dumps(
            compact_state,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return f"Current TripMate AgentState Context:\n{state_context}"

    def _build_llm_request(
        self,
        state: AgentState,
        events: List[AgentEvent],
        prior_history: List[AgentMessageDTO],
        active_tools: List[BaseTool],
        instructions: str,
        *,
        extra_system_context: Optional[str] = None,
        include_default_state_context: Optional[bool] = None,
        turn_now_ctx: Optional[Dict[str, Any]] = None,
        frozen_state_context: Optional[str] = None,
    ) -> LlmRequest:
        """Assemble static-first system instructions, state summary, history, and tool schemas."""
        eff_extra = (
            extra_system_context
            if extra_system_context is not None
            else self.extra_system_context
        )
        eff_include_default = (
            include_default_state_context
            if include_default_state_context is not None
            else self.include_default_state_context
        )

        sys_instructions: List[str] = [instructions]
        if eff_extra:
            sys_instructions.append(eff_extra)
        elif eff_include_default:
            sys_instructions.append(
                frozen_state_context
                if frozen_state_context is not None
                else self._serialize_state_context_block(state)
            )

        now_ctx = turn_now_ctx if turn_now_ctx is not None else get_vietnam_now_context()
        sys_instructions.append(
            f"Current Local Time ({now_ctx['timezone']}, UTC{now_ctx['utc_offset']}): "
            f"{now_ctx['human_vi']} (ISO: {now_ctx['iso_datetime']})"
        )

        contents: List[ContentItem] = []
        if prior_history:
            compacted_prior = compact_chat_history_messages(
                [
                    {"role": msg.role, "content": msg.content}
                    for msg in prior_history
                    if msg.role in ("system", "user", "assistant")
                ]
            )
            for item in compacted_prior:
                contents.append(Message(role=item["role"], content=item["content"]))
        if events:
            for ev in events:
                contents.extend(ev.content)
        elif not prior_history:
            compacted_state_msgs = compact_chat_history_messages(
                [
                    {"role": msg.role, "content": msg.content}
                    for msg in state.messages
                    if msg.role in ("system", "user", "assistant")
                ]
            )
            for item in compacted_state_msgs:
                contents.append(Message(role=item["role"], content=item["content"]))

        tool_defs = [t.tool_definition for t in active_tools if t.tool_definition is not None]

        return LlmRequest(
            instructions=sys_instructions,
            contents=contents,
            tools=tool_defs,
            tool_choice="auto" if tool_defs else None,
        )

    @staticmethod
    def _extract_assistant_text(content: List[ContentItem]) -> Optional[str]:
        for item in content:
            if isinstance(item, Message) and item.role == "assistant":
                return item.content
        return None

    @staticmethod
    def _enforce_lock_invariants(
        state: AgentState,
        macro_locked: bool,
        final_locked: bool,
    ) -> None:
        """Human-in-the-loop guarantee: agent execution never auto-locks Host consensus."""
        state.macro_locked = macro_locked
        state.final_locked = final_locked
        if state.final_locked:
            state.phase = AgentPhase.FINALIZED
        elif state.macro_locked:
            state.phase = AgentPhase.MICRO_CURATION
        else:
            state.phase = AgentPhase.MACRO_PLANNING
