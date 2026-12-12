"""Route weather risk analysis orchestration."""
from __future__ import annotations

from bisect import bisect_right
import logging
import math
import time
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

from routing.services.mapbox import RouteData, _haversine_mi, geocode, get_directions
from routing.services.risk_engine import (
    Risk,
    RouteStats,
    assess,
    checkpoint_distances,
    recommend,
    summarize_route,
)
from routing.services.weather import (
    HourlySeries,
    WeatherSample,
    fetch_hourly_batch,
    interpolate_weather,
)


def _dp_pass(coords: list[list[float]], eps: float) -> list[list[float]]:
    n = len(coords)
    if n <= 2:
        return [list(pt) for pt in coords]
    eps_sq = eps * eps
    keep = bytearray(n)
    keep[0] = 1
    keep[n - 1] = 1
    stack = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end - start <= 1:
            continue
        a = coords[start]
        b = coords[end]
        ax, ay = a[0], a[1]
        dx = b[0] - ax
        dy = b[1] - ay
        denom = dx * dx + dy * dy
        max_d_sq = -1.0
        max_idx = -1
        if denom == 0.0:
            for i in range(start + 1, end):
                px, py = coords[i]
                d_sq = (px - ax) ** 2 + (py - ay) ** 2
                if d_sq > max_d_sq:
                    max_d_sq = d_sq
                    max_idx = i
        else:
            inv_denom = 1.0 / denom
            for i in range(start + 1, end):
                px, py = coords[i]
                t = ((px - ax) * dx + (py - ay) * dy) * inv_denom
                if t < 0.0:
                    t = 0.0
                elif t > 1.0:
                    t = 1.0
                ex = px - (ax + t * dx)
                ey = py - (ay + t * dy)
                d_sq = ex * ex + ey * ey
                if d_sq > max_d_sq:
                    max_d_sq = d_sq
                    max_idx = i
        if max_d_sq > eps_sq and max_idx != -1:
            keep[max_idx] = 1
            stack.append((start, max_idx))
            stack.append((max_idx, end))
    return [list(coords[i]) for i in range(n) if keep[i]]


def simplify_douglas_peucker(coords: list[list[float]], max_points: int = 1500) -> list[list[float]]:
    """Simplify polyline with Douglas-Peucker so it has at most max_points vertices."""
    if len(coords) <= max_points or len(coords) <= 2:
        return [list(pt) for pt in coords]

    xs = [p[0] for p in coords]
    ys = [p[1] for p in coords]
    diag = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    hi_eps = max(1e-4, diag / 10000.0)
    lo_eps = 0.0

    best = _dp_pass(coords, hi_eps)
    while len(best) > max_points and hi_eps < max(diag, 10.0):
        lo_eps = hi_eps
        hi_eps *= 2.0
        best = _dp_pass(coords, hi_eps)

    if len(best) > max_points:
        return best[: max_points - 1] + [list(coords[-1])]

    # Skip extra refinement passes when already within 40%-100% of max_points
    if len(best) < int(max_points * 0.4):
        min_refine_eps = max(hi_eps * 0.25, 1e-4)
        for _ in range(2):
            mid = (lo_eps + hi_eps) / 2.0
            if mid < min_refine_eps:
                break
            candidate = _dp_pass(coords, mid)
            if len(candidate) <= max_points:
                best = candidate
                hi_eps = mid
            else:
                lo_eps = mid
    return best


def resolve_location(loc: str | tuple[float, float]) -> tuple[float, float]:
    """Resolve an address string via Mapbox Geocoding or return (lng, lat) tuple."""
    if isinstance(loc, tuple):
        return loc
    suggestions = geocode(loc, limit=1)
    if not suggestions:
        raise ValueError(f"Could not geocode location: {loc!r}")
    top = suggestions[0]
    return (top.lng, top.lat)


