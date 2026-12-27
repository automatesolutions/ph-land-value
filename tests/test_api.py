"""API smoke tests for estimate, lookup, and health."""

from fastapi.testclient import TestClient

from core.api import app
from core.bir_adapter import use_bir_index

client = TestClient(app)
BACOLOD = {"lat": 10.6765, "lon": 122.9509}


def test_demo_page_is_served_at_root():
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    body = response.text
    assert "Estimate lot" in body
    assert "/v1/estimate" in body
    assert "Bacolod City" in body
    assert "Manila" in body
    assert "m_time" in body
    assert "confidence" in body.lower()


def test_docs_and_health_stay_available():
    docs = client.get("/docs")
    assert docs.status_code == 200
    health = client.get("/v1/health")
    assert health.status_code == 200


def test_health_reports_fixture_index():
    response = client.get("/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["bir_index"] is True
    assert body["bir_rows"] >= 20
    assert body["fallback_cities"] == 84
    assert body["macro_loaded"] is True


def test_zonal_lookup_zone_label():
    response = client.get(
        "/v1/zonal/lookup",
        params={"municipality": "City of Bacolod", "barangay": "Barangay 1 Zone 1", "land_class": "residential"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["found"] is True
    assert body["match_tier"] == "zone_label"
    assert body["do_ref"] == "DO 058-2023"


def test_estimate_bacolod():
    response = client.post(
        "/v1/estimate",
        json={
            "municipality": "Bacolod",
            "barangay": "Barangay 7",
            "street": "Lacson Street",
            "land_class": "CR",
            **BACOLOD,
            "area_sqm": 120,
            "as_of": "2026-12-27",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["bir_match_tier"] == "street"
    assert body["bir_zonal_floor"] == 50000.0
    assert body["p10"] >= 50000.0
    assert body["p10"] <= body["p50"] <= body["p90"]
    assert body["total_php"] == round(body["p50"] * 120, 2)
    assert 0 <= body["confidence_score"] <= 100
    assert body["multipliers"]["m_time"] is not None


def test_estimate_never_500_on_missing_index(fixture_db, tmp_path):
    missing = tmp_path / "missing.sqlite"
    use_bir_index(missing)
    response = client.post("/v1/estimate", json={"municipality": "Bacolod", **BACOLOD})
    assert response.status_code == 200
    assert response.json()["bir_match_tier"] == "static_fallback"
    use_bir_index(fixture_db)


def test_demo_estimate_uses_bacolod_manila_sample(tmp_path):
    from pathlib import Path

    from core.bir_adapter import build_sqlite_from_csv

    source = Path(__file__).resolve().parent.parent / "data" / "demo_bacolod_manila.csv"
    db = tmp_path / "demo.sqlite"
    stats = build_sqlite_from_csv(source, db, {"source": str(source), "rdos": "77,29-34"})
    assert 20 <= int(stats["rows"]) <= 50
    use_bir_index(db)
    bacolod = client.post(
        "/v1/estimate",
        json={
            "municipality": "City of Bacolod",
            "barangay": "Barangay 7",
            "province": "Negros Occidental",
            "land_class": "commercial",
            "lat": 10.6765,
            "lon": 122.9509,
            "area_sqm": 150,
        },
    )
    assert bacolod.status_code == 200
    body = bacolod.json()
    assert body["bir_zonal_floor"] is not None
    assert body["bir_match_tier"] in {"barangay", "zone_label", "street"}
    assert body["multipliers"]["m_time"] is not None
    assert body["multipliers"]["m_econ"] is not None
    assert body["multipliers"]["m_gap"] is not None
    assert body["multipliers"]["m_site"] == 1.0
    assert body["p10"] <= body["p50"] <= body["p90"]
    assert 0 <= body["confidence_score"] <= 100

    manila = client.post(
        "/v1/estimate",
        json={
            "municipality": "City of Manila",
            "barangay": "Barangay 659",
            "province": "Metro Manila",
            "land_class": "residential",
            "lat": 14.5995,
            "lon": 120.9842,
            "area_sqm": 120,
        },
    )
    assert manila.status_code == 200
    mnl = manila.json()
    assert mnl["bir_zonal_floor"] is not None
    assert mnl["p10"] >= mnl["bir_zonal_floor"]

    alangilan = client.post(
        "/v1/estimate",
        json={
            "municipality": "City of Bacolod",
            "barangay": "Alangilan",
            "province": "Negros Occidental",
            "land_class": "agricultural",
            "lat": 10.6765,
            "lon": 122.9509,
            "area_sqm": 500,
        },
    )
    assert alangilan.status_code == 200
    agri = alangilan.json()
    assert agri["bir_zonal_floor"] == 80.0
    assert agri["bir_match_tier"] == "barangay"


def test_lookup_miss_is_not_an_error():
    response = client.get("/v1/zonal/lookup", params={"municipality": "Atlantis"})
    assert response.status_code == 200
    assert response.json()["found"] is False


def test_estimate_hides_internal_exception_text(monkeypatch):
    from core.pricing import estimate as real_estimate

    def boom(**kwargs):
        if kwargs.get("municipality"):
            raise RuntimeError("secret boom")
        return real_estimate(**kwargs)

    monkeypatch.setattr("core.api.estimate", boom)
    response = client.post("/v1/estimate", json={"municipality": "Bacolod", **BACOLOD})
    assert response.status_code == 200
    notes = " ".join(response.json()["notes"])
    assert "secret boom" not in notes
    assert "internal error" in notes
