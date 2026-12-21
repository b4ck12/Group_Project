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
  const match = (timeStr || '').match(/(\d{1,2}):(\d{2})(?:\s*[-–]\s*(\d{1,2}):(\d{2}))?/);
  const startHour = match ? Number(match[1]) : 9 + index * 2;
  const startMin = match ? Number(match[2]) : 0;
  const endHour = match && match[3] ? Number(match[3]) : startHour + 1;
  const endMin = match && match[4] ? Number(match[4]) : startMin + 30;

  const base = baseDate && /^\d{4}-\d{2}-\d{2}/.test(baseDate)
    ? new Date(`${baseDate.slice(0, 10)}T00:00:00Z`)
    : new Date();

  const start = new Date(base);
  start.setUTCHours(startHour, startMin, 0, 0);
  const end = new Date(base);
  end.setUTCHours(endHour, endMin, 0, 0);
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
  URL.revokeObjectURL(url);
}

export async function exportItineraryIcs(
  stops: Stop[],
  tripTitle = 'TripMate-Itinerary',
  eventId?: string,
  startDate?: string
): Promise<void> {
  const safeFile = sanitizeFileName(tripTitle);

  if (eventId && !eventId.startsWith('trip-') && eventId !== 'empty-room') {
    try {
      const serverIcs = await tripApi.fetchExportCalendar(eventId);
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
  eventId?: string,
  tripTitle = 'TripMate-Itinerary'
): Promise<void> {
  if (eventId && !eventId.startsWith('trip-') && eventId !== 'empty-room') {
    try {
      const pdfBlob = await tripApi.fetchExportPdf(eventId);
      if (pdfBlob && pdfBlob.size > 0) {
        downloadBlob(pdfBlob, `${sanitizeFileName(tripTitle)}.pdf`);
        return;
      }
    } catch {
      // Fall back to browser print dialog if WeasyPrint isn't available on server
    }
  }
  window.print();
}
