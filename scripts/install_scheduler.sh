#!/usr/bin/env bash
# Installs the macOS LaunchAgent so the pipeline runs at 08:00 AM Mon-Fri.
# Run once: bash scripts/install_scheduler.sh
set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLIST_SRC="${PROJECT_DIR}/launchagent/com.autojob.daily.plist"
PLIST_DST="${HOME}/Library/LaunchAgents/com.autojob.daily.plist"
LABEL="com.autojob.daily"

echo "Project directory: ${PROJECT_DIR}"

# Create logs directory
mkdir -p "${PROJECT_DIR}/logs"

# Stamp the real project path into the plist
sed "s|REPLACE_WITH_PROJECT_PATH|${PROJECT_DIR}|g" \
    "${PLIST_SRC}" > "${PLIST_DST}"

echo "Plist written to: ${PLIST_DST}"

# Unload existing agent if present
launchctl list | grep -q "${LABEL}" && \
    launchctl unload "${PLIST_DST}" 2>/dev/null || true

# Load the agent
launchctl load -w "${PLIST_DST}"

echo ""
echo "✓  LaunchAgent installed. Pipeline will run at 08:00 AM Mon–Fri."
echo ""
echo "Useful commands:"
echo "  launchctl list ${LABEL}               # check status"
echo "  launchctl start ${LABEL}              # trigger immediately"
echo "  launchctl stop ${LABEL}               # stop a running run"
echo "  launchctl unload ${PLIST_DST}         # remove the schedule"
echo "  tail -f ${PROJECT_DIR}/logs/launchd_out.log  # live logs"
echo ""
