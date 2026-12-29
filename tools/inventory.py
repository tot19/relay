# SPDX-License-Identifier: Apache-2.0
"""Summarize verified Syft scans and pip reports. Public metadata lookup is build-only and explicit."""

import argparse
import csv
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SCANS = {
    "python-image.json": (
        "base-python",
        "sha256:139b4d7d7a59d354cc889099e972f4b3e1652b71ee03209024e74c76660d8ac7",
    ),
    "postgres-image.json": (
        "runtime-postgres",
        "sha256:da65aeb3d0418e47f1939a325595e6d33d2679bba09a8b52dbca501ce9f705f6",
    ),
    "temporal-image.json": (
        "runtime-temporal",
        "sha256:e6177198ce6031f289bf24d80c42bf6b50f19768a8833d043eb74422430b054e",
    ),
    "sdk-native.json": ("sdk-cargo-lock", None),
    "cli.json.scan": ("trial-temporal", None),
}


def key(a):
    system = {"go-module": "GO", "rust-crate": "CARGO"}.get(a["type"])
    return (system, a["name"], a["version"]) if system else None


def enrich(entries, cache):
    # Only published module coordinates from audited upstream artifacts. No files or local paths.
    coords = sorted({key(a) for a in entries if key(a) and not a["licenses"]})
    lookup = {}
    for i in range(0, len(coords), 75):
        items = [{"versionKey": dict(system=s, name=n, version=v)} for s, n, v in coords[i : i + 75]]
        result = subprocess.check_output(
            [
                "curl",
                "-fsS",
                "--max-time",
                "35",
                "--retry",
                "2",
                "https://api.deps.dev/v3alpha/versionbatch",
                "-H",
                "Content-Type: application/json",
                "--data-binary",
                "@-",
            ],
            input=json.dumps({"requests": items}).encode(),
        )
        for row in json.loads(result)["responses"]:
            k = row["request"]["versionKey"]
            v = row.get("version", {})
            coord = " ".join((k["system"], k["name"], k["version"]))
            if k == v.get("versionKey"):
                lookup[coord] = dict(
                    licenses=v.get("licenses", []),
                    advisories=sorted(a["id"] for a in v.get("advisoryKeys", [])),
                )
        cache.write_text(json.dumps(lookup, sort_keys=True))
        print("Public package metadata", len(lookup), "of", len(coords), flush=True)


def classify(string):
    s = string.upper()
    flags = []
    if "NOASSERTION" in s or "UNKNOWN" in s or "NON-STANDARD" in s:
        flags.append("unknown")
    if re.search(r"\b(?:L?GPL|AGPL|GFDL|CDDL|EPL|CPL|EUPL|CC-BY-SA)", s):
        flags.append("copyleft-review")
    if "MPL" in s:
        flags.append("MPL-review")
    if re.search(
        r"BUSL|SSPL|BSL-1.1|PROPRIETARY|COMMONS.CLAUSE|SOURCE.AVAILABLE|LICENSE.REF|LICENSEREF|CUSTOM|SEE LICENSE|NONCOMMERCIAL",
        s,
    ):
        flags.append("custom-or-restricted-review")
    return ",".join(flags) or "inspect"


def table(folder, name, headers, rows):
    with (folder / (name + ".tsv")).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(sorted(rows))
    print(name, len(rows))


