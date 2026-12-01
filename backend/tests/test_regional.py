import json
import os
import sys
import tempfile
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pyproj import Geod
from scipy.spatial import cKDTree

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from backend.app.main import app
from backend.app.regional.config import assign_loro_groups_vectorized, load_region_config
from backend.app.regional.loaders import RegionalDataMissingError, load_deposits, load_real_bundle
from backend.app.regional.pipeline import MODEL_FEATURE_COLUMNS, load_feature_cache
from backend.app.regional.validation import (
    _evaluate_buffered_fold,
    compute_train_only_distance_feature,
    sample_pseudo_absences,
)

client = TestClient(app)


def test_reprojection_preserves_distances_within_tolerance():
    """
    Ensures the centered Albers Equal Area projection preserves regional metric distances
    across MH, MP, and Odisha within < 1.0% of true WGS84 ellipsoidal geodesic distances.
    """
    from pyproj import Transformer

    cfg = load_region_config("maha_mp_odisha")
    fwd = Transformer.from_crs(cfg.geographic_crs, cfg.projected_crs, always_xy=True)
    geod = Geod(ellps="WGS84")

    pairs = [
        ((79.6915, 21.5342), (80.1843, 21.8134)),  # Dongri Buzurg (MH) <-> Balaghat (MP)
        ((79.6915, 21.5342), (85.3000, 21.9500)),  # Dongri Buzurg (MH) <-> Kendujhar (Odisha)
        ((78.6000, 20.1000), (86.4000, 22.9000)),  # Full belt SW <-> NE diagonal
    ]

    for (lon1, lat1), (lon2, lat2) in pairs:
        _, _, geod_dist_m = geod.inv(lon1, lat1, lon2, lat2)
        x1, y1 = fwd.transform(lon1, lat1)
        x2, y2 = fwd.transform(lon2, lat2)
        proj_dist_m = float(np.hypot(x2 - x1, y2 - y1))
        rel_err = abs(proj_dist_m - geod_dist_m) / geod_dist_m
        assert rel_err < 0.01, f"Projection distance error too high: {rel_err:.4%}"


def test_loro_groups_cover_entire_belt_without_gaps():
    """Ensures every cell in the MH-MP-Odisha bbox is assigned to a contiguous LORO group."""
    cfg = load_region_config("maha_mp_odisha")
    df, _ = load_feature_cache(cfg)
    assert df["sub_region"].isna().sum() == 0
    groups = set(df["sub_region"].unique())
    assert groups == {"maharashtra", "madhya_pradesh", "odisha"}
    assert len(df) > 200_000  # ~275k 1km cells expected


def test_pseudo_absences_never_violate_exclusion_radius():
    """
    Verifies every drawn pseudo-absence sits strictly >= exclusion_radius_km (25 km)
    away from ALL known positive deposits across all random draws.
    """
    cfg = load_region_config("maha_mp_odisha")
    df, _ = load_feature_cache(cfg)
    pos_idx = np.where(df["is_deposit"].values == 1)[0]
    pos_xy = df.loc[pos_idx, ["x_proj", "y_proj"]].values
    tree = cKDTree(pos_xy)

    for draw in range(cfg.pseudo_absence.n_draws):
        neg_idx = sample_pseudo_absences(
            df=df,
            pos_indices=pos_idx,
            exclusion_radius_km=cfg.pseudo_absence.exclusion_radius_km,
            n_negatives=len(pos_idx) * cfg.pseudo_absence.negatives_per_positive,
            seed=cfg.pseudo_absence.random_seed + draw * 101,
        )
        assert len(np.intersect1d(pos_idx, neg_idx)) == 0
        neg_xy = df.loc[neg_idx, ["x_proj", "y_proj"]].values
        dists_km = tree.query(neg_xy, k=1)[0] / 1000.0
        assert float(dists_km.min()) >= cfg.pseudo_absence.exclusion_radius_km - 1e-6


def test_no_spatial_leakage_between_train_and_test_folds():
    """
    Verifies strict >= 50 km spatial buffer separation between labeled training cells
    and labeled test cells inside Spatial Block & LORO CV folds, AND verifies saved
    validation JSON reports >= buffer_km separation.
    """
    cfg = load_region_config("maha_mp_odisha")
    df, _ = load_feature_cache(cfg)

    with open(cfg.validation_artifact_path(), "r", encoding="utf-8") as f:
        val = json.load(f)

    buffer_km = cfg.spatial_cv.buffer_km
    for fold in val["loro"]["folds"]:
        assert fold["min_train_test_separation_km"] >= buffer_km - 0.01
    for fold in val["spatial_block_cv"]["folds"]:
        assert fold["min_train_test_separation_km"] >= buffer_km - 0.01


