# SPDX-License-Identifier: Apache-2.0
"""Generated decision histories and untrusted assignment inputs against application functions."""

from collections import Counter
from pathlib import Path
import json, sys
from hypothesis import given, seed, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared.decision_rules import (
    Facts,
    decide,
    queue_item,
    transition,
    audit,
    invalidate,
)

SEED = 101117
TALLY = Counter()
good = Facts("eligible", True, True, True, True)
signals = st.sampled_from(
    [
        "eligible",
        "resolved",
        "superseded",
        "cleared",
        "pending_update",
        "decision_changed",
        "stale",
        "unknown",
        "unavailable",
    ]
)
facts = st.one_of(
    st.just(good),
    st.builds(Facts, signals, *([st.booleans()] * 4)),
    st.builds(Facts, signals, *([st.just(True)] * 4)),
)


@seed(SEED)
@settings(database=None, max_examples=600, deadline=None)
@given(st.lists(facts, min_size=1, max_size=65))
def replay(stream):
    item = dict(phase="pending", reason="awaiting_dispatch", issued_at=None)
    terminal = False
    first = None
    for now, f in enumerate(stream, 1):
        previous = dict(item)
        response = decide(f)
        legitimate = (
            f.authorized
            and f.intact
            and f.assigned
            and f.consent
            and f.source == "eligible"
        )
        final = not f.assigned or (
            f.authorized
            and f.intact
            and f.consent
            and f.source in {"resolved", "superseded", "cleared", "decision_changed"}
        )
        assert (response[0] == "issued") == legitimate, "issued without current proof"
        assert (response[0] == "suppressed") == final, "unavailable treated as resolved"
        changed = transition(item, response, now)
        if terminal:
            assert previous == item and not changed, "revived suppressed item"
        if not terminal and legitimate and first is None:
            first = now
        terminal = terminal or final
        assert item["issued_at"] == first, "issued identity replaced"
        assert (item["phase"] == "issued") == bool(legitimate and not terminal), (
            "visible stale decision"
        )
        after = dict(item)
        assert not transition(item, response, now + 0.5) and after == item, (
            "replay modified audit"
        )
        TALLY["steps"] += 1
        TALLY[response[0]] += 1
    TALLY["histories"] += 1


@seed(SEED + 1)
@settings(database=None, max_examples=320, deadline=None)
@given(
    st.sampled_from([None, "bea", "avi", "dev"]),
    st.sampled_from(["approval", "review", "closed"]),
    st.integers(1, 5000),
    st.integers(1, 8),
    st.text(max_size=30),
)
def bind(lead, status, ver, opening, text):
    g = dict(
        id="RUN-" + "A" * 20,
        team="atlas",
        goal_id="scoped",
        owner="avi",
        run="run",
        version=3,
        decision_owner=lead,
    )
    source = dict(key="opening-" + str(opening), generation=opening, cycle=3, at=31)
    w = dict(
        version=ver,
        status=status,
        goal=text,
        requester="dev",
        result=dict(manifest="sensitive"),
    )
    item = queue_item(g, w, source)
    assert (item["phase"] == "pending") == bool(
        lead == "bea" and status == "approval"
    ), "missing independent decision"
    assert item["issued_at"] is None
    for other in [
        dict(g, run="new"),
        dict(g, team="harbor"),
        dict(g, decision_owner="other"),
    ]:
        assert queue_item(other, w, source)["notice_id"] != item["notice_id"], (
            "unscoped candidate"
        )
    g["attention"] = [item]
    invalidate(g, "pause", 45)
    state = dict(item)
    assert not transition(item, decide(good), 60) and item == state, (
        "revived suppressed item"
    )
    assert not (set(audit(g)[0]) & {"intent", "proposal", "lead", "notice_id"}), (
        "raw decision leaked"
    )
    TALLY["assignments"] += 1


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    replay()
    bind()
    assert TALLY["histories"] == 600 and TALLY["assignments"] == 320
    assert min(TALLY[k] for k in ["deferred", "issued", "suppressed"]) > 100
    print("RESULT", json.dumps(dict(seed=SEED, assignment_seed=SEED + 1, **TALLY)))
