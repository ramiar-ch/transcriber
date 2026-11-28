#!/usr/bin/env bash
# Install the local helper on an Apple Silicon Mac.
# One command: scripts/install-mac.sh
# Skip the login item with: scripts/install-mac.sh --no-login

set -euo pipefail

LOGIN=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-login) LOGIN=0 ;;
    *)
      echo "Unknown option: $1"
      echo "Usage: scripts/install-mac.sh [--no-login]"
      exit 1
      ;;
  esac
  shift
done

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "This installer is for macOS. On this computer, run scripts/start-helper.sh instead."
  exit 1
fi

if [[ "$(uname -m)" != "arm64" ]]; then
  echo "This Mac is $(uname -m), not Apple Silicon."
  echo "Whisper’s GPU acceleration (Metal) needs an M1, M2, M3, or M4 Mac."
  if [[ "${ALLOW_NON_ARM:-}" != "1" ]]; then
    echo "Stop here, or set ALLOW_NON_ARM=1 if you really want to install on this Mac."
    exit 1
  fi
fi

if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew is not installed."
  echo "Install it from https://brew.sh and then run this script again."
  exit 1
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_SUPPORT="$HOME/.meet-transcriber"
CONFIG="$APP_SUPPORT/config.json"
LABEL="com.meet-lesson-transcriber.helper"
PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"

echo "Installing ffmpeg, Python, and whisper.cpp (this includes Metal on Apple Silicon)…"
brew install ffmpeg
brew install python@3.12
brew install whisper.cpp || brew install whisper-cpp

WHISPER=""
if command -v whisper-cli >/dev/null 2>&1; then
  WHISPER="$(command -v whisper-cli)"
fi
if [[ -z "$WHISPER" ]]; then
  for formula in whisper.cpp whisper-cpp; do
    prefix="$(brew --prefix "$formula" 2>/dev/null || true)"
    if [[ -n "$prefix" && -x "$prefix/bin/whisper-cli" ]]; then
      WHISPER="$prefix/bin/whisper-cli"
      break
    fi
  done
fi
if [[ -z "$WHISPER" ]]; then
  echo "whisper-cli was not found after installing whisper.cpp."
  exit 1
fi

FFMPEG="$(command -v ffmpeg || true)"
if [[ -z "$FFMPEG" ]]; then
  echo "ffmpeg was not found after installing it."
  exit 1
fi

PY="$(brew --prefix python@3.12)/bin/python3.12"
if [[ ! -x "$PY" ]]; then
  echo "python3.12 was not found. Homebrew’s python@3.12 formula did not install where expected."
  exit 1
fi

mkdir -p "$APP_SUPPORT" "$HOME/MeetTranscripts"
if [[ ! -f "$CONFIG" ]]; then
  cp "$ROOT/config.example.json" "$CONFIG"
  echo "Created $CONFIG"
else
  echo "Kept your existing config: $CONFIG"
fi
chmod 600 "$CONFIG"

WHISPER_BIN="$WHISPER" FFMPEG_BIN="$FFMPEG" "$PY" - "$CONFIG" <<'PY'
import json, os, sys
path = sys.argv[1]
with open(path, encoding="utf-8") as handle:
    data = json.load(handle)
if data.get("whisper_bin") in (None, "", "whisper-cli"):
    data["whisper_bin"] = os.environ["WHISPER_BIN"]
if data.get("ffmpeg_bin") in (None, "", "ffmpeg"):
    data["ffmpeg_bin"] = os.environ["FFMPEG_BIN"]
with open(path, "w", encoding="utf-8") as handle:
    json.dump(data, handle, indent=2)
    handle.write("\n")
PY

echo "Downloading the English Whisper model (medium.en, about 1.5 GB)…"
"$ROOT/scripts/download-model.sh" medium.en

export PYTHONPATH="$ROOT/helper"
export MEET_TRANSCRIBER_CONFIG="$CONFIG"
if ! "$PY" -m meet_transcriber doctor; then
  echo "Setup is not finished. Fix the lines marked FIX above, then run this script again."
  exit 1
fi

if [[ "$LOGIN" -eq 0 ]]; then
  echo
  echo "Login item skipped. Start the helper yourself with:"
  echo "  $ROOT/scripts/start-helper.sh"
  exit 0
fi

xml_escape() {
  local value="$1"
  value="${value//&/&amp;}"
  value="${value//</&lt;}"
  value="${value//>/&gt;}"
  printf "%s" "$value"
}

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>$(xml_escape "$PY")</string>
    <string>-m</string>
    <string>meet_transcriber</string>
  </array>
  <key>WorkingDirectory</key>
  <string>$(xml_escape "$ROOT")</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PYTHONPATH</key>
    <string>$(xml_escape "$ROOT/helper")</string>
    <key>MEET_TRANSCRIBER_CONFIG</key>
    <string>$(xml_escape "$CONFIG")</string>
    <key>PATH</key>
    <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <key>ThrottleInterval</key>
  <integer>10</integer>
  <key>StandardOutPath</key>
  <string>$(xml_escape "$APP_SUPPORT/helper.log")</string>
  <key>StandardErrorPath</key>
  <string>$(xml_escape "$APP_SUPPORT/helper.log")</string>
</dict>
</plist>
PLIST

UID_NUM="$(id -u)"
launchctl bootout "gui/${UID_NUM}" "$PLIST" >/dev/null 2>&1 || true
if ! launchctl bootstrap "gui/${UID_NUM}" "$PLIST"; then
  launchctl load -w "$PLIST"
fi

echo
echo "The helper is installed and will start when you log in."
echo "Open http://127.0.0.1:17321 to confirm it is running."
echo "Next: paste your Notion token into the config file, then create the Transcripts database."
echo "  open -e $CONFIG"
echo "  $ROOT/scripts/setup-notion.sh --parent \"PASTE_PAGE_LINK\" --students \"PASTE_STUDENTS_LINK\""
echo "Then load the extension folder in Chrome: $ROOT/extension"
echo "Tell your student a lesson is being recorded before you press Start."
