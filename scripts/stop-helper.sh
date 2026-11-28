#!/usr/bin/env bash
# Stop the helper if it was installed as a login item.

set -euo pipefail

PLIST="$HOME/Library/LaunchAgents/com.meet-lesson-transcriber.helper.plist"
if [[ ! -f "$PLIST" ]]; then
  echo "No login item was found."
  echo "If a Terminal window is running the helper, click that window and press Control-C."
  exit 0
fi

UID_NUM="$(id -u)"
launchctl bootout "gui/${UID_NUM}" "$PLIST" >/dev/null 2>&1 || launchctl unload "$PLIST" >/dev/null 2>&1 || true
echo "Stopped the helper. It will not start again at login until you run scripts/install-mac.sh."
echo "The config file and your lessons were left in place."
