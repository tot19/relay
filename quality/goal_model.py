# SPDX-License-Identifier: Apache-2.0
"""Bounded watch model. Each check must demonstrate a failure if removed."""

from pathlib import Path
import hashlib, json, os
from model import run, SHA

if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve(strict=True)
    assert __debug__ and hashlib.sha256(jar.read_bytes()).hexdigest() == SHA
    all_runs = {}
    for key in (
        "none",
        "witness",
        "owner",
        "policy",
        "restore",
        "cancel",
        "steer",
        "age",
        "team",
        "flap",
        "duplicate",
        "head",
        "budget",
    ):
        all_runs[key] = run(jar, key, "Goal")
        print(key, all_runs[key]["distinct"], all_runs[key]["result"], flush=True)
    print("RESULT " + json.dumps(all_runs))
