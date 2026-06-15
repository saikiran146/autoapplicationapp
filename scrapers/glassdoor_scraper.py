"""Glassdoor scraper — uses python-jobspy."""
import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta

from models.job import Job
from scrapers.base_scraper import BaseScraper
from scrapers.utils import is_relevant

logger = logging.getLogger(__name__)


class GlassdoorScraper(BaseScraper):
    source_name = "Glassdoor"

    def _fetch_title(self, title: str, hours_back: int):
        from jobspy import scrape_jobs
        try:
            df = scrape_jobs(
                site_name=["glassdoor"],
                search_term=title,
                location="Ireland",
                results_wanted=15,
                hours_old=max(hours_back, 48),
            )
            logger.info(f"Glassdoor: {len(df) if df is not None else 0} results for '{title}'")
            return df
        except Exception as e:
            logger.warning(f"Glassdoor error for '{title}': {e}")
            return None

    def fetch_jobs(self, job_titles: list[str], location: str, hours_back: int) -> list[Job]:
        try:
            from jobspy import scrape_jobs  # noqa
        except ImportError:
            logger.error("python-jobspy not installed.")
            return []

        jobs: list[Job] = []
        seen: set[str] = set()

        with ThreadPoolExecutor(max_workers=len(job_titles)) as pool:
            futures = {pool.submit(self._fetch_title, t, hours_back): t for t in job_titles}
            for fut in as_completed(futures):
                df = fut.result()
                if df is None or df.empty:
                    continue
                for _, row in df.iterrows():
                    try:
                        url = str(row.get("job_url") or "")
                        if not url:
                            continue
                        job_id = "gd_" + hashlib.md5(url.encode()).hexdigest()[:12]
                        if job_id in seen:
                            continue
                        seen.add(job_id)

                        title_val = str(row.get("title") or futures[fut])
                        if not any(is_relevant(title_val, t) for t in job_titles):
                            continue

                        posted_raw = row.get("date_posted")
                        if posted_raw is None:
                            posted_at = datetime.now(timezone.utc)
                        elif hasattr(posted_raw, "tzinfo"):
                            posted_at = posted_raw if posted_raw.tzinfo else posted_raw.replace(tzinfo=timezone.utc)
                        else:
                            posted_at = datetime.now(timezone.utc)

                        jobs.append(Job(
                            job_id=job_id,
                            title=title_val,
                            company=str(row.get("company") or "Unknown"),
                            location=str(row.get("location") or location),
                            description=str(row.get("description") or ""),
                            url=url,
                            source=self.source_name,
                            posted_at=posted_at,
                            is_remote="remote" in str(row.get("location") or "").lower(),
                            apply_type="external",
                        ))
                    except Exception as e:
                        logger.debug(f"Glassdoor row parse error: {e}")

        logger.info(f"Glassdoor: {len(jobs)} relevant jobs")
        return jobs
