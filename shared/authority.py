# SPDX-License-Identifier: Apache-2.0
"""The application owns the tenant GUC. A trusted service process is required."""

import asyncio
from contextlib import asynccontextmanager
from relay.pacing import Pressure
from relay.contracts import Principal, TEAMS, check
from .scope import Team
from .barrier import guard


@asynccontextmanager
async def scoped(pool, team: Team, *, actor: Principal | None = None, snapshot=False):
    """Never leak a tenant setting into a later borrow of a pooled connection."""
    check(team in TEAMS, "Invalid tenant.", 403)
    async with (
        pool.acquire(timeout=8) as db,
        db.transaction(isolation="repeatable_read" if snapshot else "read_committed"),
    ):
        await guard(db, team)
        if actor is not None:
            check(
                team == actor.team
                and await db.fetchval(
                    """SELECT set_config('relay.reader',actor,true) FROM members WHERE actor=$1 AND team=$2 AND role=$3 AND active
                   FOR SHARE""",
                    actor.actor,
                    team,
                    actor.role,
                ),
                "Membership changed. Authenticate again.",
                403,
            )
        yield db


class Admission:
    """Per event-loop limits. No unbounded waiter list, with separate capacity for closing work."""

    def __init__(self):
        self.used = {}
        self.lanes = {(t, c): asyncio.Lock() for t in TEAMS for c in (True, False)}

    def turn(self, team: Team, action: str) -> asyncio.Lock:
        # Wait before borrowing a connection. Only the admission transaction runs in this lane.
        return self.lanes[team, action in {"review", "cancel", "approve"}]

    @asynccontextmanager
    async def slot(self, team: Team, action: str):
        closing = action in {"review", "cancel", "approve"}
        key = (team, closing)
        limit = 4 if closing else 12
        count = self.used.get(key, 0)
        if count >= limit:
            raise Pressure(0)
        self.used[key] = count + 1
        try:
            yield
        finally:
            self.used[key] -= 1
