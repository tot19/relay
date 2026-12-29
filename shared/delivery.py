# SPDX-License-Identifier: Apache-2.0
"""PostgreSQL transport outbox for immutable Temporal commands, no workflow execution."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
import json
import os

from relay.contracts import Problem, Principal, TEAMS, check, fingerprint, identifier
from .authority import scoped
from relay.pacing import delay, timing
from .scope import WorkRef

LEASE = 8
PENDING = "Outcome pending or unknown. Check the delivery receipt and retry with the same event ID."


@dataclass(frozen=True, slots=True)
class Ticket:
    ref: WorkRef
    event: str
    epoch: int
    digest: str
    command: dict
    age_ms: int

    @classmethod
    def load(cls, row):
        cmd = row["payload"]
        ref = WorkRef(row["team"], row["work_id"])
        check(
            ref.matches(cmd)
            and cmd["actor"] == row["actor"]
            and row["event_id"] == cmd["event_id"]
            and row["digest"]
            == cmd["digest"]
            == fingerprint({k: v for k, v in cmd.items() if k != "digest"}),
            "Admission integrity mismatch.",
            503,
        )
        return cls(ref, row["event_id"], row["attempts"], row["digest"], cmd, timing(row)["age_ms"])


def summary(row):
    state = (
        "completed"
        if row["response"]
        else "rejected"
        if row["failure"]
        else "delivered"
        if row["delivered_at"]
        else "accepted"
    )
    return dict(
        **timing(row),
        id=row["work_id"],
        event_id=row["event_id"],
        attempts=row["attempts"],
        state=state,
        accepted_at=row["accepted_at"].isoformat(),
        delivered_at=row["delivered_at"].isoformat() if row["delivered_at"] else None,
        finished_at=row["finished_at"].isoformat() if row["finished_at"] else None,
        rejection_status=row["failure"]["status"] if row["failure"] else None,
    )


async def lookup(db, member: Principal, event):
    row = await db.fetchrow(
        """SELECT work_id,event_id,attempts,accepted_at,delivered_at,finished_at,response,failure,
                         due_at,lease_until,clock_timestamp() AS sampled_at
                             FROM requests WHERE team=$1 AND event_id=$2 AND actor=$3""",
        member.team,
        identifier(event),
        member.actor,
    )
    check(row, "No such delivery.", 404)
    return summary(row)


class RetryGate:
    """Coalesce engine health checks in one API event loop. Never block first attempts."""

    def __init__(self):
        self.after = 0.0
        self.checking = False
        self.failures = 0
        self.key = str(asyncio.get_running_loop().time())

    def suspect(self):
        self.failures = max(1, self.failures)

    async def allowed(self, ping):
        if not self.failures:
            return True
        clock = asyncio.get_running_loop().time
        if self.checking or clock() < self.after:
            return False
        self.checking = True
        try:
            async with asyncio.timeout(1):
                if await ping():
                    self.failures = 0
                    return True
        except Exception:
            pass
        finally:
            self.checking = False
        self.after = clock() + delay(self.key, min(2, self.failures))
        self.failures += 1
        return False


async def claim(pool, team, closing, *, retry=True):
    # The database clock is authoritative. Commit ownership before doing any network I/O.
    async with scoped(pool, team) as db:
        row = await db.fetchrow(
            """WITH due AS (
            SELECT team,event_id FROM requests
             WHERE team=$1 AND payload IS NOT NULL
               AND ((payload->>'action') IN ('approve','cancel','review'))=$2
               AND ($4::boolean OR attempts=0)
               AND due_at<=clock_timestamp()
               AND (lease_until IS NULL OR lease_until<=clock_timestamp())
             ORDER BY greatest(due_at,lease_until),accepted_at,event_id
             LIMIT 1 FOR UPDATE SKIP LOCKED)
            UPDATE requests r SET attempts=r.attempts+1,
                lease_until=clock_timestamp()+make_interval(secs=>$3)
            FROM due WHERE r.team=due.team AND r.event_id=due.event_id
            RETURNING r.*,clock_timestamp() AS sampled_at""",
            team,
            closing,
            float(LEASE),
            retry,
        )
    return Ticket.load(row) if row else None


async def settle(pool, ticket: Ticket, failure):
    """Only the live epoch can release/reject. Worker success is an independent transactional receipt."""
    async with scoped(pool, ticket.ref.team) as db:
        return bool(
            await db.fetchval(
                """UPDATE requests SET
                lease_until=NULL,
                due_at=clock_timestamp()+make_interval(secs=>$6::double precision),
                failure=$5::jsonb,
                finished_at=CASE WHEN $5::jsonb IS NOT NULL THEN clock_timestamp() END,
                payload=CASE WHEN $5::jsonb IS NULL THEN payload END
            WHERE team=$1 AND event_id=$2 AND digest=$3 AND attempts=$4
              AND lease_until>clock_timestamp() AND payload IS NOT NULL
            RETURNING true""",
                ticket.ref.team,
                ticket.event,
                ticket.digest,
                ticket.epoch,
                failure,
                delay(ticket.digest, ticket.epoch),
            )
        )


def result(row):
    if row["failure"]:
        raise Problem(row["failure"]["error"], row["failure"]["status"])
    if row["response"]:
        return dict(row["response"], duplicate=True, intake="duplicate")


async def follow(pool, member, cmd):
    # A retry joins the existing admission. Never hold a pool connection while waiting.
    end = asyncio.get_running_loop().time() + 80
    while asyncio.get_running_loop().time() < end:
        async with scoped(pool, member.team, actor=member) as db:
            row = await db.fetchrow(
                """SELECT response,failure FROM requests
                   WHERE team=$1 AND actor=$2 AND event_id=$3 AND digest=$4""",
                member.team,
                member.actor,
                cmd["event_id"],
                cmd["digest"],
            )
        check(row, "Unknown receipt.", 404)
        value = result(row)
        if value:
            return value
        await asyncio.sleep(0.2)
    raise Problem(PENDING, 503)


async def uncertain(pool, ticket):
    # A closed projection has a durable terminal receipt for its winning event.
    async with scoped(pool, ticket.ref.team) as db:
        row = await db.fetchrow(
            """SELECT r.response,r.failure,w.body->>'status' AS status
          FROM requests r LEFT JOIN work_view w ON w.team=r.team AND w.id=r.work_id
          WHERE r.team=$1 AND r.event_id=$2 AND r.digest=$3""",
            ticket.ref.team,
            ticket.event,
            ticket.digest,
        )
    prior = result(row)
    if prior:
        return prior
    closed = row["status"] in ("closed", "cancelled")
    failure = dict(error="Investigation is closed.", status=409) if closed else None
    if await settle(pool, ticket, failure) and closed:
        raise Problem("Investigation is closed.", 409)
    raise Problem(PENDING, 503)


async def pump(pool, client, team, closing, gate: RetryGate):
    from .commands import transmit

    while True:
        ticket = None
        try:
            retry = await gate.allowed(client.service_client.check_health)
            ticket = await claim(pool, team, closing, retry=retry)
            if ticket is None:
                await asyncio.sleep(0.5)
                continue
            await transmit(pool, client, ticket, background=True)
            outcome = "completed"
        except Problem as exc:
            outcome = "pending" if exc.status == 503 else "rejected"
            if outcome == "pending":
                gate.suspect()
        except Exception:
            # The bounded lease recovers a connection failure, including an ambiguous SQL result.
            outcome = "retry"
        if os.getenv("RELAY_TRACE_LOG") == "1":
            print(
                json.dumps(
                    dict(
                        operation="reconcile",
                        outcome=outcome,
                        team=team,
                        work_id=ticket.ref.work if ticket else None,
                        command=ticket.digest[:16] if ticket else None,
                        epoch=ticket.epoch if ticket else None,
                        age_ms=ticket.age_ms if ticket else None,
                    )
                ),
                flush=True,
            )
        if outcome in ("pending", "retry"):
            await asyncio.sleep(0.5)


@asynccontextmanager
async def reconcilers(pool, client):
    # Per-team and closing lanes. No unbounded task creation or shared service bearer.
    gate = RetryGate()
    async with asyncio.TaskGroup() as group:
        pumps = [
            group.create_task(pump(pool, client, team, close, gate))
            for team in TEAMS
            for close in (False, False, True)
        ]
        try:
            yield
        finally:
            for t in pumps:
                t.cancel()
