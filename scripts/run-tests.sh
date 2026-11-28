#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="${ROOT}/helper"
python3 -m unittest discover -s helper/tests -v
node --test extension/shared.test.js
