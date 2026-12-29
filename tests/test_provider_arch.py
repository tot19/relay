# SPDX-License-Identifier: Apache-2.0
from quality import architecture as gate
import unittest


class ProviderBoundary(unittest.TestCase):
    def test_bypasses(self):
        for code in [
            "from botocore.session import Session",
            "from relay import model_wire",
            "from shared.inference import run_investigator as run",
            "x.converse_stream(modelId=m)",
            "run_investigator(None)",
        ]:
            self.assertTrue(gate.inspect("shared/helper.py", code)[1], code)
        self.assertTrue(gate.inspect("relay/streams.py", "import httpx")[1])
        self.assertTrue(gate.inspect("relay/model_wire.py", "approve(w)")[1])

    def test_semantic_drift(self):
        files = gate.runtime()
        for path, before, after in [
            ("shared/inference.py", "model_attempt IS NULL", "true"),
            ("shared/inference.py", "await guard()", "pass"),
            ("shared/inference.py", 'if route.provider == "bedrock":', "if True:"),
            ("relay/model_wire.py", "trust_env=False", "trust_env=True"),
            ("relay/model_wire.py", "follow_redirects=False", "follow_redirects=True"),
            (
                "relay/model_wire.py",
                '"total_max_attempts": 1',
                '"total_max_attempts": 4',
            ),
            ("relay/routing.py", "agent == row.agent", "True"),
            ("relay/streams.py", "stop == expected", "True"),
        ]:
            text = files[path]
            self.assertIn(before, text)
            baseline, errors = gate.inspect(path, text)
            self.assertFalse(errors)
            actual, errors = gate.inspect(path, text.replace(before, after))
            self.assertTrue(errors or gate.compare(actual, baseline)[0])
