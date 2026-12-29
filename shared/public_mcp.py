# SPDX-License-Identifier: Apache-2.0
"""Opt-in MCP server for Relay clients. No privileged service token or direct effect tools."""

import secrets
from importlib import metadata
from typing import Any
from pydantic import StrictInt
from starlette.requests import Request
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.fastmcp.server import Settings
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from relay.contracts import check, Problem
from .api import boundary, failure, identity
from .contract import CODES


class Endpoint:
    def __init__(self, ops, allowed, scheme):
        self.allowed, self.scheme, self.ops = allowed, scheme, ops
        check(metadata.version("mcp") == "1.29.0", "Install the pinned MCP lock.", 503)
        Settings.model_rebuild()
        guard = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed,
            allowed_origins=[scheme + "://" + h for h in allowed],
        )
        server = self.server = FastMCP(
            "relay-v1",
            stateless_http=True,
            json_response=True,
            log_level="ERROR",
            max_request_body_size=32768,
            transport_security=guard,
        )
        read = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
        write = ToolAnnotations(
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        )

        async def call(ctx, route, body=None):
            try:
                member = ctx.request_context.request.scope["relay_identity"]
                return await ops.call(
                    member, "GET" if body is None else "POST", route, body or {}
                )
            except Problem as exc:
                raise ToolError(
                    CODES.get(exc.status, "unavailable") + ": " + str(exc)
                ) from None
            except Exception:
                raise ToolError("unavailable") from None

        @server.tool(annotations=read)
        async def list_investigations(ctx: Context) -> dict[str, Any]:
            """List visible investigation IDs, status and versions for your team."""
            board = await call(ctx, ["board"])
            return {
                "work": [
                    {k: w[k] for k in ("id", "rev", "status", "version", "updated")}
                    for w in board["work"]
                ]
            }

        @server.tool(annotations=read)
        async def get_investigation(work_id: str, ctx: Context) -> dict[str, Any]:
            """Read a team investigation, timeline and artifact index."""
            return await call(ctx, ["work", work_id])

        @server.tool(annotations=read)
        async def investigation_status(work_id: str, ctx: Context) -> dict[str, Any]:
            """Fetch the current version before a handoff."""
            return await call(ctx, ["work", work_id, "status"])

        @server.tool(annotations=read)
        async def get_evidence(
            work_id: str, rev: StrictInt, kind: str, ctx: Context
        ) -> dict[str, Any]:
            """Read a verified ticket, metric or change snapshot."""
            return await call(ctx, ["work", work_id, "evidence", str(rev), kind])

        @server.tool(annotations=read)
        async def related_knowledge(work_id: str, ctx: Context) -> dict[str, Any]:
            """Revalidate one reviewed team guide against live evidence. No note authority."""
            return await call(ctx, ["work", work_id, "knowledge"])

        @server.tool(annotations=write)
        async def submit_goal(
            case: str, goal: str, event_id: str, ctx: Context
        ) -> dict[str, Any]:
            """Create a synthetic investigation. Reuse the event ID only on retry."""
            return await call(
                ctx, ["requests"], dict(case=case, goal=goal, event_id=event_id)
            )

        @server.tool(annotations=write)
        async def steer_investigation(
            work_id: str,
            goal: str,
            rev: StrictInt,
            version: StrictInt,
            event_id: str,
            ctx: Context,
        ) -> dict[str, Any]:
            """Change a team handoff at an exact revision and version."""
            return await call(
                ctx,
                ["work", work_id, "steer"],
                dict(goal=goal, rev=rev, version=version, event_id=event_id),
            )

        @server.tool(annotations=read)
        async def list_decisions(ctx: Context) -> dict[str, Any]:
            """List only current, actionable mock note reviews personally assigned to this lead."""
            return await call(ctx, ["decisions"])

        @server.tool(annotations=read)
        async def get_goal(work_id: str, ctx: Context) -> dict[str, Any]:
            """Inspect the recurring signal goal. Return only current findings and scoped audit metadata."""
            return await call(ctx, ["goals", work_id])

        @server.tool(annotations=write)
        async def create_goal(
            work_id: str,
            threshold: StrictInt,
            interval: StrictInt,
            event_id: str,
            ctx: Context,
            decision_owner: str | None = None,
        ) -> dict[str, Any]:
            """Opt into the read-only connection watch. Interval is in seconds and threshold in percentage points."""
            return await call(
                ctx,
                ["goals"],
                dict(
                    work_id=work_id,
                    threshold=threshold,
                    interval=interval,
                    **({"decision_owner": decision_owner} if decision_owner is not None else {}),
                    event_id=event_id,
                ),
            )

        @server.tool(annotations=write)
        async def control_goal(
            work_id: str,
            operation: str,
            version: StrictInt,
            event_id: str,
            ctx: Context,
            threshold: StrictInt | None = None,
            decision_owner: str | None = None,
        ) -> dict[str, Any]:
            """Pause, resume, steer the margin, assign future decisions, or cancel an owned recurring goal."""
            payload = dict(operation=operation, version=version, event_id=event_id)
            if decision_owner is not None:
                payload["decision_owner"] = decision_owner
            if threshold is not None:
                payload["threshold"] = threshold
            return await call(ctx, ["goals", work_id, "control"], payload)

        self.transport = server.streamable_http_app()

    async def __call__(self, scope, receive, send):
        request = Request(scope)
        try:
            boundary(request.headers, self.allowed, self.scheme)
            check(not request.url.query, "No query strings.")
            principal = await identity(self.ops.pool, request.headers)
            check(request.method == "POST", "Stateless MCP accepts POST only.", 405)
            # Bind the verified principal to this HTTP request alone. Strip credentials before SDK dispatch.
            scope = dict(
                scope,
                relay_identity=principal,
                headers=[
                    (k, v) for k, v in scope["headers"] if k.lower() != b"authorization"
                ],
            )
        except Exception as exc:
            return await failure(exc, secrets.token_hex(16))(scope, receive, send)
        await self.transport(scope, receive, send)
