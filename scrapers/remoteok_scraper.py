"""RemoteOK public JSON API — no key required."""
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
BASE_URL = "https://remoteok.com/api"


class RemoteOKScraper(BaseScraper):
    source_name = "RemoteOK"

    def fetch_jobs(self, job_titles: list[str], location: str, hours_back: int) -> list[Job]:
        jobs: list[Job] = []
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)
        try:
            resp = requests.get(
                BASE_URL,
                headers={"User-Agent": "AutoJobApp/1.0"},
                timeout=20,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            logger.error(f"RemoteOK fetch failed: {e}")
            return jobs

        title_lower = {t.lower() for t in job_titles}
        for item in data:
            if not isinstance(item, dict) or "position" not in item:
                continue
            epoch = item.get("epoch", 0)
            posted_at = datetime.fromtimestamp(epoch, tz=timezone.utc) if epoch else None
            if posted_at and posted_at < cutoff:
                continue
            position = item.get("position", "")
            if not any(kw in position.lower() for kw in title_lower):
                continue
            job_id = "rok_" + hashlib.md5(item.get("url", position).encode()).hexdigest()[:12]
            tags = item.get("tags", [])
            raw_desc = _strip_html(item.get("description", ""))
            # Combine the cleaned description text + tags so tech terms like "python", "react" are included
            tag_text = " ".join(str(t) for t in tags)
            description = f"{raw_desc} {tag_text}".strip() if raw_desc else tag_text
            jobs.append(Job(
                job_id=job_id,
                title=position,
                company=item.get("company", "Unknown"),
                location="Remote",
                description=description,
                url=item.get("url", f"https://remoteok.com/jobs/{item.get('id', '')}"),
                source=self.source_name,
                posted_at=posted_at or datetime.now(timezone.utc),
                is_remote=True,
                apply_type="external",
            ))
        logger.info(f"RemoteOK: found {len(jobs)} matching jobs")
        return jobs
