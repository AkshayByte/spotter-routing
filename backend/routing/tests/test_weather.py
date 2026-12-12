from datetime import date, datetime, timedelta, timezone
import logging
from unittest.mock import MagicMock
import pytest
import requests
from django.core.cache import cache

from routing.services.weather import (
    DEFAULT_OPEN_METEO_URL,
    HourlySeries,
    OPEN_METEO_URL,
    WeatherError,
    fetch_hourly_batch,
    interpolate_weather,
)


def _mock_response(status_code=200, payload=None, text="", reason=""):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload
    resp.text = text
    resp.reason = reason
    return resp


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()
    yield
    cache.clear()


def test_fetch_hourly_batch_uses_start_date_5_day_window_and_cache_key():
    payload = [
        {
            "hourly": {
                "time": ["2026-12-12T00:00", "2026-12-12T01:00"],
                "wind_speed_10m": [10.0, 20.0],
                "wind_gusts_10m": [15.0, 30.0],
                "rain": [0.1, 0.2],
                "showers": [0.05, 0.1],
                "snowfall": [0.0, 0.5],
            }
        },
        {
            "hourly": {
                "time": ["2026-12-12T00:00", "2026-12-12T01:00"],
                "wind_speed_10m": [30.0, 40.0],
                "wind_gusts_10m": [40.0, 50.0],
                "rain": [0.0, 0.0],
                "showers": [0.0, 0.0],
                "snowfall": [1.0, 2.0],
            }
        },
    ]
    session = MagicMock()
    session.get.return_value = _mock_response(200, payload)

    coords = [(41.88, -87.63), (41.91, -87.61), (42.52, -88.14)]
    start = date(2026, 12, 12)
    result = fetch_hourly_batch(coords, start_date=start, session=session)

    assert len(result) == 3
    assert session.get.call_count == 1
    sent_params = session.get.call_args.kwargs["params"]
    assert sent_params["latitude"] == "41.9,42.5"
    assert sent_params["longitude"] == "-87.6,-88.1"
    assert sent_params["start_date"] == "2026-12-12"
    assert sent_params["end_date"] == "2026-12-16"
    assert result[0].rain_in_hr == pytest.approx((0.15, 0.3))
    assert result[0] == result[1]

    # Same start_date hits cache
    result_cached = fetch_hourly_batch(coords, start_date=start, session=session)
    assert session.get.call_count == 1
    assert result_cached == result

    # Different start_date misses cache and requests new window
    fetch_hourly_batch(coords, start_date=date(2026, 12, 13), session=session)
    assert session.get.call_count == 2
    assert session.get.call_args.kwargs["params"]["start_date"] == "2026-12-13"
    assert session.get.call_args.kwargs["params"]["end_date"] == "2026-12-17"


def test_fetch_hourly_batch_single_dict_and_error():
    single_payload = {
        "hourly": {
            "time": ["2026-12-12T00:00"],
            "wind_speed_10m": [12.0],
            "wind_gusts_10m": [18.0],
            "rain": [0.0],
            "showers": [0.0],
            "snowfall": [0.0],
        }
    }
    session = MagicMock()
    session.get.return_value = _mock_response(200, single_payload)
    res = fetch_hourly_batch([(40.0, -74.0)], start_date=date(2026, 12, 12), session=session)
    assert len(res) == 1
    assert res[0].wind_mph == (12.0,)

    cache.clear()
    session.get.return_value = _mock_response(429, text="Too Many Requests")
    with pytest.raises(WeatherError, match="429"):
        fetch_hourly_batch([(40.0, -74.0)], session=session)

    cache.clear()
    session.get.side_effect = requests.Timeout("timed out")
    with pytest.raises(WeatherError, match="timed out"):
        fetch_hourly_batch([(40.0, -74.0)], session=session)


