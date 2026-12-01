import math
import os
import uuid
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from backend.app.database.models import UploadedAssay
from backend.app.regional.config import RAW_DIR
from backend.app.regional.mine_grade_model import estimate_grades_for_mine
from backend.app.regional.mines_catalog import load_india_mines
from backend.app.regional.next_point import rank_mine_candidates

TEMPLATES_DIR = os.path.join(RAW_DIR, "templates")

COLUMN_SYNONYMS: Dict[str, List[str]] = {
    "lat": ["lat", "latitude", "y", "north", "northing"],
    "lon": ["lon", "lng", "long", "longitude", "x", "east", "easting"],
    "mn_pct": ["mn_pct", "mn", "mn%", "mn_grade", "grade_mn", "manganese_pct"],
    "fe_pct": ["fe_pct", "fe", "fe%", "fe_grade", "iron_pct"],
    "sio2_pct": ["sio2_pct", "sio2", "sio2_grade", "silica_pct"],
    "depth": ["depth", "depth_m", "to_depth", "hole_depth"],
    "name": ["name", "sample_id", "borehole_id", "hole_id", "site_name", "id"],
    "type": ["type", "sample_type", "record_type", "category"],
}


def ensure_csv_templates() -> Tuple[str, str]:
    """Creates clean downloadable template and sample assay CSV files."""
    os.makedirs(TEMPLATES_DIR, exist_ok=True)
    tmpl_path = os.path.join(TEMPLATES_DIR, "assay_import_template.csv")
    sample_path = os.path.join(TEMPLATES_DIR, "assay_import_sample.csv")

    if not os.path.exists(tmpl_path):
        with open(tmpl_path, "w", encoding="utf-8") as f:
            f.write("name,type,lat,lon,mn_pct,fe_pct,sio2_pct,depth\n")

    if not os.path.exists(sample_path):
        # Clean synthetic-example sample coordinates centered on Mansar (MINE-002) for evaluator upload testing
        sample_rows = [
            ("MAN-DH-01", "assay", 21.3910, 79.2560, 34.2, 7.1, 16.4, 28.0),
            ("MAN-DH-02", "assay", 21.3945, 79.2610, 38.6, 6.4, 14.2, 34.0),
            ("MAN-DH-03", "assay", 21.3872, 79.2525, 29.8, 8.9, 19.8, 22.0),
            ("MAN-DH-04", "assay", 21.3980, 79.2512, 41.5, 5.8, 12.6, 40.0),
            ("MAN-DH-05", "assay", 21.3850, 79.2640, 26.4, 9.2, 21.0, 18.0),
            ("MAN-DH-06", "assay", 21.3932, 79.2470, 36.0, 6.9, 15.1, 31.0),
            ("MAN-DH-07", "assay", 21.3965, 79.2685, 43.1, 5.4, 11.8, 44.0),
            ("MAN-DH-08", "assay", 21.3890, 79.2595, 31.7, 7.6, 17.5, 25.0),
        ]
        with open(sample_path, "w", encoding="utf-8") as f:
            f.write("name,type,lat,lon,mn_pct,fe_pct,sio2_pct,depth\n")
            for r in sample_rows:
                f.write(",".join(map(str, r)) + "\n")

    return tmpl_path, sample_path


def read_uploaded_tabular(file_bytes: bytes, filename: str) -> pd.DataFrame:
    ext = filename.lower().split(".")[-1]
    if ext in ("xlsx", "xls"):
        return pd.read_excel(BytesIO(file_bytes))
    return pd.read_csv(BytesIO(file_bytes))


def auto_detect_mapping(columns: List[str]) -> Dict[str, Optional[str]]:
    lower_map = {str(c).strip().lower(): str(c) for c in columns}
    detected: Dict[str, Optional[str]] = {}
    for canonical, candidates in COLUMN_SYNONYMS.items():
        found = None
        for cand in candidates:
            if cand in lower_map:
                found = lower_map[cand]
                break
        detected[canonical] = found
    return detected


