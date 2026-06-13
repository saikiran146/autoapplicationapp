"""
Indeed Ireland scraper — uses python-jobspy, parallelises across job titles.
"""
import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta, date

from models.job import Job
from scrapers.base_scraper import BaseScraper
from scrapers.utils import is_relevant

logger = logging.getLogger(__name__)


class IndeedIEScraper(BaseScraper):
    source_name = "Indeed IE"

    def _fetch_title(self, title: str, hours_back: int):
        from jobspy import scrape_jobs
        try:
            df = scrape_jobs(
                site_name=["indeed"],
                search_term=title,
                location="Ireland",
                results_wanted=15,
                hours_old=max(hours_back, 48),
                country_indeed="ireland",
                is_remote=False,
            )
            logger.info(f"Indeed IE: {len(df) if df is not None else 0} results for '{title}'")
            return df
        except Exception as e:
            logger.warning(f"Indeed IE error for '{title}': {e}")
            return None

    def fetch_jobs(self, job_titles: list[str], location: str, hours_back: int) -> list[Job]:
        try:
            from jobspy import scrape_jobs  # noqa: ensure installed
        except ImportError:
            logger.error("python-jobspy not installed. Run: pip install python-jobspy")
            return []

        jobs: list[Job] = []
        cutoff_date = (datetime.now(timezone.utc) - timedelta(hours=hours_back)).date()

        with ThreadPoolExecutor(max_workers=len(job_titles)) as pool:
            futures = {pool.submit(self._fetch_title, t, hours_back): t for t in job_titles}
            for fut in as_completed(futures):
                title = futures[fut]
                df = fut.result()
                if df is None or df.empty:
                    continue
                for _, row in df.iterrows():
                    try:
                        job_url = str(row.get("job_url") or "")
                        if not job_url:
                            continue
                        job_id = "indie_" + hashlib.md5(job_url.encode()).hexdigest()[:12]

                        posted_raw = row.get("date_posted")
                        if posted_raw is None:
                            posted_at = datetime.now(timezone.utc) - timedelta(hours=12)
                            posted_date = posted_at.date()
                        elif isinstance(posted_raw, date) and not isinstance(posted_raw, datetime):
                            posted_date = posted_raw
                            posted_at = datetime(posted_raw.year, posted_raw.month, posted_raw.day,
                                                 tzinfo=timezone.utc)
                        elif hasattr(posted_raw, "tzinfo"):
                            posted_at = posted_raw if posted_raw.tzinfo else \
                                        posted_raw.replace(tzinfo=timezone.utc)
                            posted_date = posted_at.date()
                        else:
                            try:
                                posted_at = datetime.fromisoformat(str(posted_raw)).replace(tzinfo=timezone.utc)
                            except Exception:
                                posted_at = datetime.now(timezone.utc) - timedelta(hours=12)
                            posted_date = posted_at.date()

                        if posted_date < cutoff_date:
                            continue

                        job_title_str = str(row.get("title") or title)
                        if not is_relevant(job_title_str, title):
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
                        logger.debug(f"Indeed IE row parse error: {e}")

        logger.info(f"Indeed IE: {len(jobs)} total jobs")
        return jobs
