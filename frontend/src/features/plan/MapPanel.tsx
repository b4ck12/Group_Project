import React, { useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import { Stop } from '../../types';
import { ZoomIn, ZoomOut, Maximize2, CloudRain, Sun, Map as MapIcon, Layers } from 'lucide-react';
import { PaneHeaderControls, PaneHeaderTitleGroup } from '../../components/WorkspaceDock';
import type { PaneHeaderContext } from '../../components/workspaceDockUtils';
import { useTranslation } from '../../i18n/context.ts';

interface MapPanelProps {
  stops: Stop[];
  activeStopId: string;
  setActiveStopId: (id: string) => void;
  weatherAlert?: string | null;
  tripTitle?: string;
  dockHeader?: PaneHeaderContext;
  className?: string;
}

const TILE_LAYERS = {
  standard: {
    url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    attribution: '&copy; OpenStreetMap contributors',
    maxZoom: 19,
  },
  satellite: {
    url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    attribution: '&copy; Esri World Imagery',
    maxZoom: 19,
  },
} as const;

function escapeHtml(raw: string): string {
  return String(raw || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

const DEFAULT_VIETNAM_CENTER: [number, number] = [16.0, 106.5];
const DEFAULT_VIETNAM_ZOOM = 5;

function hasValidCoords(lat?: number | null, lng?: number | null): boolean {
  return (
    typeof lat === 'number' &&
    typeof lng === 'number' &&
    Number.isFinite(lat) &&
    Number.isFinite(lng) &&
    Math.abs(lat) <= 90 &&
    Math.abs(lng) <= 180 &&
    (lat !== 0 || lng !== 0)
  );
}

function isMapContainerSized(map: L.Map): boolean {
  try {
    const size = map.getSize();
    return Number.isFinite(size.x) && Number.isFinite(size.y) && size.x > 0 && size.y > 0;
  } catch {
    return false;
  }
}

export const MapPanel: React.FC<MapPanelProps> = ({
  stops,
  activeStopId,
  setActiveStopId,
  weatherAlert,
  tripTitle = 'TripMate',
  dockHeader,
  className = '',
}) => {
  const { t, locale } = useTranslation();
  const [mapStyle, setMapStyle] = useState<'standard' | 'satellite'>('standard');
  const mapContainerRef = useRef<HTMLDivElement>(null);
  const mapInstanceRef = useRef<L.Map | null>(null);
  const tileLayerRef = useRef<L.TileLayer | null>(null);
  const markersRef = useRef<{ [key: string]: L.Marker }>({});
  const polylineRef = useRef<L.Polyline | null>(null);

  // Issue 74: Keep map focused on destination stops rather than origin-city TRANSPORT milestones
  const destinationStops = stops.filter(
    (s) => s.category !== 'TRANSPORT' && hasValidCoords(s.lat, s.lng)
  );
  const explicitActive = stops.find((s) => s.id === activeStopId);
  const activeStop =
    explicitActive && (explicitActive.category !== 'TRANSPORT' || destinationStops.length === 0)
      ? explicitActive
      : destinationStops[0] || stops[0];

  // Cleanup Leaflet map instance on unmount to prevent memory leaks / remount errors
  useEffect(() => {
    return () => {
      if (mapInstanceRef.current) {
        mapInstanceRef.current.remove();
        mapInstanceRef.current = null;
      }
      tileLayerRef.current = null;
      polylineRef.current = null;
      markersRef.current = {};
    };
  }, []);

  // Initialize Leaflet map and switch tile layer when mapStyle changes
  useEffect(() => {
    if (!mapContainerRef.current) return;

    if (!mapInstanceRef.current) {
      mapInstanceRef.current = L.map(mapContainerRef.current, {
        center: DEFAULT_VIETNAM_CENTER,
        zoom: DEFAULT_VIETNAM_ZOOM,
        zoomControl: false,
      });
    }

    const map = mapInstanceRef.current;
    if (tileLayerRef.current) {
      tileLayerRef.current.remove();
    }
    const cfg = TILE_LAYERS[mapStyle];
    tileLayerRef.current = L.tileLayer(cfg.url, {
      attribution: cfg.attribution,
      maxZoom: cfg.maxZoom,
    }).addTo(map);
  }, [mapStyle]);

  // Render markers and route polyline
  useEffect(() => {
    const map = mapInstanceRef.current;
    if (!map || !mapContainerRef.current) return;

    const ro = new ResizeObserver(() => {
      try {
        map.invalidateSize(false);
      } catch {
        // Ignore resize callbacks on detached containers
      }
    });
    ro.observe(mapContainerRef.current);

    Object.values(markersRef.current).forEach((m) => m.remove());
    markersRef.current = {};
    if (polylineRef.current) {
      polylineRef.current.remove();
    }

    const latlngs: L.LatLngExpression[] = [];
    const hasDestinationStops = stops.some(
      (s) => s.category !== 'TRANSPORT' && hasValidCoords(s.lat, s.lng)
    );

    stops.forEach((stop, index) => {
      if (hasValidCoords(stop.lat, stop.lng)) {
        const isSkipped = stop.status === 'SKIPPED_ON_TRIP';
        const isAdapted = stop.status === 'ADAPTED_ON_TRIP';
        const isIntercityTransport = stop.category === 'TRANSPORT';
        if (isIntercityTransport && hasDestinationStops) {
          return;
        }
        if (!isSkipped && !isIntercityTransport) {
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
              transform: ${pinScale};
              opacity: ${isSkipped ? '0.65' : '1'};
              transition: transform 0.2s ease;
            ">
              ${isSkipped ? '✕' : index + 1}
            </div>
          `,
          iconSize: [28, 28],
          iconAnchor: [14, 14],
        });

        const marker = L.marker([stop.lat, stop.lng], {
          icon: customIcon,
          zIndexOffset: isSkipped ? -100 : isActive ? 500 : isAdapted ? 200 : 100,
        })
          .addTo(map)
          .on('click', () => {
            setActiveStopId(stop.id);
          });

        const cleanAddress =
          stop.address && !stop.address.trim().toLowerCase().startsWith('cách điểm gốc')
            ? stop.address.trim()
            : '';
        const gmapsQuery = `${stop.name} ${cleanAddress}`.trim();
        const gmapsUrl = gmapsQuery
          ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(gmapsQuery)}`
          : `https://www.google.com/maps/search/?api=1&query=${stop.lat.toFixed(6)},${stop.lng.toFixed(6)}`;
        const badgeNote = isSkipped
          ? `<div style="font-size:10px;font-weight:700;color:#bf5431;">${escapeHtml(
              locale === 'en' ? 'Replaced / Skipped' : 'Đã thay thế / Bỏ qua'
            )}</div>`
          : isAdapted
          ? `<div style="font-size:10px;font-weight:700;color:#264e41;">${escapeHtml(
              locale === 'en' ? 'Replaced Stop (v3)' : 'Điểm thay thế (v3)'
            )}</div>`
          : '';

        marker.bindPopup(`
          <div style="font-family: 'Be Vietnam Pro', system-ui, sans-serif; padding: 4px; max-width: 220px;">
            ${badgeNote}
            <div style="font-size: 10px; font-weight: 700; color: #d99726; text-transform: uppercase;">${escapeHtml(t('map.stopPrefix'))} ${index + 1} · ${escapeHtml(stop.time)}</div>
            <div style="font-size: 12px; font-weight: 700; color: #182230; margin-top: 2px;">${escapeHtml(stop.name)}</div>
            <div style="font-size: 10px; color: #52606d; margin-top: 2px;">${escapeHtml(stop.address)}</div>
            <a href="${gmapsUrl}" target="_blank" rel="noopener noreferrer" style="display:inline-block;margin-top:6px;font-size:11px;font-weight:600;color:#12305c;text-decoration:underline;">${escapeHtml(t('map.openGoogleMaps'))} ↗</a>
          </div>
        `);

        markersRef.current[stop.id] = marker;
      }
    });

    if (latlngs.length > 1) {
      polylineRef.current = L.polyline(latlngs, {
        color: '#12305c',
        weight: 3.5,
        opacity: 0.85,
        dashArray: '6, 8',
      }).addTo(map);
    } else if (latlngs.length === 0) {
      try {
        map.setView(DEFAULT_VIETNAM_CENTER, DEFAULT_VIETNAM_ZOOM, { animate: false });
      } catch {
        // Ignore if map is hidden/unmounted
      }
    }

    return () => {
      ro.disconnect();
    };
  }, [stops, activeStopId, setActiveStopId, t, locale]);

  const activeLat = activeStop?.lat;
  const activeLng = activeStop?.lng;
  const resolvedActiveId = activeStop?.id;

  useEffect(() => {
    const map = mapInstanceRef.current;
    if (!map || !hasValidCoords(activeLat, activeLng) || !resolvedActiveId) return;
    try {
      map.invalidateSize(false);
      if (isMapContainerSized(map)) {
        map.flyTo([activeLat!, activeLng!], 14, {
          duration: 0.75,
        });
        const marker = markersRef.current[resolvedActiveId];
        if (marker) {
          marker.openPopup();
        }
      } else {
        // Hidden/0x0 container: setView never divides by container size (prevents Leaflet NaN crash)
        map.setView([activeLat!, activeLng!], 14, { animate: false });
      }
    } catch {
      // Guard against Leaflet throwing on zero-sized or transitional containers
    }
  }, [activeLat, activeLng, resolvedActiveId]);

  const handleZoomIn = () => mapInstanceRef.current?.zoomIn();
  const handleZoomOut = () => mapInstanceRef.current?.zoomOut();
  const handleResetView = () => {
    const map = mapInstanceRef.current;
    if (!map) return;
    try {
      map.invalidateSize(false);
      if (stops.length > 0) {
        const destValid = stops.filter(
          (s) => s.category !== 'TRANSPORT' && hasValidCoords(s.lat, s.lng)
        );
        const validStops =
          destValid.length > 0
            ? destValid
            : stops.filter((s) => hasValidCoords(s.lat, s.lng));
        if (validStops.length > 0) {
          if (isMapContainerSized(map)) {
            const bounds = L.latLngBounds(validStops.map((s) => [s.lat, s.lng]));
            map.fitBounds(bounds, { padding: [40, 40] });
          } else {
            map.setView([validStops[0].lat, validStops[0].lng], 14, { animate: false });
          }
          return;
        }
      }
      map.setView(DEFAULT_VIETNAM_CENTER, DEFAULT_VIETNAM_ZOOM, { animate: false });
    } catch {
      // Ignore if container is hidden
    }
  };

  return (
    <div className={`h-full w-full min-h-0 bg-pureWhite flex flex-col overflow-hidden relative ${className}`}>
      {/* Unified 48px Pane Header */}
      <div className="h-[48px] px-3.5 border-b border-ash bg-pureWhite flex items-center justify-between gap-2 shrink-0">
        <PaneHeaderTitleGroup
          ctx={dockHeader}
          title={
            <span className="inline-flex items-center justify-center text-navy" title={tripTitle}>
              <MapIcon className="w-4 h-4" />
            </span>
          }
          badge={
            weatherAlert ? (
              <span className="text-[11px] font-medium text-terracotta inline-flex items-center gap-1 shrink-0">
                · <CloudRain className="w-3 h-3" /> {weatherAlert}
              </span>
            ) : stops.length > 0 ? (
              <span className="text-[11px] text-muted inline-flex items-center gap-1 shrink-0">
                · <Sun className="w-3 h-3 text-ochre" /> {stops.length}{' '}
                {locale === 'en' ? 'stops' : 'điểm dừng'}
              </span>
            ) : (
              <span className="text-[11px] text-muted inline-flex items-center gap-1 shrink-0">
                · {locale === 'en' ? 'Overview' : 'Tổng quan'}
              </span>
            )
          }
        />
        <PaneHeaderControls ctx={dockHeader} />
      </div>

      <div className="flex-1 min-h-0 relative w-full h-full">
        <div ref={mapContainerRef} className="absolute inset-0 w-full h-full z-0" />

        {stops.length === 0 && (
          <div className="pointer-events-none absolute inset-x-3 bottom-3 z-10 flex justify-center">
            <div className="bg-pureWhite/95 backdrop-blur-xs border border-[#dfd7c9] rounded-[10px] px-3.5 py-2 shadow-sm text-center max-w-xs">
              <p className="text-[12px] font-medium text-ink">
                {locale === 'en' ? 'No itinerary stops pinned yet' : 'Chưa có điểm dừng trên bản đồ'}
              </p>
              <p className="text-[11px] text-muted mt-0.5">
                {locale === 'en'
                  ? 'Pinned venues and route clustering will appear once the group drafts stops.'
                  : 'Các điểm đến và tuyến di chuyển sẽ tự động hiển thị sau khi nhóm chốt lịch trình.'}
              </p>
            </div>
          </div>
        )}

        {/* Layer Switcher (Standard Voyager / Satellite) */}
        <div className="absolute top-3 left-3 z-10 inline-flex items-center overflow-hidden rounded-[8px] bg-pureWhite border border-[#dfd7c9] divide-x divide-ash">
          <button
            type="button"
            onClick={() => setMapStyle('standard')}
            className={`h-8 px-3 text-[12px] font-medium inline-flex items-center gap-1.5 transition-colors ${
              mapStyle === 'standard' ? 'bg-navy text-pureWhite' : 'text-ink hover:bg-canvas'
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            <span>{t('map.standard')}</span>
          </button>
          <button
            type="button"
            onClick={() => setMapStyle('satellite')}
            className={`h-8 px-3 text-[12px] font-medium transition-colors ${
              mapStyle === 'satellite' ? 'bg-navy text-pureWhite' : 'text-ink hover:bg-canvas'
            }`}
          >
            {t('map.satellite')}
          </button>
        </div>

        {/* Zoom & Fit Controls */}
        <div className="absolute top-3 right-3 z-10 flex flex-col gap-1.5">
          <button
            type="button"
            onClick={handleZoomIn}
            className="p-1.5 bg-pureWhite hover:bg-surface text-ink rounded-[7px] border border-[#dfd7c9] transition-colors"
            title={t('map.zoomIn')}
          >
            <ZoomIn className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={handleZoomOut}
            className="p-1.5 bg-pureWhite hover:bg-surface text-ink rounded-[7px] border border-[#dfd7c9] transition-colors"
            title={t('map.zoomOut')}
          >
            <ZoomOut className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={handleResetView}
            className="p-1.5 bg-pureWhite hover:bg-surface text-ink rounded-[7px] border border-[#dfd7c9] transition-colors"
            title={t('map.fitRoute')}
          >
            <Maximize2 className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>
  );
};
