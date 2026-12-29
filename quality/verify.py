# SPDX-License-Identifier: Apache-2.0
"""One command, no downloads. Evidence under an operator-selected new private directory."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess as sp
import sys
import time

from guard import ROOT, verify

PY = sys.executable
COVER = [PY, "-m", "coverage"]
RC = "--rcfile=quality/coverage.ini"
RUN = COVER + ["run", RC]
RESTORE_BUDGET = 240
ADDITIONAL = {
    "experience_properties": 45,
    "experience_model": 105,
    "experience_ledger": 145,
    "experience_episodes": 180,
    "provider_model": 85,
    "provider_properties": 45,
    "provider_smoke": 245,
    "decision_model": 95,
    "decision_properties": 45,
    "decisions": 230,
    "adopter": 280,
    "knowledge": 260,
    "knowledge_model": 90,
    "memory_profile": 12,
    "goal_model": 90,
    "goal_properties": 45,
    "goals": 165,
    "goal_faults": 310,
}
LIMITS = {"doctor": 90, "fast": 360, "all": 1200}
REQUIRED = (
    "PG_BIN",
    "TEMPORAL_BIN",
    "TLC_JAR",
    "CHROMIUM_PATH",
    "OPENSHELL_CLI",
    "RELAY_WHEELS",
    "RELAY_TEST_WHEELS",
    "RELAY_SCHEMAS",
    "RELAY_BASE_OCI",
)


def doctor():
    from model import SHA

    if not __debug__ or sys.version_info[:2] != (3, 12) or os.geteuid() == 0:
        raise ValueError("Require non-root CPython 3.12, assertions on")
    for key in REQUIRED:
        if (
            not os.environ.get(key)
            or not Path(os.environ[key]).is_absolute()
            or not Path(os.environ[key]).exists()
        ):
            raise ValueError("Missing absolute local input " + key)
    if hashlib.sha256(Path(os.environ["TLC_JAR"]).read_bytes()).hexdigest() != SHA:
        raise ValueError("Unexpected TLC digest")
    v = {"python": sys.version.split()[0], "tlc_sha256": SHA}
    for name, cmd, pin in [
        ("postgres", [os.environ["PG_BIN"] + "/postgres", "--version"], "16.16"),
        (
            "temporal",
            [os.environ["TEMPORAL_BIN"], "--version"],
            "1.11.0 (Server 1.33.0",
        ),
        ("openshell", [os.environ["OPENSHELL_CLI"], "--version"], "0.1.14"),
        ("java", ["java", "-version"], 'version "21.'),
        ("node", ["node", "--version"], "v24."),
        ("helm", ["helm", "version", "--short"], "v3.19.0"),
        ("kubeconform", ["kubeconform", "-v"], "v0.7.0"),
        ("syft", ["syft", "version"], "1.38.0"),
        ("umoci", ["umoci", "--version"], "version 0.6.0"),
    ]:
        result = sp.check_output(cmd, text=True, stderr=sp.STDOUT, timeout=10).strip()
        if pin not in result:
            raise ValueError("Unexpected " + name + " release")
        v[name] = result.splitlines()[int(name == "syft")]
    return v


def drive(mode, folder):
    started = time.monotonic()
    out = folder.resolve()
    if out == ROOT or out.is_relative_to(ROOT):
        raise ValueError("Keep evidence outside source")
    os.umask(0o077)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    report = dict(
        profile=mode,
        seed=411823,
        budget_s=LIMITS[mode],
        separate_restore_s=RESTORE_BUDGET if mode == "all" else 0,
        additional_s=ADDITIONAL,
        status="running",
        steps={},
        out_of_scope=[
            "production load",
            "live OpenShell, Kubernetes, CNI, Kata",
            "container runtime",
            "air gap",
            "certification",
        ],
    )

    def save():
        report["seconds"] = round(time.monotonic() - started, 3)
        tmp = out / "status.tmp"
        tmp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        tmp.replace(out / "report.json")

    env = {
        k: v
        for k, v in os.environ.items()
        if k
        in (
            *REQUIRED,
            "RELAY_GOLDEN_SHA256",
            "CI",
            "PATH",
            "LANG",
            "LC_ALL",
            "LD_LIBRARY_PATH",
            "JAVA_HOME",
        )
    }
    env.update(
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONHASHSEED="411823",
        PIP_NO_INDEX="1",
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        HOME=str(out / "home"),
        SYFT_CHECK_FOR_APP_UPDATE="false",
        TEMPORAL_VERSION_CHECK_DISABLED="1",
        HYPOTHESIS_STORAGE_DIRECTORY=str(out / "hyp"),
        RELAY_EVIDENCE=str(out),
        COVERAGE_FILE=str(out / ".coverage"),
        RELAY_TEST_SHARED="1",
        RELAY_TEST_MCP="1",
        RELAY_TEST_DSH="1",
        RELAY_TEST_OIDC="1",
        PYTHON=PY,
    )
    Path(env["HOME"]).mkdir()

    def step(name, budget, cmd, required=(), *, structured=False, **extra):
        print("Running", name, flush=True)
        target = out / (name + ".log")
        at = time.monotonic()
        entry = report["steps"][name] = dict(
            status="running", budget_s=budget, log=target.name
        )
        save()
        try:
            # Charge only the new native restore drill to its own clock. Preserve every old budget.
            recovery = report["steps"].get("restore", {}).get("seconds", 0)
            added = sum(
                report["steps"].get(k, {}).get("seconds", 0) for k in ADDITIONAL
            )
            remaining = (
                budget
                if name == "restore" or name in ADDITIONAL
                else LIMITS[mode] - (at - started - recovery - added)
            )
            if remaining <= 0:
                raise TimeoutError("Suite exhausted its time budget")
            with target.open("w") as log:
                p = sp.Popen(
                    cmd,
                    cwd=ROOT,
                    env=dict(env, **extra),
                    stdout=log,
                    stderr=sp.STDOUT,
                    start_new_session=True,
                )
                try:
                    entry["exit"] = p.wait(timeout=min(remaining, budget))
                except BaseException:
                    if p.poll() is None:
                        os.killpg(p.pid, signal.SIGINT)
                        try:
                            p.wait(timeout=15)
                        except sp.TimeoutExpired:
                            os.killpg(p.pid, signal.SIGKILL)
                            p.wait()
                    raise
            b = target.read_bytes()
            entry["log_sha256"] = hashlib.sha256(b).hexdigest()
            data = b.decode(errors="replace")
            if p.returncode or not all(needle in data for needle in required):
                raise RuntimeError("Failed or missing assertions in " + target.name)
            if structured:
                (row,) = [s[7:] for s in data.splitlines() if s.startswith("RESULT ")]
                entry["result"] = json.loads(row)
            if name == "unit":
                total = int(re.search(r"Ran (\d+) tests", data)[1])
                if (
                    total < 102
                    or "skipped" in data.lower()
                    or "unexpected success" in data
                ):
                    raise ValueError("All opt-in checks must run")
                entry["tests"] = total
            if name == "package":
                entry["zip_sha256"] = hashlib.sha256(
                    (out / "source.zip").read_bytes()
                ).hexdigest()
            if name == "inventory":
                sbom = json.loads((out / "core.syft.json").read_text())
                entry["components"] = len(sbom["artifacts"])
                entry["manifest"] = json.loads((out / "image/index.json").read_text())[
                    "manifests"
                ][0]["digest"]
                entry["spdx_sha256"] = hashlib.sha256(
                    (out / "core.spdx.json").read_bytes()
                ).hexdigest()
            entry["status"] = "passed"
        finally:
            if entry["status"] == "running":
                entry["status"] = "failed"
            entry["seconds"] = round(time.monotonic() - at, 3)
            save()

    try:
        report["policy"] = verify()
        if not __debug__ or sys.flags.optimize:
            raise ValueError("No optimization")
        step("tools", 60, [PY, "quality/verify.py", "_inputs"], structured=True)
        step("audit", 45, [PY, "quality/audit.py"], structured=True)
        step(
            "memory_profile",
            ADDITIONAL["memory_profile"],
            [PY, "-BS", "quality/memory_profile.py"],
            structured=True,
        )
        step("pip", 30, [PY, "-m", "pip", "check"])
        step(
            "architecture", 30, [PY, "-BS", "quality/architecture.py"], structured=True
        )
        step(
            "wheels",
            30,
            [PY, "-BS", "tools/check_profile.py", "--wheelhouse", env["RELAY_WHEELS"]],
        )
        step("web", 15, ["node", "--check", "web/app.js"])
        if mode != "doctor":
            step(
                "unit",
                100,
                RUN + ["-m", "unittest", "discover", "-s", "tests", "-v"],
                ["\nOK\n"],
            )
            step("properties", 100, RUN + ["tests/properties.py"], structured=True)
            step(
                "knowledge_model",
                ADDITIONAL["knowledge_model"],
                [PY, "-BS", "quality/knowledge_model.py"],
                structured=True,
            )
            step(
                "goal_properties",
                ADDITIONAL["goal_properties"],
                RUN + ["tests/goal_properties.py"],
                structured=True,
            )
            step(
                "goal_model",
                ADDITIONAL["goal_model"],
                [PY, "-BS", "quality/goal_model.py"],
                structured=True,
            )
            step(
                "decision_properties",
                ADDITIONAL["decision_properties"],
                RUN + ["tests/decision_properties.py"],
                structured=True,
            )
            step(
                "decision_model",
                ADDITIONAL["decision_model"],
                [PY, "-BS", "quality/decision_model.py"],
                structured=True,
            )
            step(
                "provider_properties",
                ADDITIONAL["provider_properties"],
                RUN + ["tests/provider_properties.py"],
                structured=True,
            )
            step(
                "provider_model",
                ADDITIONAL["provider_model"],
                [PY, "-BS", "quality/inference_model.py"],
                structured=True,
            )
            step(
                "experience_properties",
                ADDITIONAL["experience_properties"],
                RUN + ["tests/memory_properties.py"],
                structured=True,
            )
            step(
                "experience_model",
                ADDITIONAL["experience_model"],
                [PY, "-BS", "quality/experience_model.py"],
                structured=True,
            )
            step("model", 120, [PY, "quality/model.py"], structured=True)
            step(
                "mutations",
                260,
                [PY, "quality/mutations.py"]
                + (["--services"] if mode == "all" else []),
                structured=True,
            )
        if mode == "all":
            child = {"RELAY_COVERAGE": env["COVERAGE_FILE"]}
            step(
                "quality",
                190,
                RUN + ["tests/quality_smoke.py"],
                [
                    "PASS authorized read locks membership",
                    "PASS lost response after Temporal",
                    "PASS benchmark readback 2",
                ],
                structured=True,
                **child,
            )
            step(
                "recovery",
                180,
                RUN + ["tests/shared_smoke.py"],
                [
                    "Temporal SDK replay",
                    "Recovered receipt",
                    "queued write",
                    "PASS Temporal activity placement",
                ],
                **child,
            )
            step(
                "mcp",
                110,
                [PY, "tests/public_smoke.py"],
                [
                    "PASS MCP revalidated approved guide",
                    "22 live v1",
                    "MCP to REST retry",
                    "202 receipt schema",
                ],
                **child,
            )
            step(
                "sandbox",
                160,
                RUN + ["tests/probe_smoke.py"],
                ["operator reconciliation", "live revocation"],
                **child,
            )
            step(
                "lint",
                30,
                [PY, "-BS", "tests/openshell_probe.py", "--cli", env["OPENSHELL_CLI"]],
                ["Policy lint passed"],
            )
            step(
                "collaboration",
                200,
                [PY, "tests/shared_smoke.py"],
                [
                    "DSH and MCP receipt match",
                    "Chromium 158.0.8127.0",
                    "390px lead",
                    "offline JWTs",
                ],
                TEST_PROVIDER="dsh",
                TEST_QUICK="1",
                TEST_BROWSER="1",
                TEST_OIDC="1",
                **child,
            )
            step(
                "local",
                100,
                [PY, "tests/shared_smoke.py"],
                ["Concurrent edits"],
                TEST_PROVIDER="local",
                TEST_QUICK="1",
                **child,
            )
            step(
                "browser",
                90,
                [PY, "tests/browser_smoke.py"],
                ["390px navigation", "Chromium 158.0.8127.0"],
            )
            step(
                "replicas",
                330,
                RUN + ["tests/replicas.py"],
                [
                    "generated_leases",
                    "accepted_across_total_outage true",
                    "residual_commands 0",
                    "lost_local_marker",
                ],
                structured=True,
                **child,
            )
            step(
                "outage",
                180,
                [PY, "tests/outage.py"],
                ["BEFORE RECOVERY accepted", "cold True", "PASS CLI aged receipt"],
                structured=True,
                **child,
            )
            step(
                "restore",
                RESTORE_BUDGET,
                RUN + ["tests/restore.py"],
                [
                    "legacy writer rejected",
                    "target committed before local mirror",
                    "Backup-time witness rejected",
                    "two immutable receipts after duplicate and revoked replay",
                    "Temporal lineage missing",
                ],
                structured=True,
                **child,
            )
            step(
                "knowledge",
                ADDITIONAL["knowledge"],
                RUN + ["tests/knowledge_smoke.py"],
                [
                    "PASS single concurrent publication",
                    "PASS paired scoring with zero new effects",
                    "PASS deleted catalog cannot resurrect",
                    "PASS browser displays proof",
                    "PASS restored review cannot revive",
                    "PASS reviewer revoke waits",
                ],
                structured=True,
                **child,
            )
            step(
                "goals",
                ADDITIONAL["goals"],
                RUN + ["tests/goals_smoke.py"],
                [
                    "PASS real scoped FastMCP",
                    "PASS 390px viewer",
                    "PASS Temporal history replay",
                    "PASS reopened after sustained clear",
                    "PASS one concurrent control winner",
                ],
                structured=True,
                **child,
            )
            step(
                "goal_faults",
                ADDITIONAL["goal_faults"],
                RUN + ["tests/goals_faults.py"],
                [
                    "PASS worker exit before publish",
                    "PASS worker exit after publish",
                    "PASS pinned DSH goal",
                    "PASS owner revoked in sleep",
                    "PASS steer fences",
                    "PASS three-store recovery preserves",
                    "PASS all goals read-only",
                ],
                structured=True,
                **child,
            )
            step(
                "decisions",
                ADDITIONAL["decisions"],
                RUN + ["tests/decisions.py"],
                [
                    "PASS eight matched",
                    "PASS post-commit exit 84",
                    "PASS verified clear",
                    "PASS repair permits",
                    "PASS no approval, receipt",
                ],
                structured=True,
                **child,
            )
            step(
                "adopter",
                ADDITIONAL["adopter"],
                RUN + ["tests/adopter.py"],
                [
                    "PASS closed operator browser",
                    "PASS closed browser, timer",
                    "PASS independent lead approved once",
                    "PASS two accepted examples",
                    "PASS team blockers",
                ],
                structured=True,
                **child,
            )
            step(
                "provider_smoke",
                ADDITIONAL["provider_smoke"],
                RUN + ["tests/provider_smoke.py"],
                [
                    "PASS openai first",
                    "PASS bedrock first",
                    "PASS compatible first",
                    "PASS second worker",
                    "PASS cancel fenced",
                    "PASS restart fenced",
                    "PASS revoke fenced",
                    "PASS no approvals or target receipts",
                ],
                structured=True,
                **child,
            )
            step(
                "experience_ledger",
                ADDITIONAL["experience_ledger"],
                RUN + ["tests/ledger_contract.py"],
                [
                    "PASS append-only",
                    "PASS restart and no extra receipt",
                    "PASS generated commands",
                    "PASS restored observation",
                ],
                **child,
            )
            step(
                "experience_episodes",
                ADDITIONAL["experience_episodes"],
                RUN + ["bench/episodes.py", "--out", str(out / "history")],
                [
                    "PASS 9659233a041bda20919afdf5e48b57bec5ad7b05b54cc9a26fc2d14e15510e3c",
                    "PASS independent fact growth",
                ],
                **child,
            )
            step("soak", 250, [PY, "tests/soak.py"], structured=True)
            step("pressure", 410, [PY, "tests/pressure.py"], structured=True)
            step("merge", 30, COVER + ["combine", RC, str(out)])
            step("branches", 30, COVER + ["json", RC, "-o", str(out / "coverage.json")])
            step(
                "ratchet",
                20,
                [PY, "-BS", "quality/guard.py", str(out / "coverage.json")],
                structured=True,
            )
            step("core", 110, ["sh", "ci/profile.sh"])
            step("chart", 60, ["sh", "ci/chart.sh"])
            step(
                "oci",
                140,
                ["sh", "ci/oci.sh"],
                ["Verified local OCI manifest"],
                PROFILE="core",
                RELAY_OUTPUT=str(out / "image"),
            )
            step(
                "rebuild_image",
                160,
                [PY, "-BS", "quality/rebuild_image.py", str(out / "image")],
                ["Matched independent core image"],
            )
            step(
                "sbom",
                90,
                [
                    "syft",
                    "scan",
                    "oci-dir:" + str(out / "image"),
                    "-o",
                    "syft-json=" + str(out / "core.syft.json"),
                    "-o",
                    "spdx-json=" + str(out / "core.spdx.json"),
                ],
            )
            step(
                "inventory",
                20,
                [
                    PY,
                    "-BS",
                    "tools/check_profile.py",
                    "--image-scan",
                    str(out / "core.syft.json"),
                ],
                ["Matched 125 Syft"],
            )
            step(
                "package", 20, [PY, "-BS", "tools/package.py", str(out / "source.zip")]
            )
            step(
                "rebuild", 20, [PY, "-BS", "tools/package.py", str(out / "second.zip")]
            )
            step(
                "compare", 15, ["cmp", str(out / "source.zip"), str(out / "second.zip")]
            )
            # Preserve every observation, including a failed budget. Judge both once.
            failures = []
            try:
                step(
                    "load_budget",
                    20,
                    [PY, "-BS", "quality/load_budget.py", str(out / "soak.json")],
                    structured=True,
                )
            except RuntimeError:
                failures.append("load_budget")
            try:
                step(
                    "pacing",
                    20,
                    [PY, "-BS", "quality/pressure_gate.py", str(out / "pressure.json")],
                    structured=True,
                )
            except RuntimeError:
                failures.append("pacing")
            if failures:
                raise RuntimeError("Guard failure: " + ", ".join(failures))
        report["status"] = "passed"
    except BaseException as exc:
        report["status"] = "failed"
        report["error"] = type(exc).__name__ + ": " + str(exc)[:240]
        raise
    finally:
        save()
        print(report["status"], out / "report.json", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=(*LIMITS, "_inputs"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.mode == "_inputs":
        print("RESULT " + json.dumps(doctor()))
    elif not args.out:
        parser.error("--out must be a new evidence path")
    else:
        drive(args.mode, args.out)
