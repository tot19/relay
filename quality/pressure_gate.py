# SPDX-License-Identifier: Apache-2.0
"""Replay the fixed offer schedule and account for refusals from raw attempts."""

import argparse
from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path
import random
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
SCHEDULE = [[n, 12] for _ in range(3) for n in (2, 8, 28)] + [[28, 60]]
SEED = 603117
PAIRS = (2, 5, 8, 9)
TOTALS = (
    "offered",
    "attempts",
    "first_429",
    "responses_429",
    "final_429",
    "accepted",
    "completed",
    "in_window",
    "retries",
    "dispatches",
    "refusal",
    "unexpected",
)


def require(ok, reason):
    if not ok:
        raise ValueError("pressure: " + reason)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def pct(values):
    v = sorted(values)
    return [round(median(v), 2), *(v[math.ceil(x * len(v)) - 1] for x in (0.95, 0.99))]


def check_rows(rows, summary, seconds):
    wins = [r for r in rows if r["attempts"][-1][0] == 202]
    started = [r for r in wins if r["inside"]]
    require(started, "no team progress")
    attempts = sum(len(r["attempts"]) for r in rows)
    computed = dict(
        offered=len(rows),
        attempts=attempts,
        retries=attempts - len(rows),
        first_429=sum(r["attempts"][0][0] == 429 for r in rows),
        responses_429=attempts - len(wins),
        final_429=len(rows) - len(wins),
        accepted=len(wins),
        completed=len(wins),
        in_window=len(started),
        unexpected=0,
        refusal=0,
        dispatches=sum(r["epochs"] for r in wins),
        admission_ms=pct(r["attempts"][-1][2] for r in wins),
        complete_ms=pct(r["finished"] for r in wins),
        observed_ms=pct(r["observed"] for r in wins),
        lateness_ms=pct(r["attempts"][0][1] for r in rows),
    )
    require(all(summary[k] == v for k, v in computed.items()), "accounting")
    for r in wins:
        require(
            r["epochs"] >= 1
            and not r["refused"]
            and r["observed"] >= 0
            and r["finished"] >= r["inserted"] + r["observed"] - 0.002,
            "projection",
        )
        ms = (seconds - r["offset"]) * 1000
        require(abs(ms - r["finished"]) <= 0.002 or r["inside"] == (r["finished"] <= ms), "cutoff")


