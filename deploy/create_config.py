# SPDX-License-Identifier: Apache-2.0
"""Create fresh local evaluation secrets in a new directory outside the source tree."""

import os
from pathlib import Path
import secrets
import sys

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python deploy/create_config.py PRIVATE_DIRECTORY")
    target = Path(sys.argv[1]).resolve()
    if target.is_relative_to(Path(__file__).resolve().parents[1]):
        sys.exit("Choose a private directory outside this project.")
    os.umask(0o077)
    target.mkdir(mode=0o700, exist_ok=False)
    keys = {
        name: secrets.token_urlsafe(36)
        for name in ("RELAY_APP_PASSWORD", "RELAY_PG_ADMIN", "RELAY_HISTORY_PASSWORD")
    }
    with (target / "compose.env").open("x") as file:
        for name, value in keys.items():
            print(name + "=" + value, file=file)
    with (target / "db-pass").open("x") as file:
        print(keys["RELAY_APP_PASSWORD"], file=file)
