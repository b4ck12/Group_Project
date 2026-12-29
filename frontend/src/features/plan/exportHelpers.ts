import type { Stop } from '../../types';
import { tripApi } from '../../lib/apiClient';

function toIcsUtcStamp(date: Date): string {
  return date.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z');
}

function parseStopTimes(
  baseDate: string | undefined,
  timeStr: string,
  index: number
): { start: Date; end: Date } {
  const match = (timeStr || '').match(/(\d{1,2}):(\d{2})(?:\s*[-–—]\s*(\d{1,2}):(\d{2}))?/);
  const startHour = match ? Number(match[1]) : 9 + index * 2;
  const startMin = match ? Number(match[2]) : 0;
  const endHour = match && match[3] ? Number(match[3]) : startHour + 1;
  const endMin = match && match[4] ? Number(match[4]) : startMin + 30;

  const pad = (n: number) => String(Math.max(0, Math.min(59, n))).padStart(2, '0');
  const dayStr =
    baseDate && /^\d{4}-\d{2}-\d{2}/.test(baseDate)
      ? baseDate.slice(0, 10)
      : new Date().toISOString().slice(0, 10);

  const start = new Date(`${dayStr}T${pad(Math.min(23, startHour))}:${pad(startMin)}:00+07:00`);
  const end = new Date(`${dayStr}T${pad(Math.min(23, endHour))}:${pad(endMin)}:00+07:00`);
  if (end <= start) {
    end.setTime(start.getTime() + 90 * 60 * 1000);
  }
  return { start, end };
}

function sanitizeFileName(raw: string): string {
  return (
    raw
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .replace(/[đĐ]/g, 'd')
      .replace(/[^a-zA-Z0-9]+/g, '-')
      .replace(/^-|-$/g, '') || 'TripMate-Itinerary'
  );
}

function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function parseKm(raw?: string): number | undefined {
  if (!raw) return undefined;
  const m = raw.match(/(\d+(?:[.,]\d+)?)/);
  if (!m) return undefined;
  const num = Number(m[1].replace(',', '.'));
  return Number.isFinite(num) && num >= 0 ? num : undefined;
}

function parseMinutes(raw?: string): number | undefined {
  if (!raw) return undefined;
  const m = raw.match(/(\d+)/);
  if (!m) return undefined;
  const num = Number(m[1]);
  return Number.isFinite(num) && num >= 0 ? Math.round(num) : undefined;
}

export interface PdfExportContext {
  eventId?: string;
  planId?: string;
  tripTitle?: string;
  destination?: string;
  scope?: string;
  startDate?: string;
  endDate?: string;
  duration?: string;
  versionLabel?: string;
  statusLabel?: string;
  targetBudget?: string;
  memberNames?: string[];
  dayThemes?: { day: number; theme: string }[];
  day1Stops?: Stop[];
  day2Stops?: Stop[];
  day3Stops?: Stop[];
  stopsByDay?: Record<number, Stop[]>;
}

export interface PdfExportResult {
  ok: boolean;
  source: 'db' | 'snapshot' | 'print' | 'error';
  message?: string;
}

function buildSnapshotStops(ctx: PdfExportContext) {
  const groups: { day: number; list: Stop[] }[] =
    ctx.stopsByDay && Object.keys(ctx.stopsByDay).length > 0
      ? Object.entries(ctx.stopsByDay)
          .map(([dayKey, list]) => ({ day: Number(dayKey), list: list || [] }))
          .filter((g) => Number.isFinite(g.day) && g.day >= 1)
          .sort((a, b) => a.day - b.day)
      : [
          { day: 1, list: ctx.day1Stops || [] },
          { day: 2, list: ctx.day2Stops || [] },
          { day: 3, list: ctx.day3Stops || [] },
        ];
  return groups.flatMap(({ day, list }) =>
    list
      .filter((s) => s.status !== 'SKIPPED_ON_TRIP')
      .map((s, idx) => ({
        day_number: day,
        order_index: idx + 1,
        time_range: s.time || '--:--',
        place_name: s.name,
        address: s.address || undefined,
        category: s.categoryTag || s.category || 'STOP',
        cost_text: s.cost || undefined,
        transit_mode: s.transitFromPrev?.mode || undefined,
        transit_distance_km: parseKm(s.transitFromPrev?.distance),
        transit_duration_minutes: parseMinutes(s.transitFromPrev?.duration),
        lat: Number.isFinite(s.lat) ? s.lat : undefined,
        lng: Number.isFinite(s.lng) ? s.lng : undefined,
        note: s.desc || undefined,
        change_reason: s.adaptationReason || undefined,
        status: s.status || undefined,
        dishes: (s.dishes || []).map((d) => d.name).filter(Boolean).slice(0, 3),
      }))
  );
}

