# SPDX-License-Identifier: Apache-2.0
"""Team-scoped goal projection and transactional publication fence."""

import time
from relay import evidence
from relay.contracts import Principal, Problem, check, fingerprint, load_cases
from .authority import scoped
from .scope import WorkRef
from .decision_rules import queue_item, invalidate, audit
from .goal_rules import (
    AGENT,
    BUDGET,
    CHARGE,
    POLICY,
    HOLD,
    affordable,
    evaluate,
    fresh_claim,
    observe,
    reference,
    running,
)


async def read_goal(db, ref, edit=False):
    return await db.fetchval(
        "SELECT body FROM goal_watch WHERE team=$1 AND work_id=$2 "
        + ("FOR UPDATE" if edit else "FOR SHARE"),
        ref.team,
        ref.work,
    )


async def save_goal(db, g):
    await db.execute(
        "UPDATE goal_watch SET body=$3 WHERE team=$1 AND work_id=$2",
        g["team"],
        g["id"],
        g,
    )


async def active_role(db, team, actor, role):
    return role in ("lead", "operator") and await db.fetchval(
        "SELECT active FROM members WHERE team=$1 AND actor=$2 AND role=$3 FOR SHARE",
        team,
        actor,
        role,
    )


async def source(db, ref):
    w = await db.fetchval(
        "SELECT body FROM work_view WHERE team=$1 AND id=$2 FOR SHARE",
        ref.team,
        ref.work,
    )
    if (
        not w
        or not ref.matches(w)
        or w["source"] != "signal"
        or w["status"] not in ("approval", "review")
        or w["written"]
    ):
        return None, None
    f = w["fixture"]
    case = load_cases().get(f["key"])
    if not case or f != {
        k: v for k, v in case.items() if k not in ("required", "expected")
    }:
        return None, None
    origin = await db.fetchval(
        """SELECT entries FROM journal WHERE team=$1 AND work_id=$2 AND entries->>'rev'=$3
         AND entries->>'kind' IN ('signal','retry') ORDER BY version DESC LIMIT 1 FOR SHARE""",
        ref.team,
        ref.work,
        str(w["rev"]),
    )
    if (
        not origin
        or origin["actor"] != w["requester"]
        or not await active_role(db, ref.team, w["requester"], origin["data"]["role"])
    ):
        return None, None
    raw = evidence.snapshot(f, w["ticket"], w["rev"])
    rows = await db.fetch(
        "SELECT * FROM snapshots WHERE team=$1 AND work_id=$2 AND rev=$3 FOR SHARE",
        ref.team,
        ref.work,
        w["rev"],
    )
    if len(rows) != 3 or any(
        raw.get(r["kind"]) != r["body"] or r["digest"] != fingerprint(r["body"])
        for r in rows
    ):
        return None, None
    return dict(
        rev=w["rev"],
        digest=fingerprint(raw),
        captured=min(r["captured"] for r in rows),
        actor=w["requester"],
        event=origin["data"]["event_id"],
    ), raw


def remember(g, cmd):
    result = dict(
        id=g["id"],
        goal_id=g["goal_id"],
        run=g["run"],
        state=g["state"],
        version=g["version"],
    )
    g["controls"][cmd["event_id"]] = dict(
        digest=cmd["digest"],
        actor=cmd["actor"],
        action=cmd["operation"],
        result=result,
        at=time.time(),
    )
    return result


def replay_command(g, cmd):
    old = g["controls"].get(cmd["event_id"])
    if old:
        check(
            old["actor"] == cmd["actor"] and old["digest"] == cmd["digest"],
            "Goal command key reused.",
            409,
        )
        return old["result"]


async def validate_assignment(db, ref, lead, owner, requester):
    check(
        lead not in (owner, requester)
        and "write" in Principal(ref.team, lead, "lead").grants
        and await active_role(db, ref.team, lead, "lead"),
        "Independent decision owner unavailable.",
        409,
    )


