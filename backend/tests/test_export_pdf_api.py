"""Unit and API integration tests for TASK-312 (PDF Export Service - WeasyPrint)."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import sys
import types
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
from app.services.export_service import (
    ExportService,
    _build_google_maps_route_url,
    _build_google_maps_stop_url,
    _build_inline_route_svg,
    _render_pdf_with_weasyprint_sync,
    _slugify_filename,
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


def _make_rows_all_result(rows):
    result = MagicMock()
    result.all.return_value = rows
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


def _sample_event(event_id="evt_312"):
    now = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
    return Event(
        id=event_id,
        name="Phố Cổ Hội An · 3N2Đ",
        description="Du lịch văn hóa & ẩm thực",
        scope=EventScope.VACATION,
        destination="Hội An",
        start_date=now,
        end_date=now + timedelta(days=2),
        total_budget=Decimal("5000000"),
        created_by="usr_host",
        created_at=now,
    )


def _sample_plan(
    plan_id="pln_v2",
    event_id="evt_312",
    version_number=2,
    status_val=PlanStatus.FINALIZED,
    is_active=True,
):
    now = datetime(2026, 12, 20, 8, 0, tzinfo=timezone.utc)
    return Plan(
        id=plan_id,
        event_id=event_id,
        version_number=version_number,
        title="Kế hoạch Hội An chính thức",
        status=status_val,
        is_active=is_active,
        total_budget=Decimal("4500000"),
        macro_roadmap=[
            {"day": 1, "theme": "Phố cổ & Đèn lồng"},
            {"day": 2, "theme": "Biển An Bàng & Cẩm Thanh"},
        ],
        created_at=now,
    )


def _sample_stops(plan_id="pln_v2"):
    return [
        PlanStop(
            id="stop_2",
            plan_id=plan_id,
            day_number=1,
            stop_date=date(2026, 12, 20),
            time_slot=TimeSlot.AFTERNOON,
            order_index=2,
            place_name="Chùa Cầu Hội An",
            place_ref_id="ChIJ_chua_cau",
            address="Nguyễn Thị Minh Khai, Hội An",
            lat=15.877,
            lng=108.326,
            category=StopCategory.ATTRACTION,
            start_time=datetime(2026, 12, 20, 14, 0, tzinfo=timezone.utc),
            end_time=datetime(2026, 12, 20, 15, 30, tzinfo=timezone.utc),
            estimated_cost=Decimal("120000"),
            transport_mode=TransportMode.WALKING,
            transit_duration_minutes=10,
            transit_distance_km=0.7,
            transit_cost=Decimal("0"),
            stop_status=StopStatus.FINALIZED_LOCKED,
        ),
        PlanStop(
            id="stop_1",
            plan_id=plan_id,
            day_number=1,
            stop_date=date(2026, 12, 20),
            time_slot=TimeSlot.MORNING,
            order_index=1,
            place_name="Quán Cao Lầu <script>alert(1)</script>",
            place_ref_id="user_custom_1",
            address="Trần Phú, Hội An",
            lat=15.879,
            lng=108.331,
            category=StopCategory.RESTAURANT,
            estimated_cost=Decimal("180000"),
            transit_cost=Decimal("40000"),
            transport_mode=TransportMode.TAXI_GRAB,
            recommended_dishes=[{"dish_name": "Cao lầu Hội An"}, {"dish_name": "Bánh vạc"}],
            stop_status=StopStatus.ADAPTED_ON_TRIP,
            change_reason="Chuyển vào quán có mái che vì trời mưa",
        ),
        PlanStop(
            id="stop_skipped",
            plan_id=plan_id,
            day_number=1,
            order_index=3,
            place_name="Điểm bị bỏ qua",
            estimated_cost=Decimal("999999"),
            stop_status=StopStatus.SKIPPED_ON_TRIP,
        ),
        PlanStop(
            id="stop_rejected",
            plan_id=plan_id,
            day_number=2,
            order_index=1,
            place_name="Điểm bị loại khi vote",
            estimated_cost=Decimal("888888"),
            stop_status=StopStatus.REJECTED_IN_VOTE,
        ),
    ]


# =====================================================================
# 1. Pure Helper & Map URL / SVG Builder Tests
# =====================================================================


def test_slugify_and_maps_helpers():
    """Verify ASCII filename slugification and Google Maps URL / SVG map builders."""
    assert _slugify_filename("Phố Cổ Hội An · 3N2Đ") == "Pho-Co-Hoi-An-3N2D"
    assert _slugify_filename("   ---   ") == "itinerary"

    stops = _sample_stops()
    stop_real = stops[0]
    stop_custom = stops[1]

    url_real = _build_google_maps_stop_url(stop_real)
    assert url_real is not None
    assert "query=15.877000,108.326000" in url_real
    assert "query_place_id=ChIJ_chua_cau" in url_real

    # Custom user_* place_ref_id must not leak as query_place_id
    url_custom = _build_google_maps_stop_url(stop_custom)
    assert url_custom is not None
    assert "query_place_id" not in url_custom

    route_url = _build_google_maps_route_url([stop_custom, stop_real])
    assert route_url is not None
    assert "google.com/maps/dir/" in route_url

    svg = _build_inline_route_svg([stop_custom, stop_real])
    assert "<svg" in svg
    assert "<polyline" in svg
    assert "<circle" in svg

    no_geo_svg = _build_inline_route_svg([stops[2]])
    assert "Chưa có tọa độ GPS" in no_geo_svg


# =====================================================================
# 2. HTML Template Builder & Cost / XSS / Ordering Tests
# =====================================================================


def test_build_itinerary_html_filters_stops_sums_budget_and_escapes_html():
    """Verify timeline order, excluded stop filtering, totals, map SVG, and XSS escaping."""
    event = _sample_event()
    plan = _sample_plan()
    stops = _sample_stops()

    html_doc = ExportService.build_itinerary_html(
        event=event,
        plan=plan,
        stops=stops,
        member_names=["Dương", "<b>Huy</b>"],
    )

    assert "Phố Cổ Hội An · 3N2Đ" in html_doc
    assert "Phố cổ &amp; Đèn lồng" in html_doc
    assert "Điểm bị bỏ qua" not in html_doc
    assert "Điểm bị loại khi vote" not in html_doc

    # Order: order_index=1 (Quán Cao Lầu) must appear before order_index=2 (Chùa Cầu)
    assert html_doc.index("Quán Cao Lầu") < html_doc.index("Chùa Cầu Hội An")
    assert "Đã đổi lịch" in html_doc
    assert "Cao lầu Hội An, Bánh vạc" in html_doc

    # Cost totals (only active stops): 180k + 120k = 300,000 activity; 40k transit; 340,000 total
    assert "300,000 VNĐ" in html_doc
    assert "40,000 VNĐ" in html_doc
    assert "340,000 VNĐ" in html_doc
    assert "4,500,000 VNĐ" in html_doc

    # HTML / XSS escaping
    assert "<script>alert(1)</script>" not in html_doc
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_doc
    assert "&lt;b&gt;Huy&lt;/b&gt;" in html_doc


# =====================================================================
# 3. ExportService DB Selection & WeasyPrint Renderer Tests
# =====================================================================


@pytest.mark.asyncio
async def test_select_plan_for_export_explicit_and_priority_order():
    """Verify explicit plan_id lookup, status priority fallback, and 404 errors."""
    v1_voting = _sample_plan(plan_id="pln_v1", version_number=1, status_val=PlanStatus.VOTING)
    v2_final = _sample_plan(plan_id="pln_v2", version_number=2, status_val=PlanStatus.FINALIZED)
    v3_ongoing = _sample_plan(plan_id="pln_v3", version_number=3, status_val=PlanStatus.ONGOING)

    db_explicit = _make_mock_db([_make_scalar_result(v1_voting)])
    selected_explicit = await ExportService._select_plan_for_export(
        db=db_explicit, event_id="evt_312", plan_id="pln_v1"
    )
    assert selected_explicit.id == "pln_v1"

    db_missing_explicit = _make_mock_db([_make_scalar_result(None)])
    with pytest.raises(HTTPException) as exc_404:
        await ExportService._select_plan_for_export(
            db=db_missing_explicit, event_id="evt_312", plan_id="missing"
        )
    assert exc_404.value.status_code == 404

    db_priority_v2 = _make_mock_db([_make_scalars_all_result([v1_voting, v2_final])])
    selected_v2 = await ExportService._select_plan_for_export(db=db_priority_v2, event_id="evt_312")
    assert selected_v2.id == "pln_v2"

    # Once v2 is frozen (is_active=False) and adapted v3 ONGOING is active, PDF export must use v3
    v2_frozen = _sample_plan(
        plan_id="pln_v2", version_number=2, status_val=PlanStatus.FINALIZED, is_active=False
    )
    db_priority_v3 = _make_mock_db([_make_scalars_all_result([v1_voting, v2_frozen, v3_ongoing])])
    selected_v3 = await ExportService._select_plan_for_export(db=db_priority_v3, event_id="evt_312")
    assert selected_v3.id == "pln_v3"

    db_empty = _make_mock_db([_make_scalars_all_result([])])
    with pytest.raises(HTTPException) as exc_no_plan:
        await ExportService._select_plan_for_export(db=db_empty, event_id="evt_312")
    assert exc_no_plan.value.status_code == 404


def test_render_pdf_with_weasyprint_sync_handles_success_and_missing_engine():
    """Verify lazy WeasyPrint rendering returns PDF bytes and raises 503 when unavailable."""
    fake_weasy = types.ModuleType("weasyprint")

    class FakeHTML:
        def __init__(self, string: str):
            self.string = string

        def write_pdf(self) -> bytes:
            return b"%PDF-1.7\n%fake-pdf"

    fake_weasy.HTML = FakeHTML

    with patch.dict(sys.modules, {"weasyprint": fake_weasy}):
        pdf_bytes = _render_pdf_with_weasyprint_sync("<html><body>Hello</body></html>")
        assert pdf_bytes.startswith(b"%PDF-")

    with patch.dict(sys.modules, {"weasyprint": None}):
        with pytest.raises(HTTPException) as exc_503:
            _render_pdf_with_weasyprint_sync("<html></html>")
        assert exc_503.value.status_code == 503


@pytest.mark.asyncio
async def test_service_generate_event_pdf_end_to_end_and_missing_event():
    """Verify ExportService.generate_event_pdf orchestrates DB reads and produces filename."""
    db_missing = _make_mock_db([_make_scalar_result(None)])
    with pytest.raises(HTTPException) as exc_evt:
        await ExportService.generate_event_pdf(db=db_missing, event_id="missing")
    assert exc_evt.value.status_code == 404

    event = _sample_event()
    plan = _sample_plan()
    stops = _sample_stops()
    db_ok = _make_mock_db(
        [
            _make_scalar_result(event),
            _make_scalars_all_result([plan]),
            _make_scalars_all_result(stops),
            _make_rows_all_result([("Dương", "duong@example.com")]),
        ]
    )

    with patch(
        "app.services.export_service._render_pdf_with_weasyprint_sync",
        return_value=b"%PDF-1.4\nTripMate",
    ) as render_mock:
        pdf_bytes, filename = await ExportService.generate_event_pdf(db=db_ok, event_id="evt_312")

    assert pdf_bytes == b"%PDF-1.4\nTripMate"
    assert filename == "TripMate-Pho-Co-Hoi-An-3N2D-v2.pdf"
    render_mock.assert_called_once()
    rendered_html = render_mock.call_args.args[0]
    assert "Dương" in rendered_html


# =====================================================================
# 4. API Router Integration Tests (GET /api/v1/events/{id}/export/pdf)
# =====================================================================


@pytest.mark.asyncio
async def test_api_export_pdf_returns_binary_stream_and_enforces_membership():
    """Verify GET /events/{id}/export/pdf returns application/pdf and 403 for non-members."""
    viewer_member = EventMember(
        id="mem_1", event_id="evt_312", user_id="usr_viewer", role=EventRole.VIEWER
    )
    mock_db = _make_mock_db()

    try:
        app.dependency_overrides[get_db] = lambda: mock_db
        app.dependency_overrides[get_event_membership] = lambda: viewer_member

        with patch.object(
            ExportService,
            "generate_event_pdf",
            new=AsyncMock(return_value=(b"%PDF-1.4\nmock-content", "TripMate-HoiAn-v2.pdf")),
        ) as svc_mock:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                resp = await client.get(
                    "/api/v1/events/evt_312/export/pdf",
                    params={"plan_id": "pln_v2"},
                )
                assert resp.status_code == 200
                assert resp.headers["content-type"] == "application/pdf"
                assert 'filename="TripMate-HoiAn-v2.pdf"' in resp.headers["content-disposition"]
                assert resp.content == b"%PDF-1.4\nmock-content"
                svc_mock.assert_awaited_once_with(
                    db=mock_db, event_id="evt_312", plan_id="pln_v2"
                )

        # Non-member check using real get_event_membership returning None -> 403 Forbidden
        app.dependency_overrides.pop(get_event_membership, None)
        app.dependency_overrides[get_current_user_id] = lambda: "usr_stranger"
        db_non_member = _make_mock_db([_make_scalar_result(None)])
        app.dependency_overrides[get_db] = lambda: db_non_member
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            forbidden = await client.get("/api/v1/events/evt_312/export/pdf")
            assert forbidden.status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_fpdf2_fallback_generates_real_vietnamese_pdf_bytes():
    """When WeasyPrint is unavailable, generate_event_pdf falls back to real fpdf2 A4 PDF."""
    event = _sample_event()
    plan = _sample_plan()
    stops = _sample_stops()
    db_ok = _make_mock_db(
        [
            _make_scalar_result(event),
            _make_scalars_all_result([plan]),
            _make_scalars_all_result(stops),
            _make_rows_all_result([("Phạm Đình Ánh Dương", "duong@example.com")]),
        ]
    )

    with patch.dict(sys.modules, {"weasyprint": None}):
        pdf_bytes, filename = await ExportService.generate_event_pdf(db=db_ok, event_id="evt_312")

    assert filename == "TripMate-Pho-Co-Hoi-An-3N2D-v2.pdf"
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 5000


@pytest.mark.asyncio
async def test_get_export_pdf_require_stops_returns_404_when_plan_empty():
    """With require_stops=true, an empty DB plan returns 404 so FE can send UI snapshot."""
    event = _sample_event()
    plan = _sample_plan()
    db_empty_stops = _make_mock_db(
        [
            _make_scalar_result(event),
            _make_scalars_all_result([plan]),
            _make_scalars_all_result([]),
        ]
    )
    with pytest.raises(HTTPException) as exc_404:
        await ExportService.generate_event_pdf(
            db=db_empty_stops, event_id="evt_312", require_stops=True
        )
    assert exc_404.value.status_code == 404


@pytest.mark.asyncio
async def test_api_export_pdf_from_snapshot_endpoint_and_rbac():
    """Verify POST /events/{id}/export/pdf renders real PDF from UI snapshot and enforces 403."""
    viewer_member = EventMember(
        id="mem_1", event_id="evt_312", user_id="usr_viewer", role=EventRole.MEMBER
    )
    event = _sample_event()
    db_ok = _make_mock_db(
        [
            _make_scalar_result(event),
            _make_rows_all_result([("Anh Dương", "duong@example.com")]),
        ]
    )

    try:
        app.dependency_overrides[get_db] = lambda: db_ok
        app.dependency_overrides[get_event_membership] = lambda: viewer_member

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            resp = await client.post(
                "/api/v1/events/evt_312/export/pdf",
                json={
                    "title": "Phố Cổ Hội An · 3 ngày 2 đêm",
                    "destination": "Hội An",
                    "duration": "3 ngày 2 đêm",
                    "version_label": "Bản 2 · Đã khóa",
                    "target_budget": "~4.500.000đ / người",
                    "member_names": ["Anh Dương", "Minh Đức"],
                    "day_themes": [{"day": 1, "theme": "Phố cổ & Đèn lồng"}],
                    "stops": [
                        {
                            "day_number": 1,
                            "order_index": 1,
                            "time_range": "08:30 - 10:00",
                            "place_name": "Bánh Mì Phượng",
                            "address": "2B Phan Chu Trinh, Hội An",
                            "category": "ẨM THỰC",
                            "cost_text": "80.000đ",
                            "lat": 15.8781,
                            "lng": 108.3324,
                            "dishes": ["Bánh mì thập cẩm không cay"],
                        },
                        {
                            "day_number": 1,
                            "order_index": 2,
                            "time_range": "10:15 - 12:00",
                            "place_name": "Chùa Cầu Hội An",
                            "address": "Nguyễn Thị Minh Khai, Hội An",
                            "category": "THAM QUAN",
                            "cost_text": "120.000đ",
                            "transit_mode": "Đi bộ",
                            "transit_distance_km": 0.7,
                            "transit_duration_minutes": 9,
                            "lat": 15.8770,
                            "lng": 108.3260,
                        },
                        {
                            "day_number": 1,
                            "order_index": 3,
                            "place_name": "Điểm đã bỏ qua",
                            "status": "SKIPPED_ON_TRIP",
                            "cost_text": "500.000đ",
                        },
                    ],
                },
            )
            assert resp.status_code == 200
            assert resp.headers["content-type"] == "application/pdf"
            assert resp.content.startswith(b"%PDF-")
            assert len(resp.content) > 5000

        # Stranger must get 403
        app.dependency_overrides.pop(get_event_membership, None)
        app.dependency_overrides[get_current_user_id] = lambda: "usr_stranger"
        app.dependency_overrides[get_db] = lambda: _make_mock_db([_make_scalar_result(None)])
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            forbidden = await client.post(
                "/api/v1/events/evt_312/export/pdf",
                json={"title": "Test", "stops": []},
            )
            assert forbidden.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_pdf_export_converts_utc_timestamps_to_vietnam_local_and_derives_dates_from_stops():
    """UTC TIMESTAMPTZ values from Postgres must render in Asia/Ho_Chi_Minh (+07:00), and blank event dates fall back to stop_date."""
    from app.services.export_service import _build_export_data_from_db

    event = Event(
        id="evt_tz",
        name="Đà Lạt 2N1Đ",
        scope=EventScope.VACATION,
        destination="Đà Lạt",
        start_date=None,
        end_date=None,
        total_budget=Decimal("6000000"),
    )
    plan = _sample_plan(plan_id="pln_tz", event_id="evt_tz")
    stops = [
        PlanStop(
            id="s_morning",
            plan_id="pln_tz",
            day_number=1,
            stop_date=date(2026, 12, 26),
            time_slot=TimeSlot.MORNING,
            order_index=1,
            place_name="Hồ Xuân Hương",
            category=StopCategory.ATTRACTION,
            # Stored in Postgres TIMESTAMPTZ as UTC: 00:30Z - 02:15Z == 07:30 - 09:15 (+07:00)
            start_time=datetime(2026, 12, 26, 0, 30, tzinfo=timezone.utc),
            end_time=datetime(2026, 12, 26, 2, 15, tzinfo=timezone.utc),
            stop_status=StopStatus.SELECTED_AFTER_VOTE,
        ),
        PlanStop(
            id="s_dawn",
            plan_id="pln_tz",
            day_number=2,
            stop_date=date(2026, 12, 27),
            time_slot=TimeSlot.MORNING,
            order_index=1,
            place_name="Đồi chè Cầu Đất",
            category=StopCategory.ATTRACTION,
            # 22:45Z on Dec 26 == 05:45 (+07:00) on Dec 27!
            start_time=datetime(2026, 12, 26, 22, 45, tzinfo=timezone.utc),
            end_time=datetime(2026, 12, 27, 1, 0, tzinfo=timezone.utc),
            stop_status=StopStatus.SELECTED_AFTER_VOTE,
        ),
    ]

    export_data = _build_export_data_from_db(event, plan, stops, member_names=["Host"])
    assert export_data.date_range_label == "26/12/2026 – 27/12/2026"
    assert export_data.stops[0].time_range == "07:30 - 09:15"
    assert export_data.stops[1].time_range == "05:45 - 08:00"

    html_doc = ExportService.build_itinerary_html(event, plan, stops, member_names=["Host"])
    assert "07:30 - 09:15" in html_doc
    assert "05:45 - 08:00" in html_doc
    assert "00:30 - 02:15" not in html_doc
    assert "22:45 - 01:00" not in html_doc
    assert "26/12/2026 – 27/12/2026" in html_doc


def test_pdf_map_excludes_intercity_flight_outlier_and_separates_nearby_pins():
    """Verify long-distance origin flight stops don't squash destination pins on PDF/SVG map or Google Maps route."""
    from app.services.export_service import (
        _build_export_data_from_db,
        _partition_map_stops,
        _project_and_spread_points,
        _render_pdf_with_fpdf_sync,
    )

    event = Event(
        id="evt_pq",
        name="Chuyến đi Phú Quốc",
        scope=EventScope.VACATION,
        destination="Phú Quốc",
        start_date=datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc),
        end_date=datetime(2027, 1, 5, 0, 0, tzinfo=timezone.utc),
    )
    plan = _sample_plan(plan_id="pln_pq", event_id="evt_pq")
    stops = [
        PlanStop(
            id="s_flight",
            plan_id="pln_pq",
            day_number=1,
            order_index=1,
            place_name="Hà Nội → Phú Quốc",
            category=StopCategory.TRANSPORT,
            lat=21.2187,
            lng=105.8042,
            stop_status=StopStatus.FINALIZED_LOCKED,
        ),
        PlanStop(
            id="s_hotel",
            plan_id="pln_pq",
            day_number=1,
            order_index=2,
            place_name="Vinpearl Wonderworld Phu Quoc",
            category=StopCategory.HOTEL,
            lat=10.3350,
            lng=103.8540,
            stop_status=StopStatus.FINALIZED_LOCKED,
        ),
        PlanStop(
            id="s_beach",
            plan_id="pln_pq",
            day_number=1,
            order_index=3,
            place_name="Bãi Dài",
            category=StopCategory.ATTRACTION,
            lat=10.3360,
            lng=103.8545,
            stop_status=StopStatus.FINALIZED_LOCKED,
        ),
        PlanStop(
            id="s_food",
            plan_id="pln_pq",
            day_number=1,
            order_index=4,
            place_name="Nhà hàng Vua Hải Sản",
            category=StopCategory.RESTAURANT,
            lat=10.3352,
            lng=103.8542,
            stop_status=StopStatus.FINALIZED_LOCKED,
        ),
    ]

    local_stops, long_dist = _partition_map_stops(stops)
    assert len(local_stops) == 3
    assert len(long_dist) == 1
    assert long_dist[0].place_name == "Hà Nội → Phú Quốc"

    # Pins within ~100m must be spread apart so none overlap
    pts, _span_km = _project_and_spread_points(
        local_stops, x_min=20.0, x_max=180.0, y_min=20.0, y_max=60.0, min_pin_dist=7.5
    )
    assert len(pts) == 3
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            dist = ((pts[i][0] - pts[j][0]) ** 2 + (pts[i][1] - pts[j][1]) ** 2) ** 0.5
            assert dist >= 6.5

    # Route URL must only connect local Phu Quoc stops (not Hanoi airport!)
    route_url = _build_google_maps_route_url(stops)
    assert route_url is not None
    assert "21.218700" not in route_url
    assert "10.335000,103.854000" in route_url

    # SVG includes transit note and 3 numbered local pins
    svg = _build_inline_route_svg(stops)
    assert "Chặng di chuyển liên vùng" in svg
    assert "Hà Nội → Phú Quốc" in svg

    # fpdf2 PDF renders valid PDF bytes cleanly
    export_data = _build_export_data_from_db(event, plan, stops, member_names=["Host"])
    pdf_bytes = _render_pdf_with_fpdf_sync(export_data)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1500



