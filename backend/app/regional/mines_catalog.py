import json
import math
import os
from typing import Any, Dict, List, Optional
import pandas as pd

from backend.app.core.config import settings
from backend.app.regional.config import RAW_DIR

INDIA_MINES_CSV = os.path.join(RAW_DIR, "india_mines.csv")


def load_india_mines(csv_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Loads the India-wide manganese mines catalogue from `data/regional/raw/india_mines.csv`.
    All unverified entries retain verified=False until audited by the user.
    """
    path = csv_path or INDIA_MINES_CSV
    mines: List[Dict[str, Any]] = []

    if os.path.exists(path):
        df = pd.read_csv(path)
        for _, row in df.iterrows():
            verified_raw = row.get("verified", False)
            if isinstance(verified_raw, str):
                verified = verified_raw.strip().lower() in ("true", "1", "yes")
            else:
                verified = bool(verified_raw)

            radius_km = float(row["lease_radius_km"]) if pd.notna(row.get("lease_radius_km")) else 2.5
            lease_poly = row.get("lease_polygon") if pd.notna(row.get("lease_polygon")) else None

            mines.append({
                "mine_id": str(row["mine_id"]),
                "name": str(row["name"]),
                "company": str(row.get("company", "")),
                "state": str(row.get("state", "")),
                "district": str(row.get("district", "")),
                "lat": float(row["lat"]),
                "lon": float(row["lon"]),
                "status": str(row.get("status", "Active")),
                "belt_region_id": str(row.get("belt_region_id", "maha_mp_odisha")),
                "lease_radius_km": radius_km,
                "lease_polygon": lease_poly,
                "source": str(row.get("source", "catalog")),
                "verified": verified,
            })

    if not mines:
        for mid, info in settings.MINES.items():
            mines.append({
                "mine_id": mid,
                "name": info["name"],
                "company": "MOIL Limited",
                "state": info.get("state", "").replace(", India", ""),
                "district": info.get("district", ""),
                "lat": float(info["latitude"]),
                "lon": float(info["longitude"]),
                "status": info.get("operational_status", "Active"),
                "belt_region_id": "maha_mp_odisha",
                "lease_radius_km": 2.5,
                "lease_polygon": None,
                "source": "Project built-in MOIL registry",
                "verified": False,
            })

    return mines


def get_mine_by_id(mine_id: str) -> Optional[Dict[str, Any]]:
    for m in load_india_mines():
        if m["mine_id"] == mine_id:
            return m
    return None


def make_lease_polygon_geojson(mine: Dict[str, Any]) -> Dict[str, Any]:
    """
    Returns a GeoJSON Polygon geometry for the mine lease (using explicit lease_polygon
    if present in the catalogue, otherwise an octagonal buffer of `lease_radius_km`).
    """
    poly_raw = mine.get("lease_polygon")
    if poly_raw and isinstance(poly_raw, str):
        try:
            parsed = json.loads(poly_raw)
            if isinstance(parsed, dict) and parsed.get("type") == "Polygon":
                return parsed
        except Exception:
            pass

    lat = float(mine["lat"])
    lon = float(mine["lon"])
    r_km = float(mine.get("lease_radius_km", 2.5))
    d_lat = r_km / 110.574
    d_lon = r_km / (111.320 * max(math.cos(math.radians(lat)), 0.2))

    ring = []
    for k in range(16):
        ang = 2.0 * math.pi * k / 16.0
        ring.append([round(lon + d_lon * math.cos(ang), 5), round(lat + d_lat * math.sin(ang), 5)])
    ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}
