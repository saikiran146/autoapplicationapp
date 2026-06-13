import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()


class Config:
    # Anthropic
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")

    # Adzuna
    ADZUNA_APP_ID: str = os.getenv("ADZUNA_APP_ID", "")
    ADZUNA_APP_KEY: str = os.getenv("ADZUNA_APP_KEY", "")

    # LinkedIn
    LINKEDIN_EMAIL: str = os.getenv("LINKEDIN_EMAIL", "")
    LINKEDIN_PASSWORD: str = os.getenv("LINKEDIN_PASSWORD", "")

    # Indeed
    INDEED_EMAIL: str = os.getenv("INDEED_EMAIL", "")
    INDEED_PASSWORD: str = os.getenv("INDEED_PASSWORD", "")

    # Gmail App Password (for reading Indeed OTP)
    # Generate at: https://myaccount.google.com/apppasswords
    GMAIL_APP_PASSWORD: str = os.getenv("GMAIL_APP_PASSWORD", "")

    # Applicant personal info
    APPLICANT_NAME: str = os.getenv("APPLICANT_NAME", "")
    APPLICANT_PHONE: str = os.getenv("APPLICANT_PHONE", "")
    APPLICANT_EMAIL: str = os.getenv("APPLICANT_EMAIL", "")
    APPLICANT_LOCATION: str = os.getenv("APPLICANT_LOCATION", "")
    APPLICANT_VISA: str = os.getenv("APPLICANT_VISA", "Stamp 1G")
    APPLICANT_LINKEDIN: str = os.getenv("APPLICANT_LINKEDIN", "")
    APPLICANT_GITHUB: str = os.getenv("APPLICANT_GITHUB", "")

    # Priority cities (Ireland, in ranked order)
    PRIORITY_CITIES: list[str] = [
        c.strip().lower() for c in
        os.getenv("PRIORITY_CITIES", "Dublin,Cork,Galway,Limerick,Waterford,Letterkenny,Donegal").split(",")
    ]

    # Priority skills for ranking
    PRIORITY_SKILLS: list[str] = [
        s.strip().lower() for s in
        os.getenv("PRIORITY_SKILLS", "aws,terraform,kubernetes,docker,jenkins,github actions,linux,ansible,helm,argocd,prometheus,grafana").split(",")
    ]

    # Job search
    JOB_TITLES: list[str] = [t.strip() for t in os.getenv("JOB_TITLES", "Software Engineer").split(",")]
    JOB_LOCATION: str = os.getenv("JOB_LOCATION", "United States")
    JOB_COUNTRY: str = os.getenv("JOB_COUNTRY", "us")
    REMOTE_ONLY: bool = os.getenv("REMOTE_ONLY", "false").lower() == "true"
    HOURS_LOOKBACK: int = int(os.getenv("HOURS_LOOKBACK", "48"))

    # ATS
    ATS_THRESHOLD: int = int(os.getenv("ATS_THRESHOLD", "80"))
    RESUME_PATH: Path = Path(os.getenv("RESUME_PATH", "resume/resume.docx"))

    # Application
    DAILY_APPLICATION_LIMIT: int = int(os.getenv("DAILY_APPLICATION_LIMIT", "50"))
    HEADLESS_BROWSER: bool = os.getenv("HEADLESS_BROWSER", "true").lower() == "true"
    DELAY_BETWEEN_APPLICATIONS: int = int(os.getenv("DELAY_BETWEEN_APPLICATIONS", "30"))
    AUTO_APPLY: bool = os.getenv("AUTO_APPLY", "false").lower() == "true"

    # Paths
    OUTPUT_DIR: Path = Path("output")
    DB_PATH: Path = Path("jobs.db")
    MODIFIED_RESUME_DIR: Path = Path("modified_resumes")


config = Config()

# Ensure directories exist
config.OUTPUT_DIR.mkdir(exist_ok=True)
config.MODIFIED_RESUME_DIR.mkdir(exist_ok=True)
