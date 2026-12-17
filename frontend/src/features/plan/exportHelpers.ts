import type { Stop } from '../../types';

export function exportItineraryIcs(stops: Stop[], tripTitle = 'TripMate-Itinerary'): void {
  const events = stops
    .filter((s) => s.status !== 'SKIPPED_ON_TRIP')
    .map((s, idx) =>
      [
        'BEGIN:VEVENT',
        `UID:tripmate-${s.id}-${idx}@tripmate.app`,
        `SUMMARY:${s.name.replace(/[,;]/g, ' ')}`,
        `LOCATION:${s.address.replace(/[,;]/g, ' ')}`,
        `DESCRIPTION:${s.time} - ${s.cost}`,
        'END:VEVENT',
      ].join('\r\n')
    )
    .join('\r\n');

  const icsContent = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//TripMate//Itinerary//VI',
    events,
    'END:VCALENDAR',
  ].join('\r\n');

  const safeFile = tripTitle
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-zA-Z0-9]+/g, '-')
    .replace(/^-|-$/g, '') || 'TripMate-Itinerary';

  const blob = new Blob([icsContent], { type: 'text/calendar;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${safeFile}.ics`;
  a.click();
  URL.revokeObjectURL(url);
}

export function exportItineraryPdf(): void {
  window.print();
}
