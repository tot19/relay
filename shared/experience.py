# SPDX-License-Identifier: Apache-2.0
"""Typed operational observations. Only trusted lab ingestion can emit a diagnostic fact."""

from dataclasses import dataclass
import time
from relay.contracts import check, fingerprint, integer, identifier

TOPICS = ("pool", "queue", "cert", "disk", "cache", "replica", "dns")
SCHEMA = "review-proof/1"
POLICY = "reviewed-episode/1"


@dataclass(frozen=True, slots=True)
class Fact:
    asset: str
    topic: str
    revision: int
    code: int | None
    observed: int
    expires: int
    policy: int
    schema: int
    source: str

    def validate(self):
        check(
            type(self.asset) is str
            and self.asset.startswith("ci-")
            and len(self.asset) <= 32,
            "Invalid asset.",
        )
        identifier(self.asset)
        integer(self.revision)
        check(self.topic in TOPICS and type(self.source) is str, "Invalid diagnostic.")
        identifier(self.source)
        check(
            self.source.startswith(("obs-", "test-"))
            and self.source[5 if self.source.startswith("test-") else 4 :].isdigit(),
            "Invalid source.",
        )
        integer(self.observed, 1, 4102444800)
        integer(self.expires, self.observed + 1, self.observed + 86400)
        integer(self.policy, 1, 999)
        integer(self.schema, 1, 999)
        if self.code is not None:
            integer(self.code, 0, 3)

    def digest(self, p):
        return fingerprint(
            [
                p.team,
                p.actor,
                p.role,
                self.asset,
                self.topic,
                self.revision,
                self.code,
                self.observed,
                self.expires,
                self.policy,
                self.schema,
                self.source,
            ]
        )


def eligible(item, now, policy, schema):
    # Never fall through to an older value if the newest is no longer usable.
    return (
        item.code is not None
        and item.policy == policy
        and item.schema == schema
        and item.observed <= now < item.expires
    )


def review_stamp(w, event):
    return fingerprint(
        [
            w["team"],
            w["id"],
            w["rev"],
            w["version"],
            w["fixture"]["service"],
            w["result"].get("manifest") if w["result"] else None,
            fingerprint(event),
            SCHEMA,
            POLICY,
        ]
    )


async def capture_review(db, w, event):
    """Same transactional projection as review. No comment, user goal or ticket body is copied."""
    await db.execute(
        """INSERT INTO memory_events
       (team,kind,asset,topic,revision,source,actor,role,observed,expires,policy,tool_schema,outcome,digest)
       VALUES($1,'episode',$2,$3,$4,$5,$6,$7,$8::float8,$8::float8+86400,$9,$10,$11,$12)""",
        w["team"],
        w["id"],
        w["fixture"]["service"],
        w["version"],
        fingerprint(event["data"]["event_id"]),
        event["actor"],
        event["data"]["role"],
        event["at"],
        POLICY,
        SCHEMA,
        w["review"]["verdict"],
        review_stamp(w, event),
    )


async def lock_asset(db, p, asset, *, read=False):
    # Same scope lock for reads and imports. Hold through consumption in the caller's transaction.
    check(
        await db.fetchval(
            """SELECT actor FROM members WHERE team=$1 AND actor=$2 AND role=$3
        AND active AND team=current_setting('relay.team',true)
        AND actor=current_setting('relay.reader',true) FOR SHARE""",
            p.team,
            p.actor,
            p.role,
        ),
        "Invalid memory scope.",
        403,
    )
    await db.execute(
        "SELECT pg_advisory_xact_lock_shared(hashtext($1),hashtext($2))"
        if read
        else "SELECT pg_advisory_xact_lock(hashtext($1),hashtext($2))",
        p.team,
        asset,
    )


async def remember(db, p, f: Fact):
    """Internal verified observation port. No route accepts user or model supplied fact bytes."""
    p.require("publish")
    check(type(f) is Fact, "Invalid fact.")
    f.validate()
    await lock_asset(db, p, f.asset)
    stamp = f.digest(p)
    wrote = await db.fetchval(
        """INSERT INTO memory_events
       (team,kind,asset,topic,revision,source,actor,role,observed,expires,policy,tool_schema,outcome,code,digest)
       VALUES($1,'fact',$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)
       ON CONFLICT DO NOTHING RETURNING true""",
        p.team,
        f.asset,
        f.topic,
        f.revision,
        f.source,
        p.actor,
        p.role,
        f.observed,
        f.expires,
        str(f.policy),
        str(f.schema),
        "withdrawn" if f.code is None else "verified",
        f.code,
        stamp,
    )
    if not wrote:
        same = await db.fetchval(
            """SELECT digest FROM memory_events
          WHERE team=$1 AND kind='fact' AND asset=$2 AND topic=$3 AND revision=$4 FOR SHARE""",
            p.team,
            f.asset,
            f.topic,
            f.revision,
        )
        check(same == stamp, "Conflicting observation.", 409)
    return bool(wrote)


async def recall(db, p, asset, topic, policy, schema, mode="temporal"):
    """Consume inside a fresh scoped transaction. An index entry has no independent authority."""
    p.require("read")
    identifier(asset)
    integer(policy, 1, 999)
    integer(schema, 1, 999)
    check(
        topic in TOPICS and mode in ("temporal", "keyword", "recent", "full"),
        "Invalid read.",
    )
    await lock_asset(db, p, asset, read=True)
    # Rank only current heads. A revoked head must not reveal an older source.
    rows = await db.fetch(
        """SELECT h.*,m.role AS live_role,m.active FROM (
        SELECT DISTINCT ON (topic) * FROM memory_events
        WHERE team=$1 AND kind='fact' AND asset=$2 AND ($3::text IS NULL OR topic=$3)
        ORDER BY topic,revision DESC
      ) h JOIN members m ON h.team=m.team AND h.actor=m.actor
      ORDER BY h.recorded DESC,h.topic FOR SHARE OF m""",
        p.team,
        asset,
        topic if mode == "temporal" else None,
    )
    now = time.time()
    result = []
    for x in rows:
        if not x["active"] or x["live_role"] != x["role"] or x["role"] != "lead":
            continue
        item = Fact(
            x["asset"],
            x["topic"],
            x["revision"],
            x["code"],
            int(x["observed"]),
            int(x["expires"]),
            int(x["policy"]),
            int(x["tool_schema"]),
            x["source"],
        )
        item.validate()
        from relay.contracts import Principal

        author = Principal(p.team, x["actor"], x["role"])
        if (
            x["team"] != p.team
            or x["asset"] != asset
            or item.digest(author) != x["digest"]
            or x["outcome"] != "verified"
            or not eligible(item, now, policy, schema)
        ):
            continue
        if mode != "keyword" or topic in item.topic.split("-"):
            result.append(item)
    return result[:3] if mode == "recent" else result
