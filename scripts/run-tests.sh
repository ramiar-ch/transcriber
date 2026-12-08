#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="${ROOT}/helper"
if [[ -x /opt/homebrew/bin/python3.12 ]]; then
  PY="/opt/homebrew/bin/python3.12"
elif [[ -x /usr/local/bin/python3.12 ]]; then
  PY="/usr/local/bin/python3.12"
else
  PY="$(command -v python3)"
fi
"$PY" -m unittest discover -s helper/tests -v
node --test extension/shared.test.js
