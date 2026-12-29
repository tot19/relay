# SPDX-License-Identifier: Apache-2.0
"""Only the bidirectional Relay API can request a goal. Wake notifications carry no authority."""

import asyncio
from datetime import timedelta
from temporalio import activity
from temporalio.client import WithStartWorkflowOperation
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy
from relay import evidence
from relay.contracts import Problem, check, identifier, integer, fingerprint
from .scope import WorkRef
from .authority import scoped
from .config import QUEUE, provider
from .goal_flow import Monitor
from .decision_store import dispatch_notice
from .goal_store import (
    read_goal,
    register,
    source,
    replay_command,
    control,
    present,
    reserve,
    checked_input,
    publish_finding,
)


async def notify_goal(client, ref):
    # A notification only reduces latency. The next durable timer reads the same source.
    try:
        async with asyncio.timeout(1.5):
            await client.get_workflow_handle(ref.watch_id).signal(Monitor.changed)
    except Exception:
        return False
    return True


async def register_remote(client, ref, cmd):
    workflow_id = ref.watch_id
    event = cmd["digest"]
    op = WithStartWorkflowOperation(
        Monitor.run,
        id=workflow_id,
        task_queue=QUEUE,
        execution_timeout=timedelta(seconds=720),
        id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
        # A failed registration with no PG receipt may close after 60s.
        # The team/work primary key permanently excludes a second subscription.
        id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
    )
    try:
        async with asyncio.timeout(14):
            reply = await client.execute_update_with_start_workflow(
                Monitor.register, cmd, id=event, start_workflow_operation=op
            )
    except Exception:
        raise Problem(
            "Goal registration uncertain. Refresh and retry the same event.", 503
        ) from None
    if "error" in reply:
        raise Problem(reply["error"], reply["status"])
    return reply


async def goal_request(pool, client, p, method, route, body):
    creating = route == ["goals"]
    try:
        ref = WorkRef(p.team, identifier(body["work_id"] if creating else route[1]))
    except ValueError:
        raise Problem("No such source.", 404) from None
    if method == "GET":
        async with scoped(pool, p.team, actor=p) as db:
            return await present(db, p, ref)
    p.require("start")
    op = "create" if creating else body["operation"]
    check(
        creating or op in ("pause", "resume", "steer", "cancel", "assign"),
        "Unknown goal control.",
    )
    cmd = dict(
        team=p.team,
        id=ref.work,
        actor=p.actor,
        role=p.role,
        event_id=identifier(body["event_id"]),
        operation=op,
    )
    if op == "assign" or "decision_owner" in body:
        check(op in ("create", "assign"), "Unexpected assignment.")
        cmd["decision_owner"] = identifier(body.get("decision_owner"))
    if not creating:
        cmd["version"] = integer(body["version"])
    if op in ("steer", "create"):
        cmd["threshold"] = integer(body.get("threshold"), 1, 40)
    else:
        check("threshold" not in body, "Only steering can change the threshold.")
    if creating:
        cmd["interval"] = integer(body["interval"], 4, 60)
    cmd["digest"] = fingerprint(cmd)
    async with scoped(pool, p.team, actor=p) as db:
        if creating:
            prior = await read_goal(db, ref)
            if prior:
                previous = replay_command(prior, cmd)
                check(previous, "A goal already owns this source.", 409)
                return previous
            check(
                await db.fetchval(
                    "SELECT 1 FROM work_view WHERE team=$1 AND id=$2",
                    ref.team,
                    ref.work,
                ),
                "No such source.",
                404,
            )
            src, _ = await source(db, ref)
            check(src, "A current, evidenced signal is required.", 409)
            cmd["basis"] = src
        else:
            reply = await control(db, p, ref, cmd)
    if creating:
        reply = await register_remote(client, ref, cmd)
        async with scoped(pool, p.team, actor=p) as db:
            stored = await read_goal(db, ref)
            check(
                stored and replay_command(stored, cmd) == reply,
                "Unconfirmed goal.",
                503,
            )
    else:
        await notify_goal(client, ref)
    return reply


class GoalActivities:
    def __init__(self, pool):
        self.pool = pool

    @activity.defn(name="register_goal")
    async def register_goal(self, cmd: dict) -> dict:
        return await register(self.pool, cmd)

    @activity.defn(name="goal_tick")
    async def goal_tick(self, tick: dict) -> bool:
        ref = WorkRef(tick["team"], tick["id"])
        if tick["cycle"] > 1:
            await dispatch_notice(self.pool, ref, tick)
        claim = await reserve(self.pool, ref, tick)
        if isinstance(claim, bool):
            return claim
        via = "dsh" if provider() == "dsh" else evidence.mode()
        if via in ("mcp", "dsh"):
            loop = asyncio.get_running_loop()

            def authorize():
                live = asyncio.run_coroutine_threadsafe(
                    checked_input(self.pool, ref, claim), loop
                ).result(timeout=3)
                check(live is not None, "Goal input unavailable.", 409)
                return live

            def read(requested, kind):
                check(requested == ref.work, "Outside goal scope.", 404)
                return authorize()[kind]

            try:
                if via == "dsh":
                    from relay import session

                    context = dict(
                        id=ref.work,
                        goal="Inspect current connection margin only. Return no action.",
                        attempt_id="CHECK-" + fingerprint(claim)[:16],
                        due=claim["deadline"],
                    )
                    records, _, receipt = await asyncio.to_thread(
                        session.execute, context, authorize
                    )
                    check(len(receipt["calls"]) == 3, "Incomplete tool calls.", 409)
                else:
                    # The SDK invokes synchronous lookups inline. Keep its loop off the DB loop.
                    records = await asyncio.to_thread(
                        lambda: asyncio.run(evidence._collect(ref.work, read))
                    )
            except Exception:
                records = None
        else:
            records = await checked_input(self.pool, ref, claim)
        return await publish_finding(self.pool, ref, tick, claim, records, via)
