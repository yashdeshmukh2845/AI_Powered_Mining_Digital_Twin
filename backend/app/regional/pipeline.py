import os
from typing import Dict, List, Optional, Tuple
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
from pyproj import Transformer
from scipy.ndimage import uniform_filter
from scipy.spatial import cKDTree
from shapely.ops import unary_union
from shapely.strtree import STRtree

from backend.app.core.config import settings
from backend.app.regional.config import (
    PROCESSED_DIR,
    RegionConfig,
    assign_loro_groups_vectorized,
)
from backend.app.regional.loaders import (
    RegionalDataBundle,
    compute_terrain_derivatives,
)

# Strictly curated geological, structural, geophysical, spectral, and terrain features.
# Notice:
# 1. Only group-level favourable units (Sausar Group, Iron Ore Group, Gangpur Group) are used.
# 2. dist_nearest_known_deposit_km is EXCLUDED from main model features to prevent circular memorization.
MODEL_FEATURE_COLUMNS: List[str] = [
    "is_sausar_group",
    "is_iron_ore_group",
    "is_gangpur_group",
    "dist_favourable_unit_km",
    "lith_metasediment",
    "lith_granite_gneiss",
    "lith_volcanic_mafic",
    "lith_alluvium",
    "dist_nearest_lineament_km",
    "lineament_density_km2",
    "magnetic_anomaly_nT",
    "gravity_bouguer_mgal",
    "ferric_iron_ratio",
    "ferrous_iron_ratio",
    "clay_ratio",
    "ndvi",
    "elevation_m",
    "slope_deg",
    "relief_m",
]


def _load_existing_moil_mines(config: RegionConfig) -> List[Dict]:
    """Loads India mines from india_mines.csv / DB `mines` table (falling back to settings.MINES)."""
    mines_list: List[Dict] = []
    try:
        from backend.app.regional.mines_catalog import load_india_mines
        for m in load_india_mines():
            mines_list.append({
                "mine_id": m["mine_id"],
                "name": m["name"],
                "lat": float(m["lat"]),
                "lon": float(m["lon"]),
            })
    except Exception:
        pass

    if not mines_list:
        for mid, info in settings.MINES.items():
            mines_list.append({
                "mine_id": mid,
                "name": info["name"],
                "lat": float(info["latitude"]),
                "lon": float(info["longitude"]),
            })

    if not mines_list:
        return []

    transformer = Transformer.from_crs(config.geographic_crs, config.projected_crs, always_xy=True)
    xs, ys = transformer.transform(
        [m["lon"] for m in mines_list],
        [m["lat"] for m in mines_list],
    )
    for m, x, y in zip(mines_list, xs, ys):
        m["x_proj"] = float(x)
        m["y_proj"] = float(y)
    return mines_list


def _compute_distance_to_unit_km(
    pts: np.ndarray, lithology_gdf: gpd.GeoDataFrame, unit_name: str
) -> np.ndarray:
    """Computes metric distance in km from each grid point to polygons matching `unit_name`."""
    subset = lithology_gdf[lithology_gdf["unit_name"].astype(str).str.lower() == unit_name.lower()]
    if subset.empty:
        return np.full(len(pts), 999.0, dtype=np.float64)

    geoms = [g for g in subset.geometry if g is not None and not g.is_empty]
    if not geoms:
        return np.full(len(pts), 999.0, dtype=np.float64)

    united = unary_union(geoms)
    dist_m = shapely.distance(pts, united)
    return dist_m.astype(np.float64) / 1000.0


