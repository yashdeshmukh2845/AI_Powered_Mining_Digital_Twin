import json
import math
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from pykrige.ok import OrdinaryKriging
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sqlalchemy.orm import Session

from backend.app.database.models import UploadedAssay
from backend.app.regional.config import ARTIFACTS_DIR, BASE_DIR
from backend.app.regional.mines_catalog import get_mine_by_id
from backend.app.regional.synthetic_mine_assays import (
    SYNTHETIC_MINE_ASSAYS_CSV,
    build_all_synthetic_mine_assays,
)

MINE_VALIDATION_DIR = os.path.join(ARTIFACTS_DIR, "mines")
DEMO_DIR = os.path.join(BASE_DIR, "data", "demo")


def _to_local_meters(
    lats: np.ndarray, lons: np.ndarray, ref_lat: float, ref_lon: float
) -> Tuple[np.ndarray, np.ndarray]:
    lat_m_deg = 110574.0
    lon_m_deg = 111320.0 * max(math.cos(math.radians(ref_lat)), 0.2)
    x_m = (lons - ref_lon) * lon_m_deg
    y_m = (lats - ref_lat) * lat_m_deg
    return x_m, y_m


def collect_mine_assays(
    mine_id: str, db: Session, include_demo_synthetic: bool = True
) -> Tuple[pd.DataFrame, str]:
    """
    Gathers Mn % assays strictly for `mine_id` from:
    1. Uploaded / mark-mined `uploaded_assays` rows in SQLite.
    2. Geo-matched synthetic demo borehole composites (`data/demo/boreholes.csv`)
       when `mine_id` matches and Indian coordinates apply.

    Never returns assays from unrelated mines or non-Mn (e.g. Indonesia Ni) datasets.
    """
    rows: List[Dict[str, Any]] = []
    sources_seen = set()

    # 1. User-uploaded or mark-mined measured assays
    db_assays = (
        db.query(UploadedAssay)
        .filter(UploadedAssay.mine_id == mine_id, UploadedAssay.mn_pct.isnot(None))
        .all()
    )
    for a in db_assays:
        if 6.0 <= a.lat <= 38.0 and 68.0 <= a.lon <= 98.0 and 0.0 <= a.mn_pct <= 75.0:
            ds = a.data_source or "uploaded"
            sources_seen.add(ds)
            rows.append({
                "id": a.id,
                "name": a.name or a.id,
                "lat": float(a.lat),
                "lon": float(a.lon),
                "mn_pct": float(a.mn_pct),
                "fe_pct": float(a.fe_pct) if a.fe_pct is not None else np.nan,
                "sio2_pct": float(a.sio2_pct) if a.sio2_pct is not None else np.nan,
                "depth": float(a.depth) if a.depth is not None else 15.0,
                "data_source": ds,
            })

    # 2. Demo borehole assays in data/demo/ and data/regional/synthetic/ (tagged data_source="synthetic")
    if include_demo_synthetic:
        demo_found = False
        bh_path = os.path.join(DEMO_DIR, "boreholes.csv")
        int_path = os.path.join(DEMO_DIR, "borehole_intervals.csv")
        assay_path = os.path.join(DEMO_DIR, "assay_samples.csv")
        if os.path.exists(bh_path) and os.path.exists(int_path):
            bhs = pd.read_csv(bh_path)
            mine_bhs = bhs[bhs["mine_id"] == mine_id]
            if not mine_bhs.empty:
                demo_found = True
                ints = pd.read_csv(int_path)
                merged = pd.merge(mine_bhs, ints, on="borehole_id", how="inner")
                if os.path.exists(assay_path):
                    assays_csv = pd.read_csv(assay_path)
                    if "interval_id" in assays_csv.columns and "id_y" in merged.columns:
                        merged = pd.merge(
                            merged,
                            assays_csv[["interval_id", "fe_grade", "sio2_grade"]],
                            left_on="id_y",
                            right_on="interval_id",
                            how="left",
                        )
                if "mn_grade" in merged.columns and not merged.empty:
                    for bh_id, grp in merged.groupby("borehole_id"):
                        # Composite ore-horizon intervals (>= 15% Mn) when intersected,
                        # matching Mine Map mineralized bench grades; barren holes use full-hole mean.
                        ore_sub = grp[grp["mn_grade"] >= 15.0]
                        use_grp = ore_sub if not ore_sub.empty else grp
                        lat_val = float(grp["lat"].iloc[0] if "lat" in grp.columns else grp["latitude"].iloc[0])
                        lon_val = float(grp["lon"].iloc[0] if "lon" in grp.columns else grp["longitude"].iloc[0])
                        if 6.0 <= lat_val <= 38.0 and 68.0 <= lon_val <= 98.0:
                            sources_seen.add("synthetic")
                            fe_val = (
                                float(use_grp["fe_grade"].dropna().mean())
                                if ("fe_grade" in use_grp.columns and use_grp["fe_grade"].notna().any())
                                else np.nan
                            )
                            sio2_val = (
                                float(use_grp["sio2_grade"].dropna().mean())
                                if ("sio2_grade" in use_grp.columns and use_grp["sio2_grade"].notna().any())
                                else np.nan
                            )
                            rows.append({
                                "id": str(bh_id),
                                "name": f"{bh_id} (demo)",
                                "lat": lat_val,
                                "lon": lon_val,
                                "mn_pct": float(use_grp["mn_grade"].mean()),
                                "fe_pct": fe_val,
                                "sio2_pct": sio2_val,
                                "depth": float(grp["to_depth"].max()),
                                "data_source": "synthetic",
                            })

        if not demo_found and SYNTHETIC_MINE_ASSAYS_CSV:
            syn_df = (
                pd.read_csv(SYNTHETIC_MINE_ASSAYS_CSV)
                if os.path.exists(SYNTHETIC_MINE_ASSAYS_CSV)
                else build_all_synthetic_mine_assays(SYNTHETIC_MINE_ASSAYS_CSV)
            )
            mine_syn = syn_df[syn_df["mine_id"] == mine_id]
            for _, g in mine_syn.iterrows():
                lat_val = float(g["lat"])
                lon_val = float(g["lon"])
                if 6.0 <= lat_val <= 38.0 and 68.0 <= lon_val <= 98.0:
                    sources_seen.add("synthetic")
                    rows.append({
                        "id": str(g["borehole_id"]),
                        "name": str(g.get("name", f"{g['borehole_id']} (demo)")),
                        "lat": lat_val,
                        "lon": lon_val,
                        "mn_pct": float(g["mn_pct"]),
                        "fe_pct": float(g["fe_pct"]) if pd.notna(g.get("fe_pct")) else np.nan,
                        "sio2_pct": float(g["sio2_pct"]) if pd.notna(g.get("sio2_pct")) else np.nan,
                        "depth": float(g["depth"]) if pd.notna(g.get("depth")) else 35.0,
                        "data_source": "synthetic",
                    })

    if not rows:
        return pd.DataFrame(
            columns=["id", "name", "lat", "lon", "mn_pct", "fe_pct", "sio2_pct", "depth", "data_source"]
        ), "none"

    df = pd.DataFrame(rows)
    if "public_real" in sources_seen and "synthetic" not in sources_seen:
        agg_source = "public_real"
    elif "uploaded" in sources_seen and "synthetic" not in sources_seen:
        agg_source = "uploaded"
    elif "uploaded" in sources_seen and "synthetic" in sources_seen:
        agg_source = "uploaded"  # user measurements augment synthetic demo baseline
    else:
        agg_source = "synthetic"

    return df, agg_source