function openStandalonePrintView(ctx: PdfExportContext): boolean {
  const title = ctx.tripTitle || 'Lịch trình TripMate AI';
  const stops = buildSnapshotStops(ctx);
  const byDay = new Map<number, typeof stops>();
  for (const s of stops) {
    const arr = byDay.get(s.day_number) || [];
    arr.push(s);
    byDay.set(s.day_number, arr);
  }
  const themeMap = new Map<number, string>();
  for (const dt of ctx.dayThemes || []) {
    themeMap.set(dt.day, dt.theme);
  }

  const dayHtml = Array.from(byDay.entries())
    .sort(([a], [b]) => a - b)
    .map(([day, list]) => {
      const theme = themeMap.get(day);
      const rows = list
        .map(
          (s, idx) => `
            <tr>
              <td><strong>#${idx + 1}</strong><br/><span class="muted">${escapeHtml(s.time_range || '')}</span></td>
              <td><strong>${escapeHtml(s.place_name)}</strong><br/><span class="badge">${escapeHtml(s.category || 'STOP')}</span></td>
              <td>${escapeHtml(s.address || '')}${s.note ? `<br/><span class="muted">${escapeHtml(s.note)}</span>` : ''}</td>
              <td>${escapeHtml([s.transit_mode, s.transit_distance_km !== undefined ? `${s.transit_distance_km} km` : ''].filter(Boolean).join(' · ') || 'Tại điểm')}</td>
              <td style="text-align:right;white-space:nowrap;"><strong>${escapeHtml(s.cost_text || '0đ')}</strong></td>
            </tr>`
        )
        .join('');
      return `
        <div class="day-header">Ngày ${day}${theme ? ` — ${escapeHtml(theme)}` : ''}</div>
        <table>
          <thead><tr><th>Thời gian</th><th>Địa điểm</th><th>Chi tiết</th><th>Di chuyển</th><th style="text-align:right;">Dự kiến</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>`;
    })
    .join('');

  const html = `<!doctype html><html lang="vi"><head><meta charset="utf-8"/>
<title>${escapeHtml(title)}</title>
<style>
  @page { size: A4; margin: 14mm; }
  body { font-family: system-ui, -apple-system, 'Segoe UI', Arial, sans-serif; color: #182230; margin: 0 auto; max-width: 820px; padding: 24px; }
  .brand { color: #c45a3c; font-size: 11px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; }
  h1 { color: #12305c; font-size: 24px; margin: 4px 0 8px; }
  .meta { font-size: 12.5px; color: #52606d; border-bottom: 2px solid #12305c; padding-bottom: 12px; margin-bottom: 18px; }
  .day-header { background: #ebf1f9; color: #12305c; font-weight: 700; padding: 7px 12px; border-radius: 6px; margin: 14px 0 6px; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th { background: #f3eee5; text-align: left; padding: 7px 8px; border: 1px solid #dfd7c9; }
  td { padding: 7px 8px; border: 1px solid #dfd7c9; vertical-align: top; }
  .badge { display: inline-block; margin-top: 2px; padding: 1px 6px; border-radius: 4px; background: #ebf1f9; color: #12305c; font-size: 10px; font-weight: 600; }
  .muted { color: #52606d; font-size: 11px; }
  .toolbar { display: flex; justify-content: flex-end; margin-bottom: 12px; }
  .toolbar button { background: #12305c; color: #faf7f2; border: 0; border-radius: 6px; padding: 8px 16px; font-weight: 600; cursor: pointer; }
  @media print { .toolbar { display: none; } body { padding: 0; } }
</style></head><body>
  <div class="toolbar"><button onclick="window.print()">In / Lưu PDF</button></div>
  <div class="brand">TripMate AI · Official Itinerary Export</div>
  <h1>${escapeHtml(title)}</h1>
  <div class="meta">
    Điểm đến: <strong>${escapeHtml(ctx.destination || 'Chưa cập nhật')}</strong> ·
    Thời gian: <strong>${escapeHtml([ctx.startDate, ctx.endDate].filter(Boolean).join(' – ') || ctx.duration || 'Linh hoạt')}</strong> ·
    Thành viên: ${escapeHtml((ctx.memberNames || []).join(', ') || 'Thành viên phòng')}
  </div>
  ${dayHtml || '<p class="muted">Chưa có điểm dừng trong lịch trình.</p>'}
  <script>window.addEventListener('load', () => { setTimeout(() => window.print(), 200); });</script>
</body></html>`;

  const win = window.open('', '_blank', 'width=920,height=720');
  if (!win) return false;
  win.document.open();
  win.document.write(html);
  win.document.close();
  return true;
}

