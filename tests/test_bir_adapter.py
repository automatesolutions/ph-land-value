"""Null-barangay, city-name, and land-group safeguards."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.bir_adapter import (
    BirIndex,
    land_group_for,
    norm_place,
    parse_do_year,
    use_bir_index,
)


@pytest.mark.parametrize(
    "do_str, year",
    [("DO 058-2023", 2023), ("DO 064-2022", 2022), ("D.O. No. 39-2007", 2007), ("DO 1999", 1999), ("", None), (None, None), ("DO 064", None)],
)
def test_parse_do_year(do_str, year):
    assert parse_do_year(do_str) == year


@pytest.mark.parametrize(
    "name, key",
    [
        ("City of Bacolod", "bacolod"),
        ("Bacolod City", "bacolod"),
        ("Barangay 7", "7"),
        ("Barangay 1 Zone 1", "1 zone 1"),
        ("Lacson Street", "lacson st"),
        ("Brgy. Alangilan", "alangilan"),
    ],
)
def test_norm_place(name, key):
    assert norm_place(name) == key


@pytest.mark.parametrize(
    "land_class, expected",
    [
        ("RR", ("RR", "residential")),
        ("cr", ("CR", "commercial")),
        ("A14", ("A14", "agricultural")),
        ("I", ("I", "industrial")),
        ("I2", ("I2", "industrial")),
        ("IR", ("IR", "other")),
        ("IS", ("IS", "other")),
        ("commercial", (None, "commercial")),
        (None, (None, "residential")),
        ("GP", ("GP", "other")),
    ],
)
def test_land_group_for(land_class, expected):
    assert land_group_for(land_class) == expected


def test_city_name_variants_same_value():
    from core.bir_adapter import bir_index

    names = ("Bacolod", "City of Bacolod", "Bacolod City", "CITY OF BACOLOD")
    values = {bir_index().lookup(name, "Barangay 7", land_class="commercial")["value"] for name in names}
    assert len(values) == 1


def test_null_barangay_zone_label():
    from core.bir_adapter import bir_index

    for barangay in ("Barangay 1 Zone 1", "Barangay 17 Zone 3"):
        hit = bir_index().lookup("Bacolod", barangay, land_class="residential")
        assert hit is not None
        assert hit["tier"] == "zone_label"
        assert hit["area"] == barangay
    miss = bir_index().lookup("Bacolod", "Barangay 99", land_class="residential")
    assert miss is not None
    assert miss["tier"] == "municipality"


def test_street_and_barangay_tiers():
    from core.bir_adapter import bir_index

    street = bir_index().lookup("Bacolod", "Barangay 7", street="Lacson Street", land_class="CR")
    assert street["tier"] == "street"
    assert street["value"] == 50000.0
    barangay = bir_index().lookup("Bacolod", "Barangay 12", land_class="residential")
    assert barangay["tier"] == "barangay"
    zone = bir_index().lookup("Bacolod", "Barangay 1 Zone 1", land_class="CR")
    assert zone["tier"] == "zone_label"
    assert zone["classification"] == "CR"


def test_unknown_class_falls_back_to_land_group():
    from core.bir_adapter import bir_index

    hit = bir_index().lookup("Bacolod", None, land_class="RR9")
    assert hit["class_fallback"] is True
    assert hit["land_group"] == "residential"
    assert hit["classification"] is None


def test_json_index_lookup(tmp_path: Path, fixture_db: Path):
    import csv

    fixture = Path(__file__).parent / "fixtures" / "sample_rdo77_bacolod.csv"
    rows = list(csv.DictReader(fixture.open(encoding="utf-8")))
    json_path = tmp_path / "bir.json"
    json_path.write_text(json.dumps({"meta": {"rows": str(len(rows))}, "rows": rows}), encoding="utf-8")
    index = BirIndex(sqlite_path=tmp_path / "missing.sqlite", json_path=json_path)
    hit = index.lookup("Bacolod", "Barangay 1 Zone 1", land_class="residential")
    assert hit is not None
    assert hit["tier"] == "zone_label"
    index.close()
    use_bir_index(fixture_db)


def test_corrupt_sqlite_is_safe(tmp_path: Path, fixture_db: Path):
    bad = tmp_path / "bad.sqlite"
    bad.write_bytes(b"not a database" * 40)
    index = BirIndex(sqlite_path=bad, json_path=tmp_path / "missing.json")
    assert index.available is False
    assert index.lookup("Bacolod") is None
    use_bir_index(fixture_db)
