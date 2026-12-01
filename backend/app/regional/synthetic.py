import numpy as np
import geopandas as gpd
from pyproj import Transformer
from scipy.ndimage import gaussian_filter
from shapely.geometry import LineString, Polygon

from backend.app.regional.config import RegionConfig
from backend.app.regional.loaders import RasterGrid, RegionalDataBundle, deduplicate_deposits


def _gaussian_blob_2d(
    lon_grid: np.ndarray,
    lat_grid: np.ndarray,
    center_lon: float,
    center_lat: float,
    sigma_lon: float,
    sigma_lat: float,
    angle_deg: float = 0.0,
) -> np.ndarray:
    rad = np.radians(angle_deg)
    dx = lon_grid - center_lon
    dy = lat_grid - center_lat
    xr = dx * np.cos(rad) + dy * np.sin(rad)
    yr = -dx * np.sin(rad) + dy * np.cos(rad)
    return np.exp(-0.5 * ((xr / sigma_lon) ** 2 + (yr / sigma_lat) ** 2))


def _generate_generic_belt_bundle(config: RegionConfig, seed: int) -> RegionalDataBundle:
    """
    Parameterised latent-earth synthetic generator for any configurable Indian belt
    outside maha_mp_odisha (e.g., Karnataka, Andhra/Telangana, Jharkhand, Rajasthan/Gujarat).
    Deposits are sampled from latent tectonic sub-basins + accessibility bias, NOT from model features.
    """
    rng = np.random.default_rng(seed + abs(hash(config.region_id)) % 10000)
    bbox = config.bounding_box
    w_lon = bbox.max_lon - bbox.min_lon
    h_lat = bbox.max_lat - bbox.min_lat

    nx = max(140, int(round(w_lon * 40)))
    ny = max(110, int(round(h_lat * 45)))
    lons_1d = np.linspace(bbox.min_lon, bbox.max_lon, nx)
    lats_1d = np.linspace(bbox.max_lat, bbox.min_lat, ny)
    lon_g, lat_g = np.meshgrid(lons_1d, lats_1d)

    c1 = (bbox.min_lon + 0.28 * w_lon, bbox.min_lat + 0.32 * h_lat)
    c2 = (bbox.min_lon + 0.72 * w_lon, bbox.min_lat + 0.68 * h_lat)
    c3 = (bbox.min_lon + 0.50 * w_lon, bbox.min_lat + 0.48 * h_lat)

    b1 = _gaussian_blob_2d(lon_g, lat_g, c1[0], c1[1], 0.16 * w_lon, 0.18 * h_lat, angle_deg=22)
    b2 = _gaussian_blob_2d(lon_g, lat_g, c2[0], c2[1], 0.16 * w_lon, 0.18 * h_lat, angle_deg=-25)
    b3 = _gaussian_blob_2d(lon_g, lat_g, c3[0], c3[1], 0.12 * w_lon, 0.14 * h_lat, angle_deg=10)

    latent_noise = gaussian_filter(rng.normal(0.0, 1.0, size=(ny, nx)), sigma=4.0)
    latent_noise = (latent_noise - latent_noise.mean()) / (latent_noise.std() + 1e-6)

    conf1 = _gaussian_blob_2d(
        lon_g, lat_g, bbox.min_lon + 0.65 * w_lon, bbox.min_lat + 0.22 * h_lat, 0.15 * w_lon, 0.15 * h_lat, angle_deg=15
    )
    conf2 = _gaussian_blob_2d(
        lon_g, lat_g, bbox.min_lon + 0.25 * w_lon, bbox.min_lat + 0.75 * h_lat, 0.15 * w_lon, 0.15 * h_lat, angle_deg=-10
    )

    forest_patch = _gaussian_blob_2d(
        lon_g, lat_g, bbox.min_lon + 0.48 * w_lon, bbox.min_lat + 0.58 * h_lat, 0.24 * w_lon, 0.24 * h_lat
    )
    ndvi_latent = np.clip(0.22 + 0.48 * forest_patch + 0.08 * latent_noise, 0.08, 0.86)

    latent_ore = 0.80 * b1 + 0.82 * b2 + 0.55 * b3 + 0.22 * latent_noise
    access_weight = np.clip(1.05 - 0.60 * np.maximum(0.0, ndvi_latent - 0.42), 0.25, 1.0)
    discovery_intensity = (np.maximum(0.0, latent_ore) ** 2.1 + 0.015) * access_weight

    probs_flat = discovery_intensity.ravel()
    probs_flat = probs_flat / (probs_flat.sum() + 1e-12)
    n_target = 95
    sample_idx = rng.choice(probs_flat.size, size=n_target, replace=False, p=probs_flat)
    dep_rows, dep_cols = np.unravel_index(sample_idx, discovery_intensity.shape)

    dep_lons = np.clip(lons_1d[dep_cols] + rng.normal(0.0, 0.01, size=n_target), bbox.min_lon + 0.04, bbox.max_lon - 0.04)
    dep_lats = np.clip(lats_1d[dep_rows] + rng.normal(0.0, 0.01, size=n_target), bbox.min_lat + 0.04, bbox.max_lat - 0.04)

    dep_gdf_wgs = gpd.GeoDataFrame(
        {
            "name": [f"{config.region_id.upper()} Synthetic Occ #{i+1:03d}" for i in range(n_target)],
            "status": rng.choice(["Active", "Past Producer", "Occurrence"], size=n_target, p=[0.20, 0.30, 0.50]),
            "source": "synthetic",
            "lon": dep_lons,
            "lat": dep_lats,
        },
        geometry=gpd.points_from_xy(dep_lons, dep_lats),
        crs=config.geographic_crs,
    )
    deposits_proj = deduplicate_deposits(
        dep_gdf_wgs.to_crs(config.projected_crs), min_distance_km=config.deduplicate_deposits_km
    )

    fav_units = config.favourable_units or ["Proterozoic Metasediment Belt"]
    lith_records = []
    centers = [c1, c2]
    for idx, unit_name in enumerate(fav_units[:2]):
        cx, cy = centers[idx % len(centers)]
        dx, dy = 0.22 * w_lon, 0.24 * h_lat
        lith_records.append({
            "unit_name": unit_name,
            "lithology_class": "Metasediment",
            "geometry": Polygon([
                (cx - dx, cy - dy), (cx + dx, cy - 0.8 * dy),
                (cx + 0.9 * dx, cy + dy), (cx - 0.9 * dx, cy + 0.9 * dy),
            ]),
        })
    conf2_x = bbox.min_lon + 0.10 * w_lon
    lith_records.extend([
        {
            "unit_name": "Basement Granite-Gneiss Complex",
            "lithology_class": "Granite_Gneiss",
            "geometry": Polygon([
                (bbox.min_lon + 0.05 * w_lon, bbox.min_lat + 0.05 * h_lat),
                (bbox.min_lon + 0.95 * w_lon, bbox.min_lat + 0.05 * h_lat),
                (bbox.min_lon + 0.95 * w_lon, bbox.min_lat + 0.95 * h_lat),
                (bbox.min_lon + 0.05 * w_lon, bbox.min_lat + 0.95 * h_lat),
            ]),
        },
        {
            "unit_name": "Basalt / Cover Horizon",
            "lithology_class": "Volcanic_Mafic",
            "geometry": Polygon([
                (conf2_x, bbox.min_lat + 0.65 * h_lat),
                (conf2_x + 0.30 * w_lon, bbox.min_lat + 0.65 * h_lat),
                (conf2_x + 0.28 * w_lon, bbox.min_lat + 0.92 * h_lat),
                (conf2_x, bbox.min_lat + 0.90 * h_lat),
            ]),
        },
    ])
    lithology_proj = gpd.GeoDataFrame(lith_records, crs=config.geographic_crs).to_crs(config.projected_crs)

    lin_records = [
        (f"{config.region_id}_Shear_Main", "major_shear", LineString([c1, c3, c2])),
        (f"{config.region_id}_Fault_West", "fault_shear", LineString([
            (bbox.min_lon + 0.15 * w_lon, bbox.min_lat + 0.20 * h_lat),
            (c1[0], c1[1] + 0.15 * h_lat),
        ])),
        (f"{config.region_id}_Barren_Rift", "barren_fault", LineString([
            (bbox.min_lon + 0.55 * w_lon, bbox.min_lat + 0.12 * h_lat),
            (bbox.min_lon + 0.80 * w_lon, bbox.min_lat + 0.45 * h_lat),
        ])),
    ]
    lineaments_proj = gpd.GeoDataFrame(
        {"lineament_id": [r[0] for r in lin_records], "lineament_type": [r[1] for r in lin_records]},
        geometry=[r[2] for r in lin_records],
        crs=config.geographic_crs,
    ).to_crs(config.projected_crs)

    mag_arr = (
        -20.0
        + 75.0 * (b1 + b2)
        + 150.0 * conf1
        + gaussian_filter(rng.normal(0.0, 48.0, size=(ny, nx)), sigma=3.0)
        + rng.normal(0.0, 18.0, size=(ny, nx))
    )
    grav_arr = (
        -22.0
        + 18.0 * (b1 + b2 + 0.6 * b3)
        + 20.0 * conf2
        + gaussian_filter(rng.normal(0.0, 12.0, size=(ny, nx)), sigma=4.0)
        + rng.normal(0.0, 4.5, size=(ny, nx))
    )

    exposed = np.clip(1.0 - np.maximum(0.0, (ndvi_latent - 0.25) / 0.55), 0.10, 1.0)
    surf_ox = (0.60 * (b1 + b2) + 0.65 * conf1) * exposed
    b2_band = np.clip(0.085 + rng.normal(0.0, 0.008, size=(ny, nx)) - 0.014 * surf_ox, 0.03, 0.25)
    b4_band = np.clip(b2_band * (1.26 + 0.40 * surf_ox + rng.normal(0.0, 0.04, size=(ny, nx))), 0.04, 0.35)
    b8_band = np.clip(b4_band * (1.0 + ndvi_latent) / np.maximum(1.0 - ndvi_latent, 0.08), 0.08, 0.65)
    b12_band = np.clip(0.14 + 0.04 * exposed + rng.normal(0.0, 0.012, size=(ny, nx)), 0.05, 0.35)
    b11_band = np.clip(b12_band * (1.12 + 0.28 * surf_ox + rng.normal(0.0, 0.04, size=(ny, nx))), 0.05, 0.42)
    sentinel_stack = np.stack([b2_band, b4_band, b8_band, b11_band, b12_band], axis=0)

    dem_arr = np.clip(
        260.0 + 220.0 * forest_patch + 50.0 * (b1 + b2)
        + 40.0 * gaussian_filter(rng.normal(0.0, 1.0, size=(ny, nx)), sigma=3.5),
        60.0,
        1150.0,
    )
    bounds_wgs = (bbox.min_lon, bbox.min_lat, bbox.max_lon, bbox.max_lat)

    return RegionalDataBundle(
        region_id=config.region_id,
        data_source="synthetic",
        deposits=deposits_proj,
        lithology=lithology_proj,
        lineaments=lineaments_proj,
        magnetics=RasterGrid(bounds=bounds_wgs, crs=config.geographic_crs, data=mag_arr),
        gravity=RasterGrid(bounds=bounds_wgs, crs=config.geographic_crs, data=grav_arr),
        sentinel=RasterGrid(bounds=bounds_wgs, crs=config.geographic_crs, data=sentinel_stack),
        dem=RasterGrid(bounds=bounds_wgs, crs=config.geographic_crs, data=dem_arr),
    )


