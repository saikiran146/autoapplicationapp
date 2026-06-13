#!/usr/bin/env bash
PLIST="${HOME}/Library/LaunchAgents/com.autojob.daily.plist"
launchctl unload "${PLIST}" 2>/dev/null && echo "LaunchAgent unloaded."
rm -f "${PLIST}" && echo "Plist removed."
