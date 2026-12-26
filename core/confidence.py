"""Transparent 0 to 100 confidence score.

The score starts at 100 and loses points for three independent reasons:
Department Order age, match tier, and distance from the nearest fallback city.
"""

from __future__ import annotations

from datetime import date

DO_AGE_PER_YEAR = 5
DO_AGE_MAX = 45
TIER_DEDUCTION = {
    "street": 0,
    "barangay": 5,
    "zone_label": 10,
    "municipality": 20,
    "static_fallback": 25,
}
CLASS_FALLBACK_DEDUCTION = 5
TIER_MAX = 25
DISTANCE_DEDUCTION = {
    "bir": (0.5, 15),
    "static": (1.0, 30),
}


def confidence_score(
    tier: str,
    do_year: int | None,
    do_year_parsed: bool,
    distance_km: float | None,
    today: date,
    class_fallback: bool = False,
) -> int:
    """Return an integer from 0 to 100.

    Older Department Orders and coarser matches never score higher than newer,
    tighter ones. An unreadable year takes the full age deduction.
    """
    if do_year is None or not do_year_parsed:
        age = DO_AGE_MAX
    else:
        age = min(DO_AGE_MAX, DO_AGE_PER_YEAR * max(0, today.year - do_year))

    precision = min(
        TIER_MAX,
        TIER_DEDUCTION.get(tier, TIER_DEDUCTION["static_fallback"])
        + (CLASS_FALLBACK_DEDUCTION if class_fallback else 0),
    )
    per_km, cap = DISTANCE_DEDUCTION["static" if tier == "static_fallback" else "bir"]
    if distance_km is None:
        distance = cap
    elif tier == "static_fallback":
        distance = min(cap, per_km * max(0.0, distance_km))
    else:
        distance = min(cap, per_km * max(0.0, distance_km - 8.0))
    return int(round(max(0.0, 100.0 - age - precision - distance)))


def confidence_label(score: int) -> str:
    if score >= 70:
        return "high"
    if score >= 45:
        return "medium"
    return "low"
