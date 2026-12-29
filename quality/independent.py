# SPDX-License-Identifier: Apache-2.0
"""Out-of-tree acceptance client. Use a separately trusted copy against an approved SHA-256."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path, PurePosixPath
import re
import signal
import socket
import subprocess as sp
import sys
import tempfile
import time
from zipfile import ZipFile

PREFIX = "relay-ops-lab-1.2.0-eval/"


def require(ok, label):
    if not ok:
        raise RuntimeError(label)


def digest(b):
    return hashlib.sha256(b).hexdigest()


def extract(archive, root, expected, policy):
    require(digest(archive.read_bytes()) == expected, "Untrusted archive digest")
    with ZipFile(archive) as z:
        entries = z.infolist()
        names = [e.filename for e in entries]
        require(names == sorted(set(names)) and len(names) < 300, "Invalid entry set")
        manifest = {}
        for e in entries:
            name = e.filename.removeprefix(PREFIX)
            require(
                e.filename.startswith(PREFIX)
                and e.file_size <= 512000
                and (e.external_attr >> 16) == 0o100644
                and re.fullmatch("[A-Za-z0-9_./-]+", name)
                and ".." not in PurePosixPath(name).parts
                and not name.startswith("/")
                and str(PurePosixPath(name)) == name,
                "Invalid source entry",
            )
            b = z.read(e)
            out = root / name
            out.parent.mkdir(exist_ok=True, parents=True)
            with out.open("xb") as f:
                f.write(b)
            if name != "SHA256SUMS":
                manifest[name] = digest(b)
    require(
        (root / "SHA256SUMS").read_text()
        == "".join(f"{h}  {n}\n" for n, h in sorted(manifest.items())),
        "Checksum manifest mismatch",
    )
    require(
        (root / "tools/files.txt").read_text().splitlines() == sorted(manifest),
        "Source file list mismatch",
    )
    require(manifest["quality/trust.sha256"] == policy, "Unapproved policy")
    return len(manifest)


def public(py, src, tmp, env, report):
    startup = tmp / "launcher.log"
    with startup.open("w") as log:
        proc = sp.Popen(
            [py, "-B", "tools/try_shared.py"], cwd=src, env=env, stdout=log, stderr=log
        )
        try:
            until = time.monotonic() + 90
            while time.monotonic() < until:
                text = startup.read_text()
                if "Ctrl+C" in text:
                    break
                require(proc.poll() is None, "Launcher exited before readiness")
                time.sleep(0.1)
            else:
                raise TimeoutError("Trial startup timed out")
            port, seed = re.search(
                r"http://127\.0\.0\.1:(\d+)/#/atlas/inbox/(RUN-[0-9A-F]{20})", text
            ).groups()
            secrets = Path(re.search(r"Individual test tokens in (.+?)  \(", text)[1])
            require(
                secrets.resolve().is_relative_to(tmp)
                and (secrets.stat().st_mode & 0o077) == 0,
                "Unexpected credential directory",
            )
            actors = {
                n: (secrets / n).read_text().strip()
                for n in ("avi", "bea", "dev", "cal")
            }
            require(len(set(actors.values())) == 4, "Credentials reused")
            checks = []

            def request(actor, path, body=None, status=200, defer=False):
                client = HTTPConnection("127.0.0.1", int(port), timeout=45)
                headers = {"X-Relay-Client": "1", "Content-Type": "application/json"}
                if defer:
                    headers["Prefer"] = "respond-async"
                if actor:
                    headers["Authorization"] = "Bearer " + actors[actor]
                try:
                    client.request(
                        "GET" if body is None else "POST",
                        "/api/v1/" + path,
                        None if body is None else json.dumps(body),
                        headers,
                    )
                    res = client.getresponse()
                    require(
                        res.status == status,
                        f"Expected {status}, got {res.status} for {path}",
                    )
                    if defer:
                        require(
                            res.getheader("Location")
                            == "/api/v1/deliveries/" + body["event_id"],
                            "Receipt link mismatch",
                        )
                    data = json.loads(res.read())
                    checks.append([actor, path, status])
                    return data
                finally:
                    client.close()

            request(None, "board", status=401)
            request("dev", "work/" + seed)
            goal = {
                "goal": "Verify the isolated release",
                "case": "pool",
                "event_id": "fresh-01",
            }
            request("dev", "requests", goal, 403)
            made = request("avi", "requests", goal)
            path = "work/" + made["id"]
            require(
                request("avi", "requests", goal)["duplicate"], "Missing event receipt"
            )
            w = request("bea", path)
            require(
                len(w["artifacts"]) == 3 and w["status"] == "approval",
                "Evidence missing",
            )
            request("cal", path, status=404)
            request("cal", path + "/evidence/1/metric", status=404)
            intent = dict(
                event_id="approve-1",
                manifest=w["result"]["manifest"],
                version=w["version"],
                rev=w["rev"],
            )
            request("avi", path + "/approve", intent, 403)
            with ThreadPoolExecutor(2) as clients:
                approvals = list(
                    clients.map(
                        lambda _: request("bea", path + "/approve", intent), range(2)
                    )
                )
            read = request("avi", path)
            require(
                all(r["status"] == "review" for r in approvals)
                and len(read["notes"]) == 1
                and read["notes"][0]["actor"] == "bea",
                "Duplicate effect",
            )
            request("bea", path + "/approve", dict(intent, event_id="different"), 409)
            request(
                "avi",
                path + "/review",
                dict(
                    rev=read["rev"],
                    version=read["version"],
                    event_id="finish-1",
                    seconds=27,
                    verdict="accept",
                ),
            )
            require(request("dev", path)["status"] == "closed", "Readback mismatch")
            deferred = dict(goal, event_id="standalone-async")
            receipt = request("avi", "requests", deferred, 202, True)
            require(
                receipt["state"] == "accepted" and "payload" not in receipt,
                "Bad admission",
            )
            ref = "deliveries/" + deferred["event_id"]
            request("cal", ref, status=404)
            request("bea", ref, status=404)
            until = time.monotonic() + 40
            while time.monotonic() < until:
                final = request("avi", ref)
                require(
                    final["id"] == receipt["id"]
                    and final["state"] in ("accepted", "delivered", "completed"),
                    "Bad state",
                )
                if final["state"] == "completed":
                    break
                time.sleep(0.2)
            else:
                raise TimeoutError("No projection after admission")
            require(
                final["delivered_at"]
                and final["finished_at"]
                and final["attempts"] >= 1,
                "Unacknowledged result",
            )
            request("avi", "requests", dict(deferred, goal=deferred["goal"] + " "), 409)
            require(
                request("avi", "requests", deferred)["duplicate"],
                "Lost deferred receipt",
            )
            require(
                len(request("bea", "work/" + receipt["id"])["artifacts"]) == 3,
                "No evidence after delivery",
            )
            # The minimum profile has no MCP, DSH, hosted model or browser dependency.
            args = dict(
                work_id=seed,
                event_id="archive-watch",
                threshold=10,
                interval=4,
                decision_owner="bea",
            )
            watch = request("avi", "goals", args)
            require(
                watch == request("avi", "goals", args), "Changed registration receipt"
            )
            path = "goals/" + seed
            request("cal", path, status=404)
            until = time.monotonic() + 30
            while time.monotonic() < until:
                projection = request("dev", path)["goal"]
                if projection["timers"] and projection["findings"]:
                    break
                time.sleep(0.5)
            else:
                raise TimeoutError("No durable timer or finding")
            (finding,) = projection["findings"]
            require(
                finding["via"] == "direct"
                and finding["excess"] == 11
                and projection["run"] == watch["run"],
                "Core finding mismatch",
            )
            request("cal", "decisions", status=403)
            request("dev", "decisions", status=403)
            (notice,) = request("bea", "decisions")["notices"]
            require(
                notice["owner"] == "bea"
                and notice["work_id"] == seed
                and notice["run"] == watch["run"]
                and notice["evidence_digest"] == finding["source"]["digest"]
                and [notice] == request("bea", "decisions")["notices"],
                "Unstable decision identity",
            )
            stop = dict(version=1, event_id="archive-stop", operation="cancel")
            request("dev", path + "/control", stop, 403)
            request("avi", path + "/control", stop)
            require(
                not request("bea", path)["goal"]["findings"], "Cancelled body retained"
            )
            require(
                not request("bea", "decisions")["notices"],
                "Decision survived cancellation",
            )
            report["core_notice"] = notice
            report["core_watch"] = dict(
                run=watch["run"],
                key=finding["key"],
                timers=projection["timers"],
                via=finding["via"],
            )
            report["http"] = checks
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=35)
                except sp.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=10)
                    raise
        with socket.socket() as s:
            require(
                proc.returncode == 0
                and not secrets.exists()
                and s.connect_ex(("127.0.0.1", int(port))) != 0,
                "Cleanup failed",
            )
        report["cleanup"] = (
            "launcher exited, token directory absent, API listener closed"
        )


def run(opts, out, report):
    policy = os.environ["RELAY_GOLDEN_SHA256"]
    with tempfile.TemporaryDirectory(prefix="accept-") as directory:
        tmp = Path(directory).resolve()
        src = tmp / "source"
        report["files"] = extract(opts.archive, src, opts.sha256, policy)
        env = {
            k: v
            for k, v in os.environ.items()
            if k
            in (
                "PG_BIN",
                "TEMPORAL_BIN",
                "CHROMIUM_PATH",
                "RELAY_GOLDEN_SHA256",
                "RELAY_WHEELS",
                "RELAY_TEST_WHEELS",
                "RELAY_BASE_OCI",
                "RELAY_SCHEMAS",
                "TLC_JAR",
                "OPENSHELL_CLI",
                "PATH",
                "LANG",
                "LC_ALL",
                "LD_LIBRARY_PATH",
                "JAVA_HOME",
            )
        }
        bins = tmp / "env/bin"
        env.update(
            PATH=str(bins) + ":" + env["PATH"],
            HOME=str(tmp),
            TMPDIR=str(tmp),
            PIP_DISABLE_PIP_VERSION_CHECK="1",
            PIP_NO_INDEX="1",
            PYTHONDONTWRITEBYTECODE="1",
            TEMPORAL_VERSION_CHECK_DISABLED="1",
            RELAY_EVIDENCE_PATH=str(out / "suite"),
        )
        with (out / "install.log").open("w") as log:

            def check(cmd, limit=120):
                sp.run(
                    cmd,
                    check=True,
                    cwd=src,
                    env=env,
                    stdout=log,
                    stderr=sp.STDOUT,
                    timeout=limit,
                )

            check([sys.executable, "-I", "-m", "venv", tmp / "env"])
            py = bins / "python"
            install = [
                py,
                "-I",
                "-m",
                "pip",
                "install",
                "--isolated",
                "--no-cache-dir",
                "--no-index",
                "--find-links",
                env["RELAY_WHEELS"],
                "--find-links",
                env["RELAY_TEST_WHEELS"],
                "--require-hashes",
            ]
            check(install + ["-r", "requirements-shared.lock"])
            check([py, "-B", "tools/check_profile.py", "--installed"])
            public(py, src, tmp, env, report)
            print(
                "Core archive launcher, 4 principals, public contract and cleanup passed",
                flush=True,
            )
            check(
                install
                + [
                    v
                    for lock in sorted(src.glob("requirements-*.lock"))
                    for v in ("-r", lock.name)
                ]
            )
            check([py, "-m", "pip", "check"])
            check([py, "-BS", "tools/package.py", tmp / "again.zip"])
            require(
                digest((tmp / "again.zip").read_bytes()) == opts.sha256,
                "Archive rebuild differs",
            )
            report["rebuilt"] = True
            if opts.full:
                check(["sh", "ci/quality.sh"], 1350 + 240 + 362 + 610 + 650)
                suite = json.loads((out / "suite/report.json").read_text())
                require(
                    suite["status"] == "passed"
                    and suite["steps"]["package"]["zip_sha256"] == opts.sha256,
                    "Full release differs",
                )
                report["suite"] = "passed"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--full", action="store_true")
    opts = parser.parse_args()
    os.umask(0o077)
    out = opts.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    report = dict(archive_sha256=opts.sha256, status="failed", full=opts.full)
    try:
        run(opts, out, report)
        report["status"] = "passed"
    finally:
        report["elapsed_s"] = round(time.monotonic() - start, 3)
        (out / "acceptance.json").write_text(json.dumps(report, indent=2) + "\n")
        print(report["status"], out / "acceptance.json")
