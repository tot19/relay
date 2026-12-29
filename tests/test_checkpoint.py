# SPDX-License-Identifier: Apache-2.0
"""Recovery decision cases. The native driver separately checks the process and SQL boundaries."""

from contextlib import asynccontextmanager
import os
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, patch

from relay.contracts import Problem


@skipUnless(os.getenv("RELAY_TEST_SHARED") == "1", "Run with shared dependencies.")
class Recovery(IsolatedAsyncioTestCase):
    def setUp(self):
        from shared.checkpoint import BUILD, decision

        self.decide = decision
        self.cut = dict(
            kind="seal",
            site="site",
            at=99,
            build=BUILD,
            target="r",
            knowledge="k",
            members={"one": ["binding", True]},
            commands=["event"],
            generation=1,
        )
        self.current = dict(self.cut, kind="witness", at=100, generation=2)

    def test_current_identity(self):
        self.assertEqual(
            self.decide(
                self.cut,
                self.cut,
                dict(self.current, members={"one": ["binding", False]}),
                101,
                None,
            ),
            (["one"], 0),
        )
        for person in ({}, {"one": ["changed", True]}, {"one": ["binding", 1]}):
            with self.assertRaises(Problem):
                self.decide(self.cut, self.cut, dict(self.current, members=person), 101, None)

    def test_no_resurrection(self):
        past = dict(self.cut, members={"one": ["binding", False]})
        with self.assertRaises(Problem):
            self.decide(past, past, self.current, 100, None)

    def test_no_implicit_loss(self):
        for change in (
            dict(commands=[]),
            dict(commands=["event", "lost"]),
            dict(target="other"),
            dict(knowledge="later-tombstone"),
            dict(site="copy"),
            dict(at=101),
            dict(at=98),
            dict(kind="seal"),
            dict(generation=0),
        ):
            with self.assertRaises(Problem):
                self.decide(self.cut, self.cut, dict(self.current, **change), 100, None)

    def test_probe_receipt_is_not_authority(self):
        from shared.checkpoint import reconcile

        key = ("harbor", "work")
        r = {"team": "harbor", "work_id": "work"}
        with self.assertRaises(Problem):
            reconcile({key: r}, {key: r}, {}, {})

    async def test_exact_winner_after_insert_conflict(self):
        from shared import receipts

        app = object()
        winner = dict(
            team="atlas",
            work_id="w",
            event_id="e",
            ticket="t",
            body="n",
            actor="a",
            manifest="m",
            at=9,
            command_digest="d",
        )
        cmd = dict(team="atlas", id="w", event_id="e", actor="a", manifest="m", digest="d")
        w = dict(ticket="t", result=dict(note="n"))
        db = AsyncMock()

        @asynccontextmanager
        async def pair(actual, team):
            self.assertIs(actual, app)
            self.assertEqual(team, "atlas")
            yield db

        with patch.object(receipts, "paired", pair):
            db.fetchrow.side_effect = [None, winner, None, dict(winner, event_id="other")]
            self.assertEqual(await receipts.deliver(app, cmd, w), winner)
            with self.assertRaises(Problem):
                await receipts.deliver(app, cmd, w)


