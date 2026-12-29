# SPDX-License-Identifier: Apache-2.0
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
        "author",
        "reader",
        "policy",
        "schema",
        "time",
        "withdraw",
        "digest",
        "stale",
        "restore",
    ):
        results[fault] = run(jar, fault, "Experience")
        print(fault, results[fault]["distinct"], flush=True)
    print("RESULT " + json.dumps(results))