async def register(pool, cmd):
    p = Principal(cmd["team"], cmd["actor"], cmd["role"])
    ref = WorkRef(p.team, cmd["id"])
    try:
        p.require("start")
        check(
            cmd["operation"] == "create"
            and cmd["digest"]
            == fingerprint(
                {k: v for k, v in cmd.items() if k not in ("run", "digest", "basis")}
            ),
            "Unbound intent.",
            409,
        )
        async with scoped(pool, p.team, actor=p) as db:
            await db.execute("SELECT pg_advisory_xact_lock(823,hashtext($1))", p.team)
            prior = await read_goal(db, ref, True)
            if prior:
                reply = replay_command(prior, cmd)
                check(
                    reply and prior["run"] == cmd["run"],
                    "One subscription per signal.",
                    409,
                )
                return reply
            key, _ = await source(db, ref)
            check(
                key and key == cmd["basis"], "Source changed during registration.", 409
            )
            if "decision_owner" in cmd:
                await validate_assignment(db, ref, cmd["decision_owner"], p.actor, key["actor"])
            n = await db.fetchval(
                """SELECT count(*) FROM goal_watch WHERE team=$1 AND body->>'state' IN ('active','paused')
                AND (body->>'until')::float8>$2""",
                p.team,
                time.time(),
            )
            check(n < 8, "Team goal capacity reached.", 429)
            now = time.time()
            g = dict(
                team=p.team,
                id=ref.work,
                goal_id=ref.watch_id,
                owner=p.actor,
                role=p.role,
                run=cmd["run"],
                agent=AGENT,
                policy=POLICY,
                limits=BUDGET,
                created=now,
                until=now + BUDGET["seconds"],
                interval=cmd["interval"],
                threshold=cmd["threshold"],
                version=1,
                state="active",
                reason="registered",
                controls={},
                wakes=0,
                timers=0,
                events=0,
                cycle=0,
                started=0,
                cursor=0,
                generation=1,
                alerted=False,
                clear=None,
                checks=0,
                mock_tokens=0,
                pending=None,
                decision_owner=cmd.get("decision_owner"),
                attention=[],
                findings=[],
                history=[],
            )
            reply = remember(g, cmd)
            await db.execute(
                "INSERT INTO goal_watch VALUES($1,$2,$3)", p.team, ref.work, g
            )
            return reply
    except Problem as exc:
        return dict(status=exc.status, error=str(exc))


def halt(g, why, state="paused"):
    g.update(
        state=state, reason=why, version=g["version"] + 1, pending=None, clear=None
    )


async def control(db, p, ref, cmd):
    g = await read_goal(db, ref, True)
    check(g, "Unknown goal.", 404)
    check(
        p.actor == g["owner"] or p.role == "lead", "Owner or team lead required.", 403
    )
    prior = replay_command(g, cmd)
    if prior:
        return prior
    op = cmd["operation"]
    check(
        (g["reason"] != "restore" or op == "cancel")
        and g["version"] == cmd["version"]
        and g["state"] in ("active", "paused")
        and time.time() < g["until"],
        "Refresh goal state.",
        409,
    )
    check(
        len(g["controls"]) < BUDGET["controls"] - (0 if op == "cancel" else 1),
        "Control limit.",
        429,
    )
    if op == "cancel":
        halt(g, "cancelled", "cancelled")
    elif op == "pause":
        check(g["state"] == "active", "Already paused.", 409)
        halt(g, "paused")
    else:
        check(
            await active_role(db, p.team, g["owner"], g["role"])
            and g["policy"] == POLICY
            and g["agent"] == AGENT,
            "Owner or policy unavailable.",
            409,
        )
        if op == "assign":
            lead = cmd["decision_owner"]
            src, _ = await source(db, ref)
            check(src and lead != g["decision_owner"], "Assignment unavailable.", 409)
            await validate_assignment(db, ref, lead, g["owner"], src["actor"])
            g["decision_owner"] = lead
        elif op == "steer":
            g["threshold"] = cmd["threshold"]
            g["reevaluate"] = True
        else:
            check(
                op == "resume" and g["state"] == "paused" and g["reason"] != "restore",
                "Cannot resume.",
                409,
            )
            g["state"] = "active"
        g.update(version=g["version"] + 1, pending=None, reason=op, clear=None)
    invalidate(g, "reassigned" if op == "assign" else op, time.time())
    reply = remember(g, cmd)
    await save_goal(db, g)
    return reply


async def live(db, g):
    return running(g, time.time()) and await active_role(
        db, g["team"], g["owner"], g["role"]
    )


def finish(g, tick, label):
    g["cycle"] = tick["cycle"]
    g["pending"] = None
    g["history"] = (
        g["history"]
        + [
            dict(
                cycle=g["cycle"],
                trigger=tick["reason"],
                at=time.time(),
                outcome=label,
                revision=g["cursor"],
            )
        ]
    )[-12:]
    if g["state"] in ("active", "paused") and (
        g["cycle"] >= BUDGET["wakes"] or not affordable(g)
    ):
        halt(g, "budget", "exhausted")