def _fit_predict_kriging(
    train_x: np.ndarray,
    train_y: np.ndarray,
    train_val: np.ndarray,
    query_x: np.ndarray,
    query_y: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fits 2D Ordinary Kriging and returns (p50, p10, p90) clamped to [0, 75]%."""
    # Deduplicate identical locations so Kriging linear system stays positive definite
    coords_df = pd.DataFrame({"x": np.round(train_x, 1), "y": np.round(train_y, 1), "v": train_val})
    dedup = coords_df.groupby(["x", "y"], as_index=False)["v"].mean()

    if len(dedup) < 4 or float(dedup["v"].std()) < 1e-4:
        mu = np.full(len(query_x), float(np.mean(train_val)))
        sig = max(float(np.std(train_val)), 2.0)
        return np.clip(mu, 0.0, 75.0), np.clip(mu - 1.2816 * sig, 0.0, 75.0), np.clip(mu + 1.2816 * sig, 0.0, 75.0)

    sample_var = max(float(np.var(dedup["v"].values)), 1e-4)
    span = float(max(np.ptp(dedup["x"].values), np.ptp(dedup["y"].values), 500.0))
    min_ss = max(0.05 * sample_var, 0.25)

    try:
        ok = OrdinaryKriging(
            dedup["x"].values,
            dedup["y"].values,
            dedup["v"].values,
            variogram_model="spherical",
            verbose=False,
            enable_plotting=False,
        )
        params = getattr(ok, "variogram_model_parameters", None)
        if params is not None and len(params) >= 3:
            psill, rng, nugget = float(params[0]), float(params[1]), float(params[2])
            total_sill = psill + nugget
            # Prevent auto-fit pure-nugget or sub-grid collapse that flattens all predictions to global mean
            if total_sill <= 1e-6 or psill < 0.30 * total_sill or rng < 0.30 * span:
                ok = OrdinaryKriging(
                    dedup["x"].values,
                    dedup["y"].values,
                    dedup["v"].values,
                    variogram_model="spherical",
                    variogram_parameters={
                        "psill": 0.85 * sample_var,
                        "range": max(0.55 * span, 900.0),
                        "nugget": 0.15 * sample_var,
                    },
                    verbose=False,
                    enable_plotting=False,
                )
        z_pred, ss = ok.execute("points", query_x, query_y)
        p50 = np.asarray(z_pred, dtype=np.float64)
        sigma = np.sqrt(np.maximum(np.asarray(ss, dtype=np.float64), min_ss))
    except Exception:
        # Linear variogram fallback on degenerate spatial layout
        ok = OrdinaryKriging(
            dedup["x"].values,
            dedup["y"].values,
            dedup["v"].values,
            variogram_model="linear",
            verbose=False,
            enable_plotting=False,
        )
        z_pred, ss = ok.execute("points", query_x, query_y)
        p50 = np.asarray(z_pred, dtype=np.float64)
        sigma = np.sqrt(np.maximum(np.asarray(ss, dtype=np.float64), min_ss))

    p10 = np.clip(p50 - 1.2816 * sigma, 0.0, 75.0)
    p90 = np.clip(p50 + 1.2816 * sigma, 0.0, 75.0)
    p50 = np.clip(p50, 0.0, 75.0)
    return p50, np.minimum(p10, p50), np.maximum(p90, p50)


def _fit_predict_quantile_gbm(
    train_x: np.ndarray,
    train_y: np.ndarray,
    train_val: np.ndarray,
    query_x: np.ndarray,
    query_y: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Regularised Quantile Gradient Boosting Regressor for smaller assay counts (3..14)."""
    X_tr = np.column_stack([train_x / 1000.0, train_y / 1000.0, np.hypot(train_x, train_y) / 1000.0])
    X_q = np.column_stack([query_x / 1000.0, query_y / 1000.0, np.hypot(query_x, query_y) / 1000.0])

    preds: Dict[float, np.ndarray] = {}
    for alpha in (0.1, 0.5, 0.9):
        mdl = GradientBoostingRegressor(
            loss="quantile",
            alpha=alpha,
            n_estimators=35,
            max_depth=2,
            min_samples_leaf=2,
            learning_rate=0.06,
            subsample=0.9,
            random_state=42,
        )
        mdl.fit(X_tr, train_val)
        preds[alpha] = np.clip(mdl.predict(X_q), 0.0, 75.0)

    p50 = preds[0.5]
    p10 = np.minimum(preds[0.1], p50)
    p90 = np.maximum(preds[0.9], p50)
    return p50, p10, p90


def run_mine_loocv(
    x_m: np.ndarray, y_m: np.ndarray, mn_vals: np.ndarray, use_kriging: bool
) -> Dict[str, Any]:
    """
    Runs true Leave-One-Out Cross-Validation (LOOCV) on the mine's Mn % assays.
    Never returns hardcoded metrics.
    """
    n = len(mn_vals)
    if n < 5:
        return {
            "evaluated": False,
            "n_assays": n,
            "method": "ordinary_kriging" if use_kriging else "quantile_gbm",
            "reason": "Need at least 5 assays for Leave-One-Out Cross-Validation.",
        }

    preds_p50 = np.zeros(n, dtype=np.float64)
    preds_p10 = np.zeros(n, dtype=np.float64)
    preds_p90 = np.zeros(n, dtype=np.float64)

    for i in range(n):
        mask = np.ones(n, dtype=bool)
        mask[i] = False
        if use_kriging and (n - 1) >= 4:
            p50, p10, p90 = _fit_predict_kriging(
                x_m[mask], y_m[mask], mn_vals[mask], np.array([x_m[i]]), np.array([y_m[i]])
            )
        else:
            p50, p10, p90 = _fit_predict_quantile_gbm(
                x_m[mask], y_m[mask], mn_vals[mask], np.array([x_m[i]]), np.array([y_m[i]])
            )
        preds_p50[i] = p50[0]
        preds_p10[i] = p10[0]
        preds_p90[i] = p90[0]

    mae = float(mean_absolute_error(mn_vals, preds_p50))
    rmse = float(math.sqrt(mean_squared_error(mn_vals, preds_p50)))
    within = np.mean((mn_vals >= preds_p10) & (mn_vals <= preds_p90)) * 100.0
    mean_width = float(np.mean(preds_p90 - preds_p10))

    return {
        "evaluated": True,
        "n_assays": n,
        "method": "ordinary_kriging" if use_kriging else "quantile_gbm",
        "loocv_mae_mn_pct": round(mae, 3),
        "loocv_rmse_mn_pct": round(rmse, 3),
        "p10_p90_coverage_pct": round(float(within), 1),
        "mean_interval_width_pct": round(mean_width, 2),
        "evaluated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def validation_json_path(mine_id: str) -> str:
    os.makedirs(MINE_VALIDATION_DIR, exist_ok=True)
    return os.path.join(MINE_VALIDATION_DIR, f"{mine_id}_grade_validation.json")


def _estimate_auxiliary_element(
    assays_df: pd.DataFrame,
    col_name: str,
    ref_lat: float,
    ref_lon: float,
    qx_m: np.ndarray,
    qy_m: np.ndarray,
) -> Optional[np.ndarray]:
    """Estimates auxiliary quality metrics (Fe %, SiO2 %) ONLY where >= 3 valid assays exist."""
    if col_name not in assays_df.columns:
        return None
    sub = assays_df.dropna(subset=[col_name])
    if len(sub) < 3:
        return None
    ax, ay = _to_local_meters(sub["lat"].values, sub["lon"].values, ref_lat, ref_lon)
    vals = sub[col_name].values.astype(np.float64)
    if len(sub) >= 15:
        p50, _, _ = _fit_predict_kriging(ax, ay, vals, qx_m, qy_m)
    else:
        p50, _, _ = _fit_predict_quantile_gbm(ax, ay, vals, qx_m, qy_m)
    return np.round(p50, 2)


def estimate_grades_for_mine(
    mine_id: str,
    query_lats: np.ndarray,
    query_lons: np.ndarray,
    db: Session,
    save_validation: bool = True,
) -> Dict[str, Any]:
    """
    Estimates Mn % grade + P10-P90 ONLY if >= 3 assays exist for `mine_id`:
      - >= 15 assays -> Ordinary Kriging
      - 3..14 assays -> Regularised Quantile GBM
      - < 3 assays   -> grade_available=False ("No assay data: grade not estimated")
    """
    mine = get_mine_by_id(mine_id)
    ref_lat = float(mine["lat"]) if mine else float(np.mean(query_lats))
    ref_lon = float(mine["lon"]) if mine else float(np.mean(query_lons))

    assays_df, assay_source = collect_mine_assays(mine_id, db)
    n_assays = len(assays_df)

    if n_assays < 3:
        val_payload = {
            "mine_id": mine_id,
            "grade_available": False,
            "grade_status": "No assay data: grade not estimated",
            "method": "none",
            "n_assays": n_assays,
            "data_source": assay_source,
            "synthetic_notice": None,
            "loocv": {"evaluated": False, "n_assays": n_assays},
        }
        if save_validation:
            with open(validation_json_path(mine_id), "w", encoding="utf-8") as f:
                json.dump(val_payload, f, indent=2)
        return {
            "grade_available": False,
            "grade_status": "No assay data: grade not estimated",
            "method": "none",
            "n_assays": n_assays,
            "data_source": assay_source,
            "estimated_mn_pct": None,
            "estimated_fe_pct": None,
            "estimated_sio2_pct": None,
            "p10": None,
            "p90": None,
            "validation": val_payload,
            "assays": assays_df,
        }

    ax_m, ay_m = _to_local_meters(assays_df["lat"].values, assays_df["lon"].values, ref_lat, ref_lon)
    qx_m, qy_m = _to_local_meters(query_lats, query_lons, ref_lat, ref_lon)
    mn_vals = assays_df["mn_pct"].values.astype(np.float64)

    use_kriging = n_assays >= 15
    method_name = "ordinary_kriging" if use_kriging else "quantile_gbm"

    if use_kriging:
        p50, p10, p90 = _fit_predict_kriging(ax_m, ay_m, mn_vals, qx_m, qy_m)
    else:
        p50, p10, p90 = _fit_predict_quantile_gbm(ax_m, ay_m, mn_vals, qx_m, qy_m)

    est_fe = _estimate_auxiliary_element(assays_df, "fe_pct", ref_lat, ref_lon, qx_m, qy_m)
    est_sio2 = _estimate_auxiliary_element(assays_df, "sio2_pct", ref_lat, ref_lon, qx_m, qy_m)

    loocv = run_mine_loocv(ax_m, ay_m, mn_vals, use_kriging=use_kriging)
    val_payload = {
        "mine_id": mine_id,
        "grade_available": True,
        "grade_status": "estimated_demo_values" if assay_source == "synthetic" else "estimated",
        "method": method_name,
        "n_assays": n_assays,
        "data_source": assay_source,
        "synthetic_notice": (
            "Metrics on synthetic data are not scientific evidence."
            if assay_source == "synthetic"
            else None
        ),
        "loocv": loocv,
    }
    if save_validation:
        with open(validation_json_path(mine_id), "w", encoding="utf-8") as f:
            json.dump(val_payload, f, indent=2)

    return {
        "grade_available": True,
        "grade_status": val_payload["grade_status"],
        "method": method_name,
        "n_assays": n_assays,
        "data_source": assay_source,
        "estimated_mn_pct": np.round(p50, 2),
        "estimated_fe_pct": est_fe,
        "estimated_sio2_pct": est_sio2,
        "p10": np.round(p10, 2),
        "p90": np.round(p90, 2),
        "validation": val_payload,
        "assays": assays_df,
    }
