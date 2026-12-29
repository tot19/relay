# SPDX-License-Identifier: Apache-2.0
"""One short-lived loopback FastMCP endpoint per authorized workflow attempt."""

import hmac
import json
import secrets
import socket
import threading
import time
from contextlib import contextmanager

from . import evidence, providers
from .contracts import EVIDENCE, check, fingerprint
from .policy import safe_advice


class Capability:
    """The random, short-lived bearer grants only a single work ID on this listener."""

    def __init__(self, app, wid, grant, due):
        self.app = app
        self.wid = wid
        self.expected = grant.encode()
        self.due = due

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        from starlette.requests import Request
        from starlette.responses import Response

        request = Request(scope, receive)
        auth = request.headers.getlist("authorization")
        if (
            scope["path"] != "/mcp"
            or "origin" in request.headers
            or time.time() >= self.due
            or len(auth) != 1
            or not hmac.compare_digest(auth[0].encode(), self.expected)
        ):
            return await Response(status_code=403)(scope, receive, send)
        if request.method != "POST":
            return await Response(status_code=405)(scope, receive, send)
        try:
            size = int(request.headers.get("content-length", "0"))
            check(
                0 < size <= 32768 and "transfer-encoding" not in request.headers,
                "Invalid request.",
            )
            raw = await request.body()
            msg = json.loads(raw)
            method = msg["method"]
            check(
                method
                in {
                    "server/discover",
                    "initialize",
                    "notifications/initialized",
                    "tools/list",
                    "tools/call",
                    "ping",
                },
                "Method outside scope.",
            )
            if method == "tools/call":
                params = msg["params"]
                check(
                    params["name"] in {"read_" + key for key in EVIDENCE}
                    and params["arguments"] == {"work_id": self.wid},
                    "Out of scope.",
                )
        except Exception:
            return await Response(status_code=403)(scope, receive, send)

        consumed = False

        async def replay():
            nonlocal consumed
            if consumed:
                return await receive()
            consumed = True
            return {"type": "http.request", "body": raw, "more_body": False}

        await self.app(scope, replay, send)


@contextmanager
def endpoint(wid, due, reader):
    import uvicorn

    grant = "Bearer " + secrets.token_urlsafe(36)
    server = evidence.server(reader, http=True)
    app = Capability(server.streamable_http_app(), wid, grant, due)
    config = uvicorn.Config(
        app,
        log_config=None,
        access_log=False,
        ws="none",
        proxy_headers=False,
        timeout_graceful_shutdown=1,
    )
    service = uvicorn.Server(config)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        thread = threading.Thread(
            target=service.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not service.started:
                check(
                    thread.is_alive() and time.monotonic() < deadline,
                    "MCP startup failed.",
                    502,
                )
                time.sleep(0.01)
            yield f"http://127.0.0.1:{sock.getsockname()[1]}/mcp", grant
        finally:
            app.due = 0
            service.should_exit = True
            thread.join(3)


def execute(work, authorize):
    wid = work["id"]
    session_id = wid + "-" + work["attempt_id"]
    observed = {}

    def read(requested, kind):
        check(
            requested == wid and kind in EVIDENCE and kind not in observed,
            "Read refused.",
            403,
        )
        records = authorize()
        observed[kind] = records[kind]
        return observed[kind]

    with endpoint(wid, work["due"], read) as (url, grant):
        plan = work.get("tool_plan")
        response = providers.dsh(wid, work["goal"], session_id, url, grant, plan)
    check(
        response["session_id"] == session_id and tuple(observed) == EVIDENCE,
        "Missing scoped reads.",
        502,
    )
    check(
        fingerprint(response["records"]) == fingerprint(observed),
        "DSH evidence mismatch.",
        502,
    )
    calls = response["calls"]
    check(len({c["call_id"] for c in calls}) == len(EVIDENCE), "Repeated call ID.", 502)
    for key, call in zip(EVIDENCE, calls, strict=True):
        check(
            call["name"] == "mcp__relay__read_" + key
            and call["sha256"] == fingerprint(observed[key]),
            "Mismatched tool receipt.",
            502,
        )
    return (
        observed,
        None if plan is not None else safe_advice(response["advice"], observed),
        {"session_id": session_id, "calls": calls},
    )
