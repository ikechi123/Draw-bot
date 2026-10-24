#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
.venv/bin/python -m pip install --disable-pip-version-check --no-cache-dir -e . --no-deps
.venv/bin/python -m drawbot phase2-prepare
if [[ -f reports/phase2/model.pkl ]]; then
  .venv/bin/python -m drawbot phase2-train
else
  .venv/bin/python -m drawbot phase2-evaluate
fi
.venv/bin/python -m pytest -q
