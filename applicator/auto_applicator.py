"""
Auto-applicator using Selenium.
Supports: LinkedIn Easy Apply, Indeed Quick Apply.
All other apply types are marked as manual_required.
"""
import logging
import os
import time
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    NoSuchElementException,
    TimeoutException,
)
from selenium.webdriver import ActionChains
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

from config import config
from models.job import Job

logger = logging.getLogger(__name__)
WAIT = 10


def _build_driver() -> webdriver.Chrome:
    opts = Options()
    # Easy Apply modal requires a real window context — never run headless for applying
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


class LinkedInApplicator:
    def __init__(self, driver: webdriver.Chrome):
        self.driver = driver
        self._logged_in = False

    def login(self):
        if self._logged_in:
            return
        import json
        from pathlib import Path

        # Try to restore the scraper's saved session (same LinkedIn account, no second login)
        cookies_file = Path("linkedin_cookies.json")
        if cookies_file.exists():
            try:
                self.driver.get("https://www.linkedin.com/")
                time.sleep(2)
                for cookie in json.loads(cookies_file.read_text()):
                    try:
                        self.driver.add_cookie(cookie)
                    except Exception:
                        pass
                self.driver.get("https://www.linkedin.com/feed/")
                time.sleep(3)
                url = self.driver.current_url
                if any(x in url for x in ("feed", "mynetwork", "jobs", "dashboard")):
                    self._logged_in = True
                    logger.info("LinkedIn session restored from saved cookies")
                    return
                logger.info("Saved cookies expired — falling back to password login")
            except Exception as e:
                logger.debug(f"Cookie restore failed: {e}")

        # Password login fallback
        self.driver.get("https://www.linkedin.com/login")
        time.sleep(3)
        for inp in self.driver.find_elements(By.CSS_SELECTOR, "input[type='email']"):
            if inp.is_displayed() and inp.is_enabled():
                inp.clear()
                inp.send_keys(config.LINKEDIN_EMAIL)
                break
        time.sleep(0.5)
        for inp in self.driver.find_elements(By.CSS_SELECTOR, "input[type='password']"):
            if inp.is_displayed() and inp.is_enabled():
                inp.send_keys(config.LINKEDIN_PASSWORD)
                break
        time.sleep(0.5)
        sign_in_btns = self.driver.find_elements(By.XPATH, "//button[normalize-space()='Sign in']")
        clicked = False
        for btn in sign_in_btns:
            try:
                if btn.is_displayed() and btn.is_enabled():
                    btn.click()
                    clicked = True
                    break
            except Exception:
                continue
        if not clicked:
            self.driver.execute_script(
                "document.querySelector(\"input[type='password']\").form.submit()"
            )
        time.sleep(5)
        # Warm up session on feed before navigating to jobs
        self.driver.get("https://www.linkedin.com/feed/")
        time.sleep(2)
        url = self.driver.current_url
        if any(x in url for x in ("feed", "mynetwork", "jobs", "dashboard")):
            self._logged_in = True
            logger.info("LinkedIn login successful")
        elif "checkpoint" in url or "challenge" in url:
            raise RuntimeError(
                "LinkedIn security challenge detected — open Chrome manually, "
                "complete the challenge, then retry"
            )
        elif "login" not in url and "uas/login" not in url:
            self._logged_in = True
            logger.info(f"LinkedIn login OK, URL: {url}")
        else:
            raise RuntimeError("LinkedIn login failed — check LINKEDIN_EMAIL / LINKEDIN_PASSWORD in .env")

    def _find_easy_apply_button(self):
        """Try multiple selectors to locate the LinkedIn Easy Apply button."""
        selectors = [
            (By.XPATH, "//button[contains(@aria-label,'Easy Apply')]"),
            (By.XPATH, "//button[.//span[normalize-space()='Easy Apply']]"),
            (By.XPATH, "//button[normalize-space()='Easy Apply']"),
            (By.CSS_SELECTOR, "button.jobs-apply-button"),
            (By.CSS_SELECTOR, ".jobs-apply-button--top-card"),
            (By.XPATH, "//div[contains(@class,'jobs-s-apply')]//button"),
            (By.XPATH, "//button[contains(@class,'jobs-apply-button')]"),
        ]
        for by, sel in selectors:
            try:
                btn = WebDriverWait(self.driver, 4).until(
                    EC.element_to_be_clickable((by, sel))
                )
                return btn
            except (TimeoutException, Exception):
                continue
        # JS fallback: scan all buttons for "Easy Apply" text
        try:
            btn = self.driver.execute_script(
                "return Array.from(document.querySelectorAll('button'))"
                ".find(b => b.innerText.trim().includes('Easy Apply'));"
            )
            if btn and btn.is_displayed():
                return btn
        except Exception:
            pass
        return None

    def _navigate_to_job(self, job: Job):
        """
        Navigate directly to the /jobs/view/ URL — this is the same URL the
        scraper visited when it verified the Easy Apply button exists. Using
        currentJobId in a search URL causes LinkedIn to show a different job
        in the right panel when its search filters don't match the target job.
        """
        self.driver.get(job.url)
        time.sleep(3)
        # If redirected to login, handle that in the caller
        if "/jobs/view/" not in self.driver.current_url and "linkedin.com/login" not in self.driver.current_url:
            # LinkedIn sometimes redirects to search — try once more
            self.driver.get(job.url)
            time.sleep(3)

    def apply(self, job: Job, resume_path: Path) -> bool:
        """Returns True if application submitted successfully."""
        self.login()
        self._navigate_to_job(job)

        # Re-check session after navigation
        if "linkedin.com/login" in self.driver.current_url or "uas/login" in self.driver.current_url:
            logger.warning("LinkedIn session lost mid-apply — re-logging in")
            self._logged_in = False
            self.login()
            self._navigate_to_job(job)

        # Wait for the job details panel to render
        try:
            WebDriverWait(self.driver, 10).until(
                EC.presence_of_element_located((By.CSS_SELECTOR,
                    ".jobs-details, .job-view-layout, .jobs-search__job-details--wrapper, h1"))
            )
        except TimeoutException:
            pass

        # Scroll to trigger lazy-loaded elements
        self.driver.execute_script("window.scrollTo(0, 400)")
        time.sleep(0.5)
        self.driver.execute_script("window.scrollTo(0, 0)")
        time.sleep(0.5)

        easy_apply_btn = self._find_easy_apply_button()
        if not easy_apply_btn:
            # Save screenshot + log page buttons for diagnosis
            try:
                ss_path = f"output/debug_{job.job_id}.png"
                self.driver.save_screenshot(ss_path)
                logger.info(f"Debug screenshot: {ss_path}")
            except Exception:
                pass
            try:
                btns = self.driver.execute_script(
                    "return Array.from(document.querySelectorAll('button'))"
                    ".map(b => (b.textContent||'').trim()).filter(t=>t.length>0).slice(0,20);"
                )
                logger.info(f"Buttons on page: {btns}")
            except Exception as e:
                logger.info(f"Could not read page buttons: {e}")
            logger.info(
                f"No Easy Apply button found for: {job.title} | URL: {self.driver.current_url}"
            )
            return False

        # Use ActionChains for human-like mouse movement to the button
        try:
            ActionChains(self.driver).move_to_element(easy_apply_btn).pause(0.3).click().perform()
        except Exception:
            try:
                easy_apply_btn.click()
            except ElementClickInterceptedException:
                self.driver.execute_script("arguments[0].click()", easy_apply_btn)
        time.sleep(1.5)

        # Upload resume if a file input exists on the first modal screen
        try:
            file_input = self.driver.find_element(By.CSS_SELECTOR, "input[type='file']")
            file_input.send_keys(str(resume_path.resolve()))
            time.sleep(1)
        except NoSuchElementException:
            pass

        # Walk through multi-step modal (Next → Next → Review → Submit)
        max_steps = 10
        for step in range(max_steps):
            time.sleep(1.5)  # wait for each step to render
            # Screenshot first step for diagnosis
            if step == 0:
                try:
                    ss = f"output/modal_{job.job_id}_step0.png"
                    self.driver.save_screenshot(ss)
                    logger.info(f"Modal step 0 screenshot: {ss}")
                except Exception:
                    pass
            self._fill_modal_fields()
            if self._click_button(["Submit application", "Submit"]):
                time.sleep(2)
                logger.info(f"LinkedIn Easy Apply submitted: {job.title} @ {job.company}")
                return True
            clicked = self._click_button(["Next", "Review your application", "Continue", "Review"])
            if not clicked:
                # Try enabling and clicking a disabled Next button
                try:
                    disabled_btn = self.driver.find_element(
                        By.XPATH,
                        "//button[contains(@class,'artdeco-button--primary') and @disabled]"
                    )
                    logger.debug(f"Step {step}: Next button is disabled — required fields may be unfilled")
                    try:
                        ss = f"output/modal_step{step}_{job.job_id}.png"
                        self.driver.save_screenshot(ss)
                        logger.info(f"Modal screenshot: {ss}")
                    except Exception:
                        pass
                except NoSuchElementException:
                    pass
                logger.debug(f"No navigation button found at step {step}")
                break

        # Dismiss modal if submission failed
        self._click_button(["Dismiss", "Cancel"])
        return False

    def _fill_modal_fields(self):
        """Fill all visible form fields in the Easy Apply modal."""
        try:
            # Text inputs
            for inp in self.driver.find_elements(
                By.CSS_SELECTOR, "input:not([type='file']):not([type='hidden']):not([type='radio']):not([type='checkbox'])"
            ):
                try:
                    if not inp.is_displayed():
                        continue
                    if inp.get_attribute("value"):
                        continue
                    label = (inp.get_attribute("aria-label") or
                             inp.get_attribute("placeholder") or
                             self._label_for(inp) or "")
                    value = self._guess_value(label)
                    if value:
                        inp.clear()
                        inp.send_keys(value)
                except Exception:
                    pass

            # Select / dropdown fields
            from selenium.webdriver.support.ui import Select
            for sel_el in self.driver.find_elements(By.CSS_SELECTOR, "select"):
                try:
                    if not sel_el.is_displayed():
                        continue
                    sel = Select(sel_el)
                    if sel.first_selected_option.get_attribute("value"):
                        continue  # already has a selection
                    # Pick "Yes" if available, otherwise first non-empty option
                    opts = [o for o in sel.options if o.get_attribute("value")]
                    yes_opt = next((o for o in opts if "yes" in o.text.lower()), None)
                    if yes_opt:
                        sel.select_by_visible_text(yes_opt.text)
                    elif opts:
                        sel.select_by_index(1)
                except Exception:
                    pass

            # Radio buttons — pick "Yes" when available, else first option per group
            radios = self.driver.find_elements(By.CSS_SELECTOR, "input[type='radio']")
            seen_names: set = set()
            for radio in radios:
                try:
                    if not radio.is_displayed():
                        continue
                    name = radio.get_attribute("name") or ""
                    if name in seen_names:
                        continue
                    label_text = self._label_for(radio).lower()
                    if "yes" in label_text:
                        self.driver.execute_script("arguments[0].click()", radio)
                        seen_names.add(name)
                    elif name not in seen_names:
                        # Select first visible radio in the group
                        group = self.driver.find_elements(By.CSS_SELECTOR, f"input[type='radio'][name='{name}']")
                        if group:
                            self.driver.execute_script("arguments[0].click()", group[0])
                            seen_names.add(name)
                except Exception:
                    pass

            # Textareas (cover letter, additional info)
            for ta in self.driver.find_elements(By.CSS_SELECTOR, "textarea"):
                try:
                    if not ta.is_displayed():
                        continue
                    if ta.get_attribute("value"):
                        continue
                    ta.send_keys("I am excited about this opportunity and believe my skills are a great match.")
                except Exception:
                    pass

        except Exception:
            pass

    def _label_for(self, element) -> str:
        """Find the label text associated with a form element."""
        try:
            elem_id = element.get_attribute("id")
            if elem_id:
                lbl = self.driver.find_element(By.CSS_SELECTOR, f"label[for='{elem_id}']")
                return lbl.text.strip()
        except Exception:
            pass
        try:
            return element.find_element(By.XPATH, "ancestor::label").text.strip()
        except Exception:
            pass
        return ""

    def _fill_visible_inputs(self):
        self._fill_modal_fields()

    def _guess_value(self, label: str) -> str:
        label = label.lower()
        if "phone" in label or "mobile" in label:
            return config.APPLICANT_PHONE
        if "email" in label:
            return config.APPLICANT_EMAIL
        if "city" in label or "location" in label:
            return config.APPLICANT_LOCATION
        if "first name" in label:
            return config.APPLICANT_NAME.split()[0] if config.APPLICANT_NAME else ""
        if "last name" in label:
            parts = config.APPLICANT_NAME.split()
            return parts[-1] if len(parts) > 1 else ""
        if "name" in label:
            return config.APPLICANT_NAME
        if "year" in label or "experience" in label:
            return "3"
        return ""

    def _click_button(self, labels: list[str]) -> bool:
        for label in labels:
            # Try multiple XPath strategies per label
            xpaths = [
                f"//button[normalize-space()='{label}']",
                f"//button[contains(normalize-space(),'{label}')]",
                f"//span[normalize-space()='{label}']/ancestor::button",
                f"//button[contains(@aria-label,'{label}')]",
                f"//button[.//span[contains(normalize-space(),'{label}')]]",
            ]
            for xpath in xpaths:
                try:
                    btns = self.driver.find_elements(By.XPATH, xpath)
                    for btn in btns:
                        if not btn.is_displayed():
                            continue
                        try:
                            ActionChains(self.driver).move_to_element(btn).pause(0.2).click().perform()
                        except Exception:
                            try:
                                btn.click()
                            except ElementClickInterceptedException:
                                self.driver.execute_script("arguments[0].click()", btn)
                        time.sleep(0.5)
                        return True
                except Exception:
                    continue
        return False


