# SPDX-License-Identifier: Apache-2.0
"""Check independently anchored release policy. There is deliberately no update mode."""

import hashlib
import os
from pathlib import Path
import json
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def verify(root=ROOT, env=None):
    values = os.environ if env is None else env
    pin = (root / "quality/PIN").read_text().strip()
    trust = (root / "quality/trust.sha256").read_bytes()
    override = values.get("RELAY_GOLDEN_SHA256")
    if (values.get("CI") and not override) or override is not None and override != pin:
        raise ValueError("Missing or mismatched protected CI anchor")
    if hashlib.sha256(trust).hexdigest() != pin:
        raise ValueError("Policy manifest changed")
    seen = set()
    for line in trust.decode().splitlines():
        m = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9._/-]+)", line)
        if not m:
            raise ValueError("Malformed trust entry")
        sha, name = m.groups()
        path = root / name
        if (
            name in seen
            or not path.is_relative_to(root)
            or path.resolve() != path
            or hashlib.sha256(path.read_bytes()).hexdigest() != sha
        ):
            raise ValueError("Protected change: " + name)
        seen.add(name)
    if (
        not {
            "quality/architecture.py",
            "quality/golden.txt",
            "quality/guard.py",
            "quality/floors.json",
            "quality/verify.py",
        }
        <= seen
    ):
        raise ValueError("Incomplete trust manifest")
    return pin


def coverage(data, floors):
    measured = {}
    for name, (lines, statements, branches, possible) in floors.items():
        d = data["files"][name]["summary"]
        a, b, c, e = (
            d[k] for k in ("covered_lines", "num_statements", "covered_branches", "num_branches")
        )
        if not (
            0 < lines <= statements
            and 0 <= branches <= possible
            and b >= statements
            and e >= possible
            and a <= b
            and c <= e
            and a * statements >= lines * b
            and c * possible >= branches * e
        ):
            raise ValueError(f"Coverage regression {name} observed {a}/{b} lines {c}/{e} branches")
        if possible == 0 and e and c != e:
            raise ValueError("Uncovered new branch in " + name)
        measured[name] = [a, b, c, e]
    return measured


if __name__ == "__main__":
    pin = verify()
    metrics = {}
    if len(sys.argv) == 2:
        data = json.loads(Path(sys.argv[1]).read_text())
        if not data["meta"]["branch_coverage"]:
            raise ValueError("Branch data missing")
        metrics = coverage(data, json.loads((ROOT / "quality/floors.json").read_text()))
        metrics["total"] = [
            data["totals"][k]
            for k in ("covered_lines", "num_statements", "covered_branches", "num_branches")
        ]
    print("RESULT " + json.dumps(dict(pin=pin, coverage=metrics)))
