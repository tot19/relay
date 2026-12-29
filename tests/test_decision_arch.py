# SPDX-License-Identifier: Apache-2.0
import unittest
from quality import architecture as gate


class DecisionArchitecture(unittest.TestCase):
    def test_decision_bypass(self):
        for path, attack, reason in [
            (
                "shared/helper.py",
                "from .decision_store import inbox as cache",
                "unscoped decision import",
            ),
            (
                "shared/helper.py",
                "dispatch_notice(pool,ref,tick)",
                "unscoped goal entry",
            ),
            ("shared/helper.py", "inbox(db,forged)", "unscoped goal entry"),
            ("shared/helper.py", "queue_item(g,w,f)", "unscoped goal entry"),
            (
                "shared/helper.py",
                "db.fetch('SELECT body FROM goal_watch')",
                "unscoped goal storage",
            ),
            (
                "shared/decision_store.py",
                "db.execute('DELETE FROM members')",
                "decision requires reviewed SELECT",
            ),
            (
                "shared/decision_store.py",
                "approve(work)",
                "no effect or implicit memory",
            ),
            ("shared/decision_rules.py", "import time", "impure decision import"),
            ("shared/decision_rules.py", "open('cached')", "impure decision call"),
        ]:
            with self.subTest(attack=attack):
                _, errors = gate.inspect(path, attack)
                self.assertTrue(any(reason in err for err in errors), errors)

    def test_changed_dispatch_or_read_requires_a_review(self):
        path = "shared/decision_store.py"
        original = gate.runtime()[path]
        sites, errors = gate.inspect(path, original)
        self.assertFalse(errors)
        for expr in [
            'if status == "issued":',
            'if state == "eligible":',
            'if not g or not g.get("attention") or g["run"] != tick["run"]:',
        ]:
            edited = original.replace(expr, "if True:")
            self.assertNotEqual(original, edited)
            changed, _ = gate.inspect(path, edited)
            self.assertTrue(gate.compare(changed, sites)[0])
