import { RISK_META, RISK_ORDER } from '../constants/risk';
import type { AnalyzedRoute } from '../types/routing';
import {
  formatDuration,
  formatLocalDateTimeWithZone,
  formatRouteLabel,
} from '../utils/format';
import { RiskBadge } from './RiskBadge';

interface RouteCardProps {
  route: AnalyzedRoute;
  isRecommended: boolean;
  isSelected: boolean;
  onSelect: () => void;
}

export function RouteCard({
  route,
  isRecommended,
  isSelected,
  onSelect,
}: RouteCardProps) {
  const { summary, miles_by_level, avg_risk } = route;

  const nonZeroLevels = miles_by_level
    ? RISK_ORDER.map((lvl) => ({
        level: lvl,
        miles: miles_by_level[lvl] ?? 0,
        meta: RISK_META[lvl],
      })).filter((entry) => entry.miles > 0)
    : [];

  const totalBarMiles = nonZeroLevels.reduce((acc, item) => acc + item.miles, 0) || summary.distance_mi || 1;

  return (
    <button
      type="button"
      onClick={onSelect}
      className={`route-card${isSelected ? ' selected' : ''}${isRecommended ? ' recommended' : ''}`}
      aria-pressed={isSelected}
    >
      <div className="route-card-top">
        <div className="route-card-title-row">
          <span className="route-title">{formatRouteLabel(route.route_id)}</span>
          {isRecommended && <span className="rec-pill">Recommended</span>}
          {summary.synthesized && (
            <span className="synth-pill">Alternative route</span>
          )}
        </div>
        <RiskBadge level={summary.overall_level} />
      </div>

      <div className="route-metrics">
        <div>
          <span className="metric-label">Distance</span>
          <span className="metric-value">{summary.distance_mi.toFixed(1)} mi</span>
        </div>
        <div>
          <span className="metric-label">Duration</span>
          <span className="metric-value">{formatDuration(summary.duration_s)}</span>
        </div>
        <div>
          <span className="metric-label">Avg risk (0–4)</span>
          <span className="metric-value">
            {avg_risk !== null ? avg_risk.toFixed(2) : '—'}
          </span>
        </div>
      </div>

      <div className="route-arrival">
        <span className="metric-label">Arrival:</span>{' '}
        <span>{formatLocalDateTimeWithZone(summary.eta_iso)}</span>
      </div>

      {miles_by_level ? (
        <div className="risk-bar-wrap" aria-label="Miles by risk level">
          <div className="stacked-risk-bar" role="img" aria-label="Route risk distribution bar">
            {nonZeroLevels.map((item) => (
              <span
                key={item.level}
                className="stacked-risk-segment"
                style={{
                  width: `${(item.miles / totalBarMiles) * 100}%`,
                  backgroundColor: item.meta.color,
                }}
                title={`${item.meta.label}: ${item.miles.toFixed(1)} mi`}
              />
            ))}
          </div>
          <div className="risk-bar-labels">
            {nonZeroLevels.map((item) => (
              <span key={item.level} className="risk-bar-item">
                <span
                  className="risk-dot"
                  style={{ backgroundColor: item.meta.color }}
                  aria-hidden="true"
                />
                <span>
                  {item.meta.label} {item.miles.toFixed(1)} mi
                </span>
              </span>
            ))}
          </div>
        </div>
      ) : (
        <div className="miles-unavailable">
          Live weather unavailable — no risk breakdown
        </div>
      )}
    </button>
  );
}
