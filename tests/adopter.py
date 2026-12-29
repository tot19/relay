# SPDX-License-Identifier: Apache-2.0
"""One-command acceptance demo. Generates disposable infrastructure and synthetic identities."""

import asyncio, json, os, subprocess
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from playwright.sync_api import sync_playwright, expect
from goals_smoke import (
    rig,
    API,
    PY,
    CHECKS,
    ok,
    browser,
    until,
    evidence_check,
    advance,
    status,
    stop,
    wait_for,
)
from shared_smoke import version
from knowledge_smoke import effects, skill
from prior_knowledge import outcome
from pressure import send


def terminal(f, actor, route, data=None):
    args = [
        PY,
        "tools/client.py",
        "--token-file",
        str(f.home / actor),
        "--port",
        str(f.api_port),
    ]
    if data is not None:
        args.append("--post")
    proc = subprocess.run(
        [*args, route],
        env=f.env,
        text=True,
        input=json.dumps(data),
        timeout=110,
        check=True,
        capture_output=True,
    )
    return json.loads(proc.stdout)


async def mcp(f, who, tool, deny=None, **fields):
    async with (
        httpx.AsyncClient(
            headers={"Authorization": "Bearer " + f.tokens[who]},
            trust_env=False,
            timeout=45,
        ) as http,
        streamable_http_client(
            f"http://127.0.0.1:{f.api_port}/mcp",
            http_client=http,
            terminate_on_close=False,
        ) as (rx, tx, _),
        ClientSession(rx, tx) as sdk,
    ):
        await sdk.initialize()
        result = await sdk.call_tool(tool, arguments=fields)
        if deny:
            assert result.isError and deny in result.content[0].text
            return
        assert not result.isError, str(result.content)[:80]
        return result.structuredContent


def tool(*args, **kw):
    return asyncio.run(mcp(*args, **kw))


def screen(f, wid, decision=None, tokens=None):
    base = f"http://127.0.0.1:{f.api_port}/"
    errors = []
    with sync_playwright() as pw:
        client = pw.chromium.launch(
            executable_path=os.environ["CHROMIUM_PATH"], headless=True
        )
        page = client.new_page(
            viewport={"width": 390 if decision else 1280, "height": 890}
        )
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "request",
            lambda r: errors.append("off host") if not r.url.startswith(base) else None,
        )
        page.set_default_timeout(14000)
        page.goto(base + "#/atlas/inbox/" + wid)
        page.locator('[name="token"]').fill(f.tokens["bea"])
        page.locator("#signin button").click()
        expect(page.locator('[data-panel="Watch"]')).to_be_visible()
        rows = page.locator("[data-decision]")
        if decision:
            expect(rows).to_have_count(1)
            expect(rows).to_have_attribute("data-decision", decision["notice_id"])
            expect(rows).to_contain_text(wid)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            rows.get_by_text("Check the metric").click()
            expect(page.locator("dialog pre")).to_contain_text("Connections in use")
            expect(page.locator("dialog")).to_contain_text(wid)
        else:
            expect(rows).to_have_count(0)
            page.goto(base + "#/atlas/value")
            for name in (
                "Team blockers",
                "Repeated toil",
                "Automation opportunities",
                "Review ledger",
            ):
                expect(page.get_by_role("heading", name=name)).to_be_visible()
            expect(
                page.get_by_text(f"{tokens} simulated tokens", exact=False)
            ).to_be_visible()
            expect(page.get_by_role("button", name="Propose runbook")).to_be_visible()
            expect(page.get_by_text("Not measured", exact=True)).to_be_visible()
        assert not errors, errors
        client.close()


def approval_count(f):
    return int(f.sql("SELECT count(*) FROM journal WHERE entries->>'kind'='approved'"))


