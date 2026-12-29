#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
set -eu
cd "$(dirname "$0")/.."
: "$RELAY_GOLDEN_SHA256" "$RELAY_EVIDENCE_PATH"
test "$(printf '%s' "$RELAY_GOLDEN_SHA256" | wc -c)" = 64
printf '%s  quality/trust.sha256\n' "$RELAY_GOLDEN_SHA256" | sha256sum -c -
sha256sum -c quality/trust.sha256
export CI=true
exec python -B quality/verify.py all --out "$RELAY_EVIDENCE_PATH"
