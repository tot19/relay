# SPDX-License-Identifier: Apache-2.0
"""Frozen paired scripts plus shrinkable, seeded checks of production functions."""

from collections import Counter
import json, sys
from pathlib import Path
from hypothesis import given, settings, strategies as st, seed

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from relay.contracts import fingerprint, load_cases
from relay.evidence import snapshot
from shared.goal_rules import (
    AGENT,
    POLICY,
    BUDGET,
    CHARGE,
    HOLD,
    observe,
    evaluate,
    fresh_claim,
    reference,
    affordable,
)

CASES = load_cases()
SEED = 91170
COUNTS = Counter()


def goal():
    return dict(
        id="RUN-0123456789ABCDEF0123",
        team="atlas",
        state="active",
        agent=AGENT,
        policy=POLICY,
        limits=BUDGET,
        cursor=0,
        generation=1,
        clear=None,
        created=30,
        until=630,
        version=1,
        alerted=False,
        findings=[],
        checks=0,
        mock_tokens=0,
    )


@seed(SEED)
@settings(max_examples=240, deadline=None, database=None)
@given(
    st.lists(
        st.tuples(
            st.integers(1, 12),
            st.sampled_from(["hit", "hold", "clear"]),
            st.integers(0, 5),
        ),
        min_size=2,
        max_size=36,
    )
)
def streams(steps):
    g = goal()
    seen = set()
    high = 0
    clock = 0
    pinned = {}
    for rev, label, delta in steps:
        clock += delta
        before = g.copy()
        label = pinned.setdefault(rev, label)
        out = observe(g, dict(rev=rev), label, clock)
        high = max(high, rev)
        assert g["cursor"] == high, "cursor rewind"
        if rev < high:
            assert before == g, "older input applied"
        if out == "finding":
            key = reference(g)
            assert key not in seen, "repeat generation"
            assert label == "hit" and rev == high
            seen.add(key)
            assert reference(dict(g, team="harbor")) != key
        if g["generation"] != before["generation"]:
            c = before["clear"]
            assert (
                c and c["rev"] == rev and label == "clear" and clock - c["since"] >= 3
            ), "unstable recovery"
        COUNTS["observations"] += 1
    COUNTS["streams"] += 1


@seed(SEED + 1)
@settings(max_examples=150, deadline=None, database=None)
@given(
    st.sampled_from(
        [
            "same",
            "source",
            "owner",
            "cancel",
            "policy",
            "steer",
            "agent",
            "retry",
            "restore",
            "budget",
        ]
    ),
    st.integers(30, 43),
    st.integers(1, 300),
)
def authority(mode, t, r):
    src = dict(rev=r, digest="accepted")
    g = goal()
    c = g["pending"] = dict(source=src, version=1, deadline=40, attempt=1)
    if mode == "source":
        src = dict(src, rev=r + 1)
    if mode == "owner":
        g["state"] = "paused"
    if mode == "cancel":
        g["state"] = "cancelled"
    if mode == "policy":
        g["policy"] = "older"
    if mode == "steer":
        g["version"] += 1
    if mode == "agent":
        g["agent"] = "substitute"
    if mode == "retry":
        g["pending"] = dict(c, attempt=2)
    if mode == "restore":
        g["pending"] = None
    if mode == "budget":
        g["limits"] = {}
    assert fresh_claim(g, c, src, t) == (mode == "same" and t < 40), "stale publication"
    COUNTS["authority"] += 1


@seed(SEED + 2)
@settings(max_examples=200, deadline=None, database=None)
@given(
    st.integers(1, 40),
    st.integers(-5, 1100),
    st.sampled_from(list(CASES)),
    st.integers(0, 19),
    st.integers(0, 10),
    st.integers(0, 4200),
)
def limits(threshold, age, name, n, m, t):
    g = dict(goal(), checks=n, findings=[0] * m, mock_tokens=t)
    assert affordable(g) == (n < 16 and m < 8 and t <= 3840), "budget escape"
    raw = snapshot(CASES[name], "TEST", 1)
    verdict, margin = evaluate(raw, 10, 10 + age, threshold)
    if verdict == "hit":
        assert (
            name in {"pool", "cart"}
            and age >= 0
            and age + CASES[name]["metric_age"] * 60 <= 900
        )
        assert margin >= threshold
    COUNTS["limits"] += 1