def run(f):
    f.halt()
    f.env.update(RELAY_PROVIDER="dsh", RELAY_MCP="enabled")
    f.clients()
    first = terminal(
        f,
        "avi",
        "signals",
        dict(case="replica", event_id="open", incident="adopter", seq=1),
    )
    wid = first["id"]
    path = "work/" + wid
    print("Synthetic incident", wid, flush=True)
    w = tool(f, "dev", "get_investigation", work_id=wid)
    assert w["id"] == wid and w["rev"] == 1
    assert (
        tool(
            f,
            "avi",
            "steer_investigation",
            work_id=wid,
            **version(w),
            goal="Check current evidence before suggesting a note.",
            event_id="steer",
        )["id"]
        == wid
    )
    browser(f, wid, "avi", True)
    row = until(f, wid, lambda g: g["cursor"] == 1)
    change = tool(
        f,
        "avi",
        "control_goal",
        work_id=wid,
        operation="assign",
        version=row["version"],
        decision_owner="bea",
        event_id="owner",
    )
    assert change["run"] == row["run"] and status(f, wid)["decision_owner"] == "bea"
    events = status(f, wid)["events"]
    new = advance(f, "adopter", "pool", 2)
    assert new["id"] == wid
    g = until(
        f,
        wid,
        lambda x: x["events"] > events
        and x["timers"] > 0
        and x["attention"]
        and x["attention"][0]["phase"] == "issued",
        65,
    )
    proof = evidence_check(f, g)
    assert proof["via"] == "dsh" and proof["source"]["rev"] == 2
    seen = tool(f, "dev", "get_goal", work_id=wid)["goal"]
    assert (seen["run"], seen["findings"]) == (g["run"], g["findings"])
    print("Watch", g["goal_id"], g["run"], flush=True)
    approved_path = path + "/approve"
    w = terminal(f, "bea", path)
    result = w["result"]
    calls = [r["name"] for r in result["calls"]]
    assert result["via"] == "mcp" and calls == [
        "mcp__relay__read_" + k for k in ("ticket", "metric", "change")
    ]
    assert w["status"] == "approval" and not w["written"] and effects(f) == "0"
    inbox = terminal(f, "bea", "decisions")
    assert inbox == tool(f, "bea", "list_decisions") == f.call("bea", API + "decisions")
    (n,) = inbox["notices"]
    assert (
        n["work_id"],
        n["goal_id"],
        n["run"],
        n["evidence_digest"],
        n["work_version"],
    ) == (wid, g["goal_id"], g["run"], proof["source"]["digest"], w["version"])
    for who in ("cal", "dev", "avi"):
        tool(f, who, "list_decisions", "forbidden")
    tool(f, "cal", "get_goal", "not_found", work_id=wid)
    tool(
        f,
        "cal",
        "create_goal",
        "not_found",
        work_id=wid,
        interval=4,
        threshold=10,
        event_id="foreign",
        decision_owner="bea",
    )
    screen(f, wid, n)
    timeline = [approval_count(f)]
    assert timeline == [0]
    ok(
        "closed browser, timer and event, three DSH tool receipts, one named review across web, CLI, REST and MCP",
        effects(f) == "0",
    )
    approval = dict(**version(w), event_id="lead-approval", manifest=result["manifest"])
    f.call("avi", API + approved_path, approval, 403)
    stop(f.worker)
    f.worker = f.launch(PY, "tests/fault_process.py", "orphan")
    assert send(f, "bea", approved_path, approval)[0] == 202
    assert f.worker.wait(45) == 78 and effects(f) == "1"
    assert (
        f.sql("SELECT count(*) FROM mock_notes") == "0"
        and not terminal(f, "bea", "decisions")["notices"]
    )
    f.halt()
    f.clients()
    wait_for(lambda: f.call("dev", API + path)["written"], timeout=75)
    replay = f.call("bea", API + approved_path, approval)
    assert replay["duplicate"] and effects(f) == "1"
    timeline.append(approval_count(f))
    assert timeline == [0, 1]
    assert f.sql("SELECT count(*) FROM mock_notes") == "1"
    answered = until(f, wid, lambda x: x["attention"][0]["reason"] == "resolved", 35)
    assert (
        answered["run"] == g["run"] and not tool(f, "bea", "list_decisions")["notices"]
    )
    ok(
        "independent lead approved once, worker exited after receipt, restart reconciled one note",
        True,
    )
    terminal(
        f,
        "avi",
        path + "/review",
        dict(**version(replay), event_id="review", verdict="accept", seconds=23),
    )
    f.call("avi", API + path + "/propose", {}, 409)
    other = outcome(f, "example", "cart")
    target = advance(f, "next", "pool", 1)["id"]
    route = API + "work/" + target + "/knowledge"
    draft = f.call("avi", API + path + "/propose", {})
    assert draft["version"] == 1 and not f.call("dev", route)["matches"]
    f.call("avi", skill(1), {}, 403)
    assert f.call("bea", skill(1), {})["published"]
    reuse = tool(f, "dev", "related_knowledge", work_id=target)
    assert reuse == f.call("dev", route) and "INJECTION-TRAP" not in json.dumps(reuse)
    (match,) = reuse["matches"]
    guide = match["guide"]
    assert (
        set(guide["bundle"]["ids"]) == {wid, other}
        and guide["author"] != guide["publisher"]
    )
    assert (
        match["current"]["id"] == target
        and not f.call("dev", API + "work/" + target)["written"]
    )
    tool(f, "cal", "related_knowledge", "not_found", work_id=target)
    ok(
        "two accepted examples, independent guide review and read-only recall with verified sources",
        effects(f) == "2",
    )
    advance(f, "delay", "old", 1)
    board = terminal(f, "dev", "board")
    ledger = board["ledger"]
    assert (
        ledger["accepted"] == ledger["reviewed"] == 2 and ledger["review_seconds"] == 42
    )
    assert ledger["verified_savings"] is None
    assert any(x["held"] for x in ledger["groups"]) and any(
        x["accepted"] == 2 for x in ledger["groups"]
    )
    tokens = sum(x["result"]["mock_tokens"] for x in board["work"] if x["review"])
    screen(f, target, tokens=tokens)
    timeline.append(approval_count(f))
    assert timeline == [0, 1, 2]
    ok(
        "team blockers, repeated toil, automation opportunities and estimated review ledger visible",
        not f.call("cal", API + "board")["work"],
    )
    print(
        "Simulated review sample",
        tokens,
        "tokens,",
        ledger["review_seconds"],
        "review seconds,",
        ledger["manual_min"],
        "fixture minutes. Verified savings unavailable.",
        flush=True,
    )
    return dict(
        work=wid,
        goal=g["goal_id"],
        run=g["run"],
        calls=calls,
        events=g["events"],
        timers=g["timers"],
        watch_tokens=g["mock_tokens"],
        decision=n,
        exit_after_receipt=78,
        resolution=answered["attention"][0],
        receipts=int(effects(f)),
        approved_journal=timeline,
        sources=guide["bundle"]["ids"],
        guide=draft,
        recall=target,
        ledger=ledger,
        reviewed_tokens=tokens,
        checks=CHECKS,
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required.")
    with rig() as system:
        result = run(system)
    print("RESULT", json.dumps(result, sort_keys=True))
