# SPDX-License-Identifier: Apache-2.0
"""Cold, single-operator recovery. All three stores and independent operator pins must agree."""

import hashlib
import json
import time
from secrets import token_hex

from temporalio.client import WorkflowHistory
from temporalio.worker import Replayer

from relay.contracts import TEAMS, check, fingerprint
from .barrier import REVISION, BUILD, target_db
from .config import connect_temporal
from .deployment import lineage, stamp
from .investigation import Investigation
from .receipts import bound
from .scope import WorkRef

TABLES = (
    "requests",
    "work_view",
    "journal",
    "snapshots",
    "mock_notes",
    "probe_grants",
    "probe_audit",
    "skill_catalog",
    "memory_events",
    "goal_watch",
    "eval_runs",
)


def require(ok, message):
    check(ok, message, 503)


def read(path, pin):
    require(
        path.is_file() and not path.is_symlink() and path.stat().st_mode & 0o077 == 0,
        "Require private operator inputs.",
    )
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == pin, "Operator pin mismatch.")
    return json.loads(raw)


def publish(path, doc):
    raw = json.dumps(doc, sort_keys=True, indent=2).encode()
    with path.open("xb") as stream:
        stream.write(raw)
    print(
        json.dumps(
            dict(
                kind=doc["kind"],
                sha256=hashlib.sha256(raw).hexdigest(),
                requests=len(doc["commands"]),
                target_count=doc["target_count"],
            )
        )
    )


async def pause(pool):
    # Close the app first. A partial pause cannot open either side.
    async with pool.acquire() as db, db.transaction():
        site = await db.fetchval(
            """UPDATE relay_control SET serving=false
            WHERE revision=$1 RETURNING site""",
            REVISION,
        )
        require(site, "Unrecognized app revision.")
    async with target_db() as target:
        require(
            await target.fetchval(
                """UPDATE relay_control SET serving=false
                 WHERE revision=$1 AND site=$2 RETURNING true""",
                REVISION,
                site,
            ),
            "Unrecognized target revision or site.",
        )
    print("Intake and effects paused. Stop clients and workers before sealing.")


async def frozen(db, original):
    row = await db.fetchrow(
        """SELECT site,epoch,serving,generation,
          database_id=(SELECT oid FROM pg_database WHERE datname=current_database()) AS native
          FROM relay_control WHERE revision=$1 FOR UPDATE""",
        REVISION,
    )
    require(row and not row["serving"], "Pause the correct deployment first.")
    require(not original or row["native"], "Restored stores cannot issue authority.")
    return row["site"], row["epoch"], row["generation"], row["native"]


async def rows(db, table):
    # Tables come only from the constants here. Enumerate both tenant scopes explicitly.
    values = []
    for team in sorted(TEAMS):
        await db.execute("SELECT set_config('relay.team',$1,true)", team)
        values.extend(await db.fetch("SELECT * FROM " + table + " WHERE team=$1", team))
    return values


async def current(app, target):
    identities = {}
    for r in await app.fetch("SELECT * FROM members"):
        actor = r["actor"]
        identities[actor] = [
            fingerprint([actor, r["team"], r["role"], r["subject"], r["token_hash"]]),
            r["active"],
        ]
    receipts = await rows(target, "receipts")
    commands = await rows(app, "requests")
    return dict(
        members=identities,
        knowledge=fingerprint(
            [
                sorted(fingerprint(dict(x)) for x in await rows(app, "skill_catalog")),
                sorted(fingerprint(dict(x)) for x in await rows(app, "goal_watch")),
                sorted(fingerprint(dict(x)) for x in await rows(app, "memory_events")),
            ]
        ),
        target=fingerprint(sorted(fingerprint(dict(x)) for x in receipts)),
        target_count=len(receipts),
        commands=sorted(r["digest"] for r in commands),
    )


async def state_digest(app):
    parts = {}
    for table in TABLES:
        subset = []
        for team in sorted(TEAMS):
            await app.execute("SELECT set_config('relay.team',$1,true)", team)
            subset.extend(
                fingerprint(x[0])
                for x in await app.fetch(
                    "SELECT to_jsonb(t)::text FROM " + table + " t WHERE team=$1", team
                )
            )
        parts[table] = fingerprint(sorted(subset))
    return fingerprint(parts)


async def replay(client, ref):
    history = await client.get_workflow_handle(ref.workflow_id).fetch_history()
    exported = history.to_json()
    decoded = WorkflowHistory.from_json(ref.workflow_id, exported)
    require(
        decoded.events
        and decoded.events[
            0
        ].workflow_execution_started_event_attributes.task_queue.name
        == "relay-12-eval",
        "Incompatible history queue.",
    )
    await Replayer(workflows=[Investigation]).replay_workflow(decoded)
    return dict(digest=fingerprint(json.loads(exported)), events=len(history.events))


def reconcile(notes, receipts, pending, views):
    # Do not create a target entry here. A matching existing effect may only repair its own mirror.
    for key, note in notes.items():
        require(receipts.get(key) == note, "Missing or different target receipt.")
    for key, r in receipts.items():
        require(
            key == (r["team"], r["work_id"]) and key[0] == "atlas", "Foreign receipt."
        )
        if key not in notes:
            require(
                key in pending
                and key in views
                and pending[key]["action"] == "approve"
                and bound(r, pending[key], views[key]),
                "Unowned target receipt.",
            )
    for key, cmd in pending.items():
        require(
            cmd["action"] == "approve"
            and key in receipts
            and key in views
            and bound(receipts[key], cmd, views[key]),
            "Pending intent lacks committed proof. Preserve for operator review.",
        )


