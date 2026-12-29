import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from html import escape
import logging
import math
import os
from pathlib import Path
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
from app.schemas.export import ExportPdfSnapshotRequest

logger = logging.getLogger(__name__)

_EXCLUDED_STOP_STATUSES = {StopStatus.REJECTED_IN_VOTE, StopStatus.SKIPPED_ON_TRIP}
_EXCLUDED_STOP_STATUS_VALUES = {s.value for s in _EXCLUDED_STOP_STATUSES}
_VN_TIMEZONE = timezone(timedelta(hours=7))


def _to_vn_local(dt: datetime) -> datetime:
    """Convert aware datetime (e.g. Postgres TIMESTAMPTZ in UTC) to Asia/Ho_Chi_Minh (+07:00)."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=_VN_TIMEZONE)
    return dt.astimezone(_VN_TIMEZONE)

# TripMate AI editorial palette
_NAVY = (18, 48, 92)
_NAVY_SOFT = (235, 241, 249)
_NAVY_LIGHT = (147, 182, 224)
_TERRACOTTA = (196, 90, 60)
_CANVAS = (250, 247, 242)
_BORDER = (223, 215, 201)
_INK = (24, 34, 48)
_MUTED = (82, 96, 109)
_WHITE = (255, 255, 255)
_TABLE_HEAD = (243, 238, 229)
_ADAPTED_BG = (254, 243, 199)
_ADAPTED_FG = (146, 64, 14)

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


@dataclass
class _ExportStopRow:
    day_number: int
    order_index: int
    time_range: str
    place_name: str
    address: Optional[str] = None
    category_label: str = "STOP"
    is_adapted: bool = False
    estimated_cost: Decimal = Decimal("0")
    transit_cost: Decimal = Decimal("0")
    transit_text: str = "Tại điểm"
    note: Optional[str] = None
    change_reason: Optional[str] = None
    dishes: List[str] = field(default_factory=list)
    lat: Optional[float] = None
    lng: Optional[float] = None
    place_ref_id: Optional[str] = None
    date_label: Optional[str] = None


@dataclass
class _ItineraryExportData:
    title: str
    description: Optional[str]
    destination: str
    scope: str
    date_range_label: str
    plan_label: str
    member_names: List[str]
    target_budget_label: str
    day_themes: Dict[int, str]
    stops: List[_ExportStopRow]


def _slugify_filename(name: str, fallback: str = "itinerary") -> str:
    normalized = unicodedata.normalize("NFKD", name or "")
    ascii_text = normalized.replace("đ", "d").replace("Đ", "D").encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^A-Za-z0-9]+", "-", ascii_text).strip("-")
    return (slug[:60] or fallback).strip("-")


def _fmt_date(dt: Optional[datetime | date]) -> str:
    if dt is None:
        return "Chưa xác định"
    if isinstance(dt, datetime):
        return _to_vn_local(dt).strftime("%d/%m/%Y")
    return dt.strftime("%d/%m/%Y")


def _resolve_date_range_label(event: Event, active_stops: List[PlanStop]) -> str:
    if event.start_date is not None and event.end_date is not None:
        start_str = _fmt_date(event.start_date)
        end_str = _fmt_date(event.end_date)
        return start_str if start_str == end_str else f"{start_str} – {end_str}"

    stop_dates: List[date] = []
    for s in active_stops:
        if s.stop_date is not None:
            stop_dates.append(s.stop_date)
        elif s.start_time is not None:
            stop_dates.append(_to_vn_local(s.start_time).date())
    if stop_dates:
        start_str = min(stop_dates).strftime("%d/%m/%Y")
        end_str = max(stop_dates).strftime("%d/%m/%Y")
        return start_str if start_str == end_str else f"{start_str} – {end_str}"

    if event.start_date is not None or event.end_date is not None:
        return f"{_fmt_date(event.start_date)} – {_fmt_date(event.end_date)}"
    return "Linh hoạt"


def _fmt_date_str(raw: Optional[str], fallback: str = "Chưa xác định") -> str:
    if not raw or not raw.strip():
        return fallback
    cleaned = raw.strip()
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", cleaned)
    if match:
        return f"{match.group(3)}/{match.group(2)}/{match.group(1)}"
    return cleaned


def _fmt_time_range(stop: PlanStop) -> str:
    if stop.start_time and stop.end_time:
        start_local = _to_vn_local(stop.start_time)
        end_local = _to_vn_local(stop.end_time)
        return f"{start_local.strftime('%H:%M')} - {end_local.strftime('%H:%M')}"
    if stop.start_time:
        return _to_vn_local(stop.start_time).strftime("%H:%M")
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


def _parse_vnd_text(raw: Optional[str]) -> Decimal:
    if not raw:
        return Decimal("0")
    lower = raw.strip().lower()
    if not lower or "miễn phí" in lower or "free" in lower:
        return Decimal("0")
    digits = re.sub(r"[^\d]", "", lower)
    if not digits:
        return Decimal("0")
    try:
        return Decimal(digits)
    except InvalidOperation:
        return Decimal("0")


def _is_valid_geo_coord(lat: Optional[float], lng: Optional[float]) -> bool:
    if lat is None or lng is None:
        return False
    try:
        lat_f = float(lat)
        lng_f = float(lng)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(lat_f) and math.isfinite(lng_f)):
        return False
    if abs(lat_f) > 90.0 or abs(lng_f) > 180.0:
        return False
    return not (lat_f == 0.0 and lng_f == 0.0)


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    earth_radius_km = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlng / 2.0) ** 2
    )
    return 2.0 * earth_radius_km * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _is_intercity_transport_stop(stop: object) -> bool:
    cat = getattr(stop, "category_label", None)
    if cat is None:
        raw_cat = getattr(stop, "category", None)
        cat = raw_cat.value if hasattr(raw_cat, "value") else str(raw_cat or "")
    if str(cat).upper() == "TRANSPORT":
        return True
    name = str(getattr(stop, "place_name", "") or "")
    return "→" in name or "->" in name


def _partition_map_stops(stops: Iterable[object]) -> Tuple[List[object], List[object]]:
    """Separate local destination stops from long-distance origin/transit outliers (e.g. flights)."""
    geo_stops = [
        s for s in stops if _is_valid_geo_coord(getattr(s, "lat", None), getattr(s, "lng", None))
    ]
    if len(geo_stops) <= 1:
        return geo_stops, []

    anchors = [s for s in geo_stops if not _is_intercity_transport_stop(s)] or geo_stops
    sorted_lats = sorted(float(getattr(s, "lat")) for s in anchors)
    sorted_lngs = sorted(float(getattr(s, "lng")) for s in anchors)
    mid = len(anchors) // 2
    med_lat = sorted_lats[mid]
    med_lng = sorted_lngs[mid]

    local_stops: List[object] = []
    long_distance_stops: List[object] = []
    for s in geo_stops:
        dist_km = _haversine_km(float(getattr(s, "lat")), float(getattr(s, "lng")), med_lat, med_lng)
        if (_is_intercity_transport_stop(s) and dist_km > 40.0) or dist_km > 80.0:
            long_distance_stops.append(s)
        else:
            local_stops.append(s)

    if not local_stops:
        return geo_stops, []
    return local_stops, long_distance_stops


def _project_and_spread_points(
    stops: List[object],
    x_min: float,
    x_max: float,
    y_min: float,
    y_max: float,
    min_pin_dist: float,
) -> Tuple[List[Tuple[float, float, int, str, bool]], float]:
    """Project lat/lng into canvas bounds with aspect preservation and pin anti-overlap repulsion."""
    if not stops:
        return [], 0.0

    lats = [float(getattr(s, "lat")) for s in stops]
    lngs = [float(getattr(s, "lng")) for s in stops]
    med_lat = sorted(lats)[len(lats) // 2]
    cos_lat = max(0.2, math.cos(math.radians(med_lat)))

    # Compute local bounding diagonal in km for scale indicator
    max_span_km = _haversine_km(min(lats), min(lngs), max(lats), max(lngs))

    raw_xs = [lng * cos_lat for lng in lngs]
    raw_ys = lats
    min_x, max_x = min(raw_xs), max(raw_xs)
    min_y, max_y = min(raw_ys), max(raw_ys)
    span_x = max_x - min_x
    span_y = max_y - min_y

    box_w = max(1.0, x_max - x_min)
    box_h = max(1.0, y_max - y_min)

    coords: List[List[float]] = []
    if span_x < 1e-6 and span_y < 1e-6:
        cx = (x_min + x_max) / 2.0
        cy = (y_min + y_max) / 2.0
        for i in range(len(stops)):
            offset = (i - (len(stops) - 1) / 2.0) * min_pin_dist
            coords.append([max(x_min, min(x_max, cx + offset)), cy])
    else:
        # Preserve aspect ratio gently while avoiding extreme vertical/horizontal flattening
        scale = min(
            box_w / span_x if span_x >= 1e-6 else box_w,
            box_h / span_y if span_y >= 1e-6 else box_h,
        )
        used_w = span_x * scale
        used_h = span_y * scale
        off_x = x_min + (box_w - used_w) / 2.0
        off_y = y_min + (box_h - used_h) / 2.0
        for rx, ry in zip(raw_xs, raw_ys):
            px = off_x + (rx - min_x) * scale if span_x >= 1e-6 else (x_min + x_max) / 2.0
            # Higher latitude -> closer to y_min (top)
            py = off_y + used_h - (ry - min_y) * scale if span_y >= 1e-6 else (y_min + y_max) / 2.0
            coords.append([px, py])

    # Deterministic iterative repulsion so nearby stops never stack on top of each other
    n = len(coords)
    if n > 1 and min_pin_dist > 0:
        for _ in range(30):
            moved = False
            for i in range(n):
                for j in range(i + 1, n):
                    dx = coords[j][0] - coords[i][0]
                    dy = coords[j][1] - coords[i][1]
                    dist = math.hypot(dx, dy)
                    if dist < min_pin_dist:
                        moved = True
                        if dist < 1e-4:
                            angle = (i + j) * 0.785398  # 45 deg deterministic fan-out
                            ux, uy = math.cos(angle), math.sin(angle)
                        else:
                            ux, uy = dx / dist, dy / dist
                        push = (min_pin_dist - dist) * 0.52
                        coords[i][0] = max(x_min, min(x_max, coords[i][0] - ux * push))
                        coords[i][1] = max(y_min, min(y_max, coords[i][1] - uy * push))
                        coords[j][0] = max(x_min, min(x_max, coords[j][0] + ux * push))
                        coords[j][1] = max(y_min, min(y_max, coords[j][1] + uy * push))
            if not moved:
                break

    result: List[Tuple[float, float, int, str, bool]] = []
    for idx, (s, (px, py)) in enumerate(zip(stops, coords), start=1):
        is_adapted = bool(
            getattr(s, "is_adapted", False)
            or getattr(s, "stop_status", None) == StopStatus.ADAPTED_ON_TRIP
        )
        result.append((px, py, idx, str(getattr(s, "place_name", "") or ""), is_adapted))
    return result, max_span_km


def _build_google_maps_stop_url(stop: PlanStop) -> Optional[str]:
    if _is_valid_geo_coord(stop.lat, stop.lng):
        base = f"https://www.google.com/maps/search/?api=1&query={stop.lat:.6f},{stop.lng:.6f}"
        if stop.place_ref_id and not stop.place_ref_id.startswith("user_"):
            return f"{base}&query_place_id={quote(stop.place_ref_id)}"
        return base
    if stop.address or stop.place_name:
        query = quote(f"{stop.place_name} {stop.address or ''}".strip())
        return f"https://www.google.com/maps/search/?api=1&query={query}"
    return None


def _build_stop_row_map_url(stop: _ExportStopRow) -> Optional[str]:
    if _is_valid_geo_coord(stop.lat, stop.lng):
        base = f"https://www.google.com/maps/search/?api=1&query={stop.lat:.6f},{stop.lng:.6f}"
        if stop.place_ref_id and not stop.place_ref_id.startswith("user_"):
            return f"{base}&query_place_id={quote(stop.place_ref_id)}"
        return base
    if stop.address or stop.place_name:
        query = quote(f"{stop.place_name} {stop.address or ''}".strip())
        return f"https://www.google.com/maps/search/?api=1&query={query}"
    return None


def _build_google_maps_route_url(stops: Iterable[PlanStop]) -> Optional[str]:
    local_stops, _ = _partition_map_stops(stops)
    coords = [f"{float(getattr(s, 'lat')):.6f},{float(getattr(s, 'lng')):.6f}" for s in local_stops]
    if len(coords) < 2:
        return None
    origin = coords[0]
    destination = coords[-1]
    waypoints = "|".join(coords[1:-1][:8])
    url = f"https://www.google.com/maps/dir/?api=1&origin={origin}&destination={destination}"
    if waypoints:
        url += f"&waypoints={quote(waypoints)}"
    return url


def _build_route_url_from_rows(stops: Iterable[_ExportStopRow]) -> Optional[str]:
    local_stops, _ = _partition_map_stops(stops)
    coords = [f"{float(getattr(s, 'lat')):.6f},{float(getattr(s, 'lng')):.6f}" for s in local_stops]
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
    local_stops, long_distance_stops = _partition_map_stops(stops)
    if not local_stops:
        return "<p class='muted'>Chưa có tọa độ GPS cho các điểm dừng để vẽ sơ đồ tuyến đường.</p>"

    width, height, pad = 540, 155, 28
    points, span_km = _project_and_spread_points(
        local_stops,
        x_min=pad,
        x_max=width - pad,
        y_min=pad,
        y_max=height - pad,
        min_pin_dist=25.0,
    )

    polyline_pts = " ".join(f"{x:.1f},{y:.1f}" for x, y, _, _, _ in points)
    markers = []
    legend_items = []
    for x, y, idx, name, is_adapted in points:
        fill = "#264e41" if is_adapted else "#12305c"
        markers.append(
            f"<circle cx='{x:.1f}' cy='{y:.1f}' r='10' fill='{fill}' stroke='#ffffff' stroke-width='2'/>"
            f"<text x='{x:.1f}' y='{y + 3.2:.1f}' font-size='9.5' font-weight='bold' fill='#ffffff' text-anchor='middle'>{idx}</text>"
        )
        legend_items.append(
            f"<span class='map-legend-item'>"
            f"<span class='map-pin-badge' style='background:{fill};'>{idx}</span>{escape(name)}</span>"
        )

    scale_label = f"Nội vùng ~{span_km:.1f} km" if span_km >= 0.3 else "Cùng khu vực"
    svg_block = (
        f"<svg width='{width}' height='{height}' viewBox='0 0 {width} {height}' "
        "xmlns='http://www.w3.org/2000/svg' "
        "style='width:100%;max-width:100%;height:auto;display:block;background:#ffffff;border:1px solid #e2e8f0;border-radius:6px;'>"
        f"<text x='{width - 10}' y='15' font-size='9' fill='#64748b' text-anchor='end'>{escape(scale_label)} · N ↑</text>"
        f"<polyline fill='none' stroke='#93c5fd' stroke-width='2.5' stroke-dasharray='5,4' points='{polyline_pts}'/>"
        + "".join(markers)
        + "</svg>"
    )
    transit_note = ""
    if long_distance_stops:
        names = ", ".join(escape(str(getattr(s, "place_name", ""))) for s in long_distance_stops)
        transit_note = (
            f"<p class='muted' style='margin:5px 0 0;'>"
            f"Chặng di chuyển liên vùng (ngoài khung bản đồ nội vùng): {names}</p>"
        )
    return f"{svg_block}{transit_note}<div class='map-legend'>{''.join(legend_items)}</div>"


def _resolve_unicode_font_paths() -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Locate a Unicode TTF font family (Regular, Bold, Italic) with full Vietnamese support."""
    env_font = (os.getenv("TRIPMATE_PDF_FONT_PATH") or "").strip()
    candidates: List[Tuple[str, str, str]] = []
    if env_font:
        candidates.append((env_font, env_font, env_font))

    candidates.extend(
        [
            # Linux Docker (fonts-dejavu-core)
            (
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
            ),
            # Linux Noto Sans
            (
                "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
                "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
                "/usr/share/fonts/truetype/noto/NotoSans-Italic.ttf",
            ),
            # Windows Segoe UI (clean editorial look with full Vietnamese glyph coverage)
            (
                r"C:\Windows\Fonts\segoeui.ttf",
                r"C:\Windows\Fonts\segoeuib.ttf",
                r"C:\Windows\Fonts\segoeuii.ttf",
            ),
            # Windows Arial fallback
            (
                r"C:\Windows\Fonts\arial.ttf",
                r"C:\Windows\Fonts\arialbd.ttf",
                r"C:\Windows\Fonts\ariali.ttf",
            ),
            # Linux Liberation Sans fallback
            (
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf",
            ),
        ]
    )

    for reg, bold, italic in candidates:
        if Path(reg).is_file():
            bold_path = bold if Path(bold).is_file() else reg
            italic_path = italic if Path(italic).is_file() else reg
            return reg, bold_path, italic_path
    return None, None, None


