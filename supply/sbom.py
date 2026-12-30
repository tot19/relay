# SPDX-License-Identifier: Apache-2.0
"""Stable SPDX 2.3 package graph from the exact OCI scan. Preserve uncertain license evidence."""

from collections import Counter
from hashlib import sha256
import re
from materials import require, wheels, HEX
from policy import canonical

IMAGE = "relay-core.manifest.json"
PROVENANCE = "https://slsa.dev/provenance/v1"
PREDICATE = "https://spdx.dev/Document/v2.3"


def checksum(h):
    return [{"algorithm": "SHA256", "checksumValue": h}]


def generate(raw, manifest, m):
    image = sha256(manifest).hexdigest()
    require(
        raw["source"]["metadata"]["manifestDigest"] == "sha256:" + image,
        "Syft manifest mismatch",
    )
    base = m["base"].split("@sha256:")[-1]
    root = "SPDXRef-Core"
    package = dict(
        SPDXID=root,
        name=IMAGE,
        versionInfo="1.2.0-eval",
        primaryPackagePurpose="CONTAINER",
        filesAnalyzed=False,
        checksums=checksum(image),
        downloadLocation="NOASSERTION",
        licenseDeclared="NOASSERTION",
        licenseConcluded="NOASSERTION",
        copyrightText="NOASSERTION",
        sourceInfo="linux/amd64. Python base sha256:"
        + base
        + ". Relay source archive sha256:"
        + m["source_sha256"],
    )
    packages = [package]
    pinned = {w["package"]: w for w in wheels()}
    relations = set()
    licenses = []
    counter = Counter()
    for a in raw["artifacts"]:
        sid = "SPDXRef-P-" + a["id"]
        require(
            re.fullmatch("SPDXRef-P-[a-zA-Z0-9.-]+", sid), "invalid Syft identifier"
        )
        refs = sorted({l["value"] for l in a["licenses"]})
        licenses.append(
            dict(
                package=a["name"],
                version=a["version"],
                id=sid,
                kind=a["type"],
                observed=refs,
            )
        )
        entry = dict(
            SPDXID=sid,
            name=a["name"],
            versionInfo=a["version"],
            filesAnalyzed=False,
            licenseDeclared="NOASSERTION",
            licenseConcluded="NOASSERTION",
            copyrightText="NOASSERTION",
            downloadLocation="NOASSERTION",
        )
        if refs:
            entry["licenseComments"] = "Syft observed " + ", ".join(refs)
        if a.get("purl"):
            entry["externalRefs"] = [
                dict(
                    referenceCategory="PACKAGE-MANAGER",
                    referenceType="purl",
                    referenceLocator=a["purl"],
                )
            ]
        if a["type"] == "python" and a["name"] in pinned:
            w = pinned[a["name"]]
            require(w["version"] == a["version"], "wrong wheel")
            counter[a["name"]] += 1
            entry.update(
                licenseDeclared=w["spdx"],
                downloadLocation=w["source"],
                checksums=checksum(w["sha256"]),
            )
        packages.append(entry)
        relations.add((root, "CONTAINS", sid))
    require(counter == Counter(pinned.keys()), "app dependency closure")
    for r in raw["artifactRelationships"]:
        if r["type"] == "dependency-of":
            relations.add(
                ("SPDXRef-P-" + r["parent"], "DEPENDENCY_OF", "SPDXRef-P-" + r["child"])
            )
    doc = dict(
        spdxVersion="SPDX-2.3",
        dataLicense="CC0-1.0",
        SPDXID="SPDXRef-DOCUMENT",
        name="relay-core-" + image,
        documentNamespace="https://github.com/tot19/relay/spdx/" + image,
        creationInfo=dict(
            created="2026-01-01T00:00:00Z",
            creators=["Tool: syft-1.38.0", "Tool: relay-spdx-1"],
        ),
        documentDescribes=[root],
        packages=sorted(packages, key=lambda x: x["SPDXID"]),
        relationships=[
            dict(spdxElementId=a, relationshipType=k, relatedSpdxElement=b)
            for a, k, b in sorted(relations)
        ],
    )
    validate(doc, image)
    return doc, sorted(licenses, key=lambda x: x["id"])


def validate(doc, image):
    require(
        doc["spdxVersion"] == "SPDX-2.3"
        and doc["documentDescribes"] == ["SPDXRef-Core"]
        and re.fullmatch(HEX, image),
        "SPDX root",
    )
    table = {r["SPDXID"]: r for r in doc["packages"]}
    require(
        len(table) == len(doc["packages"]) == 126
        and table["SPDXRef-Core"]["checksums"] == checksum(image),
        "incomplete image graph",
    )
    rel = doc["relationships"]
    require(
        all({r["spdxElementId"], r["relatedSpdxElement"]} <= table.keys() for r in rel),
        "dangling relationship",
    )
    require(
        {
            r["relatedSpdxElement"]
            for r in rel
            if r["relationshipType"] == "CONTAINS"
            and r["spdxElementId"] == "SPDXRef-Core"
        }
        == set(table) - {"SPDXRef-Core"},
        "missing package",
    )
    require(
        sum(r["relationshipType"] == "DEPENDENCY_OF" for r in rel) == 259,
        "dependency edge loss",
    )
    for w in wheels():
        entries = [x for x in table.values() if x["name"] == w["package"]]
        require(
            len(entries) == 1
            and entries[0]["versionInfo"] == w["version"]
            and entries[0]["checksums"] == checksum(w["sha256"])
            and entries[0]["licenseDeclared"] == w["spdx"],
            "app package mismatch",
        )


def findings(report, m):
    db = report["descriptor"]["db"]["status"]
    require(
        db["valid"]
        and db["built"] == m["database"]["built"]
        and db["schemaVersion"] == m["database"]["schema"],
        "unexpected advisory DB",
    )
    rows = []
    for match in report["matches"]:
        a = match["artifact"]
        v = match["vulnerability"]
        rows.append(
            dict(
                kind=a["type"],
                component=a["name"],
                version=a["version"],
                advisory=v["id"],
                severity=v["severity"],
                fix=v["fix"]["state"],
            )
        )
    return sorted(rows, key=canonical)


def verdict(rows, known):
    high = [r for r in rows if r["severity"] in ("High", "Critical")]
    new = sorted({sha256(canonical(r).encode()).hexdigest() for r in high} - set(known))
    return dict(
        matches=len(rows),
        unique_ids=len({r["advisory"] for r in rows}),
        severity=Counter(r["severity"] for r in rows),
        new_high_or_critical=len(new),
        release="held" if high else "eligible",
    )
