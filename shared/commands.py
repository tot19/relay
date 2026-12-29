# SPDX-License-Identifier: Apache-2.0
"""Admission from authenticated requests to stable Temporal workflow IDs."""

import asyncio
from datetime import timedelta
import uuid

from temporalio.client import WithStartWorkflowOperation
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy

from relay.contracts import Problem, check, fingerprint, identifier, integer, line
from .activities import GRANT
from .authority import Admission, scoped
from relay.pacing import Pressure
from .scope import WorkRef
from .delivery import LEASE, Ticket, summary, follow, settle, uncertain
from relay.contracts import Principal
from .config import QUEUE, provider
from .investigation import Investigation


def fields(body, required, extra=()):
    check(
        type(body) is dict
        and set(required) <= body.keys() <= set(required) | set(extra),
        "Missing or unexpected fields.",
    )


def normalize(p, action, wid, body, cases):
    check(action in GRANT, "Unknown action.", 404)
    p.require(GRANT[action])
    check(isinstance(body, dict), "Expected a JSON object.")
    # PostgreSQL jsonb rejects NUL and unpaired surrogates. Refuse before durable submission.
    for value in body.values():
        if isinstance(value, str):
            check(all(c.isprintable() or c in "\n\r\t" for c in value), "Invalid text.")
    event_id = identifier(body.get("event_id", uuid.uuid4().hex))
    cmd = {
        "action": action,
        "actor": p.actor,
        "role": p.role,
        "team": p.team,
        "event_id": event_id,
    }
    if action in ("signal", "request"):
        fields(
            body,
            ["case"] + (["goal"] if action == "request" else []),
            ["event_id"]
            + (["incident", "seq", "version"] if action == "signal" else []),
        )
        fixture = cases.get(identifier(body["case"]))
        check(fixture, "Unknown synthetic case.", 404)
        incident = identifier(
            body.get(
                "incident",
                ("ASK-" if action == "request" else "BP-") + fingerprint(event_id)[:14],
            )
        )
        wid = "RUN-" + fingerprint([p.team, incident])[:20].upper()
        cmd.update(
            fixture={
                k: v for k, v in fixture.items() if k not in {"expected", "required"}
            },
            incident=incident,
            goal=line(body.get("goal", "Assess incident evidence.")),
            seq=integer(body.get("seq", 1)),
            engine=provider(),
        )
        if "version" in body:
            cmd["version"] = integer(body["version"])
    else:
        required = {
            "steer": ["goal"],
            "cancel": ["reason"],
            "approve": ["manifest"],
            "review": ["verdict", "seconds"],
            "retry": [],
        }[action]
        fields(
            body,
            ["rev", "version", *required],
            ["event_id"] + (["comment"] if action == "review" else []),
        )
        cmd.update(rev=integer(body["rev"]), version=integer(body["version"]))
        if action == "steer":
            cmd["goal"] = line(body["goal"])
        if action == "cancel":
            cmd["reason"] = line(body["reason"])
        if action == "approve":
            cmd["manifest"] = identifier(body["manifest"])
        if action == "review":
            check(body["verdict"] in ("accept", "revise", "reject"), "Unknown verdict.")
            comment = body.get("comment", "")
            check(isinstance(comment, str) and len(comment) <= 500, "Invalid comment.")
            cmd.update(
                comment=comment,
                verdict=body["verdict"],
                seconds=integer(body["seconds"], 1, 86400),
            )
    if action in ("signal", "request", "retry") and provider() == "routed":
        from relay.routing import AGENT, select

        cmd["model_policy"] = select(p.team, AGENT).digest
    cmd["id"] = identifier(wid)
    cmd["input_hash"] = fingerprint(dict(body, event_id=event_id))
    cmd["digest"] = fingerprint(cmd)
    return cmd