def _safe_pdf_text(text: str, use_unicode: bool) -> str:
    cleaned = (text or "").replace("\u00a0", " ").replace("\r\n", "\n").replace("\r", "\n")
    if use_unicode:
        # Remove supplementary-plane emoji so TTF renderers never emit tofu boxes
        return "".join(ch for ch in cleaned if ord(ch) <= 0xFFFF)
    normalized = unicodedata.normalize("NFKD", cleaned)
    ascii_text = normalized.replace("đ", "d").replace("Đ", "D").encode("ascii", "ignore").decode("ascii")
    return ascii_text


def _build_export_data_from_db(
    event: Event,
    plan: Plan,
    stops: List[PlanStop],
    member_names: Optional[List[str]] = None,
) -> _ItineraryExportData:
    active_stops = sorted(
        (s for s in stops if s.stop_status not in _EXCLUDED_STOP_STATUSES),
        key=lambda s: (s.day_number, s.order_index),
    )
    theme_by_day: Dict[int, str] = {}
    for item in plan.macro_roadmap or []:
        day_val = item.get("day") or item.get("day_number")
        theme_val = item.get("theme") or item.get("theme_title")
        if day_val is not None and theme_val:
            theme_by_day[int(day_val)] = str(theme_val)

    stop_rows: List[_ExportStopRow] = []
    for s in active_stops:
        transit_parts: List[str] = []
        if s.transport_mode:
            transit_parts.append(s.transport_mode.value)
        if s.transit_distance_km is not None:
            transit_parts.append(f"{s.transit_distance_km:.1f} km")
        if s.transit_duration_minutes is not None:
            transit_parts.append(f"{s.transit_duration_minutes} phút")
        dish_names = [
            str(d.get("dish_name", "")).strip()
            for d in (s.recommended_dishes or [])
            if isinstance(d, dict) and d.get("dish_name")
        ]
        stop_rows.append(
            _ExportStopRow(
                day_number=s.day_number,
                order_index=s.order_index,
                time_range=_fmt_time_range(s),
                place_name=s.place_name,
                address=s.address,
                category_label=s.category.value if s.category else "STOP",
                is_adapted=s.stop_status == StopStatus.ADAPTED_ON_TRIP,
                estimated_cost=_to_decimal(s.estimated_cost),
                transit_cost=_to_decimal(s.transit_cost),
                transit_text=" · ".join(transit_parts) if transit_parts else "Tại điểm",
                note=s.note,
                change_reason=s.change_reason,
                dishes=dish_names[:3],
                lat=s.lat,
                lng=s.lng,
                place_ref_id=s.place_ref_id,
                date_label=(
                    _fmt_date(s.stop_date)
                    if s.stop_date
                    else (_fmt_date(s.start_time) if s.start_time else None)
                ),
            )
        )

    target_budget = plan.total_budget if plan.total_budget is not None else event.total_budget
    scope_text = event.scope.value if hasattr(event.scope, "value") else str(event.scope)
    return _ItineraryExportData(
        title=event.name,
        description=event.description,
        destination=event.destination or event.location or "Chưa cập nhật",
        scope=scope_text,
        date_range_label=_resolve_date_range_label(event, active_stops),
        plan_label=f"{plan.title} (v{plan.version_number} · {plan.status.value})",
        member_names=list(member_names or []) or ["Thành viên phòng"],
        target_budget_label=_fmt_vnd(target_budget) if target_budget is not None else "Chưa đặt hạn mức",
        day_themes=theme_by_day,
        stops=stop_rows,
    )


