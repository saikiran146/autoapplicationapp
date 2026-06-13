PYTHON  = venv/bin/python3
PROJECT = $(shell pwd)

.PHONY: setup run dry-run report schedule unschedule trigger-now \
        dashboard logs log-errors db-stats db-reset check \
        docker-build docker-run docker-dashboard help

# ── Setup ─────────────────────────────────────────────────────────────────────
setup:
	bash setup.sh

# ── Run ───────────────────────────────────────────────────────────────────────
run:
	$(PYTHON) main.py

dry-run:
	$(PYTHON) main.py --dry-run

report:
	$(PYTHON) main.py --report-only

# ── Scheduling (macOS LaunchAgent) ────────────────────────────────────────────
schedule:
	bash scripts/install_scheduler.sh

unschedule:
	bash scripts/uninstall_scheduler.sh

trigger-now:
	launchctl start com.autojob.daily
	@echo "Pipeline triggered — follow with: make logs"

# ── Dashboard ─────────────────────────────────────────────────────────────────
dashboard:
	$(PYTHON) -m streamlit run dashboard.py --server.port 8501

# ── Logs ──────────────────────────────────────────────────────────────────────
logs:
	tail -f autojob.log

log-errors:
	grep -i "error\|fail\|warn" autojob.log | tail -50

# ── Database ──────────────────────────────────────────────────────────────────
db-stats:
	$(PYTHON) scripts/db_stats.py

db-reset:
	@read -p "Delete jobs.db and start fresh? [y/N] " ans; \
	[ "$$ans" = "y" ] && rm -f jobs.db && echo "Database deleted." || echo "Cancelled."

# ── Health check ──────────────────────────────────────────────────────────────
check:
	$(PYTHON) scripts/health_check.py

# ── Docker (optional local container run) ────────────────────────────────────
docker-build:
	docker compose build

docker-run:
	docker compose up app

docker-dashboard:
	docker compose up dashboard

# ── Help ──────────────────────────────────────────────────────────────────────
help:
	@echo ""
	@echo "AutoJob — Laptop-Local Pipeline"
	@echo "─────────────────────────────────────────────────"
	@echo "  make setup          First-time installation"
	@echo "  make check          Verify config and credentials"
	@echo "  make dry-run        Fetch + score, no applying"
	@echo "  make run            Full pipeline (fetch → score → apply → email)"
	@echo "  make report         Re-generate today's Excel report"
	@echo "  make dashboard      Open Streamlit dashboard on :8501"
	@echo ""
	@echo "  make schedule       Install 08:00 AM Mon-Fri trigger (LaunchAgent)"
	@echo "  make unschedule     Remove the daily trigger"
	@echo "  make trigger-now    Fire the pipeline right now"
	@echo ""
	@echo "  make logs           Live log tail"
	@echo "  make log-errors     Show recent errors/warnings"
	@echo "  make db-stats       Today's job counts by status"
	@echo "  make db-reset       Wipe database (asks for confirmation)"
	@echo ""
	@echo "  make docker-build   Build local Docker image"
	@echo "  make docker-run     Run pipeline in Docker"
	@echo "  make docker-dashboard  Dashboard in Docker"
	@echo ""
