"""Corridor heatmap GeoJSON generator for hours 0..48 from departure."""
from __future__ import annotations

from bisect import bisect_right
import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Sequence

logger = logging.getLogger(__name__)

from routing.services.analyze import (
    _apply_storm_overlay,
    _calm_fallback_series,
    build_storm_cells_from_midpoints,
)
from routing.services.mapbox import _haversine_mi
from routing.services.risk_engine import assess
from routing.services.weather import fetch_hourly_batch, interpolate_weather

MILES_PER_DEG_LAT = 69.0
MAX_CORRIDOR_POINTS = 300
LATERAL_OFFSET_MI = 10.0
HEATMAP_HOURS = 49  # hours 0..48 inclusive


def _cumulative_miles(coords: Sequence[Sequence[float]]) -> list[float]:
    dists = [0.0]
    for i in range(len(coords) - 1):
        dists.append(dists[-1] + _haversine_mi(coords[i], coords[i + 1]))
    return dists


def _sample_point_and_tangent(
    coords: Sequence[Sequence[float]],
    cum_dists: Sequence[float],
    target_mi: float,
) -> tuple[float, float, float, float]:
    """Return (lat, lng, unit_tangent_x, unit_tangent_y) in scaled degree space at target_mi."""
    n = len(coords)
    if n == 1:
        return (coords[0][1], coords[0][0], 1.0, 0.0)

    if target_mi <= 0:
        lo = 0
        frac = 0.0
    elif target_mi >= cum_dists[-1]:
        lo = n - 2
        frac = 1.0
    else:
        lo = min(max(bisect_right(cum_dists, target_mi) - 1, 0), n - 2)
        span = cum_dists[lo + 1] - cum_dists[lo]
        frac = 0.0 if span <= 0 else (target_mi - cum_dists[lo]) / span

    p0 = coords[lo]
    p1 = coords[lo + 1]
    lng = p0[0] + (p1[0] - p0[0]) * frac
    lat = p0[1] + (p1[1] - p0[1]) * frac

    cos_lat = max(math.cos(math.radians(lat)), 0.1)
    dx = (p1[0] - p0[0]) * cos_lat
    dy = p1[1] - p0[1]
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return (lat, lng, 1.0, 0.0)
    return (lat, lng, dx / length, dy / length)


def build_corridor_points(
    geometries: Sequence[Sequence[Sequence[float]]],
    max_points: int = MAX_CORRIDOR_POINTS,
    lateral_offset_mi: float = LATERAL_OFFSET_MI,
) -> list[tuple[float, float]]:
    """Sample centerline + ±10 mi lateral corridor points across routes, deduplicated and capped at max_points."""
    route_cum = [(geom, _cumulative_miles(geom)) for geom in geometries if len(geom) >= 1]
    if not route_cum:
        return []

    spacing_mi = 10.0
    for _ in range(16):
        seen: dict[tuple[int, int], tuple[float, float]] = {}
        for geom, cum in route_cum:
            total_mi = cum[-1]
            d = 0.0
            targets: list[float] = []
            while d < total_mi:
                targets.append(d)
                d += spacing_mi
            targets.append(total_mi)

            for target in targets:
                lat, lng, tx, ty = _sample_point_and_tangent(geom, cum, target)
                cos_lat = max(math.cos(math.radians(lat)), 0.1)
                # Perpendicular vector (-ty, tx) in scaled degree space
                nx = -ty
                ny = tx
                dlat = (ny * lateral_offset_mi) / MILES_PER_DEG_LAT
                dlng = (nx * lateral_offset_mi) / (MILES_PER_DEG_LAT * cos_lat)

                candidates = [
                    (lat, lng),
                    (lat + dlat, lng + dlng),
                    (lat - dlat, lng - dlng),
                ]
                for plat, plng in candidates:
                    # ~5 mi spatial deduplication bucket so overlapping routes collapse cleanly
                    key = (round(plat * 14), round(plng * 14))
                    if key not in seen:
                        seen[key] = (round(plat, 4), round(plng, 4))

        pts = list(seen.values())
        if len(pts) <= max_points:
            return pts
        spacing_mi *= 1.35

    return pts[:max_points]


def generate_heatmap(
    geometries: Sequence[Sequence[Sequence[float]]],
    max_duration_s: float,
    load_lb: float,
    departure_utc: datetime,
    scenario: str = "live",
) -> dict:
    """Build a GeoJSON FeatureCollection of corridor points with properties r0..r48."""
    departure_utc = departure_utc.astimezone(timezone.utc)
    corridor_points = build_corridor_points(geometries)
    if not corridor_points:
        return {"type": "FeatureCollection", "features": []}

    try:
        series_list = fetch_hourly_batch(corridor_points, start_date=departure_utc)
    except Exception as exc:
        logger.warning(
            "heatmap_weather_failed scenario=%s points=%d reason=%s",
            scenario,
            len(corridor_points),
            exc,
        )
        if scenario == "storm":
            fallback = _calm_fallback_series(departure_utc.replace(minute=0, second=0, microsecond=0))
            series_list = [fallback] * len(corridor_points)
        else:
            raise

    storm_cells = None
    if scenario == "storm":
        midpoints: list[tuple[float, float]] = []
        for geom in geometries:
            if not geom:
                continue
            cum = _cumulative_miles(geom)
            lat_m, lng_m, _, _ = _sample_point_and_tangent(geom, cum, cum[-1] / 2.0)
            midpoints.append((lat_m, lng_m))
        storm_cells = build_storm_cells_from_midpoints(midpoints)

    max_dur_hr = max_duration_s / 3600.0
    hour_targets = [departure_utc + timedelta(hours=h) for h in range(HEATMAP_HOURS)]

    features: list[dict] = []
    for (lat, lng), series in zip(corridor_points, series_list):
        props: dict[str, int] = {}
        for h, target_utc in enumerate(hour_targets):
            sample = interpolate_weather(series, target_utc)
            if storm_cells is not None:
                post_hrs = max(0.0, h - max_dur_hr)
                drift_lng = 0.16 * post_hrs
                drift_lat = 0.05 * post_hrs
                decay = max(0.20, 1.0 - 0.025 * post_hrs) if post_hrs > 0 else 1.0
                sample = _apply_storm_overlay(
                    sample,
                    lat,
                    lng,
                    storm_cells,
                    drift_lat=drift_lat,
                    drift_lng=drift_lng,
                    decay=decay,
                )
            assessment = assess(sample.wind_mph, sample.rain_in_hr, sample.snow_in_hr, load_lb)
            props[f"r{h}"] = int(assessment.level)

        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [lng, lat],
                },
                "properties": props,
            }
        )

    return {
        "type": "FeatureCollection",
        "features": features,
    }
