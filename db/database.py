import sqlite3
import json
from datetime import datetime
from pathlib import Path
from models.job import Job
from config import config


class Database:
    def __init__(self, db_path: Path = config.DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    title TEXT,
                    company TEXT,
                    location TEXT,
                    description TEXT,
                    url TEXT,
                    source TEXT,
                    posted_at TEXT,
                    salary_min REAL,
                    salary_max REAL,
                    salary_currency TEXT DEFAULT 'USD',
                    is_remote INTEGER DEFAULT 0,
                    apply_type TEXT DEFAULT 'external',
                    ats_score REAL,
                    missing_keywords TEXT,
                    status TEXT DEFAULT 'fetched',
                    applied_at TEXT,
                    resume_used TEXT,
                    error_message TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # Migrations for older DBs
            for col_def in [
                "ALTER TABLE jobs ADD COLUMN description TEXT",
                "ALTER TABLE jobs ADD COLUMN visa_eligible INTEGER",   # NULL=unknown, 0=no, 1=yes
                "ALTER TABLE jobs ADD COLUMN sponsorship TEXT DEFAULT 'unknown'",
                "ALTER TABLE jobs ADD COLUMN visa_notes TEXT DEFAULT ''",
            ]:
                try:
                    conn.execute(col_def)
                except Exception:
                    pass
            conn.commit()

    def seen(self, job_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT 1 FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            return row is not None

    def save(self, job: Job):
        visa_eligible_int = (
            None if job.visa_eligible is None
            else int(job.visa_eligible)
        )
        with self._connect() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO jobs
                (job_id, title, company, location, description, url, source, posted_at,
                 salary_min, salary_max, salary_currency, is_remote, apply_type,
                 ats_score, missing_keywords, status, applied_at, resume_used, error_message,
                 visa_eligible, sponsorship, visa_notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                job.job_id, job.title, job.company, job.location,
                getattr(job, "description", "") or "",
                job.url, job.source,
                job.posted_at.isoformat() if job.posted_at else None,
                job.salary_min, job.salary_max, job.salary_currency,
                int(job.is_remote), job.apply_type, job.ats_score,
                json.dumps(job.missing_keywords),
                job.status,
                job.applied_at.isoformat() if job.applied_at else None,
                job.resume_used, job.error_message,
                visa_eligible_int, job.sponsorship, job.visa_notes,
            ))
            conn.commit()

    def update_status(self, job_id: str, status: str, error: str = None):
        with self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET status = ?, applied_at = ?, error_message = ? WHERE job_id = ?",
                (status, datetime.now().isoformat() if status == "applied" else None, error, job_id),
            )
            conn.commit()

    def get_today_applications(self) -> list[dict]:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE applied_at LIKE ? AND status = 'applied'",
                (f"{today}%",),
            ).fetchall()
            return [dict(r) for r in rows]

    def count_today_applications(self) -> int:
        return len(self.get_today_applications())

    def get_all_today(self) -> list[dict]:
        today = datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE created_at LIKE ?", (f"{today}%",)
            ).fetchall()
            return [dict(r) for r in rows]


db = Database()
