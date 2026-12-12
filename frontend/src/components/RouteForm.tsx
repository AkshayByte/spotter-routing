import type { AddressValue, Scenario, SpacingMi } from '../types/routing';
import { formatLocalDateTimeWithZone, localInputToUtcIso } from '../utils/format';
import { AddressAutocomplete } from './AddressAutocomplete';

const LOAD_PRESETS: readonly { label: string; value: number }[] = [
  { label: '10k', value: 10_000 },
  { label: '30k', value: 30_000 },
  { label: '45k', value: 45_000 },
  { label: '80k', value: 80_000 },
];

const SPACING_OPTIONS: readonly SpacingMi[] = [10, 25, 50];

interface RouteFormProps {
  origin: AddressValue;
  destination: AddressValue;
  departureLocal: string;
  loadLb: string;
  spacingMi: SpacingMi;
  scenario: Scenario;
  onOriginChange: (v: AddressValue) => void;
  onDestinationChange: (v: AddressValue) => void;
  onDepartureLocalChange: (v: string) => void;
  onLoadLbChange: (v: string) => void;
  onSpacingMiChange: (v: SpacingMi) => void;
  onScenarioChange: (v: Scenario) => void;
  onSubmit: () => void;
  isSubmitting: boolean;
  elapsedSeconds: number;
  fieldErrors: Record<string, string[]>;
  isExpanded: boolean;
  hasResults: boolean;
  onToggleExpand: () => void;
}

export function RouteForm({
  origin,
  destination,
  departureLocal,
  loadLb,
  spacingMi,
  scenario,
  onOriginChange,
  onDestinationChange,
  onDepartureLocalChange,
  onLoadLbChange,
  onSpacingMiChange,
  onScenarioChange,
  onSubmit,
  isSubmitting,
  elapsedSeconds,
  fieldErrors,
  isExpanded,
  hasResults,
  onToggleExpand,
}: RouteFormProps) {
  const numericLoad = Number(loadLb);
  const nonFieldError = fieldErrors.non_field_errors?.[0];

  if (!isExpanded && hasResults) {
    const depText = formatLocalDateTimeWithZone(localInputToUtcIso(departureLocal));
    const loadText = Number.isFinite(numericLoad)
      ? `${numericLoad.toLocaleString()} lb`
      : `${loadLb} lb`;
    return (
      <div className="trip-summary-bar" aria-label="Active trip summary">
        <div className="trip-summary-text" title={`${origin.text} → ${destination.text}`}>
          <strong>{origin.text}</strong>
          <span aria-hidden="true"> → </span>
          <strong>{destination.text}</strong>
          <span className="trip-summary-meta">
            {' '}· {depText} · {loadText} · {spacingMi} mi
            {scenario === 'storm' ? ' · Demo storm' : ''}
          </span>
        </div>
        <button
          type="button"
          className="edit-trip-btn"
          onClick={onToggleExpand}
          aria-expanded={false}
        >
          Edit
        </button>
      </div>
    );
  }

  const handleFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSubmit();
  };

  return (
    <form className="route-form" onSubmit={handleFormSubmit} noValidate>
      {hasResults && (
        <div className="form-collapse-row">
          <span className="form-section-title">Trip Parameters</span>
          <button
            type="button"
            className="edit-trip-btn"
            onClick={onToggleExpand}
            aria-expanded={true}
          >
            Collapse
          </button>
        </div>
      )}

      <div className="form-two-col">
        <AddressAutocomplete
          label="Origin"
          value={origin}
          onChange={onOriginChange}
          placeholder="e.g. Chicago, IL"
          error={fieldErrors.origin?.[0]}
          disabled={isSubmitting}
        />

        <AddressAutocomplete
          label="Destination"
          value={destination}
          onChange={onDestinationChange}
          placeholder="e.g. Dallas, TX"
          error={fieldErrors.destination?.[0]}
          disabled={isSubmitting}
        />
      </div>

      <div className="field">
        <label className="field-label" htmlFor="departure-input">
          Departure (local time)
        </label>
        <input
          id="departure-input"
          type="datetime-local"
          className={`text-input${fieldErrors.departure_iso ? ' input-error' : ''}`}
          value={departureLocal}
          disabled={isSubmitting}
          onChange={(e) => onDepartureLocalChange(e.target.value)}
        />
        {fieldErrors.departure_iso && (
          <p className="field-error">{fieldErrors.departure_iso[0]}</p>
        )}
      </div>

      <div className="field">
        <div className="field-header-row">
          <label className="field-label" htmlFor="load-input">
            Load Weight (lb)
          </label>
          <div className="preset-group" role="group" aria-label="Load weight presets">
            {LOAD_PRESETS.map((preset) => (
              <button
                key={preset.value}
                type="button"
                disabled={isSubmitting}
                className={`chip-btn${numericLoad === preset.value ? ' active' : ''}`}
                onClick={() => onLoadLbChange(String(preset.value))}
              >
                {preset.label}
              </button>
            ))}
          </div>
        </div>
        <input
          id="load-input"
          type="number"
          min={1}
          max={200000}
          step={500}
          className={`text-input${fieldErrors.load_lb ? ' input-error' : ''}`}
          value={loadLb}
          disabled={isSubmitting}
          onChange={(e) => onLoadLbChange(e.target.value)}
        />
        {fieldErrors.load_lb && (
          <p className="field-error">{fieldErrors.load_lb[0]}</p>
        )}
      </div>

      <div className="field-row-split">
        <div className="field">
          <span className="field-label">Spacing</span>
          <div className="segmented" role="group" aria-label="Checkpoint spacing in miles">
            {SPACING_OPTIONS.map((opt) => (
              <button
                key={opt}
                type="button"
                disabled={isSubmitting}
                className={`seg-btn${spacingMi === opt ? ' active' : ''}`}
                onClick={() => onSpacingMiChange(opt)}
              >
                {opt} mi
              </button>
            ))}
          </div>
          {fieldErrors.spacing_mi && (
            <p className="field-error">{fieldErrors.spacing_mi[0]}</p>
          )}
        </div>

        <div className="field">
          <span className="field-label">Scenario</span>
          <label className="switch-row">
            <input
              type="checkbox"
              checked={scenario === 'storm'}
              disabled={isSubmitting}
              onChange={(e) =>
                onScenarioChange(e.target.checked ? 'storm' : 'live')
              }
            />
            <span className="switch-track" aria-hidden="true">
              <span className="switch-thumb" />
            </span>
            <span className="switch-text">Demo storm</span>
          </label>
        </div>
      </div>

      {nonFieldError && (
        <div className="state-card error-banner" role="alert">
          {nonFieldError}
        </div>
      )}

      <button type="submit" className="submit-btn" disabled={isSubmitting}>
        {isSubmitting
          ? `Analyzing routes… ${elapsedSeconds.toFixed(1)}s`
          : 'Analyze Routes'}
      </button>
    </form>
  );
}
