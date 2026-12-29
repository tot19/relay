# SPDX-License-Identifier: Apache-2.0
"""Generated interleavings on real PostgreSQL, in a drained disposable fleet."""

import asyncio
from collections import Counter
import os

from hypothesis import seed, settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, rule, invariant, run_state_machine_as_test


def exercise(system, active=None):
    import sys
    from shared_smoke import ROOT

    sys.path.insert(0, str(ROOT))
    from relay.contracts import Principal, Problem, load_cases
    from shared.activities import Activities
    from shared.commands import normalize, submit
    from shared.authority import scoped
    from shared.config import connect_db
    from shared.delivery import claim, settle, lookup, Ticket

    os.environ.update(system.env)
    owner = Principal("atlas", "avi", "operator")
    event = "check-epoch"
    cmd = normalize(owner, "signal", None, {"case": "cart", "event_id": event}, load_cases())
    calls = Counter()
    with asyncio.Runner() as runner:
        run = runner.run
        pool = run(connect_db())

        async def execute(sql):
            async with scoped(pool, "atlas") as db:
                return await db.execute(sql, event)

        async def read():
            async with scoped(pool, "atlas", actor=owner) as db:
                return await lookup(db, owner, event)

        def expire():
            run(
                execute(
                    "UPDATE requests SET lease_until=clock_timestamp()-interval '1 second',due_at=clock_timestamp()-interval '1 second' WHERE event_id=$1"
                )
            )

        def issue():
            return run(submit(pool, None, cmd, deferred=True))

        def reset():
            run(execute("DELETE FROM requests WHERE event_id=$1"))

        def denied(call, status):
            try:
                call()
            except Problem as exc:
                assert exc.status == status
            else:
                raise AssertionError(f"Expected {status}")

        try:
            reset()
            denied(lambda: run(submit(pool, None, dict(cmd, goal="tampered"), deferred=True)), 409)
            denied(lambda: run(submit(pool, None, dict(cmd, id="foreign"), deferred=True)), 404)
            denied(lambda: run(read()), 404)
            assert issue()["state"] == "accepted"

            async def simultaneous():
                return await asyncio.gather(*(claim(pool, "atlas", False) for _ in range(6)))

            (first,) = [r for r in run(simultaneous()) if r]
            assert run(Activities(pool).admitted(cmd))
            delivered = run(read())
            assert (
                delivered["state"] == "delivered"
                and delivered["delivered_at"]
                and not delivered["finished_at"]
            )
            broken = dict(cmd, attempts=1, payload=dict(cmd, goal="tampered"), work_id=cmd["id"])
            denied(lambda: Ticket.load(broken), 503)
            expire()
            assert not run(settle(pool, first, {"status": 409, "error": "late"}))
            second = run(claim(pool, "atlas", False))
            assert second.epoch == 2 and not run(
                settle(pool, first, {"status": 403, "error": "stale"})
            ), "stale claim mutated newer epoch"
            calls["fenced"] += 1
            assert run(settle(pool, second, None)) and not run(settle(pool, second, None))
            assert 0 < run(read())["eligible_in_ms"] <= 4000
            assert run(claim(pool, "atlas", False)) is None
            assert run(claim(pool, "harbor", False)) is None
            assert run(claim(pool, "atlas", True)) is None
            expire()
            terminal = run(claim(pool, "atlas", False))
            assert run(settle(pool, terminal, {"status": 409, "error": "closed"}))
            assert run(read())["state"] == "rejected"
            denied(lambda: run(submit(pool, None, cmd)), 409)
            assert not run(Activities(pool).admitted(cmd))
            assert (
                system.count(
                    "SELECT count(*) FROM requests WHERE event_id='check-epoch' AND payload IS NULL AND lease_until IS NULL AND finished_at IS NOT NULL"
                )
                == 1
            )
            reset()

            # Head lost its receipt. Its later expiry must not trump an already eligible peer.
            issue()
            assert run(claim(pool, "atlas", False)).event == event
            peer = normalize(
                owner, "signal", None, {"case": "old", "event_id": "other-turn"}, load_cases()
            )
            run(submit(pool, None, peer, deferred=True))
            run(
                execute("""UPDATE requests SET
                  due_at=now()-CASE WHEN event_id=$1 THEN interval '3 minutes' ELSE interval '2 minutes' END,
                  lease_until=CASE WHEN event_id=$1 THEN now()-interval '1 minute' END
                  WHERE event_id IN ($1,'other-turn')""")
            )
            assert run(claim(pool, "atlas", False)).event == "other-turn", (
                "expired lease starved eligible peer"
            )
            assert run(claim(pool, "atlas", False, retry=False)) is None
            assert run(claim(pool, "atlas", False)).epoch == 2
            run(execute("DELETE FROM requests WHERE event_id IN ($1,'other-turn')"))
            calls["fair_turn"] += 1

            @seed(501739)
            class Leases(RuleBasedStateMachine):
                def __init__(self):
                    super().__init__()
                    assert issue()["state"] == "accepted"
                    self.tickets = []
                    self.active = None
                    self.ready = True
                    self.ended = False
                    calls["histories"] += 1

                @rule()
                def acquire(self):
                    ticket = run(claim(pool, "atlas", False))
                    assert bool(ticket) == (self.ready and not self.ended), "duplicate or lost claim"
                    if ticket:
                        self.tickets.append(ticket)
                        self.active = ticket.epoch
                        self.ready = False
                        assert self.active == len(self.tickets)
                    calls["acquire"] += 1

                @rule()
                def advance(self):
                    if not self.ended:
                        expire()
                        self.active = None
                        self.ready = True
                    calls["expire"] += 1

                @rule(i=st.integers(0, 30), reject=st.booleans())
                def reply(self, i, reject):
                    if self.tickets:
                        ticket = self.tickets[i % len(self.tickets)]
                        won = run(
                            settle(pool, ticket, {"status": 409, "error": "refused"} if reject else None)
                        )
                        assert won == (ticket.epoch == self.active and not self.ended), "fencing failure"
                        if won:
                            self.active = None
                            self.ended = reject
                            self.ready = False
                        calls["replies"] += 1

                @rule()
                def duplicate(self):
                    assert issue()["attempts"] == len(self.tickets)
                    calls["duplicates"] += 1

                @invariant()
                def status(self):
                    info = run(read())
                    assert info["state"] == ("rejected" if self.ended else "accepted")
                    assert info["attempts"] == len(self.tickets) and info["id"] == cmd["id"]
                    assert "payload" not in info

                def teardown(self):
                    reset()

            run_state_machine_as_test(
                Leases,
                settings=settings(max_examples=45, stateful_step_count=16, deadline=None, database=None),
            )
            if active:
                # Real admissions under one team lock, without running activities.
                cases = load_cases()

                def put(i, close):
                    body = {"event_id": "quota-" + str(i)}
                    if close:
                        body.update(version=active["version"], rev=active["rev"], reason="quota")
                    else:
                        body["case"] = "pool"
                    ticket = normalize(owner, "cancel" if close else "signal", active["id"], body, cases)
                    return run(submit(pool, None, ticket, deferred=True))

                for i in range(20):
                    assert put(i, i >= 16)["state"] == "accepted"
                    if i == 15:
                        denied(lambda: put(21, False), 429)
                denied(lambda: put(22, True), 429)
                assert put(0, False)["attempts"] == 0
                assert system.count("SELECT count(*) FROM requests WHERE payload IS NOT NULL") == 20
                calls["reserved"] = 4
        finally:
            run(pool.close())
    assert calls["replies"] and calls["duplicates"] and calls["acquire"] and calls["expire"]
    return dict(calls)


if __name__ == "__main__":
    from fleet import fleet, stop

    with fleet() as system:
        system.pause()
        for node in system.clients:
            stop(node.api)
        print(exercise(system))
