"""
Generates a tailored cover letter for a job using Claude.
Saved as a .txt file in output/cover_letters/.
"""
import logging
import re
from pathlib import Path

import anthropic

from config import config
from models.job import Job
from utils.resume_parser import parse_resume

logger = logging.getLogger(__name__)

_client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
_COVER_DIR = config.OUTPUT_DIR / "cover_letters"
_COVER_DIR.mkdir(parents=True, exist_ok=True)


def generate(job: Job, resume_path: Path) -> Path | None:
    """Generate and save a tailored cover letter. Returns the file path or None on failure."""
    if not config.ANTHROPIC_API_KEY:
        logger.warning("ANTHROPIC_API_KEY not set — skipping cover letter generation")
        return None

    try:
        resume_text = parse_resume(resume_path)
    except Exception as e:
        logger.warning(f"Could not parse resume for cover letter: {e}")
        return None

    visa_context = ""
    if config.APPLICANT_VISA:
        visa_context = (
            f"The applicant currently holds {config.APPLICANT_VISA} in Ireland and is eligible to "
            f"work. They are open to transitioning to a Critical Skills Employment Permit (CSEP) "
            f"if the employer is able to sponsor."
        )

    prompt = f"""You are a professional cover letter writer specialising in tech roles in Ireland.

Write a concise, compelling cover letter (max 3 paragraphs, ~250 words) for the following job.
The letter should:
- Open with genuine enthusiasm for the specific role and company
- Highlight 2-3 directly relevant skills/experiences from the resume that match the JD
- Close with a clear call to action
- Sound human and natural, not formulaic
- NOT use generic phrases like "I am writing to apply for"
- NOT include a date, address header, or "Dear Hiring Manager" — start directly with the first paragraph

APPLICANT: {config.APPLICANT_NAME}
EMAIL: {config.APPLICANT_EMAIL}
PHONE: {config.APPLICANT_PHONE}
{visa_context}

ROLE: {job.title}
COMPANY: {job.company}
LOCATION: {job.location}

JOB DESCRIPTION (first 2000 chars):
{job.description[:2000]}

RESUME SUMMARY (first 2500 chars):
{resume_text[:2500]}

Write only the cover letter body — no subject line, no headers, no sign-off."""

    try:
        response = _client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=600,
            messages=[{"role": "user", "content": prompt}],
        )
        letter_text = response.content[0].text.strip()

        # Save to file
        safe_company = re.sub(r"[^\w\-]", "_", job.company)[:30]
        safe_title = re.sub(r"[^\w\-]", "_", job.title)[:30]
        out_path = _COVER_DIR / f"{job.job_id}_{safe_company}_{safe_title}.txt"
        out_path.write_text(letter_text, encoding="utf-8")
        logger.info(f"Cover letter saved: {out_path}")
        return out_path
    except Exception as e:
        logger.warning(f"Cover letter generation failed for {job.job_id}: {e}")
        return None
