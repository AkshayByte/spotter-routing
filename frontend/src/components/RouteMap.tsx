import mapboxgl from 'mapbox-gl';
import 'mapbox-gl/dist/mapbox-gl.css';
import { useCallback, useEffect, useRef, useState } from 'react';
import { RISK_META } from '../constants/risk';
import type {
  AnalyzedRoute,
  Checkpoint,
  HeatmapGeoJson,
  RiskLevel,
} from '../types/routing';
import { formatLocalDateTimeWithZone, formatRouteLabel } from '../utils/format';

const MAPBOX_TOKEN = import.meta.env.VITE_MAPBOX_TOKEN as string | undefined;
const HEATMAP_SOURCE_ID = 'weather-heatmap-source';
const HEATMAP_LAYER_ID = 'weather-heatmap-layer';
const ROUTES_SOURCE_ID = 'routes-source';
const CHECKPOINTS_SOURCE_ID = 'checkpoints-source';
const SELECTED_ROUTE_COLOR = '#1e3a8a';
const UNSELECTED_ROUTE_COLOR = '#94a3b8';

interface RouteMapProps {
  routes: AnalyzedRoute[];
  recommendedRouteId: string | null;
  selectedRouteId: string | null;
  onSelectRoute: (routeId: string) => void;
  heatmapData?: HeatmapGeoJson;
  heatmapEnabled: boolean;
  onRegisterHourUpdater?: (updater: (hour: number) => void) => void;
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function heatmapColorExpr(prop: string): mapboxgl.ExpressionSpecification {
  return [
    'match',
    ['get', prop],
    0, '#16a34a',
    1, '#eab308',
    2, '#ea580c',
    3, '#dc2626',
    4, '#7e22ce',
    '#16a34a',
  ];
}

function heatmapOpacityExpr(prop: string): mapboxgl.ExpressionSpecification {
  return [
    'match',
    ['get', prop],
    0, 0.14,
    1, 0.36,
    2, 0.52,
    3, 0.66,
    4, 0.78,
    0.14,
  ];
}

function buildRoutesGeoJson(
  routes: AnalyzedRoute[],
  recommendedRouteId: string | null,
  selectedRouteId: string | null,
): GeoJSON.FeatureCollection<GeoJSON.LineString> {
  const ordered = [...routes].sort((a, b) => {
    const aSel = a.route_id === selectedRouteId ? 1 : 0;
    const bSel = b.route_id === selectedRouteId ? 1 : 0;
    return aSel - bSel;
  });

  return {
    type: 'FeatureCollection',
    features: ordered.map((route) => {
      const isSelected = route.route_id === selectedRouteId;
      const isRecommended = route.route_id === recommendedRouteId;
      return {
        type: 'Feature',
        properties: {
          route_id: route.route_id,
          color: isSelected ? SELECTED_ROUTE_COLOR : UNSELECTED_ROUTE_COLOR,
          is_selected: isSelected ? 1 : 0,
          is_recommended: isRecommended ? 1 : 0,
        },
        geometry: {
          type: 'LineString',
          coordinates: route.display_geometry,
        },
      };
    }),
  };
}

function buildCheckpointsGeoJson(
  routes: AnalyzedRoute[],
  selectedRouteId: string | null,
  recommendedRouteId: string | null,
): GeoJSON.FeatureCollection<GeoJSON.Point> {
  const activeId = selectedRouteId ?? recommendedRouteId ?? routes[0]?.route_id ?? null;

  const orderedRoutes = [...routes].sort((a, b) => {
    const aSel = a.route_id === activeId ? 1 : 0;
    const bSel = b.route_id === activeId ? 1 : 0;
    return aSel - bSel;
  });

  return {
    type: 'FeatureCollection',
    features: orderedRoutes.flatMap((route) => {
      const isSelected = route.route_id === activeId ? 1 : 0;
      return route.checkpoints.map((cp: Checkpoint, idx: number) => ({
        type: 'Feature' as const,
        properties: {
          id: `${route.route_id}-${idx}`,
          route_id: route.route_id,
          is_selected: isSelected,
          mile: cp.mile,
          eta: cp.eta,
          wind: cp.wind,
          gust: cp.gust,
          rain: cp.rain,
          snow: cp.snow,
          level: cp.level,
          color: RISK_META[cp.level].color,
          reasons_json: JSON.stringify(cp.reasons),
          forecast_clamped: cp.forecast_clamped,
        },
        geometry: {
          type: 'Point' as const,
          coordinates: [cp.lng, cp.lat],
        },
      }));
    }),
  };
}

function renderCheckpointPopupHtml(props: Record<string, unknown>): string {
  const level = String(props.level || 'LOW') as RiskLevel;
  const meta = RISK_META[level] ?? RISK_META.LOW;
  const mile = Number(props.mile ?? 0);
  const eta = String(props.eta ?? '');
  const wind = Number(props.wind ?? 0);
  const gust = Number(props.gust ?? 0);
  const rain = Number(props.rain ?? 0);
  const snow = Number(props.snow ?? 0);
  const clamped = props.forecast_clamped === true || props.forecast_clamped === 'true';
  const routeLabel = formatRouteLabel(String(props.route_id ?? ''));

  let reasons: string[] = [];
  try {
    const parsed = JSON.parse(String(props.reasons_json ?? '[]'));
    if (Array.isArray(parsed)) {
      reasons = parsed.map(String);
    }
  } catch {
    reasons = [];
  }

  const reasonsHtml =
    reasons.length > 0
      ? `<ul class="popup-reasons">${reasons.map((r) => `<li>${escapeHtml(r)}</li>`).join('')}</ul>`
      : `<p class="popup-muted">No weather escalations</p>`;

  const clampedHtml = clamped
    ? `<div class="popup-clamped">Forecast clamped (using last known)</div>`
    : '';

  return `
    <div class="cp-popup">
      <div class="cp-popup-head">
        <strong>${escapeHtml(routeLabel)} · Mile ${mile.toFixed(1)}</strong>
        <span class="cp-popup-badge" style="background:${meta.bg};color:${meta.text};border:1px solid ${meta.border}">
          ${escapeHtml(meta.label)}
        </span>
      </div>
      ${clampedHtml}
      <div class="cp-popup-eta">ETA: ${escapeHtml(formatLocalDateTimeWithZone(eta))}</div>
      <div class="cp-popup-grid">
        <div><span>Wind</span><strong>${wind.toFixed(1)} mph</strong></div>
        <div><span>Gust</span><strong>${gust.toFixed(1)} mph</strong></div>
        <div><span>Rain</span><strong>${rain.toFixed(2)} in/hr</strong></div>
        <div><span>Snow</span><strong>${snow.toFixed(2)} in/hr</strong></div>
      </div>
      ${reasonsHtml}
    </div>
  `;
}

export function RouteMap({
  routes,
  recommendedRouteId,
  selectedRouteId,
  onSelectRoute,
  heatmapData,
  heatmapEnabled,
  onRegisterHourUpdater,
}: RouteMapProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<mapboxgl.Map | null>(null);
  const popupRef = useRef<mapboxgl.Popup | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const onSelectRouteRef = useRef(onSelectRoute);
  const lastFittedRoutesRef = useRef<AnalyzedRoute[] | null>(null);
  const lastHeatmapDataRef = useRef<HeatmapGeoJson | undefined>(undefined);
  const currentHourRef = useRef(0);

  useEffect(() => {
    onSelectRouteRef.current = onSelectRoute;
  }, [onSelectRoute]);

  const applyHourStyle = useCallback((hour: number) => {
    currentHourRef.current = hour;
    const map = mapRef.current;
    if (!map || !map.getLayer(HEATMAP_LAYER_ID)) return;
    const prop = `r${Math.max(0, Math.min(48, Math.round(hour)))}`;
    map.setLayoutProperty(HEATMAP_LAYER_ID, 'circle-sort-key', ['get', prop]);
    map.setPaintProperty(HEATMAP_LAYER_ID, 'circle-color', heatmapColorExpr(prop));
    map.setPaintProperty(HEATMAP_LAYER_ID, 'circle-opacity', heatmapOpacityExpr(prop));
  }, []);

  useEffect(() => {
    onRegisterHourUpdater?.(applyHourStyle);
  }, [onRegisterHourUpdater, applyHourStyle]);

  // Create Mapbox GL map once on mount; never rebuild on re-render
  useEffect(() => {
    if (!MAPBOX_TOKEN || !containerRef.current || mapRef.current) {
      return;
    }

    mapboxgl.accessToken = MAPBOX_TOKEN;
    const map = new mapboxgl.Map({
      container: containerRef.current,
      style: 'mapbox://styles/mapbox/light-v11',
      center: [-92.5, 37.5],
      zoom: 4.2,
    });
    map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), 'top-right');
    mapRef.current = map;

    map.on('load', () => {
      map.addSource(HEATMAP_SOURCE_ID, {
        type: 'geojson',
        data: { type: 'FeatureCollection', features: [] },
      });

      map.addSource(ROUTES_SOURCE_ID, {
        type: 'geojson',
        data: { type: 'FeatureCollection', features: [] },
      });

      map.addSource(CHECKPOINTS_SOURCE_ID, {
        type: 'geojson',
        data: { type: 'FeatureCollection', features: [] },
      });

      // Blurred circle layer underneath route lines & checkpoints; higher risk sorted on top
      map.addLayer({
        id: HEATMAP_LAYER_ID,
        type: 'circle',
        source: HEATMAP_SOURCE_ID,
        layout: {
          visibility: 'visible',
          'circle-sort-key': ['get', 'r0'],
        },
        paint: {
          'circle-color': heatmapColorExpr('r0'),
          'circle-opacity': heatmapOpacityExpr('r0'),
          'circle-blur': 0.8,
          'circle-radius': [
            'interpolate',
            ['exponential', 2],
            ['zoom'],
            3, 16,
            5, 38,
            7, 92,
            9, 210,
            11, 440,
          ],
        },
      });

      map.addLayer({
        id: 'routes-casing',
        type: 'line',
        source: ROUTES_SOURCE_ID,
        layout: {
          'line-join': 'round',
          'line-cap': 'round',
        },
        paint: {
          'line-color': '#ffffff',
          'line-width': ['case', ['==', ['get', 'is_selected'], 1], 8.5, 0],
          'line-opacity': ['case', ['==', ['get', 'is_selected'], 1], 0.85, 0],
        },
      });

      map.addLayer({
        id: 'routes-line',
        type: 'line',
        source: ROUTES_SOURCE_ID,
        layout: {
          'line-join': 'round',
          'line-cap': 'round',
        },
        paint: {
          'line-color': ['get', 'color'],
          'line-width': ['case', ['==', ['get', 'is_selected'], 1], 5.5, 3.25],
          'line-opacity': ['case', ['==', ['get', 'is_selected'], 1], 0.95, 0.58],
        },
      });

      map.addLayer({
        id: 'checkpoints-circle',
        type: 'circle',
        source: CHECKPOINTS_SOURCE_ID,
        paint: {
          'circle-radius': ['case', ['==', ['get', 'is_selected'], 1], 6.5, 4],
          'circle-color': ['get', 'color'],
          'circle-opacity': ['case', ['==', ['get', 'is_selected'], 1], 0.98, 0.45],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': ['case', ['==', ['get', 'is_selected'], 1], 2, 1],
          'circle-stroke-opacity': ['case', ['==', ['get', 'is_selected'], 1], 1, 0.5],
        },
      });

      map.on('click', 'checkpoints-circle', (e) => {
        const feat = e.features?.[0];
        if (!feat || feat.geometry.type !== 'Point') return;
        const coords = feat.geometry.coordinates as [number, number];
        const html = renderCheckpointPopupHtml(
          (feat.properties ?? {}) as Record<string, unknown>,
        );
        popupRef.current?.remove();
        popupRef.current = new mapboxgl.Popup({ offset: 12, maxWidth: '300px' })
          .setLngLat(coords)
          .setHTML(html)
          .addTo(map);
      });

      map.on('click', 'routes-line', (e) => {
        const routeId = e.features?.[0]?.properties?.route_id;
        if (typeof routeId === 'string') {
          onSelectRouteRef.current(routeId);
        }
      });

      for (const layerId of ['checkpoints-circle', 'routes-line']) {
        map.on('mouseenter', layerId, () => {
          map.getCanvas().style.cursor = 'pointer';
        });
        map.on('mouseleave', layerId, () => {
          map.getCanvas().style.cursor = '';
        });
      }

      setMapReady(true);
    });

    return () => {
      popupRef.current?.remove();
      map.remove();
      mapRef.current = null;
      setMapReady(false);
    };
  }, []);

  // Update route & checkpoint GeoJSON sources via setData
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;

    const routesSource = map.getSource(ROUTES_SOURCE_ID) as
      | mapboxgl.GeoJSONSource
      | undefined;
    const checkpointsSource = map.getSource(CHECKPOINTS_SOURCE_ID) as
      | mapboxgl.GeoJSONSource
      | undefined;
    if (!routesSource || !checkpointsSource) return;

    popupRef.current?.remove();

    routesSource.setData(
      buildRoutesGeoJson(routes, recommendedRouteId, selectedRouteId),
    );
    checkpointsSource.setData(
      buildCheckpointsGeoJson(routes, selectedRouteId, recommendedRouteId),
    );

    if (routes.length > 0 && lastFittedRoutesRef.current !== routes) {
      lastFittedRoutesRef.current = routes;
      const bounds = new mapboxgl.LngLatBounds();
      for (const r of routes) {
        for (const pt of r.display_geometry) {
          bounds.extend(pt);
        }
      }
      if (!bounds.isEmpty()) {
        map.resize();
        map.fitBounds(bounds, {
          padding: { top: 48, right: 48, bottom: 155, left: 48 },
          duration: 600,
        });
      }
    }
  }, [routes, recommendedRouteId, selectedRouteId, mapReady]);

  // Update heatmap GeoJSON source via setData ONLY when new heatmapData arrives
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    if (lastHeatmapDataRef.current === heatmapData) return;
    lastHeatmapDataRef.current = heatmapData;

    const heatmapSource = map.getSource(HEATMAP_SOURCE_ID) as
      | mapboxgl.GeoJSONSource
      | undefined;
    if (!heatmapSource) return;

    heatmapSource.setData(
      heatmapData ?? { type: 'FeatureCollection', features: [] },
    );
    applyHourStyle(0);
  }, [heatmapData, mapReady, applyHourStyle]);

  // Toggle heatmap layer visibility without touching GeoJSON data
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || !map.getLayer(HEATMAP_LAYER_ID)) return;
    map.setLayoutProperty(
      HEATMAP_LAYER_ID,
      'visibility',
      heatmapEnabled ? 'visible' : 'none',
    );
  }, [heatmapEnabled, mapReady]);

  if (!MAPBOX_TOKEN) {
    return (
      <div className="map-fallback">
        <p>
          <strong>Mapbox token missing:</strong> set <code>VITE_MAPBOX_TOKEN</code> in{' '}
          <code>frontend/.env</code> to render the interactive map.
        </p>
      </div>
    );
  }

  return <div ref={containerRef} className="map-canvas" aria-label="Route weather map" />;
}
