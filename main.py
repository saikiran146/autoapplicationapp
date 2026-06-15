"""
Auto Job Application Engine
────────────────────────────
Usage:
    python main.py                  # Run once (fetch → score → apply → report)
    python main.py --dry-run        # Fetch & score only, no actual applications
    python main.py --report-only    # Regenerate today's Excel report
    python main.py --schedule       # Run daily at 08:00 AM
"""
import argparse
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import schedule

from ats import resume_modifier, scorer
from ats import visa_scorer
from ats import cover_letter as cover_letter_gen
from config import config
from db.database import db
from models.job import Job
from reporter import excel_reporter, email_reporter
from scrapers.glassdoor_scraper import GlassdoorScraper
from scrapers.google_jobs_scraper import GoogleJobsScraper
from scrapers.indeed_ie_scraper import IndeedIEScraper
from scrapers.linkedin_scraper import LinkedInScraper

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("autojob.log"),
    ],
)
logger = logging.getLogger("main")

SCRAPERS = [
    GoogleJobsScraper(),   # LinkedIn Ireland — via jobspy
    IndeedIEScraper(),     # Indeed Ireland — via jobspy
    GlassdoorScraper(),    # Glassdoor Ireland — via jobspy
    LinkedInScraper(),     # LinkedIn Easy Apply — auto-applied via Selenium
]


def validate_config():
    errors = []
    if not config.RESUME_PATH.exists():
        errors.append(f"Resume not found: {config.RESUME_PATH}. Place your resume in the resume/ folder.")
    if not config.ANTHROPIC_API_KEY:
        logger.warning("ANTHROPIC_API_KEY not set — falling back to keyword-only ATS scoring.")
    if errors:
        for e in errors:
            logger.error(e)
        sys.exit(1)


def fetch_all_jobs() -> list[Job]:
    all_jobs: list[Job] = []
    seen_ids: set[str] = set()

    def _run_scraper(scraper):
        try:
            return scraper.fetch_jobs(
                job_titles=config.JOB_TITLES,
                location=config.JOB_LOCATION,
                hours_back=config.HOURS_LOOKBACK,
            )
        except Exception as e:
            logger.error(f"Scraper {scraper.source_name} failed: {e}")
            return []

    with ThreadPoolExecutor(max_workers=len(SCRAPERS)) as pool:
        for jobs in pool.map(_run_scraper, SCRAPERS):
            for job in jobs:
                if job.job_id not in seen_ids:
                    seen_ids.add(job.job_id)
                    all_jobs.append(job)

    logger.info(f"Total unique jobs fetched: {len(all_jobs)}")
    return all_jobs


def score_job(job: Job, resume_path: Path):
    """Run ATS scoring + visa analysis on a single job."""
    try:
        ats_score, missing = scorer.score(resume_path, job.title, job.description)
        job.ats_score = ats_score
        job.missing_keywords = missing
    except Exception as e:
        logger.error(f"ATS scoring failed for {job.job_id}: {e}")
        job.ats_score = 0.0
        job.missing_keywords = []

    # Visa / work-auth analysis (rule-based, no API call needed)
    try:
        visa_el, sponsorship, visa_notes = visa_scorer.score(
            job.title, job.description, job.location
        )
        job.visa_eligible = visa_el
        job.sponsorship = sponsorship
        job.visa_notes = visa_notes
    except Exception as e:
        logger.error(f"Visa scoring failed for {job.job_id}: {e}")

    logger.info(
        f"[{job.source}] {job.title} @ {job.company} | "
        f"ATS: {job.ats_score:.1f}% | "
        f"Visa: {'✓' if job.visa_eligible is True else '✗' if job.visa_eligible is False else '?'} | "
        f"Sponsor: {job.sponsorship} | "
        f"Missing: {job.missing_keywords[:4]}"
    )