export async function exportItineraryIcs(
  stops: Stop[],
  tripTitle = 'TripMate-Itinerary',
  eventId?: string,
  startDate?: string,
  planId?: string
): Promise<void> {
  const safeFile = sanitizeFileName(tripTitle);

  if (eventId && !eventId.startsWith('trip-') && eventId !== 'empty-room') {
    try {
      const serverIcs = await tripApi.fetchExportCalendar(eventId, planId);
      if (serverIcs && serverIcs.includes('BEGIN:VCALENDAR')) {
        downloadBlob(new Blob([serverIcs], { type: 'text/calendar;charset=utf-8' }), `${safeFile}.ics`);
        return;
      }
    } catch {
      // Fall back to RFC 5545 client generator below
    }
  }

  const nowStamp = toIcsUtcStamp(new Date());
  const events = stops
    .filter((s) => s.status !== 'SKIPPED_ON_TRIP')
    .map((s, idx) => {
      const { start, end } = parseStopTimes(startDate, s.time, idx);
      return [
        'BEGIN:VEVENT',
        `UID:tripmate-${s.id}-${idx}@tripmate.app`,
        `DTSTAMP:${nowStamp}`,
        `DTSTART:${toIcsUtcStamp(start)}`,
        `DTEND:${toIcsUtcStamp(end)}`,
        `SUMMARY:${s.name.replace(/[,;\r\n]/g, ' ')}`,
        `LOCATION:${(s.address || '').replace(/[,;\r\n]/g, ' ')}`,
        `DESCRIPTION:${`${s.time} - ${s.cost}`.replace(/[\r\n]/g, ' ')}`,
        'END:VEVENT',
      ].join('\r\n');
    })
    .join('\r\n');

  const icsContent = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//TripMate//Itinerary//VI',
    'CALSCALE:GREGORIAN',
    events,
    'END:VCALENDAR',
  ].join('\r\n');

  downloadBlob(new Blob([icsContent], { type: 'text/calendar;charset=utf-8' }), `${safeFile}.ics`);
}

export async function exportItineraryPdf(
  eventIdOrContext?: string | PdfExportContext,
  tripTitle = 'TripMate-Itinerary'
): Promise<PdfExportResult> {
  const ctx: PdfExportContext =
    typeof eventIdOrContext === 'object' && eventIdOrContext !== null
      ? eventIdOrContext
      : { eventId: eventIdOrContext, tripTitle };

  const resolvedTitle = ctx.tripTitle || tripTitle;
  const filename = `TripMate-${sanitizeFileName(resolvedTitle)}.pdf`;
  const eventId = ctx.eventId;
  const snapshotStops = buildSnapshotStops(ctx);

  if (eventId && !eventId.startsWith('trip-') && eventId !== 'empty-room') {
    // 1. Prefer DB-backed PDF when the room already has stored active stops
    try {
      const pdfBlob = await tripApi.fetchExportPdf(eventId, {
        planId: ctx.planId,
        requireStops: snapshotStops.length > 0,
      });
      if (pdfBlob && pdfBlob.size > 0) {
        downloadBlob(pdfBlob, filename);
        return { ok: true, source: 'db', message: 'Đã xuất file PDF lịch trình thành công.' };
      }
    } catch {
      // Fall through to snapshot-based server PDF render
    }

    // 2. Render current on-screen itinerary directly via backend fpdf2 engine
    try {
      const snapshotBlob = await tripApi.fetchExportPdfFromSnapshot(eventId, {
        title: resolvedTitle,
        destination: ctx.destination,
        scope: ctx.scope,
        start_date: ctx.startDate,
        end_date: ctx.endDate,
        duration: ctx.duration,
        version_label: ctx.versionLabel,
        status_label: ctx.statusLabel,
        target_budget: ctx.targetBudget,
        member_names: ctx.memberNames,
        day_themes: ctx.dayThemes,
        stops: snapshotStops,
      });
      if (snapshotBlob && snapshotBlob.size > 0) {
        downloadBlob(snapshotBlob, filename);
        return { ok: true, source: 'snapshot', message: 'Đã xuất file PDF lịch trình thành công.' };
      }
    } catch {
      // Fall through to clean standalone printable document
    }
  }

  // 3. Last resort (demo room or backend offline): clean standalone A4 print view (never raw 3-column screen)
  const opened = openStandalonePrintView(ctx);
  if (opened) {
    return {
      ok: true,
      source: 'print',
      message: 'Đã mở bản in A4 sạch để lưu thành PDF.',
    };
  }
  return {
    ok: false,
    source: 'error',
    message: 'Không thể xuất PDF lúc này. Vui lòng kiểm tra kết nối backend hoặc cho phép mở cửa sổ mới.',
  };
}