def _build_export_data_from_snapshot(
    snapshot: ExportPdfSnapshotRequest,
    event: Optional[Event] = None,
    db_member_names: Optional[List[str]] = None,
) -> _ItineraryExportData:
    active_stops = sorted(
        (
            s
            for s in snapshot.stops
            if (s.status or "").upper() not in _EXCLUDED_STOP_STATUS_VALUES
        ),
        key=lambda s: (s.day_number, s.order_index),
    )

    stop_rows: List[_ExportStopRow] = []
    for s in active_stops:
        transit_parts: List[str] = []
        if s.transit_mode:
            transit_parts.append(s.transit_mode.strip())
        if s.transit_distance_km is not None:
            transit_parts.append(f"{s.transit_distance_km:.1f} km")
        if s.transit_duration_minutes is not None:
            transit_parts.append(f"{s.transit_duration_minutes} phút")
        est_cost = (
            _to_decimal(s.estimated_cost)
            if s.estimated_cost is not None
            else _parse_vnd_text(s.cost_text)
        )
        stop_rows.append(
            _ExportStopRow(
                day_number=s.day_number,
                order_index=s.order_index,
                time_range=(s.time_range or "--:--").strip(),
                place_name=s.place_name.strip(),
                address=s.address.strip() if s.address else None,
                category_label=(s.category or "STOP").strip().upper(),
                is_adapted=(s.status or "").upper() == StopStatus.ADAPTED_ON_TRIP.value,
                estimated_cost=est_cost,
                transit_cost=_to_decimal(s.transit_cost),
                transit_text=" · ".join(transit_parts) if transit_parts else "Tại điểm",
                note=s.note.strip() if s.note else None,
                change_reason=s.change_reason.strip() if s.change_reason else None,
                dishes=[d.strip() for d in s.dishes if d and d.strip()][:3],
                lat=s.lat,
                lng=s.lng,
            )
        )

    title = (snapshot.title or "").strip() or (event.name if event else "Lịch trình TripMate AI")
    description = (snapshot.description or "").strip() or (event.description if event else None)
    destination = (
        (snapshot.destination or "").strip()
        or (event.destination if event and event.destination else None)
        or (event.location if event and event.location else None)
        or "Chưa cập nhật"
    )
    scope = (
        (snapshot.scope or "").strip()
        or (
            event.scope.value
            if event and hasattr(event.scope, "value")
            else str(event.scope)
            if event
            else "VACATION"
        )
    )
    if snapshot.start_date or snapshot.end_date:
        date_range = f"{_fmt_date_str(snapshot.start_date)} – {_fmt_date_str(snapshot.end_date)}"
    elif event:
        date_range = f"{_fmt_date(event.start_date)} – {_fmt_date(event.end_date)}"
    elif snapshot.duration:
        date_range = snapshot.duration.strip()
    else:
        date_range = "Linh hoạt"

    version_part = (snapshot.version_label or "Bản nháp trên phòng").strip()
    status_part = f" · {snapshot.status_label.strip()}" if snapshot.status_label else ""
    members = [m.strip() for m in snapshot.member_names if m and m.strip()] or list(db_member_names or [])
    if not members:
        members = ["Thành viên phòng"]

    target_budget_label = (snapshot.target_budget or "").strip()
    if not target_budget_label:
        if event and event.total_budget is not None:
            target_budget_label = _fmt_vnd(event.total_budget)
        else:
            target_budget_label = "Chưa đặt hạn mức"

    return _ItineraryExportData(
        title=title,
        description=description,
        destination=destination,
        scope=scope,
        date_range_label=date_range,
        plan_label=f"{version_part}{status_part}",
        member_names=members,
        target_budget_label=target_budget_label,
        day_themes={dt.day: dt.theme.strip() for dt in snapshot.day_themes if dt.theme.strip()},
        stops=stop_rows,
    )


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


