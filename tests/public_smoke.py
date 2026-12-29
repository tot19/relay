# SPDX-License-Identifier: Apache-2.0
"""Exercise Relay through official MCP clients and the v1 HTTP interface."""

import asyncio
from contextlib import AsyncExitStack, ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from jsonschema import Draft202012Validator
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from shared_smoke import System, ROOT, PY, version

NAMES = {
    "list_decisions",
    "create_goal",
    "control_goal",
    "get_goal",
    "related_knowledge",
    "list_investigations",
    "get_investigation",
    "investigation_status",
    "get_evidence",
    "submit_goal",
    "steer_investigation",
}


async def approved_knowledge(s, wid):
    for actor, foreign in [("avi", False), ("cal", True)]:
        async with AsyncExitStack() as stack:
            http = await stack.enter_async_context(
                httpx.AsyncClient(
                    headers={"Authorization": "Bearer " + s.tokens[actor]},
                    trust_env=False,
                )
            )
            rx, tx, _ = await stack.enter_async_context(
                streamable_http_client(
                    f"http://127.0.0.1:{s.api_port}/mcp",
                    http_client=http,
                    terminate_on_close=False,
                )
            )
            peer = await stack.enter_async_context(ClientSession(rx, tx))
            await peer.initialize()
            ret = await peer.call_tool("related_knowledge", arguments={"work_id": wid})
            if foreign:
                assert ret.isError and "not_found" in ret.content[0].text
            else:
                assert not ret.isError and ret.structuredContent == s.call(
                    actor, "/api/v1/work/" + wid + "/knowledge"
                )
    print("PASS MCP revalidated approved guide and denied foreign reader", flush=True)


def contract_roundtrip(s):
    """Exercise every documented operation and validate observed JSON shapes."""
    spec = s.call(None, "/openapi.json")
    tested = set()

    def run(who, template, body=None, expected=200, **ids):
        pattern = "/api/v1/" + template
        op = spec["paths"][pattern]["post" if body is not None else "get"]
        if body is not None:
            Draft202012Validator(
                op["requestBody"]["content"]["application/json"]["schema"]
            ).validate(body)
        data = s.call(who, pattern.format(**ids), body, status=expected)
        schema = op["responses"][str(expected)]["content"]["application/json"]["schema"]
        if "$ref" in schema:
            schema = spec["components"]["schemas"]["Error"]
        Draft202012Validator(schema).validate(data)
        tested.add(op["operationId"])
        return data

    run("avi", "board")
    for event in ("v1-1", "v1-2"):
        w = run("avi", "signals", dict(case="cart", event_id=event))
        wid = w["id"]
        assert (
            run("avi", "deliveries/{event_id}", event_id=event)["state"] == "completed"
        )
        run("avi", "work/{id}/status", id=wid)
        state = run("bea", "work/{id}", id=wid)
        run(
            "avi",
            "work/{id}/evidence/{rev}/{kind}",
            id=wid,
            rev=w["rev"],
            kind="metric",
        )
        run(
            "avi",
            "work/{id}/retry",
            dict(**version(w), event_id=event + "-retry"),
            409,
            id=wid,
        )
        w = run(
            "avi",
            "work/{id}/steer",
            dict(**version(w), event_id=event + "-steer", goal="Inspect metric."),
            id=wid,
        )
        w = run(
            "bea",
            "work/{id}/approve",
            dict(
                **version(w),
                event_id=event + "-approval",
                manifest=state["result"]["manifest"],
            ),
            id=wid,
        )
        run(
            "avi",
            "work/{id}/review",
            dict(
                **version(w), event_id=event + "-review", verdict="accept", seconds=34
            ),
            id=wid,
        )
    prop = run("avi", "work/{id}/propose", {}, id=wid)
    run("bea", "skills/{name}/{version}/publish", {}, **prop)
    match = run("avi", "signals", dict(case="pool", event_id="live-hint"))
    result = run("bea", "work/{id}/knowledge", id=match["id"])
    assert len(result["matches"]) == 1 and result["matches"][0]["result"]["advisory"]
    asyncio.run(approved_knowledge(s, match["id"]))
    run("bea", "skills/{name}/{version}/retire", {}, **prop)
    assert not run("avi", "work/{id}/knowledge", id=match["id"])["matches"]
    w = run(
        "avi", "requests", dict(case="pool", goal="Check dependencies", event_id="v1-3")
    )
    run(
        "avi",
        "work/{id}/cancel",
        dict(**version(w), event_id="v1-end", reason="Done"),
        id=w["id"],
    )
    report = run("avi", "eval", dict(trials=2))
    assert run("avi", "eval/{report}", report=report["id"]) == report
    run("dev", "goals/{id}", expected=401,id=match["id"])
    enrolled = run(
        "avi",
        "goals",
        dict(work_id=match["id"], threshold=10, interval=25, event_id="subscribe"),
    )
    assert (
        run("bea", "goals/{id}", id=match["id"])["goal"]["goal_id"]
        == enrolled["goal_id"]
    )
    assert (
        run(
            "bea",
            "goals/{id}/control",
            dict(event_id="stop", operation="cancel", version=1),
            id=match["id"],
        )["state"]
        == "cancelled"
    )
    assert run("bea", "decisions") == {"notices": []}
    assert len(tested) == len(spec["paths"]) == 22
    print(
        "PASS 22 live v1 operations checked against OpenAPI, including invalid-state retry 409",
        flush=True,
    )


