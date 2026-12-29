# SPDX-License-Identifier: Apache-2.0
"""Independent synthetic target. A receipt IS the synthetic effect and has one immutable owner."""

import time
from relay.contracts import check
from .barrier import paired

FIELDS = (
    "team",
    "work_id",
    "event_id",
    "ticket",
    "body",
    "actor",
    "manifest",
    "at",
    "command_digest",
)


def bound(row, cmd, w):
    return (
        row["team"],
        row["work_id"],
        row["event_id"],
        row["ticket"],
        row["body"],
        row["actor"],
        row["manifest"],
        row["command_digest"],
    ) == (
        cmd["team"],
        cmd["id"],
        cmd["event_id"],
        w["ticket"],
        w["result"]["note"],
        cmd["actor"],
        cmd["manifest"],
        cmd["digest"],
    )


async def existing(app, cmd):
    async with paired(app, cmd["team"]) as target:
        return await target.fetchrow(
            "SELECT * FROM receipts WHERE team=$1 AND work_id=$2", cmd["team"], cmd["id"]
        )


async def deliver(app, cmd, w):
    # Caller holds app work and membership locks. Conflict never replaces the earlier effect.
    item = (
        cmd["team"],
        cmd["id"],
        cmd["event_id"],
        w["ticket"],
        w["result"]["note"],
        cmd["actor"],
        cmd["manifest"],
        time.time(),
        cmd["digest"],
    )
    async with paired(app, cmd["team"]) as target:
        saved = await target.fetchrow(
            """INSERT INTO receipts VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9)
            ON CONFLICT DO NOTHING RETURNING *""",
            *item,
        )
        if not saved:
            saved = await target.fetchrow(
                "SELECT * FROM receipts WHERE team=$1 AND work_id=$2", cmd["team"], cmd["id"]
            )
        check(saved and bound(saved, cmd, w), "Conflicting receipt. Stop and reconcile.", 503)
    return saved


async def mirror(app, saved):
    await app.execute(
        "INSERT INTO mock_notes VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9)", *(saved[k] for k in FIELDS)
    )