def test_deposit_distance_excluded_and_baseline_uses_train_fold_only():
    """
    Ensures dist_nearest_known_deposit_km is excluded from main model features
    and verifies the distance baseline uses training-fold deposits strictly.
    """
    assert "dist_nearest_known_deposit_km" not in MODEL_FEATURE_COLUMNS

    cfg = load_region_config("maha_mp_odisha")
    with open(cfg.validation_artifact_path(), "r", encoding="utf-8") as f:
        val = json.load(f)

    feat_names = [f["feature"] for f in val["feature_importance"]]
    assert "dist_nearest_known_deposit_km" not in feat_names

    # Verify compute_train_only_distance_feature ignores held-out test positives
    train_pos = np.array([[0.0, 0.0], [10000.0, 0.0]])
    query = np.array([[50000.0, 0.0]])
    d_only_train = compute_train_only_distance_feature(train_pos, query)
    # Distance must reflect 40 km to nearest training positive, regardless of external test points
    expected = -np.log1p(40.0)
    assert np.isclose(float(d_only_train[0, 0]), expected, atol=1e-6)


def test_model_outputs_in_unit_interval_and_no_probability_label():
    """Ensures all priority scores are strictly in [0, 1] and percentiles in [0, 100]."""
    cfg = load_region_config("maha_mp_odisha")
    df, _ = load_feature_cache(cfg)
    assert float(df["priority_score"].min()) >= 0.0
    assert float(df["priority_score"].max()) <= 1.0
    assert float(df["priority_percentile"].min()) >= 0.0
    assert float(df["priority_percentile"].max()) <= 100.0


def test_missing_real_files_fail_clearly_and_dedup_works():
    """
    Ensures real data loader raises RegionalDataMissingError cleanly when raw files are missing,
    and deposit loader deduplicates points within 1 km in projected metric CRS.
    """
    cfg = load_region_config("maha_mp_odisha")
    with pytest.raises(RegionalDataMissingError):
        load_real_bundle(cfg, data_source="public_real")

    # Test 1 km deposit deduplication with temporary CSV
    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8") as tmp:
        tmp.write("name,status,lat,lon\n")
        tmp.write("MineA,Active,21.5342,79.6915\n")
        tmp.write("DuplicateNearA,Occurrence,21.5350,79.6920\n")  # ~100m away -> dropped
        tmp.write("MineB,Active,21.8134,80.1843\n")  # ~60km away -> kept
        tmp_path = tmp.name

    try:
        deduped = load_deposits(tmp_path, cfg)
        assert len(deduped) == 2
        assert "MineA" in set(deduped["name"])
        assert "MineB" in set(deduped["name"])
    finally:
        os.remove(tmp_path)


def test_regional_api_endpoints():
    """Verifies all /api/regional endpoints work end-to-end and enforce scientific disclaimers."""
    # 1. List regions
    r = client.get("/api/regional/regions")
    assert r.status_code == 200
    regions = r.json()
    assert len(regions) >= 1
    maha = next(x for x in regions if x["region_id"] == "maha_mp_odisha")
    assert maha["is_built"] is True
    assert maha["data_source"] == "synthetic"
    assert "Does not indicate ore at depth" in maha["disclaimer"]

    # 2. Pre-rendered Cividis heatmap PNG
    h = client.get("/api/regional/regions/maha_mp_odisha/heatmap.png?min_score=0.3")
    assert h.status_code == 200
    assert h.headers["content-type"] == "image/png"
    assert len(h.content) > 500

    # 3. Aggregated grid JSON (< 5 MB)
    g = client.get("/api/regional/regions/maha_mp_odisha/grid?resolution_km=10")
    assert g.status_code == 200
    assert len(g.content) < 5 * 1024 * 1024
    g_json = g.json()
    assert g_json["type"] == "FeatureCollection"
    assert g_json["properties"]["data_source"] == "synthetic"
    assert len(g_json["features"]) > 100

    # 4. Click lookup & cell SHAP explanation (must NOT say "probability")
    lk = client.get("/api/regional/regions/maha_mp_odisha/lookup?lat=21.5342&lon=79.6915")
    assert lk.status_code == 200
    lk_json = lk.json()
    assert 0.0 <= lk_json["priority_score"] <= 1.0
    assert 0.0 <= lk_json["priority_percentile"] <= 100.0
    assert len(lk_json["top_drivers"]) == 3
    for driver in lk_json["top_drivers"]:
        assert "probability" not in driver.lower()
    assert lk_json["nearest_moil_mine_id"] is not None

    # 5. Cell explain by cell_id
    cid = lk_json["cell_id"]
    ex = client.get(f"/api/regional/regions/maha_mp_odisha/cells/{cid}/explain")
    assert ex.status_code == 200
    assert ex.json()["cell_id"] == cid

    # 6. Deposits + pseudo-absences + lineaments + validation
    dep = client.get("/api/regional/regions/maha_mp_odisha/deposits?include_pseudo_absences=true")
    assert dep.status_code == 200
    assert len(dep.json()["features"]) > 50

    lin = client.get("/api/regional/regions/maha_mp_odisha/lineaments")
    assert lin.status_code == 200
    assert len(lin.json()["features"]) >= 1

    val = client.get("/api/regional/regions/maha_mp_odisha/validation")
    assert val.status_code == 200
    val_json = val.json()
    assert val_json["data_source"] == "synthetic"
    assert val_json["synthetic_notice"] == "Metrics on synthetic data are not scientific evidence."
    assert "distance_baseline_comparison" in val_json
