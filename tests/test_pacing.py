# SPDX-License-Identifier: Apache-2.0
"""Observable pacing and independent admission lanes. No PostgreSQL or SDK needed."""

import asyncio
import os
from datetime import datetime, timezone, timedelta
import unittest
from unittest.mock import patch

from relay.pacing import Pressure, delay, next_retry, timing
from shared.authority import Admission


class Pacing(unittest.TestCase):
    def test_retry_after_is_a_floor_and_never_exceeds_deadline(self):
        self.assertEqual([Pressure(s).after for s in (0, 7.999, 8, 29.999, 30, 600)], [1, 1, 2, 2, 4, 4])
        for hint in ("", None, "0", "0.2", "-1", "10x", "1000000000", "１", "99"):
            self.assertIsNone(next_retry(hint, 0, "e", 20))
        self.assertIsNone(next_retry("1", 0, "e", 1))
        self.assertIsNone(next_retry("1", 4, "e", 40))
        self.assertIsNone(next_retry("1", -1, "e", 40))
        self.assertTrue(1 < next_retry("1", 0, "e", 4) <= 1.25)
        self.assertTrue(4 < next_retry("4", 2, "e", 8) <= 5)
        with self.assertRaises(ValueError):
            delay("k", 0)
        samples = {delay(str(i), 400) for i in range(40)}
        self.assertGreater(len(samples), 30)
        self.assertTrue(all(8 <= s <= 16 for s in samples))

    def test_age_frozen_and_never_negative(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)

        def read(now, end=None):
            return timing(
                dict(
                    accepted_at=start,
                    sampled_at=start + timedelta(seconds=now),
                    finished_at=None if end is None else start + timedelta(seconds=end),
                    lease_until=start + timedelta(seconds=33),
                    due_at=start + timedelta(seconds=32),
                )
            )

        self.assertEqual(read(-1)["age_ms"], 0)
        self.assertFalse(read(29.999)["overdue"])
        self.assertEqual(read(30), dict(age_ms=30000, overdue=True, eligible_in_ms=3000))
        self.assertEqual(read(39)["eligible_in_ms"], 0)
        self.assertEqual(read(100, 30), read(500, 30))
        self.assertFalse(read(90, 30)["overdue"])
        self.assertIsNone(read(200, 30)["eligible_in_ms"])

    def test_cli_only_retries_explicit_temporary_overload(self):
        from tools.client import exchange

        calls = []

        def send():
            calls.append(1)
            return (
                (429, {"code": "overloaded"}, "1")
                if len(calls) == 1
                else (202, {"state": "accepted"}, None)
            )

        with patch("tools.client.time.sleep") as sleep:
            self.assertEqual(exchange(send, 5, "key")[0], 202)
            self.assertEqual(len(calls), 2)
            self.assertGreater(sleep.call_args.args[0], 1)
            for original in [(403, {}, "1"), (429, {}, None), (503, {}, "2")]:
                self.assertEqual(exchange(lambda: original, 5, "key"), original)
            self.assertEqual(sleep.call_count, 1)


