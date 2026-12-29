# SPDX-License-Identifier: Apache-2.0
"""Create a fresh single-principal access file. The bearer is shown only once."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from relay.contracts import GRANTS, TEAMS, identifier


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("team", choices=TEAMS)
    parser.add_argument("role", choices=GRANTS)
    parser.add_argument("actor")
    args = parser.parse_args()
    raw = secrets.token_urlsafe(32)
    entry = {
        "actor": identifier(args.actor),
        "team": args.team,
        "role": args.role,
        "sha256": hashlib.sha256(raw.encode()).hexdigest(),
    }
    os.umask(0o077)
    with args.path.open("x", encoding="utf-8") as f:
        json.dump([entry], f, indent=2)
        f.write("\n")
    print(raw)


if __name__ == "__main__":
    main()
