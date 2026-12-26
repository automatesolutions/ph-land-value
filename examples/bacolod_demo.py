"""Bacolod demo: look up a Barangay 7 lot and print the audit trail.

    python examples/bacolod_demo.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.bir_adapter import DEFAULT_SQLITE, build_sqlite_from_csv, use_bir_index
from core.pricing import estimate

FIXTURE = ROOT / "tests" / "fixtures" / "sample_rdo77_bacolod.csv"


def main() -> None:
    if DEFAULT_SQLITE.is_file():
        use_bir_index(DEFAULT_SQLITE)
        source = str(DEFAULT_SQLITE)
    else:
        tmp = Path(tempfile.mkdtemp(prefix="bacolod_")) / "fixture.sqlite"
        build_sqlite_from_csv(FIXTURE, tmp, {"source": str(FIXTURE)})
        use_bir_index(tmp)
        source = f"fixture ({FIXTURE.name})"

    result = estimate(
        municipality="City of Bacolod",
        barangay="Barangay 7",
        street="Lacson Street",
        land_class="CR",
        lat=10.6765,
        lon=122.9509,
        area_sqm=150,
        as_of=date(2026, 12, 27),
    )
    print(f"Index: {source}")
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
