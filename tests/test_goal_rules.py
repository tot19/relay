# SPDX-License-Identifier: Apache-2.0
import os
import unittest
from shared.goal_rules import (
    observe,
    evaluate,
    affordable,
    reference,
    fresh_claim,
    AGENT,
    POLICY,
    BUDGET,
)
from relay.contracts import load_cases
from relay.evidence import snapshot


class Rules(unittest.TestCase):
    def setUp(self):
        self.g = dict(
            team="atlas",
            id="foo",
            state="active",
            generation=1,
            agent=AGENT,
            policy=POLICY,
            created=100,
            until=700,
            cursor=0,
            alerted=False,
            clear=None,
            version=1,
            checks=0,
            mock_tokens=0,
            limits=BUDGET,
            findings=[],
        )

    def test_rearm(self):
        g = self.g

        def step(rev, mode, now):
            return observe(g, dict(rev=rev), mode, now)

        first = reference(g)
        self.assertEqual(step(1, "hit", 1), "finding")
        self.assertEqual(step(2, "clear", 2), "confirming")
        self.assertEqual(step(1, "hit", 3), "duplicate")
        self.assertEqual(step(2, "clear", 4), "confirming")
        self.assertEqual(step(3, "hit", 4), "suppressed")
        self.assertEqual(step(4, "clear", 5), "confirming")
        self.assertEqual(step(4, "clear", 8), "rearmed")
        self.assertNotEqual(first, reference(g))
        self.assertEqual(step(5, "hit", 9), "finding")

    def test_revision_and_deadline(self):
        src = dict(rev=1)
        c = self.g["pending"] = dict(version=1, source=src, deadline=120)
        self.assertTrue(fresh_claim(self.g, c, src, 101))
        for key, value in [
            ("version", 2),
            ("state", "paused"),
            ("agent", "changed"),
            ("policy", "changed"),
            ("pending", None),
        ]:
            self.assertFalse(fresh_claim(dict(self.g, **{key: value}), c, src, 101))
        self.assertFalse(fresh_claim(self.g, c, src, 120))
        self.assertFalse(fresh_claim(self.g, c, dict(rev=2), 101))

    def test_budget_edges(self):
        self.assertTrue(affordable(self.g))
        for k, v in [("checks", 16), ("mock_tokens", 3841), ("findings", [1] * 8)]:
            self.assertFalse(affordable(dict(self.g, **{k: v})))

    def test_threshold(self):
        m = snapshot(load_cases()["pool"], "INC-1", 1)
        self.assertEqual(evaluate(m, 50, 51, 11), ("hit", 11))
        for now, t in [(51, 12), (49, 10), (1000, 10)]:
            self.assertEqual(evaluate(m, 50, now, t), ("hold", None))


class GoalArchitecture(unittest.TestCase):
    def test_denied_sites(self):
        from quality import architecture as gate

        for path, mutant, why in [
            (
                "helper",
                "db.execute('UPDATE goal_watch SET body=null')",
                "unscoped goal storage",
            ),
            (
                "other",
                "from .goal_store import publish_finding as alias\nalias(db,claim)",
                "unscoped goal entry",
            ),
            (
                "helper",
                "goal_request(pool, client, actor, verb, path, cmd)",
                "unscoped goal entry",
            ),
            ("helper", "reserve(pool, ref, tick)", "unscoped goal entry"),
            (
                "goal_flow",
                "workflow.execute_activity('record_note', data)",
                "goal activity not reviewed",
            ),
            ("goals", "client.get_workflow_handle(raw)", "watch requires WorkRef"),
            ("goals", "service.deliver(db, note)", "no effect"),
            ("goal_store", "reuse(db, hint)", "no effect"),
            ("goal_flow", "time.time()", "unapproved workflow operation"),
            (
                "goal_rules",
                "from .provenance import bundle",
                "unscoped knowledge import",
            ),
        ]:
            _, bad = gate.inspect("shared/" + path + ".py", mutant)
            self.assertTrue(any(why in item for item in bad), (mutant, bad))

    def test_bypasses_in_reviewed_sites(self):
        from quality import architecture as gate

        live = gate.runtime()
        for path, initial, changed in [
            ("goal_store", "await live(db, g)", "True"),
            ("goal_store", 'and last["source"] == src', "and True"),
            ("goal_rules", 'and source == claim["source"]', "and True"),
            ("goal_flow", "cycle < 120", "cycle < 121"),
            ("goals", "ref.watch_id", "ref.workflow_id"),
            ("scope", "/watch", "/escape"),
        ]:
            name = "shared/" + path + ".py"
            reviewed, _ = gate.inspect(name, live[name])
            self.assertIn(initial, live[name])
            edits, errors = gate.inspect(name, live[name].replace(initial, changed))
            self.assertTrue(errors or gate.compare(edits, reviewed)[0])


