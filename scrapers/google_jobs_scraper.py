"""
LinkedIn Ireland scraper — uses python-jobspy, parallelises across job titles.
"""
import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta

from models.job import Job
from scrapers.base_scraper import BaseScraper
from scrapers.utils import is_relevant

logger = logging.getLogger(__name__)


class GoogleJobsScraper(BaseScraper):
    """LinkedIn Ireland jobs via jobspy (parallel per title)."""
    source_name = "LinkedIn IE"

    def _fetch_title(self, title: str, hours_back: int):
        from jobspy import scrape_jobs
        try:
            df = scrape_jobs(
                site_name=["linkedin"],
                search_term=title,
                location="Ireland",
                results_wanted=15,
                hours_old=hours_back,
                linkedin_fetch_description=False,
            )
            logger.info(f"LinkedIn IE: {len(df) if df is not None else 0} results for '{title}'")
            return df
        except Exception as e:
            logger.warning(f"LinkedIn IE error for '{title}': {e}")
            return None

    def fetch_jobs(self, job_titles: list[str], location: str, hours_back: int) -> list[Job]:
        try:
            from jobspy import scrape_jobs  # noqa: ensure installed
        except ImportError:
            logger.error("python-jobspy not installed. Run: pip install python-jobspy")
            return []

        jobs: list[Job] = []
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)

        with ThreadPoolExecutor(max_workers=len(job_titles)) as pool:
            futures = {pool.submit(self._fetch_title, t, hours_back): t for t in job_titles}
            for fut in as_completed(futures):
                df = fut.result()
                if df is None or df.empty:
                    continue
                for _, row in df.iterrows():
                    try:
                        job_url = str(row.get("job_url") or "")
                        if not job_url:
                            continue
                        job_id = "li_" + hashlib.md5(job_url.encode()).hexdigest()[:12]

                        posted_raw = row.get("date_posted")
                        if posted_raw is not None and hasattr(posted_raw, "tzinfo"):
                            posted_at = posted_raw if posted_raw.tzinfo else \
                                        posted_raw.replace(tzinfo=timezone.utc)
                        elif posted_raw is not None:
                            try:
                                posted_at = datetime.fromisoformat(str(posted_raw)).replace(tzinfo=timezone.utc)
                            except Exception:
                                posted_at = datetime.now(timezone.utc) - timedelta(hours=12)
                        else:
                            posted_at = datetime.now(timezone.utc) - timedelta(hours=12)

                        if posted_at < cutoff:
                            continue

                        job_title_str = str(row.get("title") or futures[fut])
                        if not is_relevant(job_title_str, futures[fut]):
                            continue

                        jobs.append(Job(
                            job_id=job_id,
                            title=job_title_str,
                            company=str(row.get("company") or "Unknown"),
                            location=str(row.get("location") or "Ireland"),
                            description=str(row.get("description") or "")[:3000],
                            url=job_url,
                            source=self.source_name,
                            posted_at=posted_at,
                            is_remote="remote" in str(row.get("location") or "").lower(),
                            apply_type="external",
                        ))
                    except Exception as e:
                        logger.debug(f"LinkedIn IE row parse error: {e}")

        logger.info(f"LinkedIn IE: {len(jobs)} total jobs")
        return jobs
