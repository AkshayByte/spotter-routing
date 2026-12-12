import type { OverallRiskLevel, RiskLevel } from '../types/routing';

export interface RiskVisualMeta {
  level: OverallRiskLevel;
  label: string;
  color: string;
  bg: string;
  border: string;
  text: string;
  summary: string;
}

export const RISK_ORDER: readonly RiskLevel[] = [
  'LOW',
  'MODERATE',
  'HIGH',
  'SEVERE',
  'NO_TRAVEL',
];

export const UNKNOWN_RISK_META: RiskVisualMeta = {
  level: 'UNKNOWN',
  label: 'Weather Unavailable',
  color: '#64748b',
  bg: '#f1f5f9',
  border: '#cbd5e1',
  text: '#475569',
  summary: 'Live weather forecast unavailable',
};

export const RISK_META: Record<RiskLevel, RiskVisualMeta> = {
  LOW: {
    level: 'LOW',
    label: 'Low',
    color: '#16a34a',
    bg: '#dcfce7',
    border: '#86efac',
    text: '#166534',
    summary: 'Wind <25 mph, rain <0.10", snow <0.5"',
  },
  MODERATE: {
    level: 'MODERATE',
    label: 'Moderate',
    color: '#ca8a04',
    bg: '#fef9c3',
    border: '#fde047',
    text: '#854d0e',
    summary: 'Wind 25–34, rain 0.10–0.24", snow 0.5–0.9"',
  },
  HIGH: {
    level: 'HIGH',
    label: 'High',
    color: '#ea580c',
    bg: '#ffedd5',
    border: '#fdba74',
    text: '#9a3412',
    summary: 'Wind 35–44, rain 0.25–0.49", snow 1.0–1.9"',
  },
  SEVERE: {
    level: 'SEVERE',
    label: 'Severe',
    color: '#dc2626',
    bg: '#fee2e2',
    border: '#fca5a5',
    text: '#991b1b',
    summary: 'Wind 45–54 (or 35–44 + >40k lb), rain 0.50–1.00", snow 2.0–3.0"',
  },
  NO_TRAVEL: {
    level: 'NO_TRAVEL',
    label: 'No Travel',
    color: '#7e22ce',
    bg: '#f3e8ff',
    border: '#d8b4fe',
    text: '#581c87',
    summary: 'Wind ≥55 (or 45–54 + >30k lb), rain >1.00", snow >3.0"',
  },
};

export function getRiskMeta(level: OverallRiskLevel): RiskVisualMeta {
  if (level === 'UNKNOWN') return UNKNOWN_RISK_META;
  return RISK_META[level] ?? UNKNOWN_RISK_META;
}