def locate_at_distance(route: RouteData, target_mi: float) -> tuple[float, float, float]:
    """Walk cumulative arrays to interpolate (lat, lng, elapsed_seconds) at target_mi."""
    dists = route.cumulative_distances_mi
    durs = route.cumulative_durations_s
    coords = route.geometry

    if target_mi <= 0 or len(coords) == 1:
        return (coords[0][1], coords[0][0], 0.0)
    if target_mi >= dists[-1]:
        return (coords[-1][1], coords[-1][0], durs[-1])

    # Binary search via C bisect for segment [lo, lo+1] bracketing target_mi
    lo = min(max(bisect_right(dists, target_mi) - 1, 0), len(dists) - 2)

    d0, d1 = dists[lo], dists[lo + 1]
    span = d1 - d0
    frac = 0.0 if span <= 0 else (target_mi - d0) / span
    lng = coords[lo][0] + (coords[lo + 1][0] - coords[lo][0]) * frac
    lat = coords[lo][1] + (coords[lo + 1][1] - coords[lo][1]) * frac
    elapsed_s = durs[lo] + (durs[lo + 1] - durs[lo]) * frac
    return (lat, lng, elapsed_s)


def build_storm_cells_from_midpoints(
    midpoints: list[tuple[float, float]],
) -> list[tuple[float, float, float, float, float, float]]:
    """Return deterministic Gaussian storm cells from route midpoints (lat, lng)."""
    if not midpoints:
        return []
    lat1, lng1 = midpoints[0]
    cells = [(lat1 + 0.05, lng1 + 0.05, 60.0, 41.0, 54.0, 0.30)]
    if len(midpoints) > 1:
        lat2, lng2 = midpoints[1]
        cells.append((lat2 + 0.03, lng2 + 0.03, 80.0, 24.0, 32.0, 0.32))
    if len(midpoints) > 2:
        lat3, lng3 = midpoints[2]
        # Shift away from route 1's midpoint so the primary cell on route 1 isn't inflated
        dlat = lat3 - lat1
        dlng = lng3 - lng1
        norm = math.hypot(dlat, dlng) or 1.0
        cells.append((lat3 + 0.35 * (dlat / norm), lng3 + 0.35 * (dlng / norm), 75.0, 24.0, 32.0, 0.44))
    return cells


def _storm_cells(routes: list[RouteData]) -> list[tuple[float, float, float, float, float, float]]:
    """Return deterministic Gaussian storm cells: (center_lat, center_lng, sigma_mi, peak_wind, peak_gust, peak_rain)."""
    mids = [locate_at_distance(r, r.distance_mi / 2.0)[:2] for r in routes]
    return build_storm_cells_from_midpoints(mids)


def _apply_storm_overlay(
    sample: WeatherSample,
    lat: float,
    lng: float,
    cells: list[tuple[float, float, float, float, float, float]],
    drift_lat: float = 0.0,
    drift_lng: float = 0.0,
    decay: float = 1.0,
) -> WeatherSample:
    """Overlay deterministic Gaussian wind/rain cells onto a checkpoint weather sample."""
    wind = sample.wind_mph
    gust = sample.gust_mph
    rain = sample.rain_in_hr
    for c_lat, c_lng, sigma_mi, p_wind, p_gust, p_rain in cells:
        dist_mi = _haversine_mi((lng, lat), (c_lng + drift_lng, c_lat + drift_lat))
        intensity = math.exp(-(dist_mi ** 2) / (2.0 * sigma_mi ** 2)) * decay
        if intensity < 0.02:
            continue
        wind = max(wind, p_wind * intensity)
        gust = max(gust, p_gust * intensity)
        rain = max(rain, p_rain * intensity)

    return WeatherSample(
        wind_mph=round(wind, 2),
        gust_mph=round(gust, 2),
        rain_in_hr=round(rain, 3),
        snow_in_hr=sample.snow_in_hr,
        clamped=sample.clamped,
    )


def _calm_fallback_series(departure_utc: datetime) -> HourlySeries:
    """Zero-weather baseline used when Open-Meteo is unreachable during a synthetic storm demo."""
    times = tuple(departure_utc + timedelta(hours=h) for h in range(120))
    zeros = tuple(0.0 for _ in times)
    return HourlySeries(times=times, wind_mph=zeros, gust_mph=zeros, rain_in_hr=zeros, snow_in_hr=zeros)


