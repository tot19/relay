# SPDX-License-Identifier: Apache-2.0
"""Review the exact source distribution and all locked wheel digests against inventories."""

import csv
from email.parser import BytesParser
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import re
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
TOKEN = re.compile(
    rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|xox[baprs]-|sk-(?:proj-)?)\w{20,}|(?:AKIA|ASIA)[A-Z0-9]{16}|Bearer [A-Za-z0-9_./+-]{28,}|eyJ[\w-]{15,}\.[\w-]{15,}\.[\w-]{15,}|://[^/\s]+:[^/\s]{8,}@|/workspace/s[c]ratch/"
)
LITERAL = re.compile(
    rb"""(?im)^\s*(?:\w+_)?(?:password|secret|token|api_key)\s*=\s*["'][^\n"']{15,}["']\s*$"""
)


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def clean(value):
    return not (TOKEN.search(value) or LITERAL.search(value))


def norm(s):
    return re.sub("[-_.]+", "-", s.lower())


def sha(b):
    return hashlib.sha256(b).hexdigest()


def source():
    checks = [
        b"Bearer " + b"a" * 41,
        b"AKIA" + 16 * b"A",
        b"-----BEGIN " + b"PRIVATE KEY-----",
        b"token='" + 28 * b"z" + b"'",
    ]
    check(all(not clean(x) for x in checks), "Secret scanner control missed")
    files = (ROOT / "tools/files.txt").read_text().splitlines()
    check(sorted(set(files)) == files, "Missing or unsorted release entries")
    fingerprint = hashlib.sha256()
    runtime = hashlib.sha256()
    bad = []
    for name in files:
        p = ROOT / name
        check(
            p.is_relative_to(ROOT)
            and p.resolve() == p
            and p.is_file()
            and p.stat().st_size <= 512000,
            name,
        )
        check(
            p.suffix
            in {
                ".py",
                ".md",
                ".js",
                ".sh",
                ".json",
                ".html",
                ".yml",
                ".yaml",
                ".tpl",
                ".sql",
                ".ini",
                ".lock",
                ".tsv",
                ".sha256",
                ".svg",
                ".txt",
                ".css",
                ".tla",
                ".Containerfile",
                "",
            }
            and p.name
            not in {".env", "db-pass", "compose.env", "access.json", "credentials"}
            and not any(
                q.startswith((".venv", ".git/", "__pycache__")) for q in p.parts
            ),
            name,
        )
        b = p.read_bytes()
        check(b"\x00" not in b, "Binary in release " + name)
        if not clean(b):
            bad.append(name)
        if p.suffix == ".py":
            compile(b, name, "exec")
        row = f"{sha(b)}  {name}\n".encode()
        fingerprint.update(row)
        if name.startswith(("shared/", "relay/", "fixtures/", "web/")) or name in (
            "multi.py",
            "lab.py",
            "sandbox.py",
        ):
            runtime.update(row)
    check(not bad, "Review possible secret in " + str(bad))
    for folder in [
        "shared",
        "relay",
        "quality",
        "bench",
        "tests",
        "ci",
        "deploy",
        "tools",
        "web",
        "fixtures",
    ]:
        for p in (ROOT / folder).rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts:
                check(str(p.relative_to(ROOT)) in files, "Omitted " + str(p))
    for p in ROOT.glob("*.py"):
        check(p.name in files, "Unlisted entry point")
    return dict(
        files=len(files),
        manifest=fingerprint.hexdigest(),
        runtime=runtime.hexdigest(),
        secret_patterns="clean",
        positive_controls=len(checks),
    )


def wheels():
    pins = {}
    locks = sorted(ROOT.glob("requirements-*.lock"))
    check(len(locks) == 7, "Check all dependency sets")
    for f in locks:
        lines = [x for x in f.read_text().splitlines() if x and not x.startswith("#")]
        check(lines[:2] == ["--require-hashes", "--only-binary=:all:"], "Lock policy")
        for line in lines[2:]:
            m = re.fullmatch(
                r"([\w.-]+)==([\w.+-]+) --hash=sha256:([a-f0-9]{64})", line
            )
            check(m, "Unpinned package")
            key, v, h = m.groups()
            check(
                pins.setdefault(norm(key), (v, h)) == (v, h), "Conflicting lock " + key
            )
    index = {}
    for kind in ("runtime", "optional", "test"):
        with (ROOT / f"licenses/{kind}-python.tsv").open() as stream:
            for r in csv.DictReader(stream, delimiter="\t"):
                index[norm(r["package"])] = r["version"], r["wheel_sha256"]
    docs = json.loads((ROOT / "licenses/quality.json").read_text())
    licenses = {r["sha256"]: r["licenses"] for r in docs}
    for r in docs:
        index[norm(r["name"])] = r["version"], r["sha256"]
    vendor = json.loads((ROOT / "licenses/bedrock.json").read_text())
    check(len(vendor) == 5, "Bedrock profile drift")
    for r in vendor:
        check(
            r["license"] in {"MIT", "Apache-2.0", "BSD-3-Clause"}
            and r["files"]
            and r["source"].startswith("https://files.pythonhosted.org/"),
            "Review provider license file",
        )
        check(
            pins[norm(r["name"])] == (r["version"], r["sha256"]),
            "Provider digest drift",
        )
        licenses[r["sha256"]] = r["files"]
    check(index == pins, "Inventory drift")
    mirrors = {
        Path(os.environ[x]).resolve() for x in ("RELAY_WHEELS", "RELAY_TEST_WHEELS")
    }
    paths = {sha(p.read_bytes()): p for m in mirrors for p in m.glob("*.whl")}
    for name, (v, h) in pins.items():
        check(h in paths, "Missing " + name)
        check(metadata.version(name) == v, "Installed version drift " + name)
        with ZipFile(paths[h]) as z:
            (meta,) = [n for n in z.namelist() if n.endswith(".dist-info/METADATA")]
            record = BytesParser().parsebytes(z.read(meta))
            check(
                (norm(record["Name"]), record["Version"]) == (name, v),
                "Wrong wheel " + name,
            )
            for p, digest in licenses.get(h, {}).items():
                check(sha(z.read(p)) == digest, "License drift")
    return dict(
        locks=len(locks),
        wheels=len(pins),
        quality_license_files=sum(map(len, licenses.values())),
    )


if __name__ == "__main__":
    print("RESULT " + json.dumps(dict(**source(), **wheels())))
