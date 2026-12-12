"""Open-Meteo batched hourly weather client with 0.1-deg + start_date caching and linear interpolation."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Sequence

import requests
from django.core.cache import cache

from routing.services.http import DEFAULT_TIMEOUT_S, build_retry_session

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_TTL_SECONDS = 30 * 60  # 30 minutes
FORECAST_DAYS = 5
MAX_COORDS_PER_REQUEST = 100  # Keep Open-Meteo GET query string well under ~2 KB URL limits


class WeatherError(RuntimeError):
    """Raised when Open-Meteo API requests fail or return invalid payloads."""


@dataclass(frozen=True)
class WeatherSample:
    wind_mph: float
    gust_mph: float
    rain_in_hr: float
    snow_in_hr: float
    clamped: bool = False


@dataclass(frozen=True)
class HourlySeries:
    times: tuple[datetime, ...]
    wind_mph: tuple[float, ...]
    gust_mph: tuple[float, ...]
    rain_in_hr: tuple[float, ...]  # rain + showers
    snow_in_hr: tuple[float, ...]


def round_coord(lat: float, lon: float) -> tuple[float, float]:
    """Round (lat, lon) to 0.1 degree, normalizing -0.0 to 0.0."""
    return (round(lat, 1) + 0.0, round(lon, 1) + 0.0)


def _normalize_window(start_date: date | datetime | str | None) -> tuple[str, dict[str, str]]:
    """Return (cache_window_tag, open_meteo_time_params) for a 5-day (120h) forecast window.

    When given a datetime (or ISO datetime string with a time component), the 120-hour
    window is counted from the departure hour (UTC) via start_hour/end_hour.
    When given a date, uses start_date/end_date covering 5 full UTC days.
    """
    if start_date is None:
        now_hr = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        end_hr = now_hr + timedelta(hours=FORECAST_DAYS * 24)
        s_str = now_hr.strftime("%Y-%m-%dT%H:%M")
        e_str = end_hr.strftime("%Y-%m-%dT%H:%M")
        return s_str, {"start_hour": s_str, "end_hour": e_str}

    if isinstance(start_date, str):
        if "T" in start_date or " " in start_date:
            parsed = datetime.fromisoformat(start_date.replace("Z", "+00:00"))
            start_date = parsed
        else:
            start_date = date.fromisoformat(start_date)

    if isinstance(start_date, datetime):
        dt = (
            start_date.replace(tzinfo=timezone.utc)
            if start_date.tzinfo is None
            else start_date.astimezone(timezone.utc)
        )
        start_hr = dt.replace(minute=0, second=0, microsecond=0)
        end_hr = start_hr + timedelta(hours=FORECAST_DAYS * 24)
        s_str = start_hr.strftime("%Y-%m-%dT%H:%M")
        e_str = end_hr.strftime("%Y-%m-%dT%H:%M")
        return s_str, {"start_hour": s_str, "end_hour": e_str}

    end_d = start_date + timedelta(days=FORECAST_DAYS - 1)
    s_str = start_date.isoformat()
    return s_str, {"start_date": s_str, "end_date": end_d.isoformat()}


def _cache_key(lat_r: float, lon_r: float, window_tag: str) -> str:
    return f"weather:{lat_r:.1f}:{lon_r:.1f}:{window_tag}"


def _parse_hourly_payload(payload: dict) -> HourlySeries:
    hourly = payload.get("hourly") or {}
    raw_times = hourly.get("time") or []
    if not raw_times:
        raise WeatherError("Open-Meteo response missing hourly.time.")

    times = tuple(
        datetime.fromisoformat(t).replace(tzinfo=timezone.utc)
        if datetime.fromisoformat(t).tzinfo is None
        else datetime.fromisoformat(t).astimezone(timezone.utc)
        for t in raw_times
    )

    def _floats(key: str) -> tuple[float, ...]:
        vals = hourly.get(key) or [0.0] * len(times)
        return tuple(0.0 if v is None else float(v) for v in vals)

    wind = _floats("wind_speed_10m")
    gust = _floats("wind_gusts_10m")
    rain = _floats("rain")
    showers = _floats("showers")
    snow = _floats("snowfall")
    combined_rain = tuple(r + s for r, s in zip(rain, showers))

    return HourlySeries(
        times=times,
        wind_mph=wind,
        gust_mph=gust,
        rain_in_hr=combined_rain,
        snow_in_hr=snow,
    )


def fetch_hourly_batch(
    coords: Sequence[tuple[float, float]],
    start_date: date | datetime | str | None = None,
    session=None,
) -> list[HourlySeries]:
    """Fetch 5-day hourly forecasts from start_date (UTC) for many (lat, lon) points in ONE request.

    Deduplicates points rounded to 0.1 deg, caches by (rounded_lat, rounded_lon, start_date)
    with a 30-min TTL, and queries Open-Meteo only for uncached coordinates.
    """
    if not coords:
        return []

    window_tag, time_params = _normalize_window(start_date)

    rounded_per_point = [round_coord(lat, lon) for lat, lon in coords]
    unique_rounded = list(dict.fromkeys(rounded_per_point))

    series_by_rounded: dict[tuple[float, float], HourlySeries] = {}
    missing: list[tuple[float, float]] = []

    for pt in unique_rounded:
        cached = cache.get(_cache_key(pt[0], pt[1], window_tag))
        if cached is not None:
            series_by_rounded[pt] = cached
        else:
            missing.append(pt)

    if missing:
        chunks = [
            missing[start_idx : start_idx + MAX_COORDS_PER_REQUEST]
            for start_idx in range(0, len(missing), MAX_COORDS_PER_REQUEST)
        ]

        def _fetch_chunk(chunk: list[tuple[float, float]], chunk_session) -> list[tuple[tuple[float, float], HourlySeries]]:
            params = {
                "latitude": ",".join(f"{lat:.1f}" for lat, _ in chunk),
                "longitude": ",".join(f"{lon:.1f}" for _, lon in chunk),
                "hourly": "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall",
                "wind_speed_unit": "mph",
                "precipitation_unit": "inch",
                "timezone": "UTC",
                **time_params,
            }
            try:
                resp = chunk_session.get(OPEN_METEO_URL, params=params, timeout=DEFAULT_TIMEOUT_S)
            except requests.RequestException as exc:
                raise WeatherError(f"Open-Meteo request failed: {exc}") from exc
            if resp.status_code >= 400:
                raise WeatherError(f"Open-Meteo failed ({resp.status_code}): {resp.text[:200]}")

            data = resp.json()
            items = data if isinstance(data, list) else [data]
            if len(items) != len(chunk):
                raise WeatherError(
                    f"Open-Meteo returned {len(items)} items for {len(chunk)} coordinates."
                )
            return [(pt, _parse_hourly_payload(item)) for pt, item in zip(chunk, items)]

        if len(chunks) > 1 and session is None:
            with ThreadPoolExecutor(max_workers=min(4, len(chunks))) as pool:
                futures = [pool.submit(_fetch_chunk, ch, build_retry_session()) for ch in chunks]
                chunk_results = [fut.result() for fut in futures]
        else:
            sess = session or build_retry_session()
            chunk_results = [_fetch_chunk(ch, sess) for ch in chunks]

        for pairs in chunk_results:
            for pt, series in pairs:
                series_by_rounded[pt] = series
                cache.set(_cache_key(pt[0], pt[1], window_tag), series, CACHE_TTL_SECONDS)

    return [series_by_rounded[pt] for pt in rounded_per_point]


def interpolate_weather(series: HourlySeries, target_utc: datetime) -> WeatherSample:
    """Linearly interpolate an HourlySeries to any UTC datetime, clamping outside the horizon."""
    dt = (
        target_utc.replace(tzinfo=timezone.utc)
        if target_utc.tzinfo is None
        else target_utc.astimezone(timezone.utc)
    )
    times = series.times
    if not times:
        raise WeatherError("Cannot interpolate empty HourlySeries.")

    if dt <= times[0]:
        return WeatherSample(
            wind_mph=series.wind_mph[0],
            gust_mph=series.gust_mph[0],
            rain_in_hr=series.rain_in_hr[0],
            snow_in_hr=series.snow_in_hr[0],
            clamped=dt < times[0],
        )

    if dt >= times[-1]:
        return WeatherSample(
            wind_mph=series.wind_mph[-1],
            gust_mph=series.gust_mph[-1],
            rain_in_hr=series.rain_in_hr[-1],
            snow_in_hr=series.snow_in_hr[-1],
            clamped=dt > times[-1],
        )

    # Find bracketing index i such that times[i] <= dt <= times[i + 1]
    lo, hi = 0, len(times) - 1
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if times[mid] <= dt:
            lo = mid
        else:
            hi = mid

    t0, t1 = times[lo], times[lo + 1]
    span = (t1 - t0).total_seconds()
    frac = 0.0 if span <= 0 else (dt - t0).total_seconds() / span

    def _lerp(seq: tuple[float, ...]) -> float:
        return seq[lo] + (seq[lo + 1] - seq[lo]) * frac

    return WeatherSample(
        wind_mph=round(_lerp(series.wind_mph), 3),
        gust_mph=round(_lerp(series.gust_mph), 3),
        rain_in_hr=round(_lerp(series.rain_in_hr), 4),
        snow_in_hr=round(_lerp(series.snow_in_hr), 4),
        clamped=False,
    )
