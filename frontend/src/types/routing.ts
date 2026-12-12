export type RiskLevel = 'LOW' | 'MODERATE' | 'HIGH' | 'SEVERE' | 'NO_TRAVEL';

export type OverallRiskLevel = RiskLevel | 'UNKNOWN';

export type SpacingMi = 10 | 25 | 50;

export type Scenario = 'live' | 'storm';

export type LocationInput = string | [number, number];

export interface AddressValue {
  text: string;
  coords?: [number, number];
}

export interface GeocodeSuggestion {
  id: string;
  place_name: string;
  lng: number;
  lat: number;
}

export interface Checkpoint {
  lat: number;
  lng: number;
  mile: number;
  eta: string;
  wind: number | null;
  gust: number | null;
  rain: number | null;
  snow: number | null;
  level: OverallRiskLevel;
  risk: number | null;
  reasons: string[];
  forecast_clamped: boolean;
}

export interface RouteSummary {
  distance_mi: number;
  duration_s: number;
  eta_iso: string;
  synthesized: boolean;
  overall_level: OverallRiskLevel;
}

export interface AnalyzedRoute {
  route_id: string;
  summary: RouteSummary;
  display_geometry: [number, number][];
  miles_by_level: Record<RiskLevel, number> | null;
  avg_risk: number | null;
  checkpoints: Checkpoint[];
}

export interface AnalyzeRequest {
  origin: LocationInput;
  destination: LocationInput;
  departure_iso: string;
  load_lb: number;
  spacing_mi: SpacingMi;
  scenario: Scenario;
}

export interface AnalyzeResponse {
  routes: AnalyzedRoute[];
  recommended_route_id: string | null;
  explanation: string;
  any_forecast_clamped: boolean;
  weather_unavailable: boolean;
  scenario: Scenario;
}

export interface HeatmapRequest {
  geometries: [number, number][][];
  max_duration_s: number;
  load_lb: number;
  departure_iso: string;
  scenario: Scenario;
}

export type HeatmapProperties = Record<`r${number}`, number>;

export type HeatmapGeoJson = GeoJSON.FeatureCollection<
  GeoJSON.Point,
  HeatmapProperties
>;
