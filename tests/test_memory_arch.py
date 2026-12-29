# SPDX-License-Identifier: Apache-2.0
import unittest, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quality import architecture as gate


class MemoryBoundary(unittest.TestCase):
    def test_no_alternate_observation_port(self):
        for bad in (
            "from shared.experience import recall",
            "from shared import experience as memory",
            "import shared.experience",
            's="DELETE FROM memory_events"',
            "async def leaked(): await provider.capture_review()",
            "remember(ctx,p,v)",
            "db.recall()",
        ):
            with self.subTest(bad=bad):
                _, errors = gate.inspect("shared/views.py", bad)
                self.assertTrue(any("unscoped experience" in e for e in errors))

    def test_no_provider_in_storage(self):
        code = gate.runtime()["shared/experience.py"]
        for bad in (
            "import socket",
            "from relay.providers import dsh",
            "from shared import inference",
        ):
            _, errors = gate.inspect("shared/experience.py", bad + "\n" + code)
            self.assertTrue(any("unsafe experience" in e for e in errors))
