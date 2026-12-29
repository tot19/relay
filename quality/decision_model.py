# SPDX-License-Identifier: Apache-2.0
"""Check decision commit and cached read mutants. A recovered deferred item must be reachable."""

from pathlib import Path
import hashlib, json, os
from model import run, SHA

if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve(strict=True)
    assert __debug__ and hashlib.sha256(jar.read_bytes()).hexdigest() == SHA
    result = {}
    for key in (
        "none",
        "witness",
        "lead",
        "assigned",
        "current",
        "scope",
        "pending",
        "proof",
        "policy",
        "cached",
        "lost",
        "duplicate",
    ):
        result[key] = run(jar, key, "Decision")
        print(key, result[key]["distinct"], result[key]["result"], flush=True)
    print("RESULT " + json.dumps(result))
