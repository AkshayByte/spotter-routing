import type {
  AnalyzeRequest,
  AnalyzeResponse,
  GeocodeSuggestion,
  HeatmapGeoJson,
  HeatmapRequest,
} from '../types/routing';

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'
).replace(/\/$/, '');

export class ApiError extends Error {
  readonly status: number;
  readonly fieldErrors: Record<string, string[]>;

  constructor(
    message: string,
    status: number,
    fieldErrors: Record<string, string[]> = {},
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.fieldErrors = fieldErrors;
  }
}

interface BackendErrorPayload {
  detail?: string;
  errors?: Record<string, string[] | string>;
}

function normalizeFieldErrors(
  raw?: Record<string, string[] | string>,
): Record<string, string[]> {
  if (!raw) return {};
  const out: Record<string, string[]> = {};
  for (const [k, v] of Object.entries(raw)) {
    out[k] = Array.isArray(v) ? v.map(String) : [String(v)];
  }
  return out;
}

export async function pingHealth(
  signal?: AbortSignal,
): Promise<{ status: string }> {
  const resp = await fetch(`${API_BASE_URL}/api/health`, { signal });
  if (!resp.ok) {
    throw new ApiError(`Health check failed (${resp.status})`, resp.status);
  }
  return (await resp.json()) as { status: string };
}

export async function fetchGeocode(
  query: string,
  signal?: AbortSignal,
): Promise<GeocodeSuggestion[]> {
  const trimmed = query.trim();
  if (trimmed.length < 2) return [];
  const url = `${API_BASE_URL}/api/geocode?q=${encodeURIComponent(trimmed)}`;
  const resp = await fetch(url, { signal });
  if (!resp.ok) {
    const body = (await resp.json().catch(() => ({}))) as BackendErrorPayload;
    throw new ApiError(
      body.detail || `Geocoding failed (${resp.status})`,
      resp.status,
    );
  }
  const data = (await resp.json()) as { suggestions?: GeocodeSuggestion[] };
  return data.suggestions ?? [];
}

export async function analyzeRoutes(
  payload: AnalyzeRequest,
): Promise<AnalyzeResponse> {
  const resp = await fetch(`${API_BASE_URL}/api/analyze`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) {
    const body = (await resp.json().catch(() => ({}))) as BackendErrorPayload;
    const fieldErrors = normalizeFieldErrors(body.errors);
    const firstFieldMsg = Object.values(fieldErrors).flat()[0];
    const message =
      body.detail ||
      firstFieldMsg ||
      `Route analysis failed (HTTP ${resp.status}).`;
    throw new ApiError(message, resp.status, fieldErrors);
  }
  return (await resp.json()) as AnalyzeResponse;
}

export async function fetchHeatmap(
  payload: HeatmapRequest,
  signal?: AbortSignal,
): Promise<HeatmapGeoJson> {
  const resp = await fetch(`${API_BASE_URL}/api/heatmap`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  });
  if (!resp.ok) {
    const body = (await resp.json().catch(() => ({}))) as BackendErrorPayload;
    throw new ApiError(
      body.detail || `Heatmap fetch failed (HTTP ${resp.status}).`,
      resp.status,
    );
  }
  return (await resp.json()) as HeatmapGeoJson;
}
