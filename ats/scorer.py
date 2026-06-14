"""
ATS scoring: combines keyword overlap with a Claude-powered semantic analysis.
Returns a score 0-100 and a list of missing keywords.
"""
import json
import logging
import re
from pathlib import Path

import anthropic

from config import config
from utils.resume_parser import extract_keywords, parse_resume

logger = logging.getLogger(__name__)

_resume_text_cache: dict[str, str] = {}


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)


def _get_resume_text(resume_path: Path) -> str:
    key = str(resume_path)
    if key not in _resume_text_cache:
        _resume_text_cache[key] = parse_resume(resume_path)
    return _resume_text_cache[key]


_TECH_TERMS = re.compile(
    r"\b("
    # Languages
    r"python|java|javascript|typescript|golang|go|rust|ruby|scala|kotlin|swift|"
    r"php|perl|r\b|matlab|haskell|elixir|erlang|clojure|dart|julia|"
    r"c\+\+|c#|\.net|objective-c|"
    # Web frameworks
    r"react|vue|angular|svelte|nextjs|nuxtjs|gatsby|django|flask|fastapi|"
    r"spring|rails|laravel|express|nestjs|fiber|gin|echo|"
    # Cloud & infra
    r"aws|gcp|azure|ec2|s3|lambda|rds|dynamodb|cloudfront|ecs|eks|"
    r"cloud-run|cloud-functions|bigquery|"
    # Containers & orchestration
    r"docker|kubernetes|k8s|helm|istio|envoy|"
    # IaC & CI/CD
    r"terraform|ansible|puppet|chef|jenkins|gitlab|github-actions|circleci|"
    r"argocd|fluxcd|spinnaker|"
    # Databases
    r"postgresql|mysql|mongodb|redis|elasticsearch|cassandra|dynamodb|"
    r"clickhouse|snowflake|bigquery|sqlite|oracle|mssql|neo4j|"
    # Data & ML
    r"spark|kafka|hadoop|airflow|dbt|flink|databricks|"
    r"tensorflow|pytorch|scikit-learn|pandas|numpy|huggingface|langchain|"
    r"mlops|llm|openai|bert|gpt|"
    # DevOps & monitoring
    r"prometheus|grafana|datadog|newrelic|splunk|elk|logstash|kibana|"
    r"nginx|haproxy|traefik|"
    # Protocols & paradigms
    r"rest|graphql|grpc|websocket|oauth|jwt|"
    r"microservices|serverless|soa|event-driven|"
    # Methods & practices
    r"agile|scrum|tdd|bdd|ci/cd|devops|sre|gitops|"
    # Tools
    r"git|jira|confluence|postman|swagger|linux|unix|bash|"
    r"node\.?js|webpack|vite|rollup|"
    r")"
    r"\b",
    re.IGNORECASE,
)


def _extract_tech_keywords(text: str) -> set[str]:
    return {m.lower() for m in _TECH_TERMS.findall(text)}


def _keyword_score(resume_text: str, jd_text: str) -> tuple[float, list[str]]:
    resume_tech = _extract_tech_keywords(resume_text)
    jd_tech = _extract_tech_keywords(jd_text)

    if not jd_tech:
        # No recognisable tech terms in JD — fall back to broad keyword overlap
        resume_kws = extract_keywords(resume_text)
        jd_kws = extract_keywords(jd_text)
        if not jd_kws:
            return 100.0, []
        matched = resume_kws & jd_kws
        return round(len(matched) / len(jd_kws) * 100, 1), []

    matched = resume_tech & jd_tech
    missing = sorted(jd_tech - resume_tech)
    score = len(matched) / len(jd_tech) * 100
    return round(score, 1), missing


def _claude_score(resume_text: str, jd_text: str) -> tuple[float, list[str]]:
    prompt = f"""You are an ATS (Applicant Tracking System) expert.

Analyze the following resume against the job description and return a JSON object with:
- "score": integer 0-100 representing how well the resume matches the job description
- "missing_keywords": list of important skills/keywords from the JD that are absent from the resume
- "reasoning": one sentence summary

Focus on: required skills, technologies, experience level, certifications.
Be strict — only give high scores when there is strong alignment.

RESUME:
{resume_text[:4000]}

JOB DESCRIPTION:
{jd_text[:3000]}

Respond ONLY with valid JSON, no markdown.
"""
    try:
        response = _client().messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=512,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.content[0].text.strip()
        # Strip markdown code fences if present
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(raw)
        score = float(data.get("score", 0))
        missing = data.get("missing_keywords", [])
        return score, [str(k) for k in missing]
    except Exception as e:
        logger.warning(f"Claude ATS scoring failed: {e}")
        return 0.0, []


def score(resume_path: Path, job_title: str, job_description: str) -> tuple[float, list[str]]:
    """Return (ats_score_0_to_100, missing_keywords)."""
    resume_text = _get_resume_text(resume_path)
    jd_text = f"{job_title}\n\n{job_description}"

    kw_score, kw_missing = _keyword_score(resume_text, jd_text)

    if config.ANTHROPIC_API_KEY:
        claude_score_val, claude_missing = _claude_score(resume_text, jd_text)
        # Weighted average: 40% keyword, 60% Claude semantic
        final_score = round(kw_score * 0.4 + claude_score_val * 0.6, 1)
        # Merge missing keywords (Claude's list is higher quality)
        combined_missing = list(dict.fromkeys(claude_missing + kw_missing))[:20]
    else:
        final_score = kw_score
        combined_missing = kw_missing[:20]

    return final_score, combined_missing
