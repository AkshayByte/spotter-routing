from unittest.mock import MagicMock
import pytest

from routing.services.mapbox import (
    METERS_TO_MILES,
    MapboxError,
    RouteData,
    check_routes,
    geocode,
    get_directions,
    routes_are_too_similar,
    validate_route_totals,
)


def _mock_response(status_code=200, payload=None, text=""):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = payload or {}
    resp.text = text
    return resp


def test_geocode_returns_suggestions():
    session = MagicMock()
    session.get.return_value = _mock_response(
        200,
        {
            "features": [
                {"id": "place.1", "place_name": "Chicago, IL, USA", "center": [-87.6298, 41.8781]},
                {"id": "place.2", "place_name": "Chicago Heights, IL, USA", "center": [-87.6356, 41.5061]},
            ]
        },
    )
    results = geocode("Chicago", limit=2, token="pk.test", session=session)
    assert len(results) == 2
    assert results[0].place_name == "Chicago, IL, USA"
    assert results[0].lng == pytest.approx(-87.6298)
    assert results[0].lat == pytest.approx(41.8781)
    assert session.get.call_args.kwargs["params"]["autocomplete"] == "true"


def test_geocode_empty_query_and_error():
    assert geocode("   ", token="pk.test") == []
    session = MagicMock()
    session.get.return_value = _mock_response(401, text="Unauthorized")
    with pytest.raises(MapboxError):
        geocode("Chicago", token="pk.bad", session=session)


def test_get_directions_uses_annotations_and_returns_three_distinct_routes():
    def make_raw(dist_m, dur_s, mid_lat):
        return {
            "distance": dist_m,
            "duration": dur_s,
            "geometry": {"coordinates": [[-87.6, 41.8], [-88.0, mid_lat], [-88.5, 42.0]]},
            "legs": [
                {
                    "annotation": {
                        "distance": [dist_m * 0.4, dist_m * 0.6],
                        "duration": [dur_s * 0.4, dur_s * 0.6],
                    }
                }
            ],
        }

    session = MagicMock()
    session.get.return_value = _mock_response(
        200,
        {
            "code": "Ok",
            "routes": [
                make_raw(10000, 600, 41.9),
                make_raw(12000, 700, 42.3),
                make_raw(14000, 800, 41.4),
            ],
        },
    )

    routes = get_directions((-87.6, 41.8), (-88.5, 42.0), token="pk.test", session=session)
    assert len(routes) == 3
    assert session.get.call_count == 1
    r0 = routes[0]
    assert r0.synthesized is False
    assert r0.distance_mi == pytest.approx(10000 * METERS_TO_MILES)
    assert r0.duration_s == pytest.approx(600.0)
    assert r0.cumulative_distances_mi[0] == 0.0
    assert r0.cumulative_distances_mi[1] == pytest.approx(4000 * METERS_TO_MILES)
    assert r0.cumulative_distances_mi[-1] == pytest.approx(r0.distance_mi)
    assert r0.cumulative_durations_s[-1] == pytest.approx(600.0)


def test_get_directions_synthesizes_via_waypoint_routes_when_fewer_than_three():
    primary = {
        "distance": 100_000,
        "duration": 3600,
        "geometry": {"coordinates": [[-87.6, 41.8], [-88.3, 41.8], [-89.0, 41.8]]},
        "legs": [{"annotation": {"distance": [50_000, 50_000], "duration": [1800, 1800]}}],
    }
    via1 = {
        "distance": 115_000,
        "duration": 4200,
        "geometry": {"coordinates": [[-87.6, 41.8], [-88.3, 42.1], [-89.0, 41.8]]},
        "legs": [],
    }
    via2 = {
        "distance": 120_000,
        "duration": 4500,
        "geometry": {"coordinates": [[-87.6, 41.8], [-88.3, 41.5], [-89.0, 41.8]]},
        "legs": [],
    }

    session = MagicMock()
    session.get.side_effect = [
        _mock_response(200, {"code": "Ok", "routes": [primary]}),
        _mock_response(200, {"code": "Ok", "routes": [via1]}),
        _mock_response(200, {"code": "Ok", "routes": [via2]}),
    ]

    routes = get_directions((-87.6, 41.8), (-89.0, 41.8), token="pk.test", session=session)
    assert len(routes) == 3
    assert session.get.call_count == 3
    assert routes[0].synthesized is False
    assert routes[1].synthesized is True
    assert routes[2].synthesized is True
    assert len(routes[1].cumulative_distances_mi) == 3
    assert routes[1].cumulative_distances_mi[-1] == pytest.approx(115_000 * METERS_TO_MILES)
    assert routes[1].cumulative_durations_s[-1] == pytest.approx(4200.0)


def test_validate_route_totals_and_check_routes_tolerance():
    good = RouteData(
        route_id="r1",
        distance_mi=100.0,
        duration_s=3600.0,
        geometry=[[-87.6, 41.8], [-88.5, 42.0]],
        cumulative_distances_mi=[0.0, 100.4],  # 0.4% off -> ok
        cumulative_durations_s=[0.0, 3585.0],  # 0.42% off -> ok
    )
    assert validate_route_totals(good) is True

    bad = RouteData(
        route_id="r_bad",
        distance_mi=100.0,
        duration_s=3600.0,
        geometry=[[-87.6, 41.8], [-88.5, 42.0]],
        cumulative_distances_mi=[0.0, 102.0],  # 2% off -> fail
        cumulative_durations_s=[0.0, 3600.0],
    )
    assert validate_route_totals(bad) is False
    with pytest.raises(MapboxError):
        check_routes([bad])