async def exercise(s):
    base = f"http://127.0.0.1:{s.api_port}"
    api = "/api/v1/"
    assert s.call(None, "/openapi.json") == json.loads(
        (ROOT / "docs/openapi.json").read_text()
    )
    assert s.call(None, "/admission-ready") == {"status": "admission-ready"}
    assert s.call(None, "/ready") == {"status": "ready"}
    assert s.call(None, "/health") == {"status": "ok", "mode": "temporal"}
    for path in ("/mcp", api + "board"):
        err = s.call(None, path, status=401)
        assert err["code"] == "unauthenticated" and len(err["request_id"]) == 32
        assert s.call("cal", path, {}, status=403, team="atlas")["code"] == "forbidden"
    assert (
        s.call("avi", api + "requests", {"case": "pool", "goal": "missing"}, 400)[
            "code"
        ]
        == "invalid_request"
    )
    assert s.call("avi", api + "board", {}, 405)["code"] == "method_not_allowed"
    assert s.call("avi", api + "unsafe", {}, 404)["code"] == "not_found"
    async with AsyncExitStack() as stack:
        enter = stack.enter_async_context
        http = {}
        clients = {}
        for actor in ("avi", "bea", "cal", "dev"):
            headers = {"Authorization": "Bearer " + s.tokens[actor]}
            http[actor] = await enter(
                httpx.AsyncClient(headers=headers, trust_env=False, timeout=95)
            )
            rx, tx, _ = await enter(
                streamable_http_client(
                    base + "/mcp", http_client=http[actor], terminate_on_close=False
                )
            )
            client = clients[actor] = await enter(ClientSession(rx, tx))
            await client.initialize()
            tools = (await client.list_tools()).tools
            assert {t.name for t in tools} == NAMES
            assert all("ctx" not in t.inputSchema["properties"] for t in tools)

        async def call(who, name, denial=None, **args):
            result = await clients[who].call_tool(name, arguments=args)
            if denial:
                assert result.isError and denial in result.content[0].text, str(result)[
                    :200
                ]
                return
            assert not result.isError and result.structuredContent is not None, str(
                result
            )[:200]
            return result.structuredContent

        trace = "a" * 32
        res = await http["avi"].get(
            base + api + "board",
            headers={"traceparent": f"00-{trace}-1234567890abcdef-01"},
        )
        assert res.status_code == 200 and len(res.headers["x-request-id"]) == 32
        assert (
            await http["avi"].post(
                base + "/mcp", json={}, headers={"Origin": "https://untrusted.invalid"}
            )
        ).status_code == 403
        print(
            "PASS v1 schema, probes, request IDs, auth, origin and SDK discovery",
            flush=True,
        )
        cmd = dict(case="pool", goal="Check synthetic queue", event_id="mcp-1")
        await call("dev", "submit_goal", "forbidden", **cmd)
        await call(
            "avi", "submit_goal", "invalid_request", **dict(cmd, goal="bad\x00goal")
        )
        duplicate = await http["avi"].post(
            base + api + "requests",
            content=b'{"case":"a","case":"pool","goal":"bad","event_id":"mcp-1"}',
            headers={"X-Relay-Client": "1", "Content-Type": "application/json"},
        )
        assert (
            duplicate.status_code == 400
            and duplicate.json()["code"] == "invalid_request"
        )
        start = await call("avi", "submit_goal", **cmd)
        assert start["status"] == "approval", start
        wid = start["id"]
        path = api + "work/" + wid
        assert (await call("dev", "related_knowledge", work_id=wid)) == {"matches": []}
        await call("cal", "related_knowledge", "not_found", work_id=wid)
        assert s.call("avi", api + "requests", cmd)["duplicate"]
        assert s.call("bea", api + "requests", cmd, 409)["code"] == "conflict"
        foreign, local = await asyncio.gather(
            call("cal", "list_investigations"), call("bea", "list_investigations")
        )
        assert not foreign["work"] and local["work"][0]["id"] == wid
        work = await call("dev", "get_investigation", work_id=wid)
        assert work == s.call("bea", path) and work["history"][0]["actor"] == "avi"
        assert await call("bea", "investigation_status", work_id=wid) == s.call(
            "avi", path + "/status"
        )
        args = dict(work_id=wid, rev=work["rev"], kind="ticket")
        assert await call("bea", "get_evidence", **args) == s.call(
            "dev", path + f"/evidence/{work['rev']}/ticket"
        )
        await call("cal", "get_investigation", "not_found", work_id=wid)
        await call("cal", "get_evidence", "not_found", **args)
        invalid = await clients["avi"].call_tool(
            "get_evidence", arguments=dict(args, rev=True)
        )
        assert invalid.isError
        assert (
            await clients["avi"].call_tool("approve", arguments={"work_id": wid})
        ).isError
        steer = dict(
            **version(work), event_id="api-steer", goal="Verify the retry budget"
        )
        await call("cal", "steer_investigation", "not_found", work_id=wid, **steer)
        await call("dev", "steer_investigation", "forbidden", work_id=wid, **steer)
        changed = await call("avi", "steer_investigation", work_id=wid, **steer)
        assert changed["version"] == work["version"] + 1
        assert s.call("avi", path + "/steer", steer)["duplicate"]
        await call(
            "bea",
            "steer_investigation",
            "conflict",
            work_id=wid,
            **dict(steer, event_id="stale"),
        )
        print(
            "PASS MCP to REST retry, shared history, role and tenant denials, stale steering",
            flush=True,
        )
        approval = dict(
            **version(changed),
            event_id="approval-1",
            manifest=work["result"]["manifest"],
        )
        assert s.call("avi", path + "/approve", approval, 403)["code"] == "forbidden"
        s.call("bea", path + "/approve", approval)
        assert s.call("bea", path + "/approve", approval)["duplicate"]
        final = await call("dev", "get_investigation", work_id=wid)
        assert len(final["notes"]) == 1 and final["notes"][0]["actor"] == "bea"
        s.shell(PY, "multi.py", "revoke", "dev")
        assert (await http["dev"].post(base + "/mcp", json={})).status_code == 401
        assert s.call("dev", path, status=401)["code"] == "unauthenticated"
        assert (await call("avi", "investigation_status", work_id=wid))[
            "version"
        ] == final["version"]
        h = {
            "X-Relay-Client": "1",
            "Content-Type": "application/json",
            "Prefer": "respond-async",
        }
        goal = {"goal": "receipt probe", "case": "cart", "event_id": "public-deferred"}
        url = base + api + "requests"
        assert (await http["avi"].post(url, headers=h, content=b"{")).status_code == 400
        accepted = await http["avi"].post(url, headers=h, json=goal)
        assert (
            accepted.status_code == 202
            and accepted.headers["location"] == api + "deliveries/public-deferred"
        )
        op = s.call(None, "/openapi.json")["paths"][api + "requests"]["post"]
        Draft202012Validator(
            op["responses"]["202"]["content"]["application/json"]["schema"]
        ).validate(accepted.json())
        assert accepted.json()["state"] == "accepted"
        assert s.call("avi", url[len(base) :], goal)["duplicate"]
        assert s.call("avi", accepted.headers["location"])["state"] == "completed"
        assert (
            s.call("bea", accepted.headers["location"], status=404)["code"]
            == "not_found"
        )
        assert (
            s.call("avi", api + "requests", dict(goal, goal="receipt probe "), 409)[
                "code"
            ]
            == "conflict"
        )
        print("PASS 202 receipt schema, actor privacy and payload equality", flush=True)
        log = (s.home / "process.log").read_text()
        assert (
            all(token not in log for token in s.tokens.values())
            and cmd["goal"] not in log
            and goal["goal"] not in log
        )
        assert f'"trace_id": "{trace}"' in log
        print(
            "PASS independent approval, one note, revocation on connected HTTP client and trace correlation",
            flush=True,
        )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        s = System(Path(tmp), stack)
        s.env.update(RELAY_MCP="enabled", RELAY_TRACE_LOG="1")
        try:
            s.start()
            asyncio.run(exercise(s))
            contract_roundtrip(s)
        except Exception:
            log = (s.home / "process.log").read_text()[-2500:]
            for token in s.tokens.values():
                log = log.replace(token, "[redacted]")
            print(log)
            raise
