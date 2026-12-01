import math
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from sqlalchemy.orm import Session

from backend.app.database.models import MiningLog, UploadedAssay
from backend.app.regional.config import load_region_config
from backend.app.regional.mine_grade_model import (
    _to_local_meters,
    estimate_grades_for_mine,
)
from backend.app.regional.mines_catalog import get_mine_by_id, make_lease_polygon_geojson
from backend.app.regional.model import explain_cell_row
from backend.app.regional.pipeline import MODEL_FEATURE_COLUMNS, load_feature_cache


def _generate_lease_candidate_grid(
    mine: Dict[str, Any], spacing_m: float = 400.0
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Generates candidate extraction points uniformly across the mine's lease circle
    at ~400 m resolution (exceeding the default 150 m exclusion buffer so valid unmined
    candidates exist across the lease).
    """
    ref_lat = float(mine["lat"])
    ref_lon = float(mine["lon"])
    radius_m = float(mine.get("lease_radius_km", 2.5)) * 1000.0

    steps = np.arange(-radius_m + 0.5 * spacing_m, radius_m, spacing_m)
    gx, gy = np.meshgrid(steps, steps)
    gx_flat = gx.ravel()
    gy_flat = gy.ravel()
    inside = (gx_flat ** 2 + gy_flat ** 2) <= (radius_m ** 2)

    xs_m = gx_flat[inside]
    ys_m = gy_flat[inside]

    lat_m_deg = 110574.0
    lon_m_deg = 111320.0 * max(math.cos(math.radians(ref_lat)), 0.2)
    lats = ref_lat + ys_m / lat_m_deg
    lons = ref_lon + xs_m / lon_m_deg
    return lats, lons, xs_m, ys_m


def _build_next_point_rationale(
    cand: Dict[str, Any],
    last_mined: Optional[Dict[str, Any]],
    grade_available: bool,
) -> str:
    """Constructs a plain-English engineering rationale for why a candidate is ranked Next Best."""
    parts = [
        f"Regional Exploration Priority ranks at {cand['priority_score']:.1f}/100"
    ]
    if grade_available and cand.get("estimated_mn_pct") is not None:
        grade_lbl = "demo value" if cand.get("grade_data_source") == "synthetic" else "estimated"
        parts.append(
            f"{grade_lbl} Mn grade ~{cand['estimated_mn_pct']:.1f}% (P10–P90: {cand['p10']:.1f}–{cand['p90']:.1f}%)"
        )
    else:
        parts.append("grade unestimated (no local assay coverage yet)")

    if last_mined is not None and cand.get("distance_from_last_mined_m") is not None:
        parts.append(
            f"spaced {cand['distance_from_last_mined_m']:.0f} m from last mined point ({last_mined['cell_id']})"
        )

    drivers = cand.get("shap_drivers") or []
    if drivers:
        parts.append(f"Primary driver: {drivers[0]}")

    return "; ".join(parts) + "."


def rank_mine_candidates(
    mine_id: str,
    db: Session,
    w_priority: float = 0.50,
    w_grade: float = 0.35,
    w_certainty: float = 0.15,
    min_spacing_m: float = 150.0,
) -> Dict[str, Any]:
    """
    Scores & ranks all active candidate locations inside `mine_id`'s lease:
    1. Attaches regional Exploration Priority Score (0-100 percentile rank) from the belt model.
    2. Attaches Kriging (>=15 assays) or Quantile GBM (3-14 assays) grade estimate if assays exist.
    3. Excludes any already-mined cell AND any candidate within `min_spacing_m` of a mined point.
    4. Applies configurable normalized weights (w_priority, w_grade, w_certainty).
    """
    mine = get_mine_by_id(mine_id)
    if not mine:
        raise ValueError(f"Mine '{mine_id}' not found in India mines catalogue.")

    region_id = mine["belt_region_id"]
    cfg = load_region_config(region_id)
    features_df, _ = load_feature_cache(cfg)
    artifact = joblib.load(cfg.model_artifact_path())
    region_source = str(features_df["data_source"].iloc[0])

    cand_lats, cand_lons, cand_xm, cand_ym = _generate_lease_candidate_grid(mine, spacing_m=420.0)
    if len(cand_lats) == 0:
        cand_lats = np.array([float(mine["lat"])])
        cand_lons = np.array([float(mine["lon"])])
        cand_xm = np.array([0.0])
        cand_ym = np.array([0.0])

    # Smoothly interpolate regional priority across k=4 nearest 1km cells (avoids 1km snapping ties)
    k_nbrs = min(4, len(features_df))
    reg_tree = cKDTree(features_df[["centroid_lon", "centroid_lat"]].values)
    reg_dists, reg_knn = reg_tree.query(np.column_stack([cand_lons, cand_lats]), k=k_nbrs)
    if k_nbrs == 1:
        reg_dists = reg_dists[:, None]
        reg_knn = reg_knn[:, None]
    reg_idx = reg_knn[:, 0]
    has_cached_prio = "priority_score" in features_df.columns and "priority_percentile" in features_df.columns
    if has_cached_prio:
        prio_col = features_df["priority_score"].values
        pct_col = features_df["priority_percentile"].values

    # Query already-mined & skipped cells from mining_log
    log_rows = (
        db.query(MiningLog)
        .filter(MiningLog.mine_id == mine_id)
        .order_by(MiningLog.created_at.asc())
        .all()
    )
    mined_rows = [r for r in log_rows if r.status == "mined"]
    skipped_ids = {r.cell_id for r in log_rows if r.status == "skipped"}
    mined_ids = {r.cell_id for r in mined_rows}

    mined_xm = np.array([])
    mined_ym = np.array([])
    last_mined_info: Optional[Dict[str, Any]] = None
    if mined_rows:
        m_lats = np.array([r.lat for r in mined_rows], dtype=np.float64)
        m_lons = np.array([r.lon for r in mined_rows], dtype=np.float64)
        mined_xm, mined_ym = _to_local_meters(m_lats, m_lons, float(mine["lat"]), float(mine["lon"]))
        last_r = mined_rows[-1]
        last_mined_info = {
            "log_id": last_r.log_id,
            "cell_id": last_r.cell_id,
            "lat": float(last_r.lat),
            "lon": float(last_r.lon),
            "actual_mn_pct": last_r.actual_mn_pct,
        }

    # Filter exclusions: already mined/skipped OR within min_spacing_m of any mined point
    keep_mask = np.ones(len(cand_lats), dtype=bool)
    dist_last_m = np.full(len(cand_lats), np.nan, dtype=np.float64)
    cand_ids = [f"{mine_id}_C_{i+1:03d}" for i in range(len(cand_lats))]

    if mined_rows:
        mined_tree = cKDTree(np.column_stack([mined_xm, mined_ym]))
        d_nearest_mined, _ = mined_tree.query(np.column_stack([cand_xm, cand_ym]), k=1)
        last_xy = np.array([mined_xm[-1], mined_ym[-1]])
        dist_last_m = np.hypot(cand_xm - last_xy[0], cand_ym - last_xy[1])
        keep_mask &= (d_nearest_mined >= float(min_spacing_m))

    for i, cid in enumerate(cand_ids):
        if cid in mined_ids or cid in skipped_ids:
            keep_mask[i] = False

    # Estimate grades strictly from mine assays (Kriging >= 15, QGBM 3-14, None < 3)
    grade_res = estimate_grades_for_mine(mine_id, cand_lats, cand_lons, db, save_validation=True)
    grade_available = bool(grade_res["grade_available"])

    # Normalize active weights cleanly
    total_w = max(w_priority + (w_grade + w_certainty if grade_available else 0.0), 1e-6)
    wp = w_priority / total_w
    wg = (w_grade / total_w) if grade_available else 0.0
    wc = (w_certainty / total_w) if grade_available else 0.0

    candidates: List[Dict[str, Any]] = []
    valid_indices = np.where(keep_mask)[0]

    # Pre-normalize grade & uncertainty across valid candidates
    fe_arr = grade_res.get("estimated_fe_pct")
    sio2_arr = grade_res.get("estimated_sio2_pct")
    if grade_available and len(valid_indices) > 0:
        mn_arr = grade_res["estimated_mn_pct"]
        width_arr = grade_res["p90"] - grade_res["p10"]
        mn_min, mn_max = float(np.min(mn_arr)), float(np.max(mn_arr))
        w_min, w_max = float(np.min(width_arr)), float(np.max(width_arr))
    else:
        mn_arr = None
        width_arr = None
        mn_min = mn_max = w_min = w_max = 0.0

    # Cache regional cell explanations for unique regional cell IDs inside lease
    explain_cache: Dict[int, Dict[str, Any]] = {}
    for idx in valid_indices:
        r_idx = int(reg_idx[idx])
        if r_idx not in explain_cache:
            reg_row = features_df.iloc[r_idx]
            explain_cache[r_idx] = explain_cell_row(artifact, reg_row)

        exp = explain_cache[r_idx]
        if has_cached_prio:
            d_k = reg_dists[idx]
            idx_k = reg_knn[idx]
            w_k = 1.0 / (d_k ** 2 + 1e-10)
            w_k /= np.sum(w_k)
            p_norm = float(np.sum(w_k * prio_col[idx_k]))
            p_pct = float(np.sum(w_k * pct_col[idx_k]))
        else:
            p_norm = float(exp["priority_score"])
            p_pct = float(exp["priority_percentile"])
        p_score_100 = round(p_norm * 100.0, 1)

        if grade_available and mn_arr is not None and width_arr is not None:
            est_mn = float(mn_arr[idx])
            p10 = float(grade_res["p10"][idx])
            p90 = float(grade_res["p90"][idx])
            width = float(width_arr[idx])
            g_norm = (est_mn - mn_min) / max(mn_max - mn_min, 1e-6)
            u_norm = 1.0 - (width - w_min) / max(w_max - w_min, 1e-6)
            grade_ds = grade_res["data_source"]
            grade_tag = " (demo values)" if grade_ds == "synthetic" else ""
            label_text = f"score {p_score_100:.0f} | Mn ~{est_mn:.1f}% ({p10:.1f}-{p90:.1f}){grade_tag}"
            grade_status = grade_res["grade_status"]
        else:
            est_mn = None
            p10 = None
            p90 = None
            g_norm = 0.0
            u_norm = 0.0
            grade_ds = None
            label_text = f"score {p_score_100:.0f} | No assay data: grade not estimated"
            grade_status = "No assay data: grade not estimated"

        comp_score = round(wp * p_norm + wg * g_norm + wc * u_norm, 4)

        # Preserve clear composite provenance tag
        if grade_available and grade_ds == "uploaded":
            eff_source = "uploaded"
        elif grade_available and grade_ds == "public_real":
            eff_source = "public_real"
        elif region_source == "synthetic" or grade_ds == "synthetic":
            eff_source = "synthetic"
        else:
            eff_source = region_source

        est_fe = float(fe_arr[idx]) if (fe_arr is not None and not np.isnan(fe_arr[idx])) else None
        est_sio2 = float(sio2_arr[idx]) if (sio2_arr is not None and not np.isnan(sio2_arr[idx])) else None

        candidates.append({
            "cell_id": cand_ids[idx],
            "lat": round(float(cand_lats[idx]), 5),
            "lon": round(float(cand_lons[idx]), 5),
            "priority_score": p_score_100,
            "priority_percentile": round(p_pct, 1),
            "estimated_mn_pct": round(est_mn, 2) if est_mn is not None else None,
            "estimated_fe_pct": round(est_fe, 2) if est_fe is not None else None,
            "estimated_sio2_pct": round(est_sio2, 2) if est_sio2 is not None else None,
            "p10": round(p10, 2) if p10 is not None else None,
            "p90": round(p90, 2) if p90 is not None else None,
            "grade_available": grade_available,
            "grade_status": grade_status,
            "grade_model_method": grade_res["method"],
            "grade_data_source": grade_ds,
            "composite_rank_score": comp_score,
            "low_confidence_cover": bool(exp["low_confidence_cover"]),
            "shap_drivers": exp["top_drivers"],
            "distance_from_last_mined_m": (
                round(float(dist_last_m[idx]), 1) if not np.isnan(dist_last_m[idx]) else None
            ),
            "label_text": label_text,
            "data_source": eff_source,
            "model_version": artifact["model_version"],
        })

    candidates.sort(key=lambda c: c["composite_rank_score"], reverse=True)
    for rank_i, cand in enumerate(candidates, start=1):
        cand["rank"] = rank_i

    next_best = candidates[0] if candidates else None
    rationale = (
        _build_next_point_rationale(next_best, last_mined_info, grade_available)
        if next_best
        else "No remaining unmined candidates outside the minimum spacing exclusion radius."
    )

    mined_timeline = [
        {
            "order": idx + 1,
            "log_id": r.log_id,
            "cell_id": r.cell_id,
            "lat": float(r.lat),
            "lon": float(r.lon),
            "status": r.status,
            "predicted_score": float(r.predicted_score),
            "predicted_mn_pct": r.predicted_mn_pct,
            "p10": r.p10,
            "p90": r.p90,
            "actual_mn_pct": r.actual_mn_pct,
            "tonnes_extracted": r.tonnes_extracted,
            "mined_date": r.mined_date,
            "operator": r.operator,
            "notes": r.notes,
            "data_source": r.data_source,
            "model_version": r.model_version,
        }
        for idx, r in enumerate(mined_rows)
    ]

    assays_list = (
        grade_res["assays"].where(pd.notna(grade_res["assays"]), None).to_dict(orient="records")
        if not grade_res["assays"].empty
        else []
    )

    return {
        "mine": {
            **mine,
            "lease_geojson": make_lease_polygon_geojson(mine),
        },
        "weights": {
            "w_priority": round(w_priority, 2),
            "w_grade": round(w_grade, 2),
            "w_certainty": round(w_certainty, 2),
            "min_spacing_m": float(min_spacing_m),
        },
        "data_source": next_best["data_source"] if next_best else region_source,
        "grade_available": grade_available,
        "grade_status": grade_res["grade_status"],
        "grade_model_method": grade_res["method"],
        "n_assays": grade_res["n_assays"],
        "grade_validation": grade_res["validation"],
        "next_best_point": next_best,
        "next_point_rationale": rationale,
        "top_alternatives": candidates[1:6],
        "candidates": candidates,
        "mined_timeline": mined_timeline,
        "assays": assays_list,
    }


def record_mined_point_and_rescore(
    mine_id: str,
    cell_id: str,
    lat: float,
    lon: float,
    db: Session,
    predicted_score: float = 0.0,
    predicted_mn_pct: Optional[float] = None,
    p10: Optional[float] = None,
    p90: Optional[float] = None,
    actual_mn_pct: Optional[float] = None,
    tonnes_extracted: Optional[float] = None,
    mined_date: Optional[str] = None,
    operator: Optional[str] = None,
    notes: Optional[str] = None,
    data_source: str = "synthetic",
    model_version: Optional[str] = None,
    w_priority: float = 0.50,
    w_grade: float = 0.35,
    w_certainty: float = 0.15,
    min_spacing_m: float = 150.0,
) -> Dict[str, Any]:
    """
    Marks a candidate point as 'mined' in `mining_log`. If `actual_mn_pct` is provided,
    registers it as a new `uploaded` assay sample, automatically triggers refitting of the
    mine's Kriging/Quantile GBM model & LOOCV, and returns the newly ranked next-best point.
    """
    log_id = f"LOG-{uuid.uuid4().hex[:10].upper()}"
    entry = MiningLog(
        log_id=log_id,
        mine_id=mine_id,
        cell_id=cell_id,
        lon=float(lon),
        lat=float(lat),
        status="mined",
        predicted_score=float(predicted_score),
        predicted_mn_pct=predicted_mn_pct,
        p10=p10,
        p90=p90,
        actual_mn_pct=actual_mn_pct,
        tonnes_extracted=tonnes_extracted,
        mined_date=mined_date or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        operator=operator or "Mine Planning Team",
        notes=notes or "",
        data_source="uploaded" if actual_mn_pct is not None else data_source,
        model_version=model_version or "v1.0.0",
    )
    db.add(entry)

    if actual_mn_pct is not None:
        assay = UploadedAssay(
            id=f"MND-{uuid.uuid4().hex[:10].upper()}",
            mine_id=mine_id,
            name=f"Mined Face Sample ({cell_id})",
            sample_type="assay",
            lat=float(lat),
            lon=float(lon),
            mn_pct=float(actual_mn_pct),
            depth=12.0,
            data_source="uploaded",
            verified=True,
        )
        db.add(assay)

    db.commit()

    rescored = rank_mine_candidates(
        mine_id=mine_id,
        db=db,
        w_priority=w_priority,
        w_grade=w_grade,
        w_certainty=w_certainty,
        min_spacing_m=min_spacing_m,
    )
    rescored["recorded_log_id"] = log_id
    return rescored
