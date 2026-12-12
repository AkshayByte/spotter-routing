import { RISK_META, RISK_ORDER } from '../constants/risk';

interface RiskLegendProps {
  anyClamped?: boolean;
}

export function RiskLegend({ anyClamped }: RiskLegendProps) {
  return (
    <section className="legend-card" aria-label="Risk level legend">
      <div className="legend-header">
        <span className="legend-title">Weather Risk Legend</span>
        {anyClamped && (
          <span className="clamped-badge">
            Forecast clamped (using last known)
          </span>
        )}
      </div>
      <div className="legend-items">
        {RISK_ORDER.map((lvl) => {
          const meta = RISK_META[lvl];
          return (
            <div key={lvl} className="legend-item" title={meta.summary}>
              <span
                className="risk-dot"
                style={{ backgroundColor: meta.color }}
                aria-hidden="true"
              />
              <span className="legend-label">{meta.label}</span>
              <span className="legend-hint">{meta.summary}</span>
            </div>
          );
        })}
      </div>
    </section>
  );
}
