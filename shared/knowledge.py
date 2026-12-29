# SPDX-License-Identifier: Apache-2.0
"""Ephemeral references only. Every call runs inside the caller's scoped PostgreSQL transaction."""

import time

from relay.contracts import Principal, fingerprint
from relay.evidence import snapshot
from relay.policy import fixed_note, assess
from .activities import manifest
from .provenance import (
    Exact,
    Locator,
    Hit,
    NAME,
    TITLE,
    RETENTION,
    exact_hit,
    admissible,
    bundle,
    margin,
)
from .scope import WorkRef
from .experience import review_stamp


async def active(db, team, actor, role, grant):
    if (
        not actor
        or role not in ("lead", "operator")
        or grant not in Principal(team, actor, role).grants
    ):
        return False
    return await db.fetchval(
        "SELECT active FROM members WHERE team=$1 AND actor=$2 AND role=$3 FOR SHARE",
        team,
        actor,
        role,
    )


async def verified(db, team, wid, cases, *, prior):
    # Rebuild the proof from locked current rows. No copied prompt, comment, or arbitrary step.
    w = await db.fetchval(
        "SELECT body FROM work_view WHERE team=$1 AND id=$2 FOR SHARE", team, wid
    )
    if not w or not WorkRef(team, wid).matches(w):
        return None
    f = w["fixture"]
    case = cases.get(f["key"])
    if (
        not case
        or f["category"] != TITLE
        or f["unit"] != "%"
        or f != {k: v for k, v in case.items() if k not in ("expected", "required")}
        or w["status"] != ("closed" if prior else "approval")
    ):
        return None
    rev = w["rev"]
    r = w["result"]
    records = snapshot(f, w["ticket"], rev)
    if (
        not r
        or assess(records)["decision"] != "propose"
        or r["decision"] != "propose"
        or r["note"] != fixed_note(records)
        or r.get("manifest") != manifest(w, r, records)
    ):
        return None
    snaps = await db.fetch(
        """SELECT kind,body,digest,captured FROM snapshots
         WHERE team=$1 AND work_id=$2 AND rev=$3 FOR SHARE""",
        team,
        wid,
        rev,
    )
    if len(snaps) != 3 or any(
        records.get(x["kind"]) != x["body"] or fingerprint(x["body"]) != x["digest"]
        for x in snaps
    ):
        return None
    at = min(x["captured"] for x in snaps)
    info = dict(
        id=wid,
        rev=rev,
        version=w["version"],
        evidence=fingerprint(records),
        captured=at,
    )
    if not prior:
        return info, records
    review = w["review"]
    if not review or review["verdict"] != "accept" or not w["written"]:
        return None
    # Bound planning complexity. Lock the one sealed work revision before
    # joining its principals. Keep source and member row locks in this statement.
    joined = await db.fetchrow(
        """SELECT v.*, a.role AS reviewer_role, b.role AS requester_role
             FROM (
              SELECT j.entries AS event, e.source AS source_hash, e.digest AS seal,
                     e.role AS signed_role,
                     (SELECT o.entries FROM journal o WHERE o.team=$1 AND o.work_id=$2
                      AND o.entries->>'kind' IN ('request','signal','retry')
                      AND o.entries->>'rev'=$4 ORDER BY o.version DESC LIMIT 1 FOR SHARE) AS origin,
                     (SELECT to_jsonb(n) FROM mock_notes n WHERE n.team=$1
                      AND n.work_id=$2 FOR SHARE) AS note
              FROM journal j JOIN requests r
                ON r.team=j.team AND r.work_id=j.work_id
               AND r.event_id=j.entries->'data'->>'event_id'
              JOIN memory_events e
                ON e.team=j.team AND e.kind='episode' AND e.asset=j.work_id
               AND e.topic=$5 AND e.revision=j.version AND e.actor=j.entries->>'actor'
               AND e.outcome='accept' AND e.policy='reviewed-episode/1'
               AND e.tool_schema='review-proof/1'
               AND e.observed=(j.entries->>'at')::float8
               AND e.expires>extract(epoch FROM clock_timestamp())
              WHERE j.team=$1 AND j.work_id=$2 AND j.version=$3 AND r.actor=j.entries->>'actor'
                AND r.response->>'status'='closed' AND r.response->>'version'=$3::bigint::text
              LIMIT 1 FOR SHARE OF j,r,e
             ) v
             JOIN members a ON a.team=$1 AND a.actor=v.event->>'actor'
               AND a.active AND a.role=v.signed_role
             JOIN members b ON b.team=$1 AND b.actor=v.origin->>'actor' AND b.active
             JOIN members c ON c.team=$1 AND c.actor=v.note->>'actor' AND c.active AND c.role='lead'
             FOR SHARE OF a,b,c""",
        team,
        wid,
        w["version"],
        str(rev),
        f["service"],
    )
    if not joined:
        return None
    event = joined["event"]
    origin = joined["origin"]
    note = joined["note"]
    if (
        joined["seal"] != review_stamp(w, event)
        or joined["source_hash"] != fingerprint(event["data"]["event_id"])
        or event["rev"] != rev
        or event["kind"] != "review"
        or event["actor"] != review["actor"]
        or event["data"]["review"] != review
        or origin["actor"] != w["requester"]
        or note["manifest"] != r["manifest"]
        or note["ticket"] != w["ticket"]
        or note["body"] != r["note"]
        or note["actor"] == w["requester"]
    ):
        return None
    reviewer = review["actor"]
    role = event["data"]["role"]
    requester_role = origin["data"]["role"]
    if (
        role != joined["reviewer_role"]
        or requester_role != joined["requester_role"]
        or "write" not in Principal(team, note["actor"], "lead").grants
        or "review" not in Principal(team, reviewer, role).grants
        or "start" not in Principal(team, w["requester"], requester_role).grants
    ):
        return None
    return dict(
        info,
        team=team,
        actor=reviewer,
        role=role,
        requester=w["requester"],
        requester_role=requester_role,
        verified_at=event["at"],
        verification="accepted",
        review_digest=fingerprint(event),
        receipt_digest=fingerprint(dict(note)),
    )


