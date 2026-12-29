# SPDX-License-Identifier: Apache-2.0
"""Run exhaustive TLC and require semantic counterexamples from controlled mutants."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SHA = "660e7b331afbf57249801377f8352d12d953c838bf94e1dedd6b4c42bc6766c8"


def run(jar, mutation, module="Receipt"):
    live = module == "Fairness" and mutation in {"starve", "hog"}
    prop = "NoRecovery" if mutation == "witness" else "Safety"
    spec = (
        "SPECIFICATION Spec\nPROPERTY Progress"
        if module == "Fairness" and mutation != "witness"
        else "INIT Init\nNEXT Next"
    )
    fault = "none" if mutation == "witness" else mutation
    with tempfile.TemporaryDirectory(prefix="relay-model-") as td:
        root = Path(td)
        (root / (module + ".tla")).write_bytes((HERE / (module + ".tla")).read_bytes())
        (root / (module + ".cfg")).write_text(
            f'{spec}\nCONSTANT Fault = "{fault}"\nINVARIANT {prop}\n'
        )
        proc = subprocess.run(
            [
                "java",
                "-XX:+UseParallelGC",
                "-Xmx384m",
                "-cp",
                str(jar),
                "tlc2.TLC",
                "-nowarning",
                "-deadlock",
                "-workers",
                "1",
                "-seed",
                "411823",
                "-fp",
                "0",
                "-config",
                (module + ".cfg"),
                module,
            ],
            cwd=root,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=60,
        )
    log = proc.stdout
    counts = re.search(
        r"([\d,]+) states generated, ([\d,]+) distinct states found", log
    )
    good = mutation == "none"
    witness = re.findall(r"State \d+: <(\w+)", log)
    expected = (
        "Model checking completed. No error has been found." in log
        and proc.returncode == 0
        if good
        else f"Invariant {prop} is violated" in log
        and proc.returncode != 0
        and len(witness) >= 3
    )
    if live:
        expected = (
            re.search(r"Temporal propert(?:y Progress was|ies were) violated", log)
            and proc.returncode != 0
            and "Back to state" in log
            and "Recover" in witness
            and "Turn" in witness
        )
    if not counts or not expected:
        raise SystemExit("TLC unexpected result for " + mutation + "\n" + log[-2600:])
    total, unique = (int(v.replace(",", "")) for v in counts.groups())
    if good and unique < 1000:
        raise SystemExit(f"Vacuous state space {unique}")
    needed = (
        {"Lose", "Revoke", "Reconcile"}
        if module == "Receipt"
        else {"Crash", "Claim", "Expire", "Arrive", "Decide", "Project"}
    )
    if module == "Fairness":
        needed = {"Recover", "Turn"}
    if module == "Inference":
        needed = {"Reserve", "Throttle", "Read", "Publish", "Crash", "Replay"}
    if module == "Decision":
        needed = {"Outage", "Repair", "Dispatch", "Crash"}
    if module == "Goal":
        needed = {"Claim", "Crash", "Publish", "Wait", "Advance"}
    if module == "Experience":
        needed = {"Discover", "Advance", "Restore", "Resume", "Use"}
    if module == "Knowledge":
        needed = {"Discover", "Restore", "Resume", "Use"}
    if module == "Restore":
        needed = {"Restore", "Open", "Reconcile"}
    if mutation == "witness" and not needed <= set(witness):
        raise SystemExit("Missing recovery trace")
    out = os.environ.get("RELAY_EVIDENCE")
    if out:
        (Path(out) / ("tlc-" + module.lower() + "-" + mutation + ".log")).write_text(
            log
        )
    return dict(
        generated=total,
        distinct=unique,
        transitions=total - 1,
        trace=witness,
        property="Progress"
        if live
        else "Safety + Progress"
        if module == "Fairness" and good
        else prop,
        result="safe within bounds"
        if good
        else "reachable"
        if mutation == "witness"
        else "counterexample",
    )


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve(strict=True)
    if hashlib.sha256(jar.read_bytes()).hexdigest() != SHA:
        raise SystemExit("Unexpected TLC jar")
    checks = {}
    for name in ("none", "witness", "revoke", "scope", "version", "double", "receipt"):
        checks[name] = run(jar, name)
        print(name, checks[name], flush=True)
    checks["outbox"] = {}
    for name in (
        "none",
        "witness",
        "drop",
        "fence",
        "duplicate",
        "auth",
        "order",
        "premature",
    ):
        checks["outbox"][name] = run(jar, name, "Delivery")
        print("Delivery", name, checks["outbox"][name], flush=True)
    checks["fairness"] = {}
    for name in ("none", "witness", "drop", "hog", "starve"):
        checks["fairness"][name] = run(jar, name, "Fairness")
        print("Fairness", name, checks["fairness"][name], flush=True)
    checks["restore"] = {}
    for name in (
        "none",
        "witness",
        "skew",
        "stale",
        "revoked",
        "pin",
        "grant",
        "redo",
        "loss",
    ):
        checks["restore"][name] = run(jar, name, "Restore")
        print("Restore", name, checks["restore"][name], flush=True)
    print("RESULT " + json.dumps(checks, sort_keys=True))
