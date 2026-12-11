import asyncio
from datetime import datetime
from decimal import Decimal
from html import escape
import logging
import re
from typing import Dict, Iterable, List, Optional, Tuple
import unicodedata
from urllib.parse import quote

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import PlanStatus, StopStatus
from app.models.event import Event, EventMember
from app.models.plan import Plan
from app.models.stop import PlanStop
from app.models.user import User

logger = logging.getLogger(__name__)

_EXCLUDED_STOP_STATUSES = {StopStatus.REJECTED_IN_VOTE, StopStatus.SKIPPED_ON_TRIP}

_PDF_CSS = """
@page { size: A4; margin: 12mm 12mm; }
body { font-family: 'DejaVu Sans', Arial, sans-serif; color: #111827; font-size: 10.5px; line-height: 1.4; }
.header { border-bottom: 2px solid #2563eb; padding-bottom: 8px; margin-bottom: 10px; }
.brand { color: #2563eb; font-size: 10.5px; font-weight: bold; letter-spacing: 0.5px; text-transform: uppercase; }
h1 { margin: 3px 0 5px; font-size: 19px; color: #0f172a; }
.meta { color: #475569; font-size: 10px; margin: 2px 0; }
.summary-grid { width: 100%; border-collapse: collapse; margin: 8px 0 12px; page-break-inside: avoid; }
.summary-grid td { width: 25%; padding: 7px 9px; border: 1px solid #e2e8f0; background: #f8fafc; vertical-align: top; }
.label { font-size: 9px; color: #64748b; text-transform: uppercase; display: block; margin-bottom: 2px; }
.value { font-size: 11.5px; font-weight: bold; color: #0f172a; }
.section-title { font-size: 13px; font-weight: bold; color: #1e3a8a; margin: 12px 0 6px; border-left: 4px solid #2563eb; padding-left: 8px; page-break-after: avoid; }
.map-box { border: 1px solid #cbd5e1; border-radius: 8px; padding: 9px; background: #f8fafc; margin-bottom: 10px; page-break-inside: avoid; }
.map-legend { margin-top: 7px; font-size: 9.5px; color: #334155; line-height: 1.5; }
.map-legend-item { display: inline-block; margin-right: 12px; }
.map-pin-badge { display: inline-block; width: 14px; height: 14px; line-height: 14px; text-align: center; border-radius: 50%; background: #2563eb; color: #ffffff; font-size: 8.5px; font-weight: bold; margin-right: 3px; }
.day-header { background: #eff6ff; color: #1e40af; padding: 5px 10px; font-weight: bold; border-radius: 6px; margin: 10px 0 5px; page-break-after: avoid; }
table.stops { width: 100%; border-collapse: collapse; margin-bottom: 8px; }
table.stops th { background: #f1f5f9; color: #334155; text-align: left; padding: 5px 7px; font-size: 9.5px; border-bottom: 1px solid #cbd5e1; }
table.stops tr { page-break-inside: avoid; }
table.stops td { padding: 6px 7px; border-bottom: 1px solid #e2e8f0; vertical-align: top; }
.badge { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 8.5px; font-weight: bold; background: #e0f2fe; color: #0369a1; }
.badge-adapted { background: #fef3c7; color: #92400e; }
.muted { color: #64748b; font-size: 9px; }
a { color: #2563eb; text-decoration: none; }
.footer { margin-top: 10px; padding-top: 6px; border-top: 1px solid #e2e8f0; font-size: 9px; color: #64748b; text-align: center; }
"""

def _slugify_filename(name: str, fallback: str = "itinerary") -> str:
    normalized = unicodedata.normalize("NFKD", name or "")
    ascii_text = normalized.replace("đ", "d").replace("Đ", "D").encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Za-z0-9]+", "-", ascii_text).strip("-")
    return (slug[:60] or fallback).strip("-")

def _fmt_date(dt: Optional[datetime]) -> str:
    if dt is None:
        return "Chưa xác định"
    return dt.strftime("%d/%m/%Y")

def _fmt_time_range(stop: PlanStop) -> str:
    if stop.start_time and stop.end_time:
        return f"{stop.start_time.strftime('%H:%M')} - {stop.end_time.strftime('%H:%M')}"
    if stop.start_time:
        return stop.start_time.strftime('%H:%M')
    if stop.time_slot:
        return stop.time_slot.value
    return "--:--"

def _fmt_vnd(amount: Optional[Decimal | float]) -> str:
    if amount is None:
        return "0 VNĐ"
    return f"{Decimal(str(amount)):,.0f} VNĐ"

def _to_decimal(value: Optional[Decimal | float]) -> Decimal:
    if value is None:
        return Decimal("0")
    return Decimal(str(value))

