# SPDX-License-Identifier: Apache-2.0
"""Adversarial cold drill. Uses only generated accounts and disposable native services."""

import asyncio, json, time
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from goals_smoke import (
    API,
    status,
    until,
    advance,
    enroll,
    command,
    ok,
    CHECKS,
    rig,
    PY,
    stop,
    wait_for,
    worker_pair,
)
from knowledge_smoke import member, effects
from restore import capture, op, LOG, restore, resume, snapshot


async def subscribe(f, wid):
    body = dict(work_id=wid, threshold=10, interval=4, event_id="subscribe-" + wid)
    async with (
        httpx.AsyncClient(
            headers={"Authorization": "Bearer " + f.tokens["avi"]},
            trust_env=False,
            timeout=35,
        ) as http,
        streamable_http_client(
            f"http://127.0.0.1:{f.api_port}/mcp",
            http_client=http,
            terminate_on_close=False,
        ) as (rx, tx, _),
        ClientSession(rx, tx) as sdk,
    ):
        await sdk.initialize()
        r = await sdk.call_tool("create_goal", arguments=body)
        assert not r.isError, str(r.content)[:100]
        return r.structuredContent


def provider(f):
    f.halt()
    f.env.update(RELAY_PROVIDER="dsh", RELAY_MCP="enabled")
    f.clients()
    wid = advance(f, "probe", "pool", 1)["id"]
    reply = asyncio.run(subscribe(f, wid))
    ok("MCP registration replays identical run via REST", reply == enroll(f, wid))
    f.call(
        "avi",
        API + "goals",
        dict(work_id=wid, threshold=11, interval=4, event_id="subscribe-" + wid),
        409,
    )
    g = until(f, wid, lambda x: x["findings"], 40)
    ok(
        "pinned DSH goal check verified all three scoped FastMCP receipts",
        g["findings"][0]["via"] == "dsh" and g["checks"] == 1,
    )
    command(f, wid, "cancel", 1, "stop")
    f.halt()
    f.env.update(RELAY_PROVIDER="rules", RELAY_TOOLS="direct")
    f.clients()
    return g["findings"][0]


def poller(f):
    f.worker = f.launch(PY, "tests/goal_fault_process.py")


def trip(f, wid, mode):
    (f.home / "trip").write_text(wid + " " + mode)


def restart(f):
    observed = []
    stop(f.worker)
    poller(f)
    for index, (kind, code) in enumerate([("before", 75), ("after", 76)]):
        wid = advance(f, kind, "pool", 1)["id"]
        trip(f, wid, kind)
        enroll(f, wid)
        assert f.worker.wait(22) == code
        at = status(f, wid)
        assert at["reported"] == at["cursor"] == index
        poller(f)
        recovered = until(f, wid, lambda g: g["timers"] >= 1 and g["cycle"] >= 2, 40)
        assert (
            recovered["cursor"] == recovered["reported"] == 1
            and recovered["run"] == at["run"]
        )
        assert recovered["checks"] == 2 - index
        ok(
            "worker exit " + kind + " publish recovered one stable proof",
            recovered["findings"]
            and (not index or recovered["findings"] == at["findings"]),
        )
        observed.append(
            dict(
                mode=kind,
                exit=code,
                before=at["reported"],
                after=recovered["reported"],
                run=at["run"],
                checks=recovered["checks"],
                key=recovered["findings"][0]["key"],
            )
        )
        command(f, wid, "cancel", 1, "stop")
    return observed


def races(f):
    waiting = f.home / "waiting"
    for act in ["steer", "cancel", "advance", "revoke"]:
        wid = advance(f, "race-" + act, "pool", 1)["id"]
        trip(f, wid, "hold")
        enroll(f, wid, actor="ren" if act == "revoke" else "avi")
        wait_for(waiting.exists)
        assert status(f, wid)["reported"] == 0
        if act == "revoke":
            op(f, "revoke", "ren")
        elif act == "advance":
            advance(f, "race-" + act, "replica", 2)
        else:
            command(
                f,
                wid,
                act,
                1,
                "during",
                **({"threshold": 12} if act == "steer" else {}),
            )
        waiting.unlink()
        if act == "cancel":
            g = status(f, wid)
            assert g["state"] == "cancelled"
        elif act == "revoke":
            g = until(f, wid, lambda x: x["cycle"] >= 1)
            assert g["reason"] == "authority"
            command(f, wid, "resume", g["version"], "forbidden", code=409)
        else:
            g = until(f, wid, lambda x: x["cursor"] == (2 if act == "advance" else 1))
        ok(act + " fences a held publication", g["reported"] == 0 and not g["findings"])
        if act == "steer":
            command(f, wid, "steer", 2, "eligible", threshold=10)
            g = until(f, wid, lambda x: x["findings"])
            ok(
                "authorized lowering of threshold re-evaluates once",
                g["reported"] == 1 and g["findings"][0]["version"] == 3,
            )
        if act != "cancel":
            command(f, wid, "cancel", g["version"], "done")


