import type { AnalyzeResponse } from '../types/routing';
import { formatRouteLabel } from '../utils/format';
import { RouteCard } from './RouteCard';

interface RouteListProps {
  data?: AnalyzeResponse;
  selectedRouteId: string | null;
  onSelectRoute: (routeId: string) => void;
  isLoading: boolean;
  elapsedSeconds: number;
  errorMessage: string | null;
}

export function RouteList({
  data,
  selectedRouteId,
  onSelectRoute,
  isLoading,
  elapsedSeconds,
  errorMessage,
}: RouteListProps) {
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
            <span>
              Fetching routes &amp; hourly weather forecasts… {elapsedSeconds.toFixed(1)}s
            </span>
          </div>
        </div>
        <div className="results-cards" aria-hidden="true">
          {[1, 2, 3].map((n) => (
            <div key={n} className="skeleton-card">
              <div className="skeleton-line wide" />
              <div className="skeleton-line mid" />
              <div className="skeleton-line short" />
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
          <p className="empty-title">Ready to evaluate routes</p>
          <p className="empty-body">
            Enter an origin, destination, departure time, and load weight, then click{' '}
            <strong>Analyze Routes</strong> to compare weather risk across up to 3 driving corridors.
          </p>
        </div>
      </div>
    );
  }

  const allNoTravel =
    !data.weather_unavailable &&
    data.routes.every((r) => (r.miles_by_level?.NO_TRAVEL ?? 0) > 0);

  return (
    <>
      <div className="results-meta">
        {isLoading && (
          <div className="loading-banner" aria-live="polite">
            <span className="spinner" aria-hidden="true" />
            <span>
              Updating routes… {elapsedSeconds.toFixed(1)}s (showing previous results)
            </span>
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
            Forecast unavailable for one or more later checkpoints; using last known forecast hour.
          </div>
        )}

        {data.weather_unavailable ? (
          <div className="state-card warn-banner" role="alert">
            <strong>Weather unavailable:</strong> {data.explanation}
          </div>
        ) : (
          <div className="recommendation-banner">
            <div className="rec-banner-head">
              <span className="rec-pill">Recommended</span>
              <strong>
                {data.recommended_route_id
                  ? formatRouteLabel(data.recommended_route_id)
                  : 'None'}
              </strong>
              {data.scenario === 'storm' && (
                <span className="storm-pill">Demo Storm Active</span>
              )}
            </div>
            <p className="rec-explanation">{data.explanation}</p>
          </div>
        )}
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
