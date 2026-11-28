#!/usr/bin/env bash
# Create the Transcripts database in Notion.
# Usage: scripts/setup-notion.sh --parent "PAGE LINK" --students "STUDENTS DATABASE LINK"

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONPATH="${ROOT}/helper${PYTHONPATH:+:$PYTHONPATH}"
export MEET_TRANSCRIBER_CONFIG="${MEET_TRANSCRIBER_CONFIG:-$HOME/.meet-transcriber/config.json}"

if [[ -x /opt/homebrew/bin/python3.12 ]]; then
  PY="/opt/homebrew/bin/python3.12"
elif [[ -x /usr/local/bin/python3.12 ]]; then
  PY="/usr/local/bin/python3.12"
else
  PY="$(command -v python3)"
fi

exec "$PY" -m meet_transcriber setup-notion "$@"
