"""Adzuna API — free tier. Register at https://developer.adzuna.com/"""
import hashlib
import logging
from datetime import datetime, timezone, timedelta

import requests

from config import config
from models.job import Job
from scrapers.base_scraper import BaseScraper

logger = logging.getLogger(__name__)


class AdzunaScraper(BaseScraper):
    source_name = "Adzuna"
    BASE_URL = "https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"

    def fetch_jobs(self, job_titles: list[str], location: str, hours_back: int) -> list[Job]:
        if not config.ADZUNA_APP_ID or not config.ADZUNA_APP_KEY:
            logger.warning("Adzuna API credentials not set — skipping.")
            return []

        jobs: list[Job] = []
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)

        for title in job_titles:
            page = 1
            while page <= 3:
                url = self.BASE_URL.format(country=config.JOB_COUNTRY, page=page)
                params = {
                    "app_id": config.ADZUNA_APP_ID,
                    "app_key": config.ADZUNA_APP_KEY,
                    "what": title,
                    "where": location,
                    "results_per_page": 50,
                    "max_days_old": max(1, hours_back // 24) + 1,
                    "content-type": "application/json",
                }
                try:
                    resp = requests.get(url, params=params, timeout=20)
                    resp.raise_for_status()
                    data = resp.json()
                except Exception as e:
                    logger.error(f"Adzuna fetch failed for '{title}' page {page}: {e}")
                    break

                results = data.get("results", [])
                if not results:
                    break

                for item in results:
                    created_str = item.get("created", "")
                    try:
                        posted_at = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
                    except Exception:
                        posted_at = datetime.now(timezone.utc)

                    if posted_at < cutoff:
                        continue

                    job_id = "adz_" + hashlib.md5(item.get("id", "").encode()).hexdigest()[:12]
                    salary = item.get("salary_min"), item.get("salary_max")
                    loc_obj = item.get("location", {})
                    loc_str = loc_obj.get("display_name", location) if isinstance(loc_obj, dict) else location

                    jobs.append(Job(
                        job_id=job_id,
                        title=item.get("title", title),
                        company=item.get("company", {}).get("display_name", "Unknown"),
                        location=loc_str,
                        description=item.get("description", ""),
                        url=item.get("redirect_url", ""),
                        source=self.source_name,
                        posted_at=posted_at,
                        salary_min=salary[0],
                        salary_max=salary[1],
                        is_remote="remote" in item.get("title", "").lower()
                                  or "remote" in item.get("description", "").lower(),
                        apply_type="external",
                    ))
                page += 1

        logger.info(f"Adzuna: found {len(jobs)} matching jobs")
        return jobs
