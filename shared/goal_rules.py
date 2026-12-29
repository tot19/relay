# SPDX-License-Identifier: Apache-2.0
"""One fixed advisory objective. PostgreSQL owns the facts, Temporal owns the clock."""

from relay.contracts import fingerprint
from relay.policy import assess
from .provenance import margin

POLICY = "connection-watch/1"
AGENT = "relay-margin-reader/1"
BUDGET = dict(
    wakes=120,
    checks=16,
    tokens=4096,
    findings=8,
    controls=24,
    seconds=600,
    visible=86400,
)
CHARGE = 256
HOLD = 3


def running(g, now):
    return (
        g["state"] == "active"
        and g["policy"] == POLICY
        and g["agent"] == AGENT
        and g["created"] <= now < g["until"]
        and g["limits"] == BUDGET
    )


def affordable(g):
    return (
        g["checks"] < BUDGET["checks"]
        and g["mock_tokens"] + CHARGE <= BUDGET["tokens"]
        and len(g["findings"]) < BUDGET["findings"]
    )


def fresh_claim(g, claim, source, now):
    return (
        running(g, now)
        and g["pending"] == claim
        and g["version"] == claim["version"]
        and source == claim["source"]
        and now < claim["deadline"]
    )


def evaluate(records, captured, now, threshold):
    if now < captured:
        return "hold", None
    m = records["metric"]
    if (
        assess(records)["decision"] == "abstain"
        and m["series"]
        and m["series"][-1] <= m["threshold"]
        and m["age_min"] is not None
        and m["age_min"] * 60 + now - captured <= 900
    ):
        return "clear", None
    proof = margin(records, captured, now)
    if (
        proof
        and m["unit"] == "%"
        and m["name"] == "Connections in use"
        and proof["excess"] >= threshold
    ):
        return "hit", proof["excess"]
    return "hold", None


def observe(g, src, verdict, now):
    """No cursor rewind. Require two observations of the *same* sustained clear."""
    rev = src["rev"]
    if rev < g["cursor"] or (
        rev == g["cursor"] and g["clear"] is None and not g.get("reevaluate")
    ):
        return "duplicate"
    g["cursor"] = rev
    if verdict == "clear":
        if not g["alerted"]:
            return "quiet"
        if not g["clear"] or g["clear"]["rev"] != rev:
            g["clear"] = dict(rev=rev, since=now)
            return "confirming"
        if now - g["clear"]["since"] < HOLD:
            return "confirming"
        g["generation"] += 1
        g.update(clear=None, alerted=False)
        return "rearmed"
    g["clear"] = None
    if verdict != "hit":
        return "held"
    if g["alerted"]:
        return "suppressed"
    g["alerted"] = True
    return "finding"


def reference(g):
    return fingerprint([g["team"], g["id"], g["agent"], g["policy"], g["generation"]])