def _build_google_maps_stop_url(stop: PlanStop) -> Optional[str]:
    if stop.lat is not None and stop.lng is not None:
        base = f"https://www.google.com/maps/search/?api=1&query={stop.lat:.6f},{stop.lng:.6f}"
        if stop.place_ref_id and not stop.place_ref_id.startswith("user_"):
            return f"{base}&query_place_id={quote(stop.place_ref_id)}"
        return base
    if stop.address or stop.place_name:
        query = quote(f"{stop.place_name} {stop.address or ''}".strip())
        return f"https://www.google.com/maps/search/?api=1&query={query}"
    return None

def _build_google_maps_route_url(stops: Iterable[PlanStop]) -> Optional[str]:
    coords = [f"{s.lat:.6f},{s.lng:.6f}" for s in stops if s.lat is not None and s.lng is not None]
    if len(coords) < 2:
        return None
    origin = coords[0]
    destination = coords[-1]
    waypoints = "|".join(coords[1:-1][:8])
    url = f"https://www.google.com/maps/dir/?api=1&origin={origin}&destination={destination}"
    if waypoints:
        url += f"&waypoints={quote(waypoints)}"
    return url

def _build_inline_route_svg(stops: List[PlanStop]) -> str:
    geo_stops = [s for s in stops if s.lat is not None and s.lng is not None]
    if not geo_stops:
        return "<p class='muted'>Chưa có tọa độ GPS cho các điểm dừng để vẽ sơ đồ tuyến đường.</p>"

    width, height, pad = 540, 145, 28
    lats = [float(s.lat) for s in geo_stops]
    lngs = [float(s.lng) for s in geo_stops]
    min_lat, max_lat = min(lats), max(lats)
    min_lng, max_lng = min(lngs), max(lngs)
    lat_span = (max_lat - min_lat) or 0.01
    lng_span = (max_lng - min_lng) or 0.01

    points: List[Tuple[float, float, int, str]] = []
    for idx, stop in enumerate(geo_stops, start=1):
        x = pad + ((float(stop.lng) - min_lng) / lng_span) * (width - 2 * pad)
        # Higher latitude goes toward the top of the SVG canvas
        y = height - pad - ((float(stop.lat) - min_lat) / lat_span) * (height - 2 * pad)
        points.append((x, y, idx, stop.place_name))

    polyline_pts = " ".join(f"{x:.1f},{y:.1f}" for x, y, _, _ in points)
    markers = []
    legend_items = []
    for x, y, idx, name in points:
        markers.append(
            f"<circle cx='{x:.1f}' cy='{y:.1f}' r='10' fill='#2563eb' stroke='#ffffff' stroke-width='2'/>"
            f"<text x='{x:.1f}' y='{y + 3.2:.1f}' font-size='9.5' font-weight='bold' fill='#ffffff' text-anchor='middle'>{idx}</text>"
        )
        legend_items.append(
            f"<span class='map-legend-item'>"
            f"<span class='map-pin-badge'>{idx}</span>{escape(name)}</span>"
        )

    svg_block = (
        f"<svg width='{width}' height='{height}' viewBox='0 0 {width} {height}' "
        "xmlns='http://www.w3.org/2000/svg' "
        "style='width:100%;max-width:100%;height:auto;display:block;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;'>"
        f"<polyline fill='none' stroke='#93c5fd' stroke-width='2.5' stroke-dasharray='5,4' points='{polyline_pts}'/>"
        + "".join(markers)
        + "</svg>"
    )
    return f"{svg_block}<div class='map-legend'>{''.join(legend_items)}</div>"

def _render_pdf_with_weasyprint_sync(html_content: str) -> bytes:
    try:
        import weasyprint 
    except (ImportError, OSError) as exc:
        logger.warning("WeasyPrint unavailable for PDF export: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PDF export engine (WeasyPrint) is not available in this environment.",
        ) from exc

    try:
        return weasyprint.HTML(string=html_content).write_pdf()
    except Exception as exc:
        logger.exception("Failed to render PDF with WeasyPrint: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate PDF itinerary.",
        ) from exc

