# SPDX-License-Identifier: Apache-2.0
import unittest
from dataclasses import replace
from shared.decision_rules import Facts, decide, transition, issue_id


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.good = Facts("eligible", True, True, True, True)
        self.item = {
            "phase": "pending",
            "reason": "awaiting_dispatch",
            "issued_at": None,
        }

    def test_three_outcomes(self):
        for state, phase, reason in [
            ("eligible", "issued", "decision_required"),
            ("cleared", "suppressed", "cleared"),
            ("unavailable", "deferred", "unavailable"),
            ("pending_update", "deferred", "pending_update"),
            ("resolved", "suppressed", "resolved"),
        ]:
            with self.subTest(state=state):
                obs = replace(self.good, source=state)
                self.assertEqual(decide(obs), (phase, reason))

    def test_defer_is_reversible_but_clear_is_final(self):
        for state in ("unavailable", "cleared"):
            d = dict(self.item)
            transition(d, decide(replace(self.good, source=state)), 1)
            transition(d, decide(self.good), 2)
            self.assertEqual(d["issued_at"], None if state == "cleared" else 2)
            if state == "unavailable":
                self.assertEqual(d["last_deferred"], "unavailable")

    def test_recheck_and_replay(self):
        transition(self.item, decide(self.good), 11)
        snapshot = self.item.copy()
        transition(self.item, decide(self.good), 13)
        self.assertEqual(self.item, snapshot)
        transition(self.item, decide(replace(self.good, assigned=False)), 15)
        transition(self.item, decide(self.good), 18)
        self.assertEqual(self.item["issued_at"], 11)
        self.assertEqual(self.item["reason"], "reassigned")
        self.assertEqual(self.item["phase"], "suppressed")

    def test_missing_authority(self):
        for flag in ("authorized", "assigned", "consent", "intact"):
            self.assertNotEqual(
                decide(replace(self.good, **{flag: False}))[0], "issued"
            )
        self.assertEqual(decide(replace(self.good, source="unknown"))[0], "deferred")

    def test_identity(self):
        parts = ["atlas", "goal", "run", "opening", "bea", 1, "proposal"]
        for i in range(len(parts)):
            mod = parts.copy()
            mod[i] = "changed"
            self.assertNotEqual(issue_id(*parts), issue_id(*mod))
