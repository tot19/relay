# SPDX-License-Identifier: Apache-2.0
"""Non-publishing build. Use the committed host command on a disposable GitHub-hosted VM."""

import argparse, errno, os, sys, socket, shutil, subprocess as sp
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from materials import (
    fresh,
    vintage,
    ROOT,
    HERE,
    checkfile,
    load,
    lock,
    inputs,
    sha,
    require,
)
from policy import check, canonical, WF
from sbom import generate, findings, verdict, IMAGE


def denied(container):
    if container:
        require(
            not Path("/var/run/docker.sock").exists() and os.getuid() != 0,
            "unsafe container",
        )
        require(set(os.listdir("/sys/class/net")) <= {"lo"}, "external interface")
    for family, target in [
        (socket.AF_INET, ("192.0.2.1", 9)),
        (socket.AF_INET6, ("2001:db8::1", 9)),
    ]:
        # UDP connect selects a route, sends no application bytes.
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as sock:
                sock.connect(target)
        except OSError as exc:
            require(
                exc.errno
                in (
                    errno.EPERM,
                    errno.EACCES,
                    errno.ENETUNREACH,
                    errno.EAFNOSUPPORT,
                    errno.EADDRNOTAVAIL,
                ),
                "uncertain egress",
            )
        else:
            raise ValueError("egress check failed")
    print("IPv4/IPv6 negative network probes passed", flush=True)


def write(path, data):
    with path.open("x") as f:
        print(canonical(data), file=f)


def environment(folder, i, m):
    # Nothing from the Actions command files, proxy, Python path, secrets or host cache.
    return dict(
        PATH=f"{i}/bin:{Path(sys.executable).parent}:/usr/bin:/bin",
        HOME=str(folder),
        TMPDIR=str(folder),
        LANG="C.UTF-8",
        LC_ALL="C.UTF-8",
        TZ="UTC",
        SOURCE_DATE_EPOCH=str(m["source_date_epoch"]),
        PYTHONHASHSEED="0",
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        PIP_CONFIG_FILE="/dev/null",
        PIP_NO_INDEX="1",
        PIP_NO_CACHE_DIR="1",
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        SYFT_CHECK_FOR_APP_UPDATE="false",
        GRYPE_DB_AUTO_UPDATE="false",
        GRYPE_CHECK_FOR_APP_UPDATE="false",
        GRYPE_DB_MAX_ALLOWED_BUILT_AGE="120h",
        GRYPE_DB_CACHE_DIR=str(folder / "db"),
        RELAY_BASE_OCI=str(i / "base"),
        RELAY_WHEELS=str(i / "wheels"),
        RELAY_OUTPUT=str(folder / "image"),
        RELAY_GOLDEN_SHA256=m["golden"],
    )


def run(env, cwd, *cmd, log=None):
    print("Step", Path(cmd[0]).name, Path(cmd[1]).name, flush=True)
    if log:
        with log.open("xb") as f:
            sp.run(cmd, cwd=cwd, env=env, stdout=f, check=True, timeout=600)
    else:
        sp.run(cmd, cwd=cwd, env=env, check=True, timeout=600)


def build(d, i, m):
    d.mkdir()
    app = d / "app"
    for entry in (ROOT / "SHA256SUMS").read_text().splitlines():
        h, name = entry.split("  ", 1)
        dest = app / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, dest)
        checkfile(dest, h)
    env = environment(d, i, m)
    run(env, app, "python3", "-IBS", "tools/package.py", d / "source.zip")
    checkfile(d / "source.zip", m["source_sha256"])
    run(env, app, "sh", "ci/oci.sh", log=d / "install.log")
    (desc,) = load(d / "image/index.json")["manifests"]
    manifest = d / "image/blobs/sha256" / desc["digest"][7:]
    checkfile(manifest, desc["digest"][7:])
    shutil.copyfile(manifest, d / IMAGE)
    run(env, d, "syft", "scan", "oci-dir:image", "-o", "syft-json=raw.json")
    run(
        env,
        app,
        "python3",
        "-IS",
        "tools/check_profile.py",
        "--image-scan",
        d / "raw.json",
    )
    graph, licenses = generate(load(d / "raw.json"), manifest.read_bytes(), m)
    write(d / "core.spdx.json", graph)
    write(d / "licenses.json", licenses)
    return {
        p.relative_to(d).as_posix(): sha(p)
        for p in [
            d / "source.zip",
            d / IMAGE,
            d / "core.spdx.json",
            d / "licenses.json",
            *sorted(x for x in (d / "image").rglob("*") if x.is_file()),
        ]
    }


def disposition(mode, db, verdict_row, now=None):
    require(mode in {"check", "replay", "trusted"}, "unknown build profile")
    age = vintage(db, now)
    result = {**verdict_row, "mode": mode, "database_age": age}
    if mode == "replay":
        result.update(release="historical-only", approval=False)
    else:
        fresh(db, now)
        result["approval"] = (
            mode == "trusted"
            and result["release"] == "eligible"
            and not result["new_high_or_critical"]
        )
    return result


def record(o, mode, m, verdict_row, now=None):
    outcome = disposition(mode, m["database"], verdict_row, now)
    write(o / "decision.json", outcome)
    if outcome["approval"]:
        with (o / "publishability").open("x") as f:
            f.write("eligible\n")
    return outcome


def scan_subject(report, manifest, mode):
    require(
        report["source"]["type"] == "image"
        and report["source"]["target"]["manifestDigest"] == "sha256:" + manifest,
        "Grype subject mismatch",
    )
    d = report["descriptor"]
    cfg = d["configuration"]["db"]
    require(
        d["name"] == "grype"
        and d["version"] == "0.124.0"
        and cfg["auto-update"] is False
        and cfg["validate-age"] is (mode != "replay"),
        "scanner configuration drift",
    )
    require(not report.get("ignoredMatches"), "unreviewed suppression")