def outage(f):
    wid = advance(f, "overdue", "replica", 1)["id"]
    enroll(f, wid, actor="sky")
    until(f, wid, lambda x: x["cursor"] == 1)
    stop(f.worker)
    before = status(f, wid)
    begin = time.monotonic()
    time.sleep(10)
    f.worker = f.launch(PY, "multi.py", "worker")
    peer = worker_pair(f)
    restored = until(f, wid, lambda x: x["cycle"] > before["cycle"])
    gap = round(time.monotonic() - begin, 3)
    time.sleep(1)
    ok(
        "multiple missed intervals coalesced by two returning pollers",
        status(f, wid)["wakes"] == before["wakes"] + 1
        and restored["timers"] == before["timers"] + 1,
    )
    op(f, "revoke", "sky")
    assert status(f, wid)["state"] == "paused"
    paused = until(f, wid, lambda x: x["version"] == 2)
    advance(f, "overdue", "pool", 2)
    blocked = until(f, wid, lambda x: x["wakes"] > paused["wakes"])
    f.call("sky", API + "goals/" + wid, status=401)
    ok(
        "owner revoked in sleep, next timer persisted pause",
        blocked["reason"] == "authority"
        and blocked["cursor"] == 1
        and not blocked["reported"],
    )
    command(f, wid, "cancel", 2, "stop")
    stop(peer)
    return dict(
        seconds=gap,
        before=before["wakes"],
        after=restored["wakes"],
        interval=before["interval"],
    )


def invalidation(f):
    for kind in ("policy", "age", "limit", "expiry"):
        wid = advance(f, "fence-" + kind, "pool", 1)["id"]
        enroll(f, wid)
        g = until(f, wid, lambda x: x["findings"])
        if kind == "age":
            f.sql(f"UPDATE snapshots SET captured=captured-901 WHERE work_id='{wid}'")
        else:
            fields = {
                "policy": dict(policy="obsolete"),
                "limit": dict(checks=16, mock_tokens=4096),
                "expiry": dict(until=1),
            }[kind]
            f.sql(
                f"UPDATE goal_watch SET body=body||'{json.dumps(fields)}'::jsonb WHERE work_id='{wid}'"
            )
        g = until(f, wid, lambda x: x["cycle"] > g["cycle"])
        ok(
            kind + " prevents stale reuse",
            not g["findings"]
            and g["reported"] == 1
            and g["state"]
            == {
                "age": "active",
                "policy": "paused",
                "limit": "exhausted",
                "expiry": "expired",
            }[kind],
        )
        if kind in {"policy", "age"}:
            command(f, wid, "cancel", g["version"], "close-check")
        if kind == "age":
            f.sql(
                f"UPDATE goal_watch SET body=body||'{{\"created\":0}}'::jsonb WHERE work_id='{wid}'"
            )
            ok(
                "retention wall hides expired audit",
                f.call("avi", API + "goals/" + wid) == {"goal": None, "retired": True},
            )


def cold(f):
    wid = advance(f, "recovery", "pool", 1)["id"]
    enroll(f, wid)
    until(f, wid, lambda x: x["findings"])
    cut, early = snapshot(f, "G")
    resume(f, cut, early)
    f.clients()
    r = status(f, wid)
    ok(
        "resuming the sealed original freezes previous consent",
        r["reason"] == "restore" and r["state"] == "paused" and not r["findings"],
    )
    command(f, wid, "resume", 2, "restore-refused", code=409)
    command(f, wid, "steer", 2, "no-bypass", code=409, threshold=1)
    command(f, wid, "cancel", 2, "terminate")
    ok(
        "all goals read-only, no receipts and no approval events",
        effects(f) == "0"
        and f.sql("SELECT count(*) FROM journal WHERE entries->>'kind'='approved'")
        == "0",
    )
    current, recent = snapshot(f, "H")
    resume(f, current, recent)
    op(f, "pause")
    witness = capture(f, "witness", "updated")
    restore(f, "G", "G", "G")
    resume(f, cut, early, denied="Backup-time witness rejected")
    resume(f, cut, witness, denied="Catalog changed")
    ok(
        "a later cancellation cannot be rolled back",
        f.sql("SELECT serving FROM relay_control") == "f",
    )

    restore(f, "H", "H", "H")
    resume(f, current, witness)
    f.clients()
    r = status(f, wid)
    ok(
        "three-store recovery preserves the cancellation",
        r["state"] == "cancelled" and not r["findings"] and effects(f) == "0",
    )


if __name__ == "__main__":
    assert __debug__
    with rig() as f:
        member(f, "ren", "operator")
        member(f, "sky", "operator")
        proof = provider(f)
        crashed = restart(f)
        races(f)
        gap = outage(f)
        invalidation(f)
        cold(f)
        print(
            "RESULT "
            + json.dumps(
                dict(
                    dsh=proof, crashes=crashed, offline=gap, checks=CHECKS, restore=LOG
                )
            )
        )