def _weather_unavailable_response(
    routes: list[RouteData],
    route_checkpoints_meta: list[list[tuple[float, float, float, datetime]]],
    departure_utc: datetime,
    scenario: str,
) -> dict:
    """Return routes without risk scoring or recommendation when live weather fails."""
    route_payloads: list[dict] = []
    for route, pts in zip(routes, route_checkpoints_meta):
        cp_dicts = [
            {
                "lat": round(lat, 5),
                "lng": round(lng, 5),
                "mile": round(mile, 2),
                "eta": eta.isoformat(),
                "wind": None,
                "gust": None,
                "rain": None,
                "snow": None,
                "level": "UNKNOWN",
                "risk": None,
                "reasons": ["Weather forecast unavailable"],
                "forecast_clamped": False,
            }
            for mile, lat, lng, eta in pts
        ]
        eta_final = departure_utc + timedelta(seconds=route.duration_s)
        route_payloads.append(
            {
                "route_id": route.route_id,
                "summary": {
                    "distance_mi": round(route.distance_mi, 1),
                    "duration_s": round(route.duration_s, 1),
                    "eta_iso": eta_final.isoformat(),
                    "synthesized": route.synthesized,
                    "overall_level": "UNKNOWN",
                },
                "display_geometry": simplify_douglas_peucker(route.geometry, max_points=1500),
                "miles_by_level": None,
                "avg_risk": None,
                "checkpoints": cp_dicts,
            }
        )

    return {
        "routes": route_payloads,
        "recommended_route_id": None,
        "explanation": "Weather unavailable; live forecast could not be loaded. Routes shown without risk scoring or a recommendation.",
        "any_forecast_clamped": False,
        "weather_unavailable": True,
        "scenario": scenario,
    }


