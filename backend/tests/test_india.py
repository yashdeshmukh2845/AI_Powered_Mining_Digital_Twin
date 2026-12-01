import hashlib
import json
import os
import sys
from io import BytesIO

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from backend.app.database.db import Base, get_db
from backend.app.database.models import MiningLog, UploadedAssay
from backend.app.main import app
from backend.app.regional.mines_catalog import get_mine_by_id
from backend.app.regional.mine_grade_model import _to_local_meters

# Hermetic in-memory SQLite DB for isolated India mine-planning & import tests
TEST_ENGINE = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=TEST_ENGINE)
Base.metadata.create_all(bind=TEST_ENGINE)


@pytest.fixture()
def india_client():
    Base.metadata.drop_all(bind=TEST_ENGINE)
    Base.metadata.create_all(bind=TEST_ENGINE)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_india_mines_and_national_grid(india_client):
    r = india_client.get("/api/india/mines")
    assert r.status_code == 200
    payload = r.json()
    assert payload["count"] >= 8
    assert "Does not indicate ore at depth" in payload["disclaimer"]
    assert all("data_source" in m for m in payload["mines"])

    g = india_client.get("/api/india/national-grid?min_score=0.0")
    assert g.status_code == 200
    g_json = g.json()
    assert g_json["resolution_km"] == 10
    assert len(g_json["regions"]) >= 5
    assert len(g_json["points"]) > 100


def test_grade_never_returned_without_assay_data(india_client, monkeypatch):
    # Verify non-fabrication invariant: when a mine has zero local or synthetic assays,
    # grade estimation MUST remain disabled and return "No assay data: grade not estimated".
    monkeypatch.setattr("backend.app.regional.mine_grade_model.SYNTHETIC_MINE_ASSAYS_CSV", "")
    r = india_client.get("/api/india/mines/IND-MN-004/candidates")
    assert r.status_code == 200
    data = r.json()
    assert data["grade_available"] is False
    assert data["grade_status"] == "No assay data: grade not estimated"
    assert len(data["candidates"]) > 0
    for c in data["candidates"]:
        assert c["estimated_mn_pct"] is None
        assert c["p10"] is None
        assert c["p90"] is None
        assert "No assay data" in c["label_text"]


def test_all_catalogued_mines_have_spatial_synthetic_assays(india_client):
    mines = india_client.get("/api/india/mines").json()["mines"]
    for m in mines:
        r = india_client.get(f"/api/india/mines/{m['mine_id']}/candidates")
        assert r.status_code == 200
        data = r.json()
        assert data["grade_available"] is True
        assert data["grade_model_method"] == "ordinary_kriging"
        assert data["data_source"] == "synthetic"
        cands = data["candidates"]
        assert len(cands) > 10
        assert cands[0]["grade_data_source"] == "synthetic"
        uniq_mn = {c["estimated_mn_pct"] for c in cands if c["estimated_mn_pct"] is not None}
        uniq_fe = {c["estimated_fe_pct"] for c in cands if c["estimated_fe_pct"] is not None}
        uniq_sio2 = {c["estimated_sio2_pct"] for c in cands if c["estimated_sio2_pct"] is not None}
        assert len(uniq_mn) >= 10
        assert len(uniq_fe) >= 5
        assert len(uniq_sio2) >= 10


def test_mark_mined_excludes_close_cells_updates_log_and_rescores(india_client):
    # MINE-001 (Dongri Buzurg) has 30 synthetic demo assays -> Ordinary Kriging active
    r1 = india_client.get("/api/india/mines/MINE-001/candidates?min_spacing_m=300")
    assert r1.status_code == 200
    initial = r1.json()
    assert initial["grade_available"] is True
    assert initial["grade_model_method"] == "ordinary_kriging"
    top_cand = initial["next_best_point"]
    assert top_cand is not None

    # Mark top candidate mined with actual measured Mn %
    mark_res = india_client.post(
        "/api/india/mines/MINE-001/mark-mined",
        json={
            "cell_id": top_cand["cell_id"],
            "lat": top_cand["lat"],
            "lon": top_cand["lon"],
            "predicted_score": top_cand["priority_score"],
            "predicted_mn_pct": top_cand["estimated_mn_pct"],
            "p10": top_cand["p10"],
            "p90": top_cand["p90"],
            "actual_mn_pct": 39.4,
            "tonnes_extracted": 1450.0,
            "operator": "Pytest Engineer",
            "min_spacing_m": 300.0,
        },
    )
    assert mark_res.status_code == 200
    after = mark_res.json()
    assert after["next_best_point"]["cell_id"] != top_cand["cell_id"]
    assert after["n_assays"] == initial["n_assays"] + 1
    assert after["data_source"] == "uploaded"

    # Verify NO returned candidate lies within 300 m of the mined cell
    mine = get_mine_by_id("MINE-001")
    for c in after["candidates"]:
        assert c["cell_id"] != top_cand["cell_id"]
        assert c["distance_from_last_mined_m"] >= 300.0 - 1e-3

    # Verify mining log tracks predicted vs actual
    log_res = india_client.get("/api/india/mines/MINE-001/mining-log")
    assert log_res.status_code == 200
    log_json = log_res.json()
    assert log_json["count"] == 1
    assert len(log_json["predicted_vs_actual"]) == 1
    assert log_json["predicted_vs_actual"][0]["actual"] == 39.4


