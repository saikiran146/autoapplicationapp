"""
Indeed job scraper using Selenium (headless Chrome).
Plain requests get 403'd by Indeed's bot protection — Selenium bypasses this.
"""
import hashlib
import logging
import time
from datetime import datetime, timezone, timedelta

from selenium import webdriver
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

from models.job import Job
from scrapers.base_scraper import BaseScraper

logger = logging.getLogger(__name__)


def _build_driver() -> webdriver.Chrome:
    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--window-size=1920,1080")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_argument("--user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=opts)
    driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    return driver


class IndeedScraper(BaseScraper):
    source_name = "Indeed"

    def _age_to_hours(self, age_text: str) -> int:
        age_text = age_text.lower().strip()
        if not age_text or "just" in age_text or "today" in age_text or "active" in age_text:
            return 1
        if "hour" in age_text:
            nums = [int(s) for s in age_text.split() if s.isdigit()]
            return nums[0] if nums else 1
        if "day" in age_text:
            nums = [int(s) for s in age_text.split() if s.isdigit()]
            return (nums[0] if nums else 1) * 24
        return 9999

    def fetch_jobs(self, job_titles: list[str], location: str, hours_back: int) -> list[Job]:
        jobs: list[Job] = []
        driver = None

        try:
            driver = _build_driver()

            for title in job_titles:
                start = 0
                while start < 60:
                    url = (
                        f"https://www.indeed.com/jobs?q={title.replace(' ', '+')}"
                        f"&l={location.replace(' ', '+')}&sort=date&fromage={max(1, hours_back // 24) + 1}"
                        f"&start={start}"
                    )
                    try:
                        driver.get(url)
                        time.sleep(2)
                        WebDriverWait(driver, 10).until(
                            EC.presence_of_element_located((By.CSS_SELECTOR, "[class*='job_seen_beacon'], [class*='resultContent']"))
                        )
                    except TimeoutException:
                        logger.debug(f"Indeed page timeout or no results for '{title}' start={start}")
                        break

                    from bs4 import BeautifulSoup
                    soup = BeautifulSoup(driver.page_source, "lxml")

                    cards = soup.find_all("div", {"class": lambda c: c and "job_seen_beacon" in c})
                    if not cards:
                        cards = soup.find_all("td", {"class": "resultContent"})
                    if not cards:
                        break

                    found_old = False
                    for card in cards:
                        try:
                            link_tag = card.find("a", href=True)
                            href = link_tag["href"] if link_tag else ""
                            jk = href.split("jk=")[1].split("&")[0] if "jk=" in href else \
                                hashlib.md5(href.encode()).hexdigest()[:12]
                            job_id = f"ind_{jk}"

                            title_tag = (
                                card.find("span", {"id": lambda x: x and x.startswith("jobTitle")}) or
                                card.find("h2", {"class": lambda c: c and "jobTitle" in c})
                            )
                            job_title = title_tag.get_text(strip=True) if title_tag else title

                            company_tag = (
                                card.find("span", {"data-testid": "company-name"}) or
                                card.find("span", {"class": lambda c: c and "companyName" in c})
                            )
                            company = company_tag.get_text(strip=True) if company_tag else "Unknown"

                            loc_tag = (
                                card.find("div", {"data-testid": "text-location"}) or
                                card.find("div", {"class": lambda c: c and "companyLocation" in c})
                            )
                            job_location = loc_tag.get_text(strip=True) if loc_tag else location

                            date_tag = (
                                card.find("span", {"data-testid": "myJobsStateDate"}) or
                                card.find("span", {"class": lambda c: c and "date" in (c or "").lower()})
                            )
                            age_text = date_tag.get_text(strip=True) if date_tag else ""
                            age_hours = self._age_to_hours(age_text)
                            if age_hours > hours_back:
                                found_old = True
                                continue
                            posted_at = datetime.now(timezone.utc) - timedelta(hours=age_hours)

                            apply_type = "quick_apply" if card.find(
                                string=lambda t: t and "easily apply" in t.lower()
                            ) else "external"

                            jobs.append(Job(
                                job_id=job_id,
                                title=job_title,
                                company=company,
                                location=job_location,
                                description="",
                                url=f"https://www.indeed.com/viewjob?jk={jk}",
                                source=self.source_name,
                                posted_at=posted_at,
                                is_remote="remote" in job_location.lower() or "remote" in job_title.lower(),
                                apply_type=apply_type,
                            ))
                        except Exception as e:
                            logger.debug(f"Error parsing Indeed card: {e}")

                    if found_old:
                        break
                    start += 10
                    time.sleep(2)

            # Fetch JD text for first 20 jobs
            for job in jobs[:20]:
                if not job.description and job.job_id.startswith("ind_"):
                    try:
                        jk = job.job_id.replace("ind_", "")
                        driver.get(f"https://www.indeed.com/viewjob?jk={jk}")
                        time.sleep(1.5)
                        from bs4 import BeautifulSoup as BS
                        soup = BS(driver.page_source, "lxml")
                        desc = soup.find("div", id="jobDescriptionText") or \
                               soup.find("div", {"class": lambda c: c and "jobsearch-jobDescriptionText" in c})
                        job.description = desc.get_text(separator=" ", strip=True) if desc else ""
                    except Exception:
                        pass

        except Exception as e:
            logger.error(f"Indeed scraper failed: {e}")
        finally:
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass

        logger.info(f"Indeed: found {len(jobs)} matching jobs")
        return jobs
