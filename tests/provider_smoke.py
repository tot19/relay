# SPDX-License-Identifier: Apache-2.0
"""Local SDK send doubles plus a loopback-compatible server, all through real Relay services."""

import asyncio
import json
import os
from pathlib import Path
import sys
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cold import rig
from pressure import send
from shared_smoke import stop, wait_for, PY, version
from adopter import tool, terminal
from test_provider import config, rule
from provider_double import sse_data

API = "/api/v1/"
REPORT = {"providers": [], "cases": []}


def passed(name):
    REPORT["cases"].append(name)
    print("PASS", name, flush=True)


def deploy(f, vendor):
    f.halt()
    env = config(f.home, [rule(vendor, timeout=5 if vendor == "compatible" else 8)])
    f.env.update(
        RELAY_MCP="enabled",
        **{k: v for k, v in env.items() if k.startswith("RELAY") and "KEY" not in k},
    )
    f.api = f.launch(PY, "multi.py", "serve", "--port", str(f.api_port))
    wait_for(lambda: f.request("avi", API + "board")[0] == 200)
    # Worker-only fake credentials. The compatible worker is the released entry point.
    clean = f.env.copy()
    try:
        f.env.update(env)
        if vendor == "compatible":
            f.worker = f.launch(PY, "multi.py", "worker")
        else:
            f.worker = f.launch(PY, "tests/provider_worker.py", "worker")
    finally:
        f.env = clean


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        state = self.server
        assert (
            self.path == "/v1/chat/completions" and "Authorization" not in self.headers
        )
        request = json.loads(self.rfile.read(int(self.headers["content-length"])))
        assert request["stream"] and request["model"] == "fixture"
        wid = request["messages"][0]["content"].split()[3].strip(".")
        first = "tools" in request
        state.sent.append((wid, first))
        mode = state.mode
        data = sse_data(wid, first)
        if mode == "hold":
            state.wait.set()
            state.release.wait(8)
        if mode == "rate":
            state.mode = "ok"
            return self.send_error(429)
        if mode == "bad":
            data = data.replace(b'"total_tokens": 70', b'"total_tokens": false')
        if mode == "cut":
            data = data[:-18]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            for i in range(0, len(data), 33):
                self.wfile.write(data[i : i + 33])
        except OSError:
            pass


def inspect(f, vendor, wid):
    path = API + "work/" + wid
    work = f.call("bea", path)
    assert work["status"] == "approval", (work["status"], work["history"][-1])
    assert work == tool(f, "dev", "get_investigation", work_id=wid)
    tool(f, "cal", "get_investigation", "not_found", work_id=wid)
    f.call("cal", path, status=404)
    item = work["result"]
    assert (
        item["provider"] == "routed"
        and item["via"] == "mcp"
        and item["session_id"].startswith(wid)
    )
    assert [c["call_id"] for c in item["calls"]] == [f"turn_{i}" for i in range(3)]
    assert {c["sha256"] for c in item["calls"]} == {
        a["digest"] for a in work["artifacts"]
    }
    info = item["inference"]
    assert info["provider"] == vendor and info["retries"] == (
        1 if vendor == "compatible" else 0
    )
    usage = info["usage"]
    assert (
        usage["cost_usd"] is None
        and usage["total_tokens"] == 140
        and usage["cached_read_tokens"] == 8
    )
    for marker in [
        "private-test-value-",
        "synthetic-session",
        "FAKEXXX",
        "RELAY_OPENAI_KEY_DIR",
    ]:
        assert marker not in str(work)
    REPORT["providers"].append(
        dict(
            work=wid,
            real_reads=len(item["calls"]),
            provider=vendor,
            usage=usage,
            retries=info["retries"],
        )
    )
    passed(
        vendor + " first and final stream, scoped DSH receipts, matching REST and MCP"
    )


async def refused_second_attempt(cmd, w):
    from shared.inference import permitted
    from shared.config import connect_db
    from relay.routing import select, AGENT

    pool = await connect_db()
    try:
        return not await permitted(
            pool, cmd, w, select("atlas", AGENT), "TRY-" + "f" * 16, reserve=True
        )
    finally:
        await pool.close()


