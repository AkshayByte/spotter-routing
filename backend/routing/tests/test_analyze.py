from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
import pytest
from django.test import Client

from routing.services.analyze import simplify_douglas_peucker
from routing.services.mapbox import RouteData, _haversine_mi
from routing.services.weather import HourlySeries, WeatherError


def _make_route(route_id: str, lat_offset: float, dist_mi: float = 100.0, dur_s: float = 3600.0) -> RouteData:
    coords = [
        [-87.6, 41.8],
        [-90.0, 39.0 + lat_offset],
        [-96.8, 32.8],
    ]
    return RouteData(
        route_id=route_id,
        distance_mi=dist_mi,
        duration_s=dur_s,
        geometry=coords,
        cumulative_distances_mi=[0.0, dist_mi / 2.0, dist_mi],
        cumulative_durations_s=[0.0, dur_s / 2.0, dur_s],
        synthesized=False,
    )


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


def test_analyze_validation_returns_422_with_field_errors():
    client = Client()
    # origin == destination
    resp = client.post(
        "/api/analyze",
        data={
            "origin": "Chicago, IL",
            "destination": "chicago, il",
            "departure_iso": "2026-12-12T10:00:00-06:00",
            "load_lb": 20000,
            "spacing_mi": 25,
            "scenario": "live",
        },
        content_type="application/json",
    )
    assert resp.status_code == 422
    assert "destination" in resp.json()["errors"]

    # load_lb <= 0 and invalid spacing_mi
    resp2 = client.post(
        "/api/analyze",
        data={
            "origin": [-87.6, 41.8],
            "destination": [-96.8, 32.8],
            "departure_iso": "not-a-date",
            "load_lb": 0,
            "spacing_mi": 15,
            "scenario": "invalid",
        },
        content_type="application/json",
    )
    assert resp2.status_code == 422
    errs = resp2.json()["errors"]
    assert "load_lb" in errs
    assert "spacing_mi" in errs
    assert "departure_iso" in errs
    assert "scenario" in errs


@patch("routing.services.analyze.fetch_hourly_batch")
@patch("routing.services.analyze.get_directions")
def test_analyze_batches_weather_passes_utc_start_date_and_storm_load_rule(mock_dirs, mock_weather):
    # Realistic ~950-mile corridors so Gaussian cells (sigma 60 / 90 / 95 mi) produce ~100 / ~125 / ~150+ High mi
    from routing.services.mapbox import _haversine_mi

    def _long_route(rid: str, mid_lat: float, mid_lng: float, dur_s: float) -> RouteData:
        coords = [[-87.6, 41.8], [mid_lng, mid_lat], [-96.8, 32.8]]
        d1 = _haversine_mi(coords[0], coords[1])
        d2 = _haversine_mi(coords[1], coords[2])
        dist_mi = d1 + d2
        return RouteData(
            route_id=rid,
            distance_mi=dist_mi,
            duration_s=dur_s,
            geometry=coords,
            cumulative_distances_mi=[0.0, d1, dist_mi],
            cumulative_durations_s=[0.0, dur_s * (d1 / dist_mi), dur_s],
            synthesized=False,
        )

    r1 = _long_route("route_1", 35.0, -89.5, dur_s=54650.0)
    r2 = _long_route("route_2", 38.2, -93.4, dur_s=56150.0)  # +25 min
    r3 = _long_route("route_3", 36.4, -91.2, dur_s=56250.0)
    mock_dirs.return_value = [r1, r2, r3]

    base_utc = datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)
    mock_weather.side_effect = lambda coords, start_date=None: [_calm_series(base_utc) for _ in coords]

    client = Client()
    # 2026-12-12T20:00:00-06:00 is 2026-12-13T02:00:00Z
    payload_20k = {
        "origin": [-87.6, 41.8],
        "destination": [-96.8, 32.8],
        "departure_iso": "2026-12-12T20:00:00-06:00",
        "load_lb": 20000,
        "spacing_mi": 25,
        "scenario": "storm",
    }
    resp_20k = client.post("/api/analyze", data=payload_20k, content_type="application/json")
    assert resp_20k.status_code == 200
    data_20k = resp_20k.json()

    assert mock_weather.call_count == 1
    assert mock_weather.call_args.kwargs["start_date"] == datetime(2026, 12, 13, 2, 0, tzinfo=timezone.utc)
    assert len(data_20k["routes"]) == 3
    assert "display_geometry" in data_20k["routes"][0]
    assert "geometry" not in data_20k["routes"][0]

    # At 20,000 lb: route_1 has High miles (0 Severe), route_2 has rain-only High miles (0 Severe), route_1 wins
    r1_20k = data_20k["routes"][0]
    r2_20k = data_20k["routes"][1]
    assert r1_20k["miles_by_level"]["HIGH"] > 0
    assert r1_20k["miles_by_level"]["SEVERE"] == 0
    assert r1_20k["miles_by_level"]["NO_TRAVEL"] == 0
    assert r1_20k["summary"]["overall_level"] == "HIGH"
    assert r2_20k["miles_by_level"]["HIGH"] > r1_20k["miles_by_level"]["HIGH"]
    assert r2_20k["miles_by_level"]["SEVERE"] == 0
    assert data_20k["recommended_route_id"] == "route_1"
    assert "This route is also the fastest." in data_20k["explanation"]
    assert all(isinstance(cp["forecast_clamped"], bool) for cp in r1_20k["checkpoints"])
    assert data_20k["any_forecast_clamped"] is False

    # Same storm at 45,000 lb: route_1 escalates to Severe, route_2 stays High (rain-only) -> flips to route_2
    payload_45k = {**payload_20k, "load_lb": 45000}
    resp_45k = client.post("/api/analyze", data=payload_45k, content_type="application/json")
    assert resp_45k.status_code == 200
    data_45k = resp_45k.json()
    assert data_45k["routes"][0]["miles_by_level"]["SEVERE"] > 0
    assert data_45k["routes"][0]["miles_by_level"]["NO_TRAVEL"] == 0
    assert data_45k["routes"][0]["summary"]["overall_level"] == "SEVERE"
    assert data_45k["routes"][1]["miles_by_level"]["SEVERE"] == 0
    assert data_45k["recommended_route_id"] == "route_2"
    assert "Fewer Severe miles (0 vs" in data_45k["explanation"]
    assert "than the fastest route. Adds 25 min." in data_45k["explanation"]


