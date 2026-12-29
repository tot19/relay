# SPDX-License-Identifier: Apache-2.0
"""Shrinkable independent selection, validity, time, identity and rejection checks."""

import sys, json, dataclasses
from pathlib import Path
from hypothesis import given, settings, seed, strategies as st

sys.path.insert(0, str(Path.cwd()))
from shared.experience import Fact, TOPICS, eligible
from relay.contracts import Principal, Problem

cases = {"heads": 0, "steps": 0, "tainted": 0}


@seed(120037)
@settings(database=None, max_examples=350, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.integers(1, 50),
            st.one_of(st.none(), st.integers(0, 3)),
            st.integers(1, 3),
            st.integers(1, 3),
            st.integers(0, 12),
        ),
        min_size=1,
        max_size=35,
    )
)
def sequence(items):
    cases["heads"] += 1
    history = {}
    for rev, code, pol, schema, age in items:
        f = Fact("ci-1", "queue", rev, code, 100, 110, pol, schema, "obs-" + str(rev))
        f.validate()
        actor = Principal("atlas", "bea", "lead")
        stamp = f.digest(actor)
        assert stamp != f.digest(Principal("harbor", "bea", "lead"))
        assert stamp != f.digest(Principal("atlas", "bea", "operator"))
        assert stamp != f.digest(Principal("atlas", "avi", "lead"))
        assert stamp != dataclasses.replace(f, asset="ci-2").digest(actor)
        history.setdefault(rev, f)
        head = history[max(history)]
        for dt in (age, -1, 0, 9, 10):
            for p, v in (
                (head.policy, head.schema),
                (head.policy + 1, head.schema),
                (head.policy, head.schema + 1),
            ):
                current = (
                    0 <= dt <= 9
                    and (p, v) == (head.policy, head.schema)
                    and head.code in range(4)
                )
                assert eligible(head, 100 + dt, p, v) == current, (
                    "invalid evidence selection"
                )
        cases["steps"] += 1


@seed(120038)
@settings(database=None, max_examples=160, deadline=None)
@given(
    st.one_of(
        st.text(),
        st.booleans(),
        st.floats(),
        st.integers().filter(lambda x: x not in range(4)),
    )
)
def poison(payload):
    f = Fact("ci-a", TOPICS[0], 1, payload, 100, 101, 1, 1, "obs-9")
    try:
        f.validate()
    except Problem:
        cases["tainted"] += 1
    else:
        raise AssertionError("untrusted code")


if __name__ == "__main__":
    sequence()
    poison()
    assert cases["heads"] == 350 and cases["tainted"] == 160
    print("RESULT " + json.dumps(cases))
