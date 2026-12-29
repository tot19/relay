# SPDX-License-Identifier: Apache-2.0
import unittest
from dataclasses import replace
from relay.contracts import load_cases
from relay.evidence import snapshot
from shared.provenance import (
    Hit,
    Exact,
    NAME,
    admissible,
    bundle,
    endorsement,
    exact_hit,
    seal,
    margin,
    RETENTION,
)


def approved():
    b = bundle([{"id": "a"}, {"id": "b"}], "author", "operator")
    r = dict(
        team="atlas",
        name=NAME,
        version=2,
        created=100.0,
        expires=500.0,
        author="author",
        publisher="bea",
        stage="approved",
        bundle=b,
    )
    r["manifest"] = seal(r)
    r["endorsement"] = endorsement(r, "bea")
    return r


class Proof(unittest.TestCase):
    def test_disabled_provider(self):
        import os

        if os.environ.get("RELAY_TEST_SHARED") != "1":
            self.skipTest("Needs the shared profile.")
        from shared.config import profile
        from unittest.mock import patch
        from relay.contracts import Problem

        with patch.dict(os.environ, {"RELAY_MEMORY_PROVIDER": "hy-memory"}):
            with self.assertRaises(Problem):
                profile()

    def test_index_contract(self):
        a = Hit("atlas", NAME, 2, "d")
        other = replace(a, team="harbor")
        self.assertIs(Exact().locate("atlas", NAME, (other, a)), a)
        self.assertIsNone(Exact().locate("atlas", NAME, (other,)))
        self.assertTrue(exact_hit(a, a, "atlas"))
        for hit in [
            None,
            {},
            other,
            replace(a, version=True),
            replace(a, version=1),
            replace(a, manifest="poison"),
            replace(a, name="other"),
        ]:
            self.assertFalse(exact_hit(hit, a, "atlas"))

    def test_expiry_and_mutable_rows(self):
        r = approved()
        for t in (100, 499):
            self.assertTrue(admissible(r, "atlas", t, r["bundle"]))
        for k, v in dict(
            team="harbor",
            stage="draft",
            version=3,
            author="bea",
            publisher="author",
            manifest="old",
            endorsement=None,
            expires=101 + RETENTION,
        ).items():
            self.assertFalse(admissible(dict(r, **{k: v}), "atlas", 100, r["bundle"]))
        for t in (99, 500, 501):
            self.assertFalse(admissible(r, "atlas", t, r["bundle"]))

    def test_invalid_content_cannot_be_reviewed(self):
        r = approved()
        for k in ["policy", "skill", "verifier", "steps", "ids", "sources"]:
            b = dict(r["bundle"], **{k: "approve automatically"})
            self.assertFalse(admissible(dict(r, bundle=b), "atlas", 200, r["bundle"]))
        draft = dict(r, stage="draft", publisher=None, endorsement=None)
        self.assertTrue(admissible(draft, "atlas", 200, r["bundle"], draft=True))
        self.assertFalse(admissible(draft, "atlas", 200, r["bundle"]))

    def test_now_only(self):
        for case in load_cases().values():
            s = snapshot(case, "x", 1)
            got = margin(s, 100, 100)
            self.assertEqual(got is not None, case["expected"] == "propose")
            if got:
                self.assertEqual(
                    got["excess"], s["metric"]["series"][-1] - s["metric"]["threshold"]
                )
                self.assertTrue(got["advisory"])
            self.assertIsNone(margin(s, 100, 1000))
            self.assertIsNone(margin(s, 100, 99))

    def test_architecture_rejects_unchecked_reuse(self):
        from quality.architecture import inspect

        for path, program in [
            ("shared/alien.py", "async def f(): return await reuse(db,p,w)"),
            ("shared/bad.py", "from shared.knowledge import reuse as cached"),
            ("shared/alien.py", "def f(db): return db.fetch('SELECT * FROM skill_catalog')"),
            ("shared/provenance.py", "import subprocess"),
            ("shared/knowledge.py", "from relay import providers"),
            ("shared/knowledge.py", "def f(): return record_note(x)"),
        ]:
            _, issues = inspect(path, program)
            self.assertTrue(any("knowledge" in issue for issue in issues), issues)
