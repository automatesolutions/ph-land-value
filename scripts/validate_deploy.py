"""Pre-deploy schema check and smoke-test validator.

    python scripts/validate_deploy.py

Uses the production SQLite index when it exists. Otherwise it builds a
temporary index from the frozen test fixture so CI can run without pyarrow.
"""

from __future__ import annotations

import ast
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.bir_adapter import DEFAULT_SQLITE, build_sqlite_from_csv, use_bir_index  # noqa: E402
from core.pricing import LOCALITIES, estimate, load_macro  # noqa: E402
from core.schemas import EstimateRequest, EstimateResponse, HealthResponse, ZonalLookupResponse  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "sample_rdo77_bacolod.csv"
DEMO_CSV = ROOT / "data" / "demo_bacolod_manila.csv"
TODAY = date(2026, 12, 27)
BACOLOD = (10.6765, 122.9509)


def _index_path() -> Path:
    if DEFAULT_SQLITE.is_file():
        return DEFAULT_SQLITE
    tmp = Path(tempfile.mkdtemp(prefix="phlv_")) / "fixture.sqlite"
    build_sqlite_from_csv(FIXTURE, tmp, {"source": str(FIXTURE), "rdos": "77"})
    return tmp


def check_schemas():
    EstimateRequest(municipality="Bacolod", land_class="RR")
    HealthResponse(
        status="ok",
        version="1.0.0",
        bir_index=True,
        bir_rows=1,
        macro_loaded=True,
        fallback_cities=84,
        pro_extension=False,
    )
    ZonalLookupResponse(found=False)


def check_data():
    assert len(LOCALITIES) == 84, f"fallback table has {len(LOCALITIES)} cities, expected 84"
    assert load_macro() is not None, "macro index sample is missing or malformed"
    rows = list(FIXTURE.read_text(encoding="utf-8").splitlines())
    assert 21 <= len(rows) <= 51, "fixture must stay between 20 and 50 data rows"
    index = use_bir_index(_index_path())
    assert index.available, "BIR index is missing or unreadable"
    assert index.row_count > 0


def check_lookup_and_floor():
    use_bir_index(_index_path())
    hit = estimate(
        municipality="City of Bacolod",
        barangay="Barangay 7",
        street="Lacson Street",
        land_class="CR",
        lat=BACOLOD[0],
        lon=BACOLOD[1],
        as_of=TODAY,
    )
    EstimateResponse.model_validate(hit)
    assert hit["bir_match_tier"] == "street"
    assert hit["p10"] >= hit["bir_zonal_floor"]
    assert hit["p10"] <= hit["p50"] <= hit["p90"]


def check_api():
    from fastapi.testclient import TestClient

    from core.api import app

    use_bir_index(_index_path())
    client = TestClient(app)
    health = client.get("/v1/health")
    assert health.status_code == 200
    HealthResponse.model_validate(health.json())
    lookup = client.get("/v1/zonal/lookup", params={"municipality": "Bacolod", "barangay": "Barangay 7"})
    assert lookup.status_code == 200
    estimate_res = client.post(
        "/v1/estimate",
        json={"municipality": "Bacolod", "barangay": "Barangay 7", "lat": BACOLOD[0], "lon": BACOLOD[1]},
    )
    assert estimate_res.status_code == 200
    EstimateResponse.model_validate(estimate_res.json())
    home = client.get("/")
    assert home.status_code == 200
    assert "Estimate lot" in home.text
    docs = client.get("/docs")
    assert docs.status_code == 200


def check_core_is_offline():
    banned = {"pyarrow", "pandas", "duckdb", "httpx", "requests", "aiohttp"}
    for name in ("pricing.py", "bir_adapter.py", "confidence.py", "schemas.py", "api.py", "extensions.py"):
        tree = ast.parse((ROOT / "core" / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for mod in mods:
                assert mod.split(".")[0] not in banned, f"core/{name} imports {mod}"
    assert not (ROOT / "pro").exists(), "public repo must not ship the private pro/ package"


def check_demo_deploy_files():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "python:3.12" in dockerfile
    assert "uvicorn core.api:app --host 0.0.0.0 --port ${PORT:-8000}" in dockerfile
    render = (ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "plan: free" in render
    assert "healthCheckPath: /v1/health" in render
    rows = list(DEMO_CSV.read_text(encoding="utf-8").splitlines())
    assert 21 <= len(rows) <= 51, "demo CSV must stay between 20 and 50 data rows"
    text = DEMO_CSV.read_text(encoding="utf-8")
    assert "City of Bacolod" in text
    assert "City of Manila" in text
    html = (ROOT / "core" / "demo.html").read_text(encoding="utf-8")
    assert "POST" in html or "/v1/estimate" in html
    tmp = Path(tempfile.mkdtemp(prefix="phlv_demo_")) / "demo.sqlite"
    build_sqlite_from_csv(DEMO_CSV, tmp, {"source": str(DEMO_CSV), "rdos": "77,29-34"})
    use_bir_index(tmp)
    hit = estimate(
        municipality="City of Manila",
        barangay="Barangay 659",
        land_class="residential",
        lat=14.5995,
        lon=120.9842,
        as_of=TODAY,
    )
    EstimateResponse.model_validate(hit)
    assert hit["bir_zonal_floor"] is not None
    assert hit["multipliers"]["m_time"] is not None


CHECKS = [
    check_schemas,
    check_data,
    check_lookup_and_floor,
    check_api,
    check_core_is_offline,
    check_demo_deploy_files,
]


def main() -> int:
    failed = 0
    for check in CHECKS:
        try:
            check()
            print(f"PASS  {check.__name__}")
        except Exception as exc:
            failed += 1
            print(f"FAIL  {check.__name__}: {type(exc).__name__}: {exc}")
    print(f"\n{len(CHECKS) - failed}/{len(CHECKS)} deploy checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
