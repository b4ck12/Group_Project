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

  const activeStop = stops.find((s) => s.id === activeStopId) || stops[0];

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
        center: [15.8801, 108.338],
        zoom: 13,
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

        const marker = L.marker([stop.lat, stop.lng], { icon: customIcon })
          .addTo(map)
          .on('click', () => {
            setActiveStopId(stop.id);
          });

        const gmapsUrl = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(
          `${stop.name} ${stop.address || ''}`.trim()
        )}`;
        const badgeNote = isSkipped
          ? `<div style="font-size:10px;font-weight:700;color:#bf5431;">${escapeHtml(
              locale === 'en' ? 'Skipped · 15:30 Rain' : 'Đã bỏ qua · Mưa 15:30'
            )}</div>`
          : isAdapted
          ? `<div style="font-size:10px;font-weight:700;color:#264e41;">${escapeHtml(
              locale === 'en' ? 'Indoor Swap (v3)' : 'Đổi trong nhà (v3)'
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
    }

    return () => {
      ro.disconnect();
    };
  }, [stops, activeStopId, setActiveStopId, t, locale]);

  const activeLat = activeStop?.lat;
  const activeLng = activeStop?.lng;
  const resolvedActiveId = activeStop?.id;

  useEffect(() => {
    if (mapInstanceRef.current && activeLat && activeLng && resolvedActiveId) {
      mapInstanceRef.current.flyTo([activeLat, activeLng], 14, {
        duration: 0.75,
      });
      const marker = markersRef.current[resolvedActiveId];
      if (marker) {
        marker.openPopup();
      }
    }
  }, [activeLat, activeLng, resolvedActiveId]);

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
            ) : (
              <span className="text-[11px] text-muted inline-flex items-center gap-1 shrink-0">
                · <Sun className="w-3 h-3 text-ochre" /> 28°C
              </span>
            )
          }
        />
        <PaneHeaderControls ctx={dockHeader} />
      </div>

      <div className="flex-1 min-h-0 relative w-full h-full">
        <div ref={mapContainerRef} className="absolute inset-0 w-full h-full z-0" />

        {/* Layer Switcher (Standard Voyager / Satellite) */}
        <div className="absolute top-3 left-3 z-10 flex items-center rounded-[8px] bg-pureWhite/95 border border-[#dfd7c9] p-0.5 shadow-sm">
          <button
            type="button"
            onClick={() => setMapStyle('standard')}
            className={`h-7 px-2.5 rounded-[6px] text-[11.5px] font-medium inline-flex items-center gap-1 transition-colors ${
              mapStyle === 'standard' ? 'bg-navy text-pureWhite' : 'text-ink hover:bg-surface'
            }`}
          >
            <Layers className="w-3 h-3" />
            <span>{t('map.standard')}</span>
          </button>
          <button
            type="button"
            onClick={() => setMapStyle('satellite')}
            className={`h-7 px-2.5 rounded-[6px] text-[11.5px] font-medium transition-colors ${
              mapStyle === 'satellite' ? 'bg-navy text-pureWhite' : 'text-ink hover:bg-surface'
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
