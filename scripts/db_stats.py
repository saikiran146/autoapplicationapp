#!/usr/bin/env python3
"""Print today's job counts by status."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from db.database import db
from datetime import datetime

rows = db.get_all_today()
print(f"Today ({datetime.now().strftime('%Y-%m-%d')}): {len(rows)} jobs")
by_status = {}
for r in rows:
    s = r["status"]
    by_status[s] = by_status.get(s, 0) + 1
for s, n in sorted(by_status.items()):
    print(f"  {s}: {n}")
