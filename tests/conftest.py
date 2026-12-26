"""Build a temporary SQLite index from the frozen RDO 103 fixture."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.bir_adapter import build_sqlite_from_csv, use_bir_index
from core.pricing import reload_macro

FIXTURE = Path(__file__).parent / "fixtures" / "sample_rdo103_agusan_del_norte.csv"


@pytest.fixture(scope="session")
def fixture_db(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("bir") / "fixture.sqlite"
    stats = build_sqlite_from_csv(
        FIXTURE,
        out,
        {"source": str(FIXTURE), "license": "CC0-1.0 fixture", "rdos": "103"},
    )
    assert int(stats["rows"]) >= 20
    return out


@pytest.fixture(autouse=True)
def use_fixture_index(fixture_db):
    use_bir_index(fixture_db)
    reload_macro()
    yield
    use_bir_index(fixture_db)
