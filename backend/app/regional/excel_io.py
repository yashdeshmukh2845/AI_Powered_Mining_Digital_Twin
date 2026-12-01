import math
import uuid
from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Dict, List, Optional

import numpy as np
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd
from sqlalchemy.orm import Session

from backend.app.database.models import MiningLog, UploadedAssay
from backend.app.regional.mines_catalog import get_mine_by_id


def build_mining_log_workbook(mine_id: str, db: Session) -> bytes:
    """
    Exports `mining_log` for `mine_id` into a structured 3-sheet Excel (.xlsx) workbook:
      - Sheet 1: Mining Log (full operational records)
      - Sheet 2: Predicted vs Actual (with Error, Abs Error, and P10-P90 coverage)
      - Sheet 3: Summary & Audit (metadata, aggregate MAE/RMSE, data_source provenance, disclaimer)
    """
    mine = get_mine_by_id(mine_id)
    rows = (
        db.query(MiningLog)
        .filter(MiningLog.mine_id == mine_id)
        .order_by(MiningLog.created_at.asc())
        .all()
    )

    wb = openpyxl.Workbook()
    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="F59E0B", bold=True, size=11)

    # ---- Sheet 1: Mining Log ----
    ws1 = wb.active
    ws1.title = "Mining Log"
    cols1 = [
        "log_id", "mine_id", "cell_id", "lon", "lat", "status",
        "predicted_score", "predicted_mn_pct", "p10", "p90",
        "actual_mn_pct", "tonnes_extracted", "mined_date", "operator",
        "notes", "data_source", "model_version", "created_at",
    ]
    ws1.append(cols1)
    for cell in ws1[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for r in rows:
        ws1.append([
            r.log_id, r.mine_id, r.cell_id, r.lon, r.lat, r.status,
            r.predicted_score, r.predicted_mn_pct, r.p10, r.p90,
            r.actual_mn_pct, r.tonnes_extracted, r.mined_date, r.operator,
            r.notes, r.data_source, r.model_version,
            r.created_at.isoformat() if r.created_at else "",
        ])

    # ---- Sheet 2: Predicted vs Actual ----
    ws2 = wb.create_sheet("Predicted vs Actual")
    cols2 = [
        "log_id", "cell_id", "mined_date", "predicted_mn_pct",
        "p10", "p90", "actual_mn_pct", "error_actual_minus_pred",
        "abs_error", "within_p10_p90", "data_source",
    ]
    ws2.append(cols2)
    for cell in ws2[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    errors: List[float] = []
    within_flags: List[bool] = []
    for r in rows:
        if r.actual_mn_pct is not None and r.predicted_mn_pct is not None:
            err = round(float(r.actual_mn_pct) - float(r.predicted_mn_pct), 3)
            abs_err = round(abs(err), 3)
            in_band = (
                r.p10 is not None
                and r.p90 is not None
                and float(r.p10) <= float(r.actual_mn_pct) <= float(r.p90)
            )
            errors.append(err)
            within_flags.append(bool(in_band))
            ws2.append([
                r.log_id, r.cell_id, r.mined_date, r.predicted_mn_pct,
                r.p10, r.p90, r.actual_mn_pct, err, abs_err,
                "Yes" if in_band else "No", r.data_source,
            ])
        elif r.actual_mn_pct is not None:
            ws2.append([
                r.log_id, r.cell_id, r.mined_date, None,
                None, None, r.actual_mn_pct, None, None,
                "N/A (No grade prediction)", r.data_source,
            ])

    # ---- Sheet 3: Summary & Audit ----
    ws3 = wb.create_sheet("Summary & Audit")
    ws3.append(["Metric / Field", "Value"])
    for cell in ws3[1]:
        cell.fill = header_fill
        cell.font = header_font

    total_tonnes = sum(float(r.tonnes_extracted or 0.0) for r in rows)
    mined_cnt = sum(1 for r in rows if r.status == "mined")
    mae = round(float(np.mean(np.abs(errors))), 3) if errors else None
    rmse = round(float(math.sqrt(np.mean(np.square(errors)))), 3) if errors else None
    cov = round(float(np.mean(within_flags) * 100.0), 1) if within_flags else None
    sources = sorted({r.data_source for r in rows}) or ["none"]

    summary_rows = [
        ("Mine ID", mine_id),
        ("Mine Name", mine["name"] if mine else mine_id),
        ("Company", mine["company"] if mine else "Unknown"),
        ("State / District", f"{mine['state']} / {mine['district']}" if mine else ""),
        ("Export Timestamp (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")),
        ("Total Log Entries", len(rows)),
        ("Total Points Marked Mined", mined_cnt),
        ("Total Tonnes Extracted", round(total_tonnes, 2)),
        ("Points with Measured Mn %", sum(1 for r in rows if r.actual_mn_pct is not None)),
        ("Evaluated MAE (% Mn)", mae if mae is not None else "Insufficient actual/predicted pairs"),
        ("Evaluated RMSE (% Mn)", rmse if rmse is not None else "Insufficient actual/predicted pairs"),
        ("P10-P90 Interval Coverage (%)", cov if cov is not None else "N/A"),
        ("Data Sources Present", ", ".join(sources)),
        (
            "Scientific Disclaimer",
            "Ranks areas that resemble known manganese districts. Does not indicate ore at depth.",
        ),
    ]
    for k, v in summary_rows:
        ws3.append([k, v])

    for ws in (ws1, ws2, ws3):
        for col in ws.columns:
            max_len = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[get_column_letter(col[0].column)].width = min(max(max_len + 4, 14), 48)

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def restore_mining_log_from_file(
    mine_id: str, file_bytes: bytes, filename: str, db: Session
) -> Dict[str, Any]:
    """Restores MiningLog entries from an uploaded .xlsx (Sheet 'Mining Log') or .csv file."""
    ext = filename.lower().split(".")[-1]
    if ext in ("xlsx", "xls"):
        df = pd.read_excel(BytesIO(file_bytes), sheet_name=0)
    else:
        df = pd.read_csv(BytesIO(file_bytes))

    df.columns = [str(c).strip().lower() for c in df.columns]
    required = {"cell_id", "lon", "lat"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Restore file missing required columns: {sorted(missing)}")

    same_mine_ids = {r.log_id for r in db.query(MiningLog.log_id).filter(MiningLog.mine_id == mine_id).all()}
    all_existing_ids = {r.log_id for r in db.query(MiningLog.log_id).all()}
    inserted = 0
    skipped = 0

    for _, row in df.iterrows():
        raw_lid = str(row.get("log_id") or "").strip()
        if raw_lid and raw_lid in same_mine_ids:
            skipped += 1
            continue
        lid = raw_lid if (raw_lid and raw_lid not in all_existing_ids) else f"LOG-{uuid.uuid4().hex[:10].upper()}"
        same_mine_ids.add(lid)
        all_existing_ids.add(lid)

        actual_val = float(row["actual_mn_pct"]) if pd.notna(row.get("actual_mn_pct")) else None
        pred_mn = float(row["predicted_mn_pct"]) if pd.notna(row.get("predicted_mn_pct")) else None
        p10 = float(row["p10"]) if pd.notna(row.get("p10")) else None
        p90 = float(row["p90"]) if pd.notna(row.get("p90")) else None
        tonnes = float(row["tonnes_extracted"]) if pd.notna(row.get("tonnes_extracted")) else None
        ds = str(row.get("data_source") or "uploaded")

        entry = MiningLog(
            log_id=lid,
            mine_id=mine_id,
            cell_id=str(row["cell_id"]),
            lon=float(row["lon"]),
            lat=float(row["lat"]),
            status=str(row.get("status") or "mined"),
            predicted_score=float(row.get("predicted_score") or 50.0),
            predicted_mn_pct=pred_mn,
            p10=p10,
            p90=p90,
            actual_mn_pct=actual_val,
            tonnes_extracted=tonnes,
            mined_date=str(row.get("mined_date")) if pd.notna(row.get("mined_date")) else None,
            operator=str(row.get("operator")) if pd.notna(row.get("operator")) else "Restored Log",
            notes=str(row.get("notes")) if pd.notna(row.get("notes")) else "",
            data_source=ds,
            model_version=str(row.get("model_version")) if pd.notna(row.get("model_version")) else "restored",
        )
        db.add(entry)
        inserted += 1

        if actual_val is not None:
            db.add(UploadedAssay(
                id=f"RST-{uuid.uuid4().hex[:10].upper()}",
                mine_id=mine_id,
                name=f"Restored ({entry.cell_id})",
                sample_type="assay",
                lat=entry.lat,
                lon=entry.lon,
                mn_pct=actual_val,
                depth=15.0,
                data_source=ds if ds in ("public_real", "uploaded") else "uploaded",
                verified=True,
            ))

    db.commit()
    return {"mine_id": mine_id, "inserted_rows": inserted, "skipped_duplicates": skipped}
