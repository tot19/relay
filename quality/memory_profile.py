# SPDX-License-Identifier: Apache-2.0
"""Read pinned upstream files or verify that no optional memory package entered any Relay lock."""

import json
from hashlib import sha256
from email.parser import BytesParser
from pathlib import Path
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def verify(upstream=None):
    assert __debug__
    profile = json.loads((ROOT / "licenses/memory.json").read_text())
    remote = profile["review_only"]
    assert profile["runtime"] == {
        "provider": "postgres-exact",
        "extra_packages": [],
        "outbound_calls": False,
    }
    assert remote["enabled"] is False and remote["redistributed"] is False
    assert remote["source"] == "https://github.com/Tencent-Hunyuan/Hy-Memory"
    assert remote["spdx"] == "Apache-2.0" and remote["wheel"]["version"] == "2.0.17"
    assert (
        remote["wheel"]["sha256"]
        == "eabe174c46ecc20742d762ec3e77fc11a33899e817a56a461a6e767690f6b7d1"
    )
    assert remote["observed"]["hy_memory/config.py"]["same"] is False
    for lock in ROOT.glob("requirements-*.lock"):
        assert not any(
            x in lock.read_text().lower().replace("_", "-")
            for x in ["hy-memory", "chromadb==", "kuzu=="]
        )
    if upstream is not None:
        upstream = Path(upstream)
        for key, digest in remote["files"].items():
            assert sha256((upstream / key).read_bytes()).hexdigest() == digest
        wheel = upstream / remote["wheel"]["name"]
        assert sha256(wheel.read_bytes()).hexdigest() == remote["wheel"]["sha256"]
        with ZipFile(wheel) as z:
            info = "hy_memory-2.0.17.dist-info/"
            assert z.read(info + "licenses/LICENSE") == (upstream / "LICENSE").read_bytes()
            headers = BytesParser().parsebytes(z.read(info + "METADATA"))
            assert headers["Name"] == "hy-memory" and headers["Version"] == "2.0.17"
            assert headers.get_all("Requires-Dist") == remote["wheel"]["requirements"]
            for path, b in remote["observed"].items():
                assert sha256(z.read(path)).hexdigest() == b["wheel"]
                assert b["same"] == (z.read(path) == (upstream / path).read_bytes())
    return dict(
        provider="postgres-exact",
        optional_provider=False,
        upstream_files=bool(upstream),
        dependency_locks=len(list(ROOT.glob("requirements-*.lock"))),
        version=remote["wheel"]["version"],
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    print("RESULT " + json.dumps(verify(*sys.argv[1:])))
