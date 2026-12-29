# SPDX-License-Identifier: Apache-2.0
"""Behavioral controls for the verifier. No external dependencies."""

import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from quality import architecture as gate, guard


class ArchitectureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.live = gate.runtime()
        cls.reviewed = (ROOT / "quality/golden.txt").read_text().splitlines()

    def test_current_tree(self):
        sites, errors = gate.scan(self.live)
        self.assertEqual(errors, [])
        self.assertEqual(gate.compare(sites, self.reviewed)[0], [])
        self.assertGreater(len(sites), 200)

    def test_clean_helper_and_offset(self):
        self.assertEqual(
            gate.inspect("shared/helper.py", "def name(x): return x.lower()"), ([], [])
        )
        p = "shared/commands.py"
        self.assertEqual(
            gate.inspect(p, self.live[p]), gate.inspect(p, "\n# harmless\n" + self.live[p])
        )

    def test_negative_programs(self):
        for mutant in (
            "import urllib.request as req\nreq.urlopen(url)",
            "from http.client import HTTPConnection as C\nC(host)",
            "import subprocess as s\ns.run(command)",
            "from os import system as call\ncall(cmd)",
            "import asyncio as a\na.create_subprocess_shell(txt)",
            "import socket as io\nio.socket()",
            "conn.execute(query)",
            "stmt=db.fetchrow",
            "query='DELETE FROM records'",
            "query='SELECT column,\\n another FROM records'",
            "getattr(db, verb)(query)",
            "from .commands import submit as write\nwrite(pool, client, forged)",
            "q.query(db, p, {}, 'POST', route, body)",
            "ops.call(p,method,route,body)",
            "from .commands import transmit as send\nsend(pool,client,forged)",
            "receipts.deliver(app,cmd,work)",
            "receipts.mirror(app,x)",
            "target_db()",
            "release(db,t,[])",
            "stamp(client,site,epoch)",
            "handle.signal(marker)",
            "claim(pool, team, False)",
            "gate.allowed(ping)",
            "workflow.execute_local_activity(name, payload)",
            "admission.turn(team, action)",
            "admission.slot(team, action)",
            "settle(pool, ticket, None)",
            "lookup(db, other, event)",
            "from anywhere import *",
            "importlib.import_module(adapter)",
            "client.start_workflow(w,id=raw)",
            "client.execute_update(Flow.command,x,id=event)",
            "ref=f'relay/{wid}'",
            "x='RUN-'+raw",
            "def f(:",
            "return 3",
            "x=1 # noqa: F401",
            "# type: ignore[misc]",
            "# relay-ignore",
            "x=1 # pragma: no cover",
            "# ruff: noqa",
            "# nosec",
        ):
            with self.subTest(mutant=mutant):
                sites, errors = gate.inspect("shared/helper.py", mutant)
                self.assertTrue(errors or gate.compare(sites, self.reviewed)[0])

    def test_forbidden_workflow_calls(self):
        for txt in [
            "import os",
            "from random import choice",
            "import time as t",
            "datetime.now()",
            "open(path)",
            "asyncio.gather(a,b)",
            "uuid.uuid4()",
            "x.read()",
            "workflow.unsafe.imports_passed_through()",
            "__import__('os')",
            "hash(i)",
        ]:
            with self.subTest(txt=txt):
                self.assertTrue(gate.inspect("shared/probe_flow.py", txt)[1])

    def test_critical_edits(self):
        changes = [
            ("knowledge", "or not exact_hit(", "or False and not exact_hit("),
            ("knowledge", 'note["actor"] == w["requester"]', "False"),
            ("provenance", "now < row", "now <= row"),
            ("checkpoint", 'cut["knowledge"] == authority["knowledge"]', "True"),
            ("views", 'p.actor != row["author"]', "True"),
            ("barrier", "AND revision=$2", ""),
            ("barrier", "FOR SHARE", ""),
            ("checkpoint", "cut == current", "True"),
            ("checkpoint", 'authority["generation"] > generation', "True"),
            ("checkpoint", "if not live:", "if False:"),
            ("checkpoint", "await release(app, target, revoked)", "pass"),
            ("receipts", "ON CONFLICT DO NOTHING", ""),
            ("deployment", "REJECT_DUPLICATE", "ALLOW_DUPLICATE"),
            ("deployment", "epoch, create=True", "epoch, create=False"),
            ("api", "p.require(grant)", "pass"),
            ("api", "p: Principal", "p"),
            ("api", "actor=p", "actor=None"),
            ("public_mcp", 'scope["relay_identity"]', 'scope["untrusted"]'),
            ("public_mcp", "await identity(self.ops.pool, request.headers)", "None"),
            ("commands", "id=workflow_id,", "id=wid,"),
            ("commands", "id=event,", "id='other',"),
            ("commands", "ref = WorkRef(team, wid)", "ref = other"),
            ("commands", 'member.require(GRANT[cmd["action"]])', "pass"),
            ("config", " AND active", ""),
            ("commands", "pending < capacity", "True"),
            ("commands", "admission or Admission()", "Admission()"),
            ("commands", "LEASE - 2", "90"),
            ("api", "lazy=True", "lazy=False"),
            ("api", 'headers["Retry-After"]', 'headers["unused"]'),
            ("delivery", "greatest(due_at,lease_until)", "due_at"),
            ("delivery", "delay(ticket.digest, ticket.epoch)", "0"),
            ("delivery", "attempts=0", "TRUE"),
            ("delivery", "await ping()", "True"),
            ("commands", "input_hash", "ignored"),
            ("delivery", "AND attempts=$4", ""),
            ("delivery", "lease_until>clock_timestamp()", "TRUE"),
            ("delivery", "FOR UPDATE SKIP LOCKED", ""),
            ("delivery", "AND actor=$3", ""),
            ("delivery", 'cmd["actor"] == row["actor"]', "True"),
            ("delivery", 'event_id=row["event_id"]', 'event_id=row["payload"]'),
            ("activities", 'cmd, "write", lock=True', 'cmd, "write", lock=False'),
            ("activities", 'prior["command_digest"]', 'cmd["digest"]'),
            ("authority", "FOR SHARE", ""),
            ("investigation", 'name == "admitted"', 'name == "record_note"'),
            ("investigation", "async with self.lock:", "if True:"),
            ("investigation", 'if not await activity("admitted", cmd):', "if False:"),
            ("scope", "{self.team}/", ""),
            ("probe_store", 'p.require("write")', "pass"),
            ("probe_store", "id=wid,", 'id="constant",'),
        ]
        for name, old, new in changes:
            with self.subTest(edit=old):
                p = "shared/" + name + ".py"
                self.assertIn(old, self.live[p])
                sites, errors = gate.inspect(p, self.live[p].replace(old, new, 1))
                self.assertTrue(errors or gate.compare(sites, self.reviewed)[0])

    def test_deadline_bypasses(self):
        for path, old, new in [
            ("relay/pacing.py", "if wait < remaining", "if True"),
            ("relay/pacing.py", "min(epoch, 4)", "epoch"),
            ("tools/client.py", "time.monotonic() >= deadline", "False"),
        ]:
            self.assertIn(old, self.live[path])
            sites, errors = gate.inspect(path, self.live[path].replace(old, new, 1))
            self.assertTrue(errors or gate.compare(sites, self.reviewed)[0])

    def test_absolute_identity_not_count(self):
        a = gate.inspect("shared/a.py", "def f(): db.execute(Q)")[0]
        self.assertEqual(gate.compare([], a), ([], a))
        self.assertEqual(gate.compare(a + a, a)[0], a)
        for path, text in [
            ("a", "def f(): db.execute(X)"),
            ("a", "def g(): db.execute(Q)"),
            ("b", "def f(): db.execute(Q)"),
        ]:
            b = gate.inspect("shared/" + path + ".py", text)[0]
            self.assertEqual(len(a), len(b))
            self.assertEqual(gate.compare(a, b), (a, b))

    def test_pin_and_golden_tamper(self):
        with TemporaryDirectory() as t:
            root = Path(t)
            q = root / "quality"
            q.mkdir()
            items = ["architecture.py", "golden.txt", "guard.py", "floors.json", "verify.py"]
            h = lambda b: hashlib.sha256(b).hexdigest()
            for name in items:
                (q / name).write_bytes(b"a")
            manifest = "".join(h(b"a") + "  quality/" + n + "\n" for n in items).encode()
            (q / "trust.sha256").write_bytes(manifest)
            (q / "PIN").write_text(h(manifest))
            ci = {"CI": "yes", "RELAY_GOLDEN_SHA256": h(manifest)}
            guard.verify(root, ci)
            with self.assertRaises(ValueError):
                guard.verify(root, {"CI": "yes"})
            (q / "golden.txt").write_bytes(b"extra")
            with self.assertRaises(ValueError):
                guard.verify(root, ci)
            altered = manifest + b"\n"
            (q / "trust.sha256").write_bytes(altered)
            with self.assertRaises(ValueError):
                guard.verify(root, ci)
            (q / "PIN").write_text(h(altered))
            with self.assertRaises(ValueError):
                guard.verify(root, ci)

    def test_floors_ratios_denominators(self):
        def check(a, b, c, d):
            return guard.coverage(
                {
                    "files": {
                        "a": {
                            "summary": dict(
                                covered_lines=a,
                                num_statements=b,
                                covered_branches=c,
                                num_branches=d,
                            )
                        }
                    }
                },
                {"a": [8, 10, 3, 4]},
            )

        check(8, 10, 3, 4)
        check(9, 11, 4, 5)
        for bad in [
            (7, 10, 3, 4),
            (8, 10, 2, 4),
            (8, 11, 3, 4),
            (8, 10, 3, 5),
            (8, 9, 3, 4),
            (8, 10, 3, 3),
        ]:
            with self.assertRaises(ValueError):
                check(*bad)
