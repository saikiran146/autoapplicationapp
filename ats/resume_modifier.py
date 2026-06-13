"""
Adds missing keywords to the Skills section of a DOCX resume.
Returns path to the modified resume (original is never overwritten).
"""
import logging
import re
import shutil
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from config import config

logger = logging.getLogger(__name__)

_SKILLS_HEADERS = re.compile(
    r"(technical\s+skills?|skills?|core\s+competencies|competencies|technologies|tech\s+stack)",
    re.IGNORECASE,
)
_NEXT_SECTION_HEADERS = re.compile(
    r"(experience|work\s+history|education|projects?|certifications?|summary|objective)",
    re.IGNORECASE,
)


def _find_skills_paragraph_index(doc: Document) -> int | None:
    """Find the paragraph that IS the skills section header (not content above it)."""
    for i, para in enumerate(doc.paragraphs):
        # Skip if it's a long content paragraph — only match short headings
        if len(para.text.strip()) < 50 and _SKILLS_HEADERS.search(para.text):
            return i
    return None


def _append_to_paragraph(para, text: str):
    """Append text to a paragraph preserving existing runs and formatting."""
    if para.runs:
        # Add to the last run so formatting is inherited
        last_run = para.runs[-1]
        if not last_run.text.endswith(", "):
            last_run.text = last_run.text.rstrip(", ") + ", "
        new_run = para.add_run(text)
        # Copy font from last run
        try:
            new_run.font.name = last_run.font.name
            new_run.font.size = last_run.font.size
            new_run.bold = last_run.bold
        except Exception:
            pass
    else:
        para.add_run(text)


def modify_resume(original_path: Path, missing_keywords: list[str], job_id: str) -> Path:
    """
    Creates a modified copy of the DOCX resume with missing_keywords appended
    to the Skills section. Returns path to the modified file.
    Falls back to original if the resume is a PDF.
    """
    if original_path.suffix.lower() == ".pdf":
        logger.warning("PDF resumes cannot be modified — using original PDF.")
        return original_path

    config.MODIFIED_RESUME_DIR.mkdir(parents=True, exist_ok=True)
    out_path = config.MODIFIED_RESUME_DIR / f"resume_{job_id}.docx"
    shutil.copy2(original_path, out_path)

    doc = Document(out_path)
    skills_idx = _find_skills_paragraph_index(doc)

    if skills_idx is None:
        logger.info("No Skills section found — appending Skills section at end.")
        doc.add_heading("Skills", level=2)
        p = doc.add_paragraph(", ".join(missing_keywords))
        doc.save(out_path)
        logger.info(f"Modified resume saved: {out_path}")
        return out_path

    # Find where skills section ends (next heading or +15 paragraphs)
    end_idx = len(doc.paragraphs)
    for i in range(skills_idx + 1, min(skills_idx + 15, len(doc.paragraphs))):
        if _NEXT_SECTION_HEADERS.search(doc.paragraphs[i].text):
            end_idx = i
            break

    # Collect existing skills text (lowercased for matching)
    existing_text = " ".join(
        doc.paragraphs[j].text for j in range(skills_idx, end_idx)
    ).lower()

    # Only add keywords not already present
    new_keywords = [kw for kw in missing_keywords if kw.lower() not in existing_text]

    if not new_keywords:
        logger.info("All keywords already in resume — no changes needed.")
        return out_path  # Return the copy (not original) so caller has consistent path

    # The last paragraph in the skills block is where we append
    target_para = doc.paragraphs[end_idx - 1]
    _append_to_paragraph(target_para, ", ".join(new_keywords))

    doc.save(out_path)
    logger.info(f"Modified resume saved: {out_path} | Added: {new_keywords}")
    return out_path