def _priority_score(job: Job) -> float:
    """
    Compute a ranking score for application ordering.
    Higher = apply first.

    Priority order (per user spec):
      1. Ireland location (already filtered — bonus for priority cities)
      2. Stamp 1G eligible
      3. AWS + Terraform keywords
      4. Kubernetes keywords
      5. Remote / Hybrid
      6. Employer open to sponsorship / CSEP
      7. ATS score >= 80%
      8. Junior-to-mid level
    """
    score = 0.0

    # Visa eligibility — most important
    if job.visa_eligible is True:
        score += 50
    elif job.visa_eligible is None:
        score += 25   # unknown → apply, but lower priority than confirmed-eligible
    # visa_eligible=False → 0; still considered if not outright blocked

    # Sponsorship openness
    if job.sponsorship == "open":
        score += 20

    # ATS match quality (up to 25 points)
    if job.ats_score:
        score += job.ats_score * 0.25

    # Priority city bonus (Dublin=10 … Donegal=1)
    loc_lower = (job.location or "").lower()
    for i, city in enumerate(config.PRIORITY_CITIES):
        if city in loc_lower:
            score += max(10 - i * 1.5, 1)
            break

    # Work mode
    if job.is_remote:
        score += 8
    elif "hybrid" in loc_lower or "hybrid" in job.title.lower():
        score += 5

    # Priority skills in title (quick proxy for strong match)
    title_lower = job.title.lower()
    priority_title_skills = ["aws", "terraform", "kubernetes", "k8s", "devsecops"]
    for skill in priority_title_skills:
        if skill in title_lower:
            score += 3

    return score


def _categorise(job: Job) -> str:
    """
    Returns 'auto_apply' | 'manual_review' | 'skip'.

    Rules:
    - visa_eligible=False AND sponsorship!='open' → manual_review (do not auto-apply to brick walls)
    - ATS < threshold AND no missing keywords to boost → skip
    - Everything else → auto_apply (pipeline will boost resume if needed)
    """
    # Hard visa block — but employer is open to sponsoring → still try
    if job.visa_eligible is False and job.sponsorship != "open":
        return "manual_review"

    # No ATS score at all → manual
    if job.ats_score is None:
        return "manual_review"

    # Very low score with nothing to boost
    if job.ats_score < config.ATS_THRESHOLD and not job.missing_keywords:
        return "skip"

    return "auto_apply"


