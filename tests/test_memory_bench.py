# SPDX-License-Identifier: Apache-2.0
"""Every control must be rejected even if an invented answer would have helped."""

import json, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "bench")]
from locator import contract, validate
from score import controls
from shared.experience import TOPICS
from reader import ask
from unittest.mock import patch


class BenchmarkChecks(unittest.TestCase):
    def test_locator(self):
        rows = [
            (
                None
                if x["op"] == "missing"
                else {k: v for k, v in x.items() if k != "op"}
            )
            for x in contract()
            if x["op"] in ("current", "missing")
        ]
        validate(rows)
        for i, bad in (
            (0, rows[4]),
            (1, rows[0]),
            (2, None),
            (3, rows[2]),
            (4, {**rows[4], "approval": True}),
            (0, {**rows[0], "version": True}),
        ):
            with self.assertRaises(AssertionError):
                validate(rows[:i] + [bad] + rows[i + 1 :])

    def test_execution(self):
        controls()
        if not __import__("os").getenv("RELAY_TEST_SHARED") == "1":
            return
        from episodes import gold, SEEDS

        for seed in SEEDS:
            for j in range(len(TOPICS)):
                stream = list(gold(seed, j))
                assert len(stream) == 24
                for i, kind, value, live, _ in stream:
                    if kind == "repeat":
                        self.assertIsNone(live)
                        self.assertEqual(value, "ABCD"[stream[i - 1][4]])

    @patch("reader.http.client.HTTPConnection")
    def test_blind(self, mock):
        client = mock.return_value
        client.getresponse.return_value.status = 429
        args = dict(
            family="demo",
            packet={"none": [], "oracle": [["demo", "canary"]]},
            live=None,
            gold="trap",
        )
        self.assertIsNone(ask(8080, "m", args, "none")["answer"])
        body = client.request.call_args.args[2]
        self.assertNotIn("canary", body)
        self.assertNotIn("trap", body)
        self.assertEqual(client.request.call_count, 1)

    def test_distractors(self):
        rows = json.loads((ROOT / "bench/schedules.json").read_bytes())
        self.assertEqual(len(rows), 24)
        self.assertEqual(
            [x["positions"] for x in rows[::2]], [x["positions"] for x in rows[1::2]]
        )
