#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Shared Relay deployment. No fallback to SQLite, a cloud workflow engine or a default user."""

import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys

from shared.authority import scoped
from shared.deployment import bootstrap, attested
from shared.barrier import BUILD, guard
from shared.lineage import Lineage
from shared.runtime import server_options, cluster
from relay.contracts import GRANTS, TEAMS, Problem, check, identifier, integer
from shared.config import QUEUE, connect_db, connect_temporal, provider


async def run_worker(pool):
    from temporalio.worker import Worker
    from shared.activities import Activities
    from shared.investigation import Investigation

    check(
        os.getenv("RELAY_WORKER_BUILD", BUILD) == BUILD, "Worker build mismatch.", 503
    )
    client = await connect_temporal()
    await attested(pool, client)
    from shared.goals import GoalActivities
    from shared.goal_flow import Monitor

    watches = GoalActivities(pool)
    acts = Activities(pool, client)
    worker = Worker(
        client,
        build_id=BUILD,
        task_queue=QUEUE,
        workflows=[Investigation, Lineage, Monitor],
        activities=[
            acts.admitted,
            acts.inspect_work,
            acts.project,
            acts.record_note,
            watches.register_goal,
            watches.goal_tick,
        ],
        max_concurrent_activities=8,
        max_concurrent_local_activities=8,
    )
    print("Relay worker ready", provider(), flush=True)
    if not cluster():
        return await worker.run()

    async def heartbeat():
        while True:
            Path("/tmp/relay-tick").touch(mode=0o600)
            await asyncio.sleep(10)

    # A blocked event loop goes stale even if PID 1 is still present.
    async with asyncio.TaskGroup() as group:
        pulse = group.create_task(heartbeat())
        try:
            await worker.run()
        finally:
            pulse.cancel()


async def main(args):
    if args.command == "serve":
        import uvicorn
        from shared.api import application

        port = integer(args.port, 1, 65535)
        config = uvicorn.Config(
            application(port),
            **server_options(),
            port=port,
            ws="none",
            access_log=False,
            proxy_headers=False,
            server_header=False,
        )
        return await uvicorn.Server(config).serve()
    pool = await connect_db()
    try:
        if args.command in ("init", "upgrade-empty"):
            await bootstrap(pool, legacy=args.command == "upgrade-empty")
        elif args.command in ("pause", "seal", "witness", "resume"):
            from shared.checkpoint import operate

            await operate(pool, args)
        elif args.command == "member":
            async with scoped(pool, args.team) as db:
                actor = identifier(args.actor)
                token = secrets.token_urlsafe(32) if args.out else None
                if args.out:
                    with args.out.open("x") as f:
                        f.write(token + "\n")
                await db.execute(
                    "INSERT INTO members(actor,team,role,subject,token_hash) VALUES($1,$2,$3,$4,$5)",
                    actor,
                    args.team,
                    args.role,
                    args.subject,
                    hashlib.sha256(token.encode()).hexdigest() if token else None,
                )
        elif args.command == "revoke":
            async with pool.acquire() as db, db.transaction():
                await guard(db, "")
                change = await db.execute(
                    "UPDATE members SET active=false WHERE actor=$1",
                    identifier(args.actor),
                )
                check(change == "UPDATE 1", "Unknown account.")
        elif args.command == "export":
            # Only structured identifiers, outcomes and timing fields. No prompts, evidence or credentials.
            async with scoped(pool, args.team) as db:
                rows = await db.fetch(
                    """SELECT team,id,version,body->>'status' AS status,
                body->'result'->>'provider' AS provider,body->'result'->>'elapsed_ms' AS elapsed_ms,
                body->'result'->>'attempt_id' AS attempt_id FROM work_view WHERE team=$1 ORDER BY id""",
                    args.team,
                )
            for row in rows:
                print(json.dumps(dict(row)))
        elif args.command == "worker":
            await run_worker(pool)
    finally:
        await pool.close()


def parser():
    tool = argparse.ArgumentParser(description=__doc__)
    sub = tool.add_subparsers(dest="command", required=True)
    sub.add_parser("serve").add_argument("--port", type=int, default=8765)
    sub.add_parser("worker")
    sub.add_parser("init")
    sub.add_parser("upgrade-empty")
    sub.add_parser("pause")
    for action in ("seal", "witness"):
        sub.add_parser(action).add_argument("--out", type=Path, required=True)
    resume = sub.add_parser("resume")
    for field in ("seal", "witness"):
        resume.add_argument("--" + field, type=Path, required=True)
        resume.add_argument("--" + field + "-sha256", required=True)
    resume.add_argument("--ack-lost")
    m = sub.add_parser("member")
    m.add_argument("team", choices=TEAMS)
    m.add_argument("role", choices=GRANTS)
    m.add_argument("actor")
    target = m.add_mutually_exclusive_group(required=True)
    target.add_argument("--out", type=Path)
    target.add_argument("--subject")
    sub.add_parser("revoke").add_argument("actor")
    sub.add_parser("export").add_argument("team", choices=TEAMS)
    return tool


if __name__ == "__main__":
    os.umask(0o077)
    try:
        asyncio.run(main(parser().parse_args()))
    except (Problem, KeyError, OSError, ValueError) as exc:
        sys.exit("Relay: " + str(exc))
    except KeyboardInterrupt:
        pass