class Lanes(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(os.getenv("RELAY_TEST_SHARED") == "1", "Requires shared wheels")
    async def test_only_short_replayable_checks_are_local(self):
        from shared.investigation import activity
        from unittest.mock import AsyncMock

        remote, local = AsyncMock(return_value="remote"), AsyncMock(return_value="local")
        with (
            patch("shared.investigation.workflow.execute_activity", remote),
            patch("shared.investigation.workflow.execute_local_activity", local),
        ):
            for name in ("admitted", "project", "inspect_work", "record_note"):
                for profile in ("rules", "local", "dsh"):
                    payload = {"work": {"engine": profile}, "cmd": {"action": "retry"}}
                    result = await activity(name, payload, inspect=name == "inspect_work")
                    desired = name == "admitted" or (name == "inspect_work" and profile == "rules")
                    self.assertEqual(result, "local" if desired else "remote", (name, profile))
            self.assertEqual((local.await_count, remote.await_count), (4, 8))

    async def test_coalesced_retry_health(self):
        from shared.delivery import RetryGate

        gate = RetryGate()
        calls = []

        async def ping():
            calls.append(1)
            await asyncio.sleep(0)
            return len(calls) > 1

        assert await gate.allowed(ping) and not calls
        gate.suspect()
        assert not any(await asyncio.gather(*(gate.allowed(ping) for _ in range(8))))
        assert len(calls) == 1
        gate.suspect()
        assert not await gate.allowed(ping)
        assert len(calls) == 1
        gate.after = 0
        assert await gate.allowed(ping)
        assert await gate.allowed(ping) and len(calls) == 2
        gate.suspect()

        async def unavailable():
            raise OSError()

        assert not await gate.allowed(unavailable)
        assert gate.after > 0 and not gate.checking

    async def test_waiter_order_team_and_close_reservation(self):
        gate = Admission()
        entered = []

        async def borrow(i, team, action):
            async with gate.slot(team, action), gate.turn(team, action):
                entered.append(i)

        async with gate.turn("atlas", "signal"):
            queued = [asyncio.create_task(borrow(i, "atlas", "request")) for i in range(5)]
            await asyncio.sleep(0)
            queued[2].cancel()
            await asyncio.wait_for(borrow(5, "harbor", "signal"), 1)
            await asyncio.wait_for(borrow(6, "atlas", "approve"), 1)
            self.assertEqual(entered, [5, 6])
        await asyncio.wait_for(asyncio.gather(*queued, return_exceptions=True), 1)
        self.assertEqual(entered, [5, 6, 0, 1, 3, 4])
        self.assertFalse(any(gate.used.values()))


@unittest.skipUnless(os.getenv("RELAY_TEST_SHARED") == "1", "Requires Temporal SDK")
class WorkflowFailures(unittest.IsolatedAsyncioTestCase):
    """Drive the production update handler. Substitute only Temporal time and activity results."""

    def setUp(self):
        from shared.commands import normalize
        from shared import investigation as flow
        from shared.scope import WorkRef
        from relay.contracts import Principal, load_cases
        from types import SimpleNamespace

        self.flow = flow
        self.user = Principal("atlas", "avi", "operator")
        self.lead = Principal("atlas", "bea", "lead")
        self.cases = load_cases()
        self.cmd = normalize(
            self.user,
            "signal",
            None,
            dict(case="pool", incident="failures", event_id="start"),
            self.cases,
        )
        self.wid = self.cmd["id"]
        self.normalize = normalize
        clock = SimpleNamespace(
            info=lambda: SimpleNamespace(workflow_id=WorkRef("atlas", self.wid).workflow_id),
            now=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        self.enterContext(patch.object(flow, "workflow", clock))
        self.enterContext(patch.object(flow, "activity", self.io))
        self.reset("none")

    def reset(self, cut):
        self.cut = cut
        self.w = self.flow.Investigation()
        self.journal = []
        self.calls = []

    async def io(self, name, payload, **kw):
        self.calls.append(name)
        if name == "admitted":
            return not (self.cut == "after-read" and "inspect_work" in self.calls)
        if name == "inspect_work":
            if self.cut == "exhausted":
                raise self.flow.ActivityError(
                    "reader unavailable",
                    scheduled_event_id=1,
                    started_event_id=2,
                    identity="test-worker",
                    activity_type=name,
                    activity_id="trial",
                    retry_state=None,
                )
            if self.cut == "empty":
                return {}
            return dict(
                result=dict(note=None, reason="Insufficient evidence", attempt_id="retry"),
                attempt=1,
                records={"metric": "synthetic"},
            )
        self.assertEqual(name, "project")
        if self.cut == payload["event"]["kind"]:
            return False
        self.journal.append(payload)
        return True

    async def test_revoke_at_first_projection_prevents_read(self):
        self.reset("signal")
        result = await self.w.command(self.cmd)
        self.assertEqual(result["status"], 403)
        self.assertEqual(self.calls, ["admitted", "project"])
        self.assertIsNone(self.w.work)
        self.assertFalse(self.journal or self.w.seen)

    async def test_unavailable_or_revoked_inspection_does_not_leak_retry(self):
        for cut in ("empty", "exhausted", "after-read", "evidence"):
            with self.subTest(cut=cut):
                self.reset(cut)
                failed = await self.w.command(self.cmd)
                self.assertEqual((failed["status"], failed["version"]), ("failed", 2))
                self.assertEqual([r["event"]["kind"] for r in self.journal], ["signal", "failed"])
                self.assertIsNone(self.journal[-1]["records"])
                self.assertIsNone(self.w.work["result"])
                self.assertEqual(self.w.work["attempts"], 3 if cut == "exhausted" else 0)
                self.assertTrue((await self.w.command(self.cmd))["duplicate"])
                self.assertEqual(self.calls.count("inspect_work"), 1)
                # Only an explicit current, newly authorized retry can start fresh work.
                self.cut = "none"
                retry = self.normalize(
                    self.lead, "retry", self.wid, dict(event_id="new", version=2, rev=1), self.cases
                )
                result = await self.w.command(retry)
                self.assertEqual((result["status"], result["version"]), ("review", 4))
                self.assertEqual(self.w.work["requester"], "bea")
                self.assertEqual(self.calls.count("inspect_work"), 2)
                self.assertTrue((await self.w.command(retry))["duplicate"])
                self.assertEqual(len(self.journal), 4)
                self.assertEqual(self.journal[-1]["records"], {"metric": "synthetic"})

    async def test_stale_refresh_conflicting_source_and_malformed_scope(self):
        self.assertEqual((await self.w.command(dict(self.cmd, id="bad")))["status"], 403)
        self.assertFalse(self.calls)
        edit = self.normalize(
            self.user,
            "cancel",
            self.wid,
            dict(event_id="cancel", version=2, rev=1, reason="stop"),
            self.cases,
        )
        self.assertEqual((await self.w.command(edit))["status"], 404)
        self.assertEqual((await self.w.command(self.cmd))["version"], 2)
        stale = self.normalize(
            self.user,
            "signal",
            None,
            dict(case="cart", incident="failures", seq=2, event_id="stale", version=1),
            self.cases,
        )
        self.assertEqual((await self.w.command(stale))["status"], 409)
        conflict = self.normalize(
            self.user, "request", None, dict(case="cart", event_id="other", goal="check"), self.cases
        )
        self.assertEqual((await self.w.command(dict(conflict, id=self.wid)))["status"], 409)
        self.assertEqual(self.calls.count("inspect_work"), 1)
        self.assertEqual((self.w.work["version"], len(self.journal)), (2, 2))
