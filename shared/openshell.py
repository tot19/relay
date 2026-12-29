# SPDX-License-Identifier: Apache-2.0
"""Pinned OpenShell CLI for one pre-approved synthetic diagnostic. No free-form commands."""

import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from relay.contracts import ROOT, check, fingerprint
from .probe_payload import PROBE

POLICY = ROOT / "deploy" / "sandbox-policy.yaml"
POLICY_HASH = "649ad5ae2fded06e2fa1ea3e6c77e53cc63a8ac3828ec20bd187451708a9ba36"
CLI_HASH = "e8f0b6ad0b4fce6d484ef7b9e9e731d41c2618168ea4a24f9599eea6a32f9d73"
WORKSPACE = "relay-probe-atlas"
GATEWAY = "relay-probe"
# A fixed idle main process bounds the diagnostic even if the operator loses the control connection.
IDLE = "import time; time.sleep(120)"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def enabled():
    check(
        os.getenv("RELAY_PROBE") == "openshell-0.1.14",
        "Synthetic OpenShell diagnostics are disabled.",
        403,
    )


def pins():
    enabled()
    image = os.environ["RELAY_PROBE_IMAGE"]
    digest = os.environ["RELAY_PROBE_EFFECTIVE_SHA256"]
    check(
        re.fullmatch(r"[a-z0-9.-]+\.internal(?::[0-9]{1,5})?/[a-z0-9_/-]+@sha256:[a-f0-9]{64}", image),
        "Require a pinned, internal diagnostic image.",
    )
    check(re.fullmatch(r"[a-f0-9]{64}", digest), "Pin the approved effective policy digest.")
    return {
        "image": image,
        "effective": digest,
        "policy": POLICY_HASH,
        "program": sha(PROBE.encode()),
        "workspace": WORKSPACE,
        "gateway": GATEWAY,
    }


def ownership(page, claim):
    """Inspect a complete, bounded workspace listing. Never infer absence on a partial page."""
    check(
        isinstance(page, dict)
        and page.get("next_page_token") == ""
        and type(page.get("sandboxes")) is list,
        "Ambiguous workspace listing.",
    )
    rows = page["sandboxes"]
    check(
        all(
            isinstance(r, dict)
            and r.get("name")
            and r.get("workspace") == WORKSPACE
            and isinstance(r.get("labels"), dict)
            for r in rows
        ),
        "Unrecognized sandbox metadata.",
    )
    found = [
        r for r in rows if r["name"] == claim["name"] or r["labels"].get("relay-claim") == claim["owner"]
    ]
    if not found:
        return None
    check(len(found) == 1, "Sandbox ownership conflict.")
    row = found[0]
    check(
        row["name"] == claim["name"]
        and row["labels"].get("relay-claim") == claim["owner"]
        and row["labels"].get("relay-scope") == claim["input_sha"][:32]
        and type(row.get("id")) is str
        and row["id"],
        "Mismatched sandbox ownership.",
    )
    return row


def verify_policy(response, claim):
    """Use the effective policy payload, not the CLI rendering or a global policy."""
    check(
        isinstance(response, dict)
        and response.get("scope") == "sandbox"
        and response.get("status") == "effective"
        and response.get("sandbox") == claim["name"]
        and response.get("policy_source") == "sandbox",
        "Unexpected effective policy scope.",
    )
    policy = response.get("policy")
    check(
        isinstance(policy, dict) and policy and fingerprint(policy) == claim["pins"]["effective"],
        "Unexpected effective policy.",
    )
    for key in ("network_policies", "networkPolicies"):
        check(policy.get(key, {}) == {}, "The diagnostic requires zero network exceptions.")
    return fingerprint(policy)


