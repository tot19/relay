# SPDX-License-Identifier: Apache-2.0
"""Relay v1. REST and optional MCP share identity, admission, policy and scoped reads."""

from contextlib import asynccontextmanager, AsyncExitStack
import json
import os
import re
import secrets
import time

from starlette.applications import Starlette
from starlette.responses import Response, JSONResponse
from starlette.routing import Route

from relay.api import WEB
from relay.pacing import Pressure
from relay.contracts import ROOT, Problem, check, load_cases
from .authority import Admission, scoped
from .commands import normalize, submit
from .delivery import reconcilers
from relay.contracts import Principal
from .config import authenticate, connect_db, connect_temporal
from .contract import resolve, spec, CODES
from .ready import healthy
from .deployment import attested
from .barrier import ready
from .runtime import cluster, hosts
from .views import query


class Operations:
    def __init__(self):
        self.cases = load_cases()
        self.admission = Admission()

    async def call(
        self, p: Principal, method, route, body, *, versioned=True, deferred=False
    ):
        _, grant = resolve(method, route, body, legacy=not versioned)
        p.require(grant)
        if route == ["decisions"]:
            from .decision_store import inbox

            check(not deferred, "Synchronous reads only.")
            async with self.admission.slot(p.team, "watch"):
                async with scoped(self.pool, p.team, actor=p) as db:
                    return await inbox(db, p)
        if route[0] == "goals":
            from .goals import goal_request

            check(
                not deferred and (method == "GET" or "event_id" in body),
                "Synchronous goal commands require event IDs.",
            )
            async with self.admission.slot(p.team, "watch"):
                return await goal_request(
                    self.pool, self.client, p, method, route, body
                )
        action = None
        if method == "POST":
            if route in (["signals"], ["requests"]):
                action = route[0][:-1]
            elif (
                len(route) == 3
                and route[0] == "work"
                and route[2] in ("steer", "retry", "approve", "cancel", "review")
            ):
                action = route[2]
        check(
            not deferred or (versioned and action), "Unsupported asynchronous request."
        )
        if action:
            cmd = normalize(
                p, action, route[1] if len(route) == 3 else None, body, self.cases
            )
            async with self.admission.slot(p.team, action):
                return await submit(
                    self.pool,
                    self.client,
                    cmd,
                    deferred=deferred,
                    admission=self.admission,
                )
        async with scoped(self.pool, p.team, actor=p, snapshot=method == "GET") as db:
            return await query(db, p, self.cases, method, route, body)


def boundary(headers, allowed, scheme):
    host = headers.get("host")
    check(host in allowed and len(headers.getlist("host")) == 1, "Invalid host.", 403)
    origin = scheme + "://" + host
    check(
        len(headers.getlist("origin")) <= 1 and headers.get("origin", origin) == origin,
        "Invalid origin.",
        403,
    )


async def identity(pool, h):
    tokens = h.getlist("authorization")
    check(
        len(tokens) == 1 and tokens[0].startswith("Bearer "),
        "Sign in with your own access token.",
        401,
    )
    check(len(h.getlist("x-relay-team")) <= 1, "Ambiguous team.", 403)
    check("x-relay-team" not in h or bool(h.get("x-relay-team")), "Empty team.", 403)
    return await authenticate(pool, tokens[0][7:], h.get("x-relay-team"))


def failure(exc, request_id):
    status = exc.status if isinstance(exc, Problem) else 503
    message = (
        str(exc)
        if isinstance(exc, Problem)
        else "Service unavailable. Check local dependencies."
    )
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else {}
    if isinstance(exc, Pressure):
        headers["Retry-After"] = str(exc.after)
    return JSONResponse(
        {
            "error": message,
            "code": CODES.get(status, "unavailable"),
            "request_id": request_id,
        },
        status_code=status,
        headers=headers,
    )


def object_fields(pairs):
    body = dict(pairs)
    check(len(body) == len(pairs), "Duplicate JSON field.")
    return body


