import React, { useEffect, useRef } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { Stop } from '../types';
import { ZoomIn, ZoomOut, Maximize2, CloudRain, Sun } from 'lucide-react';

interface MapPanelProps {
  stops: Stop[];
  activeStopId: string;
  setActiveStopId: (id: string) => void;
  weatherAlert?: string | null;
  tripTitle?: string;
  className?: string;
}

export const MapPanel: React.FC<MapPanelProps> = ({
  stops,
  activeStopId,
  setActiveStopId,
  weatherAlert,
  tripTitle = 'Phố Cổ Hội An · 3 ngày 2 đêm',
  className = '',
}) => {
  const mapContainerRef = useRef<HTMLDivElement>(null);
  const mapInstanceRef = useRef<L.Map | null>(null);
  const markersRef = useRef<{ [key: string]: L.Marker }>({});
  const polylineRef = useRef<L.Polyline | null>(null);

  const activeStop = stops.find((s) => s.id === activeStopId) || stops[0];

  useEffect(() => {
    if (!mapContainerRef.current) return;

    if (!mapInstanceRef.current) {
      const map = L.map(mapContainerRef.current, {
        center: [15.8801, 108.3380],
        zoom: 13,
        zoomControl: false,
      });

      L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
        maxZoom: 19,
      }).addTo(map);

      mapInstanceRef.current = map;
    }

    const map = mapInstanceRef.current;

    const ro = new ResizeObserver(() => {
      map.invalidateSize();
    });
    ro.observe(mapContainerRef.current);

    Object.values(markersRef.current).forEach((m) => m.remove());
    markersRef.current = {};
    if (polylineRef.current) {
      polylineRef.current.remove();
    }

    const latlngs: L.LatLngExpression[] = [];

    stops.forEach((stop, index) => {
      if (stop.lat && stop.lng) {
        const isSkipped = stop.status === 'SKIPPED_ON_TRIP';
        const isAdapted = stop.status === 'ADAPTED_ON_TRIP';
        if (!isSkipped) {
          latlngs.push([stop.lat, stop.lng]);
        }

        const isActive = stop.id === activeStopId;
        const pinBg = isSkipped
          ? '#6b7a88'
          : isAdapted
          ? '#264e41'
          : isActive
          ? '#bf5431'
          : '#12305c';
        const pinScale = isActive ? 'scale(1.18)' : 'scale(1)';

        const customIcon = L.divIcon({
          className: 'custom-leaflet-pin',
          html: `
            <div style="
              width: 28px;
              height: 28px;
              background-color: ${pinBg};
              color: #ffffff;
              border-radius: 50%;
              border: 2px solid #ffffff;
              box-shadow: 0 4px 10px rgba(18,48,92,0.32);
              display: flex;
              align-items: center;
              justify-content: center;
              font-family: 'Be Vietnam Pro', system-ui, sans-serif;
              font-size: 11px;
              font-weight: 700;
              opacity: ${isSkipped ? 0.55 : 1};
              text-decoration: ${isSkipped ? 'line-through' : 'none'};
              transform: ${pinScale};
              transition: all 0.25s ease;
              cursor: pointer;
            ">
              ${index + 1}
            </div>
          `,
          iconSize: [28, 28],
          iconAnchor: [14, 14],
        });

        const marker = L.marker([stop.lat, stop.lng], { icon: customIcon })
          .addTo(map)
          .on('click', () => {
            setActiveStopId(stop.id);
          });

        const badgeNote = isSkipped
          ? '<div style="font-size:10px;font-weight:700;color:#bf5431;">Bỏ qua do mưa 15:30</div>'
          : isAdapted
          ? '<div style="font-size:10px;font-weight:700;color:#264e41;">Điểm thích ứng trong nhà (Bản 3)</div>'
          : '';

        marker.bindPopup(`
          <div style="font-family: 'Be Vietnam Pro', system-ui, sans-serif; padding: 4px; max-width: 210px;">
            ${badgeNote}
            <div style="font-size: 10px; font-weight: 700; color: #d99726; text-transform: uppercase;">Trạm ${index + 1} · ${stop.time}</div>
            <div style="font-size: 12px; font-weight: 700; color: #182230; margin-top: 2px;">${stop.name}</div>
            <div style="font-size: 10px; color: #52606d; margin-top: 2px;">${stop.address}</div>
          </div>
        `);

        markersRef.current[stop.id] = marker;
      }
    });

    if (latlngs.length > 1) {
      polylineRef.current = L.polyline(latlngs, {
        color: '#d99726',
        weight: 3.5,
        opacity: 0.85,
        dashArray: '6, 8',
      }).addTo(map);
    }

    return () => {
      ro.disconnect();
    };
  }, [stops, activeStopId]);

  useEffect(() => {
    if (mapInstanceRef.current && activeStop?.lat && activeStop?.lng) {
      mapInstanceRef.current.flyTo([activeStop.lat, activeStop.lng], 14, {
        duration: 0.75,
      });
      const marker = markersRef.current[activeStop.id];
      if (marker) {
        marker.openPopup();
      }
    }
  }, [activeStopId, stops]);

  const handleZoomIn = () => mapInstanceRef.current?.zoomIn();
  const handleZoomOut = () => mapInstanceRef.current?.zoomOut();
  const handleResetView = () => {
    if (mapInstanceRef.current && stops.length > 0) {
      const validStops = stops.filter((s) => s.lat && s.lng);
      if (validStops.length > 0) {
        const bounds = L.latLngBounds(validStops.map((s) => [s.lat, s.lng]));
        mapInstanceRef.current.fitBounds(bounds, { padding: [40, 40] });
      }
    }
  };

  return (
    <div className={`lg:col-span-3 min-h-0 bg-pureWhite rounded-2xl border border-ash flex flex-col overflow-hidden relative ${className}`}>
      <div className="px-4 py-3 border-b border-ash bg-pureWhite flex items-center justify-between gap-2 shrink-0">
        <div>
          <h3 className="text-sm font-semibold text-ink">Bản Đồ Lịch Trình</h3>
          <p className="text-[11px] text-muted font-mono truncate max-w-[220px]" title={tripTitle}>
            {tripTitle}
          </p>
        </div>
        {weatherAlert ? (
          <div className="px-2.5 py-1 rounded-full bg-terracotta/10 border border-terracotta/30 text-[11px] font-semibold text-terracotta flex items-center gap-1 shrink-0">
            <CloudRain className="w-3 h-3" />
            <span>{weatherAlert}</span>
          </div>
        ) : (
          <div className="px-2.5 py-1 rounded-full bg-surface border border-ash text-[11px] font-semibold text-graphite flex items-center gap-1 shrink-0">
            <Sun className="w-3 h-3 text-ochre" />
            <span>28°C · Nắng dịu</span>
          </div>
        )}
      </div>

      <div className="flex-1 min-h-0 relative w-full h-full">
        <div ref={mapContainerRef} className="absolute inset-0 w-full h-full z-0" />

        <div className="absolute top-3 right-3 z-10 flex flex-col gap-1.5 shadow-md">
          <button
            type="button"
            onClick={handleZoomIn}
            className="p-1.5 bg-pureWhite hover:bg-surface text-ink rounded-lg border border-ash transition-colors"
            title="Phóng to"
          >
            <ZoomIn className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={handleZoomOut}
            className="p-1.5 bg-pureWhite hover:bg-surface text-ink rounded-lg border border-ash transition-colors"
            title="Thu nhỏ"
          >
            <ZoomOut className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={handleResetView}
            className="p-1.5 bg-pureWhite hover:bg-surface text-ink rounded-lg border border-ash transition-colors"
            title="Xem toàn bộ tuyến đường"
          >
            <Maximize2 className="w-4 h-4" />
          </button>
        </div>

        {activeStop ? (
          <div className="absolute bottom-3 left-3 right-3 z-10 p-3 bg-pureWhite/95 backdrop-blur-md rounded-xl border border-ash shadow-xl">
            <div className="flex items-start justify-between">
              <div className="min-w-0">
                <span className="text-[10px] font-bold uppercase tracking-wider text-ochre font-mono block">
                  Đang xem Trạm #{stops.findIndex((s) => s.id === activeStop.id) + 1}
                  {activeStop.status === 'SKIPPED_ON_TRIP' ? ' · Đã bỏ qua (Bản 3)' : activeStop.status === 'ADAPTED_ON_TRIP' ? ' · Thích ứng mới (Bản 3)' : ''}
                </span>
                <h5 className={`font-bold text-xs mt-0.5 line-clamp-1 ${activeStop.status === 'SKIPPED_ON_TRIP' ? 'line-through text-terracotta' : 'text-ink'}`}>
                  {activeStop.name}
                </h5>
                <p className="text-[10px] text-muted line-clamp-1 mt-0.5">{activeStop.address}</p>
              </div>
              <span className="text-xs font-mono font-bold text-navy shrink-0 ml-2">
                {activeStop.time.split(/\s*[—-]\s*/)[0]}
              </span>
            </div>
          </div>
        ) : (
          <div className="absolute bottom-3 left-3 right-3 z-10 p-2.5 bg-pureWhite/90 backdrop-blur-md rounded-xl border border-ash shadow-md text-center text-[10px] text-graphite font-mono">
            Đà Nẵng — Hội An · Bản đồ chi tiết hiển thị sau khi nhóm chốt Phương Án Khung
          </div>
        )}
      </div>
    </div>
  );
};
