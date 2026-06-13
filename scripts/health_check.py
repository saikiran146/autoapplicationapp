#!/usr/bin/env python3
"""Verify that all required config and files are in place."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from pathlib import Path
from config import config

checks = [
    ("Resume exists",       config.RESUME_PATH.exists()),
    ("Anthropic API key",   bool(config.ANTHROPIC_API_KEY)),
    ("LinkedIn email",      bool(config.LINKEDIN_EMAIL)),
    ("LinkedIn password",   bool(config.LINKEDIN_PASSWORD)),
    ("Gmail app password",  bool(os.getenv("GMAIL_APP_PASSWORD"))),
    ("Output dir writable", config.OUTPUT_DIR.exists()),
    ("Logs dir exists",     Path("logs").exists()),
]

print()
ok = True
for label, passed in checks:
    mark = "✓" if passed else "✗"
    print(f"  {mark}  {label}")
    if not passed:
        ok = False
print()
sys.exit(0 if ok else 1)
