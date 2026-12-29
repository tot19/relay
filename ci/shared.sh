#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
cd "$(dirname "$0")/.."
: "${PG_BIN:?set PostgreSQL binary directory}"
: "${TEMPORAL_BIN:?set path to Temporal CLI}"
python_bin=${PYTHON:-python3}
export PYTHONDONTWRITEBYTECODE=1 TEMPORAL_VERSION_CHECK_DISABLED=1 RELAY_TEST_SHARED=1
sh ci/check.sh
"$python_bin" tools/try_shared.py --check
"$python_bin" tests/shared_smoke.py
"$python_bin" tests/probe_smoke.py
if [ "${RELAY_TEST_MCP:-0}" = 1 ]; then
    "$python_bin" tests/public_smoke.py
fi