def test_interpolate_weather_boundaries_and_clamping():
    base = datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)
    hours = 120  # 5 days: hour 0 .. hour 119
    # Non-linear wind at hour 48 so any accidental blending is detectable
    winds = [float(i) for i in range(hours)]
    winds[47] = 10.0
    winds[48] = 50.0
    winds[49] = 20.0
    series = HourlySeries(
        times=tuple(base + timedelta(hours=i) for i in range(hours)),
        wind_mph=tuple(winds),
        gust_mph=tuple(float(i * 2) for i in range(hours)),
        rain_in_hr=tuple(round(i * 0.01, 4) for i in range(hours)),
        snow_in_hr=tuple(0.0 for _ in range(hours)),
    )

    # Hour 0 (exact start)
    s0 = interpolate_weather(series, base)
    assert s0.clamped is False
    assert s0.wind_mph == pytest.approx(0.0)

    # Exact hour boundary (hour 48 -> no blending with 47 or 49)
    s48 = interpolate_weather(series, base + timedelta(hours=48))
    assert s48.clamped is False
    assert s48.wind_mph == pytest.approx(50.0)
    assert s48.gust_mph == pytest.approx(96.0)

    # Hour 100 (fractional 100.5 -> linear interpolation)
    s100 = interpolate_weather(series, base + timedelta(hours=100, minutes=30))
    assert s100.clamped is False
    assert s100.wind_mph == pytest.approx(100.5)

    # Hour 119 (last valid hour -> not clamped)
    s119 = interpolate_weather(series, base + timedelta(hours=119))
    assert s119.clamped is False
    assert s119.wind_mph == pytest.approx(119.0)

    # Hour 130 (beyond 120-hour series -> clamped to hour 119)
    s130 = interpolate_weather(series, base + timedelta(hours=130))
    assert s130.clamped is True
    assert s130.wind_mph == pytest.approx(119.0)

    # Before series start -> clamped to hour 0
    before = interpolate_weather(series, base - timedelta(minutes=1))
    assert before.clamped is True
    assert before.wind_mph == pytest.approx(0.0)


