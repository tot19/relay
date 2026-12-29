# SPDX-License-Identifier: Apache-2.0
"""Application admission and immutable binding. PostgreSQL stores receipts, Temporal owns retries."""

import json
import secrets

from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

from relay.contracts import check, fingerprint, identifier
from relay.evidence import snapshot
from .activities import manifest
from .authority import scoped
from .openshell import sha
from .probe_flow import Diagnostic, QUEUE, workflow_id

POOL = "087c575c421fe533ae3d65dd78b0d2e7664dc244b52e578664e1be532b1aa8b2"


def envelope(work, records):
    """Exactly the bundled Atlas pool fixture. No prompts, notes, tokens, arbitrary paths or user data."""
    r = work["result"]
    check(
        work["team"] == "atlas"
        and work["status"] == "approval"
        and r
        and work["engine"] == "rules"
        and fingerprint(work["fixture"]) == POOL
        and work["ticket"] == "INC-" + work["id"][4:14]
        and records == snapshot(work["fixture"], work["ticket"], work["rev"])
        and r.get("manifest") == manifest(work, r, records),
        "Diagnostic input outside the approved fixture.",
        403,
    )
    doc = {
        "team": "atlas",
        "work": work["id"],
        "attempt": r["attempt_id"],
        "revision": work["rev"],
        "fixture": "pool",
        "evidence": records,
    }
    payload = json.dumps(doc, sort_keys=True, allow_nan=False).encode()
    check(0 < len(payload) <= 4096, "Diagnostic payload too large.")
    return payload


async def authority(db, work_id, attempt, actor):
    row = await db.fetchrow(
        """SELECT w.body FROM work_view w JOIN members m ON w.team=m.team
        WHERE w.team='atlas' AND w.id=$1 AND m.actor=$2 AND m.role='lead' AND m.active""",
        work_id,
        actor,
    )
    check(row, "Diagnostic authority withdrawn.", 403)
    w = row["body"]
    check(
        w["id"] == work_id
        and w["requester"] != actor
        and w.get("result")
        and w["result"].get("attempt_id") == attempt,
        "Require independent approval scope and current attempt.",
        403,
    )
    snapshots = await db.fetch(
        "SELECT kind,body,digest FROM snapshots WHERE team='atlas' AND work_id=$1 AND rev=$2",
        work_id,
        w["rev"],
    )
    check(all(fingerprint(r["body"]) == r["digest"] for r in snapshots), "Evidence changed.", 403)
    return w, envelope(w, {r["kind"]: r["body"] for r in snapshots})


async def event(db, attempt, kind, actor):
    await db.execute(
        """INSERT INTO probe_audit(attempt,kind,actor) VALUES ($1,$2,$3)""", attempt, kind, actor
    )


async def admit(pool, p, work_id, attempt, profile):
    p.require("write")
    check(p.team == "atlas" and p.role == "lead", "Atlas lead required.", 403)
    identifier(work_id)
    identifier(attempt)
    async with scoped(pool, p.team, actor=p, snapshot=True) as db:
        work, payload = await authority(db, work_id, attempt, p.actor)
        owner = secrets.token_hex(16)
        claim = dict(
            team=p.team,
            actor=p.actor,
            work=work_id,
            attempt=attempt,
            version=work["version"],
            revision=work["rev"],
            name="relay-" + owner,
            owner=owner,
            input_sha=sha(payload),
            pins=profile,
            workflow=workflow_id(work_id, attempt),
        )
        inserted = await db.fetchval(
            """INSERT INTO probe_grants(attempt,team,work_id,claim,digest)
            VALUES ($1,'atlas',$2,$3,$4) ON CONFLICT DO NOTHING RETURNING attempt""",
            attempt,
            work_id,
            claim,
            fingerprint(claim),
        )
        if inserted:
            await event(db, attempt, "issued", p.actor)
        else:
            row = await db.fetchrow(
                """SELECT claim FROM probe_grants WHERE attempt=$1 AND work_id=$2
                AND team='atlas' AND revoked_by IS NULL AND expires>clock_timestamp()""",
                attempt,
                work_id,
            )
            check(
                row
                and row["claim"] == dict(claim, name=row["claim"]["name"], owner=row["claim"]["owner"]),
                "Scope already issued or expired.",
                409,
            )
            claim = row["claim"]
        return {"work": work_id, "attempt": attempt, "digest": fingerprint(claim)}


async def dispatch(client, ref):
    wid = workflow_id(ref["work"], ref["attempt"])
    try:
        return await client.start_workflow(
            Diagnostic.run,
            ref,
            id=wid,
            task_queue=QUEUE,
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
        )
    except WorkflowAlreadyStartedError:
        return client.get_workflow_handle(wid)


async def cancel(pool, p, work_id, attempt):
    p.require("start")
    async with scoped(pool, p.team, actor=p) as db:
        row = await db.fetchrow(
            """SELECT revoked_by,clean FROM probe_grants WHERE team=$1
            AND work_id=$2 AND attempt=$3 FOR UPDATE""",
            p.team,
            work_id,
            attempt,
        )
        check(row, "No such diagnostic.", 404)
        if not row["revoked_by"] and not row["clean"]:
            await db.execute("UPDATE probe_grants SET revoked_by=$2 WHERE attempt=$1", attempt, p.actor)
            await event(db, attempt, "revoked", p.actor)


async def receipt(pool, ref):
    async with scoped(pool, "atlas") as db:
        return await read_receipt(db, ref)


async def read_receipt(db, ref):
    row = await db.fetchrow(
        """SELECT *,expires>clock_timestamp() AS fresh FROM probe_grants
        WHERE team='atlas' AND work_id=$1 AND attempt=$2 AND digest=$3""",
        ref["work"],
        ref["attempt"],
        ref["digest"],
    )
    check(row and fingerprint(row["claim"]) == ref["digest"], "Unknown or altered scope.", 403)
    c = row["claim"]
    check(
        c["team"] == "atlas"
        and c["work"] == ref["work"]
        and c["attempt"] == ref["attempt"]
        and c["workflow"] == workflow_id(ref["work"], ref["attempt"])
        and c["name"] == "relay-" + c["owner"],
        "Invalid identity.",
        403,
    )
    return row


async def transition(pool, ref, expected, next_state, resource=None, proof=None):
    """Durable compare-and-set marker before any non-repeatable operation."""
    async with scoped(pool, "atlas") as db:
        updated = await db.fetchval(
            """UPDATE probe_grants SET stage=$3,
            resource=COALESCE(resource,$4),proof=COALESCE(proof,$5)
            WHERE attempt=$1 AND stage=$2 AND digest=$6 AND clean=false
            AND revoked_by IS NULL AND expires>clock_timestamp()
            AND (resource IS NULL OR resource=$4) RETURNING attempt""",
            ref["attempt"],
            expected,
            next_state,
            resource,
            proof,
            ref["digest"],
        )
        check(updated, "Scope moved or was revoked.", 403)
        await event(db, ref["attempt"], next_state, "probe-worker")


async def finish(pool, ref, kind, *, clean=False):
    async with scoped(pool, "atlas") as db:
        changed = await db.fetchval(
            """UPDATE probe_grants SET clean=$3,cleanup=$4,
            revoked_by=COALESCE(revoked_by,'probe-worker')
            WHERE attempt=$1 AND digest=$2 AND NOT clean AND cleanup IS DISTINCT FROM $4
            RETURNING attempt""",
            ref["attempt"],
            ref["digest"],
            clean,
            kind,
        )
        if changed:
            await event(db, ref["attempt"], kind, "probe-worker")
    return kind