@skipUnless(os.getenv("RELAY_TEST_SHARED") == "1", "Run with shared dependencies.")
class ActivityRecovery(IsolatedAsyncioTestCase):
    """Inject precise storage outcomes at the actual activity boundary. Native drill covers commits."""

    def setUp(self):
        from shared.activities import Activities
        from relay.contracts import fingerprint

        self.db = AsyncMock()
        self.work = dict(
            team="atlas",
            id="RUN-" + "C0" * 10,
            ticket="INC-test",
            status="approval",
            version=2,
            rev=1,
            requester="avi",
            result={"note": "n"},
        )
        self.cmd = dict(
            action="approve",
            team="atlas",
            id=self.work["id"],
            event_id="once",
            actor="bea",
            role="lead",
            manifest="m",
            version=2,
            rev=1,
        )
        self.cmd["digest"] = fingerprint(self.cmd)
        self.event = {"kind": "approved", "actor": "bea"}
        self.input = dict(work=self.work, cmd=self.cmd, event=self.event)
        self.worker = Activities(object())

        @asynccontextmanager
        async def scoped(pool, team):
            self.assertIs(pool, self.worker.pool)
            self.assertEqual(team, "atlas")
            yield self.db

        self.enterContext(patch("shared.activities.scoped", scoped))

    async def test_no_admission_or_invalid_digest_cannot_project(self):
        self.assertFalse(await self.worker.admitted({"action": "unrecognized"}))
        for cmd in (dict(self.cmd, digest="different"), dict(self.cmd, team="harbor")):
            self.assertFalse(await self.worker.project(dict(self.input, cmd=cmd)))
        self.db.fetchval.assert_not_awaited()
        self.db.fetchval.return_value = None
        self.assertFalse(await self.worker.project(self.input))
        self.db.execute.assert_not_awaited()

    async def test_committed_projection_is_exact_after_lost_reply(self):
        for saved in (self.event, dict(self.event, actor="other")):
            self.db.fetchval.side_effect = [1, saved]
            if saved == self.event:
                self.assertTrue(await self.worker.project(self.input))
            else:
                with self.assertRaises(Problem) as exc:
                    await self.worker.project(self.input)
                self.assertEqual(exc.exception.status, 409)
        self.db.execute.assert_not_awaited()

    async def test_projection_commit_race_reads_the_winning_journal(self):
        for winner in (self.event, dict(self.event, kind="cancelled")):
            # Admission, empty journal, proof, lost conditional insert and winner read.
            self.db.fetchval.side_effect = [1, None, 1, None, winner]
            if winner == self.event:
                self.assertTrue(await self.worker.project(self.input))
            else:
                with self.assertRaises(Problem) as exc:
                    await self.worker.project(self.input)
                self.assertEqual(exc.exception.status, 409)
            self.assertIn("SELECT entries FROM journal", self.db.fetchval.await_args.args[0])
        self.db.execute.assert_not_awaited()

    async def test_foreign_orphan_cannot_be_mirrored(self):
        from shared import receipts

        self.db.fetchrow.return_value = None
        self.db.fetchval.return_value = self.work
        remote = dict(
            team="atlas",
            work_id=self.work["id"],
            ticket="INC-test",
            body="n",
            actor="bea",
            event_id="once",
            command_digest=self.cmd["digest"],
            manifest="m",
            at=1,
        )
        for key in (
            "event_id",
            "team",
            "command_digest",
            "actor",
            "body",
            "manifest",
            "ticket",
            "work_id",
        ):
            with patch.object(receipts, "existing", return_value=dict(remote, **{key: "foreign"})):
                result = await self.worker.commit_note(self.cmd, self.work)
                self.assertFalse(result["ok"])
        self.db.execute.assert_not_awaited()

    async def test_revocation_before_commit_and_missing_target_proof(self):
        from shared import receipts

        self.db.fetchval.return_value = self.work
        self.db.fetchrow.return_value = None
        with (
            patch.object(receipts, "existing", return_value=None),
            patch.object(receipts, "deliver") as create,
        ):
            self.assertFalse((await self.worker.commit_note(self.cmd, self.work))["ok"])
            self.db.fetchrow.return_value = {"command_digest": self.cmd["digest"]}
            with self.assertRaises(Problem) as exc:
                await self.worker.commit_note(self.cmd, self.work)
            self.assertEqual(exc.exception.status, 503)
            create.assert_not_awaited()
        self.db.fetchval.side_effect = [1, None, None]
        with self.assertRaises(Problem) as exc:
            await self.worker.project(self.input)
        self.assertEqual(exc.exception.status, 409)
        self.db.execute.assert_not_awaited()
