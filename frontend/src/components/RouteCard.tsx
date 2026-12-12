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
          {summary.synthesized && <span className="synth-pill">Alt via</span>}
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
        <div className="miles-breakdown" aria-label="Miles by risk level">
          {RISK_ORDER.map((lvl) => {
            const miles = miles_by_level[lvl] ?? 0;
            const meta = RISK_META[lvl];
            return (
              <span
                key={lvl}
                className={`miles-chip${miles === 0 ? ' muted' : ''}`}
                style={{ borderColor: miles > 0 ? meta.border : undefined }}
              >
                <span
                  className="risk-dot"
                  style={{ backgroundColor: meta.color }}
                  aria-hidden="true"
                />
                <span>
                  {meta.label}: {miles.toFixed(1)} mi
                </span>
              </span>
            );
          })}
        </div>
      ) : (
        <div className="miles-unavailable">
          Live weather unavailable — no risk breakdown
        </div>
      )}
    </button>
  );
}
