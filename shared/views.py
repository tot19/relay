# SPDX-License-Identifier: Apache-2.0
"""Team-scoped PostgreSQL reads. The API never opens a SQLite store."""

import time

from relay import VERSION, evaluation
from relay.contracts import check, fingerprint, identifier, integer
from relay.service import summarize
from .config import provider
from .delivery import lookup
from .knowledge import latest, verified, checked, reuse, catalog
from .provenance import TITLE, NAME, RETENTION, bundle, endorsement, seal


async def find(db, p, wid):
    row = await db.fetchval(
        "SELECT body FROM work_view WHERE team=$1 AND id=$2", p.team, identifier(wid)
    )
    check(row, "No such work.", 404)
    return row


async def items(db, team):
    return [
        r["body"]
        for r in await db.fetch(
            "SELECT body FROM work_view WHERE team=$1 ORDER BY (body->>'updated')::float8 DESC",
            team,
        )
    ]


async def board(db, p, cases):
    work = await items(db, p.team)
    skills = await catalog(db, p, cases)
    reports = [
        dict(r)
        for r in await db.fetch(
            """SELECT id,at,report->>'corpus' AS corpus,
        report->>'policy' AS policy,report->>'trials' AS trials,
        report->'baseline'->>'rate' AS baseline, report->'candidate'->>'rate' AS candidate
        FROM eval_runs WHERE team=$1 ORDER BY id DESC LIMIT 20""",
            p.team,
        )
    ]
    return {
        "version": VERSION,
        "shared": True,
        "team": p.team,
        "teams": [p.team],
        "role": p.role,
        "actor": p.actor,
        "grants": sorted(p.grants),
        "cases": [{"key": k, "title": v["title"]} for k, v in cases.items()],
        "tools": "mcp" if provider() in ("dsh", "routed") else "direct",
        "provider": provider(),
        "work": work,
        "ledger": summarize(work),
        "skills": skills,
        "evaluations": reports,
    }


async def show(db, p, wid, cases):
    w = await find(db, p, wid)
    w["history"] = [
        r["entries"]
        for r in await db.fetch(
            "SELECT entries FROM journal WHERE team=$1 AND work_id=$2 ORDER BY version",
            p.team,
            wid,
        )
    ]
    w["artifacts"] = [
        dict(r)
        for r in await db.fetch(
            """SELECT rev,kind,digest,captured AS at
        FROM snapshots WHERE team=$1 AND work_id=$2 ORDER BY rev DESC,kind""",
            p.team,
            wid,
        )
    ]
    w["notes"] = [
        dict(r)
        for r in await db.fetch(
            "SELECT * FROM mock_notes WHERE team=$1 AND work_id=$2", p.team, wid
        )
    ]
    w["knowledge"] = await reuse(db, p, w, cases)
    w["memory"] = [
        wid for m in w["knowledge"]["matches"] for wid in m["guide"]["bundle"]["ids"]
    ]
    w["probes"] = [
        dict(row)
        for row in await db.fetch(
            """SELECT g.attempt,g.stage,g.clean,g.cleanup,g.claim->>'input_sha' AS input_sha,
                g.claim->'pins'->>'effective' AS policy_sha,g.proof,g.revoked_by,
                jsonb_agg(jsonb_build_object('kind',a.kind,'actor',a.actor,
                    'at',extract(epoch FROM a.at)) ORDER BY a.seq) AS events
            FROM probe_grants g JOIN probe_audit a ON g.attempt=a.attempt
            WHERE g.team=$1 AND g.work_id=$2 GROUP BY g.attempt ORDER BY g.attempt""",
            p.team,
            wid,
        )
    ]
    return w


async def draft_guide(db, p, cases):
    p.require("propose")
    await db.execute("SELECT pg_advisory_xact_lock(hashtext($1))", p.team + NAME)
    row = await latest(db, p.team, edit=True)
    barrier = await db.fetchval(
        "SELECT max(retired_at) FROM skill_catalog WHERE team=$1 AND name=$2",
        p.team,
        NAME,
    )
    now = time.time()
    ids = await db.fetch(
        """SELECT id FROM work_view WHERE team=$1 AND body->'fixture'->>'category'=$2
      AND body->'review'->>'verdict'='accept' AND (body->>'updated')::float8>$3
      ORDER BY (body->>'updated')::float8 DESC,id LIMIT 24""",
        p.team,
        TITLE,
        max(barrier or 0, now - RETENTION),
    )
    sources = []
    for x in ids:
        proof = await verified(db, p.team, x["id"], cases, prior=True)
        if (
            proof
            and max(barrier or 0, now - RETENTION)
            < proof["captured"]
            <= proof["verified_at"]
            <= now
        ):
            sources.append(proof)
            if len(sources) == 2:
                break
    check(len(sources) == 2, "Two current, verified routine examples required.", 409)
    b = bundle(sources, p.actor, p.role)
    if (
        row
        and row["stage"] in ("draft", "approved")
        and row["bundle"].get("sources") == sources
    ):
        check(
            await checked(db, p, row, cases, draft=row["stage"] == "draft"),
            "Retire invalid version first.",
            409,
        )
        return dict(name=NAME, version=row["version"])
    version = row["version"] + 1 if row else 1
    if row and row["stage"] != "retired":
        await db.execute(
            "UPDATE skill_catalog SET stage='superseded' WHERE team=$1 AND name=$2 AND version=$3",
            p.team,
            NAME,
            row["version"],
        )
    expires = min(s["captured"] for s in sources) + RETENTION
    digest = seal(
        dict(
            team=p.team,
            name=NAME,
            version=version,
            created=now,
            expires=expires,
            author=p.actor,
            bundle=b,
        )
    )
    await db.execute(
        """INSERT INTO skill_catalog(team,name,version,stage,author,bundle,created,expires,manifest)
          VALUES($1,$2,$3,'draft',$4,$5,$6,$7,$8)""",
        p.team,
        NAME,
        version,
        p.actor,
        b,
        now,
        expires,
        digest,
    )
    return dict(name=NAME, version=version)