class ExportService:
    @staticmethod
    async def _select_plan_for_export(
        db: AsyncSession,
        event_id: str,
        plan_id: Optional[str] = None,
    ) -> Plan:
        if plan_id:
            res = await db.execute(
                select(Plan).where(Plan.id == plan_id, Plan.event_id == event_id)
            )
            plan = res.scalar_one_or_none()
            if plan is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Plan not found for this event.",
                )
            return plan

        res = await db.execute(
            select(Plan)
            .where(Plan.event_id == event_id)
            .order_by(Plan.version_number.desc(), Plan.created_at.desc())
        )
        plans = list(res.scalars().all())
        if not plans:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No itinerary plan found to export for this event.",
            )

        priority = {
            PlanStatus.FINALIZED: 0,
            PlanStatus.ONGOING: 1,
            PlanStatus.COMPLETED: 2,
            PlanStatus.CONFIRMED: 3,
            PlanStatus.VOTING: 4,
            PlanStatus.INITIAL: 5,
            PlanStatus.DRAFT: 6,
            PlanStatus.ARCHIVED: 7,
        }
        plans.sort(
            key=lambda p: (priority.get(p.status, 99), not p.is_active, -p.version_number)
        )
        return plans[0]

    @staticmethod
    def build_itinerary_html(
        event: Event,
        plan: Plan,
        stops: List[PlanStop],
        member_names: Optional[List[str]] = None,
    ) -> str:
        active_stops = sorted(
            (s for s in stops if s.stop_status not in _EXCLUDED_STOP_STATUSES),
            key=lambda s: (s.day_number, s.order_index),
        )

        stop_cost_total = sum((_to_decimal(s.estimated_cost) for s in active_stops), Decimal("0"))
        transit_cost_total = sum((_to_decimal(s.transit_cost) for s in active_stops), Decimal("0"))
        estimated_total = stop_cost_total + transit_cost_total
        target_budget = plan.total_budget if plan.total_budget is not None else event.total_budget
        budget_display = _fmt_vnd(target_budget) if target_budget is not None else "Chưa đặt hạn mức"

        theme_by_day: Dict[int, str] = {}
        for item in plan.macro_roadmap or []:
            day_val = item.get("day") or item.get("day_number")
            theme_val = item.get("theme") or item.get("theme_title")
            if day_val is not None and theme_val:
                theme_by_day[int(day_val)] = str(theme_val)

        stops_by_day: Dict[int, List[PlanStop]] = {}
        for stop in active_stops:
            stops_by_day.setdefault(stop.day_number, []).append(stop)

        route_url = _build_google_maps_route_url(active_stops)
        route_link_html = (
            f"<p style='margin:6px 0 0;'><a href='{escape(route_url, quote=True)}'>"
            "Mở toàn bộ lộ trình trên Google Maps &rarr;</a></p>"
            if route_url
            else ""
        )
        svg_map = _build_inline_route_svg(active_stops)

        day_sections: List[str] = []
        if not stops_by_day:
            day_sections.append("<p class='muted'>Chưa có điểm dừng hợp lệ trong kế hoạch này.</p>")
        for day_num in sorted(stops_by_day):
            day_stops = stops_by_day[day_num]
            theme_suffix = (
                f" &mdash; {escape(theme_by_day[day_num])}" if day_num in theme_by_day else ""
            )
            date_suffix = (
                f" ({_fmt_date(day_stops[0].stop_date)})" if day_stops[0].stop_date else ""
            )
            rows: List[str] = []
            for idx, s in enumerate(day_stops, start=1):
                map_url = _build_google_maps_stop_url(s)
                map_link = (
                    f"<br/><a href='{escape(map_url, quote=True)}'>Xem bản đồ</a>"
                    if map_url
                    else ""
                )
                badge = (
                    "<span class='badge badge-adapted'>Đã đổi lịch</span>"
                    if s.stop_status == StopStatus.ADAPTED_ON_TRIP
                    else f"<span class='badge'>{escape(s.category.value if s.category else 'STOP')}</span>"
                )
                transit_parts: List[str] = []
                if s.transport_mode:
                    transit_parts.append(s.transport_mode.value)
                if s.transit_distance_km is not None:
                    transit_parts.append(f"{s.transit_distance_km:.1f} km")
                if s.transit_duration_minutes is not None:
                    transit_parts.append(f"{s.transit_duration_minutes} phút")
                transit_text = " · ".join(transit_parts) if transit_parts else "Tại điểm"

                dish_names = [
                    escape(str(d.get("dish_name", "")))
                    for d in (s.recommended_dishes or [])
                    if isinstance(d, dict) and d.get("dish_name")
                ]
                notes_parts: List[str] = []
                if s.address:
                    notes_parts.append(escape(s.address))
                if dish_names:
                    notes_parts.append("Món gợi ý: " + ", ".join(dish_names[:3]))
                if s.change_reason:
                    notes_parts.append("Lý do đổi: " + escape(s.change_reason))
                elif s.note:
                    notes_parts.append(escape(s.note))
                detail_html = "<br/>".join(notes_parts) if notes_parts else "—"

                stop_total = _to_decimal(s.estimated_cost) + _to_decimal(s.transit_cost)
                rows.append(
                    "<tr>"
                    f"<td><strong>#{idx}</strong><br/><span class='muted'>{escape(_fmt_time_range(s))}</span></td>"
                    f"<td><strong>{escape(s.place_name)}</strong> {badge}{map_link}</td>"
                    f"<td>{detail_html}</td>"
                    f"<td>{escape(transit_text)}</td>"
                    f"<td style='text-align:right;white-space:nowrap;'><strong>{_fmt_vnd(stop_total)}</strong></td>"
                    "</tr>"
                )

            day_sections.append(
                f"<div class='day-header'>Ngày {day_num}{escape(date_suffix)}{theme_suffix}</div>"
                "<table class='stops'>"
                "<thead><tr><th style='width:14%;'>Thời gian</th><th style='width:28%;'>Địa điểm</th>"
                "<th style='width:30%;'>Chi tiết & Ghi chú</th><th style='width:14%;'>Di chuyển</th>"
                "<th style='width:14%;text-align:right;'>Dự kiến</th></tr></thead>"
                f"<tbody>{''.join(rows)}</tbody></table>"
            )

        members_text = ", ".join(escape(m) for m in (member_names or [])) or "Thành viên phòng"
        dest_text = escape(event.destination or event.location or "Chưa cập nhật")
        scope_text = escape(event.scope.value if hasattr(event.scope, "value") else str(event.scope))
        desc_html = f"<p class='meta'>{escape(event.description)}</p>" if event.description else ""

        return (
            "<!DOCTYPE html><html lang='vi'><head><meta charset='utf-8'/>"
            f"<title>{escape(event.name)}</title><style>{_PDF_CSS}</style></head><body>"
            "<div class='header'>"
            "<div class='brand'>TripMate AI · Official Itinerary Export</div>"
            f"<h1>{escape(event.name)}</h1>"
            f"{desc_html}"
            f"<div class='meta'>Điểm đến: <strong>{dest_text}</strong> | "
            f"Hình thức: <strong>{scope_text}</strong> | "
            f"Thời gian: <strong>{_fmt_date(event.start_date)} – {_fmt_date(event.end_date)}</strong><br/>"
            f"Kế hoạch: <strong>{escape(plan.title)} (v{plan.version_number} · {escape(plan.status.value)})</strong> | "
            f"Thành viên: {members_text}</div>"
            "</div>"
            "<table class='summary-grid'><tr>"
            f"<td><span class='label'>Điểm dừng hợp lệ</span><span class='value'>{len(active_stops)} điểm</span></td>"
            f"<td><span class='label'>Chi phí hoạt động</span><span class='value'>{_fmt_vnd(stop_cost_total)}</span></td>"
            f"<td><span class='label'>Chi phí di chuyển</span><span class='value'>{_fmt_vnd(transit_cost_total)}</span></td>"
            f"<td><span class='label'>Tổng dự kiến / Ngân sách</span><span class='value'>{_fmt_vnd(estimated_total)}</span>"
            f"<br/><span class='muted'>Mục tiêu: {escape(budget_display)}</span></td>"
            "</tr></table>"
            "<div class='section-title'>Bản Đồ Sơ Lược & Lộ Trình GPS</div>"
            f"<div class='map-box'>{svg_map}{route_link_html}</div>"
            "<div class='section-title'>Timeline Lịch Trình Chi Tiết</div>"
            f"{''.join(day_sections)}"
            "<div class='footer'>Xuất tự động từ TripMate AI</div>"
            "</body></html>"
        )

    @classmethod
    async def generate_event_pdf(
        cls,
        db: AsyncSession,
        event_id: str,
        plan_id: Optional[str] = None,
    ) -> Tuple[bytes, str]:
        event = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
        if event is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Event room not found.",
            )

        plan = await cls._select_plan_for_export(db=db, event_id=event_id, plan_id=plan_id)

        stops_res = await db.execute(
            select(PlanStop)
            .where(PlanStop.plan_id == plan.id)
            .order_by(PlanStop.day_number.asc(), PlanStop.order_index.asc())
        )
        stops = list(stops_res.scalars().all())

        members_res = await db.execute(
            select(User.full_name, User.email)
            .join(EventMember, EventMember.user_id == User.id)
            .where(EventMember.event_id == event_id)
        )
        member_names = [
            (full_name or email or "Thành viên")
            for full_name, email in members_res.all()
        ]

        html_content = cls.build_itinerary_html(
            event=event,
            plan=plan,
            stops=stops,
            member_names=member_names,
        )
        pdf_bytes = await asyncio.to_thread(_render_pdf_with_weasyprint_sync, html_content)
        filename = f"TripMate-{_slugify_filename(event.name)}-v{plan.version_number}.pdf"
        return pdf_bytes, filename