import { RISK_META } from '../constants/risk';
import type { RiskLevel } from '../types/routing';

interface RiskBadgeProps {
  level: RiskLevel;
  suffix?: string;
}

export function RiskBadge({ level, suffix }: RiskBadgeProps) {
  const meta = RISK_META[level];
  return (
    <span
      className="risk-badge"
      style={{
        backgroundColor: meta.bg,
        borderColor: meta.border,
        color: meta.text,
      }}
    >
      <span className="risk-dot" style={{ backgroundColor: meta.color }} aria-hidden="true" />
      <span>
        {meta.label}
        {suffix ? ` ${suffix}` : ''}
      </span>
    </span>
  );
}
