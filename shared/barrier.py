# SPDX-License-Identifier: Apache-2.0
"""Shared fail-closed maintenance barrier and target pairing. Only the operator changes the gate."""

from contextlib import asynccontextmanager
from relay.contracts import check

REVISION = 12
BUILD = "relay-1.2.0-eval"
CONTROL = """
CREATE TABLE relay_control (
 singleton boolean PRIMARY KEY CHECK(singleton),
 site text NOT NULL, epoch text NOT NULL, revision integer NOT NULL,
 serving boolean NOT NULL, database_id oid NOT NULL, generation bigint NOT NULL DEFAULT 0
);
"""
TARGET = """
CREATE TABLE receipts (
 team text CHECK(team='atlas'), work_id text, event_id text NOT NULL, ticket text NOT NULL,
 body text NOT NULL, actor text NOT NULL, manifest text NOT NULL, at double precision NOT NULL,
 command_digest text NOT NULL, PRIMARY KEY(team,work_id), UNIQUE(team,event_id)
);
ALTER TABLE receipts ENABLE ROW LEVEL SECURITY;
ALTER TABLE receipts FORCE ROW LEVEL SECURITY;
CREATE POLICY receipt_scope ON receipts USING(team=current_setting('relay.team',true))
 WITH CHECK(team=current_setting('relay.team',true));
"""


# In the same transaction as the write. Pause waits for all holders of this shared lock.
async def guard(db, team):
    row = await db.fetchrow(
        """
        SELECT set_config('relay.team',$1,true),set_config('relay.epoch',epoch,true),site,epoch
        FROM relay_control WHERE serving AND revision=$2
        AND database_id=(SELECT oid FROM pg_database WHERE datname=current_database())
        FOR SHARE""",
        team,
        REVISION,
    )
    check(row, "Deployment paused, unbound or incompatible.", 503)
    return row["site"], row["epoch"]


async def ready(pool):
    async with pool.acquire() as db, db.transaction():
        return await guard(db, "")


@asynccontextmanager
async def target_db():
    # One short-lived connection per synthetic approval. Never use the application DB as fallback.
    from .config import connect_db

    pool = await connect_db(target=True)
    try:
        async with pool.acquire() as db, db.transaction():
            yield db
    finally:
        await pool.close()


@asynccontextmanager
async def paired(app, team):
    site, epoch = await app.fetchrow(
        "SELECT site,current_setting('relay.epoch') AS epoch FROM relay_control WHERE serving"
    )
    async with target_db() as target:
        check(await guard(target, team) == (site, epoch), "Unpaired target.", 503)
        yield target