def run_pipeline(dry_run: bool = False, resume_path: Path | None = None):
    logger.info("=" * 60)
    logger.info(f"Job Application Pipeline started | {datetime.now()}")
    logger.info(f"Job titles: {config.JOB_TITLES}")
    logger.info(f"Location: {config.JOB_LOCATION} | Lookback: {config.HOURS_LOOKBACK}h")
    logger.info(f"ATS threshold: {config.ATS_THRESHOLD}% | Visa: {config.APPLICANT_VISA}")
    logger.info("=" * 60)

    validate_config()

    # ── 1. Fetch jobs ─────────────────────────────────────────────────────────
    all_jobs = fetch_all_jobs()
    applied_ids = {a["job_id"] for a in db.get_today_applications()}
    new_jobs = [j for j in all_jobs if j.job_id not in applied_ids]
    logger.info(f"Jobs to score: {len(new_jobs)}")

    if not new_jobs:
        logger.info("No new jobs to process — generating report.")
        _generate_report()
        return

    # ── 2. Score in parallel (ATS + visa) ────────────────────────────────────
    resume_path = resume_path or config.RESUME_PATH
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(score_job, job, resume_path): job for job in new_jobs}
        for fut in as_completed(futures):
            job = futures[fut]
            try:
                fut.result()
            except Exception as e:
                logger.error(f"Score future error {job.job_id}: {e}")
            db.save(job)

    # ── 3. Categorise and rank ────────────────────────────────────────────────
    auto_apply_jobs: list[Job] = []
    manual_review_jobs: list[Job] = []
    skip_jobs: list[Job] = []

    for job in new_jobs:
        cat = _categorise(job)
        if cat == "auto_apply":
            auto_apply_jobs.append(job)
        elif cat == "manual_review":
            manual_review_jobs.append(job)
        else:
            skip_jobs.append(job)

    # Sort auto-apply queue by priority score (highest first)
    auto_apply_jobs.sort(key=_priority_score, reverse=True)

    logger.info(
        f"Categorised → Auto-apply: {len(auto_apply_jobs)} | "
        f"Manual review: {len(manual_review_jobs)} | "
        f"Skipped: {len(skip_jobs)}"
    )

    # Persist categorisation
    for job in manual_review_jobs:
        job.status = "manual_required"
        db.save(job)
        logger.info(
            f"Manual review: {job.title} @ {job.company} | "
            f"Visa: {job.visa_eligible} | {job.visa_notes} | {job.url}"
        )
    for job in skip_jobs:
        job.status = "skipped"
        db.save(job)

    if dry_run or not config.AUTO_APPLY:
        if not config.AUTO_APPLY and not dry_run:
            logger.info("AUTO_APPLY=false in .env — skipping applications (set AUTO_APPLY=true to enable).")
        else:
            logger.info("Dry-run mode — skipping applications.")
        _generate_report()
        return

    # ── 4. Apply ──────────────────────────────────────────────────────────────
    from applicator.auto_applicator import AutoApplicator

    li_scraper = next((s for s in SCRAPERS if isinstance(s, LinkedInScraper)), None)
    linkedin_driver = li_scraper.driver if li_scraper else None

    applicator = AutoApplicator(linkedin_driver=linkedin_driver)
    applied_count = 0
    daily_limit = config.DAILY_APPLICATION_LIMIT

    try:
        job_queue: list[tuple[Job, Path]] = []

        for job in auto_apply_jobs:
            if job.apply_type == "external":
                job.status = "manual_required"
                db.save(job)
                logger.info(f"External only: {job.title} @ {job.company} → {job.url}")
                continue

            # Boost low-score resumes
            if job.ats_score is not None and job.ats_score < config.ATS_THRESHOLD and job.missing_keywords:
                modified = resume_modifier.modify_resume(resume_path, job.missing_keywords, job.job_id)
                job.resume_used = str(modified)
                db.save(job)
                job_queue.append((job, modified))
            else:
                job_queue.append((job, resume_path))

        for job, res_path in job_queue:
            if applied_count >= daily_limit:
                logger.info(f"Daily limit reached ({daily_limit}). Stopping.")
                break

            if _already_applied(job.job_id):
                continue

            # Generate tailored cover letter before applying
            try:
                cl_path = cover_letter_gen.generate(job, res_path)
                if cl_path:
                    logger.info(f"Cover letter: {cl_path.name}")
            except Exception as e:
                logger.warning(f"Cover letter failed for {job.job_id}: {e}")

            success, error = applicator.apply(job, res_path)

            if success:
                job.status = "applied"
                job.applied_at = datetime.now()
                job.resume_used = str(res_path)
                applied_count += 1
                logger.info(f"Applied [{applied_count}]: {job.title} @ {job.company}")
            elif error == "manual_required":
                job.status = "manual_required"
                logger.info(f"Manual required: {job.title} @ {job.company} → {job.url}")
            else:
                job.status = "failed"
                job.error_message = error
                logger.warning(f"Failed: {job.title} @ {job.company} | {error}")

            db.save(job)
            time.sleep(config.DELAY_BETWEEN_APPLICATIONS)

    finally:
        applicator.quit()
        if li_scraper:
            li_scraper.quit()

    logger.info(f"Pipeline complete. Applied: {applied_count} / {daily_limit}")

    # ── 5. Report ─────────────────────────────────────────────────────────────
    _generate_report()


def _already_applied(job_id: str) -> bool:
    return any(a["job_id"] == job_id for a in db.get_today_applications())


def _generate_report():
    path = excel_reporter.generate()
    logger.info(f"Daily report: {path}")
    email_reporter.send(path)


def main():
    parser = argparse.ArgumentParser(description="Auto Job Application Engine")
    parser.add_argument("--dry-run", action="store_true", help="Score jobs but do not apply")
    parser.add_argument("--report-only", action="store_true", help="Only generate today's Excel report")
    parser.add_argument("--schedule", action="store_true", help="Run daily at 08:00 AM")
    parser.add_argument("--resume", type=str, default=None, help="Path to resume file (overrides config)")
    args = parser.parse_args()

    resume_path = Path(args.resume) if args.resume else None

    if args.report_only:
        _generate_report()
        return

    if args.schedule:
        logger.info("Scheduled mode: will run daily at 08:00 AM")
        schedule.every().day.at("08:00").do(run_pipeline, dry_run=args.dry_run, resume_path=resume_path)
        while True:
            schedule.run_pending()
            time.sleep(60)
    else:
        run_pipeline(dry_run=args.dry_run, resume_path=resume_path)


if __name__ == "__main__":
    main()
