"""Arbeitnow free public API — no key required. Good for remote/EU jobs."""
import hashlib
import html
import logging
import re
from datetime import datetime, timezone, timedelta

import requests

from models.job import Job
from scrapers.base_scraper import BaseScraper


def _strip_html(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()

logger = logging.getLogger(__name__)
BASE_URL = "https://www.arbeitnow.com/api/job-board-api"


class ArbeitnowScraper(BaseScraper):
    source_name = "Arbeitnow"

    def fetch_jobs(self, job_titles: list[str], location: str, hours_back: int) -> list[Job]:
        jobs: list[Job] = []
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)
        title_lower = {t.lower() for t in job_titles}

        page = 1
        while page <= 5:
            try:
                resp = requests.get(
                    BASE_URL,
                    params={"page": page},
                    headers={"User-Agent": "AutoJobApp/1.0"},
                    timeout=20,
                )
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                logger.error(f"Arbeitnow fetch page {page} failed: {e}")
                break

            items = data.get("data", [])
            if not items:
                break

            found_old = False
            for item in items:
                created_at_str = item.get("created_at", "")
                try:
                    posted_at = datetime.fromisoformat(created_at_str.replace("Z", "+00:00"))
                except Exception:
                    posted_at = datetime.now(timezone.utc)

                if posted_at < cutoff:
                    found_old = True
                    continue

                title = item.get("title", "")
                if not any(kw in title.lower() for kw in title_lower):
                    continue

                slug = item.get("slug", title)
                job_id = "arb_" + hashlib.md5(slug.encode()).hexdigest()[:12]
                jobs.append(Job(
                    job_id=job_id,
                    title=title,
                    company=item.get("company_name", "Unknown"),
                    location=item.get("location", "Remote") or "Remote",
                    description=_strip_html(item.get("description", "")),
                    url=item.get("url", f"https://www.arbeitnow.com/jobs/{slug}"),
                    source=self.source_name,
                    posted_at=posted_at,
                    is_remote=item.get("remote", False),
                    apply_type="external",
                ))

            if found_old:
                break
            page += 1

        logger.info(f"Arbeitnow: found {len(jobs)} matching jobs")
        return jobs
