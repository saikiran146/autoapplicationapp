from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Job:
    job_id: str
    title: str
    company: str
    location: str
    description: str
    url: str
    source: str
    posted_at: datetime
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: str = "USD"
    is_remote: bool = False
    apply_type: str = "external"  # "easy_apply", "quick_apply", "external"
    ats_score: Optional[float] = None
    missing_keywords: list[str] = field(default_factory=list)
    status: str = "fetched"  # fetched | applied | failed | skipped | manual_required
    applied_at: Optional[datetime] = None
    resume_used: Optional[str] = None
    error_message: Optional[str] = None
    # Visa / work-authorisation fields
    visa_eligible: Optional[bool] = None   # True=confirmed ok, False=likely blocked, None=unknown
    sponsorship: str = "unknown"           # "open" | "closed" | "unknown"
    visa_notes: str = ""                   # Raw reason extracted from JD

    def to_dict(self) -> dict:
        return {
            "Job ID": self.job_id,
            "Title": self.title,
            "Company": self.company,
            "Location": self.location,
            "URL": self.url,
            "Source": self.source,
            "Posted At": self.posted_at.strftime("%Y-%m-%d %H:%M") if self.posted_at else "",
            "Salary Min": self.salary_min,
            "Salary Max": self.salary_max,
            "Currency": self.salary_currency,
            "Remote": "Yes" if self.is_remote else "No",
            "Apply Type": self.apply_type,
            "ATS Score (%)": round(self.ats_score, 1) if self.ats_score is not None else "",
            "Missing Keywords": ", ".join(self.missing_keywords),
            "Status": self.status,
            "Applied At": self.applied_at.strftime("%Y-%m-%d %H:%M") if self.applied_at else "",
            "Resume Used": self.resume_used or "",
            "Error": self.error_message or "",
            "Visa Eligible": (
                "Yes" if self.visa_eligible is True
                else "No" if self.visa_eligible is False
                else "Unknown"
            ),
            "Sponsorship": self.sponsorship,
            "Visa Notes": self.visa_notes,
        }
