#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Only on disposable GitHub-hosted Linux VMs with no runner credentials in the container.
set -euo pipefail
umask 077
case "${1-}" in check|trusted|replay) ;; *) exit 64 ;; esac
[[ $# == 1 && "$PWD" == "$(pwd -P)" ]]
src="$(pwd -P)"
base='docker.io/library/python:3.12.16-slim-bookworm@sha256:139b4d7d7a59d354cc889099e972f4b3e1652b71ee03209024e74c76660d8ac7'
dir="$(mktemp -d "$RUNNER_TEMP/relay.XXXXXXXX")"
mkdir "$dir/in" "$dir/out"
docker pull --platform linux/amd64 "$base"
flags=(--rm --pull=never --platform linux/amd64 --user "$(id -u):$(id -g)"
  --cap-drop=ALL --security-opt=no-new-privileges --read-only --pids-limit=384
  --memory=6g --tmpfs /tmp:rw,nosuid,nodev,size=1g
  --mount "type=bind,src=$src,dst=/src,readonly" --workdir /src)
docker run "${flags[@]}" --mount "type=bind,src=$dir/in,dst=/in" \
  "$base" python3 -IB supply/materials.py /in --acquire
docker run "${flags[@]}" --network none \
  --mount "type=bind,src=$dir/in,dst=/in,readonly" \
  --mount "type=bind,src=$dir/out,dst=/out" \
  "$base" python3 -IB supply/pipeline.py /in /out --container --mode "$1"
if [[ "$1" != trusted ]]; then test ! -e "$dir/out/publishability"; exit 0; fi
[[ "$1" == trusted ]]
# The build receives no runner command files. Emit only reviewed, bounded encodings.
cd "$dir/out"
for f in publishability relay-core.manifest.json core.spdx.json; do
  test -f "$f" && test ! -L "$f"
done
test "$(cat publishability)" = 'eligible'
test "$(wc -c < core.spdx.json)" -le 210000
echo "digest=$(sha256sum relay-core.manifest.json | cut -c1-64)" >> "$GITHUB_OUTPUT"
echo "sbom=$(sha256sum core.spdx.json | cut -c1-64)" >> "$GITHUB_OUTPUT"
data="$(base64 -w0 core.spdx.json)"
for i in 0 1 2; do
  printf 'part%s=%s\n' "$i" "${data:$((100000*i)):100000}" >> "$GITHUB_OUTPUT"
done
