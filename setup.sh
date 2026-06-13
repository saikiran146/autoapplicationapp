#!/usr/bin/env bash
# First-time setup for Auto Job Application Engine (runs on your Mac).
set -e

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${PROJECT}"

echo ""
echo "=== Auto Job Application Engine — Setup ==="
echo ""

# 1. Python venv
echo "[1/5] Creating virtual environment..."
python3 -m venv venv
venv/bin/pip install --upgrade pip -q
venv/bin/pip install -r requirements.txt -q
echo "      ✓  Dependencies installed"

# 2. Directories
echo "[2/5] Creating output directories..."
mkdir -p output output/cover_letters modified_resumes logs resume
echo "      ✓  Directories ready"

# 3. .env
echo "[3/5] Setting up .env..."
if [ ! -f .env ]; then
    [ -f .env.example ] && cp .env.example .env || touch .env
    echo "      ✓  Created .env — fill in your credentials"
else
    echo "      ✓  .env already exists"
fi

# 4. Resume check
echo "[4/5] Checking resume..."
if ls resume/resume.* &>/dev/null; then
    echo "      ✓  Resume found: $(ls resume/resume.*)"
else
    echo "      ⚠  No resume found — place resume.docx or resume.pdf in: resume/"
fi

# 5. Scheduler hint
echo "[5/5] Scheduler..."
if launchctl list com.autojob.daily &>/dev/null; then
    echo "      ✓  LaunchAgent already installed (08:00 AM daily)"
else
    echo "      •  To install 08:00 AM daily trigger run:  make schedule"
fi

echo ""
echo "══════════════════════════════════════════════"
echo "  Setup complete!"
echo ""
echo "  Next steps:"
echo "    1. Edit .env with your API keys and credentials"
echo "    2. Place your resume at: resume/resume.docx"
echo "    3. make check        — verify everything is configured"
echo "    4. make dry-run      — test (no applications sent)"
echo "    5. make run          — run the full pipeline"
echo "    6. make schedule     — install 08:00 AM auto-trigger"
echo "    7. make dashboard    — open monitoring dashboard"
echo ""
echo "  Quick reference:"
echo "    make help            — see all commands"
echo "    tail -f autojob.log  — live pipeline logs"
echo "══════════════════════════════════════════════"
echo ""
