"""
LinkedIn job scraper — logs in with Selenium and fetches Easy Apply jobs.
Returns jobs with apply_type='easy_apply' so the auto-applicator can act on them.
"""
import hashlib
import json
import logging
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import NoSuchElementException, TimeoutException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

from config import config
from models.job import Job
from scrapers.base_scraper import BaseScraper
from scrapers.utils import is_relevant

logger = logging.getLogger(__name__)
WAIT = 12


def _build_driver() -> webdriver.Chrome:
    opts = Options()
    # Non-headless so LinkedIn doesn't detect and block the session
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
    driver.execute_script(
        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
    )
    return driver


def _click_visible(elements) -> bool:
    for el in elements:
        try:
            if el.is_displayed() and el.is_enabled():
                el.click()
                return True
        except Exception:
            continue
    return False


def _linkedin_login(driver: webdriver.Chrome) -> bool:
    if not config.LINKEDIN_EMAIL or not config.LINKEDIN_PASSWORD:
        logger.warning("LinkedIn credentials not set — skipping LinkedIn scraper.")
        return False

    # Try restoring a saved session first (avoids triggering security challenges from repeated logins)
    cookies_file = Path("linkedin_cookies.json")
    if cookies_file.exists():
        try:
            driver.get("https://www.linkedin.com/")
            time.sleep(2)
            for cookie in json.loads(cookies_file.read_text()):
                try:
                    driver.add_cookie(cookie)
                except Exception:
                    pass
            driver.get("https://www.linkedin.com/feed/")
            time.sleep(3)
            if any(x in driver.current_url for x in ("feed", "mynetwork", "jobs", "dashboard")):
                logger.info("LinkedIn scraper: session restored from saved cookies")
                return True
            logger.info("LinkedIn cookies expired — falling back to password login")
        except Exception as e:
            logger.debug(f"LinkedIn cookie restore failed: {e}")

    try:
        driver.get("https://www.linkedin.com/login")
        time.sleep(3)

        # Enter email into the visible input (LinkedIn renders two forms: desktop + mobile)
        email_inputs = driver.find_elements(By.CSS_SELECTOR, "input[type='email']")
        for inp in email_inputs:
            if inp.is_displayed() and inp.is_enabled():
                inp.clear()
                inp.send_keys(config.LINKEDIN_EMAIL)
                break
        time.sleep(0.5)

        pwd_inputs = driver.find_elements(By.CSS_SELECTOR, "input[type='password']")
        for inp in pwd_inputs:
            if inp.is_displayed() and inp.is_enabled():
                inp.send_keys(config.LINKEDIN_PASSWORD)
                break
        time.sleep(0.5)

        # LinkedIn uses type="button" (not type="submit") for Sign in
        sign_in_btns = driver.find_elements(
            By.XPATH, "//button[normalize-space()='Sign in']"
        )
        if not _click_visible(sign_in_btns):
            # Fallback: submit the form via JS
            driver.execute_script(
                "document.querySelector(\"input[type='password']\").form.submit()"
            )
        time.sleep(5)

        url = driver.current_url
        if any(x in url for x in ("feed", "mynetwork", "jobs", "dashboard")):
            logger.info("LinkedIn login successful")
            try:
                Path("linkedin_cookies.json").write_text(json.dumps(driver.get_cookies()))
            except Exception:
                pass
            return True
        if "checkpoint" in url or "challenge" in url:
            logger.warning("LinkedIn security challenge detected")
            return False
        if "login" not in url:
            logger.info(f"LinkedIn login OK, URL: {url}")
            return True
        logger.warning(f"LinkedIn still on login page, URL: {url}")
        return False
    except Exception as e:
        logger.error(f"LinkedIn login failed: {e}")
        return False


def _posted_hours_ago(text: str) -> int:
    text = text.lower().strip()
    if not text or "just now" in text or "seconds" in text or "minute" in text:
        return 1
    if "hour" in text:
        nums = [int(s) for s in text.split() if s.isdigit()]
        return nums[0] if nums else 1
    if "day" in text:
        nums = [int(s) for s in text.split() if s.isdigit()]
        return (nums[0] if nums else 1) * 24
    if "week" in text:
        return 7 * 24
    return 9999


