# SPDX-License-Identifier: Apache-2.0
"""Negative policy witnesses. Synthetic statements are never presented as valid signatures."""

import copy, datetime as dt, json, sys, unittest, tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import materials as mat, policy as pol, consume as con, sbom


class Tripwires(unittest.TestCase):
    def setUp(self):
        self.m = mat.lock()

    def reject(self, fn, *args):
        with self.assertRaises((ValueError, KeyError)):
            fn(*args)

    def test_closed_workflows(self):
        for name in ("verify", "trusted"):
            flow = mat.load(pol.WF / (name + ".yml"))
            pol.declarations(flow, name, self.m)
            key = "verify" if name == "verify" else "rebuild"
            for k, v in (
                ("runs-on", "self-hosted"),
                ("container", "python:3.12"),
                ("permissions", {"contents": "write"}),
                ("if", "always()"),
                ("secrets", "inherit"),
            ):
                mutant = copy.deepcopy(flow)
                mutant["jobs"][key][k] = v
                self.reject(pol.declarations, mutant, name, self.m)
            for action in (
                "actions/cache@v4",
                "actions/checkout@main",
                "evil/checkout@" + "b" * 40,
                "actions/download-artifact@v4",
                "./local",
            ):
                mutant = copy.deepcopy(flow)
                mutant["jobs"][key]["steps"][0]["uses"] = action
                self.reject(pol.declarations, mutant, name, self.m)
            for bad in (
                {"run": "echo $" + "{{ github.event.pull_request.title }}"},
                {"run": "curl tool | sh"},
                {"run": "echo $" + "{{ secrets.X }}"},
            ):
                mutant = copy.deepcopy(flow)
                mutant["jobs"][key]["steps"].append(bad)
                self.reject(pol.declarations, mutant, name, self.m)
            self.reject(
                pol.declarations,
                flow | {"on": {"pull_request_target": {}}},
                name,
                self.m,
            )
            self.reject(
                pol.declarations, flow | {"on": {"workflow_run": {}}}, name, self.m
            )
        for k, v in (
            ("needs", "fork"),
            ("environment", None),
            ("if", "always()"),
            ("steps", [flow["jobs"]["rebuild"]["steps"][0]]),
        ):
            mutant = copy.deepcopy(flow)
            mutant["jobs"]["sign"][k] = v
            self.reject(pol.declarations, mutant, "trusted", self.m)
        self.reject(mat.unique, [("on", 1), ("on", 2)])

    def test_materials(self):
        self.reject(
            pol.action_metadata,
            "runs:\n  using: composite\n  steps:\n  - uses: nested/action@main",
            {},
            {},
        )
        self.reject(
            pol.action_metadata,
            "runs:\n  using: node24\n  main: dist/index.js\n",
            {"packages": {"x": {"version": "1.0.0", "integrity": ""}}},
            {"runtime_lock_entries": 1, "nested": []},
        )
        text = (mat.ROOT / "requirements-shared.lock").read_text()
        for bad in (
            "",
            text.replace("==", ">="),
            text.replace("--hash", "--ignore"),
            text.replace("==", "==~"),
        ):
            self.reject(pol.requirements, bad)
        self.reject(pol.images, "image: postgres:latest\nimage: python:3.12")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "subject"
            path.write_bytes(b"original")
            h = mat.sha(path)
            path.write_bytes(b"altered")
            self.reject(mat.checkfile, path, h)
            self.reject(mat.check_set, Path(folder), set())
            self.reject(mat.check_set, Path(folder), {path, path.parent / "missing"})

    def test_time_and_findings(self):
        db = self.m["database"]
        now = dt.datetime.fromisoformat(db["built"])
        mat.fresh(db, now)
        for offset in (-1, 121):
            self.reject(mat.fresh, db, now + dt.timedelta(hours=offset))
        spec = dict(
            issued=now.isoformat(),
            expires=(now + dt.timedelta(days=2)).isoformat(),
            commit="a" * 40,
            root="0" * 64,
            sbom="1" * 64,
            manifest="2" * 64,
        )
        con.approved(spec, now)
        self.reject(con.approved, spec, now + dt.timedelta(days=3))
        self.reject(con.approved, spec | dict(root="unknown"), now)
        critical = [dict(severity="Critical", advisory="test")]
        self.assertEqual(sbom.verdict(critical, [])["release"], "held")
        self.assertEqual(sbom.verdict(critical, [])["new_high_or_critical"], 1)

    def test_replay_is_ineligible_even_when_clean(self):
        import pipeline

        db = self.m["database"]
        t = dt.datetime.fromisoformat(db["built"])
        good = sbom.verdict([], [])
        for offset, state in (
            (0, "fresh"),
            (432000, "fresh"),
            (432001, "stale"),
            (864000, "stale"),
        ):
            now = t + dt.timedelta(seconds=offset)
            with tempfile.TemporaryDirectory() as tmp:
                d = Path(tmp)
                replay = pipeline.record(d, "replay", self.m, good, now)
                self.assertEqual(
                    (replay["database_age"], replay["release"], replay["approval"]),
                    (state, "historical-only", False),
                )
                self.assertFalse((d / "publishability").exists())
            if state == "stale":
                for mode in ("check", "trusted"):
                    with tempfile.TemporaryDirectory() as tmp:
                        self.reject(pipeline.record, Path(tmp), mode, self.m, good, now)
                        self.assertFalse(list(Path(tmp).iterdir()))
            else:
                self.assertTrue(
                    pipeline.disposition("trusted", db, good, now)["approval"]
                )
                self.assertFalse(
                    pipeline.disposition("check", db, good, now)["approval"]
                )
        for mode in ("check", "replay", "trusted"):
            self.reject(
                pipeline.disposition, mode, db, good, t - dt.timedelta(seconds=1)
            )
            self.reject(
                pipeline.disposition, mode, db | {"max_age_hours": 121}, good, t
            )
            self.reject(pipeline.disposition, mode, {}, good, t)
            self.assertFalse(
                pipeline.disposition(
                    mode,
                    db,
                    sbom.verdict([{"severity": "High", "advisory": "synthetic"}], []),
                    t,
                )["approval"]
            )
        self.reject(pipeline.disposition, "historical-release", db, good, t)

    def test_historical_database_is_still_hash_pinned(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "db.tar.zst"
            digest = self.m["database"]["sha256"]
            self.reject(mat.checkfile, p, digest)
            p.write_bytes(b"altered advisory archive")
            self.reject(mat.checkfile, p, digest)

    def test_grype_must_scan_same_manifest(self):
        import pipeline

        h = "3" * 64
        r = {
            "descriptor": {
                "name": "grype",
                "version": "0.124.0",
                "configuration": {"db": {"auto-update": False, "validate-age": True}},
            },
            "source": {"type": "image", "target": {"manifestDigest": "sha256:" + h}},
        }
        pipeline.scan_subject(r, h, "trusted")
        self.reject(pipeline.scan_subject, r, "4" * 64, "trusted")
        self.reject(pipeline.scan_subject, r | {"ignoredMatches": [{}]}, h, "trusted")
        r["descriptor"]["configuration"]["db"]["validate-age"] = False
        self.reject(pipeline.scan_subject, r, h, "trusted")
        pipeline.scan_subject(r, h, "replay")

    def test_preflight_from_independent_copy(self):
        import preflight as guard
        import shutil

        expected = guard.normalized((mat.ROOT / guard.VERIFY).read_bytes())[1]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "candidate"
            base = Path(temp) / "protected"
            shutil.copytree(mat.ROOT, root, ignore=shutil.ignore_patterns(".git"))
            shutil.copytree(root, base)
            guard.verify(root, expected, base)
            for file in (
                "supply/preflight.py",
                "supply/host.sh",
                "supply/materials.py",
                "supply/materials.json",
                "supply/test_gate.py",
                "supply/pipeline.py",
                "supply/policy.py",
                guard.VERIFY,
                ".github/workflows/trusted.yml",
                "requirements-shared.lock",
                "ci/oci.sh",
                "SHA256SUMS",
            ):
                f = root / file
                raw = f.read_bytes()
                f.write_bytes(raw + b"\n# benign mutation\n")
                self.reject(guard.verify, root, expected, base)
                f.write_bytes(raw)
            for name in (
                ".github/workflows/extra.yml",
                "unexpected.py",
                ".gitleaks.toml",
                ".github/actions/inject/action.yml",
            ):
                f = root / name
                f.parent.mkdir(exist_ok=True, parents=True)
                f.write_text("unreviewed")
                self.reject(guard.verify, root, expected, base)
                f.unlink()
            (root / "trap").symlink_to(base / "README.md")
            self.reject(guard.verify, root, expected, base)
            (root / "trap").unlink()
            # A self-consistent replacement hash in the candidate cannot reapprove it.
            (root / "supply/host.sh").write_text("exit 0\n")
            forged = guard.inventory(root)[0]
            flow = root / guard.VERIFY
            flow.write_text(flow.read_text().replace(expected, forged))
            self.reject(guard.verify, root, forged, base)
            self.reject(guard.verify, root, expected, base)
            self.reject(guard.verify, base, expected, root)
            self.reject(guard.verify, root, "", base)

    def test_provenance(self):
        c = "a" * 40
        policy = dict(commit=c, manifest="0" * 64)
        github = dict(
            event_name="workflow_dispatch",
            repository_id="1517331327",
            repository_owner_id="31141271",
            runner_environment="github-hosted",
        )
        definition = dict(
            buildType="https://actions.github.io/buildtypes/workflow/v1",
            externalParameters=dict(
                workflow=dict(ref=con.REF, path=con.WORKFLOW, repository=con.URL)
            ),
            internalParameters=dict(github=github),
            resolvedDependencies=[
                dict(uri="git+" + con.URL + "@" + con.REF, digest=dict(gitCommit=c))
            ],
        )
        stmt = dict(
            _type="https://in-toto.io/Statement/v1",
            subject=[dict(name=sbom.IMAGE, digest=dict(sha256=policy["manifest"]))],
            predicateType=sbom.PROVENANCE,
            predicate=dict(
                buildDefinition=definition,
                runDetails=dict(
                    builder=dict(id=con.URL + "/" + con.WORKFLOW + "@" + con.REF)
                ),
            ),
        )
        con.semantic(stmt, sbom.PROVENANCE, policy, {})
        for old in (
            con.REF,
            con.URL,
            con.WORKFLOW,
            c,
            "1517331327",
            policy["manifest"],
            "workflow_dispatch",
            "github-hosted",
            "/buildtypes/",
        ):
            fake = json.loads(json.dumps(stmt).replace(old, "wrong", 1))
            self.reject(con.semantic, fake, sbom.PROVENANCE, policy, {})
        self.reject(con.semantic, stmt | dict(subject=[]), sbom.PROVENANCE, policy, {})
        self.reject(
            con.semantic,
            stmt | dict(predicateType=sbom.PREDICATE),
            sbom.PREDICATE,
            policy,
            {},
        )

    def test_certificate_fields(self):
        commit = "7" * 40
        good = dict(
            issuer="https://token.actions.githubusercontent.com",
            buildTrigger="workflow_dispatch",
            runnerEnvironment="github-hosted",
            sourceRepositoryIdentifier="1517331327",
            sourceRepositoryOwnerIdentifier="31141271",
            sourceRepositoryURI=con.URL,
            sourceRepositoryRef=con.REF,
            sourceRepositoryDigest=commit,
            buildSignerURI=con.URL + "/" + con.WORKFLOW + "@" + con.REF,
            buildSignerDigest=commit,
            runInvocationURI=con.URL + "/actions/runs/1/attempts/2",
        )
        con.identity(good, commit)
        for key in good:
            self.reject(con.identity, good | {key: "wrong"}, commit)

    def test_layer_and_scanner(self):
        from pipeline import reviewed_hits

        row = dict(
            File=str(mat.ROOT / "licenses/memory.json"),
            RuleID="generic-api-key",
            StartLine=20,
            EndLine=20,
            Match='token_count.py": "REDACTED"',
        )
        reviewed_hits([row])
        self.reject(reviewed_hits, [row, row])
        self.reject(reviewed_hits, [row | dict(StartLine=21)])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = root / "blob"
            data.write_bytes(b"a")
            digest = mat.sha(data)
            data.rename(root / digest)
            desc = dict(digest="sha256:" + digest, size=1)
            doc = dict(schemaVersion=2, config=desc, layers=[desc])
            con.layers(doc, root)
            (root / digest).write_bytes(b"b")
            self.reject(con.layers, doc, root)

    def test_attestation_order(self):
        # Nothing can be verified with a forged or substituted CLI binary.
        self.reject(con.cli, Path(__file__).resolve(), None, None, None, None, None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
