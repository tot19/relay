# SPDX-License-Identifier: Apache-2.0
"""Read a checkout strictly as data. Launch from a separately trusted copy with -IBS."""

import hashlib
import json
import re
import stat
import sys
from pathlib import Path

# Exact 261-file tree at c4c5fa835a6652128eb955a04269d0c05df4c01ecb34bb59d177924884ae40a5.
LEGACY = "51f7d78707aea9c758218bbaae1b9b3262fda7576f41801a5c4296c897d61c51"
VERIFY = ".github/workflows/verify.yml"
SLOT = re.compile(rb'("TREE_SHA256": ")([0-9a-f]{64})(")')


def normalized(data):
    """The one self-reference is bound to the independently expected value at verification."""
    (match,) = SLOT.finditer(data)
    return (
        data[: match.start(2)] + b"0" * 64 + data[match.end(2) :],
        match[2].decode(),
    )


def inventory(root):
    entries = {}
    declared = None
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise ValueError("checkout must be a directory")
    pending = [root]
    total = 0
    while pending:
        directory = pending.pop()
        for path in directory.iterdir():
            s = path.lstat()
            if path == root / ".git" and stat.S_ISDIR(s.st_mode):
                continue
            if stat.S_ISDIR(s.st_mode):
                pending.append(path)
                continue
            if not stat.S_ISREG(s.st_mode) or s.st_mode & 0o111 or s.st_nlink != 1:
                raise ValueError("special, linked or executable input")
            total += s.st_size
            if total > 16 * 1024 * 1024 or len(entries) >= 512:
                raise ValueError("unexpected input size")
            name = path.relative_to(root).as_posix()
            body = path.read_bytes()
            if name == VERIFY:
                body, declared = normalized(body)
            entries[name] = hashlib.sha256(body).hexdigest()
    raw = json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest(), declared


def verify(candidate, expected, base=None):
    if not re.fullmatch("[0-9a-f]{64}", expected):
        raise ValueError("missing independent approval")
    if base is not None:
        base_digest, anchor = inventory(base)
        if (base_digest, anchor) not in {(LEGACY, None), (expected, expected)}:
            raise ValueError(
                "base is neither the frozen bootstrap nor the approved tree"
            )
    if inventory(candidate) != (expected, expected):
        raise ValueError("unapproved candidate or modified declaration")


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4) or not (sys.flags.isolated and sys.flags.no_site):
        raise SystemExit("python3 -IBS trusted/preflight.py candidate EXPECTED [base]")
    verify(
        Path(sys.argv[1]),
        sys.argv[2],
        Path(sys.argv[3]) if len(sys.argv) == 4 else None,
    )
    print("Reviewed tree matched before repository commands")
