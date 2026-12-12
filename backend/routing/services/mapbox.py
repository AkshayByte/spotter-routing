"""Mapbox Geocoding and Directions service with perpendicular via-waypoint fallback."""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Sequence
from urllib.parse import quote

from django.conf import settings
from django.core.cache import cache

from routing.services.http import DEFAULT_TIMEOUT_S, get_shared_session

DIRECTIONS_CACHE_TTL_S = 30 * 60
GEOCODE_CACHE_TTL_S = 30 * 60

METERS_TO_MILES = 0.000621371192
EARTH_RADIUS_MI = 3958.7613
METERS_PER_MILE = 1609.344
MAPBOX_GEOCODING_URL = "https://api.mapbox.com/geocoding/v5/mapbox.places/{query}.json"
MAPBOX_DIRECTIONS_URL = "https://api.mapbox.com/directions/v5/mapbox/driving/{coords}"


class MapboxError(RuntimeError):
    """Raised when Mapbox configuration or API requests fail."""


@dataclass(frozen=True)
class GeocodeSuggestion:
    id: str
    place_name: str
    lng: float
    lat: float

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "place_name": self.place_name,
            "lng": self.lng,
            "lat": self.lat,
        }


@dataclass(frozen=True)
class RouteData:
    route_id: str
    distance_mi: float
    duration_s: float
    geometry: list[list[float]]  # [[lng, lat], ...]
    cumulative_distances_mi: list[float]
    cumulative_durations_s: list[float]
    synthesized: bool = False

    def to_dict(self) -> dict:
        return {
            "route_id": self.route_id,
            "distance_mi": self.distance_mi,
            "duration_s": self.duration_s,
            "geometry": self.geometry,
            "cumulative_distances_mi": self.cumulative_distances_mi,
            "cumulative_durations_s": self.cumulative_durations_s,
            "synthesized": self.synthesized,
        }


def _get_token(token: str | None = None) -> str:
    tok = token if token is not None else getattr(settings, "MAPBOX_TOKEN", "")
    if not tok:
        raise MapboxError("MAPBOX_TOKEN is not configured.")
    return tok


def _haversine_mi(p1: Sequence[float], p2: Sequence[float]) -> float:
    lng1, lat1 = math.radians(p1[0]), math.radians(p1[1])
    lng2, lat2 = math.radians(p2[0]), math.radians(p2[1])
    dlng = lng2 - lng1
    dlat = lat2 - lat1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(min(1.0, math.sqrt(a)))


def validate_route_totals(route: RouteData, rel_tol: float = 0.005) -> bool:
    """Return True iff the last cumulative distance and duration match route totals within rel_tol (0.5%)."""
    if not route.cumulative_distances_mi or not route.cumulative_durations_s:
        return False
    last_dist = route.cumulative_distances_mi[-1]
    last_dur = route.cumulative_durations_s[-1]
    dist_ok = (
        abs(last_dist - route.distance_mi) <= rel_tol * route.distance_mi
        if route.distance_mi > 0
        else last_dist == 0
    )
    dur_ok = (
        abs(last_dur - route.duration_s) <= rel_tol * route.duration_s
        if route.duration_s > 0
        else last_dur == 0
    )
    return dist_ok and dur_ok


def _sample_vertices(coords: Sequence[Sequence[float]], max_points: int = 200) -> list[Sequence[float]]:
    n = len(coords)
    if n <= max_points:
        return list(coords)
    step = (n - 1) / (max_points - 1)
    return [coords[round(i * step)] for i in range(max_points)]


def routes_are_too_similar(
    a: RouteData,
    b: RouteData,
    threshold_m: float = 200.0,
    max_overlap: float = 0.90,
) -> bool:
    """Return True if more than max_overlap (90%) of vertices are within threshold_m (~200 m) of the other.

    Uses a spatial hash grid (cell size ~= threshold_m) for O(N + M) lookup instead of all-pairs.
    """
    if not a.geometry or not b.geometry:
        return False
    threshold_mi = threshold_m / METERS_PER_MILE
    cell_lat = max(threshold_m / 111_195.0, 1e-6)

    def _build_grid(coords: Sequence[Sequence[float]], cell_lng: float) -> dict[tuple[int, int], list[Sequence[float]]]:
        grid: dict[tuple[int, int], list[Sequence[float]]] = {}
        for q in coords:
            key = (math.floor(q[1] / cell_lat), math.floor(q[0] / cell_lng))
            bucket = grid.get(key)
            if bucket is None:
                grid[key] = [q]
            else:
                bucket.append(q)
        return grid

    def _overlap_fraction(src: Sequence[Sequence[float]], dst: Sequence[Sequence[float]]) -> float:
        pts = _sample_vertices(src)
        avg_lat = sum(p[1] for p in pts) / len(pts)
        cos_lat = max(math.cos(math.radians(avg_lat)), 0.2)
        cell_lng = cell_lat / cos_lat
        grid = _build_grid(dst, cell_lng)

        matched = 0
        for p in pts:
            cy = math.floor(p[1] / cell_lat)
            cx = math.floor(p[0] / cell_lng)
            found = False
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    bucket = grid.get((cy + dy, cx + dx))
                    if not bucket:
                        continue
                    for q in bucket:
                        if _haversine_mi(p, q) <= threshold_mi:
                            found = True
                            break
                    if found:
                        break
                if found:
                    break
            if found:
                matched += 1
        return matched / len(pts)

    return (
        _overlap_fraction(a.geometry, b.geometry) > max_overlap
        or _overlap_fraction(b.geometry, a.geometry) > max_overlap
    )


