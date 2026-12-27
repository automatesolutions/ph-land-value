"""Optional private extension hook and local index builder."""

from __future__ import annotations

from pathlib import Path

from core.bir_adapter import BirIndex, build_sqlite_from_csv
from core.extensions import load_pro, pro_available
from scripts.build_index import build_index


def test_pro_extension_is_optional():
    assert load_pro() is None
    assert pro_available() is False


def test_unknown_do_year_is_not_defaulted_to_2010(tmp_path: Path):
    csv_path = tmp_path / "unknown_year.csv"
    csv_path.write_text(
        "municipality,barangay,classification,land_group,value_php_per_sqm,department_order,is_city\n"
        "Bacolod,Barangay 7,CR,commercial,1000,DO unknown,1\n",
        encoding="utf-8",
    )
    db = tmp_path / "unknown.sqlite"
    build_sqlite_from_csv(csv_path, db, {"source": str(csv_path)})
    index = BirIndex(sqlite_path=db, json_path=tmp_path / "missing.json")
    hit = index.lookup("Bacolod", "Barangay 7", land_class="CR")
    assert hit is not None
    assert hit["do_year"] is None
    assert hit["do_year_parsed"] is False
    index.close()


def test_build_index_from_csv(tmp_path: Path):
    source = Path(__file__).parent / "fixtures" / "sample_rdo77_bacolod.csv"
    out = tmp_path / "local.sqlite"
    stats = build_index(source, out)
    assert int(stats["rows"]) >= 20
    index = BirIndex(sqlite_path=out, json_path=tmp_path / "missing.json")
    hit = index.lookup("Bacolod", "Barangay 7", street="Lacson Street", land_class="CR")
    assert hit is not None
    assert hit["value"] == 50000.0
    index.close()
