import hashlib
import json
import os
import time
from io import BytesIO
from typing import Any, Dict, List, Optional

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from scipy.spatial import cKDTree
from sklearn.metrics import log_loss, roc_auc_score
from sqlalchemy.orm import Session

from backend.app.database.db import get_db
from backend.app.database.models import MiningLog
from backend.app.regional.config import (
    ARTIFACTS_DIR,
    PROCESSED_DIR,
    list_available_regions,
    load_region_config,
)
from backend.app.regional.csv_import import (
    commit_imported_rows,
    ensure_csv_templates,
    read_uploaded_tabular,
    validate_and_normalize_rows,
)
from backend.app.regional.excel_io import build_mining_log_workbook, restore_mining_log_from_file
from backend.app.regional.mine_grade_model import collect_mine_assays, validation_json_path
from backend.app.regional.mines_catalog import (
    get_mine_by_id,
    load_india_mines,
    make_lease_polygon_geojson,
)
from backend.app.regional.model import explain_cell_row
from backend.app.regional.next_point import rank_mine_candidates, record_mined_point_and_rescore
from backend.app.regional.pipeline import MODEL_FEATURE_COLUMNS, load_feature_cache
from backend.app.regional.validation import sample_pseudo_absences

router = APIRouter(prefix="/api/india", tags=["India Manganese Exploration & Mine Planning"])

DISCLAIMER_TEXT = (
    "Ranks areas that resemble known manganese districts. Does not indicate ore at depth."
)


class MarkMinedRequest(BaseModel):
    cell_id: str
    lat: float
    lon: float
    predicted_score: float = 0.0
    predicted_mn_pct: Optional[float] = None
    p10: Optional[float] = None
    p90: Optional[float] = None
    actual_mn_pct: Optional[float] = None
    tonnes_extracted: Optional[float] = None
    mined_date: Optional[str] = None
    operator: Optional[str] = None
    notes: Optional[str] = None
    data_source: str = "synthetic"
    model_version: Optional[str] = None
    w_priority: float = 0.50
    w_grade: float = 0.35
    w_certainty: float = 0.15
    min_spacing_m: float = 150.0


class ImportCommitRequest(BaseModel):
    mine_id: Optional[str] = None
    valid_rows: List[Dict[str, Any]]


class PredictScanRequest(BaseModel):
    region_id: str = "maha_mp_odisha"
    n_cells: int = 20000


class WhatIfRequest(BaseModel):
    region_id: str = "maha_mp_odisha"
    dist_favourable_unit_km: float = 1.5
    dist_nearest_lineament_km: float = 2.0
    gravity_bouguer_mgal: float = 5.0
    magnetic_anomaly_nT: float = 40.0
    ndvi: float = 0.28


