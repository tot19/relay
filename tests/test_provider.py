# SPDX-License-Identifier: Apache-2.0
"""Operator policy, vendor serialization, streaming and negative controls."""

import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
from hashlib import sha256
import unittest, sys, asyncio

sys.path.insert(0, str(Path(__file__).resolve().parent))
from relay import routing, streams
from relay.contracts import Problem
from provider_double import intercepted, frames

WORK = "RUN-" + "A" * 20


def rule(name="openai", team="atlas", timeout=8):
    provider = {
        "openai": dict(model="gpt-4.1-mini"),
        "bedrock": dict(model="amazon.nova-pro-v1:0", region="us-east-1"),
        "compatible": dict(model="fixture", port=30000),
    }[name]
    return dict(
        team=team,
        agent=routing.AGENT,
        provider=name,
        timeout=timeout,
        retries=1,
        **provider,
    )


def config(root, rules):
    data = json.dumps(rules).encode()
    file = root / "routes.json"
    file.write_bytes(data)
    file.chmod(0o600)
    key = root / "atlas.openai"
    key.write_text("private-test-value-" + "x" * 14)
    key.chmod(0o600)
    return dict(
        RELAY_PROVIDER="routed",
        RELAY_ROUTE_FILE=str(file),
        RELAY_ROUTE_SHA256=sha256(data).hexdigest(),
        RELAY_CLOUD_APPROVAL=sha256(data).hexdigest(),
        RELAY_OPENAI_KEY_DIR=str(root),
        AWS_ACCESS_KEY_ID="FAKE" + "X" * 16,
        AWS_SECRET_ACCESS_KEY="test-only-" + "x" * 32,
        AWS_SESSION_TOKEN="synthetic-session",
        AWS_EC2_METADATA_DISABLED="true",
    )


