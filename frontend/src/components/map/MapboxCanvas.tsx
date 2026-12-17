import { useState } from 'react';
import { Card } from '../../components/ui/index.ts';
import type { PlanStopResponse } from '../../types/plan.ts';

export interface MapboxCanvasProps {
  stops: PlanStopResponse[];
  activeStopId: string;
  onSelectStop: (stopId: string) => void;
  weatherAlert?: string | null;
}

/**
 * Interactive Mapbox GL / Route Canvas (TASK-215).
 * Matches fe_demo: Icon-only map header (no "Bản đồ" text) & zero bottom status strip.
 */
export function MapboxCanvas({
  stops,
  activeStopId,
  onSelectStop,
  weatherAlert,
}: MapboxCanvasProps) {
  const [zoom, setZoom] = useState(1);

  const validStops = stops.filter((s) => typeof s.lat === 'number' && typeof s.lng === 'number');
  const minLat = Math.min(...validStops.map((s) => s.lat ?? 15.88), 15.87);
  const maxLat = Math.max(...validStops.map((s) => s.lat ?? 15.89), 15.89);
  const minLng = Math.min(...validStops.map((s) => s.lng ?? 108.32), 108.32);
  const maxLng = Math.max(...validStops.map((s) => s.lng ?? 108.35), 108.35);

  const toPoint = (lat: number, lng: number) => {
    const x = ((lng - minLng) / Math.max(maxLng - minLng, 0.01)) * 220 + 40;
    const y = 240 - ((lat - minLat) / Math.max(maxLat - minLat, 0.01)) * 180;
    return { x, y };
  };

  return (
    <Card tone="pure" className="h-full flex flex-col overflow-hidden">
      {/* Icon-only Map Header matching fe_demo */}
      <div className="h-[48px] px-3.5 border-b border-[#e6dfd3] flex items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2">
          <span title="Bản đồ tuyến đường" className="text-[#12305c] inline-flex items-center">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <polygon points="3 6 9 3 15 6 21 3 21 18 15 21 9 18 3 21" />
              <line x1="9" y1="3" x2="9" y2="18" />
              <line x1="15" y1="6" x2="15" y2="21" />
            </svg>
          </span>
          {weatherAlert ? (
            <span className="text-[11px] font-medium text-[#bf5431]">· 🌧️ {weatherAlert}</span>
          ) : (
            <span className="text-[11px] text-[#52606d]">· ☀️ 28°C</span>
          )}
        </div>
      </div>

      <div className="flex-1 min-h-0 relative bg-[#efe9de] overflow-hidden flex items-center justify-center">
        <svg
          viewBox="0 0 300 280"
          className="w-full h-full transition-transform duration-200"
          style={{ transform: `scale(${zoom})` }}
        >
          <rect x="0" y="0" width="300" height="280" fill="#efe9de" />
          <path d="M0 190 Q 150 165 300 205 L 300 280 L 0 280 Z" fill="#d9e6f0" opacity="0.65" />

          {validStops.length > 1 && (
            <polyline
              fill="none"
              stroke="#d99726"
              strokeWidth="3"
              strokeDasharray="6,6"
              points={validStops
                .map((s) => {
                  const pt = toPoint(s.lat ?? 15.88, s.lng ?? 108.33);
                  return `${pt.x},${pt.y}`;
                })
                .join(' ')}
            />
          )}

          {validStops.map((stop, idx) => {
            const pt = toPoint(stop.lat ?? 15.88, stop.lng ?? 108.33);
            const isActive = stop.id === activeStopId;
            const isSkipped = stop.stop_status === 'SKIPPED_ON_TRIP';
            const fill = isSkipped
              ? '#6b7a88'
              : stop.stop_status === 'ADAPTED_ON_TRIP'
              ? '#264e41'
              : isActive
              ? '#bf5431'
              : '#12305c';

            return (
              <g
                key={stop.id}
                onClick={() => onSelectStop(stop.id)}
                className="cursor-pointer"
              >
                <circle
                  cx={pt.x}
                  cy={pt.y}
                  r={isActive ? 14 : 11}
                  fill={fill}
                  stroke="#ffffff"
                  strokeWidth="2.5"
                />
                <text
                  x={pt.x}
                  y={pt.y + 4}
                  textAnchor="middle"
                  fill="#ffffff"
                  fontSize="10"
                  fontWeight="700"
                >
                  {idx + 1}
                </text>
              </g>
            );
          })}
        </svg>

        <div className="absolute top-3 right-3 flex flex-col gap-1.5">
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(1.8, +(z + 0.2).toFixed(1)))}
            title="Phóng to"
            className="w-8 h-8 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] text-[#182230] font-semibold hover:bg-[#f4efe6]"
          >
            +
          </button>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(0.8, +(z - 0.2).toFixed(1)))}
            title="Thu nhỏ"
            className="w-8 h-8 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] text-[#182230] font-semibold hover:bg-[#f4efe6]"
          >
            −
          </button>
          <button
            type="button"
            onClick={() => setZoom(1)}
            title="Xem toàn bộ tuyến đường"
            className="w-8 h-8 rounded-[8px] bg-[#ffffff] border border-[#dfd7c9] text-[#182230] text-[11px] font-semibold hover:bg-[#f4efe6]"
          >
            ↺
          </button>
        </div>
      </div>
    </Card>
  );
}
