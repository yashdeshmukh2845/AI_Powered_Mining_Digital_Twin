import json
import os
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Response
from scipy.spatial import cKDTree

from backend.app.core.config import settings
from backend.app.regional.config import (
    PROCESSED_DIR,
    RegionConfig,
    list_available_regions,
    load_region_config,
)
from backend.app.regional.model import explain_cell_row, render_heatmap_png_bytes
from backend.app.regional.pipeline import load_feature_cache
from backend.app.regional.validation import sample_pseudo_absences

router = APIRouter(prefix="/api/regional", tags=["Regional Exploration Priority"])

REGIONAL_DISCLAIMER = (
    "Ranks areas that resemble known manganese districts. "
    "Guides where to explore next. Does not indicate ore at depth."
)

# Simple in-memory caches keyed by (region_id, file_mtime) so updated CLI builds reload cleanly
_DF_CACHE: Dict[str, Tuple[float, pd.DataFrame, pd.DataFrame, cKDTree]] = {}
_ARTIFACT_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def _get_region_data(region_id: str) -> Tuple[RegionConfig, pd.DataFrame, pd.DataFrame, cKDTree]:
    try:
        config = load_region_config(region_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

    pq_path = config.parquet_path()
    if not os.path.exists(pq_path):
        raise HTTPException(
            status_code=404,
            detail=(
                f"Region '{region_id}' has not been built yet. "
                f"Run CLI: python -m backend.app.regional.build --region {region_id} --synthetic"
            ),
        )

    mtime = os.path.getmtime(pq_path)
    cached = _DF_CACHE.get(region_id)
    if cached and cached[0] == mtime:
        return config, cached[1], cached[2], cached[3]

    features_df, deposits_df = load_feature_cache(config)
    tree = cKDTree(features_df[["centroid_lon", "centroid_lat"]].values)
    _DF_CACHE[region_id] = (mtime, features_df, deposits_df, tree)
    return config, features_df, deposits_df, tree


def _get_model_artifact(config: RegionConfig) -> Dict[str, Any]:
    art_path = config.model_artifact_path()
    if not os.path.exists(art_path):
        raise HTTPException(
            status_code=404,
            detail=f"Model artifact missing for region '{config.region_id}'. Run CLI build first.",
        )
    mtime = os.path.getmtime(art_path)
    cached = _ARTIFACT_CACHE.get(config.region_id)
    if cached and cached[0] == mtime:
        return cached[1]
    artifact = joblib.load(art_path)
    _ARTIFACT_CACHE[config.region_id] = (mtime, artifact)
    return artifact


@router.get("/regions")
def list_regions() -> List[Dict[str, Any]]:
    """Lists all configured exploration regions with data_source and model version."""
    regions_out: List[Dict[str, Any]] = []
    for rid in list_available_regions():
        config = load_region_config(rid)
        bbox = config.bounding_box
        val_path = config.validation_artifact_path()

        entry: Dict[str, Any] = {
            "region_id": rid,
            "name": config.name,
            "description": config.description,
            "projection_name": config.projection_name,
            "bbox": [bbox.min_lon, bbox.min_lat, bbox.max_lon, bbox.max_lat],
            "grid_resolution_km": config.grid_resolution_km,
            "disclaimer": REGIONAL_DISCLAIMER,
            "is_built": False,
            "data_source": None,
            "model_version": None,
            "last_trained": None,
            "total_cells": 0,
            "num_deposits": 0,
            "num_pseudo_absences_per_draw": 0,
        }

        if os.path.exists(val_path):
            with open(val_path, "r", encoding="utf-8") as f:
                val = json.load(f)
            entry.update({
                "is_built": True,
                "data_source": val.get("data_source"),
                "model_version": val.get("model_version"),
                "last_trained": val.get("trained_at"),
                "total_cells": val.get("total_grid_cells", 0),
                "num_deposits": val.get("n_positives", 0),
                "num_pseudo_absences_per_draw": val.get("n_negatives_per_draw", 0),
            })

        regions_out.append(entry)
    return regions_out


@router.get("/regions/{region_id}/heatmap.png")
def get_region_heatmap_png(
    region_id: str,
    min_score: float = Query(0.0, ge=0.0, le=1.0),
) -> Response:
    """
    Serves a fast pre-rendered/thresholded color-blind-safe Cividis PNG overlay
    covering all ~275k 1km cells across the region bounding box.
    """
    config = load_region_config(region_id)
    if min_score <= 0.0 and os.path.exists(config.heatmap_path()):
        with open(config.heatmap_path(), "rb") as f:
            png_bytes = f.read()
    else:
        _, df, _, _ = _get_region_data(region_id)
        png_bytes = render_heatmap_png_bytes(df, config, min_score=min_score)

    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=120"},
    )


