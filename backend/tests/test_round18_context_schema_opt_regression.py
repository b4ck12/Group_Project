"""Round 18 regression tests covering Issues 86-90 (Context & Schema Optimization)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.ai_agents.context_loader import (
    ActivePlanSnapshot,
    AgentContextLoader,
    GroupReadinessContext,
    RoomChatHistoryItem,
    RoomContextSnapshot,
    RoomMemberContext,
    compact_chat_history_messages,
)
from app.ai_agents.model_abstraction import (
    LLMModelAbstraction,
    LlmRequest,
    LlmResponse,
    Message,
    ToolCall,
    ToolResult,
    estimate_request_token_attribution,
)
from app.ai_agents.schemas import MacroDraftOutput, NextStopCurationOutput
from app.ai_agents.state import AgentPhase, AgentState, DailyThemeDTO
from app.ai_agents.state_machine import TwoPhaseStateMachine, build_structured_output_tool
from app.ai_agents.toolkits import (
    build_commit_macro_plan_tool,
    build_commit_next_stop_tool,
    build_get_room_context_tool,
    build_read_only_travel_tools,
    build_upsert_macro_proposal_tool,
)
from app.ai_agents.tools import strip_schema_noise
from app.models.enums import EventScope
from app.schemas.place import POIItem, PlaceSearchResponse
from app.services.cache_service import InMemoryCache
from app.services.external_travel_service import (
    ExternalTravelService,
    _compact_booking_url,
    create_hotel_api_breaker,
)
from app.worker import AgentWorkerRuntime

VN_TZ = timezone(timedelta(hours=7))


def _make_mature_14_stop_snapshot(*, macro_locked: bool = True) -> RoomContextSnapshot:
    stops = []
    base_d = date(2027, 1, 10)
    for idx in range(14):
        day = 1 if idx < 5 else (2 if idx < 10 else 3)
        order = (idx % 5) + 1
        hour = 8 + (order - 1) * 2
        st = datetime(2027, 1, 10 + day - 1, hour, 0, tzinfo=VN_TZ)
        et = st + timedelta(minutes=90)
        stops.append(
            {
                "id": f"stop-{idx + 1}",
                "day_number": day,
                "stop_date": (base_d + timedelta(days=day - 1)).isoformat(),
                "order_index": order,
                "time_slot": "MORNING" if hour < 12 else ("AFTERNOON" if hour < 17 else "EVENING"),
                "start_time": st.isoformat(),
                "end_time": et.isoformat(),
                "duration_minutes": 90,
                "slot_title": f"Hoạt động #{order} Ngày {day}",
                "place_name": f"Địa điểm thật Đà Lạt #{idx + 1}",
                "place_ref_id": f"ChIJRealDalatPlace{idx + 1:03d}",
                "category": ["ATTRACTION", "RESTAURANT", "CAFE", "HOTEL"][idx % 4],
                "address": f"Số {10 + idx}, Đường Trần Phú, Phường 3, Đà Lạt, Lâm Đồng",
                "lat": 11.94 + idx * 0.002,
                "lng": 108.44 + idx * 0.002,
                "estimated_cost": "250000",
                "transport_mode": "TAXI_GRAB",
                "transit_cost": "45000",
                "stop_status": "SELECTED_AFTER_VOTE",
                "selected_candidate_id": f"cand-{idx + 1}-a",
                "note": "Ghi chú chi tiết rất dài về địa điểm và giờ cao điểm cho cả nhóm 4 người." * 3,
                "up_votes": 3,
                "down_votes": 0,
            }
        )
    # Add a rejected stop that must be omitted from compact views
    stops.append(
        {
            "id": "stop-rejected",
            "day_number": 1,
            "order_index": 99,
            "place_name": "Old Rejected Place",
            "place_ref_id": "ChIJRejected001",
            "stop_status": "REJECTED_IN_VOTE",
        }
    )

    macro_roadmap = [
        {
            "day": d,
            "theme": f"Ngày {d}: Săn mây & ẩm thực Đà Lạt",
            "summary": f"Khám phá khu vực trung tâm ngày {d}.",
            "selectedThemeId": f"d{d}-opt1",
            "themeOptions": [
                {"id": f"d{d}-opt1", "title": f"Ngày {d}: Săn mây", "desc": "Đi sớm ngắm mây.", "votes": ["u1"]},
                {"id": f"d{d}-opt2", "title": f"Ngày {d}: Hồ Tuyền Lâm", "desc": "Chèo SUP nhẹ.", "votes": []},
            ],
        }
        for d in (1, 2, 3)
    ]

    long_ai = ("Tóm tắt lịch trình rất chi tiết cho cả nhóm tại Đà Lạt kèm các ghi chú di chuyển. " * 14).strip()
    recent_messages = [
        RoomChatHistoryItem(
            id=f"m-{i}",
            role="USER" if i % 2 == 0 else "AI",
            author_name="Dương" if i % 2 == 0 else "@TripMate",
            content=(
                f"Người dùng nói câu #{i}: muốn tìm quán lẩu gà lá é gần chợ."
                if i % 2 == 0
                else f"[AI #{i}] {long_ai}"
            ),
        )
        for i in range(15)
    ]

    return RoomContextSnapshot(
        event_id="ev-mature-18",
        event_name="Đà Lạt 3N2Đ",
        destination="Đà Lạt",
        scope=EventScope.VACATION,
        start_date=date(2027, 1, 10),
        end_date=date(2027, 1, 12),
        total_budget=Decimal("14000000"),
        origin_city="TP. Hồ Chí Minh",
        transit_mode="INTERCITY_BUS",
        is_transit_prebooked=True,
        duration_days=3,
        macro_locked=macro_locked,
        final_locked=False,
        group_size=4,
        members=[
            RoomMemberContext(user_id="u1", full_name="Dương", role="HOST"),
            RoomMemberContext(user_id="u2", full_name="Minh", role="MEMBER", dietary_notes="Không ăn cay"),
        ],
        group_readiness=GroupReadinessContext(
            ready_count=2,
            total_members=2,
            all_members_ready=True,
            unready_member_names=[],
            ready_members={"u1": True, "u2": True},
        ),
        prep_state={"dest": "Đà Lạt", "days": "3 ngày 2 đêm"},
        plan_stage="detailed",
        active_plan=ActivePlanSnapshot(
            plan_id="plan-18",
            version_number=1,
            status="INITIAL",
            title="Đà Lạt 3N2Đ",
            total_budget=Decimal("14000000"),
            macro_roadmap=macro_roadmap,
            stops=stops,
            votes_summary={f"stop-{i + 1}": {"UP": 3, "DOWN": 0} for i in range(14)},
        ),
        recent_messages=recent_messages,
    )


# ---------------------------------------------------------------------------
# Issue 86 — Per-Step Token Attribution Logger
# ---------------------------------------------------------------------------


def test_issue_86_estimate_request_token_attribution_five_buckets():
    req = LlmRequest(
        instructions=["System instructions block", "Real Room Context:\n{\"event_id\":\"e1\"}"],
        contents=[
            Message(role="user", content="Tìm quán ăn ở Đà Lạt"),
            ToolCall(tool_call_id="tc1", name="search_places", arguments={"query": "lẩu gà"}),
            ToolResult(tool_call_id="tc1", name="search_places", status="success", content=[{"total": 2}]),
        ],
        tools=[{"type": "function", "function": {"name": "search_places", "parameters": {"type": "object"}}}],
    )
    attr = estimate_request_token_attribution(req)
    assert attr["tools_chars"] > 0
    assert attr["system_prompt_chars"] == len("System instructions block")
    assert attr["room_context_chars"] == len("Real Room Context:\n{\"event_id\":\"e1\"}")
    assert attr["chat_history_chars"] == len("Tìm quán ăn ở Đà Lạt")
    assert attr["tool_results_chars"] > 0
    assert attr["total_chars"] == (
        attr["tools_chars"]
        + attr["system_prompt_chars"]
        + attr["room_context_chars"]
        + attr["chat_history_chars"]
        + attr["tool_results_chars"]
    )
    assert attr["total_est_tokens"] >= 1


@pytest.mark.asyncio
async def test_issue_86_state_machine_and_worker_qa_emit_step_token_logs(caplog):
    caplog.set_level(logging.INFO)
    mock_model = MagicMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(
        return_value=LlmResponse(
            content=[Message(role="assistant", content="Xin chào!")],
            usage_metadata={
                "input_tokens": 1200,
                "cached_input_tokens": 900,
                "output_tokens": 45,
            },
        )
    )
    sm = TwoPhaseStateMachine(model=mock_model, max_steps=2, agent_name="tripmate_curate_next_stop")
    await sm.run(AgentState(event_id="ev-86-sm", macro_locked=True), user_input="Chào bạn")

    mock_ckpt = MagicMock()
    mock_ckpt.load_latest_checkpoint = AsyncMock(return_value=None)
    mock_ckpt.load_latest_state = AsyncMock(return_value=None)
    rt = AgentWorkerRuntime(model=mock_model, checkpoint_dal=mock_ckpt, session_factory=None)
    await rt.execute_task(event_id="ev-86-qa", task_type="AGENT_QA", payload={"content": "@TripMate chào"})

    step_logs = [rec.getMessage() for rec in caplog.records if "agent_step_tokens" in rec.getMessage()]
    assert any(
        "event_id=ev-86-sm" in msg
        and "agent=tripmate_curate_next_stop" in msg
        and "uncached_input_tokens=300" in msg
        for msg in step_logs
    )
    assert any("event_id=ev-86-qa" in msg and "cached_input_tokens=900" in msg for msg in step_logs)


# ---------------------------------------------------------------------------
# Issue 87 — Room Snapshot Compaction & No recent_messages Duplication
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_87_mature_room_snapshot_compact_under_8kb_and_preserves_essential_fields():
    snap = _make_mature_14_stop_snapshot(macro_locked=True)
    compact_no_chat = snap.to_compact_dict(include_recent_messages=False)

    assert "recent_messages" not in compact_no_chat
    encoded_bytes = len(json.dumps(compact_no_chat, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    assert encoded_bytes < 8192, f"Expected < 8 KB, got {encoded_bytes} bytes"

    # Essential stop lookup fields preserved; heavy/redundant fields trimmed; rejected stops omitted
    stops = compact_no_chat["active_plan"]["stops"]
    assert len(stops) == 14
    first_stop = stops[0]
    for required_key in (
        "id",
        "day_number",
        "order_index",
        "slot_title",
        "place_name",
        "place_ref_id",
        "category",
        "lat",
        "lng",
        "start_time",
        "end_time",
        "estimated_cost",
        "stop_status",
    ):
        assert required_key in first_stop
    for stripped_key in ("note", "address", "up_votes", "down_votes"):
        assert stripped_key not in first_stop

    # Unselected themeOptions dropped when macro_locked=True
    for day_item in compact_no_chat["active_plan"]["macro_roadmap"]:
        assert "themeOptions" not in day_item
        assert "theme" in day_item

    # Pre-macro-lock snapshot still preserves themeOptions for Stage 2 voting
    unlocked_snap = _make_mature_14_stop_snapshot(macro_locked=False)
    unlocked_compact = unlocked_snap.to_compact_dict(include_recent_messages=False)
    assert "themeOptions" in unlocked_compact["active_plan"]["macro_roadmap"][0]

    # Hydration still populates full PlaceStopDTO address/note while keeping active_plan_summary compact
    hydrated = AgentContextLoader.hydrate_agent_state(AgentState(event_id="ev-mature-18"), snap)
    assert len(hydrated.plan_stops) == 14
    assert "Đường Trần Phú" in hydrated.plan_stops[0].address
    assert "address" not in hydrated.user_desires["active_plan_summary"]["stops"][0]


@pytest.mark.asyncio
async def test_issue_87_get_room_context_tool_omits_duplicate_recent_messages():
    snap = _make_mature_14_stop_snapshot(macro_locked=True)

    class _FakeSessionCtx:
        async def __aenter__(self):
            return MagicMock()

        async def __aexit__(self, exc_type, exc, tb):
            return False

    tool_fn = build_get_room_context_tool(session_factory=lambda: _FakeSessionCtx())
    with patch.object(AgentContextLoader, "load_room_context", AsyncMock(return_value=snap)):
        out = await tool_fn.execute(state=AgentState(event_id="ev-mature-18"))

    assert "recent_messages" not in out
    assert out["destination"] == "Đà Lạt"
    assert len(out["active_plan"]["stops"]) == 14


# ---------------------------------------------------------------------------
# Issue 88 — Compact search_places & search_hotels Tool Payloads
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_issue_88_search_places_caps_at_8_and_trims_weekday_hours_unless_requested():
    mock_places = MagicMock()
    mock_places.search_places = AsyncMock(
        return_value=PlaceSearchResponse(
            provider="gmaps_web",
            total=12,
            results=[
                POIItem(
                    place_id=f"ChIJCompact{i:02d}",
                    name=f"Quán Ăn #{i + 1}",
                    address=f"Số {i + 1} Trần Phú, Đà Lạt",
                    lat=11.94 + i * 0.001,
                    lng=108.44 + i * 0.001,
                    category="RESTAURANT",
                    rating=4.6,
                    metadata={
                        "parsed_price_vnd": "150000",
                        "weekday_hours": ["Monday: 07:00 – 22:00", "Tuesday: 07:00 – 22:00"],
                    },
                )
                for i in range(12)
            ],
        )
    )
    tools = {t.name: t for t in build_read_only_travel_tools(places_service=mock_places)}
    search_tool = tools["search_places"]
    state = AgentState(event_id="ev-88", destination="Đà Lạt")

    out_default = await search_tool.execute(state=state, query="quán ăn Đà Lạt", category="RESTAURANT")
    assert out_default["total"] == 8
    assert len(out_default["results"]) == 8
    assert "note" not in out_default
    first = out_default["results"][0]
    assert first["place_id"] == "ChIJCompact00"
    assert first["live_price_vnd"] == "150000"
    assert "weekday_hours" not in first

    out_hours = await search_tool.execute(
        state=state, query="quán ăn Đà Lạt", category="RESTAURANT", include_hours=True
    )
    assert out_hours["results"][0]["weekday_hours"] == [
        "Monday: 07:00 – 22:00",
        "Tuesday: 07:00 – 22:00",
    ]


@pytest.mark.asyncio
async def test_issue_88_search_hotels_trims_long_query_urls_and_limits_links_to_top_3():
    long_qs = "?cid=1891463&adults=4&rooms=2&checkIn=2027-01-10&los=2&searchrequestid=" + ("x" * 180)
    fake_client = MagicMock()
    fake_client.search.return_value = [
        SimpleNamespace(
            provider="agoda",
            hotel_id=f"h{i}",
            name=f"Dalat Villa #{i + 1}",
            address="Đà Lạt",
            latitude=11.94,
            longitude=108.44,
            star_rating=4.0,
            rating=8.7,
            rating_scale=10.0,
            review_count=120,
            price_per_night=1000000.0 + i * 50000,
            total_price=2000000.0 + i * 100000,
            currency="VND",
            is_available=True,
            available_rooms=3,
            booking_url=f"https://www.agoda.com/dalat-villa-{i + 1}/hotel/dalat-vn.html{long_qs}",
            phone=None,
            website=None,
        )
        for i in range(6)
    ]
    service = ExternalTravelService(
        places_service=MagicMock(api_key="", use_web_client=False),
        hotel_client=fake_client,
        hotel_breaker=create_hotel_api_breaker(),
        use_hotel_api=True,
    )
    with patch("app.services.cache_service._get_active_cache", return_value=InMemoryCache()):
        res = await service.search_hotels_live(
            "Đà Lạt", checkin="2027-01-10", checkout="2027-01-12", guests=4, rooms=2
        )

    assert res["total"] == 6
    # Top 3 keep clean booking_url without verbose query string
    for idx in range(3):
        url = res["hotels"][idx]["booking_url"]
        assert url == f"https://www.agoda.com/dalat-villa-{idx + 1}/hotel/dalat-vn.html"
        assert "?" not in url
    # Items 4..6 omit booking_url while preserving hotel_id for inspect_hotel
    for idx in range(3, 6):
        assert "booking_url" not in res["hotels"][idx]
        assert res["hotels"][idx]["hotel_id"] == f"h{idx}"

    # Query-driven fallback search URLs (>120 chars with Vietnamese encoding) MUST keep query string
    search_url = (
        "https://www.agoda.com/search?text=Kh%C3%A1ch+S%E1%BA%A1n+M%C6%B0%E1%BB%9Dng+Thanh+"
        "Grand+%C4%90%C3%A0+L%E1%BA%A1t+Trung+T%C3%A2m&adults=4&checkin=2027-01-10&checkout=2027-01-12"
    )
    assert len(search_url) > 120
    assert _compact_booking_url(search_url) == search_url


# ---------------------------------------------------------------------------
# Issue 89 — Truncate Prior Assistant Essays While Keeping User Messages Verbatim
# ---------------------------------------------------------------------------


def test_issue_89_compact_chat_history_preserves_all_users_and_last_2_assistant_verbatim():
    long_user_msg = "Người dùng nhắn rất dài liệt kê 5 yêu cầu đi chơi: " + ("chi tiết " * 80)
    long_ai_old = "Phản hồi cũ rất dài của AI " + ("nội dung lịch trình " * 40)
    long_ai_recent_1 = "Phản hồi gần nhất #1 của AI " + ("nội dung gần đây " * 40)
    long_ai_recent_2 = "Phản hồi gần nhất #2 của AI " + ("nội dung mới nhất " * 40)

    msgs = [
        {"role": "USER", "author": "Dương", "content": long_user_msg},
        {"role": "AI", "author": "@TripMate", "content": long_ai_old},
        {"role": "USER", "author": "Lan", "content": "Mình đi xe máy từ Hà Nội nhé"},
        {"role": "AI", "author": "@TripMate", "content": long_ai_recent_1},
        {"role": "AI", "author": "@TripMate", "content": long_ai_recent_2},
    ]
    out = compact_chat_history_messages(msgs)

    # All user messages kept 100% verbatim
    assert out[0]["content"] == long_user_msg
    assert out[2]["content"] == "Mình đi xe máy từ Hà Nội nhé"
    # Older assistant message truncated
    assert len(out[1]["content"]) < 380
    assert out[1]["content"].endswith("… [rút gọn]")
    # Last 2 assistant messages kept 100% verbatim
    assert out[3]["content"] == long_ai_recent_1
    assert out[4]["content"] == long_ai_recent_2


@pytest.mark.asyncio
async def test_issue_89_worker_qa_and_curate_truncate_old_ai_replies_only():
    snap = _make_mature_14_stop_snapshot(macro_locked=True)
    captured_reqs: list[LlmRequest] = []

    async def _fake_gen(req: LlmRequest) -> LlmResponse:
        captured_reqs.append(req)
        return LlmResponse(content=[Message(role="assistant", content="OK")], usage_metadata={"input_tokens": 500, "output_tokens": 10})

    mock_model = MagicMock(spec=LLMModelAbstraction)
    mock_model.generate = AsyncMock(side_effect=_fake_gen)
    mock_ckpt = MagicMock()
    hydrated_state = AgentContextLoader.hydrate_agent_state(
        AgentState(
            event_id="ev-mature-18",
            destination="Đà Lạt",
            macro_locked=True,
            phase=AgentPhase.MICRO_CURATION,
            daily_themes=[DailyThemeDTO(day=1, theme="Ngày 1")],
        ),
        snap,
    )
    mock_ckpt.load_latest_checkpoint = AsyncMock(
        return_value=SimpleNamespace(state=hydrated_state, metadata={"execution_status": "awaiting_final_lock"})
    )

    rt = AgentWorkerRuntime(model=mock_model, checkpoint_dal=mock_ckpt, session_factory=None)
    rt._hydrate_state_from_db = AsyncMock(return_value=hydrated_state)
    await rt.execute_task(event_id="ev-mature-18", task_type="AGENT_QA", payload={"content": "@TripMate tóm tắt nhanh"})

    assert len(captured_reqs) == 1
    ai_msgs = [m for m in captured_reqs[0].contents if isinstance(m, Message) and m.role == "assistant"]
    user_msgs = [m for m in captured_reqs[0].contents if isinstance(m, Message) and m.role == "user"]
    assert len(ai_msgs) >= 3
    # Older assistant replies truncated; last 2 verbatim; all user messages untouched
    assert ai_msgs[0].content.endswith("… [rút gọn]")
    assert not ai_msgs[-1].content.endswith("… [rút gọn]")
    assert not ai_msgs[-2].content.endswith("… [rút gọn]")
    assert all("… [rút gọn]" not in m.content for m in user_msgs)


# ---------------------------------------------------------------------------
# Issue 90 — Strip Pydantic `title` and Nullable `anyOf` Schema Noise
# ---------------------------------------------------------------------------


def _find_title_metadata_keys(node, *, in_properties: bool = False) -> list[str]:
    hits: list[str] = []
    if isinstance(node, list):
        for item in node:
            hits.extend(_find_title_metadata_keys(item))
    elif isinstance(node, dict):
        for k, v in node.items():
            if not in_properties and k == "title" and isinstance(v, str):
                hits.append(v)
            if k in ("properties", "$defs") and isinstance(v, dict):
                for sub_v in v.values():
                    hits.extend(_find_title_metadata_keys(sub_v, in_properties=False))
            else:
                hits.extend(_find_title_metadata_keys(v, in_properties=False))
    return hits


def _has_null_anyof_branch(node) -> bool:
    if isinstance(node, list):
        return any(_has_null_anyof_branch(item) for item in node)
    if isinstance(node, dict):
        for union_key in ("anyOf", "oneOf"):
            branches = node.get(union_key)
            if isinstance(branches, list):
                for b in branches:
                    if isinstance(b, dict) and set(b.keys()) == {"type"} and b.get("type") == "null":
                        return True
        return any(_has_null_anyof_branch(v) for v in node.values())
    return False


def test_issue_90_pydantic_commit_tool_schemas_stripped_by_at_least_20_percent():
    raw_macro = len(json.dumps(MacroDraftOutput.model_json_schema(), ensure_ascii=False, separators=(",", ":")))
    clean_macro_params = build_commit_macro_plan_tool().tool_definition["function"]["parameters"]
    clean_macro = len(json.dumps(clean_macro_params, ensure_ascii=False, separators=(",", ":")))

    raw_next = len(json.dumps(NextStopCurationOutput.model_json_schema(), ensure_ascii=False, separators=(",", ":")))
    clean_next_params = build_commit_next_stop_tool().tool_definition["function"]["parameters"]
    clean_next = len(json.dumps(clean_next_params, ensure_ascii=False, separators=(",", ":")))

    # >= 20% reduction over raw Pydantic schema
    assert clean_macro <= raw_macro * 0.80, f"Macro schema reduction insufficient: {clean_macro} vs {raw_macro}"
    assert clean_next <= raw_next * 0.80, f"NextStop schema reduction insufficient: {clean_next} vs {raw_next}"

    # Zero metadata "title" keys and zero nullable {"type": "null"} anyOf branches
    assert _find_title_metadata_keys(clean_macro_params) == []
    assert _find_title_metadata_keys(clean_next_params) == []
    assert not _has_null_anyof_branch(clean_macro_params)
    assert not _has_null_anyof_branch(clean_next_params)

    # Nested $defs and required fields remain intact (lean NextStopInputSchema omits backend-managed fields)
    assert "StopInputSchema" in clean_next_params["$defs"]
    assert "CandidateOptionInputSchema" in clean_next_params["$defs"]
    assert "BackupOptionInputSchema" in clean_next_params["$defs"]
    assert "RecommendedDishInputSchema" in clean_next_params["$defs"]
    stop_props = clean_next_params["$defs"]["StopInputSchema"]["properties"]
    for backend_only in ("order_index", "stop_status", "is_initial_stop", "is_finalized_stop", "selected_candidate_id"):
        assert backend_only not in stop_props
    assert clean_next_params["properties"]["output"]["required"] == ["summary", "stop"]

    # Property literally named "title" (in upsert_macro_proposal) MUST NOT be stripped!
    upsert_params = build_upsert_macro_proposal_tool().tool_definition["function"]["parameters"]
    assert "title" in upsert_params["properties"]
    assert upsert_params["properties"]["title"]["type"] == "string"

    # T9b: search_places exposes only lat/lng/radius_m in JSON schema (hiding duplicate aliases)
    sp_tool = next(t for t in build_read_only_travel_tools() if t.name == "search_places")
    sp_props = sp_tool.tool_definition["function"]["parameters"]["properties"]
    assert {"lat", "lng", "radius_m"} <= set(sp_props.keys())
    for alias in ("center_lat", "center_lng", "radius_meters"):
        assert alias not in sp_props

    # build_structured_output_tool also strips noise while preserving $defs
    structured_params = build_structured_output_tool(NextStopCurationOutput).tool_definition["function"]["parameters"]
    assert _find_title_metadata_keys(structured_params) == []
    assert not _has_null_anyof_branch(structured_params)
    assert "PlaceStopDTO" in structured_params["$defs"]


def test_issue_90_strip_schema_noise_handles_decimal_and_title_property():
    sample = {
        "type": "object",
        "title": "SampleModel",
        "properties": {
            "title": {"title": "Title", "type": "string"},
            "cost": {
                "anyOf": [
                    {"type": "number"},
                    {"type": "string", "pattern": "^\\d+$"},
                    {"type": "null"},
                ],
                "default": None,
                "title": "Cost",
            },
            "note": {
                "anyOf": [{"type": "string", "maxLength": 200}, {"type": "null"}],
                "default": None,
                "description": "Optional note",
                "title": "Note",
            },
            "transit": {
                "anyOf": [{"$ref": "#/$defs/TransitInfoDTO"}, {"type": "null"}],
                "default": None,
                "description": "Optional transit block",
                "title": "Transit",
            },
        },
        "required": ["title"],
    }
    cleaned = strip_schema_noise(sample)
    assert "title" not in cleaned
    assert "title" in cleaned["properties"]
    assert cleaned["properties"]["title"] == {"type": "string"}
    assert cleaned["properties"]["cost"] == {
        "anyOf": [{"type": "number"}, {"type": "string", "pattern": "^\\d+$"}]
    }
    assert cleaned["properties"]["note"] == {
        "type": "string",
        "maxLength": 200,
        "description": "Optional note",
    }
    assert cleaned["properties"]["transit"] == {"$ref": "#/$defs/TransitInfoDTO"}
