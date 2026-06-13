"""Generates a daily Excel report of all jobs processed today."""
import json
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from config import config
from db.database import db

logger = logging.getLogger(__name__)

STATUS_COLORS = {
    "applied":          "C6EFCE",  # green
    "manual_required":  "FFEB9C",  # yellow
    "skipped":          "D3D3D3",  # grey
    "failed":           "FFC7CE",  # red
    "fetched":          "FFFFFF",  # white
    "visa_review":      "FCE4D6",  # orange — visa restriction flagged
}


def generate(date: datetime = None) -> Path:
    date = date or datetime.now()
    today_str = date.strftime("%Y-%m-%d")
    filename = config.OUTPUT_DIR / f"jobs_{today_str}.xlsx"

    rows = db.get_all_today()
    if not rows:
        logger.info("No jobs to report for today.")
        # Still create an empty report
        rows = []

    records = []
    for row in rows:
        missing = []
        try:
            missing = json.loads(row.get("missing_keywords") or "[]")
        except Exception:
            pass
        visa_raw = row.get("visa_eligible")
        visa_str = (
            "Yes" if visa_raw == 1
            else "No" if visa_raw == 0
            else "Unknown"
        )
        records.append({
            "Job ID": row.get("job_id", ""),
            "Title": row.get("title", ""),
            "Company": row.get("company", ""),
            "Location": row.get("location", ""),
            "Remote": "Yes" if row.get("is_remote") else "No",
            "Source": row.get("source", ""),
            "Posted At": row.get("posted_at", ""),
            "URL": row.get("url", ""),
            "Salary Min": row.get("salary_min", ""),
            "Salary Max": row.get("salary_max", ""),
            "Apply Type": row.get("apply_type", ""),
            "ATS Score (%)": row.get("ats_score", ""),
            "Missing Keywords": ", ".join(missing),
            "Visa Eligible": visa_str,
            "Sponsorship": row.get("sponsorship", ""),
            "Visa Notes": row.get("visa_notes", ""),
            "Status": row.get("status", ""),
            "Applied At": row.get("applied_at", ""),
            "Resume Used": row.get("resume_used", ""),
            "Error": row.get("error_message", ""),
        })

    df = pd.DataFrame(records)

    with pd.ExcelWriter(filename, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Jobs")
        _style_sheet(writer, df, today_str)

    logger.info(f"Excel report saved: {filename}")
    return filename


def _style_sheet(writer, df: pd.DataFrame, date_str: str):
    wb = writer.book
    ws = wb["Jobs"]

    # Header row styling
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # Auto-fit columns
    for col_idx, col in enumerate(ws.iter_cols(min_row=1, max_row=1), start=1):
        col_letter = get_column_letter(col_idx)
        max_len = max(
            (len(str(ws.cell(row=r, column=col_idx).value or "")) for r in range(1, ws.max_row + 1)),
            default=10,
        )
        ws.column_dimensions[col_letter].width = min(max_len + 4, 50)

    # Status-based row coloring
    status_col_idx = None
    for i, cell in enumerate(ws[1], start=1):
        if cell.value == "Status":
            status_col_idx = i
            break

    if status_col_idx:
        for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
            status_val = str(row[status_col_idx - 1].value or "").lower()
            color = STATUS_COLORS.get(status_val, "FFFFFF")
            fill = PatternFill("solid", fgColor=color)
            for cell in row:
                cell.fill = fill

    # URL column — make it hyperlink-friendly
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row):
        for cell in row:
            if cell.column_letter and ws.cell(row=1, column=cell.column).value == "URL":
                cell.font = Font(color="0563C1", underline="single")
                cell.alignment = Alignment(wrap_text=False)

    # Summary sheet
    summary_ws = wb.create_sheet("Summary")
    total = len(df)
    applied = len(df[df["Status"] == "applied"]) if not df.empty else 0
    manual = len(df[df["Status"] == "manual_required"]) if not df.empty else 0
    skipped = len(df[df["Status"] == "skipped"]) if not df.empty else 0
    failed = len(df[df["Status"] == "failed"]) if not df.empty else 0
    avg_ats = df["ATS Score (%)"].mean() if not df.empty and "ATS Score (%)" in df else 0
    visa_ok = len(df[df.get("Visa Eligible", "") == "Yes"]) if not df.empty and "Visa Eligible" in df.columns else 0
    sponsorship_open = len(df[df.get("Sponsorship", "") == "open"]) if not df.empty and "Sponsorship" in df.columns else 0

    summary_data = [
        ("Report Date", date_str),
        ("Total Jobs Found", total),
        ("Applied", applied),
        ("Manual Required", manual),
        ("Skipped (Low ATS)", skipped),
        ("Failed", failed),
        ("Avg ATS Score (%)", round(float(avg_ats or 0), 1)),
        ("Visa Eligible Jobs", visa_ok),
        ("Sponsorship Open Jobs", sponsorship_open),
    ]
    summary_ws.column_dimensions["A"].width = 25
    summary_ws.column_dimensions["B"].width = 20
    for i, (label, value) in enumerate(summary_data, start=1):
        summary_ws.cell(row=i, column=1, value=label).font = Font(bold=True)
        summary_ws.cell(row=i, column=2, value=value)
