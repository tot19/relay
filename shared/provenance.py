# SPDX-License-Identifier: Apache-2.0
"""Small, pure evidence contract. No general execution language and no prior text as instructions."""

from dataclasses import dataclass
from typing import Protocol

from relay.contracts import fingerprint

POLICY = "routine-saturation/1"
VERIFIER = "snapshot+review/1"
SKILL = "margin-check/1"
RETENTION = 86400
TITLE = "Connection saturation"
NAME = "plan-" + fingerprint(TITLE)[:10]


@dataclass(frozen=True, slots=True)
class Hit:
    team: str
    name: str
    version: int
    manifest: str


class Locator(Protocol):
    def locate(self, team: str, key: str, entries: tuple[Hit, ...]) -> Hit | None: ...


class Exact:
    """Rebuild on every request from bounded, already scoped PostgreSQL index entries."""

    def locate(self, team: str, key: str, entries: tuple[Hit, ...]) -> Hit | None:
        return next((x for x in entries if x.team == team and x.name == key), None)


def exact_hit(candidate: Hit | None, head: Hit, team: str) -> bool:
    # Never accept an arbitrary object's equality operator, extra fields or truthy integer.
    return (
        type(candidate) is Hit
        and type(candidate.version) is int
        and type(candidate.team) is type(candidate.name) is type(candidate.manifest) is str
        and candidate.team == team
        and candidate == head
        and head.name == NAME
    )


def bundle(sources, actor, role):
    return dict(
        title=TITLE,
        type="read-only",
        ids=[s["id"] for s in sources],
        sources=sources,
        author=actor,
        author_role=role,
        policy=POLICY,
        verifier=VERIFIER,
        skill=SKILL,
        steps=[
            "Confirm current ticket and fresh telemetry.",
            "Compute the excess above the current connection threshold.",
            "Inspect the recent change. Any note needs a new independent decision.",
        ],
    )


def seal(row):
    keys = ("team", "name", "version", "created", "expires", "author", "bundle")
    return fingerprint({k: row[k] for k in keys})


def endorsement(row, lead):
    return fingerprint([row["team"], row["manifest"], lead, "lead", "publish"])


def admissible(row, team, now, expected, *, draft=False):
    """Current authority reconstructs expected from source rows and active member bindings."""
    return (
        row["team"] == team
        and row["name"] == NAME
        and row["created"] <= now < row["expires"] <= row["created"] + RETENTION
        and row["stage"] == ("draft" if draft else "approved")
        and row["author"] == expected["author"]
        and row["bundle"] == expected
        and expected["policy"] == POLICY
        and expected["skill"] == SKILL
        and expected["verifier"] == VERIFIER
        and len(set(expected["ids"])) == 2
        and len(expected["sources"]) == 2
        and row["manifest"] == seal(row)
        and (
            row["publisher"] is None and row["endorsement"] is None
            if draft
            else bool(row["publisher"])
            and row["publisher"] != row["author"]
            and row["endorsement"] == endorsement(row, row["publisher"])
        )
    )


def margin(records, captured, now):
    """The sole read-only check. Use present evidence only."""
    from relay.policy import assess

    m, c = records["metric"], records["change"]
    if (
        now < captured
        or assess(records)["decision"] != "propose"
        or m["age_min"] * 60 + now - captured > 900
        or c["age_min"] * 60 + now - captured > 3600
    ):
        return None
    return dict(
        check=SKILL,
        excess=m["series"][-1] - m["threshold"],
        unit="percentage points",
        evidence=["ticket", "metric", "change"],
        advisory=True,
    )
