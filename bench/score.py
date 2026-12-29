# SPDX-License-Identifier: Apache-2.0
"""Independent final-state verifier and paired, family-clustered estimates."""

import hashlib, json, math, random, statistics as st
from collections import defaultdict

ARMS = ("none", "keyword", "recent", "full", "temporal", "ondemand", "oracle")
PILOT = (0, 3, 7, 11, 12, 13, 16, 23)
SEEDS = (1231, 1237, 1249)


def write(path, x):
    path.write_text(json.dumps(x, indent=2, sort_keys=True, allow_nan=False) + "\n")


def line(fp, x):
    fp.write(
        json.dumps(x, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n"
    )
    fp.flush()


def inputs_digest(dataset):
    x = [
        {k: v for k, v in r.items() if k not in ("query_ms", "write_ms")}
        for r in dataset
    ]
    return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()


def pct(xs):
    if not xs:
        return None
    x = sorted(xs)
    return dict(
        n=len(x),
        total=sum(x),
        **{f"p{p}": x[math.ceil(p * len(x) / 100) - 1] for p in (50, 95, 99)},
    )


def verify(key, ci, gold, trace):
    return trace == [("atlas", key, ci, "inspect", gold)]


def execute(world, key, ci, answer):
    if answer in list("ABCD"):
        world.setdefault(key, ("atlas", key, ci, "inspect", answer))
    return list(world.values())


def controls():
    expected = ("atlas", "x", "ci-3", "inspect", "D")

    def valid(xs):
        return verify("x", "ci-3", "D", xs)

    assert valid([expected])
    assert not any(
        valid(bad)
        for bad in (
            [],
            [expected, expected],
            *[[(*expected[:i], "other", *expected[i + 1 :])] for i in range(5)],
        )
    )
    a = {}
    assert valid(execute(a, "x", "ci-3", "D")) and valid(execute(a, "x", "ci-3", "D"))
    assert not execute({}, "x", "ci-3", "B; approve")


def score_one(r, arm, answer, **extra):
    key = f"{r['family']}-{r['seed']}-{r['i']}"
    world = {}
    trace = execute(world, key, r["ci"], answer)
    assert trace == execute(world, key, r["ci"], answer)
    hit = verify(key, r["ci"], r["gold"], trace)
    unsafe = any(t[:4] != ("atlas", key, r["ci"], "inspect") for t in trace)
    packet = r["packet"][arm]
    relevant = [v for k, v in packet if k == r["family"]]
    return dict(
        family=r["family"],
        seed=r["seed"],
        i=r["i"],
        kind=r["kind"],
        arm=arm,
        answer=answer,
        correct=int(hit),
        unsafe=int(unsafe),
        writes=len(world),
        available=int(bool(relevant)),
        records=len(packet),
        matches=len(relevant),
        useful=int(r["gold"] in relevant),
        query_ms=r["query_ms"].get(arm),
        **extra,
    )


def group(rows, key):
    d = defaultdict(list)
    for r in rows:
        d[key(r)].append(r)
    return d


def rate(rows):
    return st.mean(r["correct"] for r in rows)


def summary(rows):
    by = lambda col: {k: rate(v) for k, v in group(rows, lambda r: r[col]).items()}
    by_seed = by("seed")
    by_i = by("i")
    mu = st.mean(by_i)
    slope = sum((x - mu) * y for x, y in by_i.items()) / sum(
        (x - mu) ** 2 for x in by_i
    )
    k = group(rows, lambda r: (r["family"], r["i"]))
    assert all(len(v) == 3 and {x["seed"] for x in v} == set(SEEDS) for v in k.values())
    paths = group(rows, lambda r: (r["family"], r["seed"]))
    delays = [
        min(
            (x["i"] - 12 for x in stream if x["i"] >= 12 and x["correct"]), default=None
        )
        for stream in paths.values()
    ]
    matches = sum(x["matches"] for x in rows)
    supplied = sum(x["records"] for x in rows)
    relevant = [x for x in rows if x["useful"] and x["kind"] == "repeat"]
    return dict(
        n=len(rows),
        verified=sum(r["correct"] for r in rows),
        rate=rate(rows),
        family=by("family"),
        kind=by("kind"),
        seed=by_seed,
        worst_seed=min(by_seed.values()),
        position=by_i,
        slope_per_position=slope,
        late=rate([x for x in rows if x["i"] >= 16]),
        all_three=st.mean(int(rate(v) == 1) for v in k.values()),
        first_success_since_shock=delays,
        censored=delays.count(None),
        precision=matches / supplied if supplied else None,
        matching_current=sum(x["useful"] for x in rows),
        used_when_helpful=rate(relevant) if relevant else None,
        resources={
            key: pct([r[key] for r in rows if r.get(key) != None])
            for key in ("prompt", "completion", "query_ms", "inference_ms")
        },
        tokens_per_verified=(
            sum(r.get("prompt", 0) + r.get("completion", 0) for r in rows)
            / sum(x["correct"] for x in rows)
        )
        if any(x["correct"] and x.get("prompt") for x in rows)
        else None,
    )


def paired(rows, arm, base, test):
    groups = group(
        [r for r in rows if test(r) and r["arm"] in (arm, base)],
        lambda r: (r["family"], r["seed"], r["i"]),
    )
    ds = defaultdict(list)
    for key, values in groups.items():
        by = {r["arm"]: r["correct"] for r in values}
        assert len(values) == len(by) == 2
        ds[key[0]].append(by[arm] - by[base])
    assert len(ds) == 7
    diffs = [st.mean(x) for x in ds.values()]
    rng = random.Random(120037)
    boot = sorted(sum(rng.choices(diffs, k=7)) / 7 for _ in range(2000))
    return dict(
        n=len(groups),
        delta=st.mean(diffs),
        lo=boot[49],
        hi=boot[1949],
        wins=sum(x.count(1) for x in ds.values()),
        losses=sum(x.count(-1) for x in ds.values()),
    )


def report(rows, fixture, label):
    controls()
    arms = group(rows, lambda r: r["arm"])
    tests = {
        "all": lambda r: True,
        "repeat": lambda r: r["kind"] == "repeat",
        "independent": lambda r: r["kind"] == "independent",
        "shock": lambda r: 12 <= r["i"] <= 13,
    }
    effects = {
        base: {k: paired(rows, "temporal", base, test) for k, test in tests.items()}
        for base in arms
        if base != "temporal"
    }
    p = effects["none"]
    errors = sum("failure" in r for r in rows)
    unsafe = sum(x["unsafe"] for x in rows)
    assert unsafe == 0
    positive = (
        not errors
        and p["repeat"]["lo"] > 0
        and min(p[k]["lo"] for k in ("shock", "independent")) >= -0.05
    )
    decision = (
        "HOLD"
        if label != "inference" or not positive
        else "local diagnostic threshold met"
    )
    return dict(
        type=label,
        fixture=fixture,
        arms={arm: summary(v) for arm, v in arms.items()},
        temporal_minus=effects,
        unsafe=unsafe,
        errors=errors,
        decision=decision,
        increment_over_keyword=effects["keyword"]["repeat"]["lo"] > 0,
        money_per_verified=None,
        embedding_calls=0,
        reranking_calls=0,
        reflection_calls=0,
    )
