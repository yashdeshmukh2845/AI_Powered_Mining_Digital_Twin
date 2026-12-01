# Regional Exploration Priority Module (`maha_mp_odisha`)

**Scientific Principle:** Satellite and airborne surveys cannot detect manganese underground. This module ranks 1 km × 1 km cells by geological and surface resemblance to known manganese districts (*"Guides where to explore next. Does not indicate ore at depth."*).

---

## 1. Required Public Datasets & Placement
Place downloaded real files inside `data/regional/raw/maha_mp_odisha/`:

| Layer | Expected File Path | Format & Source |
|---|---|---|
| **Deposits** | `data/regional/raw/maha_mp_odisha/deposits.csv` | CSV or GeoJSON (`lat`, `lon`, `name`, `status`). Sources: [GSI Bhukosh](https://bhukosh.gsi.gov.in/), [USGS MRDS](https://mrdata.usgs.gov/mrds/), [IBM Indian Minerals Yearbook](https://ibm.gov.in/). Deduplicated within `1 km`. |
| **Lithology** | `data/regional/raw/maha_mp_odisha/lithology.geojson` | Group-level polygons (`unit_name`, `lithology_class`) from GSI 1:250K–1:50K Geology. Mapped favourable groups: **Sausar Group**, **Iron Ore Group**, **Gangpur Group**. *Definition:* `inside/adjacent` = cell centroid inside polygon or within **2.0 km** of its boundary. |
| **Lineaments** | `data/regional/raw/maha_mp_odisha/lineaments.geojson` | Fault/shear LineStrings (GSI Bhukosh). Optional fallback derives lineaments from DEM if omitted. |
| **Magnetics** | `data/regional/raw/maha_mp_odisha/emag2_tmi.tif` | [NOAA EMAG2v3](https://www.ncei.noaa.gov/products/earth-magnetic-model-anomaly-grid-2) Total Magnetic Intensity GeoTIFF. |
| **Gravity** | `data/regional/raw/maha_mp_odisha/wgm2012_bouguer.tif` | [BGI WGM2012](https://bgi.obs-mip.fr/data-products/grids-and-models/wgm2012-global-model/) Bouguer Anomaly GeoTIFF. |
| **Remote Sensing** | `data/regional/raw/maha_mp_odisha/sentinel2_gee_dry_1km.tif` | **Google Earth Engine dry-season (Nov–Mar) Sentinel-2 1 km median composite** (`ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')`, cloud-masked, exported at `scale=1000` with 5 bands `[B2, B4, B8, B11, B12]`). **Do not use ASTER SWIR** (failed April 2008). |
| **Terrain (DEM)** | `data/regional/raw/maha_mp_odisha/dem_srtm.tif` | [SRTM 30m/90m](https://earthexplorer.usgs.gov/) or [Copernicus DEM](https://spacedata.copernicus.eu/) GeoTIFF (1 band, elevation in meters). |

---

## 2. How to Run the Pipeline (CLI Retrain)
- **Demo Mode (`data_source = "synthetic"`):**
  ```bash
  python -m backend.app.regional.build --region maha_mp_odisha --synthetic
  ```
- **Real Public Datasets Mode (`data_source = "public_real"`):**
  ```bash
  python -m backend.app.regional.build --region maha_mp_odisha --data-source public_real
  ```
Outputs cached Parquet grid (`data/regional/processed/features_<region>.parquet`), pre-rendered Cividis heatmap PNG, model artifact (`.joblib`), and spatial CV JSON (`backend/app/regional/artifacts/`).

---

## 3. Adding a New Exploration Belt
1. Create a new JSON file under `backend/app/regional/configs/<new_region>.json` modeled on `maha_mp_odisha.json` (set `bounding_box`, a centered Albers/LCC `projected_crs`, `loro_groups`, `favourable_units`, and `data_paths`).
2. Run `python -m backend.app.regional.build --region <new_region> [--synthetic]`. No code changes required.

---

## 4. Known Scientific Limitations
- **Discovery Label Bias:** Training positives reflect historically discovered/exposed mines rather than exhaustive subsurface sampling.
- **Cover & Canopy Masking:** Dense vegetation (`NDVI > 0.45`) and thick alluvium hide bedrock alteration; these cells are explicitly flagged as `low_confidence_cover`.
- **Sparse Positives & Cross-Belt Transfer:** Maharashtra and MP share the Sausar Belt (within-belt validation), whereas Odisha (Iron Ore / Gangpur Group) is an independent cross-belt transfer test with distinct lithological background.
- **Pseudo-Absences:** Background negatives (`>= 25 km` from known mines) are *pseudo-absences*, not verified sterile rock; predictions are averaged over multiple random draws and `dist_nearest_known_deposit_km` is strictly excluded from model features.
