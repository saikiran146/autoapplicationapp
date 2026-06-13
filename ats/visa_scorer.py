"""
Visa / work-authorisation analyser for Ireland job descriptions.

Checks whether a job is compatible with Irish Stamp 1G and whether the
employer is open to Critical Skills Employment Permit (CSEP) sponsorship.

Returns:
  visa_eligible : True  = job explicitly OK for non-EU / Stamp 1G holders
                  False = job requires Stamp 4, EU citizenship, or full RTW
                  None  = JD is silent — assume OK, apply anyway
  sponsorship   : "open"    = employer willing to sponsor / mentions CSEP
                  "closed"  = no sponsorship mentioned
                  "unknown" = JD is silent
  visa_notes    : short explanation for the Excel report
"""
import logging
import re

logger = logging.getLogger(__name__)

# ── Patterns that confirm Stamp 1G / non-EU candidates are welcome ───────────
_ELIGIBLE_POSITIVE = [
    r"stamp\s*1g",
    r"all\s+work\s+permits?\s+(welcome|considered|accepted)",
    r"open\s+to\s+(all\s+)?nationalities",
    r"we\s+(will\s+)?sponsor",
    r"willing\s+to\s+sponsor",
    r"visa\s+sponsorship\s+(available|provided|offered)",
    r"critical\s+skills\s+employment\s+permit",
    r"\bcsep\b",
    r"employment\s+permit\s+(available|supported|arranged)",
    r"work\s+permit\s+(available|provided|supported)",
    r"non.eu\s+(candidates?\s+)?(welcome|considered|accepted)",
    r"international\s+candidates?\s+(welcome|considered)",
    r"sponsorship\s+available",
]

# ── Patterns that block Stamp 1G candidates ───────────────────────────────────
_ELIGIBLE_NEGATIVE = [
    r"stamp\s*[234](\s+required|\s+holder|\s+only)",
    r"must\s+(already\s+)?have\s+full\s+right\s+to\s+work",
    r"full\s+right\s+to\s+work\s+in\s+ireland",
    r"eu\s*/?\s*eea\s*(citizens?|nationals?|only|required)",
    r"eea\s+citizens?\s+only",
    r"eu\s+citizens?\s+only",
    r"no\s+visa\s+sponsorship",
    r"cannot\s+(offer|provide|support)\s+(visa\s+)?sponsorship",
    r"sponsorship\s+not\s+(available|offered|provided)",
    r"must\s+be\s+eligible\s+to\s+work\s+in\s+ireland\s+without\s+sponsorship",
    r"work\s+authoris(ed|ation)\s+required\s+without\s+employer\s+support",
    r"irish\s+nationals?\s+only",
    r"unrestricted\s+right\s+to\s+work",
]

# ── Patterns indicating employer is open to sponsorship ─────────────────────
_SPONSORSHIP_OPEN = [
    r"we\s+(will\s+)?sponsor",
    r"willing\s+to\s+sponsor",
    r"visa\s+sponsorship\s+(available|provided|offered)",
    r"critical\s+skills\s+employment\s+permit",
    r"\bcsep\b",
    r"employment\s+permit\s+(available|supported|arranged)",
    r"work\s+permit\s+(available|provided|supported)",
    r"sponsorship\s+available",
    r"open\s+to\s+sponsorship",
    r"can\s+support\s+(a\s+)?work\s+permit",
    r"transition\s+to\s+(csep|critical\s+skills)",
    r"stamp\s*1g\s+(welcome|ok|accepted|holders?)",
]

# ── Patterns indicating employer will NOT sponsor ────────────────────────────
_SPONSORSHIP_CLOSED = [
    r"no\s+visa\s+sponsorship",
    r"cannot\s+(offer|provide|support)\s+(visa\s+)?sponsorship",
    r"sponsorship\s+not\s+(available|offered|provided)",
    r"unable\s+to\s+offer\s+sponsorship",
    r"we\s+(do\s+not|don'?t)\s+(offer|provide|support)\s+sponsorship",
]


def _search(patterns: list[str], text: str) -> str | None:
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            # Return a short excerpt around the match
            start = max(0, m.start() - 30)
            end = min(len(text), m.end() + 50)
            return text[start:end].strip()
    return None


def score(job_title: str, job_description: str, job_location: str = "") -> tuple[bool | None, str, str]:
    """
    Returns (visa_eligible, sponsorship, visa_notes).
    """
    text = f"{job_title}\n{job_location}\n{job_description}"

    # Check sponsorship openness first (most actionable signal)
    if _search(_SPONSORSHIP_OPEN, text):
        sponsorship = "open"
        excerpt = _search(_SPONSORSHIP_OPEN, text)
        visa_notes = f"Sponsorship open: …{excerpt}…"
    elif _search(_SPONSORSHIP_CLOSED, text):
        sponsorship = "closed"
        excerpt = _search(_SPONSORSHIP_CLOSED, text)
        visa_notes = f"No sponsorship: …{excerpt}…"
    else:
        sponsorship = "unknown"
        visa_notes = ""

    # Determine eligibility
    positive_hit = _search(_ELIGIBLE_POSITIVE, text)
    negative_hit = _search(_ELIGIBLE_NEGATIVE, text)

    if positive_hit and not negative_hit:
        visa_eligible = True
        visa_notes = visa_notes or f"Visa-friendly: …{positive_hit}…"
    elif negative_hit:
        visa_eligible = False
        visa_notes = f"Visa restriction: …{negative_hit}…" + (
            f" | Sponsorship open" if sponsorship == "open" else ""
        )
    else:
        visa_eligible = None  # JD is silent — apply and let employer decide
        if not visa_notes:
            visa_notes = "No visa info in JD"

    return visa_eligible, sponsorship, visa_notes
