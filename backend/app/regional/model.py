import json
import os
import subprocess
from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
import shap
import xgboost as xgb
from PIL import Image
from scipy.spatial import cKDTree

from backend.app.regional.config import BASE_DIR, PROCESSED_DIR, RegionConfig
from backend.app.regional.pipeline import MODEL_FEATURE_COLUMNS
from backend.app.regional.validation import (
    _make_logreg_calibrated,
    _make_rf_calibrated,
    _make_xgb_calibrated,
    run_spatial_validation,
    sample_pseudo_absences,
)

# Color-blind-safe Cividis 8-stop LUT (R, G, B) from dark navy -> slate -> olive -> bright yellow
CIVIDIS_STOPS = np.array([
    [0, 32, 76],
    [28, 54, 108],
    [66, 78, 107],
    [102, 105, 112],
    [141, 134, 114],
    [183, 165, 106],
    [226, 200, 86],
    [253, 231, 37],
], dtype=np.float64)

FEATURE_READABLE_NAMES: Dict[str, str] = {
    "is_sausar_group": "Inside/adjacent to Sausar Group",
    "is_iron_ore_group": "Inside/adjacent to Iron Ore Group",
    "is_gangpur_group": "Inside/adjacent to Gangpur Group",
    "dist_favourable_unit_km": "Distance to favourable geological group",
    "lith_metasediment": "Metasedimentary host lithology",
    "lith_granite_gneiss": "Granite-gneiss cratonic terrain",
    "lith_volcanic_mafic": "Mafic / basaltic rock cover",
    "lith_alluvium": "Alluvial valley cover",
    "dist_nearest_lineament_km": "Distance to nearest structural lineament",
    "lineament_density_km2": "Structural fault/lineament density",
    "magnetic_anomaly_nT": "EMAG2 magnetic anomaly (nT)",
    "gravity_bouguer_mgal": "WGM2012 Bouguer gravity anomaly (mGal)",
    "ferric_iron_ratio": "Sentinel-2 ferric iron ratio (B4/B2)",
    "ferrous_iron_ratio": "Sentinel-2 ferrous iron ratio (B11/B8)",
    "clay_ratio": "Sentinel-2 clay alteration ratio (B11/B12)",
    "ndvi": "Vegetation canopy cover (NDVI)",
    "elevation_m": "Elevation (SRTM DEM)",
    "slope_deg": "Topographic slope (deg)",
    "relief_m": "Local terrain relief (m)",
}


def _get_git_hash() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=BASE_DIR,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
        return out.decode("utf-8").strip()
    except Exception:
        return "unknown"


def _map_to_cividis_rgba(scores: np.ndarray, valid_mask: np.ndarray, min_score: float = 0.0) -> np.ndarray:
    """Maps continuous scores in [0,1] into color-blind-safe Cividis RGBA uint8 image."""
    h, w = scores.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)

    show = valid_mask & (scores >= min_score)
    if not np.any(show):
        return rgba

    # Stretch displayed scores cleanly over [0, 1] for crisp regional contrast
    norm_vals = np.clip(scores[show], 0.0, 1.0)
    pos = norm_vals * (len(CIVIDIS_STOPS) - 1)
    idx0 = np.floor(pos).astype(int)
    idx1 = np.minimum(idx0 + 1, len(CIVIDIS_STOPS) - 1)
    frac = (pos - idx0)[:, np.newaxis]

    rgb = (1.0 - frac) * CIVIDIS_STOPS[idx0] + frac * CIVIDIS_STOPS[idx1]
    rgba[show, :3] = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
    # Semi-transparent at lower scores, stronger opacity at top priority belts
    alpha = np.clip(115 + 115 * norm_vals, 115, 230).astype(np.uint8)
    rgba[show, 3] = alpha
    return rgba


