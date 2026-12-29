# SPDX-License-Identifier: Apache-2.0
"""Read-only evidence. The server receives a lookup already bound to a principal."""

import asyncio
import importlib.metadata
import json
import os
import threading

from .contracts import EVIDENCE, check, identifier


def snapshot(case, number, revision):
    return {
        "ticket": {
            "source": "Mock ITSM",
            "number": number,
            "state": "Open",
            "revision": revision,
            "service": case["service"],
            "severity": case["severity"],
        },
        "metric": {
            "source": "Metric archive",
            "name": case["metric"],
            "unit": case["unit"],
            "threshold": case["threshold"],
            "series": case["series"],
            "age_min": case["metric_age"],
        },
        "change": {
            "source": "Change log",
            "summary": case["change"],
            "age_min": case["change_age"],
            "correlated": case["correlated"],
        },
    }


def mode():
    setting = os.getenv("RELAY_TOOLS", "auto")
    check(setting in {"auto", "direct", "mcp"}, "RELAY_TOOLS must be auto, direct or mcp.")
    if setting == "direct":
        return "direct"
    try:
        pinned = importlib.metadata.version("mcp") == "1.29.0"
    except importlib.metadata.PackageNotFoundError:
        pinned = False
    check(pinned or setting == "auto", "Install requirements-mcp.lock for this mode.", 503)
    return "mcp" if pinned else "direct"


_settings_lock = threading.Lock()


def server(reader, *, http=False):
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations
    from mcp.server.fastmcp.server import Settings

    # Resolve the pinned SDK’s lifespan annotation after FastMCP is importable.
    with _settings_lock:
        Settings.model_rebuild()

    mcp = FastMCP("relay-evidence", log_level="ERROR", stateless_http=http, json_response=http)
    readonly = ToolAnnotations(readOnlyHint=True, openWorldHint=False)

    @mcp.tool(annotations=readonly)
    def read_ticket(work_id: str) -> dict:
        """Read a synthetic incident ticket for the current scope."""
        return reader(identifier(work_id), "ticket")

    @mcp.tool(annotations=readonly)
    def read_metric(work_id: str) -> dict:
        """Read a synthetic metric window and age in minutes."""
        return reader(identifier(work_id), "metric")

    @mcp.tool(annotations=readonly)
    def read_change(work_id: str) -> dict:
        """Read the change record, including absence or staleness."""
        return reader(identifier(work_id), "change")

    return mcp


async def discover_and_read(session, work_id):
    names = {tool.name for tool in (await session.list_tools()).tools}
    check(names == {"read_" + k for k in EVIDENCE}, "Unexpected evidence tools.", 502)
    records = {}
    for kind in EVIDENCE:
        response = await session.call_tool("read_" + kind, {"work_id": work_id})
        check(not response.isError, "Evidence unavailable.", 502)
        records[kind] = response.structuredContent or json.loads(response.content[0].text)
    return records


async def _collect(work_id, lookup):
    from mcp.shared.memory import create_connected_server_and_client_session

    async with create_connected_server_and_client_session(server(lookup)) as session:
        return await discover_and_read(session, work_id)


def collect(work_id, records, via):
    def scoped(requested, kind=None):
        check(requested == work_id, "Work not found.", 404)
        return records[kind] if kind else records

    return asyncio.run(_collect(work_id, scoped)) if via == "mcp" else scoped(work_id)
