"""Cabadbaran demo: look up a Poblacion lot and print the audit trail.

    python examples/cabadbaran_demo.py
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

FIXTURE = ROOT / "tests" / "fixtures" / "sample_rdo103_agusan_del_norte.csv"


def main() -> None:
    if DEFAULT_SQLITE.is_file():
        use_bir_index(DEFAULT_SQLITE)
        source = str(DEFAULT_SQLITE)
    else:
        tmp = Path(tempfile.mkdtemp(prefix="cabadbaran_")) / "fixture.sqlite"
        build_sqlite_from_csv(FIXTURE, tmp, {"source": str(FIXTURE)})
        use_bir_index(tmp)
        source = f"fixture ({FIXTURE.name})"

    result = estimate(
        municipality="City of Cabadbaran",
        barangay="Poblacion 3",
        street="A. Curato Street",
        land_class="CR",
        lat=9.1236,
        lon=125.5345,
        area_sqm=150,
        as_of=date(2026, 12, 27),
    )
    print(f"Index: {source}")
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
