# SPDX-License-Identifier: Apache-2.0
"""Disposable multi-user evaluation on one trusted machine. All data removed on exit."""

import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from shared_smoke import System


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="verify the seed with the terminal client and exit"
    )
    args = parser.parse_args()
    if os.getenv("TEST_PROVIDER", "rules") != "rules":
        parser.error("This launcher uses the rules profile. Use multi.py for other profiles.")
    if not all(os.getenv(x) for x in ("PG_BIN", "TEMPORAL_BIN")):
        parser.error("Set PG_BIN (directory) and TEMPORAL_BIN (executable). See README.")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="relay-trial-") as folder, ExitStack() as stack:
        home = Path(folder)
        system = System(home, stack)
        if os.getenv("RELAY_MCP", "off") == "enabled":
            system.env["RELAY_MCP"] = "enabled"
        system.start()
        work = system.call("avi", "/api/signals", {"case": "pool", "event_id": "demo-seed"})
        client = [
            sys.executable,
            "tools/client.py",
            "--port",
            str(system.api_port),
            "--token-file",
            str(home / "bea"),
        ]
        import json

        assert json.loads(system.shell(*client, "work/" + work["id"]))["status"] == "approval"
        print(
            f"Shared trial   http://127.0.0.1:{system.api_port}/#/atlas/inbox/{work['id']}", flush=True
        )
        print(
            f"Individual test tokens in {folder}  (avi operator, bea lead, dev viewer, cal Harbor lead).",
            flush=True,
        )
        print(
            "Open / for the other team. Ctrl+C ends the trial and deletes its temporary data.",
            flush=True,
        )
        if not args.check:
            try:
                while all(p.poll() is None for p in (system.api, system.worker, system.server)):
                    time.sleep(1)
                raise SystemExit("A trial service exited.")
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