def analyze_routes(
    routes: list[RouteData],
    departure_utc: datetime,
    load_lb: float,
    spacing_mi: int,
    scenario: str = "live",
) -> dict:
    """Compute checkpoint weather assessments, route summaries, and recommendation."""
    if not routes:
        raise ValueError("No routes available to analyze.")

    # 1. Build checkpoint geometry + ETAs for every route
    t_cp0 = time.perf_counter()
    route_checkpoints_meta: list[list[tuple[float, float, float, datetime]]] = []
    all_coords: list[tuple[float, float]] = []

    for route in routes:
        dists = checkpoint_distances(route.distance_mi, spacing_mi)
        pts: list[tuple[float, float, float, datetime]] = []
        for d in dists:
            lat, lng, elapsed_s = locate_at_distance(route, d)
            eta = departure_utc + timedelta(seconds=elapsed_s)
            pts.append((d, lat, lng, eta))
            all_coords.append((lat, lng))
        route_checkpoints_meta.append(pts)
    checkpoints_s = time.perf_counter() - t_cp0

    # 2. Batch ONE weather request for all checkpoints across all routes (counted from departure hour)
    t_w0 = time.perf_counter()
    departure_utc = departure_utc.astimezone(timezone.utc)
    try:
        series_list = fetch_hourly_batch(all_coords, start_date=departure_utc)
    except Exception:
        if scenario == "storm":
            fallback = _calm_fallback_series(departure_utc.replace(minute=0, second=0, microsecond=0))
            series_list = [fallback] * len(all_coords)
        else:
            weather_s = time.perf_counter() - t_w0
            logger.info(
                "analyze_routes_timing checkpoints=%.3fs weather=%.3fs status=weather_unavailable scenario=%s",
                checkpoints_s,
                weather_s,
                scenario,
            )
            return _weather_unavailable_response(routes, route_checkpoints_meta, departure_utc, scenario)
    weather_s = time.perf_counter() - t_w0

    t_a0 = time.perf_counter()
    storm_cells = _storm_cells(routes) if scenario == "storm" else None

    # 3. Interpolate weather, assess risk, summarize routes
    idx = 0
    route_payloads: list[dict] = []
    stats_list: list[RouteStats] = []
    any_clamped = False

    for route, pts in zip(routes, route_checkpoints_meta):
        cp_dicts: list[dict] = []
        levels: list[Risk] = []
        cp_miles: list[float] = []

        for mile, lat, lng, eta in pts:
            series = series_list[idx]
            idx += 1
            sample = interpolate_weather(series, eta)
            if storm_cells is not None:
                sample = _apply_storm_overlay(sample, lat, lng, storm_cells)
            if sample.clamped:
                any_clamped = True

            assessment = assess(sample.wind_mph, sample.rain_in_hr, sample.snow_in_hr, load_lb)
            levels.append(assessment.level)
            cp_miles.append(mile)

            cp_dicts.append(
                {
                    "lat": round(lat, 5),
                    "lng": round(lng, 5),
                    "mile": round(mile, 2),
                    "eta": eta.isoformat(),
                    "wind": round(sample.wind_mph, 1),
                    "gust": round(sample.gust_mph, 1),
                    "rain": round(sample.rain_in_hr, 3),
                    "snow": round(sample.snow_in_hr, 3),
                    "level": assessment.level.name,
                    "risk": int(assessment.level),
                    "reasons": list(assessment.reasons),
                    "forecast_clamped": sample.clamped,
                }
            )

        stats = summarize_route(route.route_id, route.distance_mi, route.duration_s, cp_miles, levels)
        stats_list.append(stats)

        miles_by_level = {lvl.name: round(stats.miles(lvl), 2) for lvl in Risk}
        worst_level = max(levels) if levels else Risk.LOW
        eta_final = departure_utc + timedelta(seconds=route.duration_s)

        route_payloads.append(
            {
                "route_id": route.route_id,
                "summary": {
                    "distance_mi": round(route.distance_mi, 1),
                    "duration_s": round(route.duration_s, 1),
                    "eta_iso": eta_final.isoformat(),
                    "synthesized": route.synthesized,
                    "overall_level": worst_level.name,
                },
                "display_geometry": simplify_douglas_peucker(route.geometry, max_points=1500),
                "miles_by_level": miles_by_level,
                "avg_risk": round(stats.avg_risk, 3),
                "checkpoints": cp_dicts,
            }
        )

    best_stats, explanation = recommend(stats_list)
    assess_simplify_s = time.perf_counter() - t_a0
    logger.info(
        "analyze_routes_timing checkpoints=%.3fs weather=%.3fs assess_simplify=%.3fs points=%d scenario=%s",
        checkpoints_s,
        weather_s,
        assess_simplify_s,
        len(all_coords),
        scenario,
    )
    return {
        "routes": route_payloads,
        "recommended_route_id": best_stats.route_id,
        "explanation": explanation,
        "any_forecast_clamped": any_clamped,
        "weather_unavailable": False,
        "scenario": scenario,
    }


def run_analyze(validated_data: dict) -> dict:
    """Resolve locations, fetch directions, and run route weather risk analysis."""
    t_start = time.perf_counter()
    origin_coords = resolve_location(validated_data["origin"])
    dest_coords = resolve_location(validated_data["destination"])
    geocode_s = time.perf_counter() - t_start

    if _haversine_mi(origin_coords, dest_coords) < 0.1:
        raise ValueError("Origin and destination are too close to route.")

    t_dir = time.perf_counter()
    routes = get_directions(origin_coords, dest_coords)
    directions_s = time.perf_counter() - t_dir

    result = analyze_routes(
        routes=routes,
        departure_utc=validated_data["departure_iso"],
        load_lb=validated_data["load_lb"],
        spacing_mi=int(validated_data["spacing_mi"]),
        scenario=validated_data["scenario"],
    )
    total_s = time.perf_counter() - t_start
    logger.info(
        "run_analyze_timing geocode=%.3fs directions=%.3fs total=%.3fs routes=%d scenario=%s",
        geocode_s,
        directions_s,
        total_s,
        len(routes),
        validated_data["scenario"],
    )
    return result