class IndeedApplicator:
    def __init__(self, driver: webdriver.Chrome):
        self.driver = driver
        self._logged_in = False

    def login(self):
        if self._logged_in:
            return
        if not config.INDEED_EMAIL:
            raise RuntimeError("INDEED_EMAIL not configured")

        from datetime import datetime, timezone
        login_triggered_at = datetime.now(timezone.utc)

        self.driver.get("https://secure.indeed.com/auth")
        wait = WebDriverWait(self.driver, WAIT)

        # Enter email
        try:
            email_input = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='email'], input[name='__email']")))
        except TimeoutException:
            email_input = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "input")))
        email_input.clear()
        email_input.send_keys(config.INDEED_EMAIL)
        email_input.send_keys(Keys.RETURN)
        time.sleep(3)

        # Check if OTP/email-verification page appeared
        page_src = self.driver.page_source.lower()
        if "check your email" in page_src or "verify" in page_src or "code" in page_src:
            logger.info("Indeed sent OTP to Gmail — fetching it automatically...")
            otp_result = self._get_otp_from_gmail(login_triggered_at)

            if "link" in otp_result:
                # Magic link — navigate directly
                logger.info("Using Indeed magic sign-in link from Gmail")
                self.driver.get(otp_result["link"])
                time.sleep(4)
                self._logged_in = True
                logger.info("Indeed login via magic link successful")
                return

            if "otp" in otp_result:
                otp_code = otp_result["otp"]
                logger.info(f"Entering Indeed OTP: {otp_code}")
                try:
                    otp_input = WebDriverWait(self.driver, 10).until(
                        EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='text'], input[name='code'], input[autocomplete='one-time-code']"))
                    )
                    otp_input.clear()
                    otp_input.send_keys(otp_code)
                    otp_input.send_keys(Keys.RETURN)
                    time.sleep(3)
                    self._logged_in = True
                    logger.info("Indeed OTP login successful")
                    return
                except Exception as e:
                    logger.error(f"Failed to enter Indeed OTP: {e}")
                    raise RuntimeError("Indeed OTP entry failed")

            raise RuntimeError("Could not retrieve Indeed OTP from Gmail — set GMAIL_APP_PASSWORD in .env")

        # Password flow (no OTP required)
        try:
            pwd = WebDriverWait(self.driver, 5).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='password']"))
            )
            if config.INDEED_PASSWORD:
                pwd.send_keys(config.INDEED_PASSWORD)
                pwd.send_keys(Keys.RETURN)
            time.sleep(3)
            self._logged_in = True
            logger.info("Indeed login successful")
        except TimeoutException:
            if "dashboard" in self.driver.current_url or "myjobs" in self.driver.current_url:
                self._logged_in = True
            else:
                raise RuntimeError("Indeed login failed — check credentials")

    def _get_otp_from_gmail(self, triggered_at) -> dict:
        gmail_app_password = config.__class__.__dict__.get("GMAIL_APP_PASSWORD") or \
                             __import__("os").getenv("GMAIL_APP_PASSWORD", "")
        if not gmail_app_password:
            logger.warning("GMAIL_APP_PASSWORD not set — cannot auto-read Indeed OTP")
            return {}
        from utils.gmail_otp import wait_for_indeed_otp
        return wait_for_indeed_otp(config.INDEED_EMAIL, gmail_app_password, triggered_at)

    def apply(self, job: Job, resume_path: Path) -> bool:
        self.login()
        self.driver.get(job.url)
        wait = WebDriverWait(self.driver, WAIT)
        time.sleep(2)

        try:
            apply_btn = wait.until(EC.element_to_be_clickable(
                (By.XPATH, "//button[contains(@id,'indeedApply') or contains(.,'Apply now') or contains(.,'Apply on')]")
            ))
            apply_btn.click()
            time.sleep(2)
        except TimeoutException:
            logger.info(f"No Quick Apply button for: {job.title}")
            return False

        # Handle Indeed application flow (may open new window/tab)
        if len(self.driver.window_handles) > 1:
            self.driver.switch_to.window(self.driver.window_handles[-1])

        max_steps = 6
        for _ in range(max_steps):
            self._fill_form_fields()
            if self._click_submit():
                logger.info(f"Indeed Quick Apply submitted: {job.title} @ {job.company}")
                return True
            if not self._click_continue():
                break
            time.sleep(1)

        return False

    def _fill_form_fields(self):
        field_map = {
            "phone": config.APPLICANT_PHONE,
            "email": config.APPLICANT_EMAIL,
            "city": config.APPLICANT_LOCATION,
            "name": config.APPLICANT_NAME,
        }
        try:
            inputs = self.driver.find_elements(By.CSS_SELECTOR, "input:not([type='hidden']):not([type='file'])")
            for inp in inputs:
                if inp.get_attribute("value"):
                    continue
                placeholder = (inp.get_attribute("placeholder") or "").lower()
                for key, value in field_map.items():
                    if key in placeholder:
                        inp.send_keys(value)
                        break
        except Exception:
            pass

    def _click_submit(self) -> bool:
        for xpath in [
            "//button[@type='submit' and contains(.,'Submit')]",
            "//button[contains(.,'Submit your application')]",
        ]:
            try:
                self.driver.find_element(By.XPATH, xpath).click()
                time.sleep(1)
                return True
            except NoSuchElementException:
                continue
        return False

    def _click_continue(self) -> bool:
        for xpath in [
            "//button[@type='submit' and contains(.,'Continue')]",
            "//button[contains(.,'Next')]",
        ]:
            try:
                self.driver.find_element(By.XPATH, xpath).click()
                time.sleep(0.5)
                return True
            except NoSuchElementException:
                continue
        return False


