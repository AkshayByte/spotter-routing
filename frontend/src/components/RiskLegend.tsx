import { useState } from 'react';
import { RISK_META, RISK_ORDER } from '../constants/risk';

interface RiskLegendProps {
  anyClamped?: boolean;
  embedded?: boolean;
}

export function RiskLegend({ anyClamped, embedded }: RiskLegendProps) {
  // Collapsed by default on all viewports to keep the map unobstructed
  const [expanded, setExpanded] = useState<boolean>(false);

  return (
    <section
      className={embedded ? 'legend-section' : 'legend-card'}
      aria-label="Risk level legend"
    >
      <div className="legend-header">
        <button
          type="button"
          className="legend-toggle"
          aria-expanded={expanded}
          onClick={() => setExpanded((prev) => !prev)}
        >
          <span className="legend-title">Risk Legend</span>
          <span className="legend-chevron" aria-hidden="true">
            {expanded ? 'Hide ▾' : 'Show ▸'}
          </span>
        </button>
        {anyClamped && (
          <span className="clamped-badge">
            Forecast clamped (using last known)
          </span>
        )}
      </div>
      {expanded && (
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
      )}
    </section>
  );
}
