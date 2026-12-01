import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import numpy as np

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
REGIONAL_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIGS_DIR = os.path.join(REGIONAL_DIR, "configs")
ARTIFACTS_DIR = os.path.join(REGIONAL_DIR, "artifacts")
PROCESSED_DIR = os.path.join(BASE_DIR, "data", "regional", "processed")
RAW_DIR = os.path.join(BASE_DIR, "data", "regional", "raw")


@dataclass
class BoundingBox:
    min_lon: float
    max_lon: float
    min_lat: float
    max_lat: float

    def as_tuple(self) -> Tuple[float, float, float, float]:
        return (self.min_lon, self.min_lat, self.max_lon, self.max_lat)


@dataclass
class PseudoAbsenceConfig:
    exclusion_radius_km: float = 25.0
    n_draws: int = 5
    negatives_per_positive: int = 5
    random_seed: int = 42


@dataclass
class LoroGroupRule:
    group_name: str
    label: str
    belt_relationship: str
    lon_min: Optional[float] = None
    lon_max: Optional[float] = None
    lat_min: Optional[float] = None
    lat_max: Optional[float] = None


@dataclass
class SpatialCVConfig:
    buffer_km: float = 50.0
    block_size_km: float = 50.0
    n_block_folds: int = 5
    loro_note: str = ""
    loro_groups: List[LoroGroupRule] = field(default_factory=list)


@dataclass
class RegionConfig:
    region_id: str
    name: str
    description: str
    bounding_box: BoundingBox
    geographic_crs: str
    projected_crs: str
    projection_name: str
    grid_resolution_km: float
    adjacent_unit_buffer_km: float
    mine_link_radius_km: float
    cover_ndvi_threshold: float
    deduplicate_deposits_km: float
    pseudo_absence: PseudoAbsenceConfig
    spatial_cv: SpatialCVConfig
    favourable_units: List[str]
    data_paths: Dict[str, str]
    dataset_links: Dict[str, str] = field(default_factory=dict)

    def resolve_path(self, key: str) -> str:
        rel_path = self.data_paths.get(key, "")
        if os.path.isabs(rel_path):
            return rel_path
        return os.path.join(BASE_DIR, rel_path)

    def parquet_path(self) -> str:
        os.makedirs(PROCESSED_DIR, exist_ok=True)
        return os.path.join(PROCESSED_DIR, f"features_{self.region_id}.parquet")

    def heatmap_path(self) -> str:
        os.makedirs(PROCESSED_DIR, exist_ok=True)
        return os.path.join(PROCESSED_DIR, f"heatmap_{self.region_id}.png")

    def grid_cache_path(self, resolution_km: int) -> str:
        os.makedirs(PROCESSED_DIR, exist_ok=True)
        return os.path.join(PROCESSED_DIR, f"agg_{self.region_id}_{resolution_km}km.parquet")

    def model_artifact_path(self) -> str:
        os.makedirs(ARTIFACTS_DIR, exist_ok=True)
        return os.path.join(ARTIFACTS_DIR, f"{self.region_id}_model.joblib")

    def validation_artifact_path(self) -> str:
        os.makedirs(ARTIFACTS_DIR, exist_ok=True)
        return os.path.join(ARTIFACTS_DIR, f"{self.region_id}_validation.json")


def list_available_regions() -> List[str]:
    if not os.path.exists(CONFIGS_DIR):
        return []
    regions = []
    for fname in sorted(os.listdir(CONFIGS_DIR)):
        if fname.endswith(".json"):
            regions.append(os.path.splitext(fname)[0])
    return regions


def load_region_config(region_id: str) -> RegionConfig:
    path = os.path.join(CONFIGS_DIR, f"{region_id}.json")
    if not os.path.exists(path):
        available = list_available_regions()
        raise FileNotFoundError(
            f"Region config '{region_id}' not found at {path}. Available regions: {available}"
        )
    with open(path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    bbox = BoundingBox(**raw["bounding_box"])
    pa = PseudoAbsenceConfig(**raw.get("pseudo_absence", {}))
    scv_raw = raw.get("spatial_cv", {})
    loro_rules = [LoroGroupRule(**g) for g in scv_raw.get("loro_groups", [])]
    scv = SpatialCVConfig(
        buffer_km=float(scv_raw.get("buffer_km", 50.0)),
        block_size_km=float(scv_raw.get("block_size_km", 50.0)),
        n_block_folds=int(scv_raw.get("n_block_folds", 5)),
        loro_note=scv_raw.get("loro_note", ""),
        loro_groups=loro_rules,
    )

    return RegionConfig(
        region_id=raw["region_id"],
        name=raw["name"],
        description=raw.get("description", ""),
        bounding_box=bbox,
        geographic_crs=raw.get("geographic_crs", "EPSG:4326"),
        projected_crs=raw["projected_crs"],
        projection_name=raw.get("projection_name", raw["projected_crs"]),
        grid_resolution_km=float(raw.get("grid_resolution_km", 1.0)),
        adjacent_unit_buffer_km=float(raw.get("adjacent_unit_buffer_km", 2.0)),
        mine_link_radius_km=float(raw.get("mine_link_radius_km", 15.0)),
        cover_ndvi_threshold=float(raw.get("cover_ndvi_threshold", 0.45)),
        deduplicate_deposits_km=float(raw.get("deduplicate_deposits_km", 1.0)),
        pseudo_absence=pa,
        spatial_cv=scv,
        favourable_units=list(raw.get("favourable_units", [])),
        data_paths=dict(raw.get("data_paths", {})),
        dataset_links=dict(raw.get("dataset_links", {})),
    )


def assign_loro_groups_vectorized(
    lons: np.ndarray, lats: np.ndarray, config: RegionConfig
) -> np.ndarray:
    """
    Assigns every point (lon, lat) in the region to a contiguous LORO spatial group
    with NO gaps. Rules are evaluated sequentially; any fallback edge point defaults
    to the final group so every cell is strictly assigned.
    """
    rules = config.spatial_cv.loro_groups
    if not rules:
        return np.full(len(lons), "default", dtype=object)

    groups = np.full(len(lons), None, dtype=object)
    unassigned = np.ones(len(lons), dtype=bool)

    for rule in rules:
        mask = unassigned.copy()
        if rule.lon_min is not None:
            mask &= lons >= rule.lon_min
        if rule.lon_max is not None:
            mask &= lons < rule.lon_max
        if rule.lat_min is not None:
            mask &= lats >= rule.lat_min
        if rule.lat_max is not None:
            mask &= lats < rule.lat_max
        groups[mask] = rule.group_name
        unassigned &= ~mask

    # Ensure no cell is ever left unassigned on exact boundaries (e.g., max_lon/max_lat)
    if np.any(unassigned):
        groups[unassigned] = rules[-1].group_name

    return groups
