# SPDX-License-Identifier: Apache-2.0
"""Seeded changes to disposable copies. A timeout or unrelated failure never counts as a kill."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
CHANGES = {
    "experience_retire": (
        "shared/experience.py",
        "item.code is not None",
        "True",
        "invalid evidence selection",
    ),
    "experience_time": (
        "shared/experience.py",
        "now < item.expires",
        "now <= item.expires",
        "invalid evidence selection",
    ),
    "experience_schema": (
        "shared/experience.py",
        "item.schema == schema",
        "True",
        "invalid evidence selection",
    ),
    "provider_scope": (
        "relay/routing.py",
        'strict(item["arguments"]) == {"work_id": work_id}',
        "True",
        "foreign argument accepted",
    ),
    "provider_finish": (
        "relay/streams.py",
        "stop == expected",
        "True",
        "partial finish accepted",
    ),
    "provider_cache": (
        "relay/streams.py",
        "read <= inp",
        "True",
        "impossible usage accepted",
    ),
    "decision_authority": (
        "shared/decision_rules.py",
        "if not f.authorized:",
        "if False:",
        "issued without current proof",
    ),
    "decision_absence": (
        "shared/decision_rules.py",
        'return "deferred", f.source if',
        'return "suppressed", f.source if',
        "unavailable treated as resolved",
    ),
    "decision_once": (
        "shared/decision_rules.py",
        'and item["issued_at"] is None:',
        ":",
        "issued identity replaced",
    ),
    "decision_scope": (
        "shared/decision_rules.py",
        '["note-review/1", team,',
        '["note-review/1",',
        "unscoped candidate",
    ),
    "goal_claim": (
        "shared/goal_rules.py",
        'and source == claim["source"]',
        "and True",
        "stale publication",
    ),
    "goal_rearm": (
        "shared/goal_rules.py",
        'now - g["clear"]["since"] < HOLD',
        "False",
        "unstable recovery",
    ),
    "goal_once": (
        "shared/goal_rules.py",
        'if g["alerted"]:',
        "if False:",
        "repeat generation",
    ),
    "goal_tokens": (
        "shared/goal_rules.py",
        'g["mock_tokens"] + CHARGE <= BUDGET["tokens"]',
        "True",
        "budget escape",
    ),
    "knowledge_expiry": (
        "shared/provenance.py",
        'now < row["expires"]',
        'now <= row["expires"]',
        "knowledge expiry bypass",
    ),
    "index_replay": (
        "shared/provenance.py",
        "and candidate == head",
        "and candidate.manifest == head.manifest",
        "index version bypass",
    ),
    "restore_guide": (
        "shared/checkpoint.py",
        'cut["knowledge"] == authority["knowledge"]',
        "True",
        "restored stale guide",
    ),
    "restore_skew": (
        "shared/checkpoint.py",
        "cut == current and",
        "True and",
        "unsafe restore",
    ),
    "resurrect": (
        "shared/checkpoint.py",
        "if not live:",
        "if False:",
        "revocation resurrected",
    ),
    "placement": (
        "shared/investigation.py",
        'name == "admitted"',
        'name == "record_note"',
        "wrong local activity placement",
    ),
    "jitter": (
        "relay/pacing.py",
        "1 << min(epoch, 4)",
        "1 << min(epoch, 5)",
        "unbounded recovery delay",
    ),
    "deadline": (
        "relay/pacing.py",
        "wait < remaining",
        "wait < 90",
        "retry outside deadline",
    ),
    "rotation": (
        "shared/delivery.py",
        "greatest(due_at,lease_until)",
        "due_at",
        "expired lease starved eligible peer",
    ),
    "namespace": (
        "shared/commands.py",
        "fingerprint([p.team, incident])",
        "fingerprint([incident])",
        "tenant namespace collision",
    ),
    "severity": (
        "relay/policy.py",
        'if t["severity"] == 1:',
        'if t["severity"] == 0:',
        "severity bypass",
    ),
    "version": (
        "shared/investigation.py",
        'if cmd["version"] != w["version"] or cmd["rev"] != w["rev"]:',
        'if cmd["rev"] != w["rev"]:',
        "authorization or CAS disagreement",
    ),
    "epoch": (
        "shared/delivery.py",
        "AND attempts=$4",
        "AND $4::bigint>0",
        "stale claim mutated newer epoch",
    ),
    "membership": (
        "shared/authority.py",
        "if actor is not None:",
        "if False:",
        "FAIL revoked preauthenticated board",
    ),
}


def challenge(kind):
    target, before, after, expected = CHANGES[kind]
    service = kind in ("membership", "epoch", "rotation")
    with TemporaryDirectory(prefix="relay-negative-") as tmp:
        folder = Path(tmp)
        for name in ("shared", "relay", "web", "fixtures", "tests", "tools"):
            shutil.copytree(
                ROOT / name,
                folder / name,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
        shutil.copyfile(ROOT / "multi.py", folder / "multi.py")
        path = folder / target
        source = path.read_text()
        if source.count(before) != 1:
            raise ValueError("Mutation no longer applies: " + kind)
        path.write_text(source.replace(before, after))
        env = dict(os.environ)
        for k in ("RELAY_COVERAGE", "COVERAGE_FILE", "PYTHONPATH"):
            env.pop(k, None)
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "tests/delivery_state.py"
                if kind in ("epoch", "rotation")
                else "tests/quality_smoke.py"
                if service
                else "tests/memory_properties.py"
                if kind.startswith("experience_")
                else "tests/provider_properties.py"
                if kind.startswith("provider_")
                else "tests/decision_properties.py"
                if kind.startswith("decision_")
                else "tests/goal_properties.py"
                if kind.startswith("goal_")
                else "tests/properties.py",
                *(
                    ["guide"]
                    if kind in ("knowledge_expiry", "index_replay", "restore_guide")
                    else []
                ),
            ],
            cwd=folder,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=180,
        )
    output = proc.stdout
    if os.getenv("RELAY_EVIDENCE"):
        (Path(os.environ["RELAY_EVIDENCE"]) / ("mutant-" + kind + ".log")).write_text(
            output.replace(tmp, "<isolated>")
        )
    match = (
        "AssertionError: " + expected
        if kind in ("epoch", "rotation")
        else "Failed checks:"
        if service
        else "Falsifying example:"
    )
    if proc.returncode != 1 or expected not in output or match not in output:
        raise RuntimeError(f"Missing expected kill for {kind}\n" + output[-1200:])
    print("Killed", kind, expected, flush=True)
    return dict(file=target, observed=expected, exit=proc.returncode, detector=match)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--services", action="store_true")
    full = parser.parse_args().services
    print(
        "RESULT "
        + json.dumps(
            {
                k: challenge(k)
                for k in CHANGES
                if k not in ("membership", "epoch", "rotation") or full
            }
        )
    )
