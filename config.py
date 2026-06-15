import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()


def _get(key: str, default: str = "") -> str:
    """Read from env vars first, then Streamlit secrets (when running on Streamlit Cloud)."""
    val = os.getenv(key, "")
    if val:
        return val
    try:
        import streamlit as st
        return st.secrets.get(key, default)
    except Exception:
        return default


class Config:
    # Anthropic
    ANTHROPIC_API_KEY: str = _get("ANTHROPIC_API_KEY")

    # Adzuna
    ADZUNA_APP_ID: str  = _get("ADZUNA_APP_ID")
    ADZUNA_APP_KEY: str = _get("ADZUNA_APP_KEY")

    # LinkedIn
    LINKEDIN_EMAIL: str    = _get("LINKEDIN_EMAIL")
    LINKEDIN_PASSWORD: str = _get("LINKEDIN_PASSWORD")

    # Indeed
    INDEED_EMAIL: str    = _get("INDEED_EMAIL")
    INDEED_PASSWORD: str = _get("INDEED_PASSWORD")

    # Gmail App Password (for reading Indeed OTP)
    GMAIL_APP_PASSWORD: str = _get("GMAIL_APP_PASSWORD")

    # Applicant personal info
    APPLICANT_NAME: str     = _get("APPLICANT_NAME")
    APPLICANT_PHONE: str    = _get("APPLICANT_PHONE")
    APPLICANT_EMAIL: str    = _get("APPLICANT_EMAIL")
    APPLICANT_LOCATION: str = _get("APPLICANT_LOCATION")
    APPLICANT_VISA: str     = _get("APPLICANT_VISA", "Stamp 1G")
    APPLICANT_LINKEDIN: str = _get("APPLICANT_LINKEDIN")
    APPLICANT_GITHUB: str   = _get("APPLICANT_GITHUB")

    # Priority cities (Ireland, in ranked order)
    PRIORITY_CITIES: list[str] = [
        c.strip().lower() for c in
        _get("PRIORITY_CITIES", "Dublin,Cork,Galway,Limerick,Waterford,Letterkenny,Donegal").split(",")
    ]

    # Priority skills for ranking
    PRIORITY_SKILLS: list[str] = [
        s.strip().lower() for s in
        _get("PRIORITY_SKILLS", "aws,terraform,kubernetes,docker,jenkins,github actions,linux,ansible,helm,argocd,prometheus,grafana").split(",")
    ]

    # Job search
    JOB_TITLES: list[str] = [t.strip() for t in _get(
        "JOB_TITLES",
        "DevOps Engineer,Cloud Engineer,Site Reliability Engineer,"
        "Platform Engineer,Infrastructure Engineer,Cloud DevOps Engineer",
    ).split(",")]
    JOB_LOCATION: str  = _get("JOB_LOCATION", "Ireland")
    JOB_COUNTRY: str   = _get("JOB_COUNTRY", "ie")
    REMOTE_ONLY: bool  = _get("REMOTE_ONLY", "false").lower() == "true"
    HOURS_LOOKBACK: int = int(_get("HOURS_LOOKBACK", "48"))

    # ATS
    ATS_THRESHOLD: int = int(_get("ATS_THRESHOLD", "80"))
    RESUME_PATH: Path  = Path(_get("RESUME_PATH", "resume/resume.docx"))

    # Application
    DAILY_APPLICATION_LIMIT: int    = int(_get("DAILY_APPLICATION_LIMIT", "50"))
    HEADLESS_BROWSER: bool          = _get("HEADLESS_BROWSER", "true").lower() == "true"
    DELAY_BETWEEN_APPLICATIONS: int = int(_get("DELAY_BETWEEN_APPLICATIONS", "30"))
    AUTO_APPLY: bool                = _get("AUTO_APPLY", "false").lower() == "true"

    # Paths
    OUTPUT_DIR: Path          = Path("output")
    DB_PATH: Path             = Path("jobs.db")
    MODIFIED_RESUME_DIR: Path = Path("modified_resumes")


config = Config()

# Ensure directories exist
config.OUTPUT_DIR.mkdir(exist_ok=True)
config.MODIFIED_RESUME_DIR.mkdir(exist_ok=True)