@patch("routing.services.analyze.fetch_hourly_batch")
@patch("routing.services.analyze.get_directions")
def test_analyze_sets_forecast_clamped_when_eta_exceeds_window(mock_dirs, mock_weather):
    mock_dirs.return_value = [_make_route("route_1", 0.0, dist_mi=100.0, dur_s=3600.0)]
    short_base = datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)
    mock_weather.side_effect = lambda coords, start_date=None: [_calm_series(short_base, hours=2) for _ in coords]

    client = Client()
    resp = client.post(
        "/api/analyze",
        data={
            "origin": [-87.6, 41.8],
            "destination": [-96.8, 32.8],
            "departure_iso": "2026-12-12T05:00:00Z",  # past the 2-hour mock series
            "load_lb": 20000,
            "spacing_mi": 50,
            "scenario": "live",
        },
        content_type="application/json",
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["any_forecast_clamped"] is True
    assert all(cp["forecast_clamped"] is True for cp in data["routes"][0]["checkpoints"])


@patch("routing.services.analyze.fetch_hourly_batch")
@patch("routing.services.analyze.get_directions")
def test_analyze_1800_utc_20h_trip_no_checkpoints_clamped(mock_dirs, mock_weather):
    dep_1800 = datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc)
    # 20-hour trip (72,000 s)
    mock_dirs.return_value = [_make_route("route_1", 0.0, dist_mi=1000.0, dur_s=72000.0)]
    mock_weather.side_effect = lambda coords, start_date=None: [_calm_series(start_date, hours=121) for _ in coords]

    client = Client()
    resp = client.post(
        "/api/analyze",
        data={
            "origin": [-87.6, 41.8],
            "destination": [-96.8, 32.8],
            "departure_iso": "2026-12-12T18:00:00Z",
            "load_lb": 20000,
            "spacing_mi": 50,
            "scenario": "live",
        },
        content_type="application/json",
    )
    assert resp.status_code == 200
    data = resp.json()
    assert mock_weather.call_args.kwargs["start_date"] == dep_1800
    assert data["any_forecast_clamped"] is False
    cps = data["routes"][0]["checkpoints"]
    assert len(cps) == 21
    assert all(cp["forecast_clamped"] is False for cp in cps)