def _render_pdf_with_fpdf_sync(data: _ItineraryExportData) -> bytes:
    """Render an A4 editorial Vietnamese PDF itinerary using pure-Python fpdf2."""
    try:
        from fpdf import FPDF
    except ImportError as exc:
        logger.warning("fpdf2 unavailable for PDF export: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="PDF export engine is not available in this environment.",
        ) from exc

    reg_font, bold_font, italic_font = _resolve_unicode_font_paths()
    use_unicode = reg_font is not None
    font_family = "TripMateSans" if use_unicode else "Helvetica"

    def txt(value: str) -> str:
        return _safe_pdf_text(value, use_unicode)

    class _TripMatePDF(FPDF):
        def header(self) -> None:
            # Thin navy top stripe on every page
            self.set_fill_color(*_NAVY)
            self.rect(0, 0, self.w, 4.5, style="F")

        def footer(self) -> None:
            self.set_y(-11.5)
            self.set_draw_color(*_BORDER)
            self.set_line_width(0.2)
            self.line(14, self.get_y(), self.w - 14, self.get_y())
            self.ln(2)
            self.set_font(font_family, "", 7.8)
            self.set_text_color(*_MUTED)
            self.cell(
                0,
                5,
                txt(f"TripMate AI · Trang {self.page_no()}/{{nb}} · Xuất tự động từ phòng lập kế hoạch nhóm"),
                align="C",
            )

    pdf = _TripMatePDF(orientation="P", unit="mm", format="A4")
    pdf.set_margins(left=14, top=12, right=14)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.alias_nb_pages()

    if use_unicode and reg_font and bold_font and italic_font:
        pdf.add_font(font_family, "", reg_font)
        pdf.add_font(font_family, "B", bold_font)
        pdf.add_font(font_family, "I", italic_font)

    content_w = pdf.w - pdf.l_margin - pdf.r_margin  # 182mm on A4
    pdf.add_page()

    # --- Brand & Title Header ---
    pdf.set_y(11)
    pdf.set_font(font_family, "B", 8.2)
    pdf.set_text_color(*_TERRACOTTA)
    pdf.cell(content_w, 4.5, txt("TRIPMATE AI  ·  OFFICIAL ITINERARY EXPORT"), new_x="LMARGIN", new_y="NEXT")

    pdf.set_font(font_family, "B", 18)
    pdf.set_text_color(*_NAVY)
    pdf.multi_cell(content_w, 8.2, txt(data.title), new_x="LMARGIN", new_y="NEXT")

    if data.description:
        pdf.set_font(font_family, "I", 9.0)
        pdf.set_text_color(*_MUTED)
        pdf.multi_cell(content_w, 4.6, txt(data.description), new_x="LMARGIN", new_y="NEXT")

    pdf.ln(1.5)
    pdf.set_font(font_family, "", 8.8)
    pdf.set_text_color(*_INK)
    members_str = ", ".join(data.member_names)
    meta_line_1 = f"Điểm đến: {data.destination}   |   Hình thức: {data.scope}   |   Thời gian: {data.date_range_label}"
    meta_line_2 = f"Phiên bản: {data.plan_label}   |   Thành viên: {members_str}"
    pdf.multi_cell(content_w, 4.8, txt(meta_line_1), new_x="LMARGIN", new_y="NEXT")
    pdf.multi_cell(content_w, 4.8, txt(meta_line_2), new_x="LMARGIN", new_y="NEXT")

    pdf.ln(2.5)
    pdf.set_draw_color(*_NAVY)
    pdf.set_line_width(0.6)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(4.0)

    # --- 4-Column Summary KPI Cards ---
    stop_cost_total = sum((s.estimated_cost for s in data.stops), Decimal("0"))
    transit_cost_total = sum((s.transit_cost for s in data.stops), Decimal("0"))
    estimated_total = stop_cost_total + transit_cost_total

    kpi_items = [
        ("ĐIỂM DỪNG HỢP LỆ", f"{len(data.stops)} điểm", None),
        ("CHI PHÍ HOẠT ĐỘNG", _fmt_vnd(stop_cost_total), None),
        ("CHI PHÍ DI CHUYỂN", _fmt_vnd(transit_cost_total), None),
        ("TỔNG DỰ KIẾN", _fmt_vnd(estimated_total), f"Mục tiêu: {data.target_budget_label}"),
    ]
    gap = 3.0
    card_w = (content_w - gap * 3) / 4
    card_h = 18.0
    start_x = pdf.l_margin
    start_y = pdf.get_y()

    for idx, (label, value, sub) in enumerate(kpi_items):
        cx = start_x + idx * (card_w + gap)
        pdf.set_fill_color(*_CANVAS)
        pdf.set_draw_color(*_BORDER)
        pdf.set_line_width(0.25)
        pdf.rect(cx, start_y, card_w, card_h, style="DF")

        pdf.set_xy(cx + 3, start_y + 2.6)
        pdf.set_font(font_family, "B", 6.5)
        pdf.set_text_color(*_MUTED)
        pdf.cell(card_w - 6, 3.5, txt(label), align="L")

        pdf.set_xy(cx + 3, start_y + 6.7)
        pdf.set_font(font_family, "B", 10.5)
        pdf.set_text_color(*(_NAVY if idx == 3 else _INK))
        pdf.cell(card_w - 6, 5.2, txt(value), align="L")

        if sub:
            pdf.set_xy(cx + 3, start_y + 12.2)
            pdf.set_font(font_family, "", 6.8)
            pdf.set_text_color(*_MUTED)
            pdf.cell(card_w - 6, 3.8, txt(sub[:34]), align="L")

    pdf.set_xy(pdf.l_margin, start_y + card_h + 6.0)

    def draw_section_title(label: str) -> None:
        if pdf.get_y() + 14 > pdf.page_break_trigger:
            pdf.add_page()
        sy = pdf.get_y()
        pdf.set_fill_color(*_NAVY)
        pdf.rect(pdf.l_margin, sy + 0.6, 2.2, 5.0, style="F")
        pdf.set_xy(pdf.l_margin + 4.5, sy)
        pdf.set_font(font_family, "B", 11.2)
        pdf.set_text_color(*_NAVY)
        pdf.cell(content_w - 4.5, 6.2, txt(label), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(1.8)

    # --- Vector Route Map Diagram ---
    draw_section_title("Bản Đồ Sơ Lược & Lộ Trình GPS")
    local_geo_stops, long_distance_stops = _partition_map_stops(data.stops)
    if local_geo_stops:
        map_x = pdf.l_margin
        map_y = pdf.get_y()
        map_h = 48.0
        pad_x = 14.0
        pad_top = 10.5
        pad_bottom = 8.5

        pdf.set_fill_color(*_WHITE)
        pdf.set_draw_color(*_BORDER)
        pdf.set_line_width(0.3)
        pdf.rect(map_x, map_y, content_w, map_h, style="DF")

        # Subtle reference gridlines inside the map canvas
        pdf.set_draw_color(239, 234, 226)
        pdf.set_line_width(0.15)
        for frac in (0.25, 0.5, 0.75):
            gy = map_y + map_h * frac
            gx = map_x + content_w * frac
            pdf.line(map_x + 2, gy, map_x + content_w - 2, gy)
            pdf.line(gx, map_y + 2, gx, map_y + map_h - 2)

        pts, span_km = _project_and_spread_points(
            local_geo_stops,
            x_min=map_x + pad_x,
            x_max=map_x + content_w - pad_x,
            y_min=map_y + pad_top,
            y_max=map_y + map_h - pad_bottom,
            min_pin_dist=7.5,
        )

        # Map header caption: destination zone span + North compass
        scale_text = (
            f"Khu vực điểm đến · Phạm vi ~{span_km:.1f} km  |  Hướng Bắc (N ↑)"
            if span_km >= 0.3
            else "Khu vực điểm đến · Các điểm liền kề  |  Hướng Bắc (N ↑)"
        )
        pdf.set_xy(map_x + 3.0, map_y + 1.6)
        pdf.set_font(font_family, "", 6.8)
        pdf.set_text_color(*_MUTED)
        pdf.cell(content_w - 6.0, 3.8, txt(scale_text), align="R")

        # Dashed connector path
        pdf.set_draw_color(*_NAVY_LIGHT)
        pdf.set_line_width(0.75)
        pdf.set_dash_pattern(dash=2.0, gap=1.5)
        for i in range(len(pts) - 1):
            pdf.line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])
        pdf.set_dash_pattern()

        # Numbered pin markers (moss green for adapted stops, terracotta for start/end highlight, navy standard)
        radius = 3.0
        for px, py, idx, _name, is_adapted in pts:
            pin_fill = (38, 78, 65) if is_adapted else _NAVY
            pdf.set_fill_color(*pin_fill)
            pdf.set_draw_color(*_WHITE)
            pdf.set_line_width(0.55)
            pdf.ellipse(px - radius, py - radius, radius * 2, radius * 2, style="DF")
            pdf.set_font(font_family, "B", 6.8)
            pdf.set_text_color(*_WHITE)
            pdf.set_xy(px - radius, py - radius)
            pdf.cell(radius * 2, radius * 2, str(idx), align="C")

        pdf.set_xy(map_x, map_y + map_h + 2.0)

        if long_distance_stops:
            transit_names = ", ".join(
                str(getattr(s, "place_name", "") or "").strip() for s in long_distance_stops
            )
            pdf.set_font(font_family, "I", 7.3)
            pdf.set_text_color(*_MUTED)
            pdf.multi_cell(
                content_w,
                4.2,
                txt(f"Chặng di chuyển liên vùng (tách riêng khỏi sơ đồ nội vùng): {transit_names}"),
                new_x="LMARGIN",
                new_y="NEXT",
            )
            pdf.ln(0.8)

        # Compact legend (2 stops per row, matching exact plotted pin numbers)
        legend_cols = 2
        legend_col_w = content_w / legend_cols
        pdf.set_font(font_family, "", 7.6)
        pdf.set_text_color(*_INK)
        for i in range(0, len(pts), legend_cols):
            if pdf.get_y() + 6 > pdf.page_break_trigger:
                pdf.add_page()
            row_items = pts[i : i + legend_cols]
            ry = pdf.get_y()
            for col_idx, (_, _, num, name, is_adapted) in enumerate(row_items):
                lx = map_x + col_idx * legend_col_w
                pin_fill = (38, 78, 65) if is_adapted else _NAVY
                pdf.set_fill_color(*pin_fill)
                pdf.ellipse(lx + 0.5, ry + 0.7, 3.6, 3.6, style="F")
                pdf.set_xy(lx + 0.5, ry + 0.7)
                pdf.set_font(font_family, "B", 6.0)
                pdf.set_text_color(*_WHITE)
                pdf.cell(3.6, 3.6, str(num), align="C")

                pdf.set_xy(lx + 5.2, ry)
                pdf.set_font(font_family, "", 7.6)
                pdf.set_text_color(*_INK)
                label_text = name if len(name) <= 46 else name[:43] + "..."
                pdf.cell(legend_col_w - 6.0, 5.0, txt(label_text), align="L")
            pdf.set_xy(map_x, ry + 5.0)

        route_url = _build_route_url_from_rows(data.stops)
        if route_url:
            pdf.set_font(font_family, "B", 8.0)
            pdf.set_text_color(*_NAVY)
            pdf.cell(
                content_w,
                5.2,
                txt("Mở toàn bộ lộ trình nội vùng trên Google Maps ->"),
                link=route_url,
                new_x="LMARGIN",
                new_y="NEXT",
            )
    else:
        pdf.set_fill_color(*_CANVAS)
        pdf.set_draw_color(*_BORDER)
        pdf.rect(pdf.l_margin, pdf.get_y(), content_w, 10.5, style="DF")
        pdf.set_xy(pdf.l_margin + 3, pdf.get_y() + 2.6)
        pdf.set_font(font_family, "I", 8.3)
        pdf.set_text_color(*_MUTED)
        pdf.cell(
            content_w - 6,
            5.2,
            txt("Chưa có tọa độ GPS cho các điểm dừng để vẽ sơ đồ tuyến đường."),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        pdf.ln(3)

    pdf.ln(3.5)

    # --- Day-by-Day Timeline Table ---
    draw_section_title("Timeline Lịch Trình Chi Tiết")

    col_widths = [26.0, 47.0, 57.0, 27.0, 25.0]  # sum = 182.0mm
    headers = ["Thời gian", "Địa điểm", "Chi tiết & Ghi chú", "Di chuyển", "Dự kiến"]

    def draw_day_banner(day_num: int, day_stops: List[_ExportStopRow]) -> None:
        theme = data.day_themes.get(day_num)
        date_str = day_stops[0].date_label if day_stops and day_stops[0].date_label else None
        banner = f"Ngày {day_num}"
        if date_str:
            banner += f" ({date_str})"
        if theme:
            banner += f"  —  {theme}"

        pdf.set_fill_color(*_NAVY_SOFT)
        pdf.set_draw_color(*_NAVY_LIGHT)
        pdf.set_line_width(0.25)
        pdf.set_font(font_family, "B", 9.6)
        pdf.set_text_color(*_NAVY)
        pdf.cell(
            content_w,
            7.2,
            txt(f"  {banner}"),
            border=1,
            fill=True,
            new_x="LMARGIN",
            new_y="NEXT",
        )

    def draw_table_header() -> None:
        pdf.set_fill_color(*_TABLE_HEAD)
        pdf.set_draw_color(*_BORDER)
        pdf.set_line_width(0.2)
        pdf.set_font(font_family, "B", 7.8)
        pdf.set_text_color(*_INK)
        for idx, (col_w, label) in enumerate(zip(col_widths, headers)):
            align = "R" if idx == 4 else "L"
            pdf.cell(col_w, 6.2, txt(label), border=1, align=align, fill=True)
        pdf.ln()

    stops_by_day: Dict[int, List[_ExportStopRow]] = {}
    for s in data.stops:
        stops_by_day.setdefault(s.day_number, []).append(s)

    if not stops_by_day:
        pdf.set_font(font_family, "I", 9.0)
        pdf.set_text_color(*_MUTED)
        pdf.cell(
            content_w,
            7.0,
            txt("Chưa có điểm dừng hợp lệ trong kế hoạch này."),
            new_x="LMARGIN",
            new_y="NEXT",
        )
    else:
        for day_num in sorted(stops_by_day):
            day_stops = stops_by_day[day_num]
            # Ensure banner + header + at least 1 row fit cleanly
            if pdf.get_y() + 28 > pdf.page_break_trigger:
                pdf.add_page()
            draw_day_banner(day_num, day_stops)
            draw_table_header()

            line_h = 3.9
            pad_cell = 2.0

            for idx, stop in enumerate(day_stops, start=1):
                c0_text = txt(f"#{idx}\n{stop.time_range}")
                badge_text = "Đã đổi lịch" if stop.is_adapted else stop.category_label
                map_url = _build_stop_row_map_url(stop)
                c1_text = txt(f"{stop.place_name}\n[{badge_text}]")
                c1_extra = 5.4 if map_url else 1.6

                detail_lines: List[str] = []
                if stop.address:
                    detail_lines.append(stop.address)
                if stop.dishes:
                    detail_lines.append("Món gợi ý: " + ", ".join(stop.dishes))
                if stop.change_reason:
                    detail_lines.append("Lý do đổi: " + stop.change_reason)
                elif stop.note:
                    detail_lines.append(stop.note)
                c2_text = txt("\n".join(detail_lines) if detail_lines else "—")
                c3_text = txt(stop.transit_text)
                stop_total = stop.estimated_cost + stop.transit_cost
                c4_text = txt(_fmt_vnd(stop_total))

                # Measure exact row height before drawing
                pdf.set_font(font_family, "B", 8.0)
                n0 = len(pdf.multi_cell(col_widths[0] - 3, line_h, c0_text, dry_run=True, output="LINES"))
                n1 = len(pdf.multi_cell(col_widths[1] - 3, line_h, c1_text, dry_run=True, output="LINES"))
                pdf.set_font(font_family, "", 7.6)
                n2 = len(pdf.multi_cell(col_widths[2] - 3, line_h, c2_text, dry_run=True, output="LINES"))
                n3 = len(pdf.multi_cell(col_widths[3] - 3, line_h, c3_text, dry_run=True, output="LINES"))
                n4 = len(pdf.multi_cell(col_widths[4] - 3, line_h, c4_text, dry_run=True, output="LINES"))

                row_h = max(
                    n0 * line_h,
                    n1 * line_h + c1_extra,
                    n2 * line_h,
                    n3 * line_h,
                    n4 * line_h,
                    8.0,
                ) + pad_cell * 2

                if pdf.get_y() + row_h > pdf.page_break_trigger:
                    pdf.add_page()
                    draw_day_banner(day_num, day_stops)
                    draw_table_header()

                rx = pdf.l_margin
                ry = pdf.get_y()
                bg_color = _WHITE if idx % 2 == 1 else (253, 251, 247)
                pdf.set_fill_color(*bg_color)
                pdf.set_draw_color(*_BORDER)
                pdf.set_line_width(0.2)

                # Draw cell backgrounds & borders
                cx = rx
                for col_w in col_widths:
                    pdf.rect(cx, ry, col_w, row_h, style="DF")
                    cx += col_w

                # Col 0: # + Time range
                pdf.set_xy(rx + 1.5, ry + pad_cell)
                pdf.set_font(font_family, "B", 8.0)
                pdf.set_text_color(*_NAVY)
                pdf.cell(col_widths[0] - 3, line_h, txt(f"#{idx}"), new_x="LMARGIN", new_y="NEXT")
                pdf.set_xy(rx + 1.5, ry + pad_cell + line_h)
                pdf.set_font(font_family, "", 7.3)
                pdf.set_text_color(*_MUTED)
                pdf.multi_cell(col_widths[0] - 3, line_h, txt(stop.time_range))

                # Col 1: Place name + Badge + Clickable Google Maps link
                x1 = rx + col_widths[0]
                pdf.set_xy(x1 + 1.5, ry + pad_cell)
                pdf.set_font(font_family, "B", 8.0)
                pdf.set_text_color(*_INK)
                pdf.multi_cell(col_widths[1] - 3, line_h, txt(stop.place_name))
                after_name_y = pdf.get_y() + 0.5
                pdf.set_xy(x1 + 1.5, after_name_y)
                pdf.set_font(font_family, "B", 6.6)
                if stop.is_adapted:
                    pdf.set_fill_color(*_ADAPTED_BG)
                    pdf.set_text_color(*_ADAPTED_FG)
                else:
                    pdf.set_fill_color(*_NAVY_SOFT)
                    pdf.set_text_color(*_NAVY)
                badge_w = min(pdf.get_string_width(txt(badge_text)) + 3.6, col_widths[1] - 3.5)
                pdf.cell(badge_w, 3.6, txt(badge_text), fill=True, align="C")
                if map_url:
                    pdf.set_xy(x1 + 1.5, after_name_y + 4.0)
                    pdf.set_font(font_family, "", 7.0)
                    pdf.set_text_color(*_NAVY)
                    pdf.cell(col_widths[1] - 3, 3.4, txt("Xem bản đồ ->"), link=map_url)

                # Col 2: Details & Notes
                x2 = x1 + col_widths[1]
                pdf.set_xy(x2 + 1.5, ry + pad_cell)
                pdf.set_font(font_family, "", 7.5)
                pdf.set_text_color(*_MUTED)
                pdf.multi_cell(col_widths[2] - 3, line_h, c2_text)

                # Col 3: Transit
                x3 = x2 + col_widths[2]
                pdf.set_xy(x3 + 1.5, ry + pad_cell)
                pdf.set_font(font_family, "", 7.5)
                pdf.set_text_color(*_INK)
                pdf.multi_cell(col_widths[3] - 3, line_h, c3_text)

                # Col 4: Cost
                x4 = x3 + col_widths[3]
                pdf.set_xy(x4 + 1.5, ry + pad_cell)
                pdf.set_font(font_family, "B", 7.8)
                pdf.set_text_color(*_INK)
                pdf.multi_cell(col_widths[4] - 3, line_h, c4_text, align="R")

                pdf.set_xy(rx, ry + row_h)

            pdf.ln(3.5)

    return bytes(pdf.output())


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
            PlanStatus.ONGOING: 0,
            PlanStatus.FINALIZED: 1,
            PlanStatus.COMPLETED: 2,
            PlanStatus.CONFIRMED: 3,
            PlanStatus.VOTING: 4,
            PlanStatus.INITIAL: 5,
            PlanStatus.DRAFT: 6,
            PlanStatus.ARCHIVED: 7,
        }
        plans.sort(
            key=lambda p: (not p.is_active, priority.get(p.status, 99), -p.version_number)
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
                f" ({_fmt_date(day_stops[0].stop_date)})"
                if day_stops[0].stop_date
                else (
                    f" ({_fmt_date(day_stops[0].start_time)})"
                    if day_stops[0].start_time
                    else ""
                )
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
            f"Thời gian: <strong>{escape(_resolve_date_range_label(event, active_stops))}</strong><br/>"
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

    @staticmethod
    async def _render_pdf_best_engine(
        html_content: Optional[str],
        export_data: _ItineraryExportData,
    ) -> bytes:
        if html_content is not None:
            try:
                return await asyncio.to_thread(_render_pdf_with_weasyprint_sync, html_content)
            except HTTPException as exc:
                if exc.status_code != status.HTTP_503_SERVICE_UNAVAILABLE:
                    raise
        return await asyncio.to_thread(_render_pdf_with_fpdf_sync, export_data)

    @classmethod
    async def generate_event_pdf(
        cls,
        db: AsyncSession,
        event_id: str,
        plan_id: Optional[str] = None,
        require_stops: bool = False,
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
        if require_stops and not any(s.stop_status not in _EXCLUDED_STOP_STATUSES for s in stops):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active itinerary stops stored for this plan yet.",
            )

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
        export_data = _build_export_data_from_db(
            event=event,
            plan=plan,
            stops=stops,
            member_names=member_names,
        )
        pdf_bytes = await cls._render_pdf_best_engine(html_content, export_data)
        filename = f"TripMate-{_slugify_filename(event.name)}-v{plan.version_number}.pdf"
        return pdf_bytes, filename

    @classmethod
    async def generate_event_pdf_from_snapshot(
        cls,
        db: AsyncSession,
        event_id: str,
        snapshot: ExportPdfSnapshotRequest,
    ) -> Tuple[bytes, str]:
        event = (await db.execute(select(Event).where(Event.id == event_id))).scalar_one_or_none()
        if event is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Event room not found.",
            )

        members_res = await db.execute(
            select(User.full_name, User.email)
            .join(EventMember, EventMember.user_id == User.id)
            .where(EventMember.event_id == event_id)
        )
        db_member_names = [
            (full_name or email or "Thành viên")
            for full_name, email in members_res.all()
        ]

        export_data = _build_export_data_from_snapshot(
            snapshot=snapshot,
            event=event,
            db_member_names=db_member_names,
        )
        pdf_bytes = await asyncio.to_thread(_render_pdf_with_fpdf_sync, export_data)
        filename = f"TripMate-{_slugify_filename(export_data.title)}.pdf"
        return pdf_bytes, filename
