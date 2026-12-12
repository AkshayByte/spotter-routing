"""Pure, framework-free weather risk + route ranking logic.

Drop into backend/apps/routing/services/. No Django, no network: easy to unit test.
Boundary convention (documented in README): lower tiers are half-open [lo, hi).
Wind >= 55 is No Travel (inclusive); rain > 1.00 and snow > 3.0 are No Travel
(strict, so exactly 1.00 in/hr rain or 3.0 in/hr snow is still Severe, per the table).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from datetime import datetime, timedelta
from typing import Sequence


class Risk(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4


# (threshold, strict) for MODERATE, HIGH, SEVERE, NO_TRAVEL
WIND_CUTS = [(25, False), (35, False), (45, False), (55, False)]
RAIN_CUTS = [(0.10, False), (0.25, False), (0.50, False), (1.00, True)]
SNOW_CUTS = [(0.5, False), (1.0, False), (2.0, False), (3.0, True)]

_LEVELS = (Risk.MODERATE, Risk.HIGH, Risk.SEVERE, Risk.NO_TRAVEL)


def _band(value: float, cuts) -> Risk:
    level = Risk.LOW
    for lvl, (thr, strict) in zip(_LEVELS, cuts):
        if (value > thr) if strict else (value >= thr):
            level = lvl
    return level


@dataclass(frozen=True)
class Assessment:
    level: Risk
    wind_level: Risk
    rain_level: Risk
    snow_level: Risk
    reasons: tuple[str, ...] = ()


def assess(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lb: float) -> Assessment:
    """Classify one checkpoint. Overall level = worst condition, then load rules escalate."""
    w, r, s = _band(wind_mph, WIND_CUTS), _band(rain_in_hr, RAIN_CUTS), _band(snow_in_hr, SNOW_CUTS)
    level = max(w, r, s)
    reasons: list[str] = []
    if level > Risk.LOW:
        worst = max((w, "wind"), (r, "rain"), (s, "snow"), key=lambda x: x[0])
        reasons.append(f"{worst[1]} -> {worst[0].name}")

    # Load rules (only ever escalate)
    if wind_mph >= 55:
        level = Risk.NO_TRAVEL
        reasons.append("wind >= 55 mph: no travel for any load")
    elif 45 <= wind_mph < 55 and load_lb > 30_000:
        level = Risk.NO_TRAVEL
        reasons.append("wind 45-54 mph with load > 30,000 lb: no travel")
    elif 35 <= wind_mph < 45 and load_lb > 40_000 and level < Risk.SEVERE:
        level = Risk.SEVERE
        reasons.append("wind 35-44 mph with load > 40,000 lb: severe")
    return Assessment(level, w, r, s, tuple(reasons))


# ---------- sampling, ETA, mileage ----------

def checkpoint_distances(total_mi: float, spacing_mi: float) -> list[float]:
    """0, spacing, 2*spacing ... always including the destination."""
    if spacing_mi <= 0:
        raise ValueError("spacing must be positive")
    pts, d = [], 0.0
    while d < total_mi:
        pts.append(round(d, 4))
        d += spacing_mi
    pts.append(round(total_mi, 4))
    return pts


def eta_at(departure: datetime, duration_s: float, total_mi: float, at_mi: float) -> datetime:
    """Linear ETA. Prefer cumulative per-step durations from the routing API when available."""
    frac = 0.0 if total_mi == 0 else min(max(at_mi / total_mi, 0.0), 1.0)
    return departure + timedelta(seconds=duration_s * frac)


def miles_covered(distances: Sequence[float]) -> list[float]:
    """Each checkpoint 'owns' half the gap to each neighbour, so the miles sum to the route length."""
    n = len(distances)
    if n == 1:
        return [0.0]
    out = []
    for i, d in enumerate(distances):
        lo = d if i == 0 else (distances[i - 1] + d) / 2
        hi = d if i == n - 1 else (d + distances[i + 1]) / 2
        out.append(hi - lo)
    return out


# ---------- route stats + recommendation ----------

@dataclass
class RouteStats:
    route_id: str
    distance_mi: float
    duration_s: float
    miles_by_level: dict[Risk, float] = field(default_factory=dict)
    avg_risk: float = 0.0  # mile-weighted, 0 (Low) .. 4 (No Travel)

    def miles(self, lvl: Risk) -> float:
        return self.miles_by_level.get(lvl, 0.0)

    def sort_key(self):
        # No Travel is strictly worse than Severe, so it is compared first.
        # Miles rounded to 0.1 so float noise cannot decide a tie.
        return (
            round(self.miles(Risk.NO_TRAVEL), 1),
            round(self.miles(Risk.SEVERE), 1),
            round(self.miles(Risk.HIGH), 1),
            round(self.avg_risk, 3),
            self.duration_s,
        )


def summarize_route(route_id: str, distance_mi: float, duration_s: float,
                    distances: Sequence[float], levels: Sequence[Risk]) -> RouteStats:
    if len(distances) != len(levels):
        raise ValueError("distances and levels must align")
    miles = miles_covered(distances)
    by: dict[Risk, float] = {}
    for m, lvl in zip(miles, levels):
        by[lvl] = by.get(lvl, 0.0) + m
    total = sum(miles) or 1.0
    avg = sum(m * int(l) for m, l in zip(miles, levels)) / total
    return RouteStats(route_id, distance_mi, duration_s, by, avg)


def _fmt_miles(val: float) -> str:
    rounded = round(val, 1)
    return f"{rounded:.0f}" if rounded == int(rounded) else f"{rounded:.1f}"


def recommend(stats: Sequence[RouteStats]) -> tuple[RouteStats, str]:
    """Return (best, explanation). Flags when every route crosses No Travel weather."""
    ranked = sorted(stats, key=lambda s: s.sort_key())
    best = ranked[0]
    if all(s.miles(Risk.NO_TRAVEL) > 0 for s in stats):
        return best, "All routes cross No Travel weather. Least-bad route shown; consider delaying departure."
    if len(ranked) == 1:
        return best, "Only one route available."
    runner = ranked[1]
    fastest = min(stats, key=lambda s: s.duration_s)
    is_fastest = best.duration_s <= fastest.duration_s
    extra_min = round((best.duration_s - fastest.duration_s) / 60)
    if is_fastest:
        cmp_route = runner
        cmp_name = "the next best route"
        time_note = "This route is also the fastest."
    else:
        cmp_route = fastest
        cmp_name = "the fastest route"
        time_note = f"Adds {extra_min} min." if extra_min >= 1 else "Adds <1 min."

    for label, a, b in (
        ("No Travel miles", best.miles(Risk.NO_TRAVEL), cmp_route.miles(Risk.NO_TRAVEL)),
        ("Severe miles", best.miles(Risk.SEVERE), cmp_route.miles(Risk.SEVERE)),
        ("High miles", best.miles(Risk.HIGH), cmp_route.miles(Risk.HIGH)),
    ):
        if round(a, 1) != round(b, 1) and a < b:
            return best, f"Fewer {label} ({_fmt_miles(a)} vs {_fmt_miles(b)}) than {cmp_name}. {time_note}"

    if round(best.avg_risk, 2) != round(cmp_route.avg_risk, 2) and best.avg_risk < cmp_route.avg_risk:
        return (
            best,
            f"Lower average risk ({best.avg_risk:.2f} vs {cmp_route.avg_risk:.2f}) than {cmp_name}. {time_note}",
        )
    if round(best.avg_risk, 3) != round(cmp_route.avg_risk, 3) and best.avg_risk < cmp_route.avg_risk:
        return (
            best,
            f"Lower average risk ({best.avg_risk:.3f} vs {cmp_route.avg_risk:.3f}) than {cmp_name}. {time_note}",
        )
    if is_fastest:
        return best, "Equivalent weather risk; this route is the fastest."
    return best, f"Equivalent weather risk. {time_note}"