def validate_and_normalize_rows(
    df: pd.DataFrame, mapping: Optional[Dict[str, Optional[str]]] = None
) -> Dict[str, Any]:
    """
    Validates coordinates (India bounds: lat 6..38, lon 68..98), Mn% range (0..75%),
    duplicates, and outliers. Tags every valid row with data_source = 'uploaded'.
    """
    auto_map = auto_detect_mapping(list(df.columns))
    if mapping:
        for k, v in mapping.items():
            if v:
                auto_map[k] = v

    lat_col = auto_map.get("lat")
    lon_col = auto_map.get("lon")
    if not lat_col or not lon_col or lat_col not in df.columns or lon_col not in df.columns:
        return {
            "valid": False,
            "mapping": auto_map,
            "detected_columns": list(df.columns),
            "valid_rows": [],
            "errors": [{"row": 0, "error": "Could not map required 'lat' and 'lon' columns."}],
            "summary": {"total_rows": len(df), "valid_count": 0, "rejected_count": len(df)},
        }

    mn_col = auto_map.get("mn_pct")
    fe_col = auto_map.get("fe_pct")
    sio2_col = auto_map.get("sio2_pct")
    depth_col = auto_map.get("depth")
    name_col = auto_map.get("name")
    type_col = auto_map.get("type")

    valid_rows: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    seen_coords = set()

    for idx, row in df.iterrows():
        row_num = int(idx) + 1
        try:
            lat = float(row[lat_col])
            lon = float(row[lon_col])
            if math.isnan(lat) or math.isnan(lon):
                raise ValueError("Missing coordinate value")
        except Exception:
            errors.append({"row": row_num, "error": "Non-numeric or missing lat/lon coordinate."})
            continue

        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            errors.append({"row": row_num, "error": f"Invalid geographic coordinates ({lat}, {lon})."})
            continue

        if not (6.0 <= lat <= 38.0 and 68.0 <= lon <= 98.0):
            errors.append({"row": row_num, "error": f"Outside India bounding box (lat={lat:.3f}, lon={lon:.3f})."})
            continue

        coord_key = (round(lat, 5), round(lon, 5))
        if coord_key in seen_coords:
            errors.append({"row": row_num, "error": f"Duplicate coordinate ({lat:.5f}, {lon:.5f})."})
            continue

        mn_val: Optional[float] = None
        if mn_col and mn_col in df.columns and pd.notna(row.get(mn_col)):
            try:
                mn_val = float(row[mn_col])
            except Exception:
                errors.append({"row": row_num, "error": f"Non-numeric Mn% value '{row[mn_col]}'."})
                continue
            if mn_val < 0.0 or mn_val > 75.0:
                errors.append({
                    "row": row_num,
                    "error": f"Outlier/unit error: Mn%={mn_val} outside valid range [0, 75]% (check ppm vs %).",
                })
                continue

        fe_val = float(row[fe_col]) if (fe_col and fe_col in df.columns and pd.notna(row.get(fe_col))) else None
        sio2_val = float(row[sio2_col]) if (sio2_col and sio2_col in df.columns and pd.notna(row.get(sio2_col))) else None
        depth_val = float(row[depth_col]) if (depth_col and depth_col in df.columns and pd.notna(row.get(depth_col))) else 15.0
        name_val = str(row[name_col]) if (name_col and name_col in df.columns and pd.notna(row.get(name_col))) else f"IMP-{row_num:03d}"
        type_val = str(row[type_col]).lower() if (type_col and type_col in df.columns and pd.notna(row.get(type_col))) else "assay"

        seen_coords.add(coord_key)
        valid_rows.append({
            "name": name_val,
            "sample_type": type_val if type_val in ("assay", "occurrence", "mine") else "assay",
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "mn_pct": round(mn_val, 3) if mn_val is not None else None,
            "fe_pct": round(fe_val, 3) if fe_val is not None else None,
            "sio2_pct": round(sio2_val, 3) if sio2_val is not None else None,
            "depth": round(depth_val, 2),
            "data_source": "uploaded",
        })

    return {
        "valid": len(valid_rows) > 0,
        "mapping": auto_map,
        "detected_columns": list(df.columns),
        "valid_rows": valid_rows[:500],
        "all_valid_rows": valid_rows,
        "errors": errors[:100],
        "summary": {
            "total_rows": len(df),
            "valid_count": len(valid_rows),
            "rejected_count": len(errors),
            "with_mn_grade": sum(1 for r in valid_rows if r["mn_pct"] is not None),
        },
    }


def _find_nearest_mine_id(lat: float, lon: float) -> str:
    mines = load_india_mines()
    best_id = mines[0]["mine_id"]
    best_d = float("inf")
    for m in mines:
        d = (float(m["lat"]) - lat) ** 2 + (float(m["lon"]) - lon) ** 2
        if d < best_d:
            best_d = d
            best_id = m["mine_id"]
    return best_id


def commit_imported_rows(
    valid_rows: List[Dict[str, Any]],
    target_mine_id: Optional[str],
    db: Session,
) -> Dict[str, Any]:
    """
    Persists validated rows with data_source='uploaded', computes Before vs After LOOCV error
    for the target mine, and re-ranks candidates to propose the updated Next Best Point.
    """
    if not valid_rows:
        raise ValueError("No valid rows provided to commit.")

    if not target_mine_id:
        mean_lat = float(np.mean([r["lat"] for r in valid_rows]))
        mean_lon = float(np.mean([r["lon"] for r in valid_rows]))
        target_mine_id = _find_nearest_mine_id(mean_lat, mean_lon)

    # 1. Measure BEFORE grade validation
    before_res = estimate_grades_for_mine(
        target_mine_id,
        np.array([valid_rows[0]["lat"]]),
        np.array([valid_rows[0]["lon"]]),
        db,
        save_validation=False,
    )
    before_val = before_res["validation"]

    # 2. Persist imported rows
    for r in valid_rows:
        db.add(UploadedAssay(
            id=f"UPL-{uuid.uuid4().hex[:10].upper()}",
            mine_id=target_mine_id,
            name=str(r.get("name", "Uploaded")),
            sample_type=str(r.get("sample_type", "assay")),
            lat=float(r["lat"]),
            lon=float(r["lon"]),
            mn_pct=r.get("mn_pct"),
            fe_pct=r.get("fe_pct"),
            sio2_pct=r.get("sio2_pct"),
            depth=float(r.get("depth") or 15.0),
            data_source="uploaded",
            verified=False,
        ))
    db.commit()

    # 3. Re-rank mine candidates & compute AFTER LOOCV validation
    ranked = rank_mine_candidates(target_mine_id, db=db)
    after_val = ranked["grade_validation"]

    return {
        "mine_id": target_mine_id,
        "imported_count": len(valid_rows),
        "data_source": "uploaded",
        "before_validation": before_val,
        "after_validation": after_val,
        "next_best_point": ranked["next_best_point"],
        "next_point_rationale": ranked["next_point_rationale"],
        "top_alternatives": ranked["top_alternatives"],
    }
