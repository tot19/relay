# SPDX-License-Identifier: Apache-2.0
import hashlib
import http.client
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from relay.api import make_server
from relay.contracts import ROOT, Principal
from relay.service import Lab


class PortTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        opts = patch.dict(
            os.environ,
            {
                "RELAY_HOME": str(self.home),
                "RELAY_PROVIDER": "rules",
                "RELAY_TOOLS": "direct",
                "RELAY_ACCESS_FILE": "",
            },
        )
        opts.start()
        os.environ.pop("RELAY_ACCESS_FILE", None)
        self.addCleanup(opts.stop)
        self.lab = Lab()
        self.server = make_server(self.lab, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.03,), daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def cli(self, *args):
        run = subprocess.run(
            [sys.executable, "-S", str(ROOT / "lab.py"), *args],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        return json.loads(run.stdout)

    def api(self, path, data=None, team="atlas", expect=200, **headers):
        client = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        headers = {
            "X-Relay-Team": team,
            "Content-Type": "application/json",
            "X-Relay-Client": "1",
            **headers,
        }
        try:
            client.request(
                "GET" if data is None else "POST",
                path,
                None if data is None else json.dumps(data),
                headers,
            )
            res = client.getresponse()
            body = json.loads(res.read())
            self.assertEqual(res.status, expect, body)
            return body
        finally:
            client.close()

    def test_cli_api_handoff_both_directions(self):
        signal = self.cli("signal", "pool", "--incident", "BP-11", "--event-id", "ev-11", "--defer")
        self.assertEqual(signal["status"], "queued")
        self.assertEqual(self.cli("recover")["processed"], 1)
        path = "/api/work/" + signal["id"]
        self.assertEqual(self.api(path)["status"], "approval")
        self.assertEqual(self.api(path + "/evidence/1/metric")["body"]["series"][-1], 96)
        self.api(path + "/approve", {"rev": 1})
        self.api(path + "/approve", {"rev": 1})
        self.assertEqual(len(self.cli("show", signal["id"])["notes"]), 1)
        review = self.cli("review", signal["id"], "accept", "--rev", "1", "--seconds", "35")
        self.assertEqual(review["status"], "closed")
        self.assertEqual(self.api("/api/board")["ledger"]["accepted"], 1)
        req = self.api("/api/requests", {"case": "old", "goal": "Check age."})
        self.assertEqual(self.cli("show", req["id"])["result"]["decision"], "hold")
        self.assertEqual(self.api("/api/eval", {"trials": 2})["candidate"]["total"], 12)
        self.assertEqual(self.api("/health"), {"status": "ok"})

    def test_host_origin_and_input_validation(self):
        for hdr in (
            {"Host": "other.example"},
            {"Origin": "https://foreign.example"},
            {"X-Relay-Client": "0"},
        ):
            self.api("/api/signals", {"case": "pool"}, expect=403, **hdr)
        self.api("/api/signals", {"case": "pool", "team": "atlas"}, expect=400)
        self.api("/api/requests", {"case": "pool", "goal": None}, expect=400)
        self.api("/api/signals", {"case": "pool", "seq": True}, expect=400)
        self.api("/api/eval", {"trials": 100}, expect=400)
        self.api("/api/signals", {"case": "unknown"}, expect=404)
        self.api("/api/signals", {"case": "pool", "event_id": "a" * 17000}, expect=413)
        self.api("/../lab.py", expect=404)
        self.assertEqual(len(self.api("/api/board")["work"]), 0)

    def test_bearer_team_binding_and_role(self):
        wid = self.lab.intake(Principal("atlas"), "pool")["id"]
        path = "/api/work/" + wid
        key = secrets.token_urlsafe()
        file = self.home / "access.json"
        file.write_text(
            json.dumps(
                [
                    {
                        "actor": "avery",
                        "team": "atlas",
                        "role": "viewer",
                        "sha256": hashlib.sha256(key.encode()).hexdigest(),
                    }
                ]
            )
        )
        file.chmod(0o600)
        os.environ["RELAY_ACCESS_FILE"] = str(file)
        self.api("/api/board", expect=401)
        self.api("/api/board", Authorization="Bearer invalid", expect=401)
        auth = {"Authorization": "Bearer " + key}
        self.assertEqual(self.api("/api/board", **auth)["teams"], ["atlas"])
        self.api("/api/board", team="harbor", expect=403, **auth)
        self.api(path + "/approve", {"rev": 1}, expect=403, **auth)
        self.api("/api/signals", {"case": "pool"}, expect=403, **auth)
        self.assertEqual(self.api(path, **auth)["notes"], [])
        file.write_text("[]")
        self.api(path, expect=401, **auth)

    def test_reset_is_explicit_and_scoped(self):
        self.cli("seed")
        self.cli("ask", "settlement", "Check severity")
        self.assertEqual(len(self.cli("list")["work"]), 8)
        self.cli("reset", "--confirm", "erase-lab")
        self.assertEqual(len(self.cli("list")["work"]), 7)
