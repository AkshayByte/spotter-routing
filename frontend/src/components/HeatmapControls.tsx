import { useEffect, useRef, useState } from 'react';
import { formatLocalDateTimeWithZone } from '../utils/format';

interface HeatmapControlsProps {
  departureIso: string | null;
  hasHeatmap: boolean;
  isLoading: boolean;
  isError: boolean;
  enabled: boolean;
  onToggleEnabled: () => void;
  onHourChange: (hour: number) => void;
}

function formatHourClock(departureIso: string | null, hour: number): string {
  if (!departureIso) return `+${hour}h`;
  const base = new Date(departureIso);
  if (Number.isNaN(base.getTime())) return `+${hour}h`;
  const target = new Date(base.getTime() + hour * 3600 * 1000);
  return `+${hour}h · ${formatLocalDateTimeWithZone(target.toISOString())}`;
}

export function HeatmapControls({
  departureIso,
  hasHeatmap,
  isLoading,
  isError,
  enabled,
  onToggleEnabled,
  onHourChange,
}: HeatmapControlsProps) {
  const [isPlaying, setIsPlaying] = useState(false);
  const hourRef = useRef(0);
  const sliderRef = useRef<HTMLInputElement>(null);
  const clockRef = useRef<HTMLSpanElement>(null);
  const onHourChangeRef = useRef(onHourChange);
  const departureIsoRef = useRef(departureIso);

  useEffect(() => {
    onHourChangeRef.current = onHourChange;
  }, [onHourChange]);

  useEffect(() => {
    departureIsoRef.current = departureIso;
  }, [departureIso]);

  // Reset hour to 0 imperatively when a new departure/heatmap loads
  useEffect(() => {
    hourRef.current = 0;
    if (sliderRef.current) {
      sliderRef.current.value = '0';
    }
    if (clockRef.current) {
      clockRef.current.textContent = formatHourClock(departureIso, 0);
    }
  }, [departureIso, hasHeatmap]);

  useEffect(() => {
    if (!isPlaying || !hasHeatmap || !enabled) {
      return;
    }

    let rafId = 0;
    let lastStepAt = performance.now();
    const STEP_MS = 180;

    const tick = (now: number) => {
      if (now - lastStepAt >= STEP_MS) {
        lastStepAt = now;
        const nextHour = (hourRef.current + 1) % 49;
        hourRef.current = nextHour;
        if (sliderRef.current) {
          sliderRef.current.value = String(nextHour);
        }
        if (clockRef.current) {
          clockRef.current.textContent = formatHourClock(
            departureIsoRef.current,
            nextHour,
          );
        }
        onHourChangeRef.current(nextHour);
      }
      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [isPlaying, hasHeatmap, enabled]);

  const handleSliderInput = (e: React.FormEvent<HTMLInputElement>) => {
    const nextHour = Number(e.currentTarget.value);
    hourRef.current = nextHour;
    if (clockRef.current) {
      clockRef.current.textContent = formatHourClock(departureIso, nextHour);
    }
    onHourChange(nextHour);
  };

  if (!departureIso && !isLoading && !isError) {
    return null;
  }

  return (
    <div className="heatmap-section" aria-label="Weather heatmap timeline controls">
      <div className="heatmap-bar-top">
        <div className="heatmap-title-group">
          <button
            type="button"
            className={`hm-toggle-btn${enabled ? ' active' : ''}`}
            onClick={onToggleEnabled}
            aria-pressed={enabled}
          >
            Heatmap {enabled ? 'On' : 'Off'}
          </button>
          {isLoading && <span className="hm-status">Loading weather layer…</span>}
          {isError && (
            <span className="hm-status hm-error" role="status">
              Heatmap unavailable
            </span>
          )}
        </div>

        <span ref={clockRef} className="hm-clock">
          {formatHourClock(departureIso, 0)}
        </span>
      </div>

      {hasHeatmap && enabled && (
        <div className="heatmap-slider-row">
          <button
            type="button"
            className="hm-play-btn"
            onClick={() => setIsPlaying((prev) => !prev)}
            aria-label={isPlaying ? 'Pause forecast playback' : 'Play forecast playback'}
          >
            {isPlaying ? 'Pause' : 'Play'}
          </button>
          <input
            ref={sliderRef}
            type="range"
            min={0}
            max={48}
            step={1}
            defaultValue={0}
            className="hm-slider"
            aria-label="Forecast hour offset (0 to 48 hours)"
            onInput={handleSliderInput}
          />
          <span className="hm-bounds">48h</span>
        </div>
      )}
    </div>
  );
}
