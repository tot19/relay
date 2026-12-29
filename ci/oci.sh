#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Build a local OCI layout from a pre-acquired, approved CPython manifest. No container daemon or push.
set -eu
cd "$(dirname "$0")/.."
: "${RELAY_BASE_OCI:?Path to the mirrored Python base layout}"
: "${RELAY_WHEELS:?Path to the mirrored wheels}"
: "${RELAY_OUTPUT:?New absolute path for the output layout}"
case "$RELAY_OUTPUT" in /*) test ! -e "$RELAY_OUTPUT" ;; *) exit 1 ;; esac
profile=${PROFILE:-core}
set -- -r requirements-shared.lock
case "$profile" in
  core) ;;
  mcp|oidc) set -- "$@" -r "requirements-$profile.lock" ;;
  *) exit 1 ;;
esac
umoci --version | grep -q '^umoci version 0\.6\.0$'
export PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1
python3 -S tools/check_profile.py --wheelhouse "$RELAY_WHEELS"
umask 022
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
root="$tmp/root"
app="$root/opt/relay"
mkdir -p "$app"
# No environment, virtualenv, cache, generated credentials or arbitrary directory copies.
python3 -IS - "$app" <<'PY'
import pathlib,shutil,sys
dest=pathlib.Path(sys.argv[1])
for name in pathlib.Path("tools/files.txt").read_text().splitlines():
    if name in ("LICENSE","NOTICE","THIRD_PARTY.md","multi.py","fixtures/cases.json",
                "shared/schema.sql") or name.startswith("web/") or (
                name.startswith(("relay/","shared/")) and name.endswith(".py")):
        src=pathlib.Path(name)
        if src.resolve()!=pathlib.Path.cwd()/name or src.is_absolute() or ".." in src.parts:
            raise SystemExit("Invalid source entry")
        out=dest/src
        out.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(src,out)
PY
python3 -m pip install --isolated --no-index --find-links "$RELAY_WHEELS" --no-cache-dir --no-compile \
  --target "$app/lib" "$@"
# pip --target hashes generated console scripts including their local shebang.
# Scripts are excluded below. Remove exactly their orphaned RECORD rows in staging,
# preserving every installed package file, license and upstream wheel unchanged.
python3 -IS - "$app/lib" <<'PY'
import csv, pathlib, re, sys
lib = pathlib.Path(sys.argv[1])
for record in sorted(lib.glob("*.dist-info/RECORD")):
    with record.open(newline="",encoding="utf-8") as stream:
        rows = list(csv.reader(stream, strict=True))
    keep = []
    for row in rows:
        entry = pathlib.PurePosixPath(row[0])
        if entry.is_absolute() or ".." in entry.parts:
            script = re.fullmatch(r"\.\./\.\./bin/([a-zA-Z0-9_.-]+)", row[0])
            if not script or not (lib / "bin" / script[1]).is_file():
                raise SystemExit("Unexpected external RECORD entry")
            continue
        keep.append(row)
    if len(keep) != len(rows):
        with record.open("w",newline="",encoding="utf-8") as stream:
            csv.writer(stream).writerows(keep)
PY
# Exercise the exact files being packaged with no ambient site-packages.
(cd "$app" && PYTHONPATH="$app/lib" python3 -BS -c \
 'from shared.api import application; from shared.investigation import Investigation; application(8765)')
if [ "$profile" = mcp ]; then
  (cd "$app" && PYTHONPATH="$app/lib" RELAY_MCP=enabled python3 -BS -c \
   'from shared.api import application; application(8765)')
fi
if [ "$profile" = oidc ]; then
  (cd "$app" && PYTHONPATH="$app/lib" python3 -BS -c 'import jwt,cryptography')
fi
tar --sort=name --mtime='@0' --owner=0 --group=0 --numeric-owner --mode='u+rwX,go+rX,go-w' \
  --exclude='opt/relay/lib/bin' -C "$root" -cf "$tmp/app.tar" opt

# Copy only the pinned manifest, config and referenced blobs. Tag the private copy for umoci.
python3 -IS - "$RELAY_BASE_OCI" "$RELAY_OUTPUT" <<'PY'
from hashlib import sha256
import json,pathlib,shutil,sys
src,out=map(pathlib.Path,sys.argv[1:])
expected="sha256:139b4d7d7a59d354cc889099e972f4b3e1652b71ee03209024e74c76660d8ac7"
out.mkdir()
(out/"blobs/sha256").mkdir(parents=True)
def transfer(digest):
    raw=digest.removeprefix("sha256:")
    if len(raw)!=64 or not all(c in "0123456789abcdef" for c in raw):
        raise SystemExit("Bad descriptor")
    path=pathlib.Path("blobs/sha256")/raw
    shutil.copyfile(src/path,out/path)
    if sha256((out/path).read_bytes()).hexdigest()!=raw:
        raise SystemExit("Base digest mismatch")
    return out/path
manifest=transfer(expected)
doc=json.loads(manifest.read_text())
for item in [doc["config"],*doc["layers"]]:
    transfer(item["digest"])
index=dict(schemaVersion=2,mediaType="application/vnd.oci.image.index.v1+json",manifests=[
    dict(mediaType=doc["mediaType"],digest=expected,size=manifest.stat().st_size,
         annotations={"org.opencontainers.image.ref.name":"relay"})])
(out/"index.json").write_text(json.dumps(index))
(out/"oci-layout").write_text(json.dumps({"imageLayoutVersion":"1.0.0"}))
PY
umoci raw add-layer --image "$RELAY_OUTPUT:relay" --compress gzip \
  --history.created 2026-01-01T00:00:00Z --history.created_by "Relay app $profile" "$tmp/app.tar"
umoci config --image "$RELAY_OUTPUT:relay" --no-history --config.user 10001:10001 \
  --config.workingdir /opt/relay --config.env PYTHONPATH=/opt/relay/lib \
  --config.env HOME=/tmp --config.env PYTHONDONTWRITEBYTECODE=1 --config.env PYTHONUNBUFFERED=1 \
  --config.env RELAY_DEPLOYMENT=kubernetes --config.env PIP_NO_INDEX=1 \
  --config.label org.opencontainers.image.title=Relay --config.label org.opencontainers.image.version=1.2.0-eval \
  --config.cmd python --config.cmd multi.py --config.cmd serve --config.exposedports 8765/tcp
umoci gc --layout "$RELAY_OUTPUT"
umoci stat --image "$RELAY_OUTPUT:relay" > /dev/null
python3 -IS - "$RELAY_OUTPUT" <<'PY'
from hashlib import sha256
import json,pathlib,sys
out=pathlib.Path(sys.argv[1])
def blob(desc):
    raw=(out/"blobs/sha256"/desc["digest"][7:]).read_bytes()
    if len(raw)!=desc["size"] or "sha256:"+sha256(raw).hexdigest()!=desc["digest"]:
        sys.exit("Corrupt image")
    return raw
ref,=json.loads((out/"index.json").read_text())["manifests"]
manifest=json.loads(blob(ref))
for desc in manifest["layers"]:
    blob(desc)
cfg=json.loads(blob(manifest["config"]))["config"]
if cfg["Cmd"]!=["python","multi.py","serve"] or cfg["User"]!="10001:10001" or cfg["WorkingDir"]!="/opt/relay":
    sys.exit("Unexpected command or user")
print("Verified local OCI manifest",ref["digest"])
PY