def test_truncated_cumulative_array_raises_clear_error_naming_route_and_value():
    truncated = RouteData(
        route_id="route_trunc",
        distance_mi=100.0,
        duration_s=3600.0,
        geometry=[[-87.6, 41.8], [-88.0, 41.9], [-88.5, 42.0]],
        cumulative_distances_mi=[0.0, 50.0],  # truncated before 100.0
        cumulative_durations_s=[0.0, 1800.0],
    )
    assert validate_route_totals(truncated) is False
    with pytest.raises(MapboxError) as exc_info:
        check_routes([truncated])
    msg = str(exc_info.value)
    assert "route_trunc" in msg
    assert "50.00" in msg
    assert "100.00" in msg


def test_short_route_inside_longer_route_detected_as_duplicate():
    longer_coords = [[-87.6 - i * 0.1, 41.8] for i in range(20)]
    shorter_coords = longer_coords[:10]  # wholly contained inside longer_coords
    longer = RouteData("r_long", 200.0, 7200.0, longer_coords, [0.0, 200.0], [0.0, 7200.0])
    shorter = RouteData("r_short", 100.0, 3600.0, shorter_coords, [0.0, 100.0], [0.0, 3600.0])

    assert routes_are_too_similar(shorter, longer) is True
    assert routes_are_too_similar(longer, shorter) is True
    assert [r.route_id for r in check_routes([longer, shorter])] == ["r_long"]
    assert [r.route_id for r in check_routes([shorter, longer])] == ["r_short"]


def test_routes_are_too_similar_rejects_near_duplicate_and_synthesizes_another():
    base_coords = [[-87.6 - i * 0.1, 41.8] for i in range(20)]
    near_dup_coords = [[-87.6 - i * 0.1, 41.8005] for i in range(20)]  # ~55 m offset -> >90% within 200 m
    distinct_coords = [[-87.6 - i * 0.1, 42.2] for i in range(20)]

    r1 = RouteData("r1", 100.0, 3600.0, base_coords, [0.0, 100.0], [0.0, 3600.0])
    r_dup = RouteData("r2", 100.1, 3610.0, near_dup_coords, [0.0, 100.1], [0.0, 3610.0])
    r_diff = RouteData("r3", 110.0, 4000.0, distinct_coords, [0.0, 110.0], [0.0, 4000.0])

    assert routes_are_too_similar(r1, r_dup) is True
    assert routes_are_too_similar(r1, r_diff) is False
    filtered = check_routes([r1, r_dup, r_diff])
    assert [r.route_id for r in filtered] == ["r1", "r3"]

    # In get_directions, a >90% overlapping alternative is rejected and replaced via via-waypoint
    session = MagicMock()
    session.get.side_effect = [
        _mock_response(
            200,
            {
                "code": "Ok",
                "routes": [
                    {"distance": 100_000, "duration": 3600, "geometry": {"coordinates": base_coords}, "legs": []},
                    {"distance": 100_100, "duration": 3610, "geometry": {"coordinates": near_dup_coords}, "legs": []},
                ],
            },
        ),
        _mock_response(
            200,
            {"code": "Ok", "routes": [{"distance": 112_000, "duration": 4100, "geometry": {"coordinates": distinct_coords}, "legs": []}]},
        ),
        _mock_response(
            200,
            {
                "code": "Ok",
                "routes": [
                    {
                        "distance": 118_000,
                        "duration": 4300,
                        "geometry": {"coordinates": [[-87.6 - i * 0.1, 41.3] for i in range(20)]},
                        "legs": [],
                    }
                ],
            },
        ),
    ]
    routes = get_directions((-87.6, 41.8), (-89.5, 41.8), token="pk.test", session=session)
    assert len(routes) == 3
    assert routes[0].synthesized is False
    assert routes[1].synthesized is True
    assert routes[2].synthesized is True


def test_get_directions_caches_for_30_min_and_retry_ignores_retry_after(monkeypatch):
    from django.core.cache import cache
    from routing.services.http import build_retry_session

    cache.clear()
    sess = build_retry_session()
    adapter = sess.get_adapter("https://")
    assert adapter.max_retries.respect_retry_after_header is False

    raw = {
        "distance": 100_000,
        "duration": 3600,
        "geometry": {"coordinates": [[-87.6, 41.8], [-88.3, 41.9], [-89.0, 41.8]]},
        "legs": [],
    }
    mock_sess = MagicMock()
    mock_sess.get.return_value = _mock_response(200, {"code": "Ok", "routes": [raw, raw, raw]})
    # Distinct alternatives so 1 HTTP call returns 3 unique routes
    r1 = {**raw, "geometry": {"coordinates": [[-87.6, 41.8], [-88.3, 41.8], [-89.0, 41.8]]}}
    r2 = {**raw, "geometry": {"coordinates": [[-87.6, 41.8], [-88.3, 42.2], [-89.0, 41.8]]}}
    r3 = {**raw, "geometry": {"coordinates": [[-87.6, 41.8], [-88.3, 41.4], [-89.0, 41.8]]}}
    mock_sess.get.return_value = _mock_response(200, {"code": "Ok", "routes": [r1, r2, r3]})

    monkeypatch.setattr("routing.services.mapbox.get_shared_session", lambda: mock_sess)
    monkeypatch.setattr("routing.services.mapbox._get_token", lambda token=None: "pk.test")

    first = get_directions((-87.6, 41.8), (-89.0, 41.8))
    second = get_directions((-87.6, 41.8), (-89.0, 41.8))
    assert mock_sess.get.call_count == 1
    assert first == second
    cache.clear()
