"""
Rezi client — routes calls through Anthropic SDK → Rezi MCP server.
Requires only ANTHROPIC_API_KEY (already in .env). No separate Rezi token needed.
"""
import json
import logging
import os
import re
import uuid

import anthropic

logger = logging.getLogger(__name__)

_MCP_URL = "https://api.rezi.ai/mcp"
_MODEL   = "claude-haiku-4-5-20251001"
_BETA    = "mcp-client-2025-04-04"


def _client() -> anthropic.Anthropic:
    key = os.getenv("ANTHROPIC_API_KEY", "")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY not set in .env")
    return anthropic.Anthropic(api_key=key)


def _mcp_servers() -> list[dict]:
    token = os.getenv("REZI_API_TOKEN", "")
    if not token:
        raise RuntimeError(
            "REZI_API_TOKEN not set. "
            "Get your token at: app.rezi.ai → Settings → API Access, "
            "then add it to .env or paste it in the dashboard sidebar."
        )
    return [{"type": "url", "url": _MCP_URL, "name": "rezi", "authorization_token": token}]


def _call(prompt: str) -> str:
    resp = _client().beta.messages.create(
        model=_MODEL,
        max_tokens=8192,
        messages=[{"role": "user", "content": prompt}],
        mcp_servers=_mcp_servers(),
        betas=[_BETA],
    )
    for block in reversed(resp.content):
        if hasattr(block, "text"):
            return block.text
    return ""


def _parse(text: str):
    """Extract first JSON object or array from a Claude response."""
    m = re.search(r'(\[[\s\S]*\]|\{[\s\S]*\})', text)
    if m:
        return json.loads(m.group(1))
    return json.loads(text.strip())


# ── Public API ────────────────────────────────────────────────────────────────

def list_resumes(limit: int = 50) -> list[dict]:
    """Return list of resume summaries."""
    text = _call(
        f"Call list_resumes with limit={limit}. "
        "Reply with ONLY the raw JSON array — no prose, no markdown."
    )
    try:
        data = _parse(text)
        return data if isinstance(data, list) else []
    except Exception as e:
        logger.error(f"list_resumes parse error: {e} | raw: {text[:400]}")
        return []


def get_resume(resume_id: str) -> dict:
    """Return full resume document."""
    text = _call(
        f"Call read_resume with resume_id={resume_id!r}. "
        "Reply with ONLY the raw JSON object — no prose, no markdown."
    )
    try:
        return _parse(text)
    except Exception as e:
        logger.error(f"get_resume parse error: {e} | raw: {text[:400]}")
        raise RuntimeError(f"Could not parse Rezi resume: {e}") from e


def update_skills(resume_id: str, updated_skills: dict) -> dict:
    """
    Add new skills to a Rezi resume's skills section (deep-merge).
    updated_skills: {uuid_key: {skill, index, hide}}
    """
    text = _call(
        f"Call write_resume with resume_id={resume_id!r}. "
        "Merge the following new entries into the existing skills section "
        "(do NOT remove any existing skills, only add): "
        f"{json.dumps(updated_skills)}. "
        "Reply with ONLY the raw JSON object of the updated resume — no prose."
    )
    try:
        result = _parse(text)
        logger.info(f"Rezi resume {resume_id} updated with {len(updated_skills)} skill(s)")
        return result
    except Exception as e:
        logger.error(f"update_skills parse error: {e} | raw: {text[:400]}")
        raise


def new_skill_key() -> str:
    """Generate a UUID key for a new Rezi skill entry."""
    return str(uuid.uuid4())
