# SPDX-License-Identifier: Apache-2.0
"""Run after the core suite. One pinned calibration, one exact comparison, no retries."""

import argparse, sys, json, hashlib, subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from score import inputs_digest, write

PIN = "a0ae540ce9e7c385526d4371086f1e5d08e75905229dc666344c62936c888440"
GOLD = "9659233a041bda20919afdf5e48b57bec5ad7b05b54cc9a26fc2d14e15510e3c"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--model", type=Path)
    ap.add_argument("--server", type=Path)
    args = ap.parse_args()
    assert sys.flags.isolated and __debug__ and bool(args.model) == bool(args.server)
    out = args.out.resolve()
    out.mkdir(mode=0o700)
    steps = {
        "calibration": PIN,
        "reader": "not run",
        "hy-memory": "blocked",
        "hindsight": "blocked",
        "state": "held",
    }

    def record():
        write(out / "status.json", steps)

    def check(key, name, *argv):
        steps[key] = "running"
        record()
        with (out / (key + ".log")).open("xb") as log:
            r = subprocess.run(
                [
                    sys.executable,
                    "-IB",
                    str(HERE / name),
                    "--out",
                    str(out / key),
                    *argv,
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
                cwd=ROOT,
            )
        steps[key] = "completed" if r.returncode == 0 else "failed"
        record()
        r.check_returncode()

    check(
        "paired",
        "paired.py",
        "--old",
        str(args.old.resolve()),
        "--policy",
        str(HERE / "calibration.json"),
        "--pin",
        PIN,
    )
    check("history", "episodes.py")
    data = out / "history"
    ds = [json.loads(row) for row in (data / "stream.jsonl").read_text().splitlines()]
    assert inputs_digest(ds) == GOLD
    if args.server:
        check(
            "reader",
            "reader.py",
            "--data",
            str(data),
            "--server",
            str(args.server.resolve()),
            "--model",
            str(args.model.resolve()),
        )
        steps["task_decision"] = json.loads((out / "reader/quality.json").read_bytes())[
            "decision"
        ]
    steps["state"] = "data-plane checks passed"
    record()
    print(json.dumps(steps))


if __name__ == "__main__":
    main()
