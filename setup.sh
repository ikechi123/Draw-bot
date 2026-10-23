#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
.venv/bin/python -m pip install --disable-pip-version-check --no-cache-dir -e . --no-deps
.venv/bin/python -m drawbot prepare
.venv/bin/python -m drawbot evaluate
.venv/bin/python -m pytest -q
