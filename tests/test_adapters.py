# SPDX-License-Identifier: Apache-2.0
import asyncio
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from relay import evidence, providers
from relay.contracts import ROOT, Principal, Problem, load_cases
from relay.service import Lab


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.data = evidence.snapshot(load_cases()["pool"], "INC-12", 1)

    def test_local_endpoint_rejects_external_urls(self):
        for url in (
            "https://127.0.0.1:8001/v1",
            "http://example.org:81/v1",
            "http://user@127.0.0.1:9999/v1",
        ):
            with (
                patch.dict(os.environ, RELAY_MODEL_URL=url, RELAY_MODEL="fixture"),
                self.assertRaises(Problem),
            ):
                providers.local("RUN-1", "Test", self.data)

    def test_local_openai_shape_against_stub(self):
        captured = []

        class Stub(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                captured.append((self.path, body))
                message = json.dumps(
                    {"decision": "hold", "reason": "Route uncertain.", "refs": ["ticket"]}
                )
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": {"content": message}}]}).encode())

        with http.server.HTTPServer(("127.0.0.1", 0), Stub) as server:
            worker = threading.Thread(target=server.handle_request, daemon=True)
            worker.start()
            with patch.dict(
                os.environ,
                RELAY_MODEL_URL=f"http://127.0.0.1:{server.server_port}/v1",
                RELAY_MODEL="fixture",
            ):
                advice = providers.advise("local", "RUN-1", "Check routing.", self.data)
            worker.join(3)
        self.assertEqual(advice["decision"], "hold")
        self.assertEqual(captured[0][0], "/v1/chat/completions")
        self.assertNotIn("tools", captured[0][1])
        self.assertNotIn("expected", str(captured[0][1]))

    @unittest.skipUnless(os.getenv("RELAY_TEST_MCP") == "1", "Opt in with RELAY_TEST_MCP=1")
    def test_real_fastmcp_memory_transport(self):
        self.assertEqual(evidence.collect("RUN-1", self.data, "mcp"), self.data)

    @unittest.skipUnless(os.getenv("RELAY_TEST_MCP") == "1", "Opt in with RELAY_TEST_MCP=1")
    def test_real_fastmcp_stdio_discovery_and_denial(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def probe(folder):
            lab = Lab(folder)
            wid = lab.intake(Principal("atlas"), "pool", defer=True)["id"]
            foreign = lab.intake(Principal("harbor"), "pool", defer=True)["id"]
            params = StdioServerParameters(
                command=sys.executable,
                args=[str(ROOT / "lab.py"), "--team", "atlas", "mcp"],
                env={"RELAY_HOME": folder, "RELAY_TOOLS": "mcp"},
            )
            async with stdio_client(params) as streams:
                async with ClientSession(*streams) as session:
                    await session.initialize()
                    records = await evidence.discover_and_read(session, wid)
                    self.assertEqual(records["metric"], self.data["metric"])
                    denied = await session.call_tool("read_ticket", {"work_id": foreign})
                    self.assertTrue(denied.isError)
                    self.assertNotIn("checkout-api", str(denied))
                    denied = await session.call_tool("write_ticket", {"work_id": wid})
                    self.assertTrue(denied.isError)

        with tempfile.TemporaryDirectory() as folder:
            asyncio.run(asyncio.wait_for(probe(folder), timeout=30))

    @unittest.skipUnless(os.getenv("RELAY_TEST_DSH") == "1", "Opt in with RELAY_TEST_DSH=1")
    def test_pinned_dsh_turn(self):
        import time
        from relay import session

        packet = dict(id="RUN-A", attempt_id="TRY-1", goal="Check metric.", due=time.time() + 35)
        records, advice, trace = session.execute(packet, lambda: self.data)
        self.assertEqual(records, self.data)
        self.assertEqual(advice["decision"], "propose")
        self.assertEqual(len(trace["calls"]), 3)
