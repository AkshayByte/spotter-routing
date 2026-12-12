import { useMutation, useQuery } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ApiError,
  analyzeRoutes,
  fetchHeatmap,
  pingHealth,
} from './api/client';
import { HeatmapControls } from './components/HeatmapControls';
import { RiskLegend } from './components/RiskLegend';
import { RouteForm } from './components/RouteForm';
import { RouteList } from './components/RouteList';
import { RouteMap } from './components/RouteMap';
import type {
  AddressValue,
  HeatmapRequest,
  Scenario,
  SpacingMi,
} from './types/routing';
import {
  defaultNextHourLocalValue,
  localInputToUtcIso,
  toLocationInput,
} from './utils/format';

const GITHUB_REPO_URL = 'https://github.com/AkshayByte/spotter-routing';

export default function App() {
  const [origin, setOrigin] = useState<AddressValue>({ text: 'Chicago, IL' });
  const [destination, setDestination] = useState<AddressValue>({
    text: 'Dallas, TX',
  });
  const [departureLocal, setDepartureLocal] = useState<string>(
    defaultNextHourLocalValue,
  );
  const [loadLb, setLoadLb] = useState<string>('45000');
  const [spacingMi, setSpacingMi] = useState<SpacingMi>(25);
  const [scenario, setScenario] = useState<Scenario>('live');
  const [isFormExpanded, setIsFormExpanded] = useState<boolean>(true);
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null);
  const [elapsedSeconds, setElapsedSeconds] = useState<number>(0);

  const [heatmapInput, setHeatmapInput] = useState<HeatmapRequest | null>(null);
  const [heatmapEnabled, setHeatmapEnabled] = useState<boolean>(true);
  const [heatmapKey, setHeatmapKey] = useState<number>(0);
  const hourUpdaterRef = useRef<((hour: number) => void) | null>(null);
  const bottomPanelRef = useRef<HTMLDivElement>(null);

  // Wake sleeping backend (e.g. Render free tier) on page load
  useEffect(() => {
    const controller = new AbortController();
    void pingHealth(controller.signal).catch(() => {});
    return () => controller.abort();
  }, []);

  const mutation = useMutation({
    mutationFn: analyzeRoutes,
    onSuccess: (res, variables) => {
      setIsFormExpanded(false);
      setSelectedRouteId(res.recommended_route_id ?? res.routes[0]?.route_id ?? null);
      if (res.weather_unavailable) {
        setHeatmapInput(null);
        return;
      }
      setHeatmapKey((k) => k + 1);
      setHeatmapInput({
        geometries: res.routes.map((r) => r.display_geometry),
        max_duration_s: Math.max(
          ...res.routes.map((r) => r.summary.duration_s),
        ),
        load_lb: variables.load_lb,
        departure_iso: variables.departure_iso,
        scenario: variables.scenario,
      });
    },
  });

  const heatmapQuery = useQuery({
    queryKey: ['heatmap', heatmapInput],
    queryFn: ({ signal }) => fetchHeatmap(heatmapInput!, signal),
    enabled: heatmapInput !== null,
    retry: 1,
    staleTime: 10 * 60 * 1000,
  });

  useEffect(() => {
    if (!mutation.isPending) {
      return;
    }
    const startedAt = performance.now();
    const id = window.setInterval(() => {
      setElapsedSeconds((performance.now() - startedAt) / 1000);
    }, 100);
    return () => window.clearInterval(id);
  }, [mutation.isPending]);

  const submitAnalysis = (overrideScenario?: Scenario) => {
    const activeScenario = overrideScenario ?? scenario;
    const parsedLoad = Number(loadLb);
    setElapsedSeconds(0);
    mutation.mutate({
      origin: toLocationInput(origin),
      destination: toLocationInput(destination),
      departure_iso: localInputToUtcIso(departureLocal),
      load_lb: Number.isFinite(parsedLoad) ? parsedLoad : 0,
      spacing_mi: spacingMi,
      scenario: activeScenario,
    });
  };

  const handleTryStormDemo = () => {
    setScenario('storm');
    submitAnalysis('storm');
  };

  const handleRegisterHourUpdater = useCallback(
    (updater: (hour: number) => void) => {
      hourUpdaterRef.current = updater;
    },
    [],
  );

  const handleHourChange = useCallback((hour: number) => {
    hourUpdaterRef.current?.(hour);
  }, []);

  const apiError =
    mutation.error instanceof ApiError ? mutation.error : null;
  const fieldErrors =
    apiError && apiError.status === 422 ? apiError.fieldErrors : {};
  const bannerError =
    mutation.error && (!apiError || apiError.status !== 422)
      ? mutation.error.message
      : null;

  const activeData = mutation.data;
  const effectiveSelectedRouteId =
    selectedRouteId &&
    activeData?.routes.some((r) => r.route_id === selectedRouteId)
      ? selectedRouteId
      : activeData?.recommended_route_id ?? activeData?.routes[0]?.route_id ?? null;

  return (
    <div className="page-frame">
      <header className="top-header">
        <div className="top-header-brand">
          <span className="brand-badge">Spotter</span>
          <div className="top-header-titles">
            <h1>Route Weather</h1>
            <span className="top-header-sub">
              Weather-aware freight corridor &amp; wind-load planner
            </span>
          </div>
        </div>
        <a
          href={GITHUB_REPO_URL}
          target="_blank"
          rel="noreferrer"
          className="header-github-link"
        >
          GitHub ↗
        </a>
      </header>

      <div className="app-shell">
        <aside className="sidebar">
          <div className="sidebar-header-form">
            <RouteForm
              origin={origin}
              destination={destination}
              departureLocal={departureLocal}
              loadLb={loadLb}
              spacingMi={spacingMi}
              scenario={scenario}
              onOriginChange={setOrigin}
              onDestinationChange={setDestination}
              onDepartureLocalChange={setDepartureLocal}
              onLoadLbChange={setLoadLb}
              onSpacingMiChange={setSpacingMi}
              onScenarioChange={setScenario}
              onSubmit={() => submitAnalysis()}
              isSubmitting={mutation.isPending}
              elapsedSeconds={elapsedSeconds}
              fieldErrors={fieldErrors}
              isExpanded={isFormExpanded}
              hasResults={Boolean(activeData)}
              onToggleExpand={() => setIsFormExpanded((prev) => !prev)}
            />
          </div>

          <RouteList
            data={activeData}
            selectedRouteId={effectiveSelectedRouteId}
            onSelectRoute={setSelectedRouteId}
            isLoading={mutation.isPending}
            elapsedSeconds={elapsedSeconds}
            errorMessage={bannerError}
            onTryStormDemo={handleTryStormDemo}
          />
        </aside>

        <main className="map-pane">
          <RouteMap
            routes={activeData?.routes ?? []}
            recommendedRouteId={
              activeData?.weather_unavailable
                ? null
                : activeData?.recommended_route_id ?? null
            }
            selectedRouteId={effectiveSelectedRouteId}
            onSelectRoute={setSelectedRouteId}
            heatmapData={activeData?.weather_unavailable ? undefined : heatmapQuery.data}
            heatmapEnabled={heatmapEnabled}
            onRegisterHourUpdater={handleRegisterHourUpdater}
            bottomPanelRef={bottomPanelRef}
          />

          <div className="legend-overlay">
            <div className="bottom-panel" ref={bottomPanelRef}>
              <HeatmapControls
                key={heatmapKey}
                departureIso={heatmapInput?.departure_iso ?? null}
                hasHeatmap={Boolean(heatmapQuery.data)}
                isLoading={heatmapQuery.isFetching}
                isError={heatmapQuery.isError}
                enabled={heatmapEnabled}
                onToggleEnabled={() => setHeatmapEnabled((prev) => !prev)}
                onHourChange={handleHourChange}
              />
              <RiskLegend
                anyClamped={activeData?.any_forecast_clamped}
                embedded
              />
            </div>
          </div>
        </main>
      </div>
    </div>
  );
}
