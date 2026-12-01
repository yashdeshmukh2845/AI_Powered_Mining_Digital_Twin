# India Manganese Exploration & Active Mine Planning (`docs/INDIA.md`)

**Scientific Principle:** Satellite and airborne geophysics map surface alteration and regional geological belts—they **cannot detect manganese ore at depth**. All belt views display: *"Ranks areas that resemble known manganese districts. Does not indicate ore at depth."*

---

## 1. Public Datasets & Expected Raw Paths
Download real public datasets into `data/regional/raw/<region_id>/` (see `backend/app/regional/configs/<region_id>.json`):
- **Deposits (`deposits.csv`):** [GSI Bhukosh](https://bhukosh.gsi.gov.in/), [USGS MRDS](https://mrdata.usgs.gov/mrds/), [IBM Indian Minerals Yearbook](https://ibm.gov.in/) (`lat, lon, name, status`).
- **Lithology (`lithology.geojson`):** GSI 1:250K–1:50K group polygons (`unit_name`, `lithology_class`).
- **Lineaments (`lineaments.geojson`):** GSI structural fault/shear lines (optional fallback derives lineaments from DEM).
- **Magnetics (`emag2_tmi.tif`) & Gravity (`wgm2012_bouguer.tif`):** [NOAA EMAG2v3](https://www.ncei.noaa.gov/products/earth-magnetic-model-anomaly-grid-2) and [BGI WGM2012](https://bgi.obs-mip.fr/data-products/grids-and-models/wgm2012-global-model/).
- **Remote Sensing (`sentinel2_gee_dry_1km.tif`):** Google Earth Engine dry-season (Nov–Mar) Sentinel-2 1 km cloud-masked median composite (`COPERNICUS/S2_SR_HARMONIZED`, bands `[B2, B4, B8, B11, B12]`). **Do not use ASTER SWIR** (dead since 2008).
- **Terrain (`dem_srtm.tif`):** [SRTM](https://earthexplorer.usgs.gov/) or [Copernicus DEM](https://spacedata.copernicus.eu/).

Build all 5 configured India belts (`maha_mp_odisha`, `karnataka`, `andhra_telangana`, `jharkhand`, `rajasthan_gujarat`):
```bash
python -m backend.app.regional.build --all-regions [--synthetic]
```

---

## 2. Adding a Mine or Exploration Belt
- **Add a Mine:** Append a row to [data/regional/raw/india_mines.csv](file:///d:/Yash/Data%20science%20cp/AI_Powered_Mining_Digital_Twin/data/regional/raw/india_mines.csv) (`verified=false` until verified). Exact coordinates were omitted rather than invented for additional mines needing field verification: **Chikla, Tirodi, Ukwa, Kandri, Beldongri, Gumgaon, Munsar, Sitapatore (MOIL); Koira, Bonai, Dubna, Nishikhal (Odisha); Kajlidongri (Jhabua, MP); Shivrajpur/Panchmahal (Gujarat); Shimoga/Chitradurga (Karnataka)**.
- **Add a Belt:** Copy an existing JSON in `backend/app/regional/configs/` with a belt-centered Albers Equal Area projection (`+proj=aea ...`), bounding box, LORO partitions, and `favourable_units`. Re-run `--all-regions`.

---

## 3. Importing Assay CSV / Excel & Mining Log
1. Open **India Mine Planning** ➔ **Import CSV / XLSX** (or download `assay_import_template.csv` / `assay_import_sample.csv`).
2. Auto-map `{lat, lon, mn_pct, fe_pct, sio2_pct, depth, name, type}`. Rows outside India (`lat 6–38`, `lon 68–98`), duplicates, or invalid Mn% (`0–75%`) are rejected cleanly.
3. Accepted rows carry `data_source="uploaded"`, refit the target mine's **Ordinary Kriging (`>=15` assays)** or **Quantile GBM (`3–14` assays)** grade model, and update Leave-One-Out CV error.
4. Marking any candidate **"Mined"** saves it to SQLite `mining_log`, enforces `>= 150 m` exclusion spacing, and exports a 3-sheet `.xlsx` audit workbook.

---

## 4. Known Limitations
- **Two Separate Outputs:** Regional `priority_score` (`0–100`) is a similarity percentile rank everywhere; `estimated_mn_pct` + P10–P90 is estimated **only** where valid assay samples exist.
- **Synthetic Demo Disclaimer:** Any metric/grade produced when `data_source="synthetic"` is labeled *demo values* and is **not scientific evidence**.
- **Locality Centroids:** Initial `india_mines.csv` rows retain `verified=false` until exact lease polygons/collar surveys are supplied.
