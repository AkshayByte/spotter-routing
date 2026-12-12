from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from django.core.cache import cache
from django.test import Client
import pytest

from routing.services.heatmap import build_corridor_points, generate_heatmap
from routing.services.mapbox import RouteData, _haversine_mi
from routing.services.weather import HourlySeries


def _calm_series(start_utc: datetime, hours: int = 120) -> HourlySeries:
    times = tuple(start_utc + timedelta(hours=h) for h in range(hours))
    zeros = tuple(0.0 for _ in times)
    return HourlySeries(
        times=times,
        wind_mph=tuple(8.0 for _ in times),
        gust_mph=tuple(12.0 for _ in times),
        rain_in_hr=zeros,
        snow_in_hr=zeros,
    )


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()
    yield
    cache.clear()


def test_heatmap_validation_returns_422():
    client = Client()
    resp = client.post(
        "/api/heatmap",
        data={
            "geometries": [],
            "max_duration_s": 0,
            "load_lb": -5,
            "departure_iso": "bad",
            "scenario": "invalid",
        },
        content_type="application/json",
    )
    assert resp.status_code == 422
    errs = resp.json()["errors"]
    assert "geometries" in errs
    assert "max_duration_s" in errs
    assert "load_lb" in errs
    assert "departure_iso" in errs
    assert "scenario" in errs


def test_corridor_points_deduplicate_and_cap_at_300():
    # Three 1,200-mile overlapping corridors -> > 300 raw points at 10 mi spacing, widened & capped <= 300
    r1 = [[-87.6 - i * 0.08, 41.8 - i * 0.05] for i in range(200)]
    r2 = [[-87.6 - i * 0.08, 41.82 - i * 0.05] for i in range(200)]  # overlaps r1
    r3 = [[-87.6 - i * 0.08, 40.5 - i * 0.04] for i in range(200)]
    pts = build_corridor_points([r1, r2, r3])
    assert 1 < len(pts) <= 300


@patch("routing.services.heatmap.fetch_hourly_batch")
def test_heatmap_returns_r0_to_r48_and_gzip_header(mock_weather):
    dep = datetime(2026, 12, 13, 8, 0, tzinfo=timezone.utc)
    mock_weather.side_effect = lambda coords, start_date=None: [_calm_series(dep) for _ in coords]

    client = Client()
    resp = client.post(
        "/api/heatmap",
        data={
            "geometries": [[[-87.6, 41.8], [-90.0, 38.0], [-96.8, 32.8]]],
            "max_duration_s": 54000,
            "load_lb": 45000,
            "departure_iso": "2026-12-13T08:00:00Z",
            "scenario": "live",
        },
        content_type="application/json",
        HTTP_ACCEPT_ENCODING="gzip",
    )
    assert resp.status_code == 200
    assert resp.headers.get("Content-Encoding") == "gzip"

    import gzip
    import json

    fc = json.loads(gzip.decompress(resp.content).decode("utf-8"))
    assert fc["type"] == "FeatureCollection"
    assert 1 <= len(fc["features"]) <= 300
    props = fc["features"][0]["properties"]
    for h in range(49):
        assert f"r{h}" in props
        assert 0 <= props[f"r{h}"] <= 4


@patch("routing.services.heatmap.fetch_hourly_batch")
@patch("routing.services.analyze.fetch_hourly_batch")
@patch("routing.services.analyze.get_directions")
def test_heatmap_and_analyze_agree_on_storm_during_trip_then_drift(
    mock_dirs,
    mock_analyze_weather,
    mock_heatmap_weather,
):
    coords = [[-87.6, 41.8], [-90.1, 35.6], [-96.8, 32.8]]
    d1 = _haversine_mi(coords[0], coords[1])
    d2 = _haversine_mi(coords[1], coords[2])
    dist = d1 + d2
    dur_s = 54000.0  # 15 hours
    route = RouteData(
        route_id="route_1",
        distance_mi=dist,
        duration_s=dur_s,
        geometry=coords,
        cumulative_distances_mi=[0.0, d1, dist],
        cumulative_durations_s=[0.0, dur_s * (d1 / dist), dur_s],
    )
    mock_dirs.return_value = [route]

    dep = datetime(2026, 12, 13, 8, 0, tzinfo=timezone.utc)
    mock_analyze_weather.side_effect = lambda c, start_date=None: [_calm_series(dep) for _ in c]
    mock_heatmap_weather.side_effect = lambda c, start_date=None: [_calm_series(dep) for _ in c]

    client = Client()
    analyze_resp = client.post(
        "/api/analyze",
        data={
            "origin": [-87.6, 41.8],
            "destination": [-96.8, 32.8],
            "departure_iso": "2026-12-13T08:00:00Z",
            "load_lb": 45000,
            "spacing_mi": 25,
            "scenario": "storm",
        },
        content_type="application/json",
    ).json()

    hm = generate_heatmap(
        geometries=[analyze_resp["routes"][0]["display_geometry"]],
        max_duration_s=dur_s,
        load_lb=45000,
        departure_utc=dep,
        scenario="storm",
    )

    # Find the SEVERE checkpoint near route_1 midpoint from analyze
    severe_cp = next(cp for cp in analyze_resp["routes"][0]["checkpoints"] if cp["level"] == "SEVERE")

    # Find the nearest heatmap feature to that checkpoint
    nearest_feat = min(
        hm["features"],
        key=lambda f: _haversine_mi(f["geometry"]["coordinates"], [severe_cp["lng"], severe_cp["lat"]]),
    )
    dist_apart = _haversine_mi(nearest_feat["geometry"]["coordinates"], [severe_cp["lng"], severe_cp["lat"]])
    assert dist_apart < 10.0

    # During the trip (hours 0..15), the storm cell hasn't drifted -> agrees with analyze (SEVERE = 3)
    props = nearest_feat["properties"]
    assert props["r7"] == 3  # SEVERE
    assert props["r15"] == 3  # Still SEVERE at arrival (hour 15)

    # Well after arrival (hour 48), the storm has drifted eastward & weakened
    assert props["r48"] < props["r15"]