def wheels(folder, reports):
    pins = {}
    for label in ("shared", "mcp", "oidc", "dsh", "ui"):
        lock = ROOT / f"requirements-{label}.lock"
        for line in lock.read_text().splitlines():
            if "==" in line:
                name, version, digest = re.fullmatch(
                    r"([^=]+)==(\S+) --hash=sha256:([0-9a-f]{64})", line
                ).groups()
                pins.setdefault((re.sub("[-_.]+", "-", name.lower()), version, digest), []).append(
                    lock.stem[13:]
                )
    rows = {}
    for report in reports:
        for p in json.loads(report.read_text())["install"]:
            m = p["metadata"]
            d = p["download_info"]
            ident = (
                re.sub("[-_.]+", "-", m["name"].lower()),
                m["version"],
                d["archive_info"]["hashes"]["sha256"],
            )
            if ident not in pins:
                continue
            lic = m.get("license_expression") or m.get("license") or "NOASSERTION"
            url = urlsplit(d["url"])
            source = (
                d["url"]
                if url.hostname == "files.pythonhosted.org" and not url.query and not url.username
                else "https://pypi.org/project/" + ident[0] + "/" + ident[1] + "/"
            )
            rows[ident] = [*ident, lic, classify(lic), ",".join(sorted(pins[ident])), source]
    if rows.keys() != pins.keys():
        raise SystemExit("Missing wheel metadata for " + str(pins.keys() - rows.keys()))
    headers = ["package", "version", "wheel_sha256", "declared_license", "screen", "locks", "source"]
    for name, profiles in [
        ("runtime-python", {"shared"}),
        ("optional-python", {"oidc", "mcp", "dsh"}),
        ("test-python", {"ui"}),
    ]:
        table(
            folder,
            name,
            headers,
            [row for ident, row in rows.items() if profiles.intersection(pins[ident])],
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("scans", type=Path)
    p.add_argument("--reports", type=Path, nargs="+")
    p.add_argument(
        "--lookup",
        action="store_true",
        help="Fetch public dependency declarations from deps.dev at build time",
    )
    p.add_argument("--out", type=Path, default=ROOT / "licenses")
    args = p.parse_args()
    args.out.mkdir(exist_ok=True)
    datasets = {}
    for file, (name, digest) in SCANS.items():
        src = json.loads((args.scans / file).read_text())
        if digest and src["source"]["metadata"]["manifestDigest"] != digest:
            raise SystemExit("Wrong image manifest")
        datasets[name] = src["artifacts"]
    if args.reports:
        wheels(args.out, args.reports)
    cache = args.scans / "public-licenses.json"
    if args.lookup:
        enrich([a for rows in datasets.values() for a in rows], cache)
    lookup = json.loads(cache.read_text()) if cache.is_file() else {}
    for name, rows in datasets.items():
        summary = []
        for a in rows:
            declared = sorted({lic["value"] for lic in a["licenses"]})
            data = lookup.get(" ".join(key(a) or ()), {})
            lic = " | ".join(declared or data.get("licenses", [])) or "NOASSERTION"
            method = "Syft" if declared else "deps.dev" if data.get("licenses") else "unresolved"
            # Direct, version-specific source checks override missing registry data.
            if name == "sdk-cargo-lock" and lic in {"NOASSERTION", "non-standard"}:
                if (a["name"], a["version"]) in {("nexus-rpc", "0.1.0"), ("nexus-rpc-macros", "0.1.0")}:
                    lic, method = "MIT", "crate LICENSE matched Cargo.lock"
                elif a["name"] == "temporal-sdk-bridge" and a["version"] == "0.1.0":
                    lic, method = "MIT", "SDK 1.38.0 bridge/Cargo.toml"
                elif a["name"] in {
                    "temporalio-common",
                    "temporalio-common-wasm",
                    "temporalio-client",
                    "temporalio-macros",
                    "temporalio-protos",
                    "temporalio-sdk-core",
                } and a["version"] in ("1.4.0", "0.13.0"):
                    lic, method = "MIT", "sdk-rust@7b3b3f47bfa4 LICENSE.txt"
            if a["name"] == "github.com/cactus/go-statsd-client/statsd" and a["version"].endswith(
                "-cb0885a1018c"
            ):
                lic, method = "MIT", "cb0885a1018c LICENSE.md"
            if a["name"] == "github.com/tianon/gosu" and a["version"] == "v1.20.0":
                lic, method = "Apache-2.0", "gosu 1.20 LICENSE"
            if name == "base-python" and (a["name"], a["version"]) == ("python", "3.12.16"):
                lic, method = "PSF-2.0", "cpython@v3.12.16 LICENSE and historical terms"
            if (
                name == "base-python"
                and (a["name"], a["version"]) == ("Simple Launcher", "1.1.0.14")
                and all("/pip/_vendor/distlib/" in x["path"] for x in a["locations"])
            ):
                # Package evidence only. Do not assign a license to unidentified embedded PE payloads.
                method = "pip@25.0.1 distlib 0.3.9 LICENSE.txt (package only)"
            # Exact local module replacements pinned by the docker-builds tree. See THIRD_PARTY.md.
            build_modules = {
                "go.temporal.io/server": "temporal@1f74f0c8e993",
                "github.com/temporalio/tctl": "tctl@b2ac63ff7f63",
                "github.com/temporalio/cli": "cli@b89f8f8df0ff",
            }
            if (
                name == "runtime-temporal"
                and a["version"] == "v0.0.0-20260611151627-0f82498d9dd5"
                and a["name"] in build_modules
            ):
                lic, method = "MIT", build_modules[a["name"]] + " LICENSE"
            if (a["name"], a["version"]) == ("github.com/temporalio/cli/cliext", "UNKNOWN") and name in {
                "runtime-temporal",
                "trial-temporal",
            }:
                rev = "b89f8f8df0ff" if name == "runtime-temporal" else "956fa894aead"
                lic, method = "MIT", "cli@" + rev + " go.mod ./cliext and LICENSE"
            paths = ",".join(sorted({item["path"] for item in a["locations"]}))
            summary.append(
                [
                    a["type"],
                    a["name"],
                    a["version"],
                    a["purl"],
                    paths,
                    lic,
                    method,
                    classify(lic),
                    ",".join(data.get("advisories", [])),
                ]
            )
        table(
            args.out,
            name,
            [
                "type",
                "component",
                "version",
                "purl",
                "location",
                "license_evidence",
                "source",
                "screen",
                "registry_advisories_if_returned",
            ],
            summary,
        )


if __name__ == "__main__":
    main()
