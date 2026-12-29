# SPDX-License-Identifier: Apache-2.0
"""Local validation and denial tests. No external accounts or network dependencies."""

import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
from relay import session
from relay.contracts import identity, Principal, Problem
from relay.service import Lab


class Boundaries(unittest.TestCase):
    def test_access_mode_cannot_downgrade(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=True):
            with patch.dict(os.environ, RELAY_ACCESS_FILE="access.json"):
                Lab(folder)
            with self.assertRaises(Problem):
                Lab(folder)
            with patch.dict(os.environ, RELAY_ACCESS_FILE=""), self.assertRaises(Problem):
                Lab(folder)

    def test_ambiguous_or_public_access_file(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder) / "access.json"
            key = secrets.token_urlsafe()
            entry = dict(
                actor="a", team="atlas", role="viewer", sha256=hashlib.sha256(key.encode()).hexdigest()
            )
            with patch.dict(os.environ, RELAY_ACCESS_FILE=str(f)):
                f.write_text(json.dumps([entry, dict(entry, actor="b")]))
                f.chmod(0o600)
                with self.assertRaises(Problem):
                    identity("atlas", key)
                f.write_text(json.dumps([entry]))
                f.chmod(0o644)
                with self.assertRaises(Problem):
                    identity("atlas", key)

    def test_offline_recovery_cannot_enable_a_new_model(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, {"RELAY_TOOLS": "direct"}, clear=True),
        ):
            lab = Lab(folder)
            p = Principal("atlas")
            wid = lab.intake(p, "pool", defer=True)["id"]
            with (
                patch.dict(os.environ, RELAY_PROVIDER="local"),
                patch("relay.providers.local") as remote,
            ):
                lab.triage("atlas", wid)
                remote.assert_not_called()
                self.assertEqual(lab.show(p, wid)["result"]["provider"], "rules")

    @unittest.skipUnless(os.getenv("RELAY_TEST_SHARED") == "1", "Needs shared lock")
    def test_reject_unsafe_profiles(self):
        from shared.config import profile

        with patch.dict(os.environ, {}, clear=True):
            profile()
        for cfg in (
            dict(RELAY_AUTH="unknown"),
            dict(RELAY_AUTH="oidc"),
            dict(RELAY_ISSUER="other"),
            dict(RELAY_EXECUTION="shell"),
            dict(RELAY_PROFILE="cloud"),
            dict(RELAY_PROVIDER="hosted"),
            dict(RELAY_TOOLS="remote"),
            dict(
                RELAY_PROVIDER="local",
                RELAY_MODEL_URL="https://example.invalid/v1",
                RELAY_MODEL="fixture",
            ),
        ):
            with (
                self.subTest(config=cfg),
                patch.dict(os.environ, cfg, clear=True),
                self.assertRaises(Problem),
            ):
                profile()

    @unittest.skipUnless(os.getenv("RELAY_TEST_OIDC") == "1", "Needs OIDC and shared locks")
    def test_pinned_jwks_offline(self):
        from shared.config import oidc_subject
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pub = jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder) / "jwks"
            f.write_text(json.dumps({"keys": [dict(pub, kid="test")]}))
            now = int(time.time())
            claims = dict(
                sub="user-7", iss="https://id.example.invalid", iat=now, exp=now + 60, aud="relay"
            )

            def sign(kid="test", **params):
                return jwt.encode({**claims, **params}, key, algorithm="RS256", headers={"kid": kid})

            with patch.dict(
                os.environ, RELAY_JWKS=str(f), RELAY_ISSUER=claims["iss"], RELAY_AUDIENCE="relay"
            ):
                self.assertEqual(oidc_subject(sign()), "user-7")
                for token in (
                    sign(kid="unlisted"),
                    sign(iss="other"),
                    sign(exp=now - 1),
                    sign(aud="other"),
                    sign(sub=""),
                ):
                    with self.assertRaises(Problem):
                        oidc_subject(token)

    @unittest.skipUnless(os.getenv("RELAY_TEST_MCP") == "1", "Needs MCP lock")
    def test_scoped_http_capability(self):
        seen = []

        def probe(url, grant, name="read_metric", **args):
            port = urlsplit(url).port
            data = {
                "id": 1,
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {"name": name, "arguments": args},
            }
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
            try:
                c.request(
                    "POST",
                    "/mcp",
                    json.dumps(data),
                    {
                        "Authorization": grant,
                        "Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream",
                    },
                )
                r = c.getresponse()
                r.read()
                return r.status
            finally:
                c.close()

        with session.endpoint(
            "RUN-1", time.time() + 8, lambda *args: seen.append(args) or {"ok": True}
        ) as (url, key):
            self.assertEqual(probe(url, "Bearer invalid", work_id="RUN-1"), 403)
            self.assertEqual(probe(url, key, work_id="RUN-2"), 403)
            self.assertEqual(probe(url, key, work_id="RUN-1", other="atlas"), 403)
            self.assertEqual(probe(url, key, "write_ticket", work_id="RUN-1"), 403)
            self.assertEqual(probe(url, key, work_id="RUN-1"), 200)
            self.assertEqual(seen, [("RUN-1", "metric")])
        with session.endpoint("RUN-1", time.time() - 1, lambda *args: seen.append(args)) as (url, key):
            self.assertEqual(probe(url, key, work_id="RUN-1"), 403)
        self.assertEqual(len(seen), 1)
