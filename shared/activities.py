# SPDX-License-Identifier: Apache-2.0
"""Only worker activities can evaluate a model, persist a projection or append a mock note."""

import asyncio
from . import receipts
from .experience import capture_review
import time
import uuid

from temporalio import activity

from relay import evidence, providers
from relay.contracts import EVIDENCE, check, fingerprint
from relay.policy import estimate, fixed_note
from .config import authorized, provider
from .scope import WorkRef
from .authority import scoped

GRANT = {
    "signal": "start",
    "request": "start",
    "retry": "start",
    "steer": "start",
    "approve": "write",
    "review": "review",
    "cancel": "start",
}


def manifest(w, result, records):
    return fingerprint(
        {
            "team": w["team"],
            "work_id": w["id"],
            "revision": w["rev"],
            "attempt": result["attempt_id"],
            "ticket": w["ticket"],
            "note": result["note"],
            "decision": result["decision"],
            "refs": result["refs"],
            "requester": w["requester"],
            "evidence": {k: fingerprint(v) for k, v in records.items()},
        }
    )


class Activities:
    def __init__(self, pool, client=None):
        self.client = client
        self.pool = pool

    @activity.defn(name="admitted")
    async def admitted(self, cmd: dict) -> bool:
        if cmd.get("action") not in GRANT:
            return False
        async with scoped(self.pool, cmd["team"]) as db:
            await db.execute(
                """UPDATE requests SET delivered_at=clock_timestamp()
                WHERE team=$1 AND event_id=$2 AND digest=$3 AND payload=$4
                  AND delivered_at IS NULL""",
                cmd["team"],
                cmd["event_id"],
                cmd["digest"],
                cmd,
            )
            return await authorized(db, cmd, GRANT[cmd["action"]])

    @activity.defn(name="inspect_work")
    async def inspect_work(self, payload: dict) -> dict:
        w, cmd = payload["work"], payload["cmd"]
        started = time.monotonic()
        check(
            WorkRef(w["team"], w["id"]).matches(cmd), "Invalid inspection scope.", 403
        )
        engine = w["engine"]
        check(engine == provider(), "Worker profile mismatch.", 503)
        if not await self.admitted(cmd):
            return {}
        attempt_id = "TRY-" + uuid.uuid4().hex[:16]
        raw = evidence.snapshot(w["fixture"], w["ticket"], w["rev"])
        extra = {}
        if engine == "routed":
            from .inference import run_investigator

            outcome = await run_investigator(self.pool, cmd, w, raw, attempt_id)
            if isinstance(outcome, dict):
                return outcome
            records, advice, extra = outcome
            via = "mcp"
        elif engine == "dsh":
            from relay import session

            check(
                evidence.mode() == "mcp",
                "The DSH worker needs pinned MCP dependencies.",
            )
            loop = asyncio.get_running_loop()

            def authorize():
                future = asyncio.run_coroutine_threadsafe(self.admitted(cmd), loop)
                check(future.result(timeout=3), "Read access revoked.", 403)
                return raw

            context = dict(w, attempt_id=attempt_id, due=time.time() + 32)
            records, advice, extra = await asyncio.to_thread(
                session.execute, context, authorize
            )
            via = "mcp"
        else:
            records = raw
            advice = await asyncio.to_thread(
                providers.advise, engine, w["id"], w["goal"], records
            )
            via = "direct"
        check(fingerprint(records) == fingerprint(raw), "Evidence mismatch.")
        note = fixed_note(records) if advice["decision"] == "propose" else None
        result = dict(
            advice,
            via=via,
            provider=engine,
            note=note,
            attempt_id=attempt_id,
            elapsed_ms=round((time.monotonic() - started) * 1000, 2),
            **extra,
            **estimate(records, advice),
        )
        if note:
            result["manifest"] = manifest(w, result, records)
        return {
            "attempt": activity.info().attempt,
            "records": records,
            "result": result,
        }

    @activity.defn(name="project")
    async def project(self, payload: dict) -> bool:
        cmd, w, e = payload["cmd"], payload["work"], payload["event"]
        team, wid = w["team"], w["id"]
        async with scoped(self.pool, team) as db:
            if not WorkRef(team, wid).matches(cmd) or cmd.get("digest") != fingerprint(
                {k: v for k, v in cmd.items() if k != "digest"}
            ):
                return False
            if not await db.fetchval(
                "SELECT 1 FROM requests WHERE team=$1 AND event_id=$2 AND work_id=$3 AND digest=$4",
                team,
                cmd["event_id"],
                wid,
                cmd["digest"],
            ):
                return False
            # Recover a committed projection even if membership has since changed.
            prior = await db.fetchval(
                "SELECT entries FROM journal WHERE team=$1 AND work_id=$2 AND version=$3",
                team,
                wid,
                w["version"],
            )
            if prior is not None:
                check(prior == e, "Projection version conflict.", 409)
                return True
            if e["kind"] == "approved":
                check(
                    await db.fetchval(
                        "SELECT 1 FROM mock_notes WHERE team=$1 AND work_id=$2 AND command_digest=$3",
                        team,
                        wid,
                        cmd["digest"],
                    ),
                    "Missing committed receipt.",
                    409,
                )
            elif e["kind"] != "failed" and not await authorized(
                db, cmd, GRANT[cmd["action"]], lock=True
            ):
                return False
            stored = await db.fetchval(
                """INSERT INTO work_view VALUES($1,$2,$3,$4)
                ON CONFLICT(team,id) DO UPDATE SET version=EXCLUDED.version,body=EXCLUDED.body
                WHERE work_view.version=EXCLUDED.version-1 RETURNING version""",
                team,
                wid,
                w["version"],
                w,
            )
            if stored is None:
                # Activity response lost after commit. Never rewind the view.
                existing = await db.fetchval(
                    "SELECT entries FROM journal WHERE team=$1 AND work_id=$2 AND version=$3",
                    team,
                    wid,
                    w["version"],
                )
                check(existing == e, "Projection version conflict.", 409)
                return True
            await db.execute(
                "INSERT INTO journal(team,work_id,version,entries) VALUES($1,$2,$3,$4)",
                team,
                wid,
                w["version"],
                e,
            )
            for kind, record in (payload["records"] or {}).items():
                await db.execute(
                    "INSERT INTO snapshots VALUES($1,$2,$3,$4,$5,$6,$7)",
                    team,
                    wid,
                    w["rev"],
                    kind,
                    record,
                    fingerprint(record),
                    w["updated"],
                )
            if e["kind"] == "review":
                await capture_review(db, w, e)
            wake = False
            if payload["outcome"]:
                changed = await db.fetchrow(
                    """UPDATE requests SET response=$3,payload=NULL,finished_at=clock_timestamp(),lease_until=NULL
                    WHERE team=$1 AND event_id=$2 AND digest=$4 AND failure IS NULL
                    RETURNING EXISTS(SELECT 1 FROM goal_watch WHERE team=$1 AND work_id=$5) AS watching""",
                    team,
                    cmd["event_id"],
                    payload["outcome"],
                    cmd["digest"],
                    wid,
                )
                check(changed, "Admitted request not found.")
                wake = changed["watching"] and e["kind"] == "evidence"
        if wake and self.client is not None:
            from .goals import notify_goal

            await notify_goal(self.client, WorkRef(team, wid))
        return True

    @activity.defn(name="record_note")
    async def record_note(self, payload: dict) -> dict:
        result = await self.commit_note(payload["cmd"], payload["work"])
        return dict(result, activity_attempt=activity.info().attempt)

    async def commit_note(self, cmd, w):
        """Lock authority through the separate target commit. Reconcile a lost reply by exact binding."""
        team, wid = w["team"], w["id"]
        denied = {"ok": False}
        if (
            not WorkRef(team, wid).matches(cmd)
            or cmd.get("action") != "approve"
            or cmd.get("digest")
            != fingerprint({k: v for k, v in cmd.items() if k != "digest"})
            or (cmd["rev"], cmd["version"]) != (w["rev"], w["version"])
        ):
            return denied
        async with scoped(self.pool, team) as db:
            current = await db.fetchval(
                "SELECT body FROM work_view WHERE team=$1 AND id=$2 FOR UPDATE",
                team,
                wid,
            )
            prior = await db.fetchrow(
                "SELECT * FROM mock_notes WHERE team=$1 AND work_id=$2", team, wid
            )
            recorded = await receipts.existing(db, cmd)
            check(
                not prior or prior == recorded,
                "Target receipt missing or inconsistent.",
                503,
            )
            if recorded:
                if not prior:
                    prior = recorded
                    if not receipts.bound(recorded, cmd, w) or current != w:
                        return denied
                    await receipts.mirror(db, recorded)
                if (
                    prior["command_digest"],
                    prior["event_id"],
                    prior["actor"],
                    prior["manifest"],
                    prior["body"],
                    prior["ticket"],
                ) != (
                    cmd["digest"],
                    cmd["event_id"],
                    cmd["actor"],
                    cmd["manifest"],
                    w["result"]["note"],
                    w["ticket"],
                ):
                    return denied
                return {"ok": True, "reconciled": True, "key": wid}
            if (
                team != "atlas"
                or current != w
                or w["status"] != "approval"
                or cmd["action"] != "approve"
                or cmd["actor"] == w["requester"]
                or cmd["id"] != wid
                or cmd["team"] != team
                or (cmd["rev"], cmd["version"]) != (w["rev"], w["version"])
                or not await authorized(db, cmd, "write", lock=True)
            ):
                return denied
            rows = await db.fetch(
                "SELECT * FROM snapshots WHERE team=$1 AND work_id=$2 AND rev=$3 FOR SHARE",
                team,
                wid,
                w["rev"],
            )
            records = {r["kind"]: r["body"] for r in rows}
            advice = w["result"]
            expected = evidence.snapshot(w["fixture"], w["ticket"], w["rev"])
            if (
                records != expected
                or any(fingerprint(r["body"]) != r["digest"] for r in rows)
                or advice["decision"] != "propose"
                or set(advice["refs"]) != set(EVIDENCE)
                or advice["manifest"] != cmd["manifest"]
                or manifest(w, advice, records) != cmd["manifest"]
                or fixed_note(records) != advice["note"]
            ):
                return denied
            saved = await receipts.deliver(db, cmd, w)
            await receipts.mirror(db, saved)
        return {"ok": True, "reconciled": False, "key": wid}
