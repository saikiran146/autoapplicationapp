import re
from pathlib import Path

import pdfplumber
from docx import Document


def parse_resume(resume_path: Path) -> str:
    suffix = resume_path.suffix.lower()
    if suffix == ".pdf":
        return _parse_pdf(resume_path)
    elif suffix in (".docx", ".doc"):
        return _parse_docx(resume_path)
    raise ValueError(f"Unsupported resume format: {suffix}. Use .pdf or .docx")


def _parse_pdf(path: Path) -> str:
    text_parts = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            if text:
                text_parts.append(text)
    return "\n".join(text_parts)


def _parse_docx(path: Path) -> str:
    doc = Document(path)
    return "\n".join(p.text for p in doc.paragraphs if p.text.strip())


_STOPWORDS = {
    # Articles / prepositions / conjunctions
    "and", "or", "the", "a", "an", "in", "on", "at", "to", "for", "of",
    "with", "is", "are", "was", "were", "be", "been", "have", "has", "had",
    "do", "does", "did", "will", "would", "could", "should", "may", "might",
    "shall", "can", "not", "but", "as", "by", "from", "up", "about", "into",
    "through", "during", "we", "our", "you", "your", "they", "their", "it",
    "its", "that", "this", "which", "who", "what", "how", "when", "where",
    "if", "so", "both", "all", "each", "more", "also", "such", "other",
    "than", "then", "there", "these", "those", "he", "she", "his", "her",
    # Generic JD boilerplate
    "applicants", "applying", "apply", "application", "applications", "candidates",
    "candidate", "position", "role", "team", "company", "companies", "work",
    "working", "job", "jobs", "opportunity", "opportunities", "looking",
    "seeking", "hiring", "welcome", "please", "must", "required", "requirements",
    "responsibility", "responsibilities", "include", "including", "includes",
    "ability", "able", "good", "great", "strong", "excellent", "year", "years",
    "experience", "background", "degree", "related", "relevant", "field",
    "knowledge", "understanding", "familiarity", "passion", "motivated",
    "self", "fast", "paced", "dynamic", "growing", "startup", "join",
    "environment", "benefits", "salary", "compensation", "equity", "remote",
    "hybrid", "onsite", "office", "location", "time", "full", "part",
    "based", "across", "around", "within", "without", "alongside", "between",
    "new", "well", "like", "use", "used", "using", "make", "build", "building",
    "built", "help", "own", "take", "write", "written", "ensure", "ensure",
    "support", "contribute", "maintain", "develop", "developing", "developed",
    "create", "design", "implement", "drive", "lead", "manage", "solve",
    "deliver", "define", "provide", "improve", "grow", "scale", "add", "set",
    "via", "etc", "plus", "bonus", "ideally", "preferred", "nice", "active",
    "actively", "age", "align", "aim", "able", "access", "adapt", "avoid",
    "beta", "adidas", "aerial", "academic", "advisors", "abstraction",
    "accelerated", "accessibility", "accessible", "according", "acquisition",
    "arbeitnow", "architectures",
}

# Known tech keywords to boost — these always pass the filter regardless of length
_TECH_KEYWORDS = {
    "python", "java", "go", "rust", "ruby", "scala", "kotlin", "swift",
    "javascript", "typescript", "nodejs", "react", "vue", "angular",
    "django", "flask", "fastapi", "spring", "rails", "express",
    "sql", "nosql", "postgresql", "mysql", "mongodb", "redis", "elasticsearch",
    "aws", "gcp", "azure", "docker", "kubernetes", "terraform", "ansible",
    "ci/cd", "jenkins", "gitlab", "github", "linux", "bash", "unix",
    "graphql", "grpc", "rest", "kafka", "rabbitmq", "spark", "hadoop",
    "machine-learning", "deep-learning", "llm", "nlp", "pytorch", "tensorflow",
    "pandas", "numpy", "airflow", "dbt", "datadog", "prometheus", "grafana",
    "microservices", "api", "devops", "mlops", "sre", "agile", "scrum",
    "git", "jira", "confluence", "c++", "c#", ".net", "php", "r",
}


def extract_keywords(text: str) -> set[str]:
    text = text.lower()
    # Include multi-word tech tokens like "c++", "c#", "node.js", "ci/cd"
    tokens = re.findall(r"\b[a-z][a-z0-9+#./\-]{1,30}\b", text)
    result = set()
    for t in tokens:
        if t in _TECH_KEYWORDS:
            result.add(t)
        elif t not in _STOPWORDS and len(t) > 3 and not t.isdigit():
            result.add(t)
    return result