class OpenShell:
    def __init__(self, cli, home=None):
        self.cli = Path(cli)
        self.home = home
        self.profile = None
        check(
            self.cli.is_absolute()
            and self.cli.is_file()
            and not self.cli.is_symlink()
            and sha(self.cli.read_bytes()) == CLI_HASH,
            "Require the pinned Linux OpenShell CLI.",
        )
        check(sha(POLICY.read_bytes()) == POLICY_HASH, "Authored policy changed.")
        if home is not None:
            self.profile = pins()
            check(
                home.is_absolute()
                and home.is_dir()
                and not home.is_symlink()
                and home.stat().st_uid == os.getuid()
                and not home.stat().st_mode & 0o077,
                "Require a private gateway home.",
            )

    @classmethod
    async def configured(cls):
        enabled()
        driver = cls(os.environ["RELAY_PROBE_CLI"], Path(os.environ["RELAY_PROBE_HOME"]))
        await driver.lint()
        return driver

    async def _call(self, *args, stdin=None, timeout=12, offline=False):
        with tempfile.TemporaryDirectory(prefix="relay-os-") as tmp:
            env = dict(
                HOME=tmp, PATH="/usr/bin:/bin", LANG="C.UTF-8", OPENSHELL_TELEMETRY_ENABLED="false"
            )
            if not offline:
                enabled()
                check(self.home is not None and self.profile == pins(), "Gateway access disabled.")
                env.update(HOME=str(self.home), OPENSHELL_GATEWAY=GATEWAY, OPENSHELL_WORKSPACE=WORKSPACE)
            proc = await asyncio.create_subprocess_exec(
                str(self.cli),
                *args,
                cwd=tmp,
                env=env,
                stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                output, _ = await asyncio.wait_for(proc.communicate(stdin), timeout=timeout)
            finally:
                if proc.returncode is None:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                    await proc.wait()
            check(proc.returncode == 0 and len(output) < 2_000_000, "OpenShell operation failed.", 503)
            return output.strip()

    async def lint(self):
        check(
            await self._call("--version", offline=True) == b"openshell 0.1.14",
            "OpenShell version mismatch.",
        )
        await self._call("policy", "lint", str(POLICY), offline=True)

    async def find(self, claim):
        page = await self._call("sandbox", "list", "--page-size", "100", "--output", "json")
        return ownership(json.loads(page), claim)

    async def create(self, claim):
        check(
            claim["pins"] == self.profile and sha(POLICY.read_bytes()) == POLICY_HASH,
            "Policy or image drift.",
        )
        await self._call(
            "sandbox",
            "create",
            "--name",
            claim["name"],
            "--from",
            self.profile["image"],
            "--label",
            "relay-claim=" + claim["owner"],
            "--label",
            "relay-scope=" + claim["input_sha"][:32],
            "--no-auto-providers",
            "--no-create-retry",
            "--no-tty",
            "--detach",
            "--policy",
            str(POLICY),
            "--cpu",
            "500m",
            "--memory",
            "512Mi",
            "--timeout",
            "45",
            "--restart-policy",
            "never",
            "--approval-mode",
            "manual",
            "--",
            "/usr/bin/python3",
            "-I",
            "-c",
            IDLE,
            timeout=60,
        )

    async def verify(self, claim):
        raw = await self._call("policy", "get", claim["name"], "--full", "--output", "json")
        return verify_policy(json.loads(raw), claim)

    async def run_probe(self, claim, payload):
        check(
            sha(payload) == claim["input_sha"] and claim["pins"] == self.profile,
            "Diagnostic inputs changed.",
        )
        output = await self._call(
            "sandbox",
            "exec",
            "--timeout",
            "12",
            "--no-tty",
            "--no-login-shell",
            claim["name"],
            "--",
            "/usr/bin/python3",
            "-I",
            "-c",
            PROBE,
            stdin=payload,
            timeout=17,
        )
        check(output == b"RELAY_PROBE_OK " + claim["input_sha"].encode(), "Diagnostic receipt mismatch.")
        return sha(output)

    async def delete(self, claim):
        # The state machine checks the immutable resource ID immediately before this call.
        await self._call("sandbox", "delete", claim["name"], timeout=20)