def application(port):
    allowed = hosts(port)
    scheme = "https" if cluster() else "http"
    ops = Operations()
    routes = []
    mcp = None
    if os.getenv("RELAY_MCP", "off") == "enabled":
        from .public_mcp import Endpoint

        mcp = Endpoint(ops, allowed, scheme)
        routes.append(Route("/mcp", mcp, methods=["GET", "POST", "DELETE"]))

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as stack:
            ops.pool = await connect_db()
            stack.push_async_callback(ops.pool.close)
            ops.client = await connect_temporal(lazy=True)
            await attested(ops.pool, ops.client, intake=True)
            await stack.enter_async_context(reconcilers(ops.pool, ops.client))
            if mcp:
                await stack.enter_async_context(mcp.server.session_manager.run())
            yield

    async def handle(request):
        h = request.headers
        boundary(h, allowed, scheme)
        check(not request.url.query, "No query strings.")
        path = request.path_params["path"]
        method = request.method
        if method == "GET" and path in WEB:
            file, mime = WEB[path]
            return Response((ROOT / "web" / file).read_bytes(), media_type=mime)
        if method == "GET" and path == "health":
            return JSONResponse({"status": "ok", "mode": "temporal"})
        if method == "GET" and path == "admission-ready":
            await ready(ops.pool)
            return JSONResponse({"status": "admission-ready"})
        if method == "GET" and path == "ready":
            check(await healthy(ops.pool, ops.client), "Dependencies unavailable.", 503)
            return JSONResponse({"status": "ready"})
        if method == "GET" and path == "openapi.json":
            return JSONResponse(spec())
        check(path.startswith("api/"), "Unknown endpoint.", 404)
        p = await identity(ops.pool, h)
        check(method in ("GET", "POST"), "Unsupported method.", 405)
        body = {}
        if method == "POST":
            check(
                h.getlist("content-type") == ["application/json"]
                and h.getlist("x-relay-client") == ["1"],
                "Use the JSON client.",
                403,
            )
            check(
                "transfer-encoding" not in h
                and 0 < int(h.get("content-length", 0)) <= 16384,
                "Invalid payload length.",
                413,
            )
            body = json.loads(
                (await request.body()).decode("utf-8"), object_pairs_hook=object_fields
            )
            check(isinstance(body, dict), "A JSON object is required.")
        versioned = path.startswith("api/v1/")
        route = path[7 if versioned else 4 :].split("/")
        if versioned:
            request.state.operation = resolve(method, route, body)[0]
        preferences = h.getlist("prefer")
        check(preferences in ([], ["respond-async"]), "Unsupported preference.")
        deferred = bool(preferences)
        result = await ops.call(
            p, method, route, body, versioned=versioned, deferred=deferred
        )
        if (
            versioned
            and isinstance(result.get("id"), str)
            and re.fullmatch(r"RUN-[0-9A-F]{20}", result["id"])
        ):
            request.state.work = result["id"]
        if deferred:
            return JSONResponse(
                result,
                status_code=202,
                headers={
                    "Location": "/api/v1/deliveries/" + result["event_id"],
                    "Preference-Applied": "respond-async",
                },
            )
        return JSONResponse(result)

    async def dispatch(request):
        rid = secrets.token_hex(16)
        started = time.monotonic()
        try:
            res = await handle(request)
        except Problem as exc:
            res = failure(exc, rid)
        except (ValueError, OverflowError, RecursionError):
            res = failure(Problem("Invalid request."), rid)
        except Exception:
            res = failure(None, rid)
        res.headers.update(
            {
                "cache-control": "no-store",
                "x-request-id": rid,
                "x-content-type-options": "nosniff",
                "referrer-policy": "no-referrer",
                "content-security-policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'",
            }
        )
        if os.getenv("RELAY_TRACE_LOG") == "1":
            parent = re.fullmatch(
                r"00-([0-9a-f]{32})-([0-9a-f]{16})-0[01]",
                request.headers.get("traceparent", ""),
            )
            trace = (
                parent[1]
                if parent and int(parent[1], 16) and int(parent[2], 16)
                else rid
            )
            print(
                json.dumps(
                    {
                        "trace_id": trace,
                        "span_id": secrets.token_hex(8),
                        "request_id": rid,
                        "operation": getattr(request.state, "operation", "other"),
                        "http.response.status_code": res.status_code,
                        "duration_ms": round((time.monotonic() - started) * 1000, 2),
                        "work_id": getattr(request.state, "work", None),
                    }
                ),
                flush=True,
            )
        return res

    routes.append(
        Route(
            "/{path:path}",
            dispatch,
            methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"],
        )
    )
    return Starlette(routes=routes, lifespan=lifespan)
