# SPDX-License-Identifier: Apache-2.0
"""Atomic in-app publication. Nothing is sent, approved or persisted outside the locked watch."""

import time
from relay.contracts import Principal, EVIDENCE, fingerprint
from relay.policy import fixed_note
from .activities import manifest
from .authority import scoped
from .decision_rules import Facts, decide, transition, issue_id
from .goal_store import read_goal, save_goal, live, active_role, source
from .goal_rules import evaluate, reference
from .scope import WorkRef


async def evidence_state(db, ref, g, item):
    # An unresolved command includes the window between target commit and application projection.
    await db.execute(
        "SELECT pg_advisory_xact_lock_shared(hashtextextended($1,0))", ref.workflow_id
    )
    w = await db.fetchval(
        "SELECT body FROM work_view WHERE team=$1 AND id=$2 FOR SHARE",
        ref.team,
        ref.work,
    )
    if not w or not ref.matches(w):
        return "unavailable"
    if await db.fetchval(
        "SELECT 1 FROM requests WHERE team=$1 AND work_id=$2 AND payload IS NOT NULL LIMIT 1",
        ref.team,
        ref.work,
    ):
        return "pending_update"
    item["checked_revision"] = w["rev"]
    if w["written"] or w["status"] in ("closed", "cancelled"):
        return "resolved"
    src, raw = await source(db, ref)
    if not src:
        return "unavailable"
    current = g["findings"][-1]
    verdict, _ = evaluate(raw, src["captured"], time.time(), g["threshold"])
    if verdict == "hold":
        return "stale"
    if src["rev"] > current["source"]["rev"]:
        return "cleared" if verdict == "clear" else "superseded"
    if src != current["source"] or current["key"] != reference(g) or verdict != "hit":
        return "unavailable"
    if w["status"] != "approval" or item["lead"] in (w["requester"], g["owner"]):
        return "decision_changed"
    if w["version"] < item["work_version"]:
        return "unavailable"
    if w["version"] != item["work_version"]:
        total, ignored = await db.fetchrow(
            """SELECT count(*), count(*) FILTER (WHERE entries->>'kind'='ignored')
               FROM journal WHERE team=$1 AND work_id=$2 AND version>$3 AND version<=$4""",
            ref.team,
            ref.work,
            item["work_version"],
            w["version"],
        )
        if total != w["version"] - item["work_version"]:
            return "unavailable"
        if total != ignored:
            return "decision_changed"
    r = w.get("result")
    if (
        not isinstance(r, dict)
        or r.get("decision") != "propose"
        or not r.get("attempt_id")
        or not isinstance(r.get("refs"), list)
        or sorted(map(str, r["refs"])) != sorted(EVIDENCE)
        or r.get("note") != fixed_note(raw)
        or r.get("manifest") != manifest(w, r, raw)
    ):
        return "unavailable"
    if item["proposal"] != r["manifest"] or item["intent"] != fingerprint(w["goal"]):
        return "decision_changed"
    return "eligible"


async def decision(db, ref, g, item):
    owner = item["lead"]
    assigned = owner == g["decision_owner"]
    allowed = bool(
        owner
        and "write" in Principal(ref.team, owner, "lead").grants
        and await active_role(db, ref.team, owner, "lead")
    )
    if not g.get("findings"):
        return "deferred", "proof_unavailable"
    current = g["findings"][-1]
    expected = issue_id(
        ref.team,
        ref.watch_id,
        g["run"],
        current["key"],
        owner,
        item["work_version"],
        item["proposal"],
    )
    intact = (
        ref.matches(g)
        and ref.watch_id == g["goal_id"]
        and expected == item["notice_id"]
        and current["generation"] == item["opening"]
        and current["version"] == item["goal_version"]
        and current["threshold"] == g["threshold"]
    )
    consent = g["version"] == item["goal_version"] and await live(db, g)
    state = (
        await evidence_state(db, ref, g, item)
        if assigned and allowed and consent and intact
        else "unavailable"
    )
    if state == "eligible":
        consent = await live(db, g)
    return decide(Facts(state, assigned, allowed, consent, intact))


async def dispatch_notice(pool, ref, tick):
    # A retry of the enqueue wake cannot dispatch its own result.
    async with scoped(pool, ref.team) as db:
        g = await read_goal(db, ref, True)
        if not g or not g.get("attention") or g["run"] != tick["run"]:
            return
        item = g["attention"][-1]
        if item["phase"] in ("routine", "suppressed") or tick["cycle"] <= item["cycle"]:
            return
        status = await decision(db, ref, g, item)
        if transition(item, status, time.time()):
            await save_goal(db, g)


async def inbox(db, p: Principal):
    # Each team can have at most eight active watches. Never paginate by a foreign count.
    p.require("write")
    rows = await db.fetch(
        """SELECT body FROM goal_watch WHERE team=$1
       AND body->>'decision_owner'=$2 AND body->>'state'='active'
       AND (body->>'until')::float8>$3 ORDER BY work_id LIMIT 8 FOR SHARE""",
        p.team,
        p.actor,
        time.time(),
    )
    notices = []
    for row in rows:
        g = row["body"]
        if not g.get("attention"):
            continue
        item = g["attention"][-1]
        if (
            item["phase"] != "issued"
            or item["lead"] != p.actor
            or not item["issued_at"]
        ):
            continue
        ref = WorkRef(p.team, g["id"])
        status, _ = await decision(db, ref, g, item)
        if status == "issued":
            f = g["findings"][-1]
            notices.append(
                dict(
                    notice_id=item["notice_id"],
                    work_id=g["id"],
                    goal_id=g["goal_id"],
                    run=g["run"],
                    owner=p.actor,
                    opening=item["opening"],
                    issued_at=item["issued_at"],
                    revision=f["source"]["rev"],
                    evidence_digest=f["source"]["digest"],
                    decision="review_mock_note",
                    work_version=item["work_version"],
                )
            )
    return {"notices": notices}
