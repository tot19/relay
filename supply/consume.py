# SPDX-License-Identifier: Apache-2.0
"""Offline consumer. The reviewed source and policy must come from a separate trusted channel."""

from pathlib import Path
import datetime as dt, json, re, sys, tempfile, subprocess as sp

sys.path.insert(0, str(Path(__file__).resolve().parent))
from materials import HEX, require, lock, load, checkfile, unique
from sbom import IMAGE, PROVENANCE, PREDICATE, validate
from policy import canonical

REPO = "tot19/relay"
URL = "https://github.com/" + REPO
REF = "refs/heads/main"
WORKFLOW = ".github/workflows/trusted.yml"


def approved(spec, now):
    require(
        re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", spec["commit"]),
        "commit must be immutable",
    )
    require(
        all(re.fullmatch(HEX, spec[k]) for k in ("root", "manifest", "sbom")),
        "missing independent digest",
    )
    start = dt.datetime.fromisoformat(spec["issued"])
    end = dt.datetime.fromisoformat(spec["expires"])
    require(
        start <= now < end and end - start <= dt.timedelta(days=7),
        "expired, future or overlong offline root policy",
    )


def semantic(statement, kind, policy, document):
    require(
        statement["_type"] == "https://in-toto.io/Statement/v1"
        and statement["predicateType"] == kind,
        "predicate type",
    )
    require(
        statement["subject"]
        == [{"name": IMAGE, "digest": {"sha256": policy["manifest"]}}],
        "subject",
    )
    p = statement["predicate"]
    if kind == PREDICATE:
        validate(document, policy["manifest"])
        require(canonical(document) == canonical(p), "inconsistent SBOM")
        return
    require(kind == PROVENANCE, "unsupported claim")
    b = p["buildDefinition"]
    require(
        b["buildType"] == "https://actions.github.io/buildtypes/workflow/v1",
        "builder kind",
    )
    require(
        b["externalParameters"]["workflow"]
        == dict(ref=REF, repository=URL, path=WORKFLOW),
        "builder identity",
    )
    gh = b["internalParameters"]["github"]
    require(
        gh["event_name"] == "workflow_dispatch"
        and str(gh["repository_id"]) == "1517331327"
        and str(gh["repository_owner_id"]) == "31141271"
        and gh["runner_environment"] == "github-hosted",
        "untrusted origin",
    )
    require(
        b["resolvedDependencies"]
        == [
            dict(uri="git+" + URL + "@" + REF, digest=dict(gitCommit=policy["commit"]))
        ],
        "commit mismatch",
    )
    require(
        p["runDetails"]["builder"]["id"] == URL + "/" + WORKFLOW + "@" + REF,
        "signer workflow",
    )


def identity(cert, commit):
    # Check signed fields independently of the user-controlled predicate.
    for key, want in {
        "issuer": "https://token.actions.githubusercontent.com",
        "buildTrigger": "workflow_dispatch",
        "runnerEnvironment": "github-hosted",
        "sourceRepositoryIdentifier": "1517331327",
        "sourceRepositoryOwnerIdentifier": "31141271",
        "sourceRepositoryURI": URL,
        "sourceRepositoryRef": REF,
        "sourceRepositoryDigest": commit,
        "buildSignerURI": URL + "/" + WORKFLOW + "@" + REF,
        "buildSignerDigest": commit,
    }.items():
        require(cert[key] == want, "certificate " + key)
    invocation = cert["runInvocationURI"]
    require(
        re.fullmatch(
            re.escape(URL) + r"/actions/runs/[0-9]+/attempts/[0-9]+", invocation
        ),
        "invocation",
    )
    return invocation


def layers(manifest, blobs):
    require(manifest["schemaVersion"] == 2 and manifest["layers"], "missing OCI layers")
    for descriptor in [manifest["config"], *manifest["layers"]]:
        digest = descriptor["digest"]
        require(re.fullmatch("sha256:" + HEX, digest), "invalid OCI digest")
        path = blobs / digest[7:]
        checkfile(path, digest[7:])
        require(path.stat().st_size == descriptor["size"], "OCI layer size")


def cli(gh, file, bundle, root, kind, commit):
    checkfile(gh, lock()["tools"]["gh"]["binary_sha256"])
    with tempfile.TemporaryDirectory() as home:
        result = sp.run(
            [
                str(gh),
                "attestation",
                "verify",
                str(file),
                "--repo",
                REPO,
                "--custom-trusted-root",
                str(root),
                "--bundle",
                str(bundle),
                "--predicate-type",
                kind,
                "--cert-oidc-issuer",
                "https://token.actions.githubusercontent.com",
                "--deny-self-hosted-runners",
                "--signer-workflow",
                REPO + "/" + WORKFLOW,
                "--signer-digest",
                commit,
                "--source-ref",
                REF,
                "--source-digest",
                commit,
                "--format",
                "json",
            ],
            env=dict(
                PATH="/usr/bin:/bin",
                HOME=home,
                GH_PROMPT_DISABLED="1",
                GH_NO_UPDATE_NOTIFIER="1",
            ),
            cwd=home,
            capture_output=True,
            timeout=60,
        )
    require(result.returncode == 0, "GitHub CLI rejected the bundle or trust root")
    (one,) = json.loads(result.stdout, object_pairs_hook=unique)
    v = one["verificationResult"]
    require(
        v["verifiedTimestamps"] and v["signature"]["certificate"],
        "missing verified time or certificate",
    )
    return v["statement"], identity(v["signature"]["certificate"], commit)


def verify(gh, root, policy, folder):
    spec = load(policy)
    approved(spec, dt.datetime.now(dt.timezone.utc))
    checkfile(root, spec["root"])
    checkfile(folder / IMAGE, spec["manifest"])
    checkfile(folder / "core.spdx.json", spec["sbom"])
    doc = load(folder / "core.spdx.json")
    validate(doc, spec["manifest"])
    layers(load(folder / IMAGE), folder / "blobs/sha256")
    invocations = set()
    for kind, name in [(PROVENANCE, "provenance.jsonl"), (PREDICATE, "sbom.jsonl")]:
        record, invocation = cli(
            gh, folder / IMAGE, folder / name, root, kind, spec["commit"]
        )
        invocations.add(invocation)
        semantic(record, kind, spec, doc)
    require(len(invocations) == 1, "signing runs differ")


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(
            "usage: python -IBS supply/consume.py GH TRUSTED_ROOT POLICY ARTIFACT_FOLDER"
        )
    verify(*(Path(x).resolve() for x in sys.argv[1:]))
    print("Verified signed provenance and SPDX for the approved manifest")