def audit(o, i, env, m, mode, manifest):
    if mode == "replay":
        # Permit an old offline DB solely for a permanently ineligible report.
        env = dict(env, GRYPE_DB_VALIDATE_AGE="false")
    else:
        fresh(m["database"])
    run(env, o, "grype", "db", "import", i / "archives/db.tar.zst")
    run(env, o, "grype", "sbom:first/raw.json", "-o", "json", "--file", "scan.json")
    known = HERE / "known-base.json"
    checkfile(known, "234dbe2fca77db9e252d141eaad05352482bfffc9fcf3fc85ce8ef02f19cc606")
    report = load(o / "scan.json")
    scan_subject(report, manifest, mode)
    rows = findings(report, m)
    write(o / "vulnerabilities.json", rows)
    return verdict(rows, load(known))


def reviewed_hits(rows):
    # Gitleaks flags the upstream module's SHA-256. Only the frozen file, line and rule.
    p = ROOT / "licenses/memory.json"
    checkfile(p, "ed4c3b6d8b6dd3b75e5b452bee285e0c3cb2784d009f3e81b0a94d1f6698e778")
    require(len(rows) == 1, "missing scanner control or additional finding")
    x = rows[0]
    require(
        Path(x["File"]).resolve() == p
        and x["RuleID"] == "generic-api-key"
        and x["StartLine"] == x["EndLine"] == 20
        and x["Match"] == 'token_count.py": "REDACTED"',
        "unreviewed scanner finding",
    )
    print("1 reviewed upstream file hash, no other source findings", flush=True)


def challenge(o, manifest):
    # Exercise the actual graph and manifest before any eligibility file is emitted.
    import copy
    from consume import layers, semantic
    from sbom import validate, PREDICATE

    graph = load(o / "core.spdx.json")
    layers(load(o / IMAGE), o / "first/image/blobs/sha256")
    valid = dict(
        _type="https://in-toto.io/Statement/v1",
        subject=[dict(name=IMAGE, digest=dict(sha256=manifest))],
        predicateType=PREDICATE,
        predicate=graph,
    )
    policy = {"manifest": manifest}
    semantic(valid, PREDICATE, policy, graph)
    missing = copy.deepcopy(graph)
    missing["packages"].pop()
    changed = copy.deepcopy(graph)
    changed["name"] = "unapproved"
    for fn, args in [
        (validate, (missing, manifest)),
        (semantic, (valid, PREDICATE, policy, changed)),
        (validate, (graph, "f" * 64)),
    ]:
        try:
            fn(*args)
        except ValueError:
            continue
        raise RuntimeError("altered SPDX or manifest passed")
    print("Real graph control and three corruption witnesses passed")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("inputs", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--container", action="store_true")
    p.add_argument("--mode", choices=("check", "trusted", "replay"), default="check")
    a = p.parse_args()
    require(
        a.mode != "trusted" or a.container, "trusted profile needs the isolated builder"
    )
    require(
        sys.flags.isolated
        and __debug__
        and sys.version_info[:3] == (3, 12, 16)
        and os.getuid() != 0,
        "build host profile",
    )
    denied(a.container)
    i, o = a.inputs.resolve(), a.output.resolve()
    require(
        not any(o.iterdir()) and not o.is_relative_to(ROOT) and not o.is_relative_to(i),
        "dirty output",
    )
    m = lock()
    if a.mode != "replay":
        fresh(m["database"])
    inventory = inputs(i, m)
    check(i)
    env = environment(o, i, m)
    os.umask(0o022)
    run(
        env, ROOT, "actionlint", "-shellcheck=", "-pyflakes=", *sorted(WF.glob("*.yml"))
    )
    require(not list(ROOT.glob(".gitleaks*")), "unreviewed scanner config")
    try:
        run(
            env,
            o,
            "gitleaks",
            "dir",
            "--redact",
            "--no-banner",
            "--ignore-gitleaks-allow",
            "-i",
            "/dev/null",
            "--report-format=json",
            "--report-path",
            o / "secrets.json",
            ROOT,
        )
    except sp.CalledProcessError as exc:
        if exc.returncode != 1:
            raise
    reviewed_hits(load(o / "secrets.json"))
    run(env, ROOT, "python3", "-IBS", "supply/test_gate.py")
    run(env, ROOT, "python3", "-BS", "quality/architecture.py")
    run(
        env,
        ROOT,
        "python3",
        "-BS",
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests",
        "-p",
        "test*arch*.py",
    )
    first = build(o / "first", i, m)
    second = build(o / "second", i, m)
    require(first == second, "non-reproducible source, OCI layout, licenses or SBOM")
    write(o / "twins.json", dict(first=first, second=second))
    for name in (IMAGE, "core.spdx.json", "licenses.json"):
        shutil.copyfile(o / "first" / name, o / name)
    challenge(o, first[IMAGE])
    outcome = audit(o, i, env, m, a.mode, first[IMAGE])
    outcome.update(
        source=first["source.zip"],
        manifest=first[IMAGE],
        sbom=first["core.spdx.json"],
        mirror_files=len(inventory),
        base=m["base"],
        database=m["database"],
        container=a.container,
        security_scope="No attribution of product safety, signer or SLSA level",
    )
    outcome = record(o, a.mode, m, outcome)
    print("Report", canonical(outcome), flush=True)
    require(
        not outcome["new_high_or_critical"],
        "new High/Critical advisory; inspect local report",
    )
    if outcome["release"] == "held":
        print(
            "::warning::Release held for High or Critical matches. No signing permitted."
        )
    if a.mode == "replay":
        print("Historical evidence only. No release or signing output.")


if __name__ == "__main__":
    main()
