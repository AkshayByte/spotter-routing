export type RiskLevel = 'LOW' | 'MODERATE' | 'HIGH' | 'SEVERE' | 'NO_TRAVEL';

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
  wind: number;
  gust: number;
  rain: number;
  snow: number;
  level: RiskLevel;
  risk: number;
  reasons: string[];
  forecast_clamped: boolean;
}

export interface RouteSummary {
  distance_mi: number;
  duration_s: number;
  eta_iso: string;
  synthesized: boolean;
  overall_level: RiskLevel;
}

export interface AnalyzedRoute {
  route_id: string;
  summary: RouteSummary;
  display_geometry: [number, number][];
  miles_by_level: Record<RiskLevel, number>;
  avg_risk: number;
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
  recommended_route_id: string;
  explanation: string;
  any_forecast_clamped: boolean;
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
