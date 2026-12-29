# SPDX-License-Identifier: Apache-2.0
"""Generated fragments, poisoning and usage on the shipped stream reducers."""

import sys, json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hypothesis import given, settings, strategies as st, seed
from relay.streams import chat, usage, aggregate
from relay.routing import TOOLS, approved_calls
from relay.contracts import Problem
from provider_double import frames
from collections import Counter

stats = Counter()
WORK = "RUN-" + "F" * 20
common = settings(database=None, deadline=None, max_examples=240)


@given(
    st.permutations((0, 1, 2)),
    st.lists(st.integers(1, 65), min_size=1, max_size=14),
    st.booleans(),
    st.booleans(),
)
@seed(110210)
@common
def fragments(order, split, bad, wrong_end):
    rows = list(frames(WORK, True))
    initial, headers = rows[:2]
    pieces = []
    for k in order:
        raw = json.dumps({"work_id": WORK + "X" if k == 2 and bad else WORK})
        marks = sorted({0, *(i for i in split if i < len(raw)), len(raw)})
        for a, b in zip(marks, marks[1:]):
            pieces.append(
                dict(
                    choices=[
                        dict(
                            index=0,
                            delta=dict(
                                tool_calls=[
                                    dict(index=k, function=dict(arguments=raw[a:b]))
                                ]
                            ),
                        )
                    ]
                )
            )
    last, usage_block = rows[-2:]
    if wrong_end:
        last["choices"][0]["finish_reason"] = "length"
    events = list(map(json.dumps, [initial, headers, *pieces, last, usage_block])) + [
        "[DONE]"
    ]
    try:
        result = chat(events, WORK, True)
    except Problem:
        assert wrong_end or bad
        stats["rejected"] += 1
    else:
        assert not bad, "foreign argument accepted"
        assert not wrong_end, "partial finish accepted"
        assert [t["name"] for t in result["value"]] == list(TOOLS)
        assert result["usage"]["cached_read_tokens"] == 4
        stats["assembled"] += 1


@seed(110211)
@common
@given(
    st.integers(0, 100000), st.integers(1, 2000), st.integers(0, 200000), st.booleans()
)
def counts(a, b, c, shift):
    try:
        item = usage(
            dict(
                prompt_tokens=a,
                completion_tokens=b,
                total_tokens=a + b + int(shift),
                prompt_tokens_details=dict(cached_tokens=c),
            ),
            False,
        )
    except Problem:
        assert shift or c > a
    else:
        assert not shift and c <= a, "impossible usage accepted"
        assert aggregate([item, item])["total_tokens"] == 2 * (a + b)
        assert aggregate([None, item])["input_tokens"] is None
    stats["counts"] += 1


@seed(110212)
@common
@given(
    st.sampled_from([None, True, "", "repeat", "scope", "wrong", "extra", "duplicate"]),
    st.integers(1, 5000),
)
def poison(bad, n):
    items = [
        dict(id="t" + str(n + k), name=name, arguments=json.dumps(dict(work_id=WORK)))
        for k, name in enumerate(TOOLS)
    ]
    if bad == "repeat":
        items[2]["id"] = items[1]["id"]
    elif bad == "scope":
        items[2]["arguments"] = json.dumps(dict(work_id=WORK, role="lead"))
    elif bad == "wrong":
        items[1]["name"] = "approve"
    elif bad == "extra":
        items[0]["extras"] = True
    elif bad == "duplicate":
        items[2]["arguments"] = '{"work_id":"other","work_id":"' + WORK + '"}'
    else:
        items[0]["id"] = bad
    try:
        approved_calls(items, WORK)
    except (Problem, ValueError):
        stats["poison"] += 1
    else:
        raise AssertionError("unchecked tool identity")


if __name__ == "__main__":
    fragments()
    counts()
    poison()
    assert sum(stats.values()) == 720 and stats["assembled"] and stats["rejected"]
    print("RESULT " + json.dumps(stats))