def _format_totals_error(route: RouteData) -> str:
    last_dist = f"{route.cumulative_distances_mi[-1]:.2f}" if route.cumulative_distances_mi else "empty"
    last_dur = f"{route.cumulative_durations_s[-1]:.1f}" if route.cumulative_durations_s else "empty"
    return (
        f"Route {route.route_id} failed cumulative total check "
        f"(dist {last_dist} vs {route.distance_mi:.2f} mi, "
        f"dur {last_dur} vs {route.duration_s:.1f} s)."
    )


def check_routes(routes: Sequence[RouteData], rel_tol: float = 0.005) -> list[RouteData]:
    """Validate cumulative totals (within 0.5%) and filter out >90% overlapping routes."""
    accepted: list[RouteData] = []
    for route in routes:
        if not validate_route_totals(route, rel_tol=rel_tol):
            raise MapboxError(_format_totals_error(route))
        if any(routes_are_too_similar(route, prev) for prev in accepted):
            continue
        accepted.append(route)
    return accepted


def geocode(
    query: str,
    limit: int = 5,
    token: str | None = None,
    session=None,
) -> list[GeocodeSuggestion]:
    """Geocode an address/place query with autocomplete suggestions."""
    cleaned = query.strip()
    if not cleaned:
        return []
    q_hash = hashlib.sha256(cleaned.lower().encode("utf-8")).hexdigest()[:16]
    cache_key = f"geocode:{limit}:{q_hash}"
    if session is None and token is None:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

    tok = _get_token(token)
    sess = session or get_shared_session()
    url = MAPBOX_GEOCODING_URL.format(query=quote(cleaned, safe=""))
    resp = sess.get(
        url,
        params={
            "autocomplete": "true",
            "limit": limit,
            "access_token": tok,
        },
        timeout=DEFAULT_TIMEOUT_S,
    )
    if resp.status_code >= 400:
        raise MapboxError(f"Mapbox geocoding failed ({resp.status_code}): {resp.text[:200]}")

    data = resp.json()
    suggestions: list[GeocodeSuggestion] = []
    for feat in data.get("features", []):
        center = feat.get("center") or []
        if len(center) < 2:
            continue
        suggestions.append(
            GeocodeSuggestion(
                id=str(feat.get("id", "")),
                place_name=str(feat.get("place_name", "")),
                lng=float(center[0]),
                lat=float(center[1]),
            )
        )
    if session is None and token is None:
        cache.set(cache_key, suggestions, GEOCODE_CACHE_TTL_S)
    return suggestions


def _extract_route(raw_route: dict, route_id: str, synthesized: bool = False) -> RouteData:
    """Convert a raw Mapbox route dict into RouteData with per-vertex cumulative arrays."""
    coords: list[list[float]] = [
        [float(pt[0]), float(pt[1])] for pt in raw_route.get("geometry", {}).get("coordinates", [])
    ]
    if not coords:
        raise MapboxError("Mapbox route contained empty geometry.")

    total_dist_mi = float(raw_route.get("distance", 0.0)) * METERS_TO_MILES
    total_dur_s = float(raw_route.get("duration", 0.0))

    legs = raw_route.get("legs", [])
    seg_distances_mi: list[float] = []
    seg_durations_s: list[float] = []
    for leg in legs:
        ann = leg.get("annotation") or {}
        d_list = ann.get("distance")
        t_list = ann.get("duration")
        if d_list and t_list and len(d_list) == len(t_list):
            seg_distances_mi.extend(float(d) * METERS_TO_MILES for d in d_list)
            seg_durations_s.extend(float(t) for t in t_list)

    n = len(coords)
    cum_dist = [0.0]
    cum_dur = [0.0]

    if len(seg_distances_mi) == n - 1 and n > 1:
        for d_mi, t_s in zip(seg_distances_mi, seg_durations_s):
            cum_dist.append(cum_dist[-1] + d_mi)
            cum_dur.append(cum_dur[-1] + t_s)
    elif n > 1:
        raw_segs = [_haversine_mi(coords[i], coords[i + 1]) for i in range(n - 1)]
        raw_total = sum(raw_segs)
        for seg in raw_segs:
            frac = (seg / raw_total) if raw_total > 0 else (1.0 / (n - 1))
            cum_dist.append(cum_dist[-1] + total_dist_mi * frac)
            cum_dur.append(cum_dur[-1] + total_dur_s * frac)

    route = RouteData(
        route_id=route_id,
        distance_mi=total_dist_mi,
        duration_s=total_dur_s,
        geometry=coords,
        cumulative_distances_mi=cum_dist,
        cumulative_durations_s=cum_dur,
        synthesized=synthesized,
    )
    if not validate_route_totals(route):
        raise MapboxError(_format_totals_error(route))
    return route