class LinkedInScraper(BaseScraper):
    source_name = "LinkedIn"

    def __init__(self):
        self.driver: webdriver.Chrome | None = None  # kept alive for applicator reuse

    def quit(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None

    def fetch_jobs(self, job_titles: list[str], location: str, hours_back: int) -> list[Job]:
        if not config.LINKEDIN_EMAIL or not config.LINKEDIN_PASSWORD:
            logger.warning("LinkedIn credentials not configured — skipping.")
            return []

        jobs: list[Job] = []
        driver = None

        try:
            driver = _build_driver()
            self.driver = driver  # expose for applicator reuse
            if not _linkedin_login(driver):
                return jobs

            for title in job_titles:
                # f_TPR=r86400 = past 24h, r604800 = past week
                time_filter = "r86400" if hours_back <= 24 else "r172800"
                # f_LF=f_AL = Easy Apply only
                search_url = (
                    f"https://www.linkedin.com/jobs/search/"
                    f"?keywords={title.replace(' ', '%20')}"
                    f"&location={location.replace(' ', '%20')}"
                    f"&f_TPR={time_filter}"
                    f"&f_LF=f_AL"   # Easy Apply filter
                    f"&sortBy=DD"   # Sort by date
                )
                logger.info(f"LinkedIn searching: {title}")
                driver.set_page_load_timeout(15)
                try:
                    driver.get(search_url)
                except Exception:
                    pass
                time.sleep(1.5)

                driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                time.sleep(0.5)

                from bs4 import BeautifulSoup
                soup = BeautifulSoup(driver.page_source, "lxml")

                job_cards = soup.find_all("li", {"class": lambda c: c and "jobs-search-results__list-item" in c})
                if not job_cards:
                    job_cards = soup.find_all("div", {"class": lambda c: c and "job-card-container" in c})

                logger.info(f"LinkedIn found {len(job_cards)} cards for '{title}'")

                for card in job_cards:
                    try:
                        # Job link & ID
                        link = card.find("a", href=lambda h: h and "/jobs/view/" in h)
                        if not link:
                            continue
                        href = link.get("href", "")
                        job_num = href.split("/jobs/view/")[1].split("/")[0].split("?")[0]
                        job_id = f"li_{job_num}"
                        job_url = f"https://www.linkedin.com/jobs/view/{job_num}/"

                        # Title — find the innermost text-bearing element to avoid duplication
                        title_tag = (
                            card.find("span", {"class": lambda c: c and "job-card-list__title" in c}) or
                            card.find("strong") or
                            card.find("a", {"class": lambda c: c and "job-card-list__title" in c}) or
                            link
                        )
                        # Strip duplicated text (e.g. "Full Stack EngineerFull Stack Engineer")
                        raw_title = title_tag.get_text(strip=True) if title_tag else title
                        mid = len(raw_title) // 2
                        job_title = raw_title[:mid] if raw_title[:mid] == raw_title[mid:] else raw_title

                        # Company
                        company_tag = card.find(
                            attrs={"class": lambda c: c and "job-card-container__company-name" in c}
                        ) or card.find(
                            attrs={"class": lambda c: c and "artdeco-entity-lockup__subtitle" in c}
                        )
                        company = company_tag.get_text(strip=True) if company_tag else "Unknown"

                        # Location
                        loc_tag = card.find(
                            attrs={"class": lambda c: c and "job-card-container__metadata-item" in c}
                        )
                        job_location = loc_tag.get_text(strip=True) if loc_tag else location

                        # Posted time
                        time_tag = card.find("time") or card.find(
                            attrs={"class": lambda c: c and "job-card-container__listed-status" in c}
                        )
                        age_text = time_tag.get("datetime", "") if time_tag and time_tag.name == "time" else (
                            time_tag.get_text(strip=True) if time_tag else ""
                        )
                        # LinkedIn time tags use ISO datetime; fall back to text
                        if "T" in age_text:
                            try:
                                posted_at = datetime.fromisoformat(age_text.replace("Z", "+00:00"))
                            except Exception:
                                posted_at = datetime.now(timezone.utc) - timedelta(hours=6)
                        else:
                            hours_ago = _posted_hours_ago(age_text)
                            if hours_ago > hours_back:
                                continue
                            posted_at = datetime.now(timezone.utc) - timedelta(hours=hours_ago)

                        if posted_at.tzinfo and posted_at < datetime.now(timezone.utc) - timedelta(hours=hours_back):
                            continue

                        # Drop cards that LinkedIn returned but don't match any target role
                        if not any(is_relevant(job_title, t) for t in job_titles):
                            logger.debug(f"LinkedIn: filtered out irrelevant role '{job_title}'")
                            continue

                        jobs.append(Job(
                            job_id=job_id,
                            title=job_title,
                            company=company,
                            location=job_location,
                            description="",  # fetched below
                            url=job_url,
                            source=self.source_name,
                            posted_at=posted_at,
                            is_remote="remote" in job_location.lower() or "remote" in job_title.lower(),
                            apply_type="external",  # verified below; f_LF=f_AL has false positives
                        ))
                    except Exception as e:
                        logger.debug(f"Error parsing LinkedIn card: {e}")

                time.sleep(1)

            # Deduplicate jobs by URL
            seen_urls: set[str] = set()
            unique_jobs = []
            for job in jobs:
                if job.url not in seen_urls:
                    seen_urls.add(job.url)
                    unique_jobs.append(job)

            # Verify ALL unique jobs for Easy Apply and fetch JD (cap at 20 to avoid timeout)
            verify_jobs = unique_jobs[:20]
            logger.info(f"Verifying {len(verify_jobs)} LinkedIn jobs for Easy Apply button...")
            driver.set_page_load_timeout(10)
            jd_fetched = 0
            for job in verify_jobs:
                try:
                    try:
                        driver.get(job.url)
                    except Exception:
                        pass
                    time.sleep(1.5)
                    from bs4 import BeautifulSoup as BS
                    page_src = driver.page_source
                    soup = BS(page_src, "lxml")

                    # Confirm Easy Apply button actually exists on this page
                    if "Easy Apply" in page_src:
                        job.apply_type = "easy_apply"

                    # Fetch JD for first 5 confirmed Easy Apply jobs
                    if job.apply_type == "easy_apply" and jd_fetched < 5:
                        desc_div = (
                            soup.find("div", {"class": lambda c: c and "jobs-description__content" in c}) or
                            soup.find("div", {"class": lambda c: c and "jobs-box__html-content" in c}) or
                            soup.find("div", id="job-details")
                        )
                        if desc_div:
                            job.description = desc_div.get_text(separator=" ", strip=True)
                        jd_fetched += 1
                except Exception as e:
                    logger.debug(f"Could not verify LinkedIn job {job.job_id}: {e}")

            logger.info("LinkedIn scraper done — keeping browser open for applicator reuse")

        except Exception as e:
            logger.error(f"LinkedIn scraper error: {e}")
            # On failure, quit the driver (can't reuse a broken session)
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass
            self.driver = None

        easy_apply_count = sum(1 for j in jobs if j.apply_type == "easy_apply")
        logger.info(f"LinkedIn: found {easy_apply_count} verified Easy Apply jobs (out of {len(jobs)} total)")
        return jobs
