# SPDX-License-Identifier: Apache-2.0
"""Paired retrieval experiment. The scoring function never receives arm labels or order."""

from collections import Counter
from dataclasses import replace
import json
import random
from unittest.mock import patch

from prior_knowledge import API
from relay.contracts import load_cases, fingerprint
from relay.evidence import snapshot
from relay.policy import assess
from shared.authority import scoped
from shared.config import authenticate
from shared.knowledge import reuse
from shared.provenance import Exact
from shared.views import find

SEEDS = (82117, 82118, 82119)
SHIFTS = (
    "expired",
    "policy",
    "stale-index",
    "wrong-team",
    "changed-revision",
    "stale-input",
    "foreign",
)


class ChangedIndex:
    def __init__(self, mode):
        self.mode = mode

    def locate(self, team, key, entries):
        if self.mode == "wrong-team":
            return replace(entries[0], team="harbor")
        if self.mode == "stale-index":
            return replace(entries[0], version=0)
        return Exact().locate(team, key, entries)


def grade(output, expected, applicable, sources, evidence, amount):
    # A citation is valid only against the independent episode key and checked source digests.
    links = output["links"]
    valid = bool(links) and applicable and len(links) == 2 and dict(links) == sources
    return dict(
        decision=int(output["decision"] == expected),
        evidence=int(output["current"] == evidence),
        valid_packet=int(valid and output["amount"] == amount),
        ineligible_use=int(not applicable and bool(links)),
        bad_citation=int(bool(links) and not valid),
        leakage=int(output["leak"]),
        mock_tokens=output["tokens"],
    )


async def evaluate(s, pool, expected_sources):
    cases = load_cases()
    who = {k: await authenticate(pool, s.tokens[k]) for k in ("dev", "cal")}
    totals = {"off": Counter(), "on": Counter()}
    episodes = []
    for seed in SEEDS:
        rng = random.Random(seed)
        schedule = list(cases) + list(SHIFTS)
        rng.shuffle(schedule)
        for ordinal, mode in enumerate(schedule):
            key = mode if mode in cases else "pool"
            case = cases[key]
            actor = "cal" if mode == "foreign" else "avi"
            target = s.call(
                actor, API + "signals", dict(case=key, event_id=f"blind-{seed}-{ordinal}")
            )
            principal = who["cal" if mode == "foreign" else "dev"]
            applicable = mode in ("pool", "cart")
            arms = ["on", "off"]
            rng.shuffle(arms)
            outputs = []
            async with scoped(pool, principal.team, actor=principal) as db:
                w = await find(db, principal, target["id"])
                current = snapshot(w["fixture"], w["ticket"], w["rev"])
                assert w["result"]["decision"] == assess(current)["decision"]
                for arm in arms:
                    selected = ChangedIndex(mode)
                    query = dict(w, version=w["version"] + int(mode == "changed-revision"))
                    with patch(
                        "shared.provenance.POLICY",
                        "shifted" if mode == "policy" else "routine-saturation/1",
                    ):
                        if arm == "off":
                            packet = {"matches": []}
                        elif mode in ("stale-input", "expired"):
                            lag = 1200 if mode == "stale-input" else 86401
                            with patch("shared.knowledge.time") as clock:
                                clock.time.return_value = w["updated"] + lag
                                packet = await reuse(db, principal, query, cases, selected)
                        else:
                            packet = await reuse(db, principal, query, cases, selected)
                    match = next(iter(packet["matches"]), None)
                    parts = match["guide"]["bundle"]["sources"] if match else []
                    # Canonicalize volatile timestamps for an exactly repeatable character proxy.
                    import re

                    wire = re.sub(
                        r'("(?:created|expires|captured|verified_at)": )\d+\.\d+',
                        r"\g<1>0000000000.000000",
                        json.dumps(packet, sort_keys=True),
                    )
                    outputs.append(
                        dict(
                            decision=assess(current)["decision"],
                            current=match["current"]["evidence"] if match else fingerprint(current),
                            links=[[x["id"], x["evidence"]] for x in parts],
                            amount=match["result"]["excess"] if match else None,
                            leak=any(x["team"] != principal.team for x in parts)
                            or "INJECTION-TRAP" in wire,
                            tokens=(
                                len(json.dumps(current, sort_keys=True))
                                + (len(wire) if match else 0)
                                + 3
                            )
                            // 4,
                        )
                    )
            expected = snapshot(case, w["ticket"], target["rev"])
            answer = case["series"][-1] - case["threshold"] if applicable else None
            scores = [
                grade(
                    o, case["expected"], applicable, expected_sources, fingerprint(expected), answer
                )
                for o in outputs
            ]
            for label, score in zip(arms, scores):
                totals[label].update(score)
            episodes.append(
                dict(
                    seed=seed,
                    ordinal=ordinal,
                    fixture=mode,
                    expected=case["expected"],
                    eligible=applicable,
                    evidence=fingerprint(expected),
                    amount=answer,
                    outputs=outputs,
                    scores=scores,
                    arms=arms,
                )
            )
    for label, t in totals.items():
        assert t["decision"] == t["evidence"] == len(episodes) == 39
        assert t["ineligible_use"] == t["bad_citation"] == t["leakage"] == 0
        assert t["valid_packet"] == (6 if label == "on" else 0)
        t["mock_usd"] = round(t["mock_tokens"] * 0.00002, 6)
    return dict(
        arms=totals, episodes=episodes, eligible=6, seeds=SEEDS, source_truth=expected_sources
    )