def test_excel_export_round_trip(india_client):
    r1 = india_client.get("/api/india/mines/MINE-001/candidates").json()
    cand = r1["next_best_point"]
    india_client.post(
        "/api/india/mines/MINE-001/mark-mined",
        json={
            "cell_id": cand["cell_id"],
            "lat": cand["lat"],
            "lon": cand["lon"],
            "predicted_score": cand["priority_score"],
            "predicted_mn_pct": cand["estimated_mn_pct"],
            "p10": cand["p10"],
            "p90": cand["p90"],
            "actual_mn_pct": 35.0,
            "tonnes_extracted": 1100.0,
        },
    )

    xlsx_resp = india_client.get("/api/india/mines/MINE-001/mining-log.xlsx")
    assert xlsx_resp.status_code == 200
    wb = openpyxl.load_workbook(BytesIO(xlsx_resp.content))
    assert wb.sheetnames == ["Mining Log", "Predicted vs Actual", "Summary & Audit"]
    ws1 = wb["Mining Log"]
    assert ws1.max_row == 2  # header + 1 mined record
    ws2 = wb["Predicted vs Actual"]
    assert ws2.max_row == 2
    headers2 = [c.value for c in ws2[1]]
    assert "error_actual_minus_pred" in headers2

    # Test restore on a clean log for MINE-003 (using same Excel file)
    restore_resp = india_client.post(
        "/api/india/mines/MINE-003/mining-log/restore",
        files={"file": ("backup.xlsx", xlsx_resp.content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert restore_resp.status_code == 200
    assert restore_resp.json()["inserted_rows"] == 1


def test_csv_validation_rejects_bad_coords_and_commits(india_client, monkeypatch):
    monkeypatch.setattr("backend.app.regional.mine_grade_model.SYNTHETIC_MINE_ASSAYS_CSV", "")
    bad_and_good_csv = (
        "name,type,lat,lon,mn_pct,depth\n"
        "OutsideIndia,assay,51.50,-0.12,35.0,20\n"
        "BadGradeOutlier,assay,21.391,79.256,95.0,20\n"
        "MAN-1,assay,21.3910,79.2560,34.0,25\n"
        "MAN-DUP,assay,21.3910,79.2560,35.0,25\n"
        "MAN-2,assay,21.3945,79.2610,38.0,30\n"
        "MAN-3,assay,21.3872,79.2525,30.0,22\n"
        "MAN-4,assay,21.3980,79.2512,41.0,36\n"
        "MAN-5,assay,21.3850,79.2640,27.0,18\n"
    ).encode("utf-8")

    prev = india_client.post(
        "/api/india/import/preview",
        files={"file": ("test.csv", bad_and_good_csv, "text/csv")},
    )
    assert prev.status_code == 200
    pj = prev.json()
    assert pj["summary"]["valid_count"] == 5
    assert pj["summary"]["rejected_count"] == 3  # outside India + Mn>75 + duplicate

    # Commit onto MINE-002 (Mansar, initially 0 assays -> upgrades to quantile_gbm + LOOCV!)
    com = india_client.post(
        "/api/india/import/commit",
        json={"mine_id": "MINE-002", "valid_rows": pj["all_valid_rows"]},
    )
    assert com.status_code == 200
    cj = com.json()
    assert cj["data_source"] == "uploaded"
    assert cj["before_validation"]["method"] == "none"
    assert cj["after_validation"]["method"] == "quantile_gbm"
    assert cj["after_validation"]["loocv"]["evaluated"] is True


def test_live_model_demo_endpoints_and_artifact_hash(india_client):
    trans = india_client.get("/api/india/demo/transparency?region_id=maha_mp_odisha")
    assert trans.status_code == 200
    tj = trans.json()
    meta = tj["artifact_metadata"]
    with open(meta["artifact_path"], "rb") as f:
        expected_sha = hashlib.sha256(f.read()).hexdigest()
    assert meta["artifact_sha256"] == expected_sha
    assert tj["validation"]["synthetic_notice"] == "Metrics on synthetic data are not scientific evidence."

    scan = india_client.post("/api/india/demo/predict-scan", json={"region_id": "maha_mp_odisha", "n_cells": 2000})
    assert scan.status_code == 200
    sj = scan.json()
    assert sj["cells_scored"] == 2000
    assert sj["latency_ms"] > 0.0

    wi = india_client.post("/api/india/demo/what-if", json={
        "region_id": "maha_mp_odisha",
        "dist_favourable_unit_km": 0.5,
        "dist_nearest_lineament_km": 1.0,
        "gravity_bouguer_mgal": 15.0,
        "magnetic_anomaly_nT": 70.0,
        "ndvi": 0.2,
    })
    assert wi.status_code == 200
    wj = wi.json()
    assert 0.0 <= wj["priority_score_100"] <= 100.0
    assert len(wj["shap_contributions"]) > 0
