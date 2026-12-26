"""Macro-indexed formula, MAD rejection, and 4 km / 18 km decay."""

from __future__ import annotations

import math
from datetime import date

import pytest

from core.pricing import (
    GAP_RANGES,
    compound,
    distance_keep,
    estimate,
    mad_keep_mask,
    macro_multipliers,
)

TODAY = date(2026, 12, 27)
BACOLOD = (10.6765, 122.9509)


def test_compound_uses_most_precise_period():
    series = {"2024": 10.0, "2025-Q1": 0.0, "2025-Q2": 0.0, "2025-Q3": 0.0, "2025-Q4": 0.0}
    assert compound(series, date(2025, 1, 1), date(2026, 1, 1)) == pytest.approx(1.0)
    assert compound(series, date(2024, 1, 1), date(2025, 1, 1)) == pytest.approx(1.10)
    assert compound(series, date(2026, 1, 1), date(2025, 1, 1)) == 1.0


def test_m_econ_is_clamped():
    _, m_econ = macro_multipliers("Negros Island Region", 2023, TODAY)
    assert 0.90 <= m_econ <= 1.25


def test_bir_formula_holds_legal_floor():
    result = estimate(
        municipality="Bacolod",
        barangay="Barangay 7",
        land_class="residential",
        lat=BACOLOD[0],
        lon=BACOLOD[1],
        as_of=TODAY,
        site_multiplier=0.75,
    )
    z = result["bir_zonal_floor"]
    m = result["multipliers"]
    assert result["method"] == "bir-zonal-macro-v1"
    assert z and z > 0
    expected = z * m["m_time"] * m["m_econ"] * m["m_gap"] * m["m_site"]
    assert result["p50"] == pytest.approx(expected, abs=10)
    assert result["p10"] >= z
    assert result["p50"] >= z
    assert result["p10"] <= result["p50"] <= result["p90"]
    assert m["m_gap_range"] == list(GAP_RANGES["provincial"])


def test_urban_commercial_gap():
    result = estimate(
        municipality="Bacolod City",
        barangay="Barangay 7",
        street="Lacson Street",
        land_class="commercial",
        lat=BACOLOD[0],
        lon=BACOLOD[1],
        as_of=TODAY,
    )
    assert result["multipliers"]["m_gap_kind"] == "urban_commercial"
    lo, hi = GAP_RANGES["urban_commercial"]
    assert result["multipliers"]["m_gap"] == pytest.approx(math.sqrt(lo * hi), abs=1e-3)


def test_mad_rejects_outlier_but_keeps_closest():
    values = [5000.0, 5200.0, 4800.0, 5100.0, 400000.0]
    keep = mad_keep_mask(values)
    assert keep[0] is True
    assert keep[-1] is False
    values[0] = 400000.0
    values[-1] = 5000.0
    keep = mad_keep_mask(values)
    assert keep[0] is True


def test_distance_decay_starts_after_4km():
    assert distance_keep(0) == 1.0
    assert distance_keep(4) == 1.0
    assert distance_keep(22) == pytest.approx(math.exp(-18 / 18), abs=1e-9)
    assert 0.1 <= distance_keep(80) < distance_keep(22)


def test_unknown_do_year_skips_time_catch_up(tmp_path, fixture_db):
    from core.bir_adapter import build_sqlite_from_csv, use_bir_index

    csv_path = tmp_path / "unknown_year.csv"
    csv_path.write_text(
        "municipality,barangay,classification,land_group,value_php_per_sqm,department_order,is_city\n"
        "Bacolod,Barangay 7,CR,commercial,1000,DO unknown,1\n",
        encoding="utf-8",
    )
    db = tmp_path / "unknown.sqlite"
    build_sqlite_from_csv(csv_path, db, {"source": str(csv_path)})
    use_bir_index(db)
    result = estimate(
        municipality="Bacolod",
        barangay="Barangay 7",
        land_class="CR",
        lat=BACOLOD[0],
        lon=BACOLOD[1],
        as_of=TODAY,
    )
    assert result["bir_zonal_floor"] == 1000.0
    assert result["bir_do_year"] is None
    assert result["multipliers"]["m_time"] == 1.0
    assert result["p50"] < 2000
    use_bir_index(fixture_db)


def test_fallback_when_bir_misses():
    result = estimate(
        municipality="Makati",
        lat=14.5547,
        lon=121.0244,
        as_of=TODAY,
    )
    assert result["bir_match_tier"] == "static_fallback"
    assert result["bir_zonal_floor"] is None
    assert result["p10"] <= result["p50"] <= result["p90"]
    assert result["p50"] > 0
    assert result["comps"]
