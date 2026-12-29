# SPDX-License-Identifier: Apache-2.0
"""Verify the core image at a different installer path. No daemon or registry."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def image_id(folder):
    (record,) = json.loads((folder / "index.json").read_text())["manifests"]
    return record["digest"]


def verify(first):
    with tempfile.TemporaryDirectory(prefix="relay-rebuild-") as tmp:
        root = Path(tmp)
        envdir = root / "fresh-build-environment"
        second = root / "alternate"
        env = dict(os.environ, RELAY_OUTPUT=str(second), PROFILE="core", PIP_NO_INDEX="1")
        subprocess.run([sys.executable, "-I", "-m", "venv", envdir], env=env, check=True)
        env["PATH"] = str(envdir / "bin") + os.pathsep + env["PATH"]
        subprocess.run(["sh", "ci/oci.sh"], env=env, check=True, stdout=subprocess.DEVNULL)
        a, b = image_id(first), image_id(second)
        if a != b:
            raise SystemExit(f"Core OCI digest differs between environments: {a} {b}")
        print("Matched independent core image", a)


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