async def latest(db, team, *, edit=False):
    return await db.fetchrow(
        """SELECT * FROM skill_catalog WHERE team=$1 AND name=$2
        ORDER BY version DESC LIMIT 1 """
        + ("FOR UPDATE" if edit else "FOR SHARE"),
        team,
        NAME,
    )


async def checked(db, p, row, cases, *, draft=False):
    if not row or row["stage"] != ("draft" if draft else "approved"):
        return None
    b = row["bundle"]
    ids = b.get("ids", [])
    if (
        type(ids) is not list
        or len(ids) != 2
        or not all(type(w) is str for w in ids)
        or not await active(db, p.team, row["author"], b.get("author_role"), "propose")
        or (
            not draft
            and not await active(db, p.team, row["publisher"], "lead", "publish")
        )
    ):
        return None
    sources = [await verified(db, p.team, w, cases, prior=True) for w in ids]
    if not all(sources):
        return None
    expected = bundle(sources, row["author"], b["author_role"])
    if not admissible(row, p.team, time.time(), expected, draft=draft):
        return None
    return dict(
        team=p.team,
        name=NAME,
        version=row["version"],
        author=row["author"],
        stage=row["stage"],
        publisher=row["publisher"],
        bundle=expected,
        manifest=row["manifest"],
        created=row["created"],
        expires=row["expires"],
    )


async def catalog(db, p, cases):
    row = await latest(db, p.team)
    card = await checked(db, p, row, cases, draft=bool(row and row["stage"] == "draft"))
    return [card] if card else []


async def reuse(db, p: Principal, w, cases, index: Locator = Exact()):
    p.require("read")
    empty = {"matches": []}
    if w["status"] != "approval" or w["fixture"]["category"] != TITLE:
        return empty
    # A provider sees only keys. It cannot issue SQL, grant consent, or supply a guide body.
    candidate = await db.fetchrow(
        """SELECT team,name,version,manifest FROM skill_catalog
           WHERE team=$1 AND name=$2 AND stage='approved' ORDER BY version DESC LIMIT 1""",
        p.team,
        NAME,
    )
    if not candidate:
        return empty
    hit = index.locate(p.team, NAME, (Hit(*candidate.values()),))
    row = await latest(db, p.team)
    if not row or not exact_hit(
        hit, Hit(row["team"], row["name"], row["version"], row["manifest"]), p.team
    ):
        return empty
    current = await verified(db, p.team, w["id"], cases, prior=False)
    if not current:
        return empty
    card = await checked(db, p, row, cases)
    context, records = current
    if not card or context["version"] != w["version"]:
        return empty
    now = time.time()
    answer = margin(records, context["captured"], now)
    if not answer or now >= card["expires"]:
        return empty
    return dict(matches=[dict(guide=card, current=context, result=answer)])
