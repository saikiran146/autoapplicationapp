"""
Jobs.ie scraper — uses Selenium to bypass 403 on headless requests.
Jobs.ie is Ireland's main job board at www.jobs.ie.
"""
import hashlib
import logging
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import quote_plus

from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager
from bs4 import BeautifulSoup

from models.job import Job
from scrapers.base_scraper import BaseScraper

logger = logging.getLogger(__name__)


def _build_driver() -> webdriver.Chrome:
    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--disable-software-rasterizer")
    opts.add_argument("--window-size=1920,1080")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_argument("--remote-debugging-port=0")
    opts.add_argument(
        "--user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    )
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=opts)
    driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    return driver


def _age_to_hours(text: str) -> int:
    t = text.lower().strip()
    if not t or "today" in t or "just" in t or "moment" in t:
        return 1
    if "hour" in t:
        nums = [int(s) for s in t.split() if s.isdigit()]
        return nums[0] if nums else 2
    if "day" in t:
        nums = [int(s) for s in t.split() if s.isdigit()]
        return (nums[0] if nums else 1) * 24
    if "week" in t:
        return 7 * 24
    if "month" in t:
        return 30 * 24
    return 9999


class JobsIEScraper(BaseScraper):
    source_name = "Jobs.ie"

    def fetch_jobs(self, job_titles: list[str], location: str, hours_back: int) -> list[Job]:
        jobs: list[Job] = []
        driver = None

        try:
            driver = _build_driver()
            driver.set_page_load_timeout(20)

            for title in job_titles:
                # Jobs.ie search URL with date sort
                url = (
                    f"https://www.jobs.ie/jobs/?q={quote_plus(title)}"
                    f"&l=Ireland&radius=50&sort=date"
                )
                logger.info(f"Jobs.ie searching: {title}")
                try:
                    driver.get(url)
                except Exception:
                    pass
                time.sleep(3)

                # Check if blocked
                page_text = driver.page_source.lower()
                if "access denied" in page_text or "403" in page_text or "blocked" in page_text:
                    logger.warning(f"Jobs.ie access denied for '{title}'")
                    continue

                soup = BeautifulSoup(driver.page_source, "lxml")

                # Jobs.ie card selectors — inspect common patterns
                cards = (
                    soup.find_all("article", class_=lambda c: c and "job" in c.lower()) or
                    soup.find_all("div", class_=lambda c: c and "job-item" in (c or "")) or
                    soup.find_all("div", class_=lambda c: c and "JobCard" in (c or "")) or
                    soup.find_all("li", class_=lambda c: c and "job" in (c or "").lower()) or
                    soup.find_all("div", attrs={"data-job-id": True})
                )

                # Wider fallback
                if not cards:
                    cards = [el for el in soup.find_all(["article", "div", "li"])
                             if el.get("class") and any(
                                 k in " ".join(el["class"]).lower()
                                 for k in ["result", "listing", "vacancy", "position"]
                             )]

                logger.info(f"Jobs.ie: {len(cards)} cards for '{title}'")

                for card in cards:
                    try:
                        link = card.find("a", href=lambda h: h and (
                            "/job/" in h or "/jobs/" in h or "jobs.ie" in h
                        ))
                        if not link:
                            link = card.find("a", href=True)
                        if not link:
                            continue
                        href = link.get("href", "")
                        job_url = href if href.startswith("http") else f"https://www.jobs.ie{href}"
                        job_id = "jobsie_" + hashlib.md5(job_url.encode()).hexdigest()[:12]

                        title_tag = (
                            card.find("h2") or
                            card.find("h3") or
                            card.find(class_=lambda c: c and "title" in (c or "").lower()) or
                            link
                        )
                        job_title = title_tag.get_text(strip=True) if title_tag else title

                        company_tag = card.find(class_=lambda c: c and any(
                            k in (c or "").lower() for k in ["company", "employer", "recruiter", "org"]
                        ))
                        company = company_tag.get_text(strip=True) if company_tag else "Unknown"

                        loc_tag = card.find(class_=lambda c: c and any(
                            k in (c or "").lower() for k in ["location", "loc ", "place", "area"]
                        ))
                        job_location = loc_tag.get_text(strip=True) if loc_tag else "Ireland"

                        date_tag = card.find("time") or card.find(class_=lambda c: c and any(
                            k in (c or "").lower() for k in ["date", "posted", "age", "when", "time"]
                        ))
                        if date_tag and date_tag.name == "time" and date_tag.get("datetime"):
                            try:
                                posted_at = datetime.fromisoformat(
                                    date_tag["datetime"].replace("Z", "+00:00")
                                )
                                age_hours = int(
                                    (datetime.now(timezone.utc) - posted_at).total_seconds() / 3600
                                )
                            except Exception:
                                age_hours = 24
                        else:
                            age_text = date_tag.get_text(strip=True) if date_tag else ""
                            age_hours = _age_to_hours(age_text)

                        if age_hours > hours_back:
                            continue

                        posted_at_dt = datetime.now(timezone.utc) - timedelta(hours=age_hours)

                        jobs.append(Job(
                            job_id=job_id,
                            title=job_title,
                            company=company,
                            location=job_location,
                            description="",
                            url=job_url,
                            source=self.source_name,
                            posted_at=posted_at_dt,
                            is_remote="remote" in job_location.lower() or "remote" in job_title.lower(),
                            apply_type="external",
                        ))
                    except Exception as e:
                        logger.debug(f"Jobs.ie card parse error: {e}")

                time.sleep(1)

            # Fetch JD for top 10 jobs
            seen: set[str] = set()
            top = []
            for j in jobs:
                if j.url not in seen:
                    seen.add(j.url)
                    top.append(j)
                    if len(top) >= 10:
                        break

            logger.info(f"Jobs.ie: fetching JDs for {len(top)} jobs")
            for job in top:
                try:
                    try:
                        driver.get(job.url)
                    except Exception:
                        pass
                    time.sleep(1.5)
                    soup = BeautifulSoup(driver.page_source, "lxml")
                    desc = (
                        soup.find("div", class_=lambda c: c and "description" in (c or "").lower()) or
                        soup.find("section", class_=lambda c: c and "detail" in (c or "").lower()) or
                        soup.find("div", id=lambda i: i and "description" in (i or "").lower()) or
                        soup.find("div", id=lambda i: i and "job" in (i or "").lower())
                    )
                    if desc:
                        job.description = desc.get_text(separator=" ", strip=True)[:3000]
                except Exception:
                    pass

        except Exception as e:
            logger.error(f"Jobs.ie scraper error: {e}")
        finally:
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass

        logger.info(f"Jobs.ie: {len(jobs)} total jobs found")
        return jobs
