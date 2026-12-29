# SPDX-License-Identifier: Apache-2.0
"""Operator demo. Real activities and timer, isolated synthetic incidents, zero approved effects."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack
import asyncio, json, os, sys
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from playwright.sync_api import sync_playwright, expect
from temporalio.client import Client, WorkflowHistory
from temporalio.worker import Replayer
from cold import rig, stop, PY
from shared_smoke import ROOT, wait_for

sys.path.insert(0, str(ROOT))
from relay.contracts import fingerprint
from shared.goal_flow import Monitor
from shared.scope import WorkRef

API = "/api/v1/"
CHECKS = []


def ok(label, v):
    assert v, label
    print("PASS", label, flush=True)
    CHECKS.append(label)


def status(f, wid, actor="bea"):
    return f.call(actor, API + "goals/" + wid)["goal"]


def until(f, wid, condition, seconds=24):
    last = {}

    def match():
        nonlocal last
        last = status(f, wid)
        return condition(last)

    try:
        wait_for(match, timeout=seconds)
    except RuntimeError:
        raise AssertionError(str(last)[-1400:]) from None
    return last


def advance(f, incident, case, seq, tag=None):
    return f.call(
        "avi",
        API + "signals",
        dict(
            case=case, incident=incident, seq=seq, event_id=tag or f"{incident}-{seq}"
        ),
    )


def enroll(f, wid, threshold=10, interval=4, actor="avi"):
    return f.call(
        actor,
        API + "goals",
        dict(
            work_id=wid,
            threshold=threshold,
            interval=interval,
            event_id="subscribe-" + wid,
        ),
    )


def command(f, wid, operation, version, event_id, who="bea", code=200, **kw):
    return f.call(
        who,
        API + "goals/" + wid + "/control",
        dict(operation=operation, version=version, event_id=event_id, **kw),
        code,
    )


def worker_pair(f):
    other = f.launch(PY, "multi.py", "worker")
    assert f.worker.poll() is None and other.pid != f.worker.pid
    return other


def evidence_check(f, g):
    (finding,) = g["findings"]
    raw = {
        k: f.call(
            "dev",
            API
            + "work/"
            + g["id"]
            + "/evidence/"
            + str(finding["source"]["rev"])
            + "/"
            + k,
        )["body"]
        for k in finding["evidence"]
    }
    assert fingerprint(raw) == finding["source"]["digest"] and len(raw) == 3
    assert finding["excess"] == raw["metric"]["series"][-1] - raw["metric"]["threshold"]
    return finding


def browser(f, wid, actor, create=False):
    base = f"http://127.0.0.1:{f.api_port}/"
    errors = []
    with sync_playwright() as pw:
        client = pw.chromium.launch(
            executable_path=os.environ["CHROMIUM_PATH"], headless=True
        )
        page = client.new_page(
            viewport={"width": 1280 if create else 390, "height": 865}
        )
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "request",
            lambda r: errors.append("off host") if not r.url.startswith(base) else None,
        )
        page.set_default_timeout(14000)
        page.goto(base + "#/atlas/inbox/" + wid)
        page.locator('[name="token"]').fill(f.tokens[actor])
        page.locator("#signin button").click()
        page.locator('[data-panel="Watch"]').click()
        if create:
            page.get_by_role("button", name="Set up watch").click()
            page.locator('[name="interval"]').fill("5")
            page.get_by_role("button", name="Start watch").click()
            expect(page.locator("[data-monitor]")).to_contain_text(
                "Owned by avi", timeout=15000
            )
        else:
            expect(page.locator("[data-finding]")).to_contain_text(
                "11 percentage points"
            )
            assert not page.locator('[data-act="watch-pause"]').count()
            page.locator("[data-finding] a").nth(1).click()
            expect(page.locator("dialog pre")).to_contain_text("Connections in use")
        assert not errors and page.evaluate(
            "document.documentElement.scrollWidth<=innerWidth"
        )
        client.close()
    ok(
        "closed operator browser"
        if create
        else "390px viewer opened same finding and metric",
        True,
    )


async def tools(f, wid, g):
    async with AsyncExitStack() as stack:
        clients = {}
        for actor in ("avi", "bea", "dev", "cal"):
            http = await stack.enter_async_context(
                httpx.AsyncClient(
                    headers={"Authorization": "Bearer " + f.tokens[actor]},
                    trust_env=False,
                    timeout=30,
                )
            )
            rx, tx, _ = await stack.enter_async_context(
                streamable_http_client(
                    f"http://127.0.0.1:{f.api_port}/mcp",
                    http_client=http,
                    terminate_on_close=False,
                )
            )
            clients[actor] = await stack.enter_async_context(ClientSession(rx, tx))
            await clients[actor].initialize()

        async def call(actor, name, deny="", **args):
            r = await clients[actor].call_tool(name, arguments=args)
            if deny:
                assert r.isError and deny in r.content[0].text
                return
            assert not r.isError, str(r.content)[:150]
            return r.structuredContent

        read = await call("dev", "get_goal", work_id=wid)
        assert (
            read["goal"]["findings"] == g["findings"]
            and read["goal"]["run"] == g["run"]
        )
        await call("cal", "get_goal", "not_found", work_id=wid)
        edit = dict(work_id=wid, event_id="stop-watch", operation="pause", version=1)
        await call("dev", "control_goal", "forbidden", **edit)
        await call("cal", "control_goal", "not_found", **edit)
        paused = await call("bea", "control_goal", **edit)
        await call(
            "bea",
            "control_goal",
            "conflict",
            **dict(edit, event_id="old-command", operation="steer", threshold=20),
        )
        assert paused == command(f, wid, "pause", 1, "stop-watch")
        ok(
            "MCP reads full proof, role and foreign denial, pause replayed across REST",
            paused["state"] == "paused",
        )
        return paused


async def history(f, wid, run):
    client = await Client.connect("127.0.0.1:" + str(f.temporal_port))
    handle = client.get_workflow_handle(WorkRef("atlas", wid).watch_id, run_id=run)
    h = await handle.fetch_history()
    await Replayer(workflows=[Monitor]).replay_workflow(
        WorkflowHistory.from_json(h.workflow_id, h.to_json())
    )
    timer = sum(x.HasField("timer_fired_event_attributes") for x in h.events)
    changed = sum(
        x.HasField("workflow_execution_signaled_event_attributes") for x in h.events
    )
    ok(
        "Temporal history replay includes durable timer and explicit wakes",
        timer >= 1 and changed >= 1,
    )
    return dict(events=len(h.events), fired=timer, signals=changed)


def handoff(f):
    f.halt()
    f.env.update(RELAY_MCP="enabled")
    f.clients()
    other = worker_pair(f)
    wid = advance(f, "episode", "replica", 1)["id"]
    browser(f, wid, "avi", True)
    until(f, wid, lambda g: g["cursor"] == 1)
    first = advance(f, "episode", "pool", 2)
    g = until(
        f, wid, lambda g: g["events"] > 0 and g["timers"] > 0 and bool(g["findings"])
    )
    proof = evidence_check(f, g)
    ok(
        "real scoped FastMCP reads with no open browser",
        proof["via"] == "mcp" and g["reported"] == 1,
    )
    browser(f, wid, "dev")
    f.call("cal", API + "goals/" + wid, status=404)
    f.call(
        "cal",
        API + "goals",
        dict(work_id=wid, event_id="foreign", threshold=10, interval=4),
        404,
    )
    f.call(
        "dev",
        API + "goals",
        dict(work_id=wid, event_id="viewer", threshold=10, interval=4),
        403,
    )
    asyncio.run(tools(f, wid, g))
    assert advance(f, "episode", "pool", 2)["duplicate"]
    assert advance(f, "episode", "cart", 1, "late")["intake"] == "reordered"
    advance(f, "episode", "cart", 3)
    paused = until(f, wid, lambda x: x["wakes"] > g["wakes"])
    ok(
        "paused stream ignores a new version and an older delivery",
        paused["cursor"] == 2 and not paused["findings"],
    )
    command(f, wid, "resume", 1, "conflict", code=409)
    command(f, wid, "resume", 2, "go")
    current = until(f, wid, lambda x: x["cursor"] == 3)
    ok(
        "changed revision hides the prior body without repeat notification",
        current["reported"] == 1 and not current["findings"],
    )
    advance(f, "episode", "quiet", 4)
    until(f, wid, lambda x: x["cursor"] == 4)
    advance(f, "episode", "pool", 5)
    flap = until(f, wid, lambda x: x["cursor"] == 5)
    ok("flap suppressed", flap["reported"] == 1)
    advance(f, "episode", "quiet", 6)
    until(f, wid, lambda x: x["generation"] == 2)
    advance(f, "episode", "pool", 7)
    final = until(f, wid, lambda x: x["reported"] == 2)
    reopened = evidence_check(f, final)
    ok(
        "reopened after sustained clear",
        reopened["key"] != proof["key"] and reopened["generation"] == 2,
    )
    ref = final["run"]
    f.sql(
        f"UPDATE snapshots SET digest='damaged' WHERE work_id='{wid}' AND rev=7 AND kind='metric'"
    )
    ok(
        "damaged evidence removes the full recommendation",
        not status(f, wid)["findings"],
    )
    with ThreadPoolExecutor(2) as pair:
        acts = list(
            pair.map(
                lambda token: f.request(
                    "bea",
                    API + "goals/" + wid + "/control",
                    dict(operation="pause", version=3, event_id=token),
                )[0],
                ["concurrent-a", "concurrent-b"],
            )
        )
    ok("one concurrent control winner", sorted(acts) == [200, 409])
    command(f, wid, "cancel", 4, "end")
    command(f, wid, "resume", 5, "cannot-revive", code=409)
    f.call(
        "bea",
        API + "work/" + wid + "/approve",
        dict(
            event_id="no-consent",
            rev=7,
            version=f.call("dev", API + "work/" + wid)["version"],
            manifest=reopened["key"],
        ),
        409,
    )
    ok(
        "a finding cannot serve as an approval manifest",
        f.admin("relay_target", "SELECT count(*) FROM receipts") == "0",
    )
    stop(other)
    return dict(
        id=wid,
        run=ref,
        first=proof,
        second=reopened,
        history=asyncio.run(history(f, wid, ref)),
        last=final,
    )


if __name__ == "__main__":
    assert __debug__
    with rig() as f:
        demo = handoff(f)
        print("RESULT " + json.dumps(dict(demo=demo, checks=CHECKS)))
