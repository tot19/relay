# SPDX-License-Identifier: Apache-2.0
"""Two phases. Only acquisition opens public HTTPS URLs. Use -IB for both."""

import argparse, concurrent.futures, datetime as dt, hashlib, json, re, shutil, tarfile, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "supply"
PIN = "4708c4c3b6ea0d2851c0c83fe0cc5b0c885d42fa53f212c5cc85a1b1ddb710a9"
HEX = r"[0-9a-f]{64}"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def unique(items):
    require(len(items) == len(dict(items)), "duplicate JSON key")
    return dict(items)


def load(file):
    return json.loads(file.read_bytes(), object_pairs_hook=unique)


def sha(path):
    require(
        path.is_file() and path.resolve() == path.absolute(),
        "missing or linked input " + path.name,
    )
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def lock():
    path = HERE / "materials.json"
    require(sha(path) == PIN, "changed materials or policy")
    return load(path)


def checkfile(path, h):
    require(re.fullmatch(HEX, h) and sha(path) == h, "digest mismatch for " + path.name)


def wheels():
    return load(ROOT / "licenses/application.json")["distributions"]


def vintage(db, now=None):
    when = dt.datetime.fromisoformat(db["built"])
    age = ((now or dt.datetime.now(dt.timezone.utc)) - when).total_seconds()
    require(
        when.tzinfo is not None and age >= 0 and db["max_age_hours"] == 120,
        "future or invalid advisory clock",
    )
    return "fresh" if age <= 120 * 3600 else "stale"


def fresh(db, now=None):
    require(vintage(db, now) == "fresh", "stale vulnerability database")


def download(path, url, h, bearer=None):
    require(url.startswith("https://"), "HTTPS required")
    path.parent.mkdir(exist_ok=True, parents=True)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Relay-OSS-Materials/1.0 (+https://github.com/tot19/relay)"
        },
    )
    if bearer:
        # Anonymous docker.io token is never forwarded on a redirect.
        require(
            url.startswith("https://registry-1.docker.io/v2/library/python/"),
            "token scope",
        )
        req.add_unredirected_header("Authorization", "Bearer " + bearer)
        if "/manifests/" in url:
            req.add_header("Accept", "application/vnd.oci.image.manifest.v1+json")
    with urllib.request.urlopen(req, timeout=120) as src, path.open("xb") as fp:
        require(src.geturl().startswith("https://"), "redirect downgrade")
        shutil.copyfileobj(src, fp)
    checkfile(path, h)


def descriptors(manifest):
    for d in [manifest["config"], *manifest["layers"]]:
        require(re.fullmatch("sha256:" + HEX, d["digest"]), "OCI descriptor")
        yield d["digest"][7:]


def inputs(folder, m, *, acquire=False):
    vintage(m["database"])
    items = []
    for repo, action in m["actions"].items():
        for name, h in action["files"].items():
            items.append(
                (
                    folder / repo / name,
                    "https://raw.githubusercontent.com/"
                    + repo
                    + "/"
                    + action["sha"]
                    + "/"
                    + name,
                    h,
                )
            )
    for row in wheels():
        items.append((folder / "wheels" / row["wheel"], row["source"], row["sha256"]))
    for tool in m["tools"].values():
        items.append(
            (folder / "archives" / tool["archive"], tool["url"], tool["sha256"])
        )
    items.append(
        (folder / "archives/db.tar.zst", m["database"]["url"], m["database"]["sha256"])
    )
    if acquire:
        require(not any(folder.iterdir()), "mirror must be empty")
        with concurrent.futures.ThreadPoolExecutor(4) as ex:
            list(ex.map(lambda x: download(*x), items))
    files = set()
    for p, url, h in items:
        checkfile(p, h)
        files.add(p)
    for name, tool in m["tools"].items():
        src = folder / "archives" / tool["archive"]
        target = folder / "bin" / name
        if acquire:
            target.parent.mkdir(exist_ok=True)
            if tool["member"]:
                with tarfile.open(src) as archive:
                    selected = [
                        x for x in archive if x.name == tool["member"] and x.isfile()
                    ]
                    require(len(selected) == 1, "archive member mismatch")
                    with (
                        archive.extractfile(selected[0]) as f,
                        target.open("xb") as out,
                    ):
                        shutil.copyfileobj(f, out)
            else:
                shutil.copyfile(src, target)
            target.chmod(0o755)
        checkfile(target, tool["binary_sha256"])
        files.add(target)
    blobs = folder / "base/blobs/sha256"
    base = m["base"].split("@sha256:")[1]
    if acquire:
        with urllib.request.urlopen(
            "https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/python:pull",
            timeout=30,
        ) as f:
            token = json.load(f)["token"]
        url = "https://registry-1.docker.io/v2/library/python/"
        download(blobs / base, url + "manifests/sha256:" + base, base, token)
    checkfile(blobs / base, base)
    files.add(blobs / base)
    for h in descriptors(load(blobs / base)):
        if acquire:
            download(blobs / h, url + "blobs/sha256:" + h, h, token)
        checkfile(blobs / h, h)
        files.add(blobs / h)
    check_set(folder, files)
    return files


def check_set(folder, files):
    found = set()
    for path in folder.rglob("*"):
        require(
            not path.is_symlink() and (path.is_dir() or path.is_file()),
            "linked or special material",
        )
        if path.is_file():
            found.add(path)
    require(found == files, "extra or missing material")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path)
    p.add_argument("--acquire", action="store_true")
    args = p.parse_args()
    print(
        "Checked",
        len(inputs(args.directory.resolve(), lock(), acquire=args.acquire)),
        "materials",
    )