async def reserve(pool, ref, tick):
    async with scoped(pool, ref.team) as db:
        g = await read_goal(db, ref, True)
        if not g or g["run"] != tick["run"] or g["state"] not in ("active", "paused"):
            return True
        if tick["cycle"] <= g["cycle"]:
            return False
        if tick["cycle"] > g["started"]:
            g["started"] = tick["cycle"]
            g["wakes"] += 1
            g["timers"] += int(tick["reason"] == "timer")
            g["events"] += int(tick["reason"] == "event")
        now = time.time()
        if now >= g["until"]:
            halt(g, "deadline", "expired")
        elif g["state"] == "active" and not await live(db, g):
            halt(g, "authority")
        if g["state"] != "active":
            label = g["reason"]
        elif not affordable(g):
            label = "budget"
        else:
            src, _ = await source(db, ref)
            if not src:
                label = "no-current-proof"
            elif src["rev"] < g["cursor"]:
                label = "older"
            elif (
                src["rev"] == g["cursor"]
                and not g.get("reevaluate")
                and not (g["clear"] and now - g["clear"]["since"] >= HOLD)
            ):
                label = "unchanged"
            else:
                g["checks"] += 1
                g["mock_tokens"] += CHARGE
                claim = dict(
                    cycle=tick["cycle"],
                    version=g["version"],
                    run=g["run"],
                    source=src,
                    attempt=g["checks"],
                    deadline=min(now + 10, g["until"]),
                )
                g["pending"] = claim
                await save_goal(db, g)
                return claim
        finish(g, tick, label)
        await save_goal(db, g)
        return g["state"] not in ("active", "paused")


async def checked_input(pool, ref, claim):
    async with scoped(pool, ref.team) as db:
        g = await read_goal(db, ref)
        if not g or not await live(db, g):
            return None
        src, raw = await source(db, ref)
        return raw if fresh_claim(g, claim, src, time.time()) else None


async def publish_finding(pool, ref, tick, claim, records, via):
    async with scoped(pool, ref.team) as db:
        g = await read_goal(db, ref, True)
        if not g or g["run"] != tick["run"] or g["state"] not in ("active", "paused"):
            return True
        if tick["cycle"] <= g["cycle"] or g["pending"] != claim:
            return False
        src, raw = await source(db, ref)
        now = time.time()
        label = "superseded"
        if not await live(db, g):
            halt(g, "authority")
        elif src and raw == records and fresh_claim(g, claim, src, now):
            verdict, _ = evaluate(records, src["captured"], now, g["threshold"])
            label = observe(g, src, verdict, now)
            g["reevaluate"] = False
            if label == "finding":
                g["findings"].append(
                    dict(
                        key=reference(g),
                        generation=g["generation"],
                        source=src,
                        threshold=g["threshold"],
                        cycle=tick["cycle"],
                        at=now,
                        via=via,
                        version=g["version"],
                    )
                )
                work = await db.fetchval(
                    "SELECT body FROM work_view WHERE team=$1 AND id=$2 FOR SHARE",
                    ref.team, ref.work,
                )
                invalidate(g, "superseded", now)
                g["attention"].append(queue_item(g, work, g["findings"][-1]))
        finish(g, tick, label)
        await save_goal(db, g)
        return g["state"] not in ("active", "paused")


async def present(db, p, ref):
    p.require("read")
    g = await read_goal(db, ref)
    if not g:
        check(
            await db.fetchval(
                "SELECT 1 FROM work_view WHERE team=$1 AND id=$2", ref.team, ref.work
            ),
            "No such source.",
            404,
        )
        return {"goal": None}
    now = time.time()
    if now >= g["created"] + BUDGET["visible"]:
        return {"goal": None, "retired": True}
    doc = {
        k: v
        for k, v in g.items()
        if k not in ("pending", "controls", "findings", "clear")
    }
    doc["attention"] = audit(g)
    doc["changes"] = [
        dict(
            actor=r["actor"],
            operation=r["action"],
            at=r["at"],
            version=r["result"]["version"],
        )
        for r in g["controls"].values()
    ]
    doc["changes"].sort(key=lambda x: x["version"])
    doc["findings"] = []
    doc["reported"] = len(g["findings"])
    if now >= g["until"] and g["state"] in ("active", "paused"):
        doc["state"] = "expired"
    if doc["state"] == "active" and not await live(db, g):
        doc.update(state="paused", reason="authority")
    if doc["state"] == "active" and g["findings"]:
        last = g["findings"][-1]
        src, raw = await source(db, ref)
        if (
            src
            and last["source"] == src
            and last["key"] == reference(g)
            and last["threshold"] == g["threshold"]
        ):
            verdict, excess = evaluate(
                raw, src["captured"], time.time(), g["threshold"]
            )
            if verdict == "hit":
                doc["findings"].append(
                    dict(
                        last,
                        excess=excess,
                        recommendation="Inspect the current pool limit and correlated rollout with the service owner.",
                        evidence=["ticket", "metric", "change"],
                    )
                )
    return {"goal": doc}
