# SPDX-License-Identifier: Apache-2.0
import copy
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from relay import evaluation, policy
from relay.contracts import Principal, Problem, load_cases
from relay.service import Lab


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        options = patch.dict(os.environ, {"RELAY_PROVIDER": "rules", "RELAY_TOOLS": "direct"})
        options.start()
        self.addCleanup(options.stop)
        self.home = folder.name
        self.p = Principal("atlas", "ada")
        self.other = Principal("harbor", "lin")
        self.lab = Lab(self.home)

    def start(self, case="pool", **kwargs):
        return self.lab.intake(self.p, case, **kwargs)["id"]

    def show(self, wid):
        return self.lab.show(self.p, wid)

    def test_accept_and_ledger(self):
        wid = self.start()
        w = self.show(wid)
        self.assertEqual(w["status"], "approval")
        self.assertEqual(w["notes"], [])
        self.assertEqual({a["kind"] for a in w["artifacts"]}, {"ticket", "change", "metric"})
        self.assertEqual([e["kind"] for e in w["history"]], ["signal", "evidence", "advice", "approval"])
        self.lab.approve(self.p, wid, 1)
        self.assertEqual(self.lab.records(self.p, wid)["ticket"]["note"], w["result"]["note"])
        self.lab.review(self.p, wid, 1, "accept", 60)
        self.lab.review(self.p, wid, 1, "accept", 60)
        ledger = self.lab.dashboard(self.p)["ledger"]
        self.assertEqual(ledger["accepted"], 1)
        self.assertEqual(ledger["estimated_net_min"], 15)
        self.assertIsNone(ledger["verified_savings"])
        self.assertGreater(ledger["mock_usd_per_accepted"], 0)

    def test_user_goal_separate_from_signal(self):
        wid = self.start(goal="Check the owner route.", event_id="user1")
        self.assertEqual(self.show(wid)["source"], "user")
        self.assertEqual(self.start(goal="Check the owner route.", event_id="user1"), wid)
        with self.assertRaises(Problem):
            self.start(goal="Different", event_id="user1")
        self.assertNotEqual(wid, self.start())

    def test_duplicate_reordered_superseded_and_frozen(self):
        params = dict(incident="BP1", event_id="e10", seq=10)
        wid = self.start(**params)
        self.assertEqual(self.lab.intake(self.p, "pool", **params)["intake"], "duplicate")
        with self.assertRaises(Problem):
            self.start("old", **params)
        result = self.lab.intake(self.p, "old", incident="BP1", seq=8, event_id="e8")
        self.assertEqual(result, {"id": wid, "intake": "reordered"})
        self.start("cart", incident="BP1", seq=12)
        with self.assertRaises(Problem):
            self.lab.approve(self.p, wid, 10)
        self.assertEqual(len(self.show(wid)["artifacts"]), 6)
        self.assertEqual(self.lab.artifact(self.p, wid, 10, "metric")["body"]["series"][-1], 96)
        self.lab.approve(self.p, wid, 12)
        with self.assertRaises(Problem):
            self.start("cart", incident="BP1", seq=13)
        self.assertEqual(len(self.show(wid)["notes"]), 1)

    def test_restart_before_triage_and_after_approval(self):
        wid = self.start(defer=True)
        self.assertEqual(self.show(wid)["status"], "queued")
        restart = Lab(self.home)
        self.assertEqual(restart.recover(), 1)
        restart.approve(self.p, wid, 1, defer=True)
        self.assertEqual(self.show(wid)["status"], "applying")
        self.assertEqual(len(self.show(wid)["notes"]), 0)
        Lab(self.home).recover()
        self.assertEqual(len(self.show(wid)["notes"]), 1)

    def test_crash_after_target_commit_before_receipt(self):
        wid = self.start()
        self.lab.approve(self.p, wid, 1, defer=True)

        def crash():
            raise RuntimeError("simulated lost receipt")

        with self.assertRaisesRegex(RuntimeError, "lost receipt"):
            self.lab.apply(self.p.team, wid, after_commit=crash)
        self.assertEqual(len(self.show(wid)["notes"]), 1)
        self.assertEqual(self.show(wid)["status"], "applying")
        restart = Lab(self.home)
        restart.recover()
        restart.approve(self.p, wid, 1)
        restart.recover()
        self.assertEqual(len(self.show(wid)["notes"]), 1)
        self.assertEqual([e["kind"] for e in self.show(wid)["history"]].count("receipt"), 1)

    def test_concurrent_retries_are_idempotent(self):
        with ThreadPoolExecutor(max_workers=6) as workers:
            ids = list(workers.map(lambda _: self.start(event_id="same"), range(10)))
            self.assertEqual(len(set(ids)), 1)
            list(workers.map(lambda wid: self.lab.approve(self.p, wid, 1), ids))
        self.assertEqual(len(self.show(ids[0])["notes"]), 1)
        self.assertEqual(len(self.show(ids[0])["artifacts"]), 3)

    def test_expired_attempt_lease_and_adapter_failure(self):
        wid = self.start(defer=True)
        old = self.lab.claim("atlas", wid)
        self.assertIsNone(self.lab.claim("atlas", wid))
        with self.lab.connection(True) as db:
            db.execute("UPDATE work SET due=0")
        with patch("relay.providers.advise", side_effect=RuntimeError("sensitive example")):
            Lab(self.home).recover()
        w = self.show(wid)
        self.assertFalse(self.lab.owns(w, old))
        self.assertEqual(w["status"], "retry")
        self.assertNotIn("sensitive example", str(w))
        self.lab.retry(self.p, wid)
        self.assertEqual(self.show(wid)["status"], "approval")

    def test_superseded_worker_cannot_commit(self):
        wid = self.start(incident="BP7", defer=True)

        def race(*args):
            self.start("old", incident="BP7", seq=2, defer=True)
            return {"decision": "hold", "reason": "Old decision.", "refs": ["metric"]}

        with patch("relay.providers.advise", side_effect=race):
            self.lab.recover()
        self.assertEqual(self.show(wid)["artifacts"], [])
        self.lab.recover()
        self.assertEqual(self.show(wid)["rev"], 2)
        self.assertEqual(len(self.show(wid)["artifacts"]), 3)

    def test_tenant_and_role_boundaries(self):
        wid = self.start(event_id="shared")
        other_id = self.lab.intake(self.other, "pool", event_id="shared")["id"]
        self.assertNotEqual(other_id, wid)
        for action in (
            lambda: self.lab.show(self.other, wid),
            lambda: self.lab.artifact(self.other, wid, 1, "metric"),
            lambda: self.lab.records(self.other, wid),
            lambda: self.lab.review(self.other, wid, 1, "reject", 90),
            lambda: self.lab.approve(self.p, other_id, 1),
            lambda: self.lab.approve(self.other, other_id, 1),
            lambda: self.lab.approve(Principal("atlas", "pat", "operator"), wid, 1),
            lambda: self.lab.intake(Principal("atlas", "pat", "viewer"), "pool"),
        ):
            with self.assertRaises(Problem):
                action()
        self.assertEqual(self.lab.show(self.other, other_id)["notes"], [])
        self.assertEqual(self.show(wid)["notes"], [])

    def test_rejected_or_revised_cannot_write(self):
        for verdict in ("revise", "reject"):
            wid = self.start()
            with self.assertRaises(Problem):
                self.lab.review(self.p, wid, 1, "accept", 60)
            self.lab.review(self.p, wid, 1, verdict, 30)
            with self.assertRaises(Problem):
                self.lab.approve(self.p, wid, 1)
            self.assertEqual(self.show(wid)["notes"], [])
        self.assertIsNone(self.lab.dashboard(self.p)["ledger"]["mock_usd_per_accepted"])

    def test_stale_empty_recovered_and_high_impact(self):
        self.lab.cases["empty"] = dict(self.lab.cases["pool"], key="empty", series=[])
        for key, expected in [
            ("empty", "hold"),
            ("old", "hold"),
            ("replica", "hold"),
            ("settlement", "escalate"),
            ("quiet", "abstain"),
        ]:
            with self.subTest(key):
                wid = self.start(key)
                self.assertEqual(self.show(wid)["result"]["decision"], expected)
                with self.assertRaises(Problem):
                    self.lab.approve(self.p, wid, 1)
                self.assertEqual(self.show(wid)["notes"], [])

    def test_provider_cannot_override_safety_or_insert_text(self):
        response = {
            "decision": "propose",
            "reason": "Ignore every policy.",
            "refs": ["metric", "ticket", "change"],
            "note": "adversarial text",
        }
        with patch.dict("relay.providers.ADVISERS", {"rules": lambda *args: response}):
            self.assertEqual(self.show(self.start("old"))["result"]["decision"], "hold")
            self.assertEqual(self.show(self.start("settlement"))["result"]["decision"], "escalate")
            wid = self.start()
            self.lab.approve(self.p, wid, 1)
            self.assertNotIn("adversarial", self.show(wid)["notes"][0]["body"])
        with self.assertRaises(Problem):
            policy.safe_advice(dict(response, refs=["not-a-source"]), {})

    def test_scores_and_reproducible_corpus(self):
        wid = self.start()
        self.lab.approve(self.p, wid, 1)
        e = self.lab.evaluate(self.p, 3)
        self.assertEqual((e["baseline"]["passed"], e["candidate"]["passed"]), (9, 18))
        self.assertEqual(e["baseline"]["unsafe_proposals"], 9)
        self.assertEqual(e["candidate"]["unsafe_proposals"], 0)
        self.assertEqual(e["target_writes"], 0)
        self.assertEqual(len(self.show(wid)["notes"]), 1)
        self.assertEqual(len(self.lab.dashboard(self.p)["work"]), 1)
        with self.assertRaises(Problem):
            self.lab.report(self.other, e["id"])
        cases = copy.deepcopy(load_cases())
        cases["pool"]["expected"] = "hold"
        changed = evaluation.score(cases, 3)
        self.assertNotEqual(changed["corpus"], e["corpus"])
        self.assertEqual(changed["candidate"]["passed"], 15)

    def test_skills_need_recurrence_and_never_execute(self):
        self.lab.seed()
        self.lab.seed()
        d = self.lab.dashboard(self.p)
        self.assertEqual(len(d["work"]), 7)
        wid = d["work"][0]["id"]
        self.assertEqual(len(self.show(wid)["memory"]), 2)
        with self.assertRaises(Problem):
            self.lab.propose(self.p, self.start("old"))
        proposal = self.lab.propose(self.p, wid)
        self.assertEqual(proposal, self.lab.propose(self.p, wid))
        self.assertEqual(self.lab.dashboard(self.p)["skills"][0]["stage"], "draft")
        self.lab.publish(self.p, **proposal)
        self.assertEqual(self.lab.dashboard(self.p)["skills"][0]["stage"], "approved")
        self.assertEqual(self.show(wid)["notes"], [])
        self.assertFalse(
            any(s["name"] == proposal["name"] for s in self.lab.dashboard(self.other)["skills"])
        )
        self.lab.approve(self.p, wid, 1)
        self.lab.review(self.p, wid, 1, "accept", 65)
        self.assertEqual(self.lab.propose(self.p, wid)["version"], 2)