class AutoApplicator:
    """Orchestrates application across LinkedIn and Indeed. Reuses a single browser session."""

    def __init__(self, linkedin_driver=None):
        # Accept an already-authenticated LinkedIn driver (from the scraper) to avoid
        # a second login that would trigger LinkedIn's security challenge
        self._driver: webdriver.Chrome | None = linkedin_driver
        self._owned_driver = linkedin_driver is None  # only quit if we created it
        self._linkedin: LinkedInApplicator | None = (
            LinkedInApplicator(linkedin_driver) if linkedin_driver else None
        )
        self._indeed: IndeedApplicator | None = None
        if linkedin_driver:
            # Mark the reused session as already logged in
            self._linkedin._logged_in = True
            logger.info("AutoApplicator reusing LinkedIn scraper session — no second login needed")

    def _init_driver(self):
        if self._driver is None:
            self._driver = _build_driver()
            self._owned_driver = True
            self._linkedin = LinkedInApplicator(self._driver)
            self._indeed = IndeedApplicator(self._driver)

    def _reset_driver(self):
        """Tear down and recreate the browser (e.g. after window-closed crash)."""
        try:
            if self._driver:
                self._driver.quit()
        except Exception:
            pass
        self._driver = None
        self._linkedin = None
        self._indeed = None
        self._init_driver()

    def apply(self, job: Job, resume_path: Path) -> tuple[bool, str]:
        """
        Returns (success: bool, error_message: str).
        Marks external-only jobs as manual_required.
        """
        from selenium.common.exceptions import WebDriverException

        if job.apply_type == "external":
            return False, "manual_required"

        self._init_driver()
        try:
            if "linkedin.com" in job.url:
                success = self._linkedin.apply(job, resume_path)
            elif "indeed.com" in job.url or job.apply_type == "quick_apply":
                success = self._indeed.apply(job, resume_path)
            else:
                return False, "manual_required"
            return success, "" if success else "application_flow_incomplete"
        except WebDriverException as e:
            err = str(e)
            if "no such window" in err or "target window already closed" in err or "web view not found" in err:
                logger.warning(f"Browser window closed unexpectedly — reinitializing driver")
                self._reset_driver()
                return False, "browser_window_closed"
            logger.error(f"Apply failed for {job.job_id}: {e}")
            return False, err
        except Exception as e:
            logger.error(f"Apply failed for {job.job_id}: {e}")
            return False, str(e)

    def quit(self):
        if self._driver and self._owned_driver:
            try:
                self._driver.quit()
            except Exception:
                pass
        self._driver = None
