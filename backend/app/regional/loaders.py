import os
from dataclasses import dataclass
from typing import Dict, Optional, Tuple
import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
from pyproj import Transformer
from scipy.ndimage import maximum_filter, minimum_filter, sobel
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree

from backend.app.regional.config import RegionConfig


class RegionalDataMissingError(FileNotFoundError):
    """Raised when a required real-world regional dataset is not present locally."""


@dataclass
class RasterGrid:
    """In-memory representation of a geographic/projected raster or band stack."""
    bounds: Tuple[float, float, float, float]  # (minx, miny, maxx, maxy)
    crs: str
    data: np.ndarray  # shape: (bands, height, width) or (height, width)
    nodata: Optional[float] = None

    def sample_points(self, xs: np.ndarray, ys: np.ndarray, target_crs: str) -> np.ndarray:
        """
        Bilinear/nearest sampling of raster values at (xs, ys) given in target_crs.
        Returns shape (n_points,) for 2D or (bands, n_points) for 3D arrays.
        """
        arr = self.data
        is_2d = arr.ndim == 2
        if is_2d:
            arr = arr[np.newaxis, :, :]

        bands, height, width = arr.shape
        if self.crs != target_crs:
            transformer = Transformer.from_crs(target_crs, self.crs, always_xy=True)
            sx, sy = transformer.transform(xs, ys)
        else:
            sx, sy = xs, ys

        minx, miny, maxx, maxy = self.bounds
        px = (sx - minx) / (maxx - minx) * (width - 1)
        py = (maxy - sy) / (maxy - miny) * (height - 1)  # top-down image rows

        col = np.clip(np.round(px).astype(int), 0, width - 1)
        row = np.clip(np.round(py).astype(int), 0, height - 1)
        sampled = arr[:, row, col].astype(np.float64)

        if self.nodata is not None:
            sampled = np.where(sampled == self.nodata, np.nan, sampled)

        return sampled[0] if is_2d else sampled


@dataclass
class RegionalDataBundle:
    """Standardized regional dataset bundle passed into the feature pipeline."""
    region_id: str
    data_source: str  # "public_real" | "uploaded" | "synthetic"
    deposits: gpd.GeoDataFrame  # Projected CRS, columns: name, status, source, lon, lat, geometry
    lithology: gpd.GeoDataFrame  # Projected CRS, columns: unit_name, lithology_class, geometry
    lineaments: gpd.GeoDataFrame  # Projected CRS, columns: lineament_id, lineament_type, geometry
    magnetics: RasterGrid
    gravity: RasterGrid
    sentinel: RasterGrid  # 5 bands: [B2_Blue, B4_Red, B8_NIR, B11_SWIR1, B12_SWIR2]
    dem: RasterGrid


def _require_file(path: str, label: str, expected_desc: str, region_id: str) -> str:
    if not path or not os.path.exists(path):
        raise RegionalDataMissingError(
            f"Missing required real dataset '{label}' at '{path}'.\n"
            f"Expected format: {expected_desc}\n"
            f"See docs/REGIONAL.md for download instructions, or run with `--synthetic` for demo mode:\n"
            f"  python -m backend.app.regional.build --region {region_id} --synthetic"
        )
    return path


def deduplicate_deposits(
    gdf: gpd.GeoDataFrame, min_distance_km: float = 1.0
) -> gpd.GeoDataFrame:
    """
    Deduplicates deposit points within `min_distance_km` in metric CRS,
    preferring active mines over minor occurrences.
    """
    if gdf.empty:
        return gdf

    status_rank = {"active": 0, "operating": 0, "producer": 0, "past producer": 1, "occurrence": 2}
    work = gdf.copy()
    work["_rank"] = work["status"].astype(str).str.lower().map(lambda s: status_rank.get(s, 3))
    work = work.sort_values("_rank").reset_index(drop=True)

    kept_indices = []
    kept_geoms = []
    threshold_m = min_distance_km * 1000.0

    for idx, geom in enumerate(work.geometry):
        if geom is None or geom.is_empty:
            continue
        if not kept_geoms:
            kept_indices.append(idx)
            kept_geoms.append(geom)
            continue
        tree = STRtree(kept_geoms)
        nearest_idx = tree.nearest(geom)
        if geom.distance(kept_geoms[nearest_idx]) >= threshold_m:
            kept_indices.append(idx)
            kept_geoms.append(geom)

    return work.iloc[kept_indices].drop(columns=["_rank"]).reset_index(drop=True)


