"""
Sends a daily summary email with the Excel report attached.
Uses Gmail SMTP with an App Password (no OAuth needed).

Set in .env:
  GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx   (16-char App Password)
  REPORT_EMAIL_TO=you@example.com          (defaults to APPLICANT_EMAIL)
"""
import logging
import os
import smtplib
from datetime import datetime
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from config import config
from db.database import db

logger = logging.getLogger(__name__)


def send(report_path: Path, stats: dict | None = None) -> bool:
    """
    Send the daily Excel report via Gmail.
    Returns True on success.
    """
    gmail_pass = os.getenv("GMAIL_APP_PASSWORD", "")
    if not gmail_pass:
        logger.info("GMAIL_APP_PASSWORD not set — skipping email report")
        return False

    sender = config.APPLICANT_EMAIL
    recipient = os.getenv("REPORT_EMAIL_TO", config.APPLICANT_EMAIL)
    if not sender or not recipient:
        logger.warning("Email sender/recipient not configured — skipping")
        return False

    today = datetime.now().strftime("%Y-%m-%d")
    stats = stats or _build_stats()

    subject = f"[AutoJob] Daily Report — {today} | Applied: {stats.get('applied', 0)}"

    body = f"""
<html><body style="font-family:Arial,sans-serif;color:#333">
<h2>📋 Daily Job Application Report — {today}</h2>

<table border="1" cellpadding="8" cellspacing="0"
       style="border-collapse:collapse;width:400px">
  <tr style="background:#1F4E79;color:#fff">
    <th>Metric</th><th>Count</th>
  </tr>
  <tr><td>Jobs Fetched</td><td>{stats.get('total', 0)}</td></tr>
  <tr style="background:#C6EFCE">
    <td><b>Applied ✓</b></td><td><b>{stats.get('applied', 0)}</b></td>
  </tr>
  <tr style="background:#FFEB9C">
    <td>Manual Review Required</td><td>{stats.get('manual', 0)}</td>
  </tr>
  <tr style="background:#D3D3D3">
    <td>Skipped (Low ATS)</td><td>{stats.get('skipped', 0)}</td>
  </tr>
  <tr style="background:#FFC7CE">
    <td>Failed</td><td>{stats.get('failed', 0)}</td>
  </tr>
  <tr><td>Avg ATS Score</td><td>{stats.get('avg_ats', 0):.1f}%</td></tr>
  <tr><td>Visa Eligible Jobs</td><td>{stats.get('visa_ok', 0)}</td></tr>
  <tr><td>Sponsorship Open Jobs</td><td>{stats.get('sponsorship_open', 0)}</td></tr>
</table>

<p style="margin-top:20px;color:#666;font-size:12px">
  Full report attached as Excel file.<br>
  Visa: {config.APPLICANT_VISA} | Location: {config.JOB_LOCATION}
</p>
</body></html>
"""

    msg = MIMEMultipart("mixed")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient
    msg.attach(MIMEText(body, "html"))

    # Attach Excel report
    if report_path and report_path.exists():
        with open(report_path, "rb") as f:
            part = MIMEBase("application", "octet-stream")
            part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header(
                "Content-Disposition",
                f'attachment; filename="{report_path.name}"',
            )
            msg.attach(part)

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(sender, gmail_pass)
            server.sendmail(sender, recipient, msg.as_string())
        logger.info(f"Daily report emailed to {recipient}")
        return True
    except Exception as e:
        logger.error(f"Email send failed: {e}")
        return False


def _build_stats() -> dict:
    rows = db.get_all_today()
    total = len(rows)
    applied = sum(1 for r in rows if r.get("status") == "applied")
    manual = sum(1 for r in rows if r.get("status") == "manual_required")
    skipped = sum(1 for r in rows if r.get("status") == "skipped")
    failed = sum(1 for r in rows if r.get("status") == "failed")
    visa_ok = sum(1 for r in rows if r.get("visa_eligible") == 1)
    sponsorship_open = sum(1 for r in rows if r.get("sponsorship") == "open")
    ats_scores = [r["ats_score"] for r in rows if r.get("ats_score") is not None]
    avg_ats = sum(ats_scores) / len(ats_scores) if ats_scores else 0.0
    return {
        "total": total, "applied": applied, "manual": manual,
        "skipped": skipped, "failed": failed, "avg_ats": avg_ats,
        "visa_ok": visa_ok, "sponsorship_open": sponsorship_open,
    }
