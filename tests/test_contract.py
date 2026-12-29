# SPDX-License-Identifier: Apache-2.0
"""Offline conformance, license gates and fail-closed diagnostic checks."""

from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from relay.contracts import ROOT, Problem, fingerprint, GRANTS
from shared import contract, openshell
from tools.check_profile import PROFILE, verify


class Protocol(unittest.TestCase):
    def test_all_operations_in_checked_spec(self):
        spec = json.loads((ROOT / "docs/openapi.json").read_text())
        self.assertEqual(spec, contract.spec())
        self.assertEqual(len(spec["paths"]), len(contract.ROUTES))
        self.assertEqual(len({r[2] for r in contract.ROUTES}), len(contract.ROUTES))
        for method, route, op, grant, required, optional in contract.ROUTES:
            self.assertIn(grant, GRANTS["lead"])
            entry = spec["paths"]["/api/v1/" + route][method.lower()]
            self.assertEqual(entry["operationId"], op)
            parts = ["1" if part.startswith("{") else part for part in route.split("/")]
            body = dict.fromkeys(required.split(), "1")
            self.assertEqual(contract.resolve(method, parts, body), (op, grant))
            with self.assertRaises(Problem):
                contract.resolve(method, parts, dict(body, role="lead"))
            if method == "POST":
                schema = entry["requestBody"]["content"]["application/json"]["schema"]
                self.assertEqual(set(schema["properties"]), set((required + " " + optional).split()))
                self.assertEqual(schema.get("required", []), required.split())
                if required:
                    with self.assertRaises(Problem):
                        contract.resolve(method, parts, {})

    def test_no_hidden_routes(self):
        for method, route, status in (
            ("GET", ["board", "x"], 404),
            ("POST", ["board"], 405),
            ("GET", ["work", ""], 404),
            ("POST", ["work", "1", "exec"], 404),
        ):
            with self.assertRaises(Problem) as caught:
                contract.resolve(method, route, {})
            self.assertEqual(caught.exception.status, status)

    @unittest.skipUnless(os.getenv("RELAY_TEST_SHARED") == "1", "Needs shared lock")
    def test_local_rejects_remote_hosts(self):
        from shared import runtime

        with patch.dict(os.environ, {"RELAY_PG_HOST": "other"}, clear=True):
            with self.assertRaises(Problem):
                runtime.service_host("PG")
            self.assertFalse(runtime.db_tls())
            self.assertFalse(runtime.engine_tls())
            self.assertEqual(runtime.server_options(), {"host": "127.0.0.1"})

    @unittest.skipUnless(os.getenv("RELAY_TEST_SHARED") == "1", "Needs shared lock")
    def test_cluster_pins_services_and_secrets(self):
        from shared import runtime, config

        with (
            tempfile.TemporaryDirectory() as td,
            patch.dict(
                os.environ,
                {
                    "RELAY_DEPLOYMENT": "kubernetes",
                    "RELAY_API_HOST": "relay-api.relay.svc.cluster.local",
                    "RELAY_PG_HOST": "example.com",
                    "RELAY_TEMPORAL_HOST": "temporal.test.svc.cluster.local",
                },
                clear=True,
            ),
            patch.object(runtime, "MOUNT", Path(td)),
        ):
            config.profile()
            self.assertEqual(runtime.hosts(8765), ["relay-api.relay.svc.cluster.local:8765"])
            with self.assertRaises(Problem):
                runtime.service_host("PG")
            with self.assertRaises(FileNotFoundError):
                runtime.server_options()
            for key in ("temporal-client.crt", "temporal-client.key", "temporal-ca.crt"):
                f = Path(td) / key
                f.write_bytes(b"synthetic")
                f.chmod(0o440)
            self.assertEqual(runtime.engine_tls().client_cert, b"synthetic")
            f.chmod(0o444)
            with self.assertRaises(Problem):
                runtime.engine_tls()
            (Path(td) / "api.key").symlink_to(ROOT / "LICENSE")
            with self.assertRaises(Problem):
                runtime.mounted("api.key")
            for extra in (
                {"RELAY_PROVIDER": "dsh"},
                {"RELAY_PROBE": "openshell-0.1.14"},
                {"RELAY_EXECUTION": "live"},
                {"RELAY_MCP": "maybe"},
            ):
                with patch.dict(os.environ, extra), self.assertRaises(Problem):
                    config.profile()


