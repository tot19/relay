#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
cd "$(dirname "$0")/.."
unset RELAY_CASES RELAY_HOME RELAY_PROVIDER RELAY_ACCESS_FILE RELAY_TOKEN RELAY_MODEL RELAY_MODEL_URL RELAY_TOOLS
export PYTHONDONTWRITEBYTECODE=1
python_bin=${PYTHON:-python3}
"$python_bin" -S tools/check_profile.py
"$python_bin" -m unittest discover -s tests -v
if command -v node >/dev/null; then
    node --check web/app.js
fi
if [ "${RELAY_TEST_UI:-0}" = "1" ]; then
    "$python_bin" tests/browser_smoke.py
fi