def load_deposits(path: str, config: RegionConfig) -> gpd.GeoDataFrame:
    """Loads USGS MRDS / IBM CSV or GSI Bhukosh GeoJSON deposits and projects + deduplicates."""
    _require_file(
        path,
        "deposits",
        "CSV/GeoJSON with columns: lat, lon, name, status (and optional source)",
        config.region_id,
    )
    ext = os.path.splitext(path)[1].lower()
    if ext in (".geojson", ".json", ".shp", ".gpkg"):
        gdf = gpd.read_file(path)
        if gdf.crs is None:
            gdf = gdf.set_crs(config.geographic_crs)
        wgs = gdf.to_crs(config.geographic_crs)
        gdf["lon"] = wgs.geometry.x
        gdf["lat"] = wgs.geometry.y
    else:
        df = pd.read_csv(path)
        cols_lower = {c.lower(): c for c in df.columns}
        lat_col = cols_lower.get("lat") or cols_lower.get("latitude")
        lon_col = cols_lower.get("lon") or cols_lower.get("longitude")
        if not lat_col or not lon_col:
            raise ValueError(f"Deposit CSV at {path} must contain 'lat' and 'lon' columns.")
        name_col = cols_lower.get("name") or cols_lower.get("site_name")
        status_col = cols_lower.get("status") or cols_lower.get("dev_stat")
        source_col = cols_lower.get("source")
        df["name"] = df[name_col].astype(str) if name_col else [f"Deposit_{i}" for i in range(len(df))]
        df["status"] = df[status_col].astype(str) if status_col else "Occurrence"
        df["source"] = df[source_col].astype(str) if source_col else "public_real"
        df["lon"] = pd.to_numeric(df[lon_col], errors="coerce")
        df["lat"] = pd.to_numeric(df[lat_col], errors="coerce")
        df = df.dropna(subset=["lon", "lat"])
        gdf = gpd.GeoDataFrame(
            df[["name", "status", "source", "lon", "lat"]],
            geometry=gpd.points_from_xy(df["lon"], df["lat"]),
            crs=config.geographic_crs,
        )

    for col, default in [("name", "Unknown"), ("status", "Occurrence"), ("source", "public_real")]:
        if col not in gdf.columns:
            gdf[col] = default

    bbox = config.bounding_box
    gdf = gdf[
        (gdf["lon"] >= bbox.min_lon)
        & (gdf["lon"] <= bbox.max_lon)
        & (gdf["lat"] >= bbox.min_lat)
        & (gdf["lat"] <= bbox.max_lat)
    ].copy()

    projected = gdf.to_crs(config.projected_crs)
    return deduplicate_deposits(projected, min_distance_km=config.deduplicate_deposits_km)


def load_lithology(path: str, config: RegionConfig) -> gpd.GeoDataFrame:
    """Loads regional geological group polygons (GeoJSON/shapefile) in projected CRS."""
    _require_file(
        path,
        "lithology",
        "GeoJSON/Shapefile polygons with unit_name (e.g. Sausar Group, Iron Ore Group, Gangpur Group) and lithology_class",
        config.region_id,
    )
    gdf = gpd.read_file(path)
    if gdf.crs is None:
        gdf = gdf.set_crs(config.geographic_crs)
    if "unit_name" not in gdf.columns:
        for alt in ("GROUP_NAME", "STRAT_UNIT", "LITH_UNIT", "name"):
            if alt in gdf.columns:
                gdf["unit_name"] = gdf[alt].astype(str)
                break
        else:
            gdf["unit_name"] = "Undifferentiated"
    if "lithology_class" not in gdf.columns:
        gdf["lithology_class"] = "Undifferentiated"
    return gdf.to_crs(config.projected_crs)