def test_departure_1800_utc_20h_trip_window_counted_from_departure_hour():
    # Window requested for departure 18:00 UTC counts 120h from 18:00Z -> end_hour +5d 18:00Z
    dep = datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc)
    times_121 = [(dep + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(121)]
    payload = {
        "hourly": {
            "time": times_121,
            "wind_speed_10m": [10.0 + h * 0.1 for h in range(121)],
            "wind_gusts_10m": [15.0 for _ in range(121)],
            "rain": [0.0 for _ in range(121)],
            "showers": [0.0 for _ in range(121)],
            "snowfall": [0.0 for _ in range(121)],
        }
    }
    session = MagicMock()
    session.get.return_value = _mock_response(200, payload)

    series = fetch_hourly_batch([(41.88, -87.63)], start_date=dep, session=session)[0]
    sent_params = session.get.call_args.kwargs["params"]
    assert sent_params["start_hour"] == "2026-12-12T18:00"
    assert sent_params["end_hour"] == "2026-12-17T18:00"
    assert series.times[0] == dep

    # Checkpoints across a 20-hour trip (0h, 10h, 20h) -> none are clamped
    for offset_h in (0, 10, 20):
        sample = interpolate_weather(series, dep + timedelta(hours=offset_h))
        assert sample.clamped is False


def test_fetch_hourly_batch_chunks_large_coordinate_lists():
    coords = [(30.0 + i * 0.1, -90.0) for i in range(150)]
    dep = datetime(2026, 12, 12, 8, 0, tzinfo=timezone.utc)

    def _side_effect(url, params=None, timeout=None):
        lats = params["latitude"].split(",")
        items = [
            {
                "hourly": {
                    "time": ["2026-12-12T08:00"],
                    "wind_speed_10m": [float(lat)],
                    "wind_gusts_10m": [0.0],
                    "rain": [0.0],
                    "showers": [0.0],
                    "snowfall": [0.0],
                }
            }
            for lat in lats
        ]
        return _mock_response(200, items if len(items) > 1 else items[0])

    session = MagicMock()
    session.get.side_effect = _side_effect

    res = fetch_hourly_batch(coords, start_date=dep, session=session)
    assert session.get.call_count == 2  # 100 + 50
    assert len(res) == 150
    assert res[0].wind_mph == (30.0,)
    assert res[149].wind_mph == (44.9,)


def test_fetch_hourly_batch_fetches_chunks_in_parallel_when_no_session(monkeypatch):
    coords = [(30.0 + i * 0.1, -90.0) for i in range(150)]
    dep = datetime(2026, 12, 12, 8, 0, tzinfo=timezone.utc)

    def _make_session():
        sess = MagicMock()

        def _get(url, params=None, timeout=None):
            lats = params["latitude"].split(",")
            items = [
                {
                    "hourly": {
                        "time": ["2026-12-12T08:00"],
                        "wind_speed_10m": [float(lat)],
                        "wind_gusts_10m": [0.0],
                        "rain": [0.0],
                        "showers": [0.0],
                        "snowfall": [0.0],
                    }
                }
                for lat in lats
            ]
            return _mock_response(200, items if len(items) > 1 else items[0])

        sess.get.side_effect = _get
        return sess

    monkeypatch.setattr("routing.services.weather.get_shared_session", _make_session)
    res = fetch_hourly_batch(coords, start_date=dep)
    assert len(res) == 150
    assert res[0].wind_mph == (30.0,)
    assert res[149].wind_mph == (44.9,)


def test_open_meteo_url_default_and_env_override(monkeypatch):
    assert OPEN_METEO_URL == DEFAULT_OPEN_METEO_URL == "https://api.open-meteo.com/v1/forecast"

    single_payload = {
        "hourly": {
            "time": ["2026-12-12T00:00"],
            "wind_speed_10m": [10.0],
            "wind_gusts_10m": [15.0],
            "rain": [0.0],
            "showers": [0.0],
            "snowfall": [0.0],
        }
    }
    session = MagicMock()
    session.get.return_value = _mock_response(200, single_payload)

    # Default URL used when env var is unset
    monkeypatch.delenv("OPEN_METEO_URL", raising=False)
    fetch_hourly_batch([(40.0, -74.0)], start_date=date(2026, 12, 12), session=session)
    assert session.get.call_args.args[0] == "https://api.open-meteo.com/v1/forecast"

    # Env var overrides URL
    cache.clear()
    custom_url = "https://proxy.example.com/v1/forecast"
    monkeypatch.setenv("OPEN_METEO_URL", custom_url)
    fetch_hourly_batch([(40.0, -74.0)], start_date=date(2026, 12, 12), session=session)
    assert session.get.call_args.args[0] == custom_url


def test_weather_failures_log_status_and_reason(caplog):
    dep = date(2026, 12, 12)
    session = MagicMock()

    with caplog.at_level(logging.WARNING, logger="routing.services.weather"):
        # 1. HTTP >= 400 logs status + reason
        session.get.return_value = _mock_response(
            429,
            text='{"error":true,"reason":"Minutely limit exceeded"}',
            reason="Too Many Requests",
        )
        with pytest.raises(WeatherError, match="429"):
            fetch_hourly_batch([(40.0, -74.0)], start_date=dep, session=session)
        assert any("429" in r.message and "Too Many Requests" in r.message for r in caplog.records)

        # 2. RequestException with attached HTTP response logs status + reason
        caplog.clear()
        err_resp = _mock_response(503, text="Upstream down", reason="Service Unavailable")
        session.get.side_effect = requests.HTTPError("503 Server Error", response=err_resp)
        with pytest.raises(WeatherError, match="503"):
            fetch_hourly_batch([(40.0, -74.0)], start_date=dep, session=session)
        assert any("503" in r.message and "Service Unavailable" in r.message for r in caplog.records)

        # 3. Network timeout without HTTP response logs exception type and reason
        caplog.clear()
        session.get.side_effect = requests.Timeout("timed out after 10s")
        with pytest.raises(WeatherError, match="timed out"):
            fetch_hourly_batch([(40.0, -74.0)], start_date=dep, session=session)
        assert any("request_exception" in r.message and "Timeout" in r.message for r in caplog.records)

        # 4. Invalid JSON logs HTTP status and invalid_json reason
        caplog.clear()
        session.get.side_effect = None
        bad_json_resp = _mock_response(200, text="not-json", reason="OK")
        bad_json_resp.json.side_effect = ValueError("No JSON")
        session.get.return_value = bad_json_resp
        with pytest.raises(WeatherError, match="invalid JSON"):
            fetch_hourly_batch([(40.0, -74.0)], start_date=dep, session=session)
        assert any("200" in r.message and "invalid_json" in r.message for r in caplog.records)

        # 5. Missing hourly.time logs reason
        caplog.clear()
        session.get.return_value = _mock_response(200, payload={"error": True, "reason": "Bad parameter"})
        with pytest.raises(WeatherError, match="missing hourly.time"):
            fetch_hourly_batch([(40.0, -74.0)], start_date=dep, session=session)
        assert any("200" in r.message and "Bad parameter" in r.message for r in caplog.records)
