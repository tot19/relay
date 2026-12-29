# SPDX-License-Identifier: Apache-2.0
"""Targeted negative controls on the real validator with explicitly stubbed PG responses."""

import os, unittest, time
from unittest.mock import AsyncMock, patch
from shared.scope import WorkRef
from shared.goal_rules import reference, AGENT, POLICY
from relay.contracts import load_cases, fingerprint, EVIDENCE, Principal
from relay.evidence import snapshot
from relay.policy import fixed_note


@unittest.skipUnless(os.getenv("RELAY_TEST_SHARED") == "1", "requires shared SDK")
class DecisionProof(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from shared import decision_store as d
        from shared.decision_rules import queue_item

        self.d = d
        ref = self.ref = WorkRef("atlas", "RUN-" + "9" * 20)
        g = self.g = dict(
            team=ref.team,
            id=ref.work,
            goal_id=ref.watch_id,
            run="r",
            agent=AGENT,
            policy=POLICY,
            generation=1,
            owner="avi",
            version=1,
            decision_owner="bea",
            threshold=10,
        )
        w = self.w = dict(
            id=ref.work,
            team=ref.team,
            requester="avi",
            ticket="INC123",
            goal="check",
            rev=1,
            version=3,
            status="approval",
            written=False,
        )
        self.raw = raw = snapshot(load_cases()["pool"], w["ticket"], 1)
        r = w["result"] = dict(
            decision="propose",
            refs=list(EVIDENCE),
            note=fixed_note(raw),
            attempt_id="t1",
        )
        r["manifest"] = d.manifest(w, r, raw)
        src = self.src = dict(rev=1, captured=time.time(), digest=fingerprint(raw))
        f = dict(
            source=src,
            generation=1,
            cycle=1,
            version=1,
            key=reference(g),
            threshold=10,
            at=src["captured"],
        )
        g["findings"] = [f]
        self.item = queue_item(g, w, f)

    async def observe(
        self, w, expected, src=None, journal=(0, 0), item=None, pending=False
    ):
        db = AsyncMock()
        db.fetchval.side_effect = [w, pending]
        db.fetchrow.return_value = journal
        with patch.object(
            self.d, "source", AsyncMock(return_value=(src or self.src, self.raw))
        ):
            value = await self.d.evidence_state(db, self.ref, self.g, item or self.item)
        self.assertEqual(value, expected)

    async def test_missing_current_authority_and_order(self):
        w = self.w
        await self.observe(w, "eligible")
        await self.observe(None, "unavailable")
        await self.observe(dict(w, team="harbor"), "unavailable")
        await self.observe(w, "pending_update", pending=True)
        await self.observe(dict(w, written=True), "resolved")
        await self.observe(dict(w, version=2), "unavailable")
        await self.observe(dict(w, version=6), "unavailable", journal=(2, 2))
        await self.observe(dict(w, version=6), "decision_changed", journal=(3, 2))
        await self.observe(dict(w, version=6), "eligible", journal=(3, 3))
        await self.observe(dict(w, goal="amended"), "decision_changed")
        await self.observe(dict(w, requester="bea"), "decision_changed")
        await self.observe(dict(w, status="review"), "decision_changed")
        await self.observe(w, "superseded", src=dict(self.src, rev=2))
        await self.observe(w, "unavailable", src=dict(self.src, digest="bad"))
        await self.observe(w, "stale", src=dict(self.src, captured=time.time() - 950))

    async def test_malformed_proposal(self):
        for k, v in [
            ("decision", "hold"),
            ("note", "changed"),
            ("refs", []),
            ("manifest", "mismatch"),
            ("attempt_id", None),
        ]:
            await self.observe(
                dict(self.w, result=dict(self.w["result"], **{k: v})), "unavailable"
            )
        await self.observe(dict(self.w, result={"decision": "propose"}), "unavailable")
        await self.observe(
            self.w, "decision_changed", item=dict(self.item, proposal="bad")
        )

    async def test_missing_finding_expires_or_defers(self):
        db = AsyncMock()
        db.fetch.return_value = [dict(body=dict(self.g, attention=[]))]
        self.assertEqual(
            await self.d.inbox(db, Principal("atlas", "bea", "lead")), dict(notices=[])
        )
        with (
            patch.object(self.d, "active_role", AsyncMock(return_value=True)),
            patch.object(self.d, "live", AsyncMock(return_value=True)),
        ):
            for g in [
                dict(self.g, findings=[]),
                dict(self.g, team="harbor"),
                dict(self.g, threshold=8),
                dict(self.g, run="foreign"),
            ]:
                self.assertEqual(
                    await self.d.decision(db, self.ref, g, self.item),
                    ("deferred", "proof_unavailable"),
                )
            self.assertEqual(
                await self.d.decision(db, self.ref, dict(self.g, version=2), self.item),
                ("deferred", "consent_unavailable"),
            )
            self.assertEqual(
                await self.d.decision(
                    db, self.ref, dict(self.g, decision_owner="other"), self.item
                ),
                ("suppressed", "reassigned"),
            )
        db.fetchval.assert_not_awaited()


@unittest.skipUnless(
    os.getenv("RELAY_TEST_SHARED") == "1" and os.getenv("RELAY_TEST_MCP") == "1",
    "requires shared and MCP profiles",
)
class DecisionTransport(unittest.IsolatedAsyncioTestCase):
    """Real SDK over in-process HTTP, with only identity storage and operations stubbed."""

    async def test_explicit_assignment_payload_and_safe_failure(self):
        import httpx
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client
        from shared.public_mcp import Endpoint
        from types import SimpleNamespace

        principal = Principal("atlas", "avi", "operator")
        ops = SimpleNamespace(pool=object(), call=AsyncMock(return_value={"version": 2}))
        endpoint = Endpoint(ops, ["127.0.0.1"], "http")
        host = "http://127.0.0.1/mcp"
        who = AsyncMock(return_value=principal)
        with patch("shared.api.authenticate", who):
            async with (
                endpoint.server.session_manager.run(),
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=endpoint),
                    headers={"Authorization": "Bearer disposable"},
                    trust_env=False,
                ) as http,
                streamable_http_client(host, http_client=http, terminate_on_close=False) as (rx, tx, _),
                ClientSession(rx, tx) as sdk,
            ):
                await sdk.initialize()
                wid = "RUN-" + "B" * 20
                for op, fields in (
                    ("assign", {"decision_owner": "bea"}),
                    ("steer", {"threshold": 11}),
                    ("pause", {}),
                ):
                    cmd = dict(operation=op, version=1, event_id="case-" + op, **fields)
                    r = await sdk.call_tool("control_goal", arguments=dict(cmd, work_id=wid))
                    self.assertFalse(r.isError)
                    ops.call.assert_awaited_with(principal, "POST", ["goals", wid, "control"], cmd)
                ops.call.side_effect = RuntimeError("sensitive detail")
                r = await sdk.call_tool("list_decisions", arguments={})
                self.assertTrue(r.isError)
                ops.call.assert_awaited_with(principal, "GET", ["decisions"], {})
                self.assertIn("unavailable", r.content[0].text)
                self.assertNotIn("sensitive detail", r.content[0].text)
                who.assert_awaited_with(ops.pool, "disposable", None)