class Contract(unittest.TestCase):
    def test_reject_bad_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            for fields in [
                dict(endpoint="https://not-permitted.invalid"),
                dict(team="third"),
                dict(agent="watch"),
                dict(model="../private"),
                dict(timeout=100),
                dict(retries=True),
                dict(model="wrong?"),
                dict(provider="hidden"),
            ]:
                with (
                    patch.dict(
                        os.environ,
                        config(Path(tmp), [dict(rule(), **fields)]),
                        clear=True,
                    ),
                    self.assertRaises(ValueError),
                ):
                    routing.bindings()
            for rows in [
                [rule(), rule()],
                [dict(rule("bedrock"), region="east.invalid")],
                [dict(rule("compatible"), port=8080)],
                [rule("bedrock"), rule("bedrock", "harbor")],
            ]:
                with (
                    patch.dict(os.environ, config(Path(tmp), rows), clear=True),
                    self.assertRaises(ValueError),
                ):
                    routing.bindings()
            with patch.dict(os.environ, config(Path(tmp), [rule()]), clear=True):
                for team, agent in [("atlas", "watch"), ("harbor", routing.AGENT)]:
                    with self.assertRaises(Problem):
                        routing.select(team, agent)
                os.environ.pop("RELAY_CLOUD_APPROVAL")
                with self.assertRaises(ValueError):
                    routing.bindings()

    def test_usage(self):
        self.assertIsNone(streams.usage(None, False))
        self.assertIsNone(streams.aggregate([None, None])["cost_usd"])
        for fields in [
            dict(prompt_tokens=True),
            dict(completion_tokens=-2),
            dict(total_tokens=11),
            dict(prompt_tokens_details=dict(cached_tokens=20)),
            dict(prompt_tokens_details=""),
        ]:
            with self.assertRaises(Problem):
                streams.usage(
                    dict(
                        {"prompt_tokens": 6, "completion_tokens": 3, "total_tokens": 9},
                        **fields,
                    ),
                    False,
                )
        a = streams.usage(
            dict(prompt_tokens=1, completion_tokens=2, total_tokens=3), False
        )
        self.assertIsNone(a["cached_read_tokens"])
        self.assertIsNone(streams.aggregate([None, a])["total_tokens"])

    def test_finish(self):
        for aws in (True, False):
            rows = list(frames(WORK, True, aws))
            if not aws:
                rows = [json.dumps(r) for r in rows] + ["[DONE]"]
            fn = streams.converse if aws else streams.chat
            self.assertEqual(len(fn(rows, WORK, True)["value"]), 3)
            for bad in [rows[:-2], rows + rows, rows[2:], rows[:1] + [{}] + rows[1:]]:
                with self.assertRaises((Problem, ValueError, KeyError, TypeError)):
                    fn(bad, WORK, True)
            with self.assertRaises(Problem):
                fn(rows, WORK, False)
            with self.assertRaises(Problem):
                fn(rows, WORK + "X", True)

    @unittest.skipUnless(os.getenv("RELAY_TEST_DSH") == "1", "optional runtime")
    def test_signed_clients(self):
        for vendor in ["openai", "bedrock"]:
            with (
                self.subTest(vendor=vendor),
                tempfile.TemporaryDirectory() as folder,
                patch.dict(
                    os.environ, config(Path(folder), [rule(vendor)]), clear=True
                ),
            ):
                item = dict(
                    provider=vendor,
                    team="atlas",
                    digest=os.environ["RELAY_ROUTE_SHA256"],
                    work=WORK,
                    proof=None,
                )
                plan = intercepted(item)
                self.assertIn("value", plan)
                self.assertEqual(plan["usage"]["total_tokens"], 70)
                self.assertEqual(
                    plan["usage"]["input_tokens"], 57 if vendor == "bedrock" else 55
                )
                final = intercepted(
                    dict(
                        item,
                        proof=dict(
                            calls=plan["value"],
                            records={
                                "metric": {"series": [1]},
                                "change": {},
                                "ticket": {},
                            },
                        ),
                    )
                )
                self.assertEqual(final["value"]["decision"], "propose")
                for mode in ("auth", "throttled"):
                    self.assertEqual(intercepted(item, mode), {"fault": mode})
                if vendor == "openai":
                    self.assertEqual(
                        intercepted(item, "redirect"), {"fault": "unavailable"}
                    )

    @unittest.skipUnless(os.getenv("RELAY_TEST_SHARED") == "1", "shared worker")
    def test_minimal_worker_child(self):
        from shared import inference

        for name in ("openai", "bedrock", "compatible"):
            with (
                tempfile.TemporaryDirectory() as folder,
                patch.dict(
                    os.environ,
                    dict(
                        config(Path(folder), [rule(name)]),
                        AWS_PROFILE="forbidden",
                        AWS_ENDPOINT_URL="never",
                        RELAY_GRANT="private",
                        HTTPS_PROXY="never",
                        OPENAI_API_KEY="ignored",
                        RELAY_DB_PASSWORD_FILE="secret",
                    ),
                    clear=True,
                ),
            ):
                route = routing.select("atlas", routing.AGENT)
                env = inference.environment(route, folder)
                self.assertFalse(
                    set(env)
                    & {
                        "RELAY_GRANT",
                        "RELAY_DB_PASSWORD_FILE",
                        "OPENAI_API_KEY",
                        "AWS_PROFILE",
                        "AWS_ENDPOINT_URL",
                        "HTTPS_PROXY",
                    }
                )
                self.assertEqual("RELAY_OPENAI_KEY_DIR" in env, name == "openai")
                self.assertEqual("AWS_SECRET_ACCESS_KEY" in env, name == "bedrock")
                self.assertEqual("RELAY_CLOUD_APPROVAL" in env, name != "compatible")
                self.assertFalse(
                    asyncio.run(
                        inference.permitted(None, {"team": "atlas"}, {}, object(), "a")
                    )
                )
                cmd = dict(team="atlas", model_policy="other")
                self.assertEqual(
                    asyncio.run(inference.run_investigator(None, cmd, {}, {}, "a")),
                    {"fault": "fenced"},
                )

    @unittest.skipUnless(os.getenv("RELAY_TEST_SHARED") == "1", "shared worker")
    def test_throttle_budget_and_ambiguous_completion(self):
        from unittest.mock import AsyncMock, MagicMock
        from shared import inference

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, config(Path(folder), [rule()]), clear=True),
        ):
            route = routing.select("atlas", routing.AGENT)
            for cause, attempts in (
                ("auth", 1),
                ("throttled", 2),
                ("unavailable", 1),
                ("invalid_or_interrupted", 1),
            ):
                start = MagicMock(returncode=0)
                start.wait = AsyncMock()
                start.communicate = AsyncMock(
                    return_value=(json.dumps({"fault": cause}).encode(), b"")
                )
                with patch.object(
                    asyncio, "create_subprocess_exec", AsyncMock(return_value=start)
                ) as launch:
                    with self.assertRaisesRegex(inference.ModelFailure, cause):
                        asyncio.run(inference.exchange(route, WORK, None, AsyncMock()))
                    self.assertEqual(launch.await_count, attempts)
                    self.assertEqual(start.wait.await_count, attempts)
            for err, fault in (
                (TimeoutError, "deadline"),
                (ValueError, "invalid_or_interrupted"),
            ):
                with patch.object(
                    inference, "investigate", AsyncMock(side_effect=err("SECRET"))
                ):
                    self.assertEqual(
                        asyncio.run(inference.run_investigator(None, {}, {}, {}, "a")),
                        {"fault": fault},
                    )