async def manage_guide(db, p, cases, name, version, action):
    p.require("publish")
    check(identifier(name) == NAME, "Unknown guide.", 404)
    await db.execute("SELECT pg_advisory_xact_lock(hashtext($1))", p.team + NAME)
    row = await latest(db, p.team, edit=True)
    check(
        row and row["version"] == integer(int(version)) and row["stage"] != "retired",
        "Guide unavailable.",
        409,
    )
    if action == "retire":
        await db.execute(
            """UPDATE skill_catalog SET stage='retired',author='removed',bundle='{}',manifest=NULL,
          endorsement=NULL,publisher=NULL,retired_by=$3,retired_at=$4 WHERE team=$1 AND name=$2
          AND stage<>'retired'""",
            p.team,
            NAME,
            p.actor,
            time.time(),
        )
        return {"retired": True}
    check(
        action == "publish"
        and p.actor != row["author"]
        and await checked(db, p, row, cases, draft=True),
        "Independent lead and current evidence required.",
        409,
    )
    await db.execute(
        """UPDATE skill_catalog SET stage='approved',publisher=$4,endorsement=$5
            WHERE team=$1 AND name=$2 AND version=$3 AND stage='draft'""",
        p.team,
        NAME,
        row["version"],
        p.actor,
        endorsement(row, p.actor),
    )
    return {"published": True}


async def query(db, p, cases, method, route, body):
    p.require("read")
    match method, route:
        case "GET", ["deliveries", event]:
            return await lookup(db, p, event)
        case "GET", ["board"]:
            return await board(db, p, cases)
        case "GET", ["work", wid, "status"]:
            work = await find(db, p, wid)
            return {
                key: work[key] for key in ("id", "rev", "version", "status", "updated")
            }
        case "GET", ["work", wid]:
            return await show(db, p, wid, cases)
        case "GET", ["work", wid, "knowledge"]:
            return await reuse(db, p, await find(db, p, wid), cases)
        case "GET", ["work", wid, "evidence", rev, kind]:
            row = await db.fetchrow(
                "SELECT * FROM snapshots WHERE team=$1 AND work_id=$2 AND rev=$3 AND kind=$4",
                p.team,
                identifier(wid),
                integer(int(rev)),
                kind,
            )
            check(row, "Artifact not found.", 404)
            check(
                fingerprint(row["body"]) == row["digest"],
                "Artifact integrity check failed.",
                409,
            )
            return dict(row)
        case "POST", ["eval"]:
            p.require("eval")
            check(body.keys() <= {"trials"}, "Invalid options.")
            # Block concurrent appends only during this bounded local measurement.
            await db.execute("LOCK TABLE mock_notes IN SHARE MODE")
            count = "SELECT count(*) FROM mock_notes"
            before = await db.fetchval(count)
            report = evaluation.score(cases, body.get("trials", 3))
            report["target_writes"] = await db.fetchval(count) - before
            check(
                report["target_writes"] == 0, "Unexpected evaluation side effect.", 500
            )
            idx = await db.fetchval(
                "INSERT INTO eval_runs(team,actor,at,report) VALUES($1,$2,$3,$4) RETURNING id",
                p.team,
                p.actor,
                time.time(),
                report,
            )
            return {"id": idx, **report}
        case "GET", ["eval", idx]:
            report = await db.fetchval(
                "SELECT report FROM eval_runs WHERE team=$1 AND id=$2",
                p.team,
                integer(int(idx)),
            )
            check(report, "Report not found.", 404)
            return {"id": int(idx), **report}
        case "POST", ["work", wid, "propose"]:
            check(not body, "No options allowed.")
            anchor = await find(db, p, wid)
            check(
                anchor["fixture"]["category"] == TITLE,
                "No reviewed check for this category.",
                409,
            )
            return await draft_guide(db, p, cases)
        case "POST", ["skills", name, version, action] if action in (
            "publish",
            "retire",
        ):
            check(not body, "No options allowed.")
            return await manage_guide(db, p, cases, name, version, action)
    check(False, "Route not found.", 404)
