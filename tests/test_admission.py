# SPDX-License-Identifier: Apache-2.0
"""Local overload, work identity and Temporal ordering checks."""

import asyncio
from contextlib import AsyncExitStack
import os
import unittest

from relay.contracts import Problem
from shared.authority import Admission
from shared.scope import WorkRef


class Identity(unittest.TestCase):
    def test_scoped_names(self):
        work = "RUN-" + "A9" * 10
        ref = WorkRef("atlas", work)
        self.assertEqual(ref.diagnostic("TRY-" + "a" * 16), ref.workflow_id + "/probe/TRY-" + "a" * 16)
        self.assertNotEqual(ref.workflow_id, WorkRef("harbor", work).workflow_id)
        for value in (
            None,
            2,
            [],
            work.lower(),
            work + " ",
            work[:-1],
            "RUN-" + "G" * 20,
            "RUN-" + "０" * 20,
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                WorkRef("atlas", value)
        with self.assertRaises(ValueError):
            WorkRef("unknown", work)
        with self.assertRaises(ValueError):
            WorkRef("harbor", work).diagnostic("TRY-" + "a" * 16)
        for value in (None, "TRY-", "TRY-" + "A" * 16, "TRY-" + "0" * 15 + "/", "TRY-" + "3" * 17):
            with self.assertRaises(ValueError):
                ref.diagnostic(value)


class Limits(unittest.IsolatedAsyncioTestCase):
    async def test_ordinary_capacity_reserved_close_and_other_tenant(self):
        gate = Admission()
        async with AsyncExitStack() as stack:
            for action, capacity in (("signal", 12), ("cancel", 4)):
                for _ in range(capacity):
                    await stack.enter_async_context(gate.slot("atlas", action))
                with self.assertRaises(Problem) as e:
                    await stack.enter_async_context(gate.slot("atlas", action))
                self.assertEqual(e.exception.status, 429)
                await stack.enter_async_context(gate.slot("harbor", action))
        self.assertFalse(any(gate.used.values()))

    async def test_cancelled_request_returns_slot(self):
        gate = Admission()
        entered = asyncio.Event()

        async def stalled():
            async with gate.slot("atlas", "review"):
                entered.set()
                await asyncio.Future()

        job = asyncio.create_task(stalled())
        await asyncio.wait_for(entered.wait(), 1)
        job.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await job
        self.assertEqual(gate.used[("atlas", True)], 0)

    @unittest.skipUnless(os.getenv("RELAY_TEST_SHARED") == "1", "Requires shared lock")
    async def test_invalid_reference_rejected_before_rpc(self):
        from shared.commands import submit

        for key in ("some", "RUN-" + "a" * 20, "../foreign"):
            with self.assertRaises(Problem) as e:
                await submit(None, None, dict(action="approve", team="atlas", id=key, event_id="x"))
            self.assertEqual(e.exception.status, 404)
