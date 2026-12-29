# SPDX-License-Identifier: Apache-2.0
"""Conservative shared-runner tripwires. Inputs are produced by the pinned fleet driver."""

from collections import Counter
import json
import math
from pathlib import Path
from statistics import median
import sys

# Minimum completions per 12 s and maximum successful request p99 in ms.
BUDGET = {2: (12, 4000), 8: (36, 7000), 28: (18, 15000)}


def require(ok, why):
    if not ok:
        raise ValueError("load gate: " + why)


def verify(data):
    require(
        (data["seed"], data["warmup_s"], data["tiers"], data["repetitions"])
        == (501739, 2, list(BUDGET), 2),
        "scenario",
    )
    require(data["version"] == "1.2.0-eval", "version")
    batches = data["batches"]
    require(
        [(b["summary"]["rep"], b["summary"]["concurrency"]) for b in batches]
        == [(r, c) for r in range(2) for c in BUDGET],
        "missing window",
    )
    totals = Counter()
    teams = Counter()
    ids = set()
    for batch in batches:
        x, rows, samples = batch["summary"], batch["observations"], batch["samples"]
        n = x["concurrency"]
        complete, tail = BUDGET[n]
        require(x["window_s"] == 12 and 0 <= x["drain_s"] <= 20, "measurement or drain")
        ok = [r for r in rows if r[3] == 200]
        finished = sum(r[-1] for r in ok)
        require(x["errors"] == 0 and all(r[3] in (200, 429) for r in rows), "unexpected outcome")
        require(all(r[1] in ("atlas", "harbor") and 0 < r[5] < 95000 for r in rows), "sample")
        for row in rows:
            require(row[0] not in ids, "ID collision")
            ids.add(row[0])
        require(
            x["offered"] == len(rows)
            and x["accepted"] == x["completed"] == len(ok)
            and x["overloaded"] == len(rows) - len(ok)
            and x["attempts"] == len(rows) + x["retries"]
            and x["retries"] == sum(r[4] for r in rows)
            and x["completed_window"] == finished,
            "receipt imbalance",
        )
        require(
            finished >= complete and x["window_per_s"] == round(finished / 12, 3), "completion floor"
        )
        require(x["overloaded"] == 0 if n < 28 else 100 * x["overloaded"] <= 85 * len(rows), "pressure")
        times = sorted(r[5] for r in ok)
        pct = [round(median(times), 2), *(times[math.ceil(q * len(times)) - 1] for q in (0.95, 0.99))]
        require(x["ms"] == pct and pct[-1] <= tail, "latency")
        require(len(samples) >= 20 and all(0 <= s[0] <= 12 for s in samples), "sampling")
        for i, name in enumerate(("atlas", "harbor"), 1):
            t = x["teams"][name]
            team = [r for r in ok if r[1] == name]
            require(
                t["accepted"] == len(team) and t["completed_window"] == sum(r[-1] for r in team) >= 2,
                "team progress",
            )
            require(t["high"] == max(s[i] for s in samples) <= 16, "team capacity")
            teams[name] += len(team)
        totals.update(
            {
                k: x[k]
                for k in (
                    "attempts",
                    "retries",
                    "offered",
                    "overloaded",
                    "accepted",
                    "completed",
                    "completed_window",
                    "errors",
                )
            }
        )
    return dict(budgets=BUDGET, totals=totals, accepted_by_team=teams, measured_seconds=72)


if __name__ == "__main__":
    data = json.loads(Path(sys.argv[1]).read_text())
    result = verify(data)
    # A green summary must not override a bad sample.
    controls = []
    for field, value, label in [
        ("samples", 17, "team capacity"),
        ("observations", 503, "unexpected outcome"),
    ]:
        row = data["batches"][0][field][0]
        index = 1 if field == "samples" else 3
        old = row[index]
        row[index] = value
        try:
            verify(data)
        except ValueError as exc:
            require(label in str(exc), "wrong control")
            controls.append(label)
        else:
            raise ValueError("load control accepted")
        finally:
            row[index] = old
    print("RESULT " + json.dumps(dict(result, negative_controls=controls)))
