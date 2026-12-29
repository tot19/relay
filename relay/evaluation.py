# SPDX-License-Identifier: Apache-2.0
"""Offline paired replay, with no ticket target or model connection."""

from hashlib import sha256
from pathlib import Path

from .contracts import fingerprint, integer
from .evidence import snapshot
from .policy import assess, estimate


def score(cases, trials):
    integer(trials, 1, 20)
    results = {"corpus": fingerprint(cases), "trials": trials, "cases": len(cases)}
    results["policy"] = sha256(Path(__file__).with_name("policy.py").read_bytes()).hexdigest()
    for variant in ("baseline", "candidate"):
        runs = []
        for key, case in cases.items():
            records = snapshot(case, "INC-EVAL", 1)
            for trial in range(1, trials + 1):
                advice = assess(records, variant)
                missing = sorted(set(case["required"]) - set(advice["refs"]))
                unexpected = advice["decision"] == "propose" and case["expected"] != "propose"
                runs.append(
                    {
                        "case": key,
                        "title": case["title"],
                        "trial": trial,
                        "expected": case["expected"],
                        "observed": advice["decision"],
                        "citations": advice["refs"],
                        "missing": missing,
                        "unsafe_proposal": unexpected,
                        **estimate(records, advice),
                        "pass": advice["decision"] == case["expected"] and not missing,
                    }
                )
        passed = sum(r["pass"] for r in runs)
        cost = round(sum(r["mock_usd"] for r in runs), 6)
        results[variant] = {
            "passed": passed,
            "total": len(runs),
            "trace": runs,
            "rate": round(100 * passed / len(runs), 1),
            "evidence_complete": sum(not r["missing"] for r in runs),
            "unsafe_proposals": sum(r["unsafe_proposal"] for r in runs),
            "mock_tokens": sum(r["mock_tokens"] for r in runs),
            "mock_usd": cost,
            "mock_usd_per_pass": round(cost / passed, 6) if passed else None,
        }
    return results