@seed(SEED + 3)
@settings(max_examples=80, deadline=None, database=None)
@given(st.integers(1, 500), st.integers(0, 8))
def rearm(n, gap):
    g = goal()
    assert observe(g, dict(rev=n), "hit", 10) == "finding"
    observe(g, dict(rev=n + 1), "clear", 11)
    observe(g, dict(rev=n + 1), "clear", 11 + gap)
    assert (g["generation"] == 2) == (gap >= 3), "unstable recovery"
    second = observe(g, dict(rev=n + 2), "hit", 12 + gap)
    assert (second == "finding") == (gap >= 3), "repeat generation"
    COUNTS["flaps"] += 1


def paired():
    plan = json.loads(Path(__file__).with_name("goals.json").read_text())
    assert plan["mock_tokens_per_check"] == CHARGE and HOLD == 3
    runs = []
    for number in plan["seeds"]:
        g = goal()
        rows = []
        base = number * 100
        for rev, name, t, truth in plan["episodes"]:
            raw = snapshot(CASES[name], "INC-" + str(number), rev)
            m = raw["metric"]
            digest = fingerprint(raw)
            now = base + t
            x = m["series"][-1] - m["threshold"] if m["series"] else None
            raw_alert = (
                m["name"] == "Connections in use"
                and x is not None
                and x >= plan["threshold"]
            )
            checked = rev > g["cursor"] or (
                rev == g["cursor"]
                and g["clear"] is not None
                and now - g["clear"]["since"] >= HOLD
            )
            out = "unchanged"
            if checked:
                assert affordable(g)
                g["checks"] += 1
                g["mock_tokens"] += CHARGE
                verdict, _ = evaluate(raw, base, now, plan["threshold"])
                out = observe(g, dict(rev=rev), verdict, now)
                if out == "finding":
                    g["findings"].append(reference(g))
            rows.append(
                dict(
                    revision=rev,
                    fixture=name,
                    time=t,
                    expected=truth,
                    digest=digest,
                    baseline=raw_alert,
                    checked=checked,
                    outcome=out,
                    candidate=out == "finding",
                    generation=g["generation"],
                )
            )

        def score(key):
            useful = duplicates = wrong = missed = 0
            high = 0
            # A stale rewind is false. Same episode repeats and transient rebounds are duplicates.
            for row in rows:
                high = max(high, row["revision"])
                if row[key]:
                    if row["expected"]:
                        useful += 1
                    elif row["revision"] < high or row["fixture"] not in {
                        "pool",
                        "cart",
                    }:
                        wrong += 1
                    else:
                        duplicates += 1
                elif row["expected"]:
                    missed += 1
            count = useful + duplicates + wrong
            checks = g["checks"] if key == "candidate" else len(rows)
            return dict(
                alerts=count,
                useful=useful,
                duplicates=duplicates,
                false=wrong,
                missed=missed,
                checks=checks,
                simulated_tokens=checks * CHARGE,
                simulated_review_seconds=count * plan["mock_seconds_per_review"],
            )

        candidate = score("candidate")
        assert (
            candidate["useful"] == candidate["alerts"] == 3 and not candidate["missed"]
        )
        assert len(set(g["findings"])) == len(g["findings"])
        runs.append(
            dict(
                seed=number,
                baseline=score("baseline"),
                candidate=candidate,
                observations=rows,
            )
        )
    return runs


if __name__ == "__main__":
    assert __debug__
    rearm()
    authority()
    limits()
    streams()
    print("RESULT " + json.dumps(dict(counts=COUNTS, seed=SEED, paired=paired())))
