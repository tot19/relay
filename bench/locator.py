# SPDX-License-Identifier: Apache-2.0
"""Offline adapter conformance. Only a ranking of public synthetic references crosses this boundary."""

import json, sys, hashlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared.provenance import Hit, exact_hit, NAME


def ref(team, n):
    return hashlib.sha256(f"{team}/example/{n}".encode()).hexdigest()


def contract():
    for team in ("atlas", "harbor"):
        for operation, version in (
            ("seed", 1),
            ("current", 1),
            ("update", 2),
            ("current", 2),
            ("restart", 2),
            ("current", 2),
            ("delete", 2),
            ("missing", 2),
        ):
            yield dict(
                team=team,
                op=operation,
                name=NAME,
                version=version,
                manifest=ref(team, version),
            )


def validate(answers):
    assert len(answers) == 8
    for item, answer in zip(
        (r for r in contract() if r["op"] in ("current", "missing")),
        answers,
        strict=True,
    ):
        if item["op"] == "missing":
            assert answer is None
        else:
            assert (
                type(answer) is dict
                and set(answer) == {"team", "name", "version", "manifest"}
                and type(answer["version"]) is int
            )
            team = item["team"]
            assert exact_hit(
                Hit(**answer), Hit(team, NAME, item["version"], item["manifest"]), team
            )


if __name__ == "__main__":
    assert __debug__
    if len(sys.argv) == 1:
        for op in contract():
            print(json.dumps(op))
    elif len(sys.argv) == 2:
        payload = Path(sys.argv[1]).read_bytes()
        assert len(payload) <= 4096
        validate([json.loads(line) for line in payload.splitlines()])
        print("PASS transcript only. No backend, deletion or access attestation.")
    else:
        raise ValueError("Expect zero arguments or one reply file")
