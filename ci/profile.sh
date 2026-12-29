#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
cd "$(dirname "$0")/.."
: "${RELAY_WHEELS:?Set path to verified CPython 3.12 wheels}"
export PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
python3 -m venv "$tmp/core"
py=$tmp/core/bin/python
"$py" -m pip install --isolated --no-cache-dir --no-index --find-links "$RELAY_WHEELS" -r requirements-shared.lock
"$py" -m pip check
"$py" tools/check_profile.py --wheelhouse "$RELAY_WHEELS" --installed
PYTHON="$py" RELAY_TEST_SHARED=1 RELAY_TEST_UI=0 RELAY_TEST_MCP=0 RELAY_TEST_DSH=0 RELAY_TEST_OIDC=0 sh ci/check.sh
