"""Nationwide BIR zonal index builder.

Downloads the CC0-1.0 BetterGov extract of the official BIR schedules
(entries_in_force.parquet, 1,603 cities and municipalities) and writes a
stdlib SQLite index. Production reads that SQLite file. pyarrow is required
only for this ingest step.

    pip install -e ".[ingest]"
    python -m pro.bir_sync
    python -m pro.bir_sync --rdo 103
    python -m pro.bir_sync --parquet path/to/entries_in_force.parquet
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from core.bir_adapter import DEFAULT_SQLITE, build_sqlite_from_rows, norm_place

ROOT = Path(__file__).resolve().parent.parent
SOURCE_URL = "https://huggingface.co/datasets/bettergovph/bir-zonal-values/resolve/main/data/entries_in_force.parquet"
DIFF_PATH = ROOT / "data" / "bir_diff.json"
COLUMNS = [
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


def _rdo_number(rdo: str) -> str | None:
    import re

    match = re.search(r"RDO No\.\s*(\d+)", rdo or "")
    return match.group(1) if match else None


def download_parquet(dest: Path, url: str = SOURCE_URL) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, dest)
    return dest


def rows_from_parquet(parquet: Path, rdos: set[str] | None):
    try:
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise SystemExit('pyarrow is required for ingest. Install with: pip install -e ".[ingest]"') from exc

    table = pq.read_table(parquet, columns=COLUMNS)
    records = table.to_pylist()
    if rdos is not None:
        records = [row for row in records if _rdo_number(row.get("rdo") or "") in rdos]
    records.sort(key=lambda row: (_text(row.get("source_attachment_url")), _text(row.get("source_sheet")), row.get("source_row") or 0))
    last_street: dict[tuple, str] = {}
    for row in records:
        sheet = (
            _text(row.get("source_attachment_url")),
            _text(row.get("source_sheet")),
            _text(row.get("municipality_name")),
            _text(row.get("zone_label")),
        )
        street = _text(row.get("street_subdivision"))
        if street:
            last_street[sheet] = street
        elif _text(row.get("vicinity")):
            row["street_subdivision"] = last_street.get(sheet, "")
        barangay = _text(row.get("barangay_name"))
        match = _text(row.get("barangay_match"))
        yield {
            "region": _text(row.get("region_name")),
            "province": _text(row.get("province_name")),
            "municipality": _text(row.get("municipality_name")),
            "barangay": barangay if barangay and match != "unmatched" else "",
            "zone_label": _text(row.get("zone_label")),
            "area_source": "barangay" if barangay and match != "unmatched" else "zone_label",
            "street": _text(row.get("street_subdivision")),
            "vicinity": _text(row.get("vicinity")),
            "classification": _text(row.get("classification")),
            "land_group": _text(row.get("land_group")),
            "value_php_per_sqm": row.get("value_php_per_sqm"),
            "department_order": _text(row.get("department_order")),
            "rdo": _text(row.get("rdo")),
            "source_url": _text(row.get("source_attachment_url")),
        }


def _muni_fingerprint(path: Path) -> dict[str, dict]:
    if not path.is_file():
        return {}
    con = sqlite3.connect(path)
    try:
        rows = con.execute(
            "SELECT muni_key, COUNT(*), ROUND(AVG(value), 2), MIN(do_year), MAX(do_year) FROM zonal GROUP BY muni_key"
        ).fetchall()
    except sqlite3.Error:
        return {}
    finally:
        con.close()
    return {
        key: {"rows": count, "avg_value": avg, "do_year_min": ymin, "do_year_max": ymax}
        for key, count, avg, ymin, ymax in rows
    }


def write_diff(previous: Path, current: Path, dest: Path = DIFF_PATH) -> dict:
    before = _muni_fingerprint(previous)
    after = _muni_fingerprint(current)
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    changed = sorted(
        key for key in set(before) & set(after) if before[key] != after[key]
    )
    payload = {
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "previous": str(previous) if previous.is_file() else None,
        "current": str(current),
        "municipalities_before": len(before),
        "municipalities_after": len(after),
        "added": added,
        "removed": removed,
        "changed": changed,
        "sha256": hashlib.sha256(current.read_bytes()).hexdigest() if current.is_file() else None,
    }
    dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def build(parquet: Path, out: Path, rdos: set[str] | None) -> dict:
    previous = out.with_suffix(".prev.sqlite")
    if out.is_file():
        previous.write_bytes(out.read_bytes())
    rows = list(rows_from_parquet(parquet, rdos))
    stats = build_sqlite_from_rows(
        rows,
        out,
        {
            "source": SOURCE_URL,
            "license": "CC0-1.0 (BetterGov PH extract of BIR zonal value schedules)",
            "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "rdos": "all" if rdos is None else ",".join(sorted(rdos, key=int)),
            "municipalities": str(len({norm_place(row["municipality"]) for row in rows if row.get("municipality")})),
        },
    )
    write_diff(previous, out)
    previous.unlink(missing_ok=True)
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--parquet", type=Path, help="Local entries_in_force.parquet. Downloaded when omitted.")
    parser.add_argument("--rdo", action="append", help="RDO number to include, or all. Default all.")
    parser.add_argument("--out", type=Path, default=DEFAULT_SQLITE)
    args = parser.parse_args()
    picks = args.rdo or ["all"]
    rdos = None if "all" in picks else {str(int(item)) for item in picks}

    parquet = args.parquet
    if parquet is None:
        parquet = Path(tempfile.mkdtemp(prefix="bir_")) / "entries_in_force.parquet"
        print(f"Downloading {SOURCE_URL}")
        download_parquet(parquet)
    stats = build(parquet, args.out, rdos)
    print(f"Wrote {args.out}")
    for key, value in stats.items():
        print(f"  {key}: {value}")
    print(f"Diff tracker: {DIFF_PATH}")


if __name__ == "__main__":
    main()