def derive_lineaments_from_dem(dem: RasterGrid, min_length_m: float = 4000.0) -> gpd.GeoDataFrame:
    """Optional fallback: derives candidate topographic lineaments from high gradient ridges/valleys."""
    arr = dem.data[0] if dem.data.ndim == 3 else dem.data
    gx = sobel(arr.astype(np.float64), axis=1)
    gy = sobel(arr.astype(np.float64), axis=0)
    grad = np.hypot(gx, gy)
    thresh = np.nanpercentile(grad, 94)
    minx, miny, maxx, maxy = dem.bounds
    h, w = arr.shape
    dx = (maxx - minx) / max(w - 1, 1)
    dy = (maxy - miny) / max(h - 1, 1)

    lines = []
    # Scan horizontal ridge segments in high-gradient bands
    step = max(1, h // 40)
    for r in range(0, h, step):
        active = np.where(grad[r] >= thresh)[0]
        if len(active) < 2:
            continue
        start_c, prev_c = active[0], active[0]
        for c in active[1:]:
            if c - prev_c > 2:
                x1, x2 = minx + start_c * dx, minx + prev_c * dx
                y = maxy - r * dy
                if abs(x2 - x1) >= min_length_m:
                    lines.append(LineString([(x1, y), (x2, y)]))
                start_c = c
            prev_c = c
    return gpd.GeoDataFrame(
        {"lineament_id": [f"DEM_LIN_{i}" for i in range(len(lines))], "lineament_type": "dem_derived"},
        geometry=lines,
        crs=dem.crs,
    )


def load_lineaments(path: str, config: RegionConfig, dem: Optional[RasterGrid] = None) -> gpd.GeoDataFrame:
    """Loads mapped structural faults/lineaments, or optionally derives them from DEM."""
    if path and os.path.exists(path):
        gdf = gpd.read_file(path)
        if gdf.crs is None:
            gdf = gdf.set_crs(config.geographic_crs)
        if "lineament_id" not in gdf.columns:
            gdf["lineament_id"] = [f"LIN_{i}" for i in range(len(gdf))]
        if "lineament_type" not in gdf.columns:
            gdf["lineament_type"] = "fault_shear"
        return gdf.to_crs(config.projected_crs)

    if dem is not None:
        return derive_lineaments_from_dem(dem).to_crs(config.projected_crs)

    _require_file(
        path,
        "lineaments",
        "GeoJSON/Shapefile LineString layer of regional faults and shear zones",
        config.region_id,
    )
    raise AssertionError("unreachable")


def load_raster(path: str, label: str, expected_desc: str, config: RegionConfig) -> RasterGrid:
    """Loads a single- or multi-band GeoTIFF raster into RasterGrid."""
    _require_file(path, label, expected_desc, config.region_id)
    with rasterio.open(path) as src:
        arr = src.read()
        bounds = (src.bounds.left, src.bounds.bottom, src.bounds.right, src.bounds.top)
        crs = src.crs.to_string() if src.crs else config.geographic_crs
        nodata = src.nodata
    if arr.shape[0] == 1:
        arr = arr[0]
    return RasterGrid(bounds=bounds, crs=crs, data=arr, nodata=nodata)


def load_real_bundle(config: RegionConfig, data_source: str = "public_real") -> RegionalDataBundle:
    """
    Strict real-data loader. Fails cleanly with RegionalDataMissingError if any file is absent.
    Expected Sentinel-2 input: Dry-season (Nov-Mar) 1 km GEE GeoTIFF composite with bands
    [B2, B4, B8, B11, B12]. Does NOT rely on ASTER SWIR (dead since 2008).
    """
    if data_source not in ("public_real", "uploaded"):
        raise ValueError(f"load_real_bundle requires data_source in ('public_real', 'uploaded'), got {data_source}")

    deposits = load_deposits(config.resolve_path("deposits"), config)
    lithology = load_lithology(config.resolve_path("lithology"), config)
    dem = load_raster(
        config.resolve_path("dem"),
        "dem",
        "SRTM or Copernicus DEM GeoTIFF (1 band, elevation in meters)",
        config,
    )
    lineaments = load_lineaments(config.resolve_path("lineaments"), config, dem=dem)
    magnetics = load_raster(
        config.resolve_path("magnetics"),
        "magnetics",
        "EMAG2v3 Total Magnetic Intensity (nT) GeoTIFF",
        config,
    )
    gravity = load_raster(
        config.resolve_path("gravity"),
        "gravity",
        "WGM2012 Bouguer Gravity Anomaly (mGal) GeoTIFF",
        config,
    )
    sentinel = load_raster(
        config.resolve_path("sentinel"),
        "sentinel",
        "Google Earth Engine dry-season (Nov-Mar) Sentinel-2 1km composite GeoTIFF with 5 bands: [B2, B4, B8, B11, B12]",
        config,
    )
    if sentinel.data.ndim != 3 or sentinel.data.shape[0] < 5:
        raise ValueError(
            f"Sentinel-2 GeoTIFF at {config.resolve_path('sentinel')} must have >= 5 bands [B2, B4, B8, B11, B12]."
        )

    return RegionalDataBundle(
        region_id=config.region_id,
        data_source=data_source,
        deposits=deposits,
        lithology=lithology,
        lineaments=lineaments,
        magnetics=magnetics,
        gravity=gravity,
        sentinel=sentinel,
        dem=dem,
    )


def compute_terrain_derivatives(dem: RasterGrid, target_crs: str, xs: np.ndarray, ys: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Computes elevation, slope (degrees), and local 3x3 relief (m) at query points."""
    arr = (dem.data[0] if dem.data.ndim == 3 else dem.data).astype(np.float64)
    minx, miny, maxx, maxy = dem.bounds
    h, w = arr.shape

    # Approximate pixel spacing in meters for slope gradient calculation
    if "EPSG:4326" in dem.crs.upper():
        mid_lat = 0.5 * (miny + maxy)
        dx_m = (maxx - minx) / max(w - 1, 1) * 111320.0 * np.cos(np.radians(mid_lat))
        dy_m = (maxy - miny) / max(h - 1, 1) * 110540.0
    else:
        dx_m = (maxx - minx) / max(w - 1, 1)
        dy_m = (maxy - miny) / max(h - 1, 1)

    dz_dy, dz_dx = np.gradient(arr, max(dy_m, 1.0), max(dx_m, 1.0))
    slope_deg_grid = np.degrees(np.arctan(np.hypot(dz_dx, dz_dy)))
    relief_grid = maximum_filter(arr, size=3) - minimum_filter(arr, size=3)

    elev = RasterGrid(dem.bounds, dem.crs, arr, dem.nodata).sample_points(xs, ys, target_crs)
    slope = RasterGrid(dem.bounds, dem.crs, slope_deg_grid, None).sample_points(xs, ys, target_crs)
    relief = RasterGrid(dem.bounds, dem.crs, relief_grid, None).sample_points(xs, ys, target_crs)
    return elev, slope, relief
