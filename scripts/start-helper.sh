#!/usr/bin/env bash
# Start the helper in this window. Leave the window open while you teach.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONPATH="${ROOT}/helper${PYTHONPATH:+:$PYTHONPATH}"
export MEET_TRANSCRIBER_CONFIG="${MEET_TRANSCRIBER_CONFIG:-$HOME/.meet-transcriber/config.json}"

if [[ ! -f "$MEET_TRANSCRIBER_CONFIG" ]]; then
  mkdir -p "$(dirname "$MEET_TRANSCRIBER_CONFIG")"
  cp "$ROOT/config.example.json" "$MEET_TRANSCRIBER_CONFIG"
  chmod 600 "$MEET_TRANSCRIBER_CONFIG"
  echo "Created $MEET_TRANSCRIBER_CONFIG"
  echo "Paste your Notion token into it before transcripts can be saved to Notion."
fi

if [[ -x /opt/homebrew/bin/python3.12 ]]; then
  PY="/opt/homebrew/bin/python3.12"
elif [[ -x /usr/local/bin/python3.12 ]]; then
  PY="/usr/local/bin/python3.12"
else
  PY="$(command -v python3)"
fi

echo "Helper starting. Open http://127.0.0.1:17321"
echo "Leave this window open. Press Control-C to stop."
exec "$PY" -m meet_transcriber