def generate_synthetic_bundle(
    config: RegionConfig, seed: int = 2026
) -> RegionalDataBundle:
    """
    SYNTHETIC DEMO DATA GENERATOR (data_source = 'synthetic').

    Scientific Design Rule:
    Deposits are NEVER sampled from the ML model's input feature table. Instead,
    we simulate an underlying latent Proterozoic tectonic world (mineralized reefs
    plus confounding barren iron/mafic bodies and exploration accessibility bias),
    sample deposits from that latent world, and independently synthesize noisy,
    imperfect geophysical, spectral, structural, and polygon observations.
    """
    if config.region_id != "maha_mp_odisha":
        return _generate_generic_belt_bundle(config, seed=seed)
    rng = np.random.default_rng(seed)
    bbox = config.bounding_box

    # Fine 0.025 deg (~2.5 km) latent earth simulation grid over bbox
    nx, ny = 320, 140
    lons_1d = np.linspace(bbox.min_lon, bbox.max_lon, nx)
    lats_1d = np.linspace(bbox.max_lat, bbox.min_lat, ny)  # top-down for raster
    lon_g, lat_g = np.meshgrid(lons_1d, lats_1d)

    # 1. Latent mineralizing geological systems (ground truth hidden from model)
    sausar_south = _gaussian_blob_2d(lon_g, lat_g, 79.55, 21.45, 0.55, 0.22, angle_deg=18)
    sausar_north = _gaussian_blob_2d(lon_g, lat_g, 80.15, 21.85, 0.55, 0.24, angle_deg=25)
    odisha_iog = _gaussian_blob_2d(lon_g, lat_g, 85.25, 21.90, 0.55, 0.45, angle_deg=-30)
    odisha_gangpur = _gaussian_blob_2d(lon_g, lat_g, 84.35, 22.15, 0.50, 0.24, angle_deg=12)

    latent_noise = gaussian_filter(rng.normal(0.0, 1.0, size=(ny, nx)), sigma=4.5)
    latent_noise = (latent_noise - latent_noise.mean()) / (latent_noise.std() + 1e-6)

    # Confounding barren anomalies (e.g. non-manganiferous BIFs, mafic dykes, laterite caps)
    barren_mafic_1 = _gaussian_blob_2d(lon_g, lat_g, 81.20, 21.20, 0.55, 0.35, angle_deg=-15)
    barren_mafic_2 = _gaussian_blob_2d(lon_g, lat_g, 83.20, 22.35, 0.50, 0.30, angle_deg=35)
    barren_laterite = _gaussian_blob_2d(lon_g, lat_g, 82.10, 20.65, 0.70, 0.38, angle_deg=0)

    # Vegetation & dense forest canopy field (Satpura hill forests & Eastern Ghats)
    forest_satpura = _gaussian_blob_2d(lon_g, lat_g, 80.75, 22.25, 0.90, 0.45, angle_deg=10)
    forest_odisha = _gaussian_blob_2d(lon_g, lat_g, 84.60, 21.20, 0.85, 0.65, angle_deg=-20)
    forest_simlipal = _gaussian_blob_2d(lon_g, lat_g, 86.10, 21.85, 0.45, 0.45, angle_deg=0)
    ndvi_latent = np.clip(
        0.24 + 0.48 * (forest_satpura + 0.95 * forest_odisha + 0.85 * forest_simlipal)
        + 0.08 * latent_noise,
        0.08,
        0.88,
    )

    # True latent Mn favorability surface (nonlinear structural + stratigraphic interplay)
    # Include regional background noise and structural corridor modulation so linear proxies struggle
    struct_band_mh_mp = np.exp(-0.5 * ((lat_g - (21.25 + 0.35 * (lon_g - 79.0))) / 0.28) ** 2)
    struct_band_od = np.exp(-0.5 * ((lon_g - (85.15 + 0.15 * np.sin(lat_g * 2.5))) / 0.36) ** 2)

    latent_ore_potential = (
        0.72 * sausar_south * struct_band_mh_mp
        + 0.75 * sausar_north * struct_band_mh_mp
        + 0.68 * odisha_iog * struct_band_od
        + 0.65 * odisha_gangpur
        + 0.24 * latent_noise
    )
    # Exploration accessibility bias + 15% background minor occurrences outside main cores
    access_weight = np.clip(1.05 - 0.65 * np.maximum(0.0, ndvi_latent - 0.42), 0.25, 1.0)
    discovery_intensity = (np.maximum(0.0, latent_ore_potential) ** 2.0 + 0.015) * access_weight

    # Sample ~110 synthetic deposit points across all three LORO sub-regions
    # Ensure Odisha also has sufficient occurrences (~35+) for cross-belt validation
    probs_flat = discovery_intensity.ravel()
    probs_flat = probs_flat / (probs_flat.sum() + 1e-12)
    sample_idx = rng.choice(probs_flat.size, size=140, replace=False, p=probs_flat)
    dep_rows, dep_cols = np.unravel_index(sample_idx, discovery_intensity.shape)

    dep_lons = lons_1d[dep_cols] + rng.normal(0.0, 0.015, size=len(dep_cols))
    dep_lats = lats_1d[dep_rows] + rng.normal(0.0, 0.015, size=len(dep_rows))

    # Clip to bbox
    dep_lons = np.clip(dep_lons, bbox.min_lon + 0.05, bbox.max_lon - 0.05)
    dep_lats = np.clip(dep_lats, bbox.min_lat + 0.05, bbox.max_lat - 0.05)

    dep_gdf_wgs = gpd.GeoDataFrame(
        {
            "name": [f"Synthetic Occurrence #{i+1:03d}" for i in range(len(dep_lons))],
            "status": rng.choice(["Active", "Past Producer", "Occurrence"], size=len(dep_lons), p=[0.22, 0.28, 0.50]),
            "source": "synthetic",
            "lon": dep_lons,
            "lat": dep_lats,
        },
        geometry=gpd.points_from_xy(dep_lons, dep_lats),
        crs=config.geographic_crs,
    )
    deposits_proj = deduplicate_deposits(
        dep_gdf_wgs.to_crs(config.projected_crs),
        min_distance_km=config.deduplicate_deposits_km,
    )

    # 2. Independent mapped lithology polygons (group-level ONLY: Sausar, Iron Ore, Gangpur)
    # Mapped group belts are broad (much larger than ore reefs, containing extensive barren rock).
    lith_records = [
        {
            "unit_name": "Sausar Group",
            "lithology_class": "Metasediment",
            "geometry": Polygon([(78.60, 20.95), (81.10, 21.35), (81.35, 22.45), (79.15, 22.35), (78.55, 21.55)]),
        },
        {
            "unit_name": "Iron Ore Group",
            "lithology_class": "Metasediment",
            "geometry": Polygon([(84.10, 20.85), (86.35, 21.05), (86.45, 22.65), (84.60, 22.60), (84.05, 21.65)]),
        },
        {
            "unit_name": "Gangpur Group",
            "lithology_class": "Metasediment",
            "geometry": Polygon([(83.25, 21.55), (84.95, 21.75), (85.05, 22.65), (83.40, 22.60)]),
        },
        {
            "unit_name": "Deccan & Older Basalt",
            "lithology_class": "Volcanic_Mafic",
            "geometry": Polygon([(78.52, 20.15), (79.45, 20.20), (79.35, 21.25), (78.52, 21.35)]),
        },
        {
            "unit_name": "Chhattisgarh & Bastar Granite-Gneiss",
            "lithology_class": "Granite_Gneiss",
            "geometry": Polygon([(80.70, 20.25), (83.40, 20.30), (83.55, 22.55), (80.85, 22.45)]),
        },
        {
            "unit_name": "Mahanadi & Wainganga Alluvium",
            "lithology_class": "Alluvium_Cover",
            "geometry": Polygon([(81.50, 20.80), (83.00, 20.75), (83.10, 21.45), (81.45, 21.50)]),
        },
    ]
    lithology_proj = gpd.GeoDataFrame(lith_records, crs=config.geographic_crs).to_crs(config.projected_crs)

    # 3. Structural Lineaments (include both mineralized sutures and barren faults)
    lin_records = [
        ("CITZ_Sausar_Shear_W", "major_shear", LineString([(78.75, 21.30), (79.65, 21.55), (80.55, 21.92)])),
        ("Tirodi_Balaghat_Thrust", "fault_shear", LineString([(79.45, 21.48), (80.18, 21.82), (80.85, 22.10)])),
        ("Mahanadi_Barren_Rift_W", "barren_rift", LineString([(81.10, 20.40), (82.05, 21.35), (82.90, 22.25)])),
        ("Chhattisgarh_Basin_Fault", "barren_fault", LineString([(81.80, 22.60), (82.40, 21.40), (82.75, 20.25)])),
        ("Gangpur_Fold_Thrust", "major_shear", LineString([(83.85, 22.05), (84.60, 22.20), (85.20, 22.35)])),
        ("Bonai_Keonjhar_Shear", "fault_shear", LineString([(84.85, 21.50), (85.35, 21.95), (85.85, 22.30)])),
        ("Singhbhum_Cross_Fault", "fault_shear", LineString([(85.05, 22.45), (85.45, 21.65), (85.75, 21.15)])),
    ]
    lineaments_proj = gpd.GeoDataFrame(
        {
            "lineament_id": [r[0] for r in lin_records],
            "lineament_type": [r[1] for r in lin_records],
        },
        geometry=[r[2] for r in lin_records],
        crs=config.geographic_crs,
    ).to_crs(config.projected_crs)

    # 4. Geophysical Rasters (EMAG2 magnetics & WGM2012 Bouguer gravity)
    # Include strong regional gradient, barren mafic confounders, and measurement noise
    regional_mag_grad = 35.0 * np.sin((lon_g - 78.5) * 0.6) - 25.0 * (lat_g - 21.5)
    smooth_mag_noise = gaussian_filter(rng.normal(0.0, 55.0, size=(ny, nx)), sigma=3.0)
    mag_arr = (
        -35.0
        + regional_mag_grad
        + 65.0 * (sausar_south + sausar_north)
        + 85.0 * (odisha_iog + 0.7 * odisha_gangpur)
        + 165.0 * (barren_mafic_1 + 0.95 * barren_mafic_2)  # Strong confounder!
        + smooth_mag_noise
        + rng.normal(0.0, 22.0, size=(ny, nx))
    )

    smooth_grav_noise = gaussian_filter(rng.normal(0.0, 14.0, size=(ny, nx)), sigma=4.0)
    grav_arr = (
        -28.0
        + 4.5 * (lon_g - 82.5)
        + 16.0 * (sausar_south + 0.95 * sausar_north)
        + 19.0 * (odisha_iog + 0.85 * odisha_gangpur)
        + 22.0 * barren_mafic_1  # Strong confounder!
        + smooth_grav_noise
        + rng.normal(0.0, 5.5, size=(ny, nx))
    )

    # 5. Dry-season Sentinel-2 5-band composite [B2, B4, B8, B11, B12]
    # Surface alteration is strongly attenuated where NDVI canopy cover is high!
    exposed_fraction = np.clip(1.0 - np.maximum(0.0, (ndvi_latent - 0.25) / 0.55), 0.10, 1.0)
    true_surface_ox = (
        0.55 * (sausar_south + sausar_north)
        + 0.70 * (odisha_iog + 0.75 * odisha_gangpur)
        + 0.65 * barren_laterite  # Confounding ferric plateau!
    ) * exposed_fraction

    b2 = np.clip(0.085 + rng.normal(0.0, 0.008, size=(ny, nx)) - 0.015 * true_surface_ox, 0.03, 0.25)
    # Red > Blue gives elevated ferric ratio where exposed
    b4 = np.clip(b2 * (1.28 + 0.42 * true_surface_ox + rng.normal(0.0, 0.04, size=(ny, nx))), 0.04, 0.35)
    # NIR reflects vegetation NDVI = (B8 - B4) / (B8 + B4) => B8 = B4 * (1 + NDVI) / (1 - NDVI)
    b8 = np.clip(b4 * (1.0 + ndvi_latent) / np.maximum(1.0 - ndvi_latent, 0.08), 0.08, 0.65)
    b12 = np.clip(0.14 + 0.04 * exposed_fraction + rng.normal(0.0, 0.012, size=(ny, nx)), 0.05, 0.35)
    b11 = np.clip(b12 * (1.12 + 0.28 * true_surface_ox + rng.normal(0.0, 0.04, size=(ny, nx))), 0.05, 0.42)
    sentinel_stack = np.stack([b2, b4, b8, b11, b12], axis=0)

    # 6. SRTM DEM Elevation (m)
    dem_hills = (
        280.0
        + 210.0 * forest_satpura
        + 260.0 * forest_odisha
        + 180.0 * forest_simlipal
        + 65.0 * (sausar_north + 0.7 * odisha_iog)
        + 40.0 * gaussian_filter(rng.normal(0.0, 1.0, size=(ny, nx)), sigma=3.5)
        + rng.normal(0.0, 8.0, size=(ny, nx))
    )
    dem_arr = np.clip(dem_hills, 80.0, 1150.0)

    bounds_wgs = (bbox.min_lon, bbox.min_lat, bbox.max_lon, bbox.max_lat)

    return RegionalDataBundle(
        region_id=config.region_id,
        data_source="synthetic",
        deposits=deposits_proj,
        lithology=lithology_proj,
        lineaments=lineaments_proj,
        magnetics=RasterGrid(bounds=bounds_wgs, crs=config.geographic_crs, data=mag_arr),
        gravity=RasterGrid(bounds=bounds_wgs, crs=config.geographic_crs, data=grav_arr),
        sentinel=RasterGrid(bounds=bounds_wgs, crs=config.geographic_crs, data=sentinel_stack),
        dem=RasterGrid(bounds=bounds_wgs, crs=config.geographic_crs, data=dem_arr),
    )
