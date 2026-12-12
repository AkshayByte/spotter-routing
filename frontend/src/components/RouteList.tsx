import type { AnalyzeResponse } from '../types/routing';
import {
  formatDuration,
  formatLocalDateTimeWithZone,
  formatRouteLabel,
} from '../utils/format';
import { RiskBadge } from './RiskBadge';
import { RouteCard } from './RouteCard';

interface RouteListProps {
  data?: AnalyzeResponse;
  selectedRouteId: string | null;
  onSelectRoute: (routeId: string) => void;
  isLoading: boolean;
  elapsedSeconds: number;
  errorMessage: string | null;
  onTryStormDemo: () => void;
}

export function RouteList({
  data,
  selectedRouteId,
  onSelectRoute,
  isLoading,
  elapsedSeconds,
  errorMessage,
  onTryStormDemo,
}: RouteListProps) {
  const showWakeNote = elapsedSeconds >= 8;

  if (errorMessage && !data) {
    return (
      <div className="results-meta">
        <div className="state-card error-banner" role="alert">
          <strong>Analysis failed:</strong> {errorMessage}
        </div>
      </div>
    );
  }

  if (isLoading && !data) {
    return (
      <>
        <div className="results-meta" aria-live="polite">
          <div className="loading-banner">
            <span className="spinner" aria-hidden="true" />
            <div className="loading-copy">
              <span>
                Fetching routes &amp; hourly weather… {elapsedSeconds.toFixed(1)}s
              </span>
              {showWakeNote && (
                <span className="loading-wake-note">
                  Waking the server, this can take a minute.
                </span>
              )}
            </div>
          </div>
        </div>
        <div className="results-cards" aria-hidden="true">
          {[1, 2, 3].map((n) => (
            <div key={n} className="skeleton-card">
              <div className="skeleton-row">
                <div className="skeleton-line mid" />
                <div className="skeleton-pill" />
              </div>
              <div className="skeleton-line wide" />
              <div className="skeleton-bar" />
            </div>
          ))}
        </div>
      </>
    );
  }

  if (!data) {
    return (
      <div className="results-meta">
        <div className="state-card empty-state">
          <p className="empty-title">Compare routes against weather &amp; load rules</p>
          <p className="empty-body">
            Run an analysis to score up to three corridors across wind, rain, snow, and truck
            weight thresholds.
          </p>
          <button
            type="button"
            className="demo-cta-btn"
            onClick={onTryStormDemo}
            disabled={isLoading}
          >
            Try the storm demo
          </button>
        </div>
      </div>
    );
  }

  const allNoTravel =
    !data.weather_unavailable &&
    data.routes.every((r) => (r.miles_by_level?.NO_TRAVEL ?? 0) > 0);

  const recommendedRoute = data.recommended_route_id
    ? data.routes.find((r) => r.route_id === data.recommended_route_id) ?? null
    : null;

  return (
    <>
      <div className="results-meta">
        {isLoading && (
          <div className="loading-banner" aria-live="polite">
            <span className="spinner" aria-hidden="true" />
            <div className="loading-copy">
              <span>
                Updating routes… {elapsedSeconds.toFixed(1)}s (previous results shown)
              </span>
              {showWakeNote && (
                <span className="loading-wake-note">
                  Waking the server, this can take a minute.
                </span>
              )}
            </div>
          </div>
        )}

        {errorMessage && (
          <div className="state-card error-banner" role="alert">
            <strong>Update failed:</strong> {errorMessage}
          </div>
        )}

        {allNoTravel && (
          <div className="state-card warn-banner" role="alert">
            All available routes cross <strong>No Travel</strong> conditions. Consider delaying departure.
          </div>
        )}

        {data.any_forecast_clamped && (
          <div className="state-card warn-banner">
            Forecast unavailable for later checkpoints; using last known forecast hour.
          </div>
        )}

        {data.weather_unavailable ? (
          <div className="state-card warn-banner" role="alert">
            <strong>Weather unavailable:</strong> {data.explanation}
          </div>
        ) : recommendedRoute ? (
          <section className="recommendation-card" aria-label="Recommended route">
            <div className="rec-card-header">
              <div className="rec-title-group">
                <span className="rec-pill">Recommended</span>
                <h2 className="rec-route-name">
                  {formatRouteLabel(recommendedRoute.route_id)}
                </h2>
                {data.scenario === 'storm' && (
                  <span className="scenario-pill">Demo storm</span>
                )}
              </div>
              <RiskBadge level={recommendedRoute.summary.overall_level} />
            </div>

            <div className="rec-meta-row">
              <span>
                <strong>Duration:</strong>{' '}
                {formatDuration(recommendedRoute.summary.duration_s)}
              </span>
              <span>
                <strong>Arrival:</strong>{' '}
                {formatLocalDateTimeWithZone(recommendedRoute.summary.eta_iso)}
              </span>
            </div>

            <p className="rec-explanation">{data.explanation}</p>
          </section>
        ) : null}
      </div>

      <div className="results-cards">
        <div className="route-cards-list">
          {data.routes.map((route) => (
            <RouteCard
              key={route.route_id}
              route={route}
              isRecommended={
                !data.weather_unavailable &&
                route.route_id === data.recommended_route_id
              }
              isSelected={route.route_id === selectedRouteId}
              onSelect={() => onSelectRoute(route.route_id)}
            />
          ))}
        </div>
      </div>
    </>
  );
}
