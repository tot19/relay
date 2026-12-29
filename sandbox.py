#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Local operator interface for the Atlas-only synthetic OpenShell diagnostic."""

import argparse
from datetime import timedelta
import asyncio
import json
import os
from pathlib import Path
import sys

from temporalio.worker import Worker
from relay.contracts import Problem, check, identifier
from shared.config import connect_db, connect_temporal, authenticate, private_file
from shared.authority import scoped
from shared.openshell import OpenShell, pins
from shared.probe_activity import DiagnosticActivities
from shared.probe_flow import Diagnostic, QUEUE
from shared.probe_store import admit, dispatch, cancel, event


def worker(client, pool, driver):
    acts = DiagnosticActivities(pool, driver)
    return Worker(
        client,
        task_queue=QUEUE,
        workflows=[Diagnostic],
        activities=[acts.execute, acts.cleanup],
        max_concurrent_activities=4,
        max_heartbeat_throttle_interval=timedelta(seconds=2),
    )


async def main(args):
    if args.action in ("worker", "request", "reconcile"):
        profile = pins()
    db = await connect_db()
    try:
        if args.action == "worker":
            driver = await OpenShell.configured()
            return await worker(await connect_temporal(), db, driver).run()
        p = await authenticate(db, private_file(args.token_file))
        wid, attempt = identifier(args.work), identifier(args.attempt)
        if args.action == "request":
            ref = await admit(db, p, wid, attempt, profile)
            handle = await dispatch(await connect_temporal(), ref)
            print(json.dumps({"workflow": handle.id, "attempt": attempt}))
        elif args.action == "cancel":
            await cancel(db, p, wid, attempt)
            print(json.dumps({"attempt": attempt, "cancel_requested_by": p.actor}))
        elif args.action == "reconcile":
            p.require("write")
            async with scoped(db, p.team, actor=p) as conn:
                row = await conn.fetchrow(
                    """SELECT digest FROM probe_grants WHERE team=$1 AND work_id=$2 AND attempt=$3
                    AND (expires<=clock_timestamp() OR revoked_by IS NOT NULL)""",
                    p.team,
                    wid,
                    attempt,
                )
                check(row, "No expired or withdrawn scope for this team.", 404)
                await event(conn, attempt, "operator-reconcile", p.actor)
            result = await DiagnosticActivities(db, await OpenShell.configured()).cleanup(
                dict(work=wid, attempt=attempt, digest=row["digest"])
            )
            print(json.dumps({"attempt": attempt, "cleanup": result}))
    finally:
        await db.close()


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    sub.add_parser("worker")
    for name in ("request", "cancel", "reconcile"):
        cmd = sub.add_parser(name)
        cmd.add_argument("work")
        cmd.add_argument("attempt")
        cmd.add_argument("--token-file", required=True, type=Path)
    return cli


if __name__ == "__main__":
    os.umask(0o077)
    try:
        asyncio.run(main(parser().parse_args()))
    except (Problem, KeyError, ValueError, OSError) as exc:
        sys.exit(f"Diagnostic refused. {exc}")
    except KeyboardInterrupt:
        pass