@router.get("/regions/{region_id}/grid")
def get_region_grid(
    region_id: str,
    resolution_km: int = Query(10, ge=1, le=10),
    bbox: Optional[str] = Query(None, description="min_lon,min_lat,max_lon,max_lat"),
    min_score: float = Query(0.0, ge=0.0, le=1.0),
    limit: int = Query(4000, ge=100, le=12000),
) -> Dict[str, Any]:
    """
    Returns pre-aggregated grid blocks (10km or 5km) or viewport-filtered 1km cells
    as GeoJSON FeatureCollection, keeping payloads lightweight (< ~5 MB).
    """
    if resolution_km not in (1, 5, 10):
        resolution_km = 10

    config, full_df, _, _ = _get_region_data(region_id)

    if resolution_km in (5, 10) and os.path.exists(config.grid_cache_path(resolution_km)):
        work = pd.read_parquet(config.grid_cache_path(resolution_km), engine="pyarrow")
    else:
        work = full_df
        resolution_km = 1

    if bbox:
        try:
            parts = [float(x) for x in bbox.split(",")]
            if len(parts) != 4:
                raise ValueError
            min_lon, min_lat, max_lon, max_lat = parts
            work = work[
                (work["centroid_lon"] >= min_lon)
                & (work["centroid_lon"] <= max_lon)
                & (work["centroid_lat"] >= min_lat)
                & (work["centroid_lat"] <= max_lat)
            ]
        except ValueError:
            raise HTTPException(status_code=400, detail="bbox must be 'min_lon,min_lat,max_lon,max_lat'")

    if min_score > 0.0:
        work = work[work["priority_score"] >= min_score]

    truncated = False
    if len(work) > limit:
        work = work.sort_values("priority_score", ascending=False).head(limit)
        truncated = True

    half_deg_lon = (resolution_km / 104.0) * 0.5
    half_deg_lat = (resolution_km / 110.5) * 0.5

    features = []
    for _, r in work.iterrows():
        lon = float(r["centroid_lon"])
        lat = float(r["centroid_lat"])
        score = float(r["priority_score"])
        mine_id = r.get("nearest_moil_mine_id")
        if pd.isna(mine_id):
            mine_id = None

        features.append({
            "type": "Feature",
            "id": str(r["cell_id"]),
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [round(lon - half_deg_lon, 4), round(lat - half_deg_lat, 4)],
                    [round(lon + half_deg_lon, 4), round(lat - half_deg_lat, 4)],
                    [round(lon + half_deg_lon, 4), round(lat + half_deg_lat, 4)],
                    [round(lon - half_deg_lon, 4), round(lat + half_deg_lat, 4)],
                    [round(lon - half_deg_lon, 4), round(lat - half_deg_lat, 4)],
                ]],
            },
            "properties": {
                "cell_id": str(r["cell_id"]),
                "priority_score": round(score, 4),
                "priority_percentile": round(float(r["priority_percentile"]), 1),
                "low_confidence_cover": bool(r["low_confidence_cover"]),
                "ndvi": round(float(r["ndvi"]), 3),
                "sub_region": str(r["sub_region"]),
                "nearest_moil_mine_id": mine_id,
                "data_source": str(r["data_source"]),
            },
        })

    return {
        "type": "FeatureCollection",
        "properties": {
            "region_id": region_id,
            "resolution_km": resolution_km,
            "count": len(features),
            "truncated": truncated,
            "data_source": str(full_df["data_source"].iloc[0]),
            "disclaimer": REGIONAL_DISCLAIMER,
        },
        "features": features,
    }


@router.get("/regions/{region_id}/lookup")
def lookup_cell_by_coordinates(
    region_id: str,
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
) -> Dict[str, Any]:
    """
    Click-lookup endpoint: snaps clicked (lat, lon) to nearest 1 km grid cell
    and returns priority_score, percentile, surface cover warning, and live SHAP drivers.
    """
    config, df, _, tree = _get_region_data(region_id)
    bbox = config.bounding_box
    if not (bbox.min_lon <= lon <= bbox.max_lon and bbox.min_lat <= lat <= bbox.max_lat):
        raise HTTPException(
            status_code=404,
            detail=f"Point ({lat:.3f}, {lon:.3f}) is outside region '{region_id}' bounds.",
        )

    _, idx = tree.query([lon, lat], k=1)
    row = df.iloc[int(idx)]
    artifact = _get_model_artifact(config)
    explained = explain_cell_row(artifact, row)
    explained["disclaimer"] = REGIONAL_DISCLAIMER
    return explained


@router.get("/regions/{region_id}/cells/{cell_id}/explain")
def explain_cell(region_id: str, cell_id: str) -> Dict[str, Any]:
    """Returns SHAP drivers (direction & relative magnitude) and feature values for a cell_id."""
    config, df, _, _ = _get_region_data(region_id)
    matches = df[df["cell_id"] == cell_id]
    if matches.empty:
        raise HTTPException(status_code=404, detail=f"Cell '{cell_id}' not found in region '{region_id}'.")

    row = matches.iloc[0]
    artifact = _get_model_artifact(config)
    explained = explain_cell_row(artifact, row)
    explained["disclaimer"] = REGIONAL_DISCLAIMER
    return explained


