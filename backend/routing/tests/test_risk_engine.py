import pytest
from routing.services.risk_engine import *


@pytest.mark.parametrize("wind,expected", [
    (24.9, Risk.LOW), (25, Risk.MODERATE), (34.9, Risk.MODERATE), (35, Risk.HIGH),
    (44.9, Risk.HIGH), (45, Risk.SEVERE), (54.9, Risk.SEVERE), (55, Risk.NO_TRAVEL),
])
def test_wind_bands_light_load(wind, expected):
    got = assess(wind, 0, 0, 10_000).level
    # light load: only >=55 is forced; 45-54 stays Severe by band
    assert got == expected


@pytest.mark.parametrize("rain,expected", [
    (0.09, Risk.LOW), (0.10, Risk.MODERATE), (0.25, Risk.HIGH), (0.50, Risk.SEVERE),
    (1.00, Risk.SEVERE), (1.01, Risk.NO_TRAVEL),
])
def test_rain_bands(rain, expected):
    assert assess(0, rain, 0, 0).level == expected


@pytest.mark.parametrize("snow,expected", [
    (0.4, Risk.LOW), (0.5, Risk.MODERATE), (1.0, Risk.HIGH), (2.0, Risk.SEVERE),
    (3.0, Risk.SEVERE), (3.01, Risk.NO_TRAVEL),
])
def test_snow_bands(snow, expected):
    assert assess(0, 0, snow, 0).level == expected


def test_load_rules():
    assert assess(45, 0, 0, 30_000).level == Risk.SEVERE        # not > 30k
    assert assess(45, 0, 0, 30_001).level == Risk.NO_TRAVEL
    assert assess(35, 0, 0, 40_000).level == Risk.HIGH          # not > 40k
    assert assess(35, 0, 0, 40_001).level == Risk.SEVERE
    assert assess(55, 0, 0, 0).level == Risk.NO_TRAVEL
    # rules never downgrade: snow no-travel stays no-travel with light wind/load
    assert assess(36, 0, 4.0, 50_000).level == Risk.NO_TRAVEL


def test_worst_condition_wins():
    assert assess(26, 0.6, 0.6, 0).level == Risk.SEVERE


def test_checkpoints_include_destination():
    assert checkpoint_distances(105, 50) == [0, 50, 100, 105]
    assert checkpoint_distances(100, 25) == [0, 25, 50, 75, 100]


def test_miles_sum_to_route_length():
    d = checkpoint_distances(105, 25)
    assert sum(miles_covered(d)) == pytest.approx(105)


def test_recommendation_order():
    d = [0, 50, 100]
    fast_severe = summarize_route("A", 100, 3600, d, [Risk.LOW, Risk.SEVERE, Risk.LOW])
    slow_clean = summarize_route("B", 120, 9000, d, [Risk.LOW, Risk.HIGH, Risk.LOW])
    best, why = recommend([fast_severe, slow_clean])
    assert best.route_id == "B" and "Severe" in why


def test_recommendation_compares_against_fastest_not_runner_up():
    d = [0, 50, 100]
    fastest_severe = summarize_route("A", 100, 3600, d, [Risk.LOW, Risk.SEVERE, Risk.LOW])
    slower_best = summarize_route("B", 120, 5100, d, [Risk.HIGH, Risk.HIGH, Risk.HIGH])  # +25 min, 100 High, 0 Severe
    runner_worse = summarize_route("C", 150, 5400, [0, 50, 100, 150], [Risk.HIGH] * 4)   # 150 High, 0 Severe
    best, why = recommend([fastest_severe, slower_best, runner_worse])
    assert best.route_id == "B"
    assert why == "Fewer Severe miles (0 vs 50) than the fastest route. Adds 25 min."


def test_recommendation_avg_risk_and_fastest_flag():
    d = [0, 50, 100]
    best_fast = summarize_route("A", 100, 3600, d, [Risk.LOW, Risk.LOW, Risk.LOW])
    moderate_slow = summarize_route("B", 100, 4200, d, [Risk.LOW, Risk.MODERATE, Risk.LOW])
    best, why = recommend([moderate_slow, best_fast])
    assert best.route_id == "A"
    assert why == "Lower average risk (0.00 vs 0.50) than the next best route. This route is also the fastest."


def test_recommendation_avg_risk_three_decimals_and_never_calls_slower_fastest():
    # Slower route has avg_risk 0.081, faster route has avg_risk 0.084, no High/Severe miles
    slower = RouteStats("A", 100, 5100, {Risk.LOW: 91.9, Risk.MODERATE: 8.1}, avg_risk=0.081)
    faster = RouteStats("B", 100, 3600, {Risk.LOW: 91.6, Risk.MODERATE: 8.4}, avg_risk=0.084)
    best, why = recommend([faster, slower])
    assert best.route_id == "A"
    assert why == "Lower average risk (0.081 vs 0.084) than the fastest route. Adds 25 min."
    assert "is also the fastest" not in why and "is the fastest" not in why

    # Even when slower by <30 s (rounds to 0 min), must not claim to be the fastest
    slower_10s = RouteStats("A", 100, 3610, {Risk.LOW: 92.0, Risk.MODERATE: 8.0}, avg_risk=0.080)
    faster_10s = RouteStats("B", 100, 3600, {Risk.LOW: 91.6, Risk.MODERATE: 8.4}, avg_risk=0.084)
    best2, why2 = recommend([faster_10s, slower_10s])
    assert best2.route_id == "A"
    assert why2 == "Lower average risk (0.080 vs 0.084) than the fastest route. Adds <1 min."
    assert "the fastest route" in why2 and "is also the fastest" not in why2


def test_no_travel_beats_severe_and_flagged_when_universal():
    d = [0, 50, 100]
    a = summarize_route("A", 100, 1, d, [Risk.LOW, Risk.NO_TRAVEL, Risk.LOW])
    b = summarize_route("B", 100, 1, d, [Risk.SEVERE, Risk.SEVERE, Risk.SEVERE])
    assert recommend([a, b])[0].route_id == "B"
    c = summarize_route("C", 100, 1, d, [Risk.NO_TRAVEL] * 3)
    assert "delaying" in recommend([a, c])[1]


def test_speed_is_last_tiebreaker():
    d = [0, 50, 100]
    a = summarize_route("A", 100, 5000, d, [Risk.LOW] * 3)
    b = summarize_route("B", 100, 4000, d, [Risk.LOW] * 3)
    best, why = recommend([a, b])
    assert best.route_id == "B"
    assert why == "Equivalent weather risk; this route is the fastest."
