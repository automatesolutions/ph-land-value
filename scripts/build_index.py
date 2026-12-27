"""Build a local SQLite BIR index from CSV, JSON, or Parquet.

The MIT core reads the SQLite file with the standard library. Parquet ingest
needs the optional `pyarrow` extra. This script does not download files.

    python scripts/build_index.py --source tests/fixtures/sample_rdo77_bacolod.csv
    python scripts/build_index.py --source data/bir_zonal.json
    python scripts/build_index.py --source data/entries_in_force.parquet
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.bir_adapter import DEFAULT_SQLITE, build_sqlite_from_csv, build_sqlite_from_rows  # noqa: E402

PARQUET_COLUMNS = [
    "region_name",
    "province_name",
    "municipality_name",
    "barangay_name",
    "zone_label",
    "barangay_match",
    "street_subdivision",
    "vicinity",
    "classification",
    "land_group",
    "value_php_per_sqm",
    "rdo",
    "department_order",
    "source_attachment_url",
    "source_sheet",
    "source_row",
]


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def rows_from_json(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        return payload
    return list(payload.get("rows") or payload.get("zonal") or [])


def rows_from_parquet(path: Path) -> list[dict]:
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise SystemExit('pyarrow is required for Parquet ingest. Install with: pip install -e ".[ingest]"') from exc

    table = pq.read_table(path)
    available = [name for name in PARQUET_COLUMNS if name in table.column_names]
    records = table.select(available).to_pylist() if available else table.to_pylist()
    records.sort(
        key=lambda row: (
            _text(row.get("source_attachment_url")),
            _text(row.get("source_sheet")),
            row.get("source_row") or 0,
        )
    )
    last_street: dict[tuple, str] = {}
    rows = []
    for row in records:
        sheet = (
            _text(row.get("source_attachment_url")),
            _text(row.get("source_sheet")),
            _text(row.get("municipality_name") or row.get("municipality")),
            _text(row.get("zone_label")),
        )
        street = _text(row.get("street_subdivision") or row.get("street"))
        if street:
            last_street[sheet] = street
        elif _text(row.get("vicinity")):
            street = last_street.get(sheet, "")
        barangay = _text(row.get("barangay_name") or row.get("barangay"))
        match = _text(row.get("barangay_match"))
        rows.append(
            {
                "region": _text(row.get("region_name") or row.get("region")),
                "province": _text(row.get("province_name") or row.get("province")),
                "municipality": _text(row.get("municipality_name") or row.get("municipality")),
                "barangay": barangay if barangay and match != "unmatched" else "",
                "zone_label": _text(row.get("zone_label")),
                "area_source": "barangay" if barangay and match != "unmatched" else "zone_label",
                "street": street,
                "vicinity": _text(row.get("vicinity")),
                "classification": _text(row.get("classification")),
                "land_group": _text(row.get("land_group")),
                "value_php_per_sqm": row.get("value_php_per_sqm") or row.get("value"),
                "department_order": _text(row.get("department_order") or row.get("do_ref")),
                "rdo": _text(row.get("rdo")),
                "source_url": _text(row.get("source_attachment_url") or row.get("source_url")),
            }
        )
    return rows


def build_index(source: Path, out: Path) -> dict[str, str]:
    suffix = source.suffix.lower()
    meta = {"source": str(source), "license": "CC0-1.0 local BIR extract"}
    if suffix == ".csv":
        return build_sqlite_from_csv(source, out, meta)
    if suffix == ".json":
        return build_sqlite_from_rows(rows_from_json(source), out, meta)
    if suffix == ".parquet":
        return build_sqlite_from_rows(rows_from_parquet(source), out, meta)
    raise SystemExit(f"Unsupported source type: {source.suffix}. Use .csv, .json, or .parquet.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", type=Path, required=True, help="Local CSV, JSON, or Parquet BIR file.")
    parser.add_argument("--out", type=Path, default=DEFAULT_SQLITE)
    args = parser.parse_args()
    if not args.source.is_file():
        raise SystemExit(f"Source file not found: {args.source}")
    stats = build_index(args.source, args.out)
    print(f"Wrote {args.out}")
    for key, value in stats.items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
