# SPDX-License-Identifier: Apache-2.0
"""Version-pinned bootstrap and lineage checks for a reserved, initially empty namespace."""

import asyncio
from secrets import token_hex
from temporalio.common import WorkflowIDReusePolicy
from temporalio.service import RPCError, RPCStatusCode
from relay.contracts import check
from .barrier import CONTROL, REVISION, TARGET, ready, guard, target_db
from .config import HERE, QUEUE, connect_temporal
from .lineage import Lineage

LINEAGE_ID = "relay-deployment-v12-eval"


async def stamp(client, site, epoch, *, create=False):
    wid = LINEAGE_ID
    if create:
        await client.start_workflow(
            Lineage.run,
            id=wid,
            task_queue=QUEUE,
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
        )
    handle = client.get_workflow_handle(wid)
    await handle.signal(Lineage.checkpoint, site + "." + epoch)
    await lineage(client, site, epoch)


async def lineage(client, site, epoch):
    handle = client.get_workflow_handle(LINEAGE_ID)
    try:
        history = await handle.fetch_history()
    except RPCError as exc:
        check(exc.status != RPCStatusCode.NOT_FOUND, "Temporal lineage missing.", 503)
        raise
    check(
        history.events
        and not any(
            e.HasField(field)
            for e in history.events
            for field in (
                "workflow_execution_completed_event_attributes",
                "workflow_execution_terminated_event_attributes",
                "workflow_execution_timed_out_event_attributes",
                "workflow_execution_failed_event_attributes",
                "workflow_execution_canceled_event_attributes",
                "workflow_execution_continued_as_new_event_attributes",
            )
        ),
        "Inactive Temporal lineage.",
        503,
    )
    events = [
        e.workflow_execution_signaled_event_attributes
        for e in history.events
        if e.HasField("workflow_execution_signaled_event_attributes")
    ]
    check(
        events
        and events[-1].signal_name == "checkpoint"
        and await client.data_converter.decode(events[-1].input.payloads) == [site + "." + epoch],
        "Temporal lineage mismatch.",
        503,
    )


async def attested(pool, client, *, intake=False):
    site, epoch = await ready(pool)
    async with target_db() as target:
        check(await guard(target, "") == (site, epoch), "Unpaired target.", 503)
    try:
        async with asyncio.timeout(3):
            await lineage(client, site, epoch)
    except (TimeoutError, RuntimeError, RPCError) as exc:
        # Keep bounded cold intake in an engine outage. Never downgrade confirmed skew.
        if (
            not intake
            or isinstance(exc, RPCError)
            and exc.status not in (RPCStatusCode.UNAVAILABLE, RPCStatusCode.DEADLINE_EXCEEDED)
        ):
            raise
        return False
    return True


async def bootstrap(pool, *, legacy=False):
    client = await connect_temporal()
    async with pool.acquire() as app, app.transaction():
        await app.execute("SELECT pg_advisory_xact_lock(701,1)")
        old = await app.fetchval("SELECT to_regclass('public.members') IS NOT NULL")
        exists = await app.fetchval("SELECT to_regclass('public.relay_control') IS NOT NULL")
        if exists:
            check(not legacy, "Migration already applied.", 409)
            await attested(pool, client)
            return
        check(old == legacy, "Use init for fresh sites or upgrade-empty for empty 0.6.", 409)
        if legacy:
            # Refuse even one account or unowned row. Do not import legacy grants.
            await app.execute("""LOCK TABLE members,work_view,requests,journal,snapshots,
                mock_notes,skill_catalog,eval_runs,probe_grants,probe_audit IN ACCESS EXCLUSIVE MODE""")
            # Validating a temporary always-false constraint checks every physical row,
            # including rows invisible through tenant RLS. The exclusive locks are held to commit.
            for table in (
                "members",
                "work_view",
                "requests",
                "journal",
                "snapshots",
                "mock_notes",
                "skill_catalog",
                "eval_runs",
                "probe_grants",
                "probe_audit",
            ):
                await app.execute(
                    "ALTER TABLE " + table + " ADD CONSTRAINT require_empty CHECK (false)"
                )
                await app.execute("ALTER TABLE " + table + " DROP CONSTRAINT require_empty")
        await app.execute((HERE / "schema.sql").read_text())
        site, epoch = token_hex(16), token_hex(16)
        async with target_db() as target:
            await target.execute(TARGET)
            for db in (app, target):
                await db.execute(CONTROL)
                await db.execute(
                    """INSERT INTO relay_control
                  SELECT true,$1,$2,$3,true,oid,0 FROM pg_database WHERE datname=current_database()""",
                    site,
                    epoch,
                    REVISION,
                )
            await stamp(client, site, epoch, create=True)
