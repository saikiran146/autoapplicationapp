"""Shared scraper utilities."""
import re

# Roles that must NOT appear in a DevOps/SRE/Cloud job title
_EXCLUDE_IF_SOFTWARE = {
    "electrical", "mechanical", "civil", "structural", "chemical",
    "hardware", "firmware", "embedded", "hvac", "hv/mv", "hv ",
    "data engineer", "data scientist", "ml engineer", "ai engineer",
    "network engineer", "sales engineer",
    "java", "python developer", "frontend", "backend developer",
    "full stack", "mobile", "ios", "android",
}

_ALIASES: dict[str, list[str]] = {
    "devops engineer": [
        "devops", "dev ops", "devsecops", "mlops",
        "platform engineer", "infrastructure engineer",
        "release engineer", "build engineer",
        "cloud devops", "devops/cloud",
    ],
    "site reliability engineer": [
        "site reliability", "sre", "reliability engineer",
        "production engineer", "devops",
    ],
    "cloud engineer": [
        "cloud", "cloud infrastructure", "cloud platform",
        "cloud operations", "cloudops", "aws engineer",
        "azure engineer", "gcp engineer", "infrastructure engineer",
        "platform engineer", "cloud devops",
    ],
    "platform engineer": [
        "platform", "platform engineering", "infrastructure platform",
        "developer platform", "internal platform", "devops platform",
        "infrastructure engineer", "platform sre",
    ],
    "infrastructure engineer": [
        "infrastructure", "infra engineer", "systems engineer",
        "cloud infrastructure", "network infrastructure",
        "infrastructure devops", "it infrastructure",
    ],
    "cloud devops engineer": [
        "cloud devops", "devops cloud", "cloud/devops",
        "cloud engineer", "devops engineer", "aws devops",
        "azure devops engineer", "gcp devops",
    ],
    "aws engineer": [
        "aws", "amazon web services", "aws cloud", "aws architect",
        "aws solutions architect", "aws devops", "aws platform",
        "cloud engineer", "cloud architect",
    ],
    "kubernetes engineer": [
        "kubernetes", "k8s", "container", "openshift",
        "eks", "aks", "gke", "container platform",
        "cloud native", "helm", "orchestration",
    ],
    "terraform engineer": [
        "terraform", "infrastructure as code", "iac",
        "pulumi", "cloudformation", "ansible",
        "configuration management", "devsecops",
    ],
    "devsecops engineer": [
        "devsecops", "devops security", "security engineer",
        "appsec", "cloud security", "platform security",
        "security devops", "sast", "dast",
    ],
}


def is_relevant(job_title: str, search_title: str) -> bool:
    jt = job_title.lower()
    st = search_title.lower()

    # Hard exclude roles that are clearly different disciplines
    for excl in _EXCLUDE_IF_SOFTWARE:
        if excl in jt and excl not in st:
            return False

    # Keyword match on the search title's words (skip short/generic words)
    words = [w for w in re.split(r"[\s/\-]+", st) if len(w) > 3]
    if any(w in jt for w in words):
        return True

    # Alias expansion
    for canonical, syns in _ALIASES.items():
        if any(w in st for w in canonical.split()):
            if any(s in jt for s in syns):
                return True

    return False