def run(f, server):
    deploy(f, "openai")
    for bad in ("model", "provider", "api_key", "endpoint", "region", "agent"):
        f.call(
            "avi",
            API + "signals",
            dict(case="pool", event_id="bad", **{bad: "ignored"}),
            400,
        )
    f.call("cal", API + "signals", dict(case="pool", event_id="unbound"), 403)
    f.call("dev", API + "signals", dict(case="pool", event_id="denied"), 403)
    assert f.sql("SELECT count(*) FROM requests") == "0"
    passed(
        "unbound tenant, reader and model or endpoint overrides denied before admission"
    )
    w = tool(
        f,
        "avi",
        "submit_goal",
        case="pool",
        event_id="signed-in",
        goal="UNTRUSTED_GOAL",
    )
    inspect(f, "openai", w["id"])
    deploy(f, "bedrock")
    wid = terminal(f, "avi", "signals", dict(case="pool", event_id="signed-aws"))["id"]
    inspect(f, "bedrock", wid)
    deploy(f, "compatible")
    server.mode = "rate"
    cmd = dict(case="pool", event_id="local-compatible")
    with ThreadPoolExecutor(max_workers=2) as clients:
        rows = list(
            clients.map(lambda _: f.call("avi", API + "signals", cmd), range(2))
        )
    wid = rows[0]["id"]
    assert rows[1]["id"] == wid
    inspect(f, "compatible", wid)
    assert server.sent == [(wid, True), (wid, True), (wid, False)], server.sent
    assert f.call("avi", API + "signals", cmd)["duplicate"] and len(server.sent) == 3
    passed(
        "acknowledged throttle retried once, concurrent admission and resubmission did not replay"
    )
    for mode in ("bad", "cut"):
        server.mode = mode
        count = len(server.sent)
        row = f.call("avi", API + "signals", dict(case="pool", event_id=mode))
        assert row["status"] == "failed" and len(server.sent) == count + 1
        assert not f.call("dev", API + "work/" + row["id"])["result"]
    passed("malformed usage and lost final frame stop without a fallback")
    for mode in ("timeout", "cancel", "restart", "revoke"):
        server.wait.clear()
        server.release.clear()
        server.mode = "hold"
        count = len(server.sent)
        actor = "avi" if mode != "revoke" else "bea"
        request = dict(case="pool", event_id="wait-" + mode)
        code, opened, _ = send(f, actor, "signals", request)
        assert code == 202 and server.wait.wait(24)
        key = opened["id"]
        route = "work/" + key
        view = f.call("dev", API + route)
        assert view["status"] == "triaging"
        if mode == "timeout":
            from unittest.mock import patch

            command = json.loads(
                f.sql("SELECT payload FROM requests WHERE event_id='wait-timeout'")
            )
            body = json.loads(
                f.sql("SELECT body FROM work_view WHERE body->>'status'='triaging'")
            )
            with patch.dict(os.environ, f.env, clear=True):
                assert asyncio.run(refused_second_attempt(command, body))
            passed("second worker cannot take over a claimed provider send")
        if mode == "cancel":
            assert (
                send(
                    f,
                    "bea",
                    route + "/cancel",
                    dict(**version(view), reason="Stop work", event_id="stop"),
                )[0]
                == 202
            )
        if mode == "restart":
            f.worker.kill()
            f.worker.wait(6)
            f.worker = f.launch(PY, "multi.py", "worker")
            server.release.set()
        if mode == "revoke":
            f.shell(PY, "multi.py", "revoke", actor)
        try:
            wait_for(lambda: f.call("dev", API + route)["status"] == "failed", 65)
        finally:
            server.release.set()
        observed = f.call("dev", API + route)
        assert (
            not observed["result"]
            and not observed["artifacts"]
            and observed["attempts"] == 1
        )
        details = observed["history"][-1]["data"]
        if mode == "timeout":
            assert details["provider_failure"] == "deadline"
        if mode in ("cancel", "revoke"):
            assert details["provider_failure"] == "withdrawn", details
        if mode == "cancel":
            assert (
                f.call(
                    "avi",
                    API + route + "/cancel",
                    dict(
                        **version(observed),
                        reason="Close interrupted work",
                        event_id="close",
                    ),
                )["status"]
                == "cancelled"
            )
        if mode == "restart":
            assert f.call("avi", API + "signals", request)["duplicate"]
        assert len(server.sent) == count + 1
        passed(
            mode
            + " fenced the in-flight attempt without publishing advice or repeating a send"
        )
    assert f.admin("relay_target", "SELECT count(*) FROM receipts") == "0"
    assert (
        f.sql("SELECT count(*) FROM journal WHERE entries->>'kind'='approved'") == "0"
    )
    REPORT.update(
        target_receipts=0,
        approvals=0,
        loopback_sends=len(server.sent),
        claims=int(
            f.sql("SELECT count(*) FROM requests WHERE model_attempt IS NOT NULL")
        ),
    )
    assert REPORT["claims"] == 9 and REPORT["loopback_sends"] == 9
    passed("no approvals or target receipts")


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 30000), Provider) as server:
        server.sent = []
        server.mode = "ok"
        server.wait = threading.Event()
        server.release = threading.Event()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with rig() as f:
                run(f, server)
        finally:
            server.release.set()
            server.shutdown()
    print("RESULT " + json.dumps(REPORT))