@router.get("/regions/{region_id}/deposits")
def get_region_deposits(
    region_id: str,
    include_pseudo_absences: bool = Query(True),
) -> Dict[str, Any]:
    """Returns GeoJSON of deduplicated known deposits and (optionally) sampled pseudo-absences."""
    config, df, deps_df, _ = _get_region_data(region_id)
    features: List[Dict[str, Any]] = []

    if not deps_df.empty:
        for _, d in deps_df.iterrows():
            features.append({
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(float(d["lon"]), 5), round(float(d["lat"]), 5)],
                },
                "properties": {
                    "id": str(d["deposit_id"]),
                    "name": str(d["name"]),
                    "status": str(d["status"]),
                    "source": str(d["source"]),
                    "sub_region": str(d["sub_region"]),
                    "point_type": "known_deposit",
                    "data_source": str(d["data_source"]),
                },
            })

    if include_pseudo_absences:
        pos_idx = np.where(df["is_deposit"].values == 1)[0]
        if len(pos_idx) > 0:
            pa_idx = sample_pseudo_absences(
                df=df,
                pos_indices=pos_idx,
                exclusion_radius_km=config.pseudo_absence.exclusion_radius_km,
                n_negatives=min(200, len(pos_idx) * 2),
                seed=config.pseudo_absence.random_seed,
            )
            for idx in pa_idx:
                r = df.iloc[int(idx)]
                features.append({
                    "type": "Feature",
                    "geometry": {
                        "type": "Point",
                        "coordinates": [float(r["centroid_lon"]), float(r["centroid_lat"])],
                    },
                    "properties": {
                        "id": f"PA_{r['cell_id']}",
                        "name": f"Pseudo-Absence (> {config.pseudo_absence.exclusion_radius_km:.0f} km from deposits)",
                        "status": "pseudo_absence",
                        "sub_region": str(r["sub_region"]),
                        "point_type": "pseudo_absence",
                        "data_source": str(r["data_source"]),
                    },
                })

    return {
        "type": "FeatureCollection",
        "properties": {
            "region_id": region_id,
            "data_source": str(df["data_source"].iloc[0]),
            "exclusion_radius_km": config.pseudo_absence.exclusion_radius_km,
        },
        "features": features,
    }


@router.get("/regions/{region_id}/lineaments")
def get_region_lineaments(region_id: str) -> Dict[str, Any]:
    """Returns structural fault/lineament GeoJSON lines in WGS84 for map overlay."""
    config = load_region_config(region_id)
    cached_lin = os.path.join(PROCESSED_DIR, f"lineaments_{region_id}.geojson")
    if os.path.exists(cached_lin):
        with open(cached_lin, "r", encoding="utf-8") as f:
            return json.load(f)

    # Fallback: extract directly from configured file or synthetic bundle
    raw_lin = config.resolve_path("lineaments")
    if os.path.exists(raw_lin):
        import geopandas as gpd
        gdf = gpd.read_file(raw_lin)
        if gdf.crs is None:
            gdf = gdf.set_crs(config.geographic_crs)
        return json.loads(gdf.to_crs(config.geographic_crs).to_json())

    from backend.app.regional.synthetic import generate_synthetic_bundle
    bundle = generate_synthetic_bundle(config)
    wgs = bundle.lineaments.to_crs(config.geographic_crs)
    geojson_obj = json.loads(wgs.to_json())
    os.makedirs(PROCESSED_DIR, exist_ok=True)
    with open(cached_lin, "w", encoding="utf-8") as f:
        json.dump(geojson_obj, f)
    return geojson_obj


@router.get("/regions/{region_id}/validation")
def get_region_validation(region_id: str) -> Dict[str, Any]:
    """
    Returns spatial CV metrics (LORO + Block CV), prediction-area curves, ROC curves,
    SHAP feature importance, and distance-only baseline comparison strictly from saved JSON.
    """
    try:
        config = load_region_config(region_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

    val_path = config.validation_artifact_path()
    if not os.path.exists(val_path):
        raise HTTPException(
            status_code=404,
            detail=f"Validation report missing at {val_path}. Run CLI build first.",
        )

    with open(val_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["disclaimer"] = REGIONAL_DISCLAIMER
    return data


@router.get("/moil-mines")
def get_moil_mines() -> List[Dict[str, Any]]:
    """Returns existing MOIL mines so the UI can render mine markers and deep-link to Mine View."""
    out = []
    for mid, m in settings.MINES.items():
        out.append({
            "mine_id": mid,
            "name": m["name"],
            "code": m["code"],
            "district": m.get("district", ""),
            "state": m.get("state", ""),
            "latitude": float(m["latitude"]),
            "longitude": float(m["longitude"]),
        })
    return out
