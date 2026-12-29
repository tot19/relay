#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Run from the console of a disposable, operator-isolated Linux VM.
set -eu
cd "$(dirname "$0")/.."
python_bin=${PYTHON:-python3}
check_interfaces() {
    "$python_bin" -S -c 'import socket,sys
try:
    names={n for _,n in socket.if_nameindex()}
except OSError:
    sys.exit("Stop. Unable to verify network isolation.")
if names != {"lo"}:
    sys.exit("Stop. The VM must have only loopback.")
with socket.socket() as s:
    s.bind(("127.0.0.1",0))'
}
check_interfaces
export PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1
export TEMPORAL_VERSION_CHECK_DISABLED=1
"$python_bin" tests/shared_smoke.py
check_interfaces