async def examine(app, target, client):
    views = {(r["team"], r["id"]): r["body"] for r in await rows(app, "work_view")}
    notes = {(r["team"], r["work_id"]): dict(r) for r in await rows(app, "mock_notes")}
    receipts = {
        (r["team"], r["work_id"]): dict(r) for r in await rows(target, "receipts")
    }
    pending = {}
    for r in await rows(app, "requests"):
        if (cmd := r["payload"]) is not None:
            key = r["team"], r["work_id"]
            require(
                key not in pending
                and WorkRef(*key).matches(cmd)
                and r["actor"] == cmd["actor"]
                and r["event_id"] == cmd["event_id"]
                and r["digest"]
                == cmd["digest"]
                == fingerprint({k: v for k, v in cmd.items() if k != "digest"}),
                "Ambiguous pending request.",
            )
            pending[key] = cmd
    reconcile(notes, receipts, pending, views)
    heads = {}
    for team, work in sorted(views):
        ref = WorkRef(team, work)
        heads[ref.workflow_id] = await replay(client, ref)
    return dict(app=await state_digest(app), histories=heads, pending=len(pending))


def decision(cut, current, authority, now, ack):
    require(cut == current and cut["kind"] == "seal", "Cut or history changed.")
    require(
        authority["kind"] == "witness"
        and authority["site"] == cut["site"]
        and authority["build"] == cut["build"] == BUILD,
        "Untrusted source.",
    )
    require(
        cut["at"] <= authority["at"] <= now and now - authority["at"] <= 900,
        "Stale authority. Obtain a fresh independent witness.",
    )
    require(
        cut["target"] == authority["target"], "Current receipts differ. Keep fenced."
    )
    require(
        authority["generation"] >= cut["generation"],
        "Authority predates this generation.",
    )
    require(cut["knowledge"] == authority["knowledge"], "Catalog changed. Keep fenced.")
    people = authority["members"]
    require(people.keys() == cut["members"].keys(), "Identity inventory changed.")
    revoked = []
    for actor, (binding, active) in cut["members"].items():
        key, live = people[actor]
        require(
            binding == key and type(live) is bool and (active or not live),
            "Identity binding or privilege changed.",
        )
        if not live:
            revoked.append(actor)
    then = set(cut["commands"])
    latest = set(authority["commands"])
    require(then <= latest, "Missing authoritative request inventory.")
    lost = sorted(latest - then)
    require(
        ack == (fingerprint(lost) if lost else None),
        f"Operator decision required for {len(lost)} absent requests. Digest {fingerprint(lost)}",
    )
    return revoked, len(lost)


async def release(app, target, revoked):
    await app.execute(
        "UPDATE members SET active=false WHERE actor=ANY($1::text[])", revoked
    )
    for team in sorted(TEAMS):
        await app.execute("SELECT set_config('relay.team',$1,true)", team)
        await app.execute(
            """UPDATE goal_watch SET body=body || jsonb_build_object('state','paused','reason','restore',
        'version',(body->>'version')::bigint+1,'pending',NULL,'clear',NULL)
        WHERE team=$1 AND body->>'state' IN ('active','paused')""",
            team,
        )
        await app.execute(
            """WITH revoked AS (UPDATE probe_grants SET revoked_by='restore'
              WHERE revoked_by IS NULL AND team=$1 RETURNING attempt)
              INSERT INTO probe_audit(attempt,kind,actor,team)
              SELECT attempt,'revoked','restore',$1 FROM revoked""",
            team,
        )
    # The inner target transaction commits before app traffic can resume.
    for db in (target, app):
        await db.execute("""UPDATE relay_control SET serving=true,
             generation=generation+1,database_id=(SELECT oid FROM pg_database WHERE datname=current_database())""")


async def operate(pool, args):
    if args.command == "pause":
        return await pause(pool)
    resume = args.command == "resume"
    if resume:
        cut = read(args.seal, args.seal_sha256)
        authority = read(args.witness, args.witness_sha256)
    async with pool.acquire() as app, app.transaction(), target_db() as target:
        site, epoch, generation, native = await frozen(app, not resume)
        require(
            (site, epoch, generation, native) == await frozen(target, not resume),
            "Skewed application and target.",
        )
        result = dict(
            site=site,
            generation=generation,
            build=BUILD,
            at=time.time(),
            kind=args.command,
            **await current(app, target),
        )
        if args.command != "witness":
            client = await connect_temporal()
            await lineage(client, site, epoch)
            result.update(await examine(app, target, client))
            if resume:
                result.update(epoch=epoch, kind="seal", at=cut["at"])
                require(
                    native or authority["generation"] > generation,
                    "Backup-time witness rejected.",
                )
                revoked, lost = decision(
                    cut, result, authority, time.time(), args.ack_lost
                )
                await release(app, target, revoked)
            else:
                result["epoch"] = token_hex(16)
                for db in (app, target):
                    await db.execute(
                        "UPDATE relay_control SET epoch=$1", result["epoch"]
                    )
                await stamp(client, site, result["epoch"])
    if resume:
        print(
            json.dumps(
                dict(
                    serving=True,
                    revoked=len(revoked),
                    absent=lost,
                    replays=[v["events"] for v in result["histories"].values()],
                    committed_pending=result["pending"],
                    target_count=result["target_count"],
                )
            )
        )
    else:
        publish(args.out, result)