def test_douglas_peucker_caps_at_1500_points_and_preserves_shape():
    # 10,001-point curve with a sharp spike in the middle
    coords = [
        [-87.6 - i * 0.001, 41.8 + (2.0 if i == 5000 else 0.0001 * (i % 7))]
        for i in range(10_001)
    ]
    simplified = simplify_douglas_peucker(coords, max_points=1500)
    assert len(simplified) <= 1500
    assert simplified[0] == coords[0]
    assert simplified[-1] == coords[-1]
    assert coords[5000] in simplified


@patch("routing.services.analyze.fetch_hourly_batch")
@patch("routing.services.analyze.get_directions")
def test_analyze_live_weather_unavailable_on_429_never_marks_low_or_recommends(mock_dirs, mock_weather):
    mock_dirs.return_value = [
        _make_route("route_1", 0.0, dist_mi=100.0, dur_s=3600.0),
        _make_route("route_2", 1.5, dist_mi=110.0, dur_s=4200.0),
    ]
    mock_weather.side_effect = WeatherError("Open-Meteo failed (429): rate limit exceeded")

    client = Client()
    resp = client.post(
        "/api/analyze",
        data={
            "origin": [-87.6, 41.8],
            "destination": [-96.8, 32.8],
            "departure_iso": "2026-12-13T08:00:00Z",
            "load_lb": 45000,
            "spacing_mi": 50,
            "scenario": "live",
        },
        content_type="application/json",
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["weather_unavailable"] is True
    assert data["recommended_route_id"] is None
    assert "Weather unavailable" in data["explanation"]
    for route in data["routes"]:
        assert route["summary"]["overall_level"] == "UNKNOWN"
        assert route["miles_by_level"] is None
        assert route["avg_risk"] is None
        for cp in route["checkpoints"]:
            assert cp["level"] == "UNKNOWN"
            assert cp["wind"] is None
            assert cp["risk"] is None


@patch("routing.services.analyze.fetch_hourly_batch")
@patch("routing.services.analyze.get_directions")
def test_analyze_storm_uses_zero_weather_baseline_when_open_meteo_fails(mock_dirs, mock_weather):
    def _long_route(rid: str, mid_lat: float, mid_lng: float, dur_s: float) -> RouteData:
        coords = [[-87.6, 41.8], [mid_lng, mid_lat], [-96.8, 32.8]]
        d1 = _haversine_mi(coords[0], coords[1])
        d2 = _haversine_mi(coords[1], coords[2])
        dist_mi = d1 + d2
        return RouteData(
            route_id=rid,
            distance_mi=dist_mi,
            duration_s=dur_s,
            geometry=coords,
            cumulative_distances_mi=[0.0, d1, dist_mi],
            cumulative_durations_s=[0.0, dur_s * (d1 / dist_mi), dur_s],
        )

    mock_dirs.return_value = [
        _long_route("route_1", 35.0, -89.5, dur_s=54650.0),
        _long_route("route_2", 38.2, -93.4, dur_s=56150.0),
    ]
    mock_weather.side_effect = WeatherError("Open-Meteo failed (429): rate limit exceeded")

    client = Client()
    resp_20k = client.post(
        "/api/analyze",
        data={
            "origin": [-87.6, 41.8],
            "destination": [-96.8, 32.8],
            "departure_iso": "2026-12-13T08:00:00Z",
            "load_lb": 20000,
            "spacing_mi": 25,
            "scenario": "storm",
        },
        content_type="application/json",
    )
    assert resp_20k.status_code == 200
    d20 = resp_20k.json()
    assert d20["weather_unavailable"] is False
    assert d20["recommended_route_id"] == "route_1"
    # Baseline outside storm cell is exact zero weather
    cp0 = d20["routes"][0]["checkpoints"][0]
    assert cp0["wind"] == 0.0 and cp0["gust"] == 0.0 and cp0["rain"] == 0.0 and cp0["snow"] == 0.0

    resp_45k = client.post(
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
    )
    assert resp_45k.status_code == 200
    d45 = resp_45k.json()
    assert d45["recommended_route_id"] == "route_2"
    assert d45["routes"][0]["miles_by_level"]["SEVERE"] > 0