def _compute_lineament_features(
    pts: np.ndarray,
    xs_grid: np.ndarray,
    ys_grid: np.ndarray,
    valid_mask_2d: np.ndarray,
    lineaments_gdf: gpd.GeoDataFrame,
    step_m: float,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Computes (1) distance to nearest fault/lineament in km using Shapely STRtree
    and (2) smoothed structural lineament density (km of fault per km^2) over a 5x5 km kernel.
    """
    n_pts = len(pts)
    if lineaments_gdf.empty:
        return np.full(n_pts, 999.0, dtype=np.float64), np.zeros(n_pts, dtype=np.float64)

    geoms = [g for g in lineaments_gdf.geometry if g is not None and not g.is_empty]
    if not geoms:
        return np.full(n_pts, 999.0, dtype=np.float64), np.zeros(n_pts, dtype=np.float64)

    tree = STRtree(geoms)
    nearest_idx = tree.nearest(pts)
    dist_m = shapely.distance(pts, np.asarray(geoms, dtype=object)[nearest_idx])
    dist_km = dist_m.astype(np.float64) / 1000.0

    # Density calculation: segmentize lineaments to ~500m pieces and bin lengths into the 1km grid
    seg_x: List[float] = []
    seg_y: List[float] = []
    seg_len_km: List[float] = []

    for geom in geoms:
        segmentized = shapely.segmentize(geom, max_segment_length=500.0)
        if segmentized.geom_type == "MultiLineString":
            parts = list(segmentized.geoms)
        elif segmentized.geom_type == "LineString":
            parts = [segmentized]
        else:
            continue
        for part in parts:
            coords = np.asarray(part.coords)
            if len(coords) < 2:
                continue
            mids = 0.5 * (coords[:-1] + coords[1:])
            lens = np.hypot(coords[1:, 0] - coords[:-1, 0], coords[1:, 1] - coords[:-1, 1]) / 1000.0
            seg_x.extend(mids[:, 0].tolist())
            seg_y.extend(mids[:, 1].tolist())
            seg_len_km.extend(lens.tolist())

    ny, nx = valid_mask_2d.shape
    minx_edge = xs_grid[0] - 0.5 * step_m
    maxx_edge = xs_grid[-1] + 0.5 * step_m
    miny_edge = ys_grid[0] - 0.5 * step_m
    maxy_edge = ys_grid[-1] + 0.5 * step_m

    if seg_x:
        hist, _, _ = np.histogram2d(
            seg_y,
            seg_x,
            bins=[ny, nx],
            range=[[miny_edge, maxy_edge], [minx_edge, maxx_edge]],
            weights=seg_len_km,
        )
        # 5x5 km box average -> km lineament length per km^2 neighborhood
        density_2d = uniform_filter(hist, size=5, mode="nearest")
    else:
        density_2d = np.zeros((ny, nx), dtype=np.float64)

    density_vals = density_2d[valid_mask_2d].astype(np.float64)
    return dist_km, density_vals


def _compute_lithology_class(pts: np.ndarray, lithology_gdf: gpd.GeoDataFrame) -> np.ndarray:
    """Assigns dominant lithology_class per cell centroid via vectorized STRtree spatial join."""
    n = len(pts)
    classes = np.full(n, "Undifferentiated", dtype=object)
    if lithology_gdf.empty:
        return classes

    valid_gdf = lithology_gdf[lithology_gdf.geometry.notnull()].reset_index(drop=True)
    geoms = valid_gdf.geometry.values
    tree = STRtree(geoms)
    pt_idx, poly_idx = tree.query(pts, predicate="intersects")

    # First matching polygon wins (group units appear first in bundle)
    assigned = np.zeros(n, dtype=bool)
    lith_vals = valid_gdf["lithology_class"].astype(str).values
    for p_i, g_i in zip(pt_idx, poly_idx):
        if not assigned[p_i]:
            classes[p_i] = lith_vals[g_i]
            assigned[p_i] = True
    return classes


def build_feature_table(bundle: RegionalDataBundle, config: RegionConfig) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Constructs the regular metric grid at `config.grid_resolution_km` (e.g., 1 km),
    computes all geospatial, geophysical, remote-sensing, and terrain features in the
    single regional projection (`config.projected_crs`), links existing MOIL mines, and
    attaches deduplicated deposit labels.

    Returns:
        (features_df, deposits_df)
    """
    bbox = config.bounding_box
    fwd = Transformer.from_crs(config.geographic_crs, config.projected_crs, always_xy=True)
    inv = Transformer.from_crs(config.projected_crs, config.geographic_crs, always_xy=True)

    # Sample boundary densely so projected envelope captures Albers curvature accurately
    edge_lons = np.concatenate([
        np.linspace(bbox.min_lon, bbox.max_lon, 80),
        np.full(80, bbox.max_lon),
        np.linspace(bbox.max_lon, bbox.min_lon, 80),
        np.full(80, bbox.min_lon),
    ])
    edge_lats = np.concatenate([
        np.full(80, bbox.min_lat),
        np.linspace(bbox.min_lat, bbox.max_lat, 80),
        np.full(80, bbox.max_lat),
        np.linspace(bbox.max_lat, bbox.min_lat, 80),
    ])
    ex, ey = fwd.transform(edge_lons, edge_lats)

    step_m = config.grid_resolution_km * 1000.0
    min_x = np.floor(ex.min() / step_m) * step_m + 0.5 * step_m
    max_x = np.ceil(ex.max() / step_m) * step_m - 0.5 * step_m
    min_y = np.floor(ey.min() / step_m) * step_m + 0.5 * step_m
    max_y = np.ceil(ey.max() / step_m) * step_m - 0.5 * step_m

    xs_1d = np.arange(min_x, max_x + 0.1 * step_m, step_m)
    ys_1d = np.arange(min_y, max_y + 0.1 * step_m, step_m)
    grid_x, grid_y = np.meshgrid(xs_1d, ys_1d)
    grid_row, grid_col = np.meshgrid(np.arange(len(ys_1d)), np.arange(len(xs_1d)), indexing="ij")

    lon_all, lat_all = inv.transform(grid_x.ravel(), grid_y.ravel())
    valid_mask_1d = (
        (lon_all >= bbox.min_lon)
        & (lon_all <= bbox.max_lon)
        & (lat_all >= bbox.min_lat)
        & (lat_all <= bbox.max_lat)
    )
    valid_mask_2d = valid_mask_1d.reshape(grid_x.shape)

    xs = grid_x.ravel()[valid_mask_1d]
    ys = grid_y.ravel()[valid_mask_1d]
    lons = lon_all[valid_mask_1d]
    lats = lat_all[valid_mask_1d]
    rows = grid_row.ravel()[valid_mask_1d]
    cols = grid_col.ravel()[valid_mask_1d]

    pts = shapely.points(xs, ys)

    # 1. Group-level favourable units (Sausar Group, Iron Ore Group, Gangpur Group + region-configured units)
    buf_km = config.adjacent_unit_buffer_km
    dist_sausar = _compute_distance_to_unit_km(pts, bundle.lithology, "Sausar Group")
    dist_iog = _compute_distance_to_unit_km(pts, bundle.lithology, "Iron Ore Group")
    dist_gangpur = _compute_distance_to_unit_km(pts, bundle.lithology, "Gangpur Group")

    is_sausar = (dist_sausar <= buf_km).astype(np.int32)
    is_iog = (dist_iog <= buf_km).astype(np.int32)
    is_gangpur = (dist_gangpur <= buf_km).astype(np.int32)

    fav_dists = [dist_sausar, dist_iog, dist_gangpur]
    for unit_name in config.favourable_units:
        if unit_name.lower() not in ("sausar group", "iron ore group", "gangpur group"):
            fav_dists.append(_compute_distance_to_unit_km(pts, bundle.lithology, unit_name))
    dist_favourable = np.min(np.vstack(fav_dists), axis=0)

    # Coarse host lithology class one-hot flags
    lith_cls = _compute_lithology_class(pts, bundle.lithology)
    lith_meta = np.array([1 if c == "Metasediment" else 0 for c in lith_cls], dtype=np.int32)
    lith_granite = np.array([1 if c == "Granite_Gneiss" else 0 for c in lith_cls], dtype=np.int32)
    lith_mafic = np.array([1 if c == "Volcanic_Mafic" else 0 for c in lith_cls], dtype=np.int32)
    lith_alluv = np.array([1 if c == "Alluvium_Cover" else 0 for c in lith_cls], dtype=np.int32)

    # 2. Structural lineament features
    dist_lineament, lineament_density = _compute_lineament_features(
        pts, xs_1d, ys_1d, valid_mask_2d, bundle.lineaments, step_m
    )

    # 3. Geophysics (EMAG2 magnetic & WGM2012 Bouguer gravity)
    mag_vals = bundle.magnetics.sample_points(xs, ys, config.projected_crs)
    grav_vals = bundle.gravity.sample_points(xs, ys, config.projected_crs)

    # 4. Dry-season Sentinel-2 1km GEE spectral indices [B2, B4, B8, B11, B12]
    s2 = bundle.sentinel.sample_points(xs, ys, config.projected_crs)
    b2, b4, b8, b11, b12 = s2[0], s2[1], s2[2], s2[3], s2[4]
    eps = 1e-5
    ferric_iron = b4 / np.maximum(b2, eps)
    ferrous_iron = b11 / np.maximum(b8, eps)
    clay_ratio = b11 / np.maximum(b12, eps)
    ndvi = np.clip((b8 - b4) / np.maximum(b8 + b4, eps), -1.0, 1.0)
    low_conf_cover = ndvi > config.cover_ndvi_threshold

    # 5. Terrain (SRTM / Copernicus DEM)
    elev_m, slope_deg, relief_m = compute_terrain_derivatives(
        bundle.dem, config.projected_crs, xs, ys
    )

    # 6. Contiguous LORO spatial cross-validation groups (zero gaps)
    sub_regions = assign_loro_groups_vectorized(lons, lats, config)

    # 7. Link nearby MOIL mines (within mine_link_radius_km)
    mines = _load_existing_moil_mines(config)
    nearest_mine_id = np.full(len(xs), None, dtype=object)
    nearest_mine_dist = np.full(len(xs), np.nan, dtype=np.float64)
    if mines:
        m_coords = np.array([[m["x_proj"], m["y_proj"]] for m in mines])
        cell_coords = np.column_stack([xs, ys])
        m_tree = cKDTree(m_coords)
        d_m, idx_m = m_tree.query(cell_coords, k=1)
        d_km = d_m / 1000.0
        within = d_km <= config.mine_link_radius_km
        mine_ids_arr = np.array([m["mine_id"] for m in mines], dtype=object)
        nearest_mine_id[within] = mine_ids_arr[idx_m[within]]
        nearest_mine_dist = np.round(d_km, 2)

    # 8. Snap deduplicated deposits to nearest 1km cell
    is_deposit = np.zeros(len(xs), dtype=np.int32)
    deposit_name = np.full(len(xs), None, dtype=object)

    dep_df_out = pd.DataFrame(columns=[
        "deposit_id", "name", "status", "source", "lon", "lat",
        "x_proj", "y_proj", "cell_id", "sub_region", "data_source",
    ])
    if not bundle.deposits.empty:
        dep_xy = np.column_stack([bundle.deposits.geometry.x.values, bundle.deposits.geometry.y.values])
        cell_tree = cKDTree(np.column_stack([xs, ys]))
        _, cell_idx = cell_tree.query(dep_xy, k=1)
        cell_ids_all = [f"C_{r}_{c}" for r, c in zip(rows, cols)]

        dep_lons = bundle.deposits["lon"].astype(float).values
        dep_lats = bundle.deposits["lat"].astype(float).values
        dep_sub = assign_loro_groups_vectorized(dep_lons, dep_lats, config)

        for i, c_i in enumerate(cell_idx):
            is_deposit[c_i] = 1
            deposit_name[c_i] = str(bundle.deposits.iloc[i]["name"])

        dep_df_out = pd.DataFrame({
            "deposit_id": [f"DEP_{i+1:04d}" for i in range(len(bundle.deposits))],
            "name": bundle.deposits["name"].astype(str).values,
            "status": bundle.deposits["status"].astype(str).values,
            "source": bundle.deposits["source"].astype(str).values,
            "lon": dep_lons,
            "lat": dep_lats,
            "x_proj": dep_xy[:, 0],
            "y_proj": dep_xy[:, 1],
            "cell_id": [cell_ids_all[c_i] for c_i in cell_idx],
            "sub_region": dep_sub,
            "data_source": bundle.data_source,
        })

    cell_ids = [f"C_{r}_{c}" for r, c in zip(rows, cols)]
    df = pd.DataFrame({
        "cell_id": cell_ids,
        "grid_row": rows.astype(np.int32),
        "grid_col": cols.astype(np.int32),
        "centroid_lon": np.round(lons, 5),
        "centroid_lat": np.round(lats, 5),
        "x_proj": np.round(xs, 1),
        "y_proj": np.round(ys, 1),
        "sub_region": sub_regions,
        "is_deposit": is_deposit,
        "deposit_name": deposit_name,
        "is_sausar_group": is_sausar,
        "is_iron_ore_group": is_iog,
        "is_gangpur_group": is_gangpur,
        "dist_favourable_unit_km": np.round(dist_favourable, 3),
        "lithology_class": lith_cls,
        "lith_metasediment": lith_meta,
        "lith_granite_gneiss": lith_granite,
        "lith_volcanic_mafic": lith_mafic,
        "lith_alluvium": lith_alluv,
        "dist_nearest_lineament_km": np.round(dist_lineament, 3),
        "lineament_density_km2": np.round(lineament_density, 4),
        "magnetic_anomaly_nT": np.round(np.nan_to_num(mag_vals, nan=0.0), 2),
        "gravity_bouguer_mgal": np.round(np.nan_to_num(grav_vals, nan=0.0), 2),
        "ferric_iron_ratio": np.round(np.nan_to_num(ferric_iron, nan=1.0), 4),
        "ferrous_iron_ratio": np.round(np.nan_to_num(ferrous_iron, nan=1.0), 4),
        "clay_ratio": np.round(np.nan_to_num(clay_ratio, nan=1.0), 4),
        "ndvi": np.round(np.nan_to_num(ndvi, nan=0.2), 4),
        "low_confidence_cover": low_conf_cover,
        "elevation_m": np.round(np.nan_to_num(elev_m, nan=300.0), 1),
        "slope_deg": np.round(np.nan_to_num(slope_deg, nan=2.0), 2),
        "relief_m": np.round(np.nan_to_num(relief_m, nan=10.0), 1),
        "nearest_moil_mine_id": nearest_mine_id,
        "nearest_moil_mine_dist_km": nearest_mine_dist,
        "data_source": bundle.data_source,
    })

    return df, dep_df_out


def save_feature_cache(
    features_df: pd.DataFrame, deposits_df: pd.DataFrame, config: RegionConfig
) -> Tuple[str, str]:
    """Saves engineered 1 km grid table and deduplicated deposits table to Parquet."""
    feat_path = config.parquet_path()
    dep_path = os.path.join(PROCESSED_DIR, f"deposits_{config.region_id}.parquet")
    features_df.to_parquet(feat_path, index=False, engine="pyarrow")
    deposits_df.to_parquet(dep_path, index=False, engine="pyarrow")
    return feat_path, dep_path


def load_feature_cache(config: RegionConfig) -> Tuple[pd.DataFrame, pd.DataFrame]:
    feat_path = config.parquet_path()
    dep_path = os.path.join(PROCESSED_DIR, f"deposits_{config.region_id}.parquet")
    if not os.path.exists(feat_path):
        raise FileNotFoundError(
            f"Processed regional feature cache not found at {feat_path}. "
            f"Run: python -m backend.app.regional.build --region {config.region_id} --synthetic"
        )
    features_df = pd.read_parquet(feat_path, engine="pyarrow")
    deposits_df = pd.read_parquet(dep_path, engine="pyarrow") if os.path.exists(dep_path) else pd.DataFrame()
    return features_df, deposits_df
