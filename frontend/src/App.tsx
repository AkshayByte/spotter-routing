import { useMutation } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { ApiError, analyzeRoutes } from './api/client';
import { RiskLegend } from './components/RiskLegend';
import { RouteForm } from './components/RouteForm';
import { RouteList } from './components/RouteList';
import { RouteMap } from './components/RouteMap';
import type { AddressValue, Scenario, SpacingMi } from './types/routing';
import {
  defaultNextHourLocalValue,
  localInputToUtcIso,
  toLocationInput,
} from './utils/format';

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
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null);
  const [elapsedSeconds, setElapsedSeconds] = useState<number>(0);

  const mutation = useMutation({
    mutationFn: analyzeRoutes,
    onSuccess: (res) => {
      setSelectedRouteId(res.recommended_route_id);
    },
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

  const handleAnalyze = () => {
    const parsedLoad = Number(loadLb);
    setElapsedSeconds(0);
    mutation.mutate({
      origin: toLocationInput(origin),
      destination: toLocationInput(destination),
      departure_iso: localInputToUtcIso(departureLocal),
      load_lb: Number.isFinite(parsedLoad) ? parsedLoad : 0,
      spacing_mi: spacingMi,
      scenario,
    });
  };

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
      : activeData?.recommended_route_id ?? null;

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-header-form">
          <header className="app-header">
            <div className="brand-row">
              <span className="brand-badge">Spotter</span>
              <h1>Route Weather Risk</h1>
            </div>
            <p className="brand-sub">
              Compare weather severity &amp; wind-load rules across alternative truck corridors.
            </p>
          </header>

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
            onSubmit={handleAnalyze}
            isSubmitting={mutation.isPending}
            elapsedSeconds={elapsedSeconds}
            fieldErrors={fieldErrors}
          />
        </div>

        <RouteList
          data={activeData}
          selectedRouteId={effectiveSelectedRouteId}
          onSelectRoute={setSelectedRouteId}
          isLoading={mutation.isPending}
          elapsedSeconds={elapsedSeconds}
          errorMessage={bannerError}
        />
      </aside>

      <main className="map-pane">
        <RouteMap
          routes={activeData?.routes ?? []}
          recommendedRouteId={activeData?.recommended_route_id ?? null}
          selectedRouteId={effectiveSelectedRouteId}
          onSelectRoute={setSelectedRouteId}
        />
        <div className="legend-overlay">
          <RiskLegend anyClamped={activeData?.any_forecast_clamped} />
        </div>
      </main>
    </div>
  );
}
