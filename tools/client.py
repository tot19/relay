# SPDX-License-Identifier: Apache-2.0
"""Authenticated terminal client for the shared loopback API. Read optional JSON from stdin."""

import argparse
import http.client
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from relay.pacing import next_retry


def exchange(send, seconds: int, key: str):
    deadline = time.monotonic() + seconds
    reply = send()
    for i in range(4):
        if reply[0] != 429:
            break
        wait = next_retry(reply[2], i, key, deadline - time.monotonic())
        if wait is None:
            break
        time.sleep(wait)
        if time.monotonic() >= deadline:
            break
        reply = send()
    return reply


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--token-file", required=True, type=Path)
    p.add_argument("--port", default=8765, type=int)
    p.add_argument(
        "--retry-for", default=0, type=int, help="Allow up to four hinted retries within 1-60 seconds"
    )
    p.add_argument("--post", action="store_true", help="read one JSON object from stdin")
    p.add_argument("route", help="board, signals, work/RUN-..., ... (omit /api/v1/)")
    args = p.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", args.route):
        p.error("Invalid API route.")
    f = args.token_file
    if f.is_symlink() or not f.is_file() or f.stat().st_mode & 0o077:
        p.error("Use a private token file with mode 0600.")
    headers = {
        "Authorization": "Bearer " + f.read_text().strip(),
        "Content-Type": "application/json",
        "X-Relay-Client": "1",
    }
    body = json.load(sys.stdin) if args.post else None
    data = json.dumps(body) if args.post else None
    key = body.get("event_id") if isinstance(body, dict) else None
    if not 0 <= args.retry_for <= 60 or (args.retry_for and (not isinstance(key, str) or not key)):
        p.error("Use 1-60 seconds and a stable event_id to enable retries.")

    def send():
        conn = http.client.HTTPConnection("127.0.0.1", args.port, timeout=90)
        try:
            conn.request("POST" if args.post else "GET", "/api/v1/" + args.route, data, headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read()), response.getheader("Retry-After")
        finally:
            conn.close()

    status, result, _ = exchange(send, args.retry_for, key)
    print(json.dumps(result, indent=2))
    return 0 if status in (200, 202) else 1


if __name__ == "__main__":
    sys.exit(main())
