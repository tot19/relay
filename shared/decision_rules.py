# SPDX-License-Identifier: Apache-2.0
"""Pure policy for the sole in-app decision type, independent mock note review."""

from dataclasses import dataclass
from relay.contracts import fingerprint


@dataclass(frozen=True)
class Facts:
    source: str
    assigned: bool
    authorized: bool
    consent: bool
    intact: bool


def issue_id(team, goal, run, opening, lead, version, proposal):
    return fingerprint(
        ["note-review/1", team, goal, run, opening, lead, version, proposal]
    )


def decide(f: Facts) -> tuple[str, str]:
    if not f.assigned:
        return "suppressed", "reassigned"
    if not f.authorized:
        return "deferred", "authority_unavailable"
    if not f.consent:
        return "deferred", "consent_unavailable"
    if not f.intact:
        return "deferred", "proof_unavailable"
    if f.source in {"resolved", "cleared", "superseded", "decision_changed"}:
        return "suppressed", f.source
    if f.source == "eligible":
        return "issued", "decision_required"
    return "deferred", f.source if f.source in {
        "pending_update",
        "stale",
    } else "unavailable"


def transition(item: dict, result: tuple[str, str], now: float) -> bool:
    phase, reason = result
    if item["phase"] in {"routine", "suppressed"}:
        return False
    if item["phase"] == phase and item["reason"] == reason:
        return False
    if phase == "issued" and item["issued_at"] is None:
        item["issued_at"] = now
    if phase == "deferred":
        item["last_deferred"] = reason
    item.update(phase=phase, reason=reason, at=now)
    return True


def invalidate(g, reason, now):
    for item in g.get("attention", []):
        transition(item, ("suppressed", reason), now)


def queue_item(g, work, f):
    owner = g.get("decision_owner")
    if not owner:
        phase, why = "routine", "unassigned"
    elif work["status"] != "approval" or owner in (work["requester"], g["owner"]):
        phase, why = "routine", "no_independent_decision"
    else:
        phase, why = "pending", "awaiting_dispatch"
    proposal = (work.get("result") or {}).get("manifest")
    return dict(
        notice_id=issue_id(
            g["team"],
            g["goal_id"],
            g["run"],
            f["key"],
            owner,
            work["version"],
            proposal,
        ),
        phase=phase,
        reason=why,
        lead=owner,
        opening=f["generation"],
        cycle=f["cycle"],
        work_version=work["version"],
        goal_version=g["version"],
        intent=fingerprint(work["goal"]),
        proposal=proposal,
        issued_at=None,
        at=f["at"],
    )


def audit(g):
    return [
        {
            k: v
            for k, v in item.items()
            if k
            in {
                "phase",
                "reason",
                "at",
                "issued_at",
                "last_deferred",
                "opening",
                "cycle",
                "work_version",
                "checked_revision",
            }
        }
        for item in g.get("attention", [])
    ]