class Diagnostic(unittest.TestCase):
    def test_pins_and_default_off(self):
        self.assertEqual(openshell.sha(openshell.POLICY.read_bytes()), openshell.POLICY_HASH)
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(Problem):
            openshell.pins()
        with patch.dict(
            os.environ,
            dict(
                RELAY_PROBE="openshell-0.1.14",
                RELAY_PROBE_EFFECTIVE_SHA256="a" * 64,
                RELAY_PROBE_IMAGE="outside.invalid/img:latest",
            ),
            clear=True,
        ):
            with self.assertRaises(Problem):
                openshell.pins()
            os.environ["RELAY_PROBE_IMAGE"] = "site.internal/probe@sha256:" + "c" * 64
            self.assertEqual(openshell.pins()["workspace"], openshell.WORKSPACE)

    def test_complete_exact_ownership(self):
        claim = dict(name="relay-id", owner="id", input_sha="b" * 64)
        item = dict(
            name="relay-id",
            id="unique",
            workspace=openshell.WORKSPACE,
            labels={"relay-claim": "id", "relay-scope": "b" * 32},
        )
        page = dict(next_page_token="", sandboxes=[item])
        self.assertEqual(openshell.ownership(page, claim), item)
        self.assertIsNone(openshell.ownership(dict(page, sandboxes=[]), claim))
        for other in (
            dict(page, next_page_token="next"),
            dict(page, sandboxes=[item, item]),
            {},
            dict(page, sandboxes=[dict(item, labels={})]),
            dict(page, sandboxes=[dict(item, workspace="harbor")]),
            dict(page, sandboxes=[dict(item, name="different")]),
        ):
            with self.assertRaises(Problem):
                openshell.ownership(other, claim)

    def test_policy_requires_effective_deny(self):
        policy = dict(network_policies={}, version=1)
        claim = dict(name="relay-id", pins=dict(effective=fingerprint(policy)))
        payload = dict(
            scope="sandbox",
            sandbox=claim["name"],
            status="effective",
            policy_source="sandbox",
            policy=policy,
        )
        self.assertEqual(openshell.verify_policy(payload, claim), fingerprint(policy))
        for override in (
            dict(policy_source="global"),
            dict(policy={}),
            dict(scope="global"),
            dict(status="pending"),
            dict(sandbox="other"),
            dict(policy=dict(policy, version=2)),
        ):
            with self.assertRaises(Problem):
                openshell.verify_policy(dict(payload, **override), claim)
        for key in ("networkPolicies", "network_policies"):
            policy[key] = {"wide": True}
            claim["pins"]["effective"] = fingerprint(policy)
            with self.assertRaises(Problem):
                openshell.verify_policy(payload, claim)


class Profile(unittest.TestCase):
    def test_inventory_refuses_tampering(self):
        data = json.loads(PROFILE.read_text())
        verify(data)
        for field, val in (
            ("spdx", "NOASSERTION"),
            ("spdx", "MPL-2.0"),
            ("version", "1.0.0"),
            ("sha256", "f" * 64),
            ("license_files_sha256", {}),
        ):
            broken = deepcopy(data)
            broken["distributions"][0][field] = val
            with self.assertRaises(ValueError):
                verify(broken)
        data["distributions"].append({"package": "extra"})
        with self.assertRaises(ValueError):
            verify(data)

    def test_lock_change_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "requirements-shared.lock"
            path.write_text(
                (ROOT / path.name).read_text() + "--extra-index-url https://invalid.invalid\n"
            )
            with self.assertRaises(ValueError):
                verify(json.loads(PROFILE.read_text()), root=path.parent)