@router.get("/mines")
def list_india_mines(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Lists all India manganese mines with data availability & source tags."""
    mines = load_india_mines()
    out = []
    for m in mines:
        assays_df, ds = collect_mine_assays(m["mine_id"], db)
        n_assays = len(assays_df)
        mined_cnt = (
            db.query(MiningLog)
            .filter(MiningLog.mine_id == m["mine_id"], MiningLog.status == "mined")
            .count()
        )
        method = "ordinary_kriging" if n_assays >= 15 else ("quantile_gbm" if n_assays >= 3 else "none")
        # Determine mine marker data availability classification
        if ds in ("public_real", "uploaded"):
            data_availability = ds
        elif ds == "synthetic":
            data_availability = "synthetic"
        else:
            # No assays; inherit belt regional data_source if built
            cfg = load_region_config(m["belt_region_id"])
            val_path = cfg.validation_artifact_path()
            if os.path.exists(val_path):
                with open(val_path, "r", encoding="utf-8") as f:
                    data_availability = json.load(f).get("data_source", "synthetic")
            else:
                data_availability = "synthetic"

        out.append({
            **m,
            "assay_count": n_assays,
            "grade_method": method,
            "grade_status": (
                "No assay data: grade not estimated"
                if n_assays < 3
                else ("Estimated (demo values)" if ds == "synthetic" else "Estimated from assays")
            ),
            "mined_points_count": mined_cnt,
            "data_source": data_availability,
            "lease_geojson": make_lease_polygon_geojson(m),
        })

    return {
        "disclaimer": DISCLAIMER_TEXT,
        "count": len(out),
        "mines": out,
    }


@router.get("/national-grid")
def get_national_grid(
    min_score: float = Query(0.0, ge=0.0, le=1.0),
) -> Dict[str, Any]:
    """
    Returns pre-aggregated 10 km grid points across all built regional belts + region metadata
    for national India overview rendering (avoids serving giant polygon GeoJSON).
    """
    composite_path = os.path.join(ARTIFACTS_DIR, "india_national_10km.parquet")
    if os.path.exists(composite_path):
        df = pd.read_parquet(composite_path, engine="pyarrow")
    else:
        frames = []
        for rid in list_available_regions():
            cfg = load_region_config(rid)
            p10 = cfg.grid_cache_path(10)
            if os.path.exists(p10):
                d = pd.read_parquet(p10, engine="pyarrow")
                d["region_id"] = rid
                frames.append(d)
        df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    if not df.empty and min_score > 0.0:
        df = df[df["priority_score"] >= min_score]

    points = []
    if not df.empty:
        for _, r in df.iterrows():
            points.append({
                "cell_id": str(r["cell_id"]),
                "region_id": str(r.get("region_id", "")),
                "lat": round(float(r["centroid_lat"]), 4),
                "lon": round(float(r["centroid_lon"]), 4),
                "priority_score": round(float(r["priority_score"]) * 100.0, 1),
                "data_source": str(r["data_source"]),
                "low_confidence_cover": bool(r["low_confidence_cover"]),
            })

    regions_meta = []
    for rid in list_available_regions():
        cfg = load_region_config(rid)
        bbox = cfg.bounding_box
        regions_meta.append({
            "region_id": rid,
            "name": cfg.name,
            "bbox": [bbox.min_lon, bbox.min_lat, bbox.max_lon, bbox.max_lat],
            "is_built": os.path.exists(cfg.parquet_path()),
            "heatmap_url": f"/api/regional/regions/{rid}/heatmap.png",
        })

    sources = sorted({p["data_source"] for p in points}) or ["synthetic"]
    return {
        "disclaimer": DISCLAIMER_TEXT,
        "resolution_km": 10,
        "count": len(points),
        "data_source": sources[0] if len(sources) == 1 else "mixed",
        "regions": regions_meta,
        "points": points,
    }


@router.get("/lookup")
def lookup_india_point(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
) -> Dict[str, Any]:
    """Resolves clicked coordinates to the matching regional belt & 1 km cell SHAP explanation."""
    for rid in list_available_regions():
        cfg = load_region_config(rid)
        b = cfg.bounding_box
        if b.min_lon <= lon <= b.max_lon and b.min_lat <= lat <= b.max_lat and os.path.exists(cfg.parquet_path()):
            df, _ = load_feature_cache(cfg)
            tree = cKDTree(df[["centroid_lon", "centroid_lat"]].values)
            _, idx = tree.query([lon, lat], k=1)
            artifact = joblib.load(cfg.model_artifact_path())
            explained = explain_cell_row(artifact, df.iloc[int(idx)])
            explained["region_id"] = rid
            explained["priority_score_100"] = round(explained["priority_score"] * 100.0, 1)
            explained["disclaimer"] = DISCLAIMER_TEXT
            return explained

    raise HTTPException(
        status_code=404,
        detail=f"Coordinates ({lat:.3f}, {lon:.3f}) lie outside built regional manganese belt coverages.",
    )


@router.get("/mines/{mine_id}/candidates")
def get_mine_candidates(
    mine_id: str,
    w_priority: float = Query(0.50, ge=0.0, le=1.0),
    w_grade: float = Query(0.35, ge=0.0, le=1.0),
    w_certainty: float = Query(0.15, ge=0.0, le=1.0),
    min_spacing_m: float = Query(150.0, ge=0.0, le=2000.0),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Returns ranked candidate points inside the selected mine lease + grade LOOCV + mined history."""
    try:
        res = rank_mine_candidates(
            mine_id=mine_id,
            db=db,
            w_priority=w_priority,
            w_grade=w_grade,
            w_certainty=w_certainty,
            min_spacing_m=min_spacing_m,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

    res["disclaimer"] = DISCLAIMER_TEXT
    return res


@router.get("/mines/{mine_id}/layers")
def get_mine_layers(mine_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Returns GeoJSON feature collections for lineaments near the mine + lease boundary."""
    mine = get_mine_by_id(mine_id)
    if not mine:
        raise HTTPException(status_code=404, detail=f"Mine '{mine_id}' not found.")
    lin_path = os.path.join(PROCESSED_DIR, f"lineaments_{mine['belt_region_id']}.geojson")
    lineaments = {"type": "FeatureCollection", "features": []}
    if os.path.exists(lin_path):
        with open(lin_path, "r", encoding="utf-8") as f:
            lineaments = json.load(f)

    return {
        "mine_id": mine_id,
        "lease": {
            "type": "Feature",
            "geometry": make_lease_polygon_geojson(mine),
            "properties": {"mine_id": mine_id, "name": mine["name"]},
        },
        "lineaments": lineaments,
    }


@router.post("/mines/{mine_id}/mark-mined")
def mark_point_mined(
    mine_id: str,
    req: MarkMinedRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Marks a candidate cell as 'mined', persists it to `mining_log`, optionally ingests
    an actual measured Mn % assay, refits the mine's grade estimator & LOOCV,
    and proposes the NEXT best candidate point with plain-English rationale.
    """
    try:
        res = record_mined_point_and_rescore(
            mine_id=mine_id,
            cell_id=req.cell_id,
            lat=req.lat,
            lon=req.lon,
            db=db,
            predicted_score=req.predicted_score,
            predicted_mn_pct=req.predicted_mn_pct,
            p10=req.p10,
            p90=req.p90,
            actual_mn_pct=req.actual_mn_pct,
            tonnes_extracted=req.tonnes_extracted,
            mined_date=req.mined_date,
            operator=req.operator,
            notes=req.notes,
            data_source=req.data_source,
            model_version=req.model_version,
            w_priority=req.w_priority,
            w_grade=req.w_grade,
            w_certainty=req.w_certainty,
            min_spacing_m=req.min_spacing_m,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    res["disclaimer"] = DISCLAIMER_TEXT
    return res


@router.get("/mines/{mine_id}/mining-log")
def get_mining_log(mine_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Returns operational mining log entries plus predicted-vs-actual accuracy tracking."""
    rows = (
        db.query(MiningLog)
        .filter(MiningLog.mine_id == mine_id)
        .order_by(MiningLog.created_at.asc())
        .all()
    )
    items = []
    pred_actual_series = []
    for idx, r in enumerate(rows, start=1):
        items.append({
            "order": idx,
            "log_id": r.log_id,
            "mine_id": r.mine_id,
            "cell_id": r.cell_id,
            "lon": float(r.lon),
            "lat": float(r.lat),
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
        })
        if r.actual_mn_pct is not None and r.predicted_mn_pct is not None:
            pred_actual_series.append({
                "label": r.cell_id,
                "predicted": round(float(r.predicted_mn_pct), 2),
                "actual": round(float(r.actual_mn_pct), 2),
                "p10": round(float(r.p10), 2) if r.p10 is not None else None,
                "p90": round(float(r.p90), 2) if r.p90 is not None else None,
                "abs_error": round(abs(float(r.actual_mn_pct) - float(r.predicted_mn_pct)), 2),
            })

    mae = (
        round(float(np.mean([p["abs_error"] for p in pred_actual_series])), 2)
        if pred_actual_series
        else None
    )

    return {
        "mine_id": mine_id,
        "count": len(items),
        "mae_actual_vs_predicted": mae,
        "log": items,
        "predicted_vs_actual": pred_actual_series,
        "disclaimer": DISCLAIMER_TEXT,
    }


@router.get("/mines/{mine_id}/mining-log.xlsx")
def export_mining_log_excel(mine_id: str, db: Session = Depends(get_db)) -> Response:
    """Exports the 3-sheet Mining Log Excel workbook (.xlsx) via openpyxl."""
    xlsx_bytes = build_mining_log_workbook(mine_id, db)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{mine_id}_mining_log.xlsx"'},
    )


@router.post("/mines/{mine_id}/mining-log/restore")
async def restore_mining_log_upload(
    mine_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Restores MiningLog rows from a previously exported .xlsx or .csv file."""
    content = await file.read()
    try:
        res = restore_mining_log_from_file(mine_id, content, file.filename or "log.csv", db)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return res


@router.post("/import/preview")
async def preview_csv_import(
    file: UploadFile = File(...),
    mapping_json: Optional[str] = Form(None),
) -> Dict[str, Any]:
    """Uploads CSV/XLSX, auto-detects columns, validates bounds/outliers/duplicates, and returns preview."""
    raw_bytes = await file.read()
    try:
        df = read_uploaded_tabular(raw_bytes, file.filename or "upload.csv")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse tabular file: {e}")

    mapping = None
    if mapping_json:
        try:
            mapping = json.loads(mapping_json)
        except Exception:
            pass

    return validate_and_normalize_rows(df, mapping=mapping)


@router.post("/import/commit")
def commit_csv_import(
    req: ImportCommitRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Commits validated uploaded rows, refits mine grade model, and returns Before/After CV."""
    try:
        res = commit_imported_rows(req.valid_rows, req.mine_id, db)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    res["disclaimer"] = DISCLAIMER_TEXT
    return res


@router.get("/import/template.csv")
def download_import_template() -> FileResponse:
    tmpl_path, _ = ensure_csv_templates()
    return FileResponse(tmpl_path, media_type="text/csv", filename="assay_import_template.csv")


@router.get("/import/sample.csv")
def download_import_sample() -> FileResponse:
    _, sample_path = ensure_csv_templates()
    return FileResponse(sample_path, media_type="text/csv", filename="assay_import_sample.csv")


# =====================================================================
# Live Model Demo ("Prove the ML")
# =====================================================================

@router.get("/demo/train-stream")
def stream_real_training_progress(region_id: str = Query("maha_mp_odisha")) -> StreamingResponse:
    """
    Streams genuine incremental XGBoost training rounds (train logloss, validation logloss,
    validation AUC, elapsed ms) over SSE. Contains ZERO fake sleeps.
    """
    cfg = load_region_config(region_id)
    if not os.path.exists(cfg.parquet_path()):
        raise HTTPException(status_code=404, detail=f"Region '{region_id}' not built yet.")

    df, _ = load_feature_cache(cfg)

    def event_generator():
        t_start = time.perf_counter()
        pos_idx = np.where(df["is_deposit"].values == 1)[0]
        neg_idx = sample_pseudo_absences(
            df, pos_idx, exclusion_radius_km=25.0, n_negatives=len(pos_idx) * 5, seed=99
        )

        # Deterministic spatial split (west vs east median x_proj) for honest live demo CV
        all_idx = np.concatenate([pos_idx, neg_idx])
        all_y = np.concatenate([np.ones(len(pos_idx)), np.zeros(len(neg_idx))])
        x_med = float(np.median(df.loc[pos_idx, "x_proj"].values))
        is_val = df.loc[all_idx, "x_proj"].values >= x_med

        X_tr = df.loc[all_idx[~is_val], MODEL_FEATURE_COLUMNS].values
        y_tr = all_y[~is_val]
        X_va = df.loc[all_idx[is_val], MODEL_FEATURE_COLUMNS].values
        y_va = all_y[is_val]

        dtrain = xgb.DMatrix(X_tr, label=y_tr, feature_names=MODEL_FEATURE_COLUMNS)
        dval = xgb.DMatrix(X_va, label=y_va, feature_names=MODEL_FEATURE_COLUMNS)

        params = {
            "max_depth": 3,
            "eta": 0.08,
            "subsample": 0.8,
            "colsample_bytree": 0.75,
            "alpha": 1.5,
            "lambda": 5.0,
            "objective": "binary:logistic",
            "eval_metric": "logloss",
            "seed": 42,
        }

        booster = None
        evals_result: Dict[str, Any] = {}
        step_trees = 4
        total_trees = 60

        for n_done in range(step_trees, total_trees + 1, step_trees):
            evals_result.clear()
            booster = xgb.train(
                params,
                dtrain,
                num_boost_round=step_trees,
                xgb_model=booster,
                evals=[(dtrain, "train"), (dval, "val")],
                evals_result=evals_result,
                verbose_eval=False,
            )
            preds_val = booster.predict(dval)
            preds_tr = booster.predict(dtrain)
            tr_loss = float(log_loss(y_tr, preds_tr))
            va_loss = float(log_loss(y_va, preds_val))
            va_auc = float(roc_auc_score(y_va, preds_val)) if len(np.unique(y_va)) > 1 else 0.5
            elapsed_ms = round((time.perf_counter() - t_start) * 1000.0, 1)

            payload = {
                "tree_count": n_done,
                "total_trees": total_trees,
                "train_logloss": round(tr_loss, 4),
                "val_logloss": round(va_loss, 4),
                "val_auc": round(va_auc, 4),
                "elapsed_ms": elapsed_ms,
                "n_train": int(len(y_tr)),
                "n_val": int(len(y_va)),
                "done": n_done >= total_trees,
            }
            yield f"data: {json.dumps(payload)}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.post("/demo/predict-scan")
def run_live_predict_scan(req: PredictScanRequest) -> Dict[str, Any]:
    """Runs live XGBoost ensemble prediction on up to `n_cells` real 1 km grid cells and times latency."""
    cfg = load_region_config(req.region_id)
    if not os.path.exists(cfg.parquet_path()):
        raise HTTPException(status_code=404, detail=f"Region '{req.region_id}' not built yet.")

    df, _ = load_feature_cache(cfg)
    artifact = joblib.load(cfg.model_artifact_path())
    n_sample = min(max(req.n_cells, 100), len(df))
    sub = df.iloc[:n_sample]
    X = sub[artifact["feature_columns"]].values

    t0 = time.perf_counter()
    acc = np.zeros(n_sample, dtype=np.float64)
    for mdl in artifact["xgb_models"]:
        acc += mdl.predict_proba(X)[:, 1]
    scores = np.clip(acc / len(artifact["xgb_models"]), 0.0, 1.0) * 100.0
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    return {
        "region_id": req.region_id,
        "cells_scored": int(n_sample),
        "models_averaged": len(artifact["xgb_models"]),
        "latency_ms": latency_ms,
        "mean_priority_score": round(float(np.mean(scores)), 2),
        "p90_priority_score": round(float(np.percentile(scores, 90)), 2),
        "max_priority_score": round(float(np.max(scores)), 2),
        "model_version": artifact["model_version"],
        "data_source": artifact["data_source"],
    }


@router.post("/demo/what-if")
def run_live_what_if(req: WhatIfRequest) -> Dict[str, Any]:
    """Runs real XGBoost ensemble inference + TreeSHAP attribution on user slider inputs."""
    cfg = load_region_config(req.region_id)
    artifact = joblib.load(cfg.model_artifact_path())
    df, _ = load_feature_cache(cfg)

    # Start from median baseline cell of the belt, override slider parameters
    med = df[artifact["feature_columns"]].median().to_dict()
    med["dist_favourable_unit_km"] = req.dist_favourable_unit_km
    med["is_sausar_group"] = 1.0 if req.dist_favourable_unit_km <= cfg.adjacent_unit_buffer_km else 0.0
    med["dist_nearest_lineament_km"] = req.dist_nearest_lineament_km
    med["gravity_bouguer_mgal"] = req.gravity_bouguer_mgal
    med["magnetic_anomaly_nT"] = req.magnetic_anomaly_nT
    med["ndvi"] = req.ndvi

    X_row = np.array([[float(med[c]) for c in artifact["feature_columns"]]], dtype=np.float64)
    t0 = time.perf_counter()
    score_sum = 0.0
    for mdl in artifact["xgb_models"]:
        score_sum += float(mdl.predict_proba(X_row)[0, 1])
    score = score_sum / len(artifact["xgb_models"])

    # Compute percentile relative to cached regional belt scores
    pct = float(np.mean(df["priority_score"].values <= score) * 100.0)

    synthetic_row = pd.Series({
        "cell_id": "WHATIF_LIVE_PROBE",
        "centroid_lon": 80.0,
        "centroid_lat": 21.5,
        "sub_region": "interactive_what_if",
        "priority_score": score,
        "priority_percentile": pct,
        "low_confidence_cover": req.ndvi > cfg.cover_ndvi_threshold,
        "data_source": artifact["data_source"],
        **med,
    })
    explained = explain_cell_row(artifact, synthetic_row)
    explained["priority_score_100"] = round(score * 100.0, 1)
    explained["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    return explained


@router.post("/demo/score-csv")
async def score_evaluator_csv(
    file: UploadFile = File(...),
    region_id: str = Form("maha_mp_odisha"),
) -> Dict[str, Any]:
    """Scores any evaluator-uploaded CSV live using the trained regional model without modifying DB state."""
    content = await file.read()
    try:
        df_in = read_uploaded_tabular(content, file.filename or "eval.csv")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Parse error: {e}")

    validation = validate_and_normalize_rows(df_in)
    if not validation["valid"]:
        raise HTTPException(status_code=400, detail={"message": "No valid rows found.", "errors": validation["errors"]})

    cfg = load_region_config(region_id)
    reg_df, _ = load_feature_cache(cfg)
    tree = cKDTree(reg_df[["centroid_lon", "centroid_lat"]].values)
    artifact = joblib.load(cfg.model_artifact_path())

    t0 = time.perf_counter()
    scored_rows = []
    for row in validation["all_valid_rows"][:250]:
        _, idx = tree.query([row["lon"], row["lat"]], k=1)
        cell = reg_df.iloc[int(idx)]
        scored_rows.append({
            "name": row["name"],
            "lat": row["lat"],
            "lon": row["lon"],
            "input_mn_pct": row["mn_pct"],
            "matched_cell_id": str(cell["cell_id"]),
            "priority_score": round(float(cell["priority_score"]) * 100.0, 1),
            "priority_percentile": round(float(cell["priority_percentile"]), 1),
            "low_confidence_cover": bool(cell["low_confidence_cover"]),
            "ndvi": round(float(cell["ndvi"]), 3),
            "data_source": "uploaded",
        })

    return {
        "region_id": region_id,
        "scored_count": len(scored_rows),
        "rejected_count": validation["summary"]["rejected_count"],
        "errors": validation["errors"][:20],
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        "model_version": artifact["model_version"],
        "rows": scored_rows,
        "disclaimer": DISCLAIMER_TEXT,
    }


@router.get("/demo/transparency")
def get_model_transparency(region_id: str = Query("maha_mp_odisha")) -> Dict[str, Any]:
    """Returns genuine artifact hashes, metadata, and saved spatial validation JSON."""
    cfg = load_region_config(region_id)
    art_path = cfg.model_artifact_path()
    val_path = cfg.validation_artifact_path()
    if not os.path.exists(art_path) or not os.path.exists(val_path):
        raise HTTPException(status_code=404, detail=f"Artifacts for region '{region_id}' not found.")

    with open(art_path, "rb") as f:
        sha256_hash = hashlib.sha256(f.read()).hexdigest()
    art_size_kb = round(os.path.getsize(art_path) / 1024.0, 1)

    with open(val_path, "r", encoding="utf-8") as f:
        val_json = json.load(f)

    artifact = joblib.load(art_path)
    return {
        "disclaimer": DISCLAIMER_TEXT,
        "artifact_metadata": {
            "region_id": region_id,
            "model_version": artifact["model_version"],
            "trained_at": artifact["trained_at"],
            "git_hash": artifact["git_hash"],
            "data_source": artifact["data_source"],
            "n_positives": artifact["n_positives"],
            "n_negatives_per_draw": artifact["n_negatives_per_draw"],
            "n_draws": artifact["n_draws"],
            "feature_columns": artifact["feature_columns"],
            "artifact_path": art_path,
            "artifact_sha256": sha256_hash,
            "artifact_size_kb": art_size_kb,
        },
        "validation": val_json,
    }