def _fetch_directions(
    waypoints: Sequence[tuple[float, float]],
    alternatives: bool,
    token: str,
    session,
) -> list[dict]:
    coord_str = ";".join(f"{lng},{lat}" for lng, lat in waypoints)
    url = MAPBOX_DIRECTIONS_URL.format(coords=coord_str)
    resp = session.get(
        url,
        params={
            "alternatives": "true" if alternatives else "false",
            "geometries": "geojson",
            "overview": "full",
            "annotations": "distance,duration",
            "access_token": token,
        },
        timeout=DEFAULT_TIMEOUT_S,
    )
    if resp.status_code >= 400:
        raise MapboxError(f"Mapbox directions failed ({resp.status_code}): {resp.text[:200]}")
    data = resp.json()
    if data.get("code") not in (None, "Ok"):
        raise MapboxError(f"Mapbox directions error: {data.get('message') or data.get('code')}")
    return data.get("routes", [])


def _perpendicular_waypoints(
    origin: tuple[float, float],
    destination: tuple[float, float],
    fractions: Sequence[float] = (0.12, -0.12, 0.25, -0.25),
) -> list[tuple[float, float]]:
    """Compute via-waypoints offset perpendicular to the origin->destination midpoint."""
    lng1, lat1 = origin
    lng2, lat2 = destination
    mid_lng = (lng1 + lng2) / 2.0
    mid_lat = (lat1 + lat2) / 2.0

    cos_lat = max(math.cos(math.radians(mid_lat)), 0.1)
    dx = (lng2 - lng1) * cos_lat
    dy = lat2 - lat1
    length = math.hypot(dx, dy)
    if length < 1e-5:
        return []

    px = -dy / length
    py = dx / length
    waypoints: list[tuple[float, float]] = []
    for frac in fractions:
        sign = 1.0 if frac >= 0 else -1.0
        offset = min(max(length * abs(frac), 0.05), 2.5) * sign
        waypoints.append(
            (round(mid_lng + (px * offset) / cos_lat, 6), round(mid_lat + py * offset, 6))
        )
    return waypoints


def get_directions(
    origin: tuple[float, float],
    destination: tuple[float, float],
    token: str | None = None,
    session=None,
) -> list[RouteData]:
    """Fetch up to 3 distinct driving routes between origin and destination (lng, lat).

    Caches results per (origin, destination) for 30 minutes. Validates cumulative totals
    within 0.5% and rejects routes with >90% vertex overlap within ~200 m.
    """
    cache_key = (
        f"directions:{origin[0]:.4f},{origin[1]:.4f}:"
        f"{destination[0]:.4f},{destination[1]:.4f}"
    )
    if session is None and token is None:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

    tok = _get_token(token)
    sess = session or get_shared_session()

    raw_routes = _fetch_directions([origin, destination], alternatives=True, token=tok, session=sess)
    routes: list[RouteData] = []

    for raw in raw_routes[:3]:
        rd = _extract_route(raw, f"route_{len(routes) + 1}", synthesized=False)
        if any(routes_are_too_similar(rd, prev) for prev in routes):
            continue
        routes.append(rd)

    if len(routes) < 3:
        for via in _perpendicular_waypoints(origin, destination):
            if len(routes) >= 3:
                break
            try:
                extra_raw = _fetch_directions([origin, via, destination], alternatives=False, token=tok, session=sess)
            except MapboxError:
                continue
            for raw in extra_raw:
                rd = _extract_route(raw, f"route_{len(routes) + 1}", synthesized=True)
                if any(routes_are_too_similar(rd, prev) for prev in routes):
                    continue
                routes.append(rd)
                break

    final_routes = routes[:3]
    if session is None and token is None and final_routes:
        cache.set(cache_key, final_routes, DIRECTIONS_CACHE_TTL_S)
    return final_routes
