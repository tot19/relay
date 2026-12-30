# SPDX-License-Identifier: Apache-2.0
"""Closed CI schema. JSON is a YAML subset. Reject ambiguous YAML syntax and unknown steps."""

import json, re, hashlib
from preflight import verify, normalized
from materials import HERE, ROOT, checkfile, require, load, lock, HEX

FLOWS = {
    "trusted": "0c7ab71da5b6b9dc3f1ece472cd0b0f4785f8fe0b1bb3180e6c3b580e2d69ddf",
    "verify": "6af82884da620bffd9021a20b23ab66e845c40ad2659370dc85b3d343a15eac3",
}
HOST = "cc8d39109e1384d73243f9b650fa495a87d55bffdbd62ccc2aff8f6714fa7fde"
WF = ROOT / ".github/workflows"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def declarations(doc, kind, m):
    require(
        doc.get("permissions") == {} and doc.get("concurrency"),
        "workflow token or concurrency",
    )
    expected = (
        {"pull_request": {}, "push": {"branches": ["main"]}}
        if kind == "verify"
        else {"workflow_dispatch": {}}
    )
    require(doc["on"] == expected, "unapproved trigger")
    require(
        set(doc["jobs"]) == ({"verify"} if kind == "verify" else {"rebuild", "sign"}),
        "job topology",
    )
    for name, job in doc["jobs"].items():
        signer = name == "sign"
        require(
            job["runs-on"] == "ubuntu-24.04" and 1 <= job["timeout-minutes"] <= 30,
            "hosted runner",
        )
        require(
            job.get("permissions")
            == (
                {"id-token": "write", "attestations": "write"}
                if signer
                else {"contents": "read"}
            ),
            "unexpected permission",
        )
        require(
            not set(job).intersection(
                {
                    "uses",
                    "secrets",
                    "services",
                    "container",
                    "strategy",
                    "continue-on-error",
                }
            ),
            "unapproved boundary",
        )
        if kind == "trusted":
            for term in (
                "github.ref_protected",
                "refs/heads/main",
                "vars.RELAY_APPROVED_COMMIT",
                "github.repository_id",
                "github.repository_owner_id",
            ):
                require(term in job["if"], "missing protected-ref predicate")
        if signer:
            require(
                job["needs"] == "rebuild" and job["environment"] == "relay-attestation",
                "signer separation",
            )
            require(
                all(
                    k in job["if"]
                    for k in ("vars.RELAY_APPROVED_OCI", "vars.RELAY_APPROVED_SBOM")
                ),
                "digest gates",
            )
        require(
            "secrets." not in canonical(job).lower()
            and "github.token" not in canonical(job).lower(),
            "secret reference",
        )
        for s in job["steps"]:
            if s.get("id") == "preflight":
                require(
                    "$" + "{{" not in s["run"]
                    and "--network none" in s["run"]
                    and "sha256sum -c -" in s["run"],
                    "preflight",
                )
                continue
            if "uses" in s:
                repo, _, rev = s["uses"].partition("@")
                require(
                    repo == ("actions/attest" if signer else "actions/checkout")
                    and re.fullmatch("[0-9a-f]{40}", rev)
                    and rev == m["actions"][repo]["sha"],
                    "unknown action or mutable ref",
                )
                if not signer:
                    require(
                        s["with"]["persist-credentials"] is False
                        and not s["with"]["submodules"],
                        "persisted credential",
                    )
                else:
                    require(
                        not s["with"]["push-to-registry"]
                        and not s["with"]["create-storage-record"],
                        "unexpected publish",
                    )
            elif "run" in s:
                require(
                    "$" + "{{" not in s["run"]
                    and not re.search(r"curl|wget|eval |sudo|docker.sock", s["run"]),
                    "expression or untrusted process",
                )
                if not signer:
                    require(
                        s["run"]
                        == "bash supply/host.sh "
                        + ("check" if kind == "verify" else "trusted"),
                        "unreviewed command",
                    )
            else:
                raise ValueError("unknown step")
    encoded = (json.dumps(doc, indent=2) + "\n").encode()
    if kind == "verify":
        encoded = normalized(encoded)[0]
    require(
        hashlib.sha256(encoded).hexdigest() == FLOWS[kind],
        "unreviewed configuration",
    )


