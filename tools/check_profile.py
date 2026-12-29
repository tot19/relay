# SPDX-License-Identifier: Apache-2.0
"""Offline gate for distribution declarations in the minimal Relay Python environment."""

import argparse
import csv
from email import message_from_bytes
from hashlib import sha256
from importlib import metadata
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "licenses/application.json"
ALLOWED = {"MIT", "Apache-2.0", "BSD-3-Clause", "PSF-2.0"}
SCOPE = {
    "profile": "shared-rules-linux-amd64-cp312",
    "scope": "Python distribution declarations and bundled license files",
    "allow_spdx": sorted(ALLOWED),
    "separate_review": [
        "SDK native dependencies",
        "interpreter and OS",
        "Temporal service",
        "PostgreSQL",
        "MCP",
        "OIDC",
        "DSH",
        "OpenShell",
        "test and build tools",
        "model weights",
    ],
}
HEX = re.compile("[0-9a-f]{64}")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def norm(name):
    return re.sub("[-_.]+", "-", name.lower())


def digest(data):
    return sha256(data).hexdigest()


def lock_data(root):
    lock = (root / "requirements-shared.lock").read_bytes()
    lines = [s for s in lock.decode().splitlines() if not s.startswith("#")]
    require(lines[:2] == ["--require-hashes", "--only-binary=:all:"], "Unsafe resolver options")
    pins = {}
    for line in lines[2:]:
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9.]+) --hash=sha256:([0-9a-f]{64})", line)
        require(match, "Expected one exact hashed wheel per line")
        name, version, h = match.groups()
        require(norm(name) not in pins, "Duplicate distribution")
        pins[norm(name)] = (version, h)
    require(pins, "Empty lock")
    return digest(lock), pins


def evidence(row, directory):
    path = directory / row["wheel"]
    require(path.is_file() and not path.is_symlink(), "Missing regular wheel " + path.name)
    require(digest(path.read_bytes()) == row["sha256"], "Wheel hash mismatch " + path.name)
    with ZipFile(path) as whl:
        files = whl.namelist()
        require(len(files) == len(set(files)), "Duplicate wheel paths")
        manifests = [s for s in files if s.endswith(".dist-info/METADATA")]
        require(len(manifests) == 1, "Ambiguous metadata")
        raw = whl.read(manifests[0])
        info = message_from_bytes(raw)
        require((norm(info["Name"]), info["Version"]) == (row["package"], row["version"]), "Wrong wheel")
        require((info.get("License-Expression") or info.get("License")) == row["spdx"], "SPDX mismatch")
        docs = {n: digest(whl.read(n)) for n in files if "license" in n.lower() and not n.endswith("/")}
        require(any(".dist-info/" in k for k in docs), "Missing bundled license")
        return {"metadata_sha256": digest(raw), "license_files_sha256": docs}


def verify(data, *, root=ROOT, wheelhouse=None, generate=False, installed=False, image_scan=None):
    checksum, pins = lock_data(root)
    header = dict(SCOPE, lock_sha256=checksum)
    if generate:
        require(wheelhouse is not None, "Rebuilding requires exact wheel files")
        data = {**header, "distributions": []}
    require({k: v for k, v in data.items() if k != "distributions"} == header, "Profile or lock drift")
    with (root / "licenses/runtime-python.tsv").open() as stream:
        listing = list(csv.DictReader(stream, delimiter="\t"))
    records = data["distributions"]
    if not generate:
        require(len(records) == len(listing), "Inventory drift")
    require(sorted(r["package"] for r in listing) == sorted(pins), "Wrong deployment set")
    for i, item in enumerate(listing):
        name = item["package"]
        version, h = pins[name]
        require((version, h) == (item["version"], item["wheel_sha256"]), "Pin differs from TSV")
        require(
            "shared" in item["locks"].split(",") and item["declared_license"] in ALLOWED,
            "Unapproved declaration or profile for " + name,
        )
        url = urlsplit(item["source"])
        filename = Path(url.path).name
        require(
            url.scheme == "https"
            and url.netloc == "files.pythonhosted.org"
            and not url.query
            and not url.fragment
            and filename.endswith(".whl"),
            "Expected exact PyPI artifact",
        )
        row = dict(
            package=name,
            version=version,
            sha256=h,
            source=item["source"],
            wheel=filename,
            spdx=item["declared_license"],
        )
        if wheelhouse:
            proof = evidence(row, wheelhouse)
        else:
            proof = {k: records[i][k] for k in ("metadata_sha256", "license_files_sha256")}
            docs = proof["license_files_sha256"]
            require(
                HEX.fullmatch(proof["metadata_sha256"])
                and docs
                and any(".dist-info/" in path for path in docs)
                and all(HEX.fullmatch(v) for v in docs.values()),
                "Missing license evidence for " + name,
            )
        if generate:
            records.append({**row, **proof})
        require(records[i] == {**row, **proof}, "Unreviewed change to " + name)
    if installed:
        current = sorted(
            (norm(d.name), d.version)
            for d in metadata.distributions()
            if norm(d.name) not in {"pip", "wheel", "setuptools"}
        )
        require(
            current == sorted((name, v) for name, (v, h) in pins.items()),
            "Unexpected environment, use a clean core venv",
        )
    if image_scan:
        scan = json.loads(image_scan.read_text())
        with (root / "licenses/base-python.tsv").open() as stream:
            expected = [
                (row["type"], row["component"], row["version"])
                for row in csv.DictReader(stream, delimiter="\t")
            ]
        expected.extend(("python", name, v) for name, (v, h) in pins.items())
        actual = [(row["type"], row["name"], row["version"]) for row in scan["artifacts"]]
        require(
            sorted(actual) == sorted(expected), "Syft observed unexpected or missing image components"
        )
        print(f"Matched {len(actual)} Syft image entries against separate base and app inventories")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path)
    parser.add_argument("--image-scan", type=Path, help="Syft JSON for the core deployment only")
    parser.add_argument("--installed", action="store_true")
    parser.add_argument(
        "--generate", action="store_true", help="Print candidate profile to stdout for review"
    )
    opts = parser.parse_args()
    data = verify(None if opts.generate else json.loads(PROFILE.read_text()), **vars(opts))
    if opts.generate:
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        print(
            f"Verified {len(data['distributions'])} distribution declarations",
            "and exact wheels" if opts.wheelhouse else "(lock and inventory)",
            "and installed versions" if opts.installed else "",
        )
