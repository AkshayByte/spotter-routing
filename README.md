# Spotter Route Weather

Weather-aware freight corridor routing and wind-load risk planner. Given an origin, destination, departure time, truck load weight, checkpoint spacing, and scenario mode (`live` or `storm`), the application fetches up to three distinct driving corridors, samples hourly weather along each route at checkpoint ETAs, applies truck-weight-sensitive risk rules, recommends the safest route with a human-readable explanation, and renders a 0–48 hour corridor risk heatmap.

- **Live App:** [https://advance-spotter-routing.vercel.app/](https://advance-spotter-routing.vercel.app/)
- **Repository:** [https://github.com/AkshayByte/spotter-routing](https://github.com/AkshayByte/spotter-routing)

---

## Architecture

```mermaid
flowchart LR
    UI["Frontend: React 19, Vite, TypeScript, TanStack Query, Mapbox GL JS (Vercel)"]
    API["Backend: Django 5 + DRF, Gunicorn gthread + WhiteNoise + GZip (Render)"]
    Cache["LocMemCache (30-min TTL for geocode, directions, weather)"]
    Mapbox["Mapbox Geocoding & Directions APIs"]
    Meteo["Open-Meteo Hourly Forecast API (120h UTC window)"]

    UI -->|"GET /api/health, /api/geocode\nPOST /api/analyze, /api/heatmap"| API
    API <--> Cache
    API -->|"Autocomplete & driving routes"| Mapbox
    API -->|"Batched & chunked hourly weather"| Meteo
```

### Stack Summary
- **Frontend (`frontend/`)**: React, Vite, strict TypeScript, TanStack Query, and Mapbox GL JS. Deployed as a static SPA on Vercel (`frontend/vercel.json`). On load, pings `GET /api/health` to wake the backend, and loads the 0–48 h heatmap asynchronously after route results arrive.
- **Backend (`backend/`)**: Django 5 and Django REST Framework running under Gunicorn (`gthread`, 1 worker, 4 threads, 120 s timeout in `render.yaml`) with `WhiteNoise` and `GZipMiddleware`. Uses `LocMemCache` so worker threads share cached Mapbox directions, geocoding results, and Open-Meteo weather series.

---

## Risk and Ranking Rules

Defined in `backend/routing/services/risk_engine.py`:

### Risk Levels (`Risk` enum)
`LOW = 0` · `MODERATE = 1` · `HIGH = 2` · `SEVERE = 3` · `NO_TRAVEL = 4`

### Weather Thresholds

| Metric | Moderate (1) | High (2) | Severe (3) | No Travel (4) |
| --- | --- | --- | --- | --- |
| Sustained 10 m wind (`WIND_CUTS`, mph) | `>= 25` | `>= 35` | `>= 45` | `>= 55` |
| Rain + showers (`RAIN_CUTS`, in/hr) | `>= 0.10` | `>= 0.25` | `>= 0.50` | `> 1.00` (`1.00` is Severe) |
| Snowfall (`SNOW_CUTS`, in/hr) | `>= 0.5` | `>= 1.0` | `>= 2.0` | `> 3.0` (`3.0` is Severe) |

The base checkpoint level is the maximum across wind, rain (`rain + showers`), and snow.

### Load Escalation Rules
Load escalations can raise (never lower) the wind-driven risk level:
- **Any load, `wind_mph >= 55`**: `NO_TRAVEL`
- **`load_lb > 30,000` and `45 <= wind_mph < 55`**: escalated to `NO_TRAVEL`
- **`load_lb > 40,000` and `35 <= wind_mph < 45` and current level `< SEVERE`**: escalated to `SEVERE`

### Mileage Attribution & Route Ranking
- **Mileage attribution (`miles_covered`)**: Each checkpoint owns half the distance gap to its neighboring checkpoints along the route so per-level mileages sum to the route's total distance.
- **Sort key (`RouteStats.sort_key`)**: Routes are ranked ascending by the tuple:
  ```text
  (
    round(NO_TRAVEL_miles, 1),
    round(SEVERE_miles, 1),
    round(HIGH_miles, 1),
    round(avg_risk, 3),
    duration_s,
  )
  ```
- **Recommendation (`recommend`)**: Picks the lowest `sort_key`. If the winner is slower than the fastest route, its explanation compares against the fastest route on the first differing metric (using `"Fewer ..."` for mile counts and `"Lower average risk"`, formatted to 2 decimals or 3 decimals if 2-decimal values look equal) and appends the added travel time (`Adds <N> min.` or `Adds <1 min.`). If the winner is the fastest route, it compares against the runner-up and states `"This route is also the fastest."`. If all routes encounter `NO_TRAVEL`, the recommendation warns that all routes cross no-travel conditions.
- **Weather failure fallback**: If Open-Meteo fails or rate-limits in `live` mode, routes still return with `weather_unavailable: true`, `recommended_route_id: null`, and `overall_level: "UNKNOWN"` (never `LOW`). `storm` mode still runs using a zero-weather baseline plus the synthetic storm overlay.

---

## Assumptions and Known Limitations

1. **Car driving times, not truck-specific**: Mapbox Directions queries the `mapbox/driving` profile, so route geometries and durations reflect car driving speeds rather than commercial truck speed limits, weight/height restrictions, or bridge clearances.
2. **No rest breaks**: Checkpoint ETAs assume continuous travel from `departure_iso` and do not model Hours-of-Service (HOS) rest breaks or fuel stops.
3. **Sustained wind drives risk (not gusts)**: Risk thresholds evaluate 10 m sustained wind speed (`wind_speed_10m`); `wind_gusts_10m` is fetched and displayed in checkpoint popups for context only.
4. **`No Travel` is ranked worst**: Any `NO_TRAVEL` mileage takes top priority in `RouteStats.sort_key` ahead of `SEVERE`, `HIGH`, mile-weighted `avg_risk`, and travel duration.
5. **Demo storm is synthetic**: `scenario: "storm"` overlays deterministic Gaussian storm cells on top of forecast/baseline weather (tuned to demonstrate load-dependent recommendation flips on the preloaded Chicago, IL to Dallas, TX corridor). Cells remain fixed during the trip window and drift/weaken through hour 48 in the heatmap.
6. **Third route may be generated**: If Mapbox Directions returns fewer than three distinct alternatives (or two routes share more than 90% of vertices within ~200 m), `get_directions` synthesizes additional routes using perpendicular mid-route via-waypoints.
7. **Free-tier server cold start**: The Render free-tier web service spins down when idle and can take up to a minute to wake on the first request. The frontend sends an early `GET /api/health` ping on page load and displays a wake-up notice after 8 seconds of loading.

---

## API Endpoints

All endpoints are mounted under `/api/` (`backend/config/urls.py` and `backend/routing/urls.py`):

### `GET /api/health`
Health check endpoint used by Render and the frontend wake-up ping.
- **Response `200`**: `{"status": "ok"}`

### `GET /api/geocode?q=<query>`
Autocomplete address search backed by Mapbox Geocoding (`autocomplete=true`, `limit=5`, cached 30 minutes).
- **Response `200`**: `{"suggestions": [{"id": "...", "place_name": "...", "lng": -87.62, "lat": 41.87}, ...]}`

### `POST /api/analyze`
Scores up to three routes between `origin` and `destination` and recommends the best corridor. Validated by `AnalyzeRequestSerializer` (returns HTTP `422` with `{"errors": ...}` on invalid fields or identical endpoints).
- **Request JSON**:
  ```json
  {
    "origin": "Chicago, IL",
    "destination": "Dallas, TX",
    "departure_iso": "2026-12-13T08:00:00Z",
    "load_lb": 45000,
    "spacing_mi": 25,
    "scenario": "storm"
  }
  ```
  - `origin` / `destination`: address string, `[lng, lat]`, or `{lng, lat}`
  - `load_lb`: `> 0` and `<= 200000`
  - `spacing_mi`: `10`, `25`, or `50`
  - `scenario`: `"live"` or `"storm"`
- **Response `200`**:
  - `routes`: array of route objects with `route_id`, `summary` (`distance_mi`, `duration_s`, `eta_iso`, `synthesized`, `overall_level`), Douglas-Peucker simplified `display_geometry` (`<= 1,500` points), `miles_by_level`, `avg_risk`, and `checkpoints` (`lat`, `lng`, `mile`, `eta`, `wind`, `gust`, `rain`, `snow`, `level`, `risk`, `reasons`, `forecast_clamped`)
  - `recommended_route_id`, `explanation`, `any_forecast_clamped`, `weather_unavailable`, `scenario`

### `POST /api/heatmap`
Generates a gzipped GeoJSON `FeatureCollection` of `<= 300` corridor points (along route centerlines plus ~10 mi lateral offsets, deduplicated across overlapping routes) scored with `assess()` for hours `0..48` from `departure_iso`. Validated by `HeatmapRequestSerializer`.
- **Request JSON**: `{"geometries": [[[lng, lat], ...]], "max_duration_s": 54000, "load_lb": 45000, "departure_iso": "2026-12-13T08:00:00Z", "scenario": "storm"}`
- **Response `200`**: GeoJSON `FeatureCollection` where each `Point` feature carries properties `r0` through `r48` (integer risk `0..4`).

---

## Environment Variables

See `.env.example` for reference values.

| Variable | Scope | Description |
| --- | --- | --- |
| `MAPBOX_TOKEN` | Backend | Server-side Mapbox token for Geocoding and Directions |
| `OPEN_METEO_URL` | Backend | Open-Meteo forecast endpoint URL (defaults to `https://api.open-meteo.com/v1/forecast`) |
| `DJANGO_SECRET_KEY` | Backend | Django secret key |
| `DEBUG` | Backend | Defaults to `False` in `backend/config/settings.py`; set `True` locally |
| `ALLOWED_HOSTS` | Backend | Comma-separated hostnames (`RENDER_EXTERNAL_HOSTNAME` is also appended automatically when set) |
| `CORS_ALLOWED_ORIGINS` | Backend | Comma-separated allowed frontend origins |
| `VITE_API_BASE_URL` | Frontend | Backend base URL (defaults to `http://localhost:8000` locally; set to the Render URL in Vercel) |
| `VITE_MAPBOX_TOKEN` | Frontend | Public Mapbox GL JS token (`pk.*`) for browser map rendering |

---

## Local Setup

### Prerequisites
- Python 3.12+ (tested locally on Python 3.14.0)
- Node.js 22+ and npm
- A Mapbox access token

### 1. Backend
```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

Create `backend/.env` with at least:
```env
DEBUG=True
DJANGO_SECRET_KEY=dev-insecure-change-me
ALLOWED_HOSTS=localhost,127.0.0.1
CORS_ALLOWED_ORIGINS=http://localhost:5173
MAPBOX_TOKEN=your_mapbox_token
```

Run the Django development server:
```bash
python manage.py runserver 8000
```

### 2. Frontend
```bash
cd frontend
npm ci
```

Create `frontend/.env`:
```env
VITE_API_BASE_URL=http://localhost:8000
VITE_MAPBOX_TOKEN=your_public_mapbox_token
```

Run Vite dev server:
```bash
npm run dev
```

---

## Tests and CI

GitHub Actions (`.github/workflows/ci.yml`) runs backend tests and frontend type-checking on push and pull requests:

- **Backend suite (57 unit & API tests across 6 modules in `backend/routing/tests/`)**:
  - `test_risk_engine.py` (27): thresholds, load rules, mileage attribution, route ranking, and explanation formatting
  - `test_mapbox.py` (9): geocoding, directions, route synthesis, cumulative checks, duplicate detection, and Douglas-Peucker simplification
  - `test_weather.py` (9): batched/chunked Open-Meteo requests, caching, 120 h window boundaries, linear interpolation, and clamping
  - `test_analyze.py` (7): `/api/analyze` validation (`422`), storm load-flip recommendations, clamping, and weather-unavailable fallback
  - `test_heatmap.py` (4): `/api/heatmap` corridor deduplication, `< 300` point cap, agreement with `/api/analyze`, and post-arrival drift
  - `test_health.py` (1): `/api/health`
  ```bash
  cd backend
  pytest -v
  ```
- **Frontend checks**:
  ```bash
  cd frontend
  npm run lint
  npx tsc --noEmit
  npm run build
  ```
