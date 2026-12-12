import { getRiskMeta } from '../constants/risk';
import type { OverallRiskLevel } from '../types/routing';

interface RiskBadgeProps {
  level: OverallRiskLevel;
  suffix?: string;
}

export function RiskBadge({ level, suffix }: RiskBadgeProps) {
  const meta = getRiskMeta(level);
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
