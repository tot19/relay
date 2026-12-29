# SPDX-License-Identifier: Apache-2.0
"""Build or verify a deterministic source-only archive from an explicit file list."""

import argparse
import hashlib
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from relay import VERSION  # noqa: E402

PREFIX = f"relay-ops-lab-{VERSION}/"
LIST = ROOT / "tools" / "files.txt"


def sources():
    content = {}
    for name in LIST.read_text(encoding="utf-8").splitlines():
        path = ROOT / name
        if (
            not name
            or path.is_symlink()
            or not path.is_file()
            or path.resolve() != path
            or Path(name).is_absolute()
            or name in content
            or path.stat().st_size > 512_000
        ):
            raise SystemExit(f"Unexpected release entry {name!r}")
        content[name] = path.read_bytes()
    sums = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(content.items())
    )
    return {**content, "SHA256SUMS": sums.encode()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--verify", action="store_true")
    options = parser.parse_args()
    content = sources()
    if not options.verify:
        with ZipFile(options.output, "x") as z:
            for name, data in sorted(content.items()):
                info = ZipInfo(PREFIX + name, (2026, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                z.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(options.output) as z:
        if z.namelist() != [PREFIX + key for key in sorted(content)] or z.testzip():
            raise SystemExit("Unexpected archive manifest")
        for name, data in content.items():
            if z.read(PREFIX + name) != data:
                raise SystemExit(f"Byte mismatch in {name}")
    print(
        f"Verified {len(content)} files. SHA-256 {hashlib.sha256(options.output.read_bytes()).hexdigest()}"
    )


if __name__ == "__main__":
    main()
