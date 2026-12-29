# SPDX-License-Identifier: Apache-2.0
"""Isolated real Temporal dev server, real PostgreSQL and separate worker/API processes."""

from concurrent.futures import ThreadPoolExecutor
import contextlib
import asyncio
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess as sp
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(fn, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if fn():
                return
        except OSError:
            pass
        time.sleep(0.15)
    raise RuntimeError("Timed out waiting for a local test process")


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(8)
        except sp.TimeoutExpired:
            proc.kill()
            proc.wait()


class System:
    def __init__(self, home, stack):
        self.home = home
        self.stack = stack
        self.log = stack.enter_context((home / "process.log").open("w"))
        self.pg = Path(os.environ["PG_BIN"]).resolve()
        self.temporal = Path(os.environ["TEMPORAL_BIN"]).resolve()
        self.db_port = port()
        self.env = {
            k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL", "LD_LIBRARY_PATH")
        }
        self.env.update(
            HOME=str(home),
            RELAY_PG_PORT=str(self.db_port),
            RELAY_DB_PASSWORD_FILE=str(home / "db-pass"),
            RELAY_PROVIDER=os.getenv("TEST_PROVIDER", "rules"),
            PYTHONDONTWRITEBYTECODE="1",
            TEMPORAL_VERSION_CHECK_DISABLED="1",
        )
        self.tokens = {}

    def shell(self, *args):
        return sp.check_output(
            args, cwd=ROOT, env=self.env, stderr=self.log, timeout=30, text=True
        ).strip()

    def launch(self, *args):
        env = self.env
        if os.getenv("RELAY_COVERAGE") and args[:2] == (PY, "multi.py"):
            env = dict(env, COVERAGE_FILE=os.environ["RELAY_COVERAGE"])
            args = (PY, "-m", "coverage", "run", "--rcfile=quality/coverage.ini", *args[1:])
        proc = sp.Popen(args, cwd=ROOT, env=env, stdout=self.log, stderr=self.log)
        self.stack.callback(stop, proc)
        return proc

    def start(self):
        password = self.home / "db-pass"
        password.write_text(secrets.token_urlsafe(32))
        password.chmod(0o600)
        auth = self.home / ".pgpass"
        bootstrap = self.home / "bootstrap"
        bootstrap.write_text(secrets.token_urlsafe(32))
        bootstrap.chmod(0o600)
        auth.write_text(f"127.0.0.1:{self.db_port}:*:relay_admin:{bootstrap.read_text()}\n")
        auth.chmod(0o600)
        admin = {**self.env, "PGPASSFILE": str(auth)}
        pgdata = self.home / "data"
        print(
            self.shell(self.pg / "postgres", "--version"),
            self.shell(self.temporal, "--version"),
            flush=True,
        )
        self.shell(
            self.pg / "initdb",
            "-D",
            pgdata,
            "-U",
            "relay_admin",
            "-E",
            "UTF8",
            "--locale=C",
            "--auth-host=scram-sha-256",
            "--auth-local=trust",
            "--pwfile",
            bootstrap,
        )
        self.shell(
            self.pg / "pg_ctl",
            "-D",
            pgdata,
            "-l",
            self.home / "postgres.log",
            "-o",
            f"-h 127.0.0.1 -c dynamic_shared_memory_type=mmap -c shared_buffers=8MB -c max_connections=30 -c unix_socket_directories='' -p {self.db_port}",
            "-w",
            "start",
        )
        self.stack.callback(self.shell, self.pg / "pg_ctl", "-D", pgdata, "-m", "fast", "-w", "stop")
        # Admin credentials remain confined to setup and fixture assertions.
        sp.run(
            [
                self.pg / "psql",
                "-X",
                "-h",
                "127.0.0.1",
                "-p",
                str(self.db_port),
                "-U",
                "relay_admin",
                "-d",
                "postgres",
                "-v",
                "ON_ERROR_STOP=1",
            ],
            text=True,
            check=True,
            timeout=15,
            env=admin,
            input="CREATE ROLE relay LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD '"
            + password.read_text()
            + "';\n"
            "CREATE DATABASE relay OWNER relay;\n"
            "CREATE DATABASE relay_target OWNER relay;\n",
            stdout=self.log,
            stderr=self.log,
        )
        if self.env["RELAY_PROVIDER"] == "local":
            model_port = port()
            self.env.update(RELAY_MODEL="fixture", RELAY_MODEL_URL=f"http://127.0.0.1:{model_port}/v1")
            self.launch(PY, "tools/fixture_model.py", "--port", str(model_port))
        self.temporal_port = port()
        self.env["RELAY_TEMPORAL_PORT"] = str(self.temporal_port)
        self.start_server()
        self.shell(PY, "multi.py", "init")
        for actor, team, role in (
            ("avi", "atlas", "operator"),
            ("bea", "atlas", "lead"),
            ("cal", "harbor", "lead"),
            ("dev", "atlas", "viewer"),
        ):
            path = self.home / actor
            self.shell(PY, "multi.py", "member", team, role, actor, "--out", path)
            self.tokens[actor] = path.read_text().strip()
        # Temporal picks additional HTTP and metrics ports during startup. Select
        # ours only after its listeners exist, then check the anonymous route first.
        self.api_port = port()
        self.api = self.launch(PY, "multi.py", "serve", "--port", str(self.api_port))
        wait_for(lambda: self.api.poll() is None and self.request(None, "/api/board")[0] == 401)
        wait_for(lambda: self.request("avi", "/api/board")[0] == 200)
        self.worker = self.launch(PY, "multi.py", "worker")

    def start_server(self):
        self.server = self.launch(
            self.temporal,
            "server",
            "start-dev",
            "--headless",
            "--ip",
            "127.0.0.1",
            "--port",
            str(self.temporal_port),
            "--db-filename",
            self.home / "history.db",
            "--log-level",
            "error",
        )

        def healthy():
            with socket.create_connection(("127.0.0.1", self.temporal_port), timeout=1):
                return True

        wait_for(healthy)
        time.sleep(0.6)

    def sql(self, query):
        return sp.check_output(
            [
                self.pg / "psql",
                "-X",
                "-h",
                "127.0.0.1",
                "-U",
                "relay_admin",
                "-p",
                str(self.db_port),
                "-d",
                "relay",
                "-At",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                query,
            ],
            env={**self.env, "PGPASSFILE": str(self.home / ".pgpass")},
            cwd=ROOT,
            timeout=20,
            stderr=self.log,
            text=True,
        ).strip()

    def request(self, who, path, body=None, team=None):
        h = {"Content-Type": "application/json", "X-Relay-Client": "1"}
        if who:
            h["Authorization"] = "Bearer " + self.tokens[who]
        if team:
            h["X-Relay-Team"] = team
        c = http.client.HTTPConnection("127.0.0.1", self.api_port, timeout=95)
        try:
            c.request(
                "GET" if body is None else "POST",
                path,
                json.dumps(body) if body is not None else None,
                h,
            )
            res = c.getresponse()
            return res.status, json.loads(res.read())
        finally:
            c.close()

    def call(self, who, path, body=None, status=200, team=None):
        code, data = self.request(who, path, body, team)
        assert code == status, (path, code, status, str(data)[:160])
        return data


def version(w):
    return {"rev": w["rev"], "version": w["version"]}


def smoke(s):
    call = s.call
    call(None, "/api/board", status=401)
    call("cal", "/api/board", status=403, team="atlas")
    call("dev", "/api/signals", {"case": "pool"}, 403)
    start = {"case": "pool", "incident": "BP-77", "seq": 2, "event_id": "ev-77"}
    first = call("avi", "/api/signals", start)
    print("Started", first, flush=True)
    path = "/api/work/" + first["id"]
    w = call("bea", path)
    assert w["status"] == "approval" and len(w["artifacts"]) == 3, (w["status"], w["history"])
    assert w["result"]["provider"] == s.env["RELAY_PROVIDER"]
    if w["engine"] == "dsh":
        calls = w["result"]["calls"]
        assert len(calls) == 3 and len({c["call_id"] for c in calls}) == 3
        assert all(c["sha256"] in {a["digest"] for a in w["artifacts"]} for c in calls)
        print(
            "DSH and MCP receipt match",
            w["result"]["session_id"],
            [c["name"] for c in calls],
            flush=True,
        )
    assert call("avi", path)["version"] == w["version"]
    call("cal", path, status=404)
    call("cal", path + "/signal", {"case": "pool"}, 404)
    assert not call("cal", "/api/board")["work"]
    call("cal", path + "/evidence/2/ticket", status=404)
    call("cal", path + "/cancel", {**version(w), "reason": "unrelated"}, 404)
    call("avi", path + "/approve", {**version(w), "manifest": w["result"]["manifest"]}, 403)
    assert call("avi", "/api/signals", start)["intake"] == "duplicate"
    call("avi", "/api/signals", dict(start, case="cart"), 409)
    assert call("avi", "/api/signals", dict(start, event_id="old", seq=1))["intake"] == "reordered"
    w = call("bea", path)
    assert w["rev"] == 2 and w["history"][-1]["kind"] == "ignored"
    print("Distinct actors, roles, foreign scope, duplicate and reordered event passed", flush=True)
    with ThreadPoolExecutor(max_workers=2) as ex:
        updates = list(
            ex.map(
                lambda who: s.request(who, path + "/steer", {**version(w), "goal": "Check " + who}),
                ["avi", "bea"],
            )
        )
    assert sorted(i[0] for i in updates) == [200, 409], updates
    current = call("avi", path)
    assert current["version"] == w["version"] + 1
    call("bea", path + "/approve", {**version(w), "manifest": w["result"]["manifest"]}, 409)
    call("bea", path + "/approve", {**version(current), "manifest": "wrong"}, 409)
    approval = {**version(current), "manifest": w["result"]["manifest"], "event_id": "accept-77"}
    with ThreadPoolExecutor(max_workers=2) as ex:
        answers = list(ex.map(lambda _: s.request("bea", path + "/approve", approval), range(2)))
    assert all(status == 200 for status, _ in answers), answers
    current = call("avi", path)
    assert len(current["notes"]) == 1 and current["notes"][0]["actor"] == "bea"
    assert len([e for e in current["history"] if e["kind"] == "approved"]) == 1
    call("avi", path + "/review", {**version(current), "verdict": "accept", "seconds": 62})
    assert call("bea", "/api/board")["ledger"]["accepted"] == 1
    assert call("bea", path + "/approve", approval)["duplicate"]
    print("Concurrent edits, stale approval, duplicate approval, one note and ledger passed", flush=True)


async def replay(system, wid):
    from temporalio.client import Client
    from temporalio.worker import Replayer

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from shared.scope import WorkRef
    from shared.investigation import Investigation

    client = await Client.connect("127.0.0.1:" + str(system.temporal_port))
    handle = client.get_workflow_handle(WorkRef("atlas", wid).workflow_id)
    assert await asyncio.wait_for(handle.result(), 20) == "closed"
    history = await handle.fetch_history()
    await Replayer(workflows=[Investigation]).replay_workflow(history)
    assert len(history.events) > 10
    scheduled = [
        e.activity_task_scheduled_event_attributes.activity_type.name
        for e in history.events
        if e.HasField("activity_task_scheduled_event_attributes")
    ]
    markers = [
        e.marker_recorded_event_attributes.marker_name
        for e in history.events
        if e.HasField("marker_recorded_event_attributes")
    ]
    assert "project" in scheduled and "record_note" in scheduled
    assert "admitted" not in scheduled and "inspect_work" not in scheduled
    assert markers.count("core_local_activity") >= 5
    print("PASS Temporal activity placement", scheduled, markers, flush=True)
    print("PASS Temporal SDK replay on recovered work, events", len(history.events), flush=True)


def recovery(s):
    call = s.call
    signal = {"case": "cart", "incident": "BP-500", "seq": 1, "event_id": "restart-event"}
    work = call("avi", "/api/signals", signal)
    path = "/api/work/" + work["id"]
    before = call("bea", path)
    assert before["status"] == "approval"
    ephemeral = s.home / "recovery-lead"
    s.shell(PY, "multi.py", "member", "atlas", "lead", "recovery-lead", "--out", ephemeral)
    s.tokens["recovery-lead"] = ephemeral.read_text().strip()
    # Simulate operator process death after the target commits and before
    # the activity can acknowledge the write. This code exists only in this test.
    stop(s.worker)
    crash = s.launch(
        PY,
        "-c",
        """import asyncio,os
from shared.activities import Activities
from shared.config import connect_db
from multi import run_worker
original=Activities.commit_note
async def interrupted(self,cmd,w):
    result=await original(self,cmd,w)
    if result['ok']:
        os._exit(73)
    return result
Activities.commit_note=interrupted
async def go():
    await run_worker(await connect_db())
asyncio.run(go())
""",
    )
    intent = {
        **version(before),
        "manifest": before["result"]["manifest"],
        "event_id": "restart-approval",
    }
    with ThreadPoolExecutor(max_workers=1) as ex:
        pending = ex.submit(s.request, "recovery-lead", path + "/approve", intent)
        assert crash.wait(35) == 73
        s.shell(PY, "multi.py", "revoke", "recovery-lead")
        call("recovery-lead", path, status=401)
        assert len(call("avi", path)["notes"]) == 1
        s.worker = s.launch(PY, "multi.py", "worker")
        status, response = pending.result(60)
        assert status == 200, (status, response)
    recovered = call("avi", path)
    receipt = recovered["history"][-1]["data"]["receipt"]
    assert receipt["activity_attempt"] >= 2 and receipt["reconciled"] and len(recovered["notes"]) == 1
    call("recovery-lead", path + "/approve", intent, 401)
    assert recovered["notes"][0]["actor"] == "recovery-lead"
    print("Worker exited after target commit. Recovered receipt", receipt, flush=True)
    # Restart both the real Temporal service (with its dev persistence) and clients.
    stop(s.worker)
    stop(s.api)
    stop(s.server)
    s.start_server()
    s.worker = s.launch(PY, "multi.py", "worker")
    s.api = s.launch(PY, "multi.py", "serve", "--port", str(s.api_port))
    wait_for(lambda: s.request("avi", "/api/board")[0] == 200)
    work = call("bea", path)
    call("avi", path + "/review", {**version(work), "verdict": "accept", "seconds": 41})
    assert len(call("avi", path)["notes"]) == 1
    assert call("avi", "/api/signals", signal)["duplicate"]
    asyncio.run(replay(s, work["id"]))
    print("Temporal service + worker + API restart and same history passed", flush=True)
    # A revoked approver's effect survives, but cannot supply one of the two precedents.
    call("avi", path + "/propose", {}, 409)
    from prior_knowledge import outcome
    valid = outcome(s,"current-approved")
    proposal = call("avi", "/api/work/"+valid+"/propose", {})
    publish = "/api/skills/" + proposal["name"] + "/1/publish"
    call("avi", publish, {}, 403)
    call("bea", publish, {})
    assert call("bea", "/api/board")["skills"][0]["stage"] == "approved"
    assert not call("cal", "/api/board")["skills"]
    evaluation = call("avi", "/api/eval", {"trials": 3})
    call("cal", "/api/eval/" + str(evaluation["id"]), status=404)
    assert evaluation["candidate"]["passed"] == 18 and evaluation["target_writes"] == 0
    assert evaluation["baseline"]["passed"] == 9
    print("Paired evaluation 9/18 baseline and 18/18 candidate, zero mock target writes", flush=True)
    print("Scoped ledger, runbook publication and evaluation passed", flush=True)


def denials(s):
    call = s.call
    result = call("bea", "/api/requests", {"case": "pool", "goal": "Check the change."})
    path = "/api/work/" + result["id"]
    w = call("bea", path)
    call("bea", path + "/approve", {**version(w), "manifest": w["result"]["manifest"]}, 403)
    call("bea", path + "/cancel", {**version(w), "reason": "Cancel this test."})
    assert call("avi", path)["status"] == "cancelled"
    w = call("avi", "/api/signals", {"case": "pool", "event_id": "mismatch"})
    path = "/api/work/" + w["id"]
    state = call("bea", path)
    handoff = "Recheck change ownership on the next sample."
    call("avi", path + "/steer", {**version(state), "goal": handoff})
    state = call("bea", path)
    s.sql(
        "UPDATE snapshots SET digest='altered' WHERE team='atlas' AND work_id='"
        + w["id"]
        + "' AND kind='metric'"
    )
    call("bea", path + "/approve", {**version(state), "manifest": state["result"]["manifest"]}, 403)
    assert not call("avi", path)["notes"]
    call("bea", path + "/evidence/1/metric", status=409)
    advanced = call(
        "avi",
        "/api/signals",
        {
            "incident": state["incident"],
            "case": "old",
            "seq": 2,
            "version": state["version"],
            "event_id": "mismatch-new",
        },
    )
    assert advanced["rev"] == 2 and call("bea", path)["result"]["decision"] == "hold"
    assert call("bea", path)["goal"] == handoff
    call("bea", path + "/approve", {**version(state), "manifest": state["result"]["manifest"]}, 409)
    s.shell(PY, "multi.py", "revoke", "dev")
    call("dev", "/api/board", status=401)
    assert len(s.shell(PY, "multi.py", "export", "atlas").splitlines()) >= 4
    print(
        "Self-approval, cancellation, tampered evidence, revision guard, revocation and local export passed",
        flush=True,
    )


def queued_revocation(s):
    """A lead revoked while their update is queued cannot create a note after restart."""
    file = s.home / "guest"
    s.shell(PY, "multi.py", "member", "atlas", "lead", "guest", "--out", file)
    s.tokens["guest"] = file.read_text().strip()
    wid = s.call("avi", "/api/signals", {"case": "pool", "event_id": "queued-check"})["id"]
    path = "/api/work/" + wid
    w = s.call("guest", path)
    stop(s.worker)
    intent = {**version(w), "event_id": "revoked-in-flight", "manifest": w["result"]["manifest"]}
    with ThreadPoolExecutor(max_workers=1) as executor:
        waiting = executor.submit(s.request, "guest", path + "/approve", intent)
        wait_for(
            lambda: s.sql("select count(*) from requests where event_id='revoked-in-flight'") == "1"
        )
        s.shell(PY, "multi.py", "revoke", "guest")
        s.worker = s.launch(PY, "multi.py", "worker")
        assert waiting.result(45)[0] == 403
    assert not s.call("bea", path)["notes"]
    s.call("guest", path, status=401)
    s.call("avi", path + "/cancel", {**version(w), "reason": "Access withdrawn."})
    print("Revocation between admission and worker restart prevented the queued write", flush=True)


def oidc_session(s):
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    jwks = s.home / "keys"
    jwks.write_text(json.dumps({"keys": [dict(pub, kid="self-hosted-test")]}))
    stop(s.api)
    s.env.update(
        RELAY_AUTH="oidc",
        RELAY_JWKS=str(jwks),
        RELAY_ISSUER="https://identity.example.invalid",
        RELAY_AUDIENCE="relay",
    )
    s.shell(PY, "multi.py", "member", "atlas", "viewer", "eva", "--subject", "subject-2")
    now = int(time.time())

    def token(**changes):
        claims = dict(
            iss=s.env["RELAY_ISSUER"],
            aud="relay",
            sub="subject-2",
            iat=now,
            exp=now + 120,
            team="harbor",
            role="lead",
        )
        return jwt.encode(
            {**claims, **changes}, key, algorithm="RS256", headers={"kid": "self-hosted-test"}
        )

    s.tokens.update(eva=token(), bad=token(aud="other"))
    s.api = s.launch(PY, "multi.py", "serve", "--port", str(s.api_port))
    wait_for(lambda: s.request("eva", "/api/board")[0] == 200)
    board = s.call("eva", "/api/board")
    assert (board["team"], board["role"], board["actor"]) == ("atlas", "viewer", "eva")
    s.call("avi", "/api/board", status=401)
    s.call("bad", "/api/board", status=401)
    s.call("eva", "/api/signals", {"case": "pool"}, 403)
    s.shell(PY, "multi.py", "revoke", "eva")
    s.call("eva", "/api/board", status=401)
    print(
        "Pinned offline JWTs, server-side team and role binding, local-token exclusion and revocation passed",
        flush=True,
    )


def main():
    with tempfile.TemporaryDirectory(prefix="relay-") as folder:
        home = Path(folder)
        with contextlib.ExitStack() as stack:
            system = System(home, stack)
            try:
                system.start()
                smoke(system)
                if os.getenv("TEST_BROWSER"):
                    from team_browser import exercise

                    exercise(system)
                if not os.getenv("TEST_QUICK"):
                    recovery(system)
                    denials(system)
                    queued_revocation(system)
                if os.getenv("TEST_OIDC"):
                    oidc_session(system)
            except BaseException:
                system.log.flush()
                if (home / "postgres.log").exists():
                    print((home / "postgres.log").read_text()[-750:], file=sys.stderr)
                log = (home / "process.log").read_text(errors="replace")
                for secret in system.tokens.values():
                    log = log.replace(secret, "[redacted]")
                print(log[-3200:], file=sys.stderr)
                raise


if __name__ == "__main__":
    main()