@unittest.skipUnless(os.getenv("RELAY_TEST_SHARED"), "Needs shared dependencies")
class Delivery(unittest.IsolatedAsyncioTestCase):
    async def test_lost_notification_and_unconfirmed_registration(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from shared.goals import notify_goal, register_remote, goal_request, register
        from shared.scope import WorkRef
        from relay.contracts import Problem, Principal

        ref = WorkRef("atlas", "RUN-" + "A" * 20)
        p = Principal("atlas", "avi", "operator")
        cmd = dict(
            team="atlas",
            actor="avi",
            role="operator",
            id=ref.work,
            digest="bad",
            operation="create",
        )
        self.assertFalse(await notify_goal(None, ref))
        with self.assertRaises(Problem) as caught:
            await register_remote(None, ref, cmd)
        self.assertEqual(caught.exception.status, 503)
        stub = SimpleNamespace(
            execute_update_with_start_workflow=AsyncMock(
                return_value={"error": "Team capacity", "status": 429}
            )
        )
        with self.assertRaises(Problem) as caught:
            await register_remote(stub, ref, cmd)
        self.assertEqual(caught.exception.status, 429)
        self.assertEqual((await register(None, cmd))["status"], 409)
        with self.assertRaises(Problem) as caught:
            await goal_request(None, None, p, "GET", ["goals", "unknown"], {})
        self.assertEqual(caught.exception.status, 404)

    async def test_replayed_control_or_reservation_cannot_publish(self):
        from shared.goal_store import replay_command, finish
        from relay.contracts import Problem

        g = dict(
            state="active",
            cycle=0,
            pending={},
            history=[],
            version=1,
            clear=None,
            cursor=2,
            checks=2,
            mock_tokens=512,
            findings=[],
            controls={
                "evt": {"digest": "one", "actor": "avi", "result": {"version": 1}}
            },
        )
        self.assertEqual(
            replay_command(g, dict(event_id="evt", digest="one", actor="avi")),
            {"version": 1},
        )
        with self.assertRaises(Problem):
            replay_command(g, dict(event_id="evt", digest="one", actor="bea"))
        finish(g, {"cycle": 120, "reason": "timer"}, "held")
        self.assertEqual(g["state"], "exhausted")
        self.assertIsNone(g["pending"])

    async def test_watch_registration_has_no_implicit_consent(self):
        """Use controlled SDK responses. A failed or misdirected Update cannot arm the timer."""
        from types import SimpleNamespace
        from unittest.mock import patch, AsyncMock
        from shared import goal_flow as flow
        from shared.scope import WorkRef

        ref = WorkRef("atlas", "RUN-" + "C" * 20)
        cmd = dict(team="atlas", id=ref.work, interval=4)
        info = SimpleNamespace(workflow_id=ref.watch_id, run_id="unit-run")
        failure = {"error": "authority changed", "status": 403}
        committed = {"state": "active"}
        register = AsyncMock(side_effect=[failure, committed])
        with (
            patch.object(flow.workflow, "info", return_value=info),
            patch.object(flow.workflow, "execute_activity", register),
        ):
            w = flow.Monitor()
            self.assertEqual(
                (await w.register(dict(cmd, team="harbor")))["status"], 409
            )
            register.assert_not_awaited()
            self.assertEqual(await w.register(cmd), failure)
            self.assertIsNone(w.initial)
            self.assertEqual(await w.register(cmd), committed)
            self.assertEqual((await w.register(cmd))["status"], 409)
            self.assertEqual(w.initial, cmd)
            self.assertEqual(register.await_count, 2)
            for c in register.await_args_list:
                self.assertEqual(c.args, ("register_goal", dict(cmd, run="unit-run")))

    async def test_watch_timeout_joins_registration_and_caps_wakes(self):
        """Drive the actual workflow with virtual time at the exact registration timeout."""
        from datetime import datetime, timedelta, timezone
        from types import SimpleNamespace
        from unittest.mock import patch
        from shared import goal_flow as flow

        for committed in (False, True):
            w = flow.Monitor()
            clock = datetime(2026, 1, 1, tzinfo=timezone.utc)
            ticks = []
            joins = []

            async def wait(condition, timeout=None):
                nonlocal clock
                if condition is flow.workflow.all_handlers_finished:
                    joins.append(True)
                    if committed and not ticks:
                        w.initial = dict(team="atlas", id="RUN-" + "D" * 20, interval=4)
                    return
                if not ticks:
                    self.assertFalse(condition())
                    self.assertEqual(timeout, 60)
                    raise TimeoutError
                self.assertFalse(condition())
                self.assertTrue(0 < timeout <= 4)
                if len(ticks) == 1:
                    w.changed()
                    w.changed()
                    self.assertTrue(condition())
                    return
                clock += timedelta(seconds=17)
                raise TimeoutError

            async def run(name, tick, **opts):
                self.assertEqual(name, "goal_tick")
                self.assertIsNotNone(w.initial)
                self.assertEqual(tick["run"], "stable")
                self.assertEqual(tick["cycle"], len(ticks) + 1)
                self.assertEqual(opts["start_to_close_timeout"], timedelta(seconds=12))
                ticks.append(tick["reason"])
                return False

            with (
                patch.object(flow.workflow, "wait_condition", wait),
                patch.object(flow.workflow, "execute_activity", run),
                patch.object(flow.workflow, "now", lambda: clock),
                patch.object(
                    flow.workflow, "info", lambda: SimpleNamespace(run_id="stable")
                ),
            ):
                result = await w.run()
            self.assertEqual(result, "stopped" if committed else "unregistered")
            self.assertEqual(joins, [True, True] if committed else [True])
            self.assertEqual(
                ticks, ["created", "event"] + ["timer"] * 118 if committed else []
            )

    async def test_watch_cursor_and_delivery_fence(self):
        """Late deliveries, duplicate ticks and old attempts cannot spend or publish."""
        from contextlib import asynccontextmanager
        import time
        from unittest.mock import patch, AsyncMock
        from shared import goal_store as store
        from shared.scope import WorkRef

        @asynccontextmanager
        async def scoped(*args):
            yield object()

        ref = WorkRef("atlas", "RUN-" + "E" * 20)
        g = dict(
            state="active",
            reason="registered",
            run="stable",
            cursor=8,
            cycle=3,
            started=3,
            version=1,
            until=time.time() + 60,
            checks=3,
            findings=[],
            history=[],
            wakes=3,
            timers=2,
            events=0,
            mock_tokens=768,
            pending={"attempt": 3},
        )
        tick = dict(cycle=4, reason="timer", run="stable")
        save = AsyncMock()
        with (
            patch.object(store, "scoped", scoped),
            patch.object(store, "read_goal", AsyncMock(return_value=g)),
            patch.object(store, "live", AsyncMock(return_value=True)),
            patch.object(store, "save_goal", save),
            patch.object(
                store,
                "source",
                AsyncMock(side_effect=[(dict(rev=7), {}), (None, None)]),
            ),
        ):
            self.assertTrue(await store.reserve(None, ref, dict(tick, run="different")))
            self.assertFalse(await store.reserve(None, ref, dict(tick, cycle=3)))
            self.assertFalse(
                await store.publish_finding(
                    None, ref, tick, dict(attempt=2), {}, "direct"
                )
            )
            save.assert_not_awaited()
            self.assertFalse(await store.reserve(None, ref, tick))
            self.assertFalse(await store.reserve(None, ref, dict(tick, cycle=5)))
            self.assertEqual(
                [h["outcome"] for h in g["history"]], ["older", "no-current-proof"]
            )
            self.assertEqual(
                (g["cursor"], g["wakes"], g["checks"], g["mock_tokens"]), (8, 5, 3, 768)
            )
            self.assertEqual(save.await_count, 2)