def render_heatmap_png_bytes(
    df: pd.DataFrame, config: RegionConfig, min_score: float = 0.0
) -> bytes:
    """Renders a crisp WGS84-aligned RGBA PNG overlay of all ~275k 1km priority scores."""
    bbox = config.bounding_box
    width, height = 800, 300
    lons = df["centroid_lon"].values
    lats = df["centroid_lat"].values
    scores = df["priority_score"].values

    px = np.clip(
        np.floor((lons - bbox.min_lon) / (bbox.max_lon - bbox.min_lon) * width).astype(int),
        0,
        width - 1,
    )
    py = np.clip(
        np.floor((bbox.max_lat - lats) / (bbox.max_lat - bbox.min_lat) * height).astype(int),
        0,
        height - 1,
    )

    grid_sum = np.zeros((height, width), dtype=np.float64)
    grid_cnt = np.zeros((height, width), dtype=np.int32)
    np.add.at(grid_sum, (py, px), scores)
    np.add.at(grid_cnt, (py, px), 1)

    valid = grid_cnt > 0
    avg_scores = np.zeros((height, width), dtype=np.float64)
    avg_scores[valid] = grid_sum[valid] / grid_cnt[valid]

    rgba = _map_to_cividis_rgba(avg_scores, valid, min_score=min_score)
    img = Image.fromarray(rgba, mode="RGBA")
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _build_aggregated_cache(df: pd.DataFrame, res_km: int) -> pd.DataFrame:
    """Aggregates 1km cells into `res_km` x `res_km` summary blocks for fast vector queries."""
    work = df.copy()
    work["agg_row"] = (work["grid_row"] // res_km).astype(int)
    work["agg_col"] = (work["grid_col"] // res_km).astype(int)

    grouped = work.groupby(["agg_row", "agg_col"], as_index=False).agg(
        centroid_lon=("centroid_lon", "mean"),
        centroid_lat=("centroid_lat", "mean"),
        x_proj=("x_proj", "mean"),
        y_proj=("y_proj", "mean"),
        priority_score=("priority_score", "mean"),
        max_priority_score=("priority_score", "max"),
        priority_percentile=("priority_percentile", "mean"),
        low_confidence_cover=("low_confidence_cover", "mean"),
        ndvi=("ndvi", "mean"),
        is_sausar_group=("is_sausar_group", "max"),
        is_iron_ore_group=("is_iron_ore_group", "max"),
        is_gangpur_group=("is_gangpur_group", "max"),
        dist_favourable_unit_km=("dist_favourable_unit_km", "mean"),
        dist_nearest_lineament_km=("dist_nearest_lineament_km", "mean"),
        magnetic_anomaly_nT=("magnetic_anomaly_nT", "mean"),
        gravity_bouguer_mgal=("gravity_bouguer_mgal", "mean"),
        nearest_moil_mine_id=("nearest_moil_mine_id", "first"),
        nearest_moil_mine_dist_km=("nearest_moil_mine_dist_km", "min"),
        sub_region=("sub_region", "first"),
        data_source=("data_source", "first"),
        cell_count=("cell_id", "count"),
    )
    grouped["cell_id"] = [f"AGG{res_km}_{r}_{c}" for r, c in zip(grouped["agg_row"], grouped["agg_col"])]
    grouped["low_confidence_cover"] = grouped["low_confidence_cover"] > 0.5
    return grouped


def _extract_shap_boosters(xgb_calibrated_models: List[Any]) -> List[Any]:
    """Extracts underlying XGBoost boosters from CalibratedClassifierCV draws."""
    boosters: List[Any] = []
    for cal_mdl in xgb_calibrated_models:
        for cc in cal_mdl.calibrated_classifiers_:
            est = cc.estimator
            boosters.append(est.get_booster() if hasattr(est, "get_booster") else est)
    return boosters


def _compute_shap_matrix(boosters: List[Any], X: np.ndarray) -> np.ndarray:
    """
    Computes exact TreeSHAP attributions averaged across ensemble draws.
    Uses shap.TreeExplainer where compatible, falling back seamlessly to
    XGBoost's native C++ TreeSHAP engine (pred_contribs=True) for XGBoost 3.x.
    """
    acc = None
    dmat = xgb.DMatrix(X)
    for booster in boosters:
        try:
            exp = shap.TreeExplainer(booster)
            vals = exp.shap_values(X)
            if isinstance(vals, list):
                vals = vals[-1]
            arr = np.asarray(vals, dtype=np.float64)
        except Exception:
            contribs = booster.predict(dmat, pred_contribs=True)
            arr = np.asarray(contribs[:, :-1], dtype=np.float64)
        acc = arr if acc is None else (acc + arr)
    return acc / max(len(boosters), 1)


def _format_plain_driver(feat_name: str, feat_val: float, shap_val: float, rel_pct: float) -> str:
    """Formats a SHAP attribution strictly as direction + relative magnitude (NEVER probability)."""
    direction = "increases priority" if shap_val >= 0 else "decreases priority"
    if feat_name == "is_sausar_group":
        prefix = "Inside/adjacent Sausar Group" if feat_val >= 0.5 else "Outside Sausar Group"
    elif feat_name == "is_iron_ore_group":
        prefix = "Inside/adjacent Iron Ore Group" if feat_val >= 0.5 else "Outside Iron Ore Group"
    elif feat_name == "is_gangpur_group":
        prefix = "Inside/adjacent Gangpur Group" if feat_val >= 0.5 else "Outside Gangpur Group"
    elif feat_name == "dist_favourable_unit_km":
        prefix = (
            f"Close to favourable unit ({feat_val:.1f} km)"
            if feat_val <= 15.0
            else f"Far from favourable units ({feat_val:.1f} km)"
        )
    elif feat_name == "dist_nearest_lineament_km":
        prefix = (
            f"Near mapped fault/lineament ({feat_val:.1f} km)"
            if feat_val <= 10.0
            else f"Distant from faults ({feat_val:.1f} km)"
        )
    elif feat_name == "ndvi":
        prefix = (
            f"Dense vegetation canopy (NDVI {feat_val:.2f})"
            if feat_val > 0.45
            else f"Good rock exposure (NDVI {feat_val:.2f})"
        )
    else:
        readable = FEATURE_READABLE_NAMES.get(feat_name, feat_name)
        prefix = f"{readable} ({feat_val:.2f})"

    return f"{prefix} — {direction} ({rel_pct:.0f}% rel. attribution)"


def explain_cell_row(
    artifact: Dict[str, Any], row: pd.Series
) -> Dict[str, Any]:
    """Computes live SHAP explanation for one 1 km cell using direction & relative magnitude."""
    features_order: List[str] = artifact["feature_columns"]
    X_cell = np.array([[float(row[col]) for col in features_order]], dtype=np.float64)

    boosters = _extract_shap_boosters(artifact["xgb_models"])
    shap_vec = _compute_shap_matrix(boosters, X_cell)[0]
    abs_sum = float(np.sum(np.abs(shap_vec))) + 1e-9

    contributions = []
    for col, val, sv in zip(features_order, X_cell[0], shap_vec):
        rel_pct = float(abs(sv) / abs_sum * 100.0)
        contributions.append({
            "feature": col,
            "display_name": FEATURE_READABLE_NAMES.get(col, col),
            "value": round(float(val), 4),
            "direction": "increases_priority" if sv >= 0 else "decreases_priority",
            "relative_magnitude_pct": round(rel_pct, 1),
            "shap_margin": round(float(sv), 4),
            "narrative": _format_plain_driver(col, float(val), float(sv), rel_pct),
        })

    contributions.sort(key=lambda c: c["relative_magnitude_pct"], reverse=True)
    top_3 = [c["narrative"] for c in contributions[:3]]

    ndvi_val = float(row["ndvi"])
    low_conf = bool(row["low_confidence_cover"])
    confidence_flag = (
        f"Low Surface Confidence (Dense Cover NDVI {ndvi_val:.2f} > 0.45)"
        if low_conf
        else f"Moderate-High Surface Exposure Confidence (NDVI {ndvi_val:.2f})"
    )

    mine_id = row.get("nearest_moil_mine_id")
    mine_dist = row.get("nearest_moil_mine_dist_km")
    if pd.isna(mine_id):
        mine_id = None
    if pd.isna(mine_dist):
        mine_dist = None

    return {
        "cell_id": str(row["cell_id"]),
        "centroid_lon": float(row["centroid_lon"]),
        "centroid_lat": float(row["centroid_lat"]),
        "sub_region": str(row["sub_region"]),
        "priority_score": round(float(row["priority_score"]), 4),
        "priority_percentile": round(float(row["priority_percentile"]), 1),
        "low_confidence_cover": low_conf,
        "confidence_flag": confidence_flag,
        "top_drivers": top_3,
        "shap_contributions": contributions[:8],
        "features": {col: round(float(row[col]), 4) for col in features_order},
        "nearest_moil_mine_id": mine_id,
        "nearest_moil_mine_dist_km": float(mine_dist) if mine_dist is not None else None,
        "data_source": str(row["data_source"]),
    }


def train_and_validate_regional_model(
    df: pd.DataFrame, config: RegionConfig, data_source: str
) -> Tuple[pd.DataFrame, Dict[str, Any], Dict[str, Any]]:
    """
    Executes:
    1. Honest spatial validation (LORO + 50 km Block CV across multiple pseudo-absence draws)
       including shallow XGBoost, Random Forest, Logistic Regression, and train-only Distance baseline.
    2. Final multi-draw ensemble fitting over all belt positives & pseudo-absences.
    3. Scoring all ~275k cells into priority_score in [0,1] + priority_percentile in [0,100].
    4. Computing global SHAP importance & rendering heatmap + 5km/10km aggregated caches.
    """
    # 1. Run rigorous spatial CV
    validation_report = run_spatial_validation(df, config)

    # 2. Train full-belt multi-draw ensemble
    pos_indices = np.where(df["is_deposit"].values == 1)[0]
    n_pos = len(pos_indices)
    n_neg = n_pos * config.pseudo_absence.negatives_per_positive
    n_draws = config.pseudo_absence.n_draws
    base_seed = config.pseudo_absence.random_seed

    xgb_models = []
    rf_models = []
    logreg_models = []

    for d in range(n_draws):
        neg_idx = sample_pseudo_absences(
            df=df,
            pos_indices=pos_indices,
            exclusion_radius_km=config.pseudo_absence.exclusion_radius_km,
            n_negatives=n_neg,
            seed=base_seed + d * 101,
        )
        train_idx = np.concatenate([pos_indices, neg_idx])
        train_y = np.concatenate([np.ones(len(pos_indices), dtype=int), np.zeros(len(neg_idx), dtype=int)])
        X_train = df.loc[train_idx, MODEL_FEATURE_COLUMNS].values

        spw = float(len(neg_idx) / max(len(pos_indices), 1))
        xgb_mdl = _make_xgb_calibrated(spw, base_seed + d)
        rf_mdl = _make_rf_calibrated(base_seed + d)
        lr_mdl = _make_logreg_calibrated(base_seed + d)

        xgb_mdl.fit(X_train, train_y)
        rf_mdl.fit(X_train, train_y)
        lr_mdl.fit(X_train, train_y)

        xgb_models.append(xgb_mdl)
        rf_models.append(rf_mdl)
        logreg_models.append(lr_mdl)

    # 3. Score ALL grid cells by averaging across the multi-draw calibrated XGBoost ensemble
    X_all = df[MODEL_FEATURE_COLUMNS].values
    score_acc = np.zeros(len(df), dtype=np.float64)
    for mdl in xgb_models:
        score_acc += mdl.predict_proba(X_all)[:, 1]
    priority_scores = np.clip(score_acc / len(xgb_models), 0.0, 1.0)

    # Percentiles computed cleanly via rank ordering
    ranks = pd.Series(priority_scores).rank(method="average", pct=True).values
    priority_percentiles = np.round(ranks * 100.0, 2)

    df_scored = df.copy()
    df_scored["priority_score"] = np.round(priority_scores, 5)
    df_scored["priority_percentile"] = priority_percentiles

    # 4. Global SHAP Feature Importance over representative sample (positives + 2500 grid cells)
    rng = np.random.default_rng(base_seed)
    bg_sample = rng.choice(len(df_scored), size=min(2500, len(df_scored)), replace=False)
    shap_idx = np.unique(np.concatenate([pos_indices, bg_sample]))
    X_shap = df_scored.loc[shap_idx, MODEL_FEATURE_COLUMNS].values

    boosters = _extract_shap_boosters(xgb_models)
    shap_vals = _compute_shap_matrix(boosters, X_shap)
    mean_abs_shap = np.mean(np.abs(shap_vals), axis=0)
    total_shap = float(np.sum(mean_abs_shap)) + 1e-9

    feat_importance = []
    for col, mag in zip(MODEL_FEATURE_COLUMNS, mean_abs_shap):
        feat_importance.append({
            "feature": col,
            "display_name": FEATURE_READABLE_NAMES.get(col, col),
            "mean_abs_shap": round(float(mag), 4),
            "relative_importance_pct": round(float(mag / total_shap * 100.0), 2),
        })
    feat_importance.sort(key=lambda x: x["relative_importance_pct"], reverse=True)

    # 5. Version & metadata
    git_hash = _get_git_hash()
    trained_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    model_version = f"v1.0.0-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{git_hash}"

    validation_report["model_version"] = model_version
    validation_report["trained_at"] = trained_at
    validation_report["git_hash"] = git_hash
    validation_report["data_source"] = data_source
    validation_report["synthetic_notice"] = (
        "Metrics on synthetic data are not scientific evidence."
        if data_source == "synthetic"
        else None
    )
    validation_report["n_positives"] = int(n_pos)
    validation_report["n_negatives_per_draw"] = int(n_neg)
    validation_report["total_grid_cells"] = int(len(df_scored))
    validation_report["feature_importance"] = feat_importance

    artifact = {
        "region_id": config.region_id,
        "model_version": model_version,
        "trained_at": trained_at,
        "git_hash": git_hash,
        "data_source": data_source,
        "n_positives": int(n_pos),
        "n_negatives_per_draw": int(n_neg),
        "n_draws": int(n_draws),
        "feature_columns": list(MODEL_FEATURE_COLUMNS),
        "xgb_models": xgb_models,
        "rf_models": rf_models,
        "logreg_models": logreg_models,
    }

    # Save artifacts, scored Parquet, pre-aggregated grids, and pre-rendered PNG
    joblib.dump(artifact, config.model_artifact_path(), compress=3)
    with open(config.validation_artifact_path(), "w", encoding="utf-8") as f:
        json.dump(validation_report, f, indent=2)

    df_scored.to_parquet(config.parquet_path(), index=False, engine="pyarrow")
    _build_aggregated_cache(df_scored, 5).to_parquet(config.grid_cache_path(5), index=False, engine="pyarrow")
    _build_aggregated_cache(df_scored, 10).to_parquet(config.grid_cache_path(10), index=False, engine="pyarrow")

    png_bytes = render_heatmap_png_bytes(df_scored, config, min_score=0.0)
    with open(config.heatmap_path(), "wb") as f:
        f.write(png_bytes)

    return df_scored, artifact, validation_report