def action_metadata(text, pkgs, meta):
    require(
        len(re.findall(r"(?m)^runs:\s*$", text)) == 1 and "  using: node24" in text,
        "non-JS action",
    )
    require(
        not re.search(r"(?mi)^\s*(?:-\s*)?(?:steps|uses|image|pre|entrypoint):", text),
        "transitive action must be audited",
    )
    entries = re.findall(r"(?m)^  (?:main|post):\s+(\S+)", text)
    require(
        entries and all(x.removeprefix("./") == "dist/index.js" for x in entries),
        "unlocked action entrypoint",
    )
    deps = [item for k, item in pkgs["packages"].items() if k and not item.get("dev")]
    require(
        len(deps) == meta["runtime_lock_entries"] and not meta["nested"],
        "action closure",
    )
    require(
        all(
            re.fullmatch(r"sha512-[A-Za-z0-9+/]+=*", x["integrity"]) and x["version"]
            for x in deps
        ),
        "npm integrity",
    )


def requirements(text):
    lines = [line for line in text.splitlines() if line and not line.startswith("#")]
    require(lines[:2] == ["--require-hashes", "--only-binary=:all:"], "wheel isolation")
    require(
        len(lines) > 2
        and all(
            re.fullmatch(r"[\w.-]+==[\w.+-]+ --hash=sha256:" + HEX, x)
            for x in lines[2:]
        ),
        "unlocked wheel",
    )
    require(
        len(set(x.split("==")[0].lower().replace("_", "-") for x in lines[2:]))
        == len(lines) - 2,
        "duplicate wheel",
    )


def images(text):
    found = re.findall(r"(?m)^\s*image:\s*(\S+)", text)
    require(
        len(found) == 2
        and all(re.fullmatch(r"[\w./:-]+@sha256:" + HEX, x) for x in found),
        "mutable external service",
    )


def check(folder):
    m = lock()
    for repo, item in m["actions"].items():
        require(re.fullmatch(r"v\d+\.\d+\.\d+", item["version"]), "action release")
        action_metadata(
            (folder / repo / "action.yml").read_text(),
            load(folder / repo / "package-lock.json"),
            item,
        )
    for tool in m["tools"].values():
        require(
            re.fullmatch(r"v\d+\.\d+\.\d+", tool["version"])
            and "/" + tool["version"] + "/" in tool["url"],
            "mutable tool",
        )
    checkfile(HERE / "host.sh", HOST)
    require(
        m["base"] in (HERE / "host.sh").read_text()
        and m["base"] in (ROOT / "deploy/Containerfile").read_text(),
        "unpinned builder",
    )
    require(
        set(WF.iterdir()) == {WF / (name + ".yml") for name in FLOWS},
        "unknown workflow",
    )
    for name, h in FLOWS.items():
        path = WF / (name + ".yml")
        declarations(load(path), name, m)
        if name == "verify":
            raw, declared = normalized(path.read_bytes())
            require(hashlib.sha256(raw).hexdigest() == h, "workflow bytes")
            verify(ROOT, declared)
        else:
            checkfile(path, h)
    require(
        (ROOT / ".github/CODEOWNERS").read_text().splitlines()[-1] == "* @tot19",
        "owner gate",
    )
    checkfile(ROOT / "SHA256SUMS", m["manifest_sha256"])
    files = {}
    for line in (ROOT / "SHA256SUMS").read_text().splitlines():
        h, name = line.split("  ", 1)
        checkfile(ROOT / name, h)
        files[name] = h
    require(len(files) == 260, "distribution drift")
    for p in ROOT.glob("requirements*.lock"):
        require(p.name in files, "unregistered dependency set")
        requirements(p.read_text())
    images((ROOT / "deploy/compose.yaml").read_text())
    checkfile(ROOT / "quality/trust.sha256", m["golden"])
    print(
        "Verified closed workflow, 260 source entries, bootstrap, service and dependency contracts"
    )
