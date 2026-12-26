"""API smoke tests for estimate, lookup, and health."""

from fastapi.testclient import TestClient

from core.api import app
from core.bir_adapter import use_bir_index

client = TestClient(app)
BACOLOD = {"lat": 10.6765, "lon": 122.9509}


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
