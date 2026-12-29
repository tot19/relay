# SPDX-License-Identifier: Apache-2.0
"""One provider admission, two distinct turns, at most three unique tool receipts."""

from model import run, SHA
import os, json, hashlib
from pathlib import Path

if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"])
    assert __debug__ and hashlib.sha256(jar.read_bytes()).hexdigest() == SHA
    results = {}
    for fault in (
        "none",
        "witness",
        "team",
        "role",
        "agent",
        "policy",
        "revision",
        "cancel",
        "partial",
        "repeat",
    ):
        results[fault] = run(jar, fault, "Inference")
        print(fault, results[fault]["distinct"], flush=True)
    print("RESULT " + json.dumps(results))