async def submit(
    pool, client, cmd, *, deferred=False, admission: Admission | None = None
):
    team, wid = cmd["team"], cmd["id"]
    initiating = cmd["action"] in ("signal", "request")
    event = cmd["event_id"]
    try:
        ref = WorkRef(team, wid)
    except ValueError:
        raise Problem("Work not found.", 404) from None
    member = Principal(team, cmd["actor"], cmd["role"])
    member.require(GRANT[cmd["action"]])
    check(
        cmd["digest"] == fingerprint({k: v for k, v in cmd.items() if k != "digest"}),
        "Admission integrity mismatch.",
        409,
    )
    async with (
        (admission or Admission()).turn(team, cmd["action"]),
        scoped(pool, team, actor=member) as db,
    ):
        # Serialize budget reservation only. No Temporal call can retain a DB lock.
        await db.execute("SELECT pg_advisory_xact_lock(515,hashtext($1))", team)
        await db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1,0))", ref.workflow_id
        )
        existing = await db.fetchval(
            "SELECT body FROM work_view WHERE team=$1 AND id=$2", team, wid
        )
        check(initiating or existing, "Work not found.", 404)
        row = await db.fetchrow(
            "SELECT *,clock_timestamp() AS sampled_at FROM requests WHERE team=$1 AND event_id=$2",
            team,
            event,
        )
        new = row is None
        if new:
            check(
                not existing or existing["status"] not in ("closed", "cancelled"),
                "Investigation is closed.",
                409,
            )
            pending, age = await db.fetchrow(
                """SELECT count(*),coalesce(extract(epoch FROM clock_timestamp()-min(accepted_at)),0)::float8
                   FROM requests WHERE team=$1 AND payload IS NOT NULL""",
                team,
            )
            capacity = 20 if cmd["action"] in ("approve", "cancel", "review") else 16
            if not pending < capacity:
                raise Pressure(age)
            check(
                existing or "version" not in cmd,
                "A version requires existing work.",
                409,
            )
            if existing and not initiating:
                check(
                    (cmd["rev"], cmd["version"])
                    == (existing["rev"], existing["version"]),
                    "Stale work version. Refresh first.",
                    409,
                )
            limit = {"approve": 72, "cancel": 80, "review": 80}.get(cmd["action"], 64)
            n = await db.fetchval(
                "SELECT count(*) FROM requests WHERE team=$1 AND work_id=$2", team, wid
            )
            check(n < limit, "Investigation admission limit reached.", 429)
            row = await db.fetchrow(
                """INSERT INTO requests(team,event_id,work_id,actor,digest,payload,attempts,lease_until)
                   VALUES ($1,$2,$3,$4,$5,$6,CASE WHEN $7::boolean THEN 0 ELSE 1 END,
                    CASE WHEN NOT $7 THEN clock_timestamp()+make_interval(secs=>$8) END) RETURNING *,clock_timestamp() AS sampled_at""",
                team,
                event,
                wid,
                cmd["actor"],
                cmd["digest"],
                cmd,
                deferred,
                float(LEASE),
            )
        check(
            row
            and row["digest"] == cmd["digest"]
            and row["work_id"] == wid
            and row["actor"] == cmd["actor"],
            "Event reused with a different actor or command.",
            409,
        )
        if deferred:
            return summary(row)
        if row["response"]:
            return dict(row["response"], duplicate=True, intake="duplicate")
    if not new:
        return await follow(pool, member, cmd)
    return await transmit(pool, client, Ticket.load(row))


async def transmit(pool, client, ticket: Ticket, *, background=False):
    cmd = ticket.command
    event = ticket.event
    initiating = cmd["action"] in ("signal", "request")
    workflow_id = ticket.ref.workflow_id
    try:
        # Bound the background call, including lazy connect, inside a live epoch.
        # An inline caller may outlive ownership. Settlement is still epoch-fenced.
        seconds = LEASE - 2 if background else 80
        async with asyncio.timeout(seconds):
            if initiating:
                start = WithStartWorkflowOperation(
                    Investigation.run,
                    workflow_id,
                    id=workflow_id,
                    task_queue=QUEUE,
                    id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
                    id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                )
                result = await client.execute_update_with_start_workflow(
                    Investigation.command,
                    cmd,
                    id=event,
                    start_workflow_operation=start,
                    rpc_timeout=timedelta(seconds=seconds),
                )
            else:
                handle = client.get_workflow_handle(workflow_id)
                result = await handle.execute_update(
                    Investigation.command,
                    cmd,
                    id=event,
                    rpc_timeout=timedelta(seconds=seconds),
                )
    except Exception:
        return await uncertain(pool, ticket)
    if "error" in result:
        await settle(pool, ticket, result)
        raise Problem(result["error"], result["status"])
    return result
