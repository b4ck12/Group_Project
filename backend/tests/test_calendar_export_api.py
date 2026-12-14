"""Unit and API integration tests for TASK-313 (Calendar .ics Export Service)."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
import pytest

from app.api.v1.dependencies import get_current_user_id, get_event_membership
from app.core.database import get_db
from app.main import app
from app.models.enums import (
    EventRole,
    EventScope,
    PlanStatus,
    StopCategory,
    StopStatus,
    TimeSlot,
    TransportMode,
)
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.services.calendar_service import (
    CalendarService,
    _escape_ics_text,
    _fold_ics_line,
    _resolve_stop_window,
)


def _make_scalar_result(value):
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    return result


def _make_scalars_all_result(values):
    result = MagicMock()
    scalars_mock = MagicMock()
    scalars_mock.all.return_value = values
    result.scalars.return_value = scalars_mock
    return result


def _make_mock_db(execute_side_effects=None):
    db = MagicMock()
    db.commit = AsyncMock()
    db.execute = (
        AsyncMock(side_effect=execute_side_effects)
        if execute_side_effects is not None
        else AsyncMock()
    )
    return db


def _sample_event(event_id="evt_313"):
    now = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
    return Event(
        id=event_id,
        name="Phố Cổ Hội An, 3N2Đ; Team",
        description="Lịch trình khám phá Hội An & Cẩm Thanh",
        scope=EventScope.VACATION,
        destination="Hội An, Quảng Nam",
        start_date=now,
        end_date=now + timedelta(days=2),
        created_by="usr_host",
        created_at=now,
    )


def _sample_plan(plan_id="pln_313", event_id="evt_313", version_number=2):
    return Plan(
        id=plan_id,
        event_id=event_id,
        version_number=version_number,
        title="Lịch trình chính thức",
        status=PlanStatus.FINALIZED,
        is_active=True,
        created_at=datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc),
    )


def _sample_stops(plan_id="pln_313"):
    return [
        PlanStop(
            id="stop_2",
            plan_id=plan_id,
            day_number=2,
            stop_date=None,  # Derived from event.start_date + 1 day
            time_slot=TimeSlot.AFTERNOON,
            order_index=2,
            place_name="Rừng Dừa Bảy Mẫu; Cẩm Thanh",
            place_ref_id="ChIJ_camthanh_002",
            address="Trần Nhân Tông, Hội An",
            lat=15.8753,
            lng=108.3679,
            category=StopCategory.ENTERTAINMENT,
            duration_minutes=90,
            estimated_cost=Decimal("450000"),
            transit_cost=Decimal("85000"),
            transport_mode=TransportMode.TAXI_GRAB,
            transit_distance_km=5.2,
            transit_duration_minutes=15,
            stop_status=StopStatus.ADAPTED_ON_TRIP,
            change_reason="Chuyển sang chiều để tránh mưa sáng",
        ),
        PlanStop(
            id="stop_1",
            plan_id=plan_id,
            day_number=1,
            stop_date=date(2026, 12, 20),
            time_slot=TimeSlot.MORNING,
            order_index=1,
            place_name="Cao Lầu Không Gian Xanh",
            place_ref_id="ChIJ_caolau_001",
            address="687 Hai Bà Trưng, Hội An",
            lat=15.8792,
            lng=108.3294,
            category=StopCategory.RESTAURANT,
            start_time=datetime(2026, 12, 20, 11, 30, tzinfo=timezone(timedelta(hours=7))),
            end_time=datetime(2026, 12, 20, 12, 45, tzinfo=timezone(timedelta(hours=7))),
            estimated_cost=Decimal("240000"),
            recommended_dishes=[{"dish_name": "Cao lầu"}, {"dish_name": "Hoành thánh"}],
            stop_status=StopStatus.FINALIZED_LOCKED,
        ),
        PlanStop(
            id="stop_skipped",
            plan_id=plan_id,
            day_number=1,
            order_index=2,
            place_name="Điểm bị bỏ qua",
            stop_status=StopStatus.SKIPPED_ON_TRIP,
        ),
        PlanStop(
            id="stop_rejected",
            plan_id=plan_id,
            day_number=1,
            order_index=3,
            place_name="Điểm bị loại khi vote",
            stop_status=StopStatus.REJECTED_IN_VOTE,
        ),
    ]


# =====================================================================
# 1. RFC 5545 Escaping, Folding & Window Resolution Tests
# =====================================================================


def test_escape_and_utf8_safe_line_folding():
    """Verify RFC 5545 text escaping and UTF-8 octet-safe <=75 byte line folding."""
    raw = "A\\B; C, D\r\nLine 2\nLine 3"
    assert _escape_ics_text(raw) == "A\\\\B\\; C\\, D\\nLine 2\\nLine 3"

    long_vi = "DESCRIPTION:" + ("Khám phá Phố Cổ Hội An và ẩm thực miền Trung " * 4)
    folded = _fold_ics_line(long_vi, limit=75)
    assert "\r\n " in folded
    physical_lines = folded.split("\r\n")
    for line in physical_lines:
        assert len(line.encode("utf-8")) <= 75
    unfolded = physical_lines[0] + "".join(p[1:] for p in physical_lines[1:])
    assert unfolded == long_vi


def test_resolve_stop_window_explicit_timezone_and_slot_fallbacks():
    """Verify UTC normalization for offset-aware start_time and time_slot fallback."""
    event = _sample_event()
    stops = _sample_stops()

    # Stop 1 has UTC+7 explicit timestamps -> 11:30+07:00 == 04:30 UTC
    s1_start, s1_end = _resolve_stop_window(stops[1], event)
    assert s1_start == datetime(2026, 12, 20, 4, 30, tzinfo=timezone.utc)
    assert s1_end == datetime(2026, 12, 20, 5, 45, tzinfo=timezone.utc)

    # Stop 2 has day_number=2, no start_time, AFTERNOON slot (14:00) + 90m duration
    s2_start, s2_end = _resolve_stop_window(stops[0], event)
    assert s2_start == datetime(2026, 12, 21, 14, 0, tzinfo=timezone.utc)
    assert s2_end == datetime(2026, 12, 21, 15, 30, tzinfo=timezone.utc)

    # Start time without end_time falls back to duration_minutes or default 60m
    only_start = PlanStop(
        id="s_only_start",
        plan_id="pln_313",
        day_number=1,
        order_index=1,
        place_name="Check-in",
        start_time=datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc),
        duration_minutes=None,
    )
    os_start, os_end = _resolve_stop_window(only_start, event)
    assert os_end - os_start == timedelta(minutes=60)


# =====================================================================
# 2. VCALENDAR Generation Tests
# =====================================================================


def test_build_ics_content_filters_sorts_and_formats_rfc5545():
    """Verify CRLF output, stop filtering, ordering, GEO, URL, dishes, and line length limits."""
    event = _sample_event()
    plan = _sample_plan()
    stops = _sample_stops()
    fixed_now = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)

    ics = CalendarService.build_ics_content(event=event, plan=plan, stops=stops, now=fixed_now)
    assert "\r\n" in ics
    unfolded = ics.replace("\r\n ", "")

    assert unfolded.startswith("BEGIN:VCALENDAR\r\n")
    assert unfolded.endswith("END:VCALENDAR\r\n")
    assert "VERSION:2.0\r\n" in unfolded
    assert "DTSTAMP:20261214T100000Z\r\n" in unfolded
    assert "X-WR-CALNAME:Phố Cổ Hội An\\, 3N2Đ\\; Team\r\n" in unfolded

    # Excluded statuses must not appear
    assert "Điểm bị bỏ qua" not in unfolded
    assert "Điểm bị loại khi vote" not in unfolded
    assert unfolded.count("BEGIN:VEVENT") == 2

    # Chronological order: Day 1 (stop_1) before Day 2 (stop_2)
    assert unfolded.index("SUMMARY:[Ngày 1] Cao Lầu Không Gian Xanh") < unfolded.index(
        "SUMMARY:[Ngày 2] Rừng Dừa Bảy Mẫu\\; Cẩm Thanh"
    )
    assert "DTSTART:20261220T043000Z\r\n" in unfolded
    assert "GEO:15.879200;108.329400\r\n" in unfolded
    assert "Món gợi ý: Cao lầu\\, Hoành thánh" in unfolded
    assert "Đã đổi lịch: Chuyển sang chiều để tránh mưa sáng" in unfolded
    assert "Chi phí dự kiến: 535\\,000 VNĐ" in unfolded

    # Every physical line must strictly obey RFC 5545 <= 75 UTF-8 octets
    for physical_line in ics.split("\r\n"):
        if physical_line:
            assert len(physical_line.encode("utf-8")) <= 75


def test_build_ics_content_empty_stops_creates_fallback_trip_event():
    """When plan has no valid stops, emit one VEVENT spanning the trip dates."""
    event = _sample_event()
    event.end_date = event.start_date  # edge case: same timestamp -> +2h fallback
    plan = _sample_plan()

    ics = CalendarService.build_ics_content(event=event, plan=plan, stops=[])
    unfolded = ics.replace("\r\n ", "")
    assert unfolded.count("BEGIN:VEVENT") == 1
    assert f"UID:tripmate-event-{event.id}-v2@tripmate.ai\r\n" in unfolded
    assert "DTSTART:20261220T080000Z\r\n" in unfolded
    assert "DTEND:20261220T100000Z\r\n" in unfolded


# =====================================================================
# 3. CalendarService DB Orchestrator & API Router Tests
# =====================================================================


@pytest.mark.asyncio
async def test_service_generate_event_calendar_success_and_missing_event():
    """Verify DB load, ASCII filename slug, and 404 when event is absent."""
    db_missing = _make_mock_db([_make_scalar_result(None)])
    with pytest.raises(HTTPException) as exc_404:
        await CalendarService.generate_event_calendar(db=db_missing, event_id="missing")
    assert exc_404.value.status_code == 404

    event = _sample_event()
    plan = _sample_plan()
    stops = _sample_stops()
    db_ok = _make_mock_db(
        [
            _make_scalar_result(event),
            _make_scalars_all_result([plan]),
            _make_scalars_all_result(stops),
        ]
    )

    ics_bytes, filename = await CalendarService.generate_event_calendar(
        db=db_ok, event_id="evt_313"
    )
    assert filename == "TripMate-Pho-Co-Hoi-An-3N2D-Team-v2.ics"
    decoded = ics_bytes.decode("utf-8")
    assert "BEGIN:VCALENDAR\r\n" in decoded
    assert "Cao Lầu Không Gian Xanh" in decoded.replace("\r\n ", "")


@pytest.mark.asyncio
async def test_api_export_calendar_returns_ics_and_enforces_membership():
    """Verify GET /events/{id}/export/calendar returns text/calendar and 403 for non-members."""
    member = EventMember(
        id="mem_1", event_id="evt_313", user_id="usr_member", role=EventRole.MEMBER
    )
    mock_db = _make_mock_db()
    sample_ics = b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"

    try:
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_event_membership] = lambda: member

        with patch.object(
            CalendarService,
            "generate_event_calendar",
            new=AsyncMock(return_value=(sample_ics, "TripMate-HoiAn-v2.ics")),
        ) as svc_mock:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.get(
                    "/api/v1/events/evt_313/export/calendar",
                    params={"plan_id": "pln_313"},
                )
                assert resp.status_code == 200
                assert resp.headers["content-type"].startswith("text/calendar")
                assert 'filename="TripMate-HoiAn-v2.ics"' in resp.headers["content-disposition"]
                assert resp.content == sample_ics
                svc_mock.assert_awaited_once_with(
                    db=mock_db, event_id="evt_313", plan_id="pln_313"
                )

        # Non-member check using real get_event_membership returning None -> 403 Forbidden
        app.dependency_overrides.pop(get_event_membership, None)
        app.dependency_overrides[get_current_user_id] = lambda: "usr_stranger"
        db_non_member = _make_mock_db([_make_scalar_result(None)])
        app.dependency_overrides[get_db] = lambda: db_non_member
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            forbidden = await client.get("/api/v1/events/evt_313/export/calendar")
            assert forbidden.status_code == 403
    finally:
        app.dependency_overrides.clear()