def audit(data, *, baseline=False):
    expected_version = "0.5.0" if baseline else "1.2.0-eval"
    require(
        data["version"] == expected_version
        and data["seed"] == SEED
        and data["deadline_s"] == 1.7
        and data["warmup_s"] == 2
        and data["schedule"] == SCHEDULE
        and len(data["batches"]) == len(SCHEDULE)
        and data["elapsed_s"] >= 188
        and data["driver_sha256"] == digest(ROOT / "tests/pressure.py"),
        "exposure",
    )
    windows = []
    for k, (n, seconds) in enumerate(SCHEDULE):
        batch = data["batches"][k]
        rows, samples, s = batch["rows"], batch["samples"], batch["summary"]
        require(
            s["key"] == f"wave{k}"
            and s["lanes"] == n
            and s["seconds"] == seconds
            and len(rows) == n * seconds // 2
            and s["drain_s"] >= 0,
            "window",
        )
        for pos, row in enumerate(rows):
            lane, ordinal = divmod(pos, seconds // 2)
            key = f"wave{k}-{lane}-{ordinal}"
            rng = random.Random(f"{SEED}/{key}")
            team = "harbor" if lane % 4 == 1 else "atlas"
            require(
                row["key"] == key
                and row["team"] == team
                and row["offset"] == 2 * ordinal
                and row["case"] == rng.choice(("pool", "cart", "old")),
                "identity",
            )
            calls = row["attempts"]
            require(1 <= len(calls) <= 3, "attempt budget")
            for i, (code, t, end, hint, api) in enumerate(calls):
                require(code in (202, 429) and 0 <= t <= end and api == (lane + ordinal + i) % 2, "HTTP")
                if code == 429 and not baseline:
                    require(hint in ("1", "2", "4"), "retry hint")
                else:
                    require(hint is None, "unexpected hint")
                if i:
                    status, _, prior, floor, _ = calls[i - 1]
                    wait = 1000 * (int(floor) + rng.uniform(0.05, 0.25) * 2 ** (i - 1)) if floor else 90
                    require(status == 429 and t < 1700.001 and t - prior >= wait - 0.002, "retry timing")
            require(("finished" in row) == (calls[-1][0] == 202), "receipt")
        require(
            len(samples) > 3
            and all(0 <= v[0] <= seconds and len(v) == 11 for v in samples)
            and all(a[0] < b[0] for a, b in zip(samples, samples[1:])),
            "sampler",
        )
        check_rows(rows, s, seconds)
        for name, index in (("atlas", 1), ("harbor", 4)):
            part = s["teams"][name]
            check_rows([r for r in rows if r["team"] == name], part, seconds)
            require(
                part["max_pending"] == max(v[index] for v in samples) <= 16
                and part["max_age_s"] == max(v[index + 1] for v in samples),
                "queue bounds",
            )
        windows.append({**{k: s[k] for k in TOTALS}, "peer_refusals": s["teams"]["harbor"]["final_429"]})
    return windows


def compare(old, new):
    require(
        len(old) == len(new) == 10 and all(a["offered"] == b["offered"] for a, b in zip(old, new)),
        "pairs",
    )
    diffs = [(new[i]["attempts"] - old[i]["attempts"]) / new[i]["offered"] for i in PAIRS]
    return dict(
        deltas=[round(x, 5) for x in diffs],
        median=round(median(diffs), 5),
        fewer=sum(d < 0 for d in diffs),
        peer_refusals=sum(w["peer_refusals"] for w in new),
        totals={
            name: {k: sum(w[k] for w in group) for k in TOTALS}
            for name, group in (("reference", old), ("candidate", new))
        },
    )


def guard(result):
    require(result["fewer"] >= 3 and result["median"] < 0, "paired attempts")
    require(result["peer_refusals"] == 0, "final Harbor refusal")


def controls(data, old):
    killed = []
    for why in ("identity", "accounting", "retry hint", "queue bounds", "retry timing", "receipt"):
        copy = deepcopy(data)
        b = copy["batches"][0]
        if why == "identity":
            b["rows"][0]["team"] = "harbor"
        elif why == "accounting":
            b["summary"]["in_window"] += 1
        elif why == "queue bounds":
            b["samples"][0][1] = 17
        elif why == "receipt":
            del next(r for r in b["rows"] if "finished" in r)["finished"]
        else:
            attempt = next(
                r["attempts"] for w in copy["batches"] for r in w["rows"] if len(r["attempts"]) > 1
            )
            if why == "retry hint":
                attempt[0][3] = None
            else:
                attempt[1][1] = attempt[0][2]
        try:
            audit(copy)
        except ValueError as exc:
            require(str(exc) == "pressure: " + why, "unrelated mutant")
            killed.append(why)
        else:
            raise ValueError("surviving pressure mutant")
    for why, new in [
        ("paired attempts", old),
        ("final Harbor refusal", [dict(w, attempts=w["offered"]) for w in old]),
    ]:
        try:
            guard(compare(old, new))
        except ValueError as exc:
            require(str(exc) == "pressure: " + why, "guard mutant")
            killed.append(why)
        else:
            raise ValueError("unguarded comparison")
    return killed


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("candidate", type=Path)
    p.add_argument("--baseline", type=Path)
    args = p.parse_args()
    ref = json.loads((ROOT / "quality/reference.json").read_text())
    record = json.loads(args.candidate.read_text())
    new = audit(record)
    if args.baseline:
        prior = json.loads(args.baseline.read_text())
        require(
            digest(args.baseline) == ref["sha256"]
            and audit(prior, baseline=True) == ref["windows"]
            and prior["machine"] == record["machine"],
            "reference",
        )
    result = compare(ref["windows"], new)
    result["source"] = digest(args.candidate)
    result["baseline"] = ref["sha256"]
    result["negative_controls"] = controls(record, ref["windows"])
    print("RESULT " + json.dumps(result), flush=True)
    guard(result)
