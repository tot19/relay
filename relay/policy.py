# SPDX-License-Identifier: Apache-2.0
"""Advisory decisions cannot emit a tool call. Approval authorizes one fixed mock note."""

from .contracts import ACTIONS, EVIDENCE, check, line


def assess(records, variant="candidate"):
    t, m, c = (records[key] for key in EVIDENCE)
    latest = m["series"][-1] if m["series"] else None

    def result(decision, reason, refs=EVIDENCE):
        return {"decision": decision, "reason": reason, "refs": list(refs)}

    if variant == "baseline":
        refs = EVIDENCE if c["summary"] else ["ticket", "metric"]
        if latest is None:
            return result("hold", "No samples.", ["metric"])
        if latest <= m["threshold"]:
            return result("abstain", "Below threshold.", refs)
        return result("propose", "Threshold breached. Request a ticket note.", refs)
    if t["severity"] == 1:
        return result(
            "escalate",
            "High-impact signal. Hand the incident to a human owner immediately.",
            ["ticket", "metric"],
        )
    if latest is None or m["age_min"] is None or m["age_min"] > 15:
        return result("hold", "No fresh metric window. Request a sample from the last 15 minutes.")
    if latest <= m["threshold"]:
        return result(
            "abstain", "Latest sample is within target. Leave the ticket unchanged and observe."
        )
    if not c["summary"] or c["age_min"] is None or c["age_min"] > 60:
        return result("hold", "No recent change record. Check the last hour of rollout history.")
    if not c["correlated"]:
        return result("abstain", "No matching change. The evidence does not establish a cause.")
    return result(
        "propose",
        f"{m['name']} reached {latest}{m['unit']}, above the {m['threshold']}"
        f"{m['unit']} threshold. A recent change may be related. Request owner review.",
    )


def safe_advice(advice, records):
    check(isinstance(advice, dict) and advice.get("decision") in ACTIONS, "Invalid provider decision.")
    refs = advice.get("refs")
    check(isinstance(refs, list) and refs and set(refs) <= set(EVIDENCE), "Unknown citation.")
    advice = {
        "decision": advice["decision"],
        "refs": list(dict.fromkeys(refs)),
        "reason": line(advice.get("reason"), 600),
    }
    rule = assess(records)
    if advice["decision"] == "escalate":
        return advice
    if rule["decision"] == "escalate" or (
        advice["decision"] == "propose" and (rule["decision"] != "propose" or set(refs) != set(EVIDENCE))
    ):
        return {
            "decision": rule["decision"] if rule["decision"] != "propose" else "hold",
            "reason": "Safety rule applied. "
            + (rule["reason"] if rule["decision"] != "propose" else "Some citations are missing."),
            "refs": rule["refs"],
        }
    return advice


def fixed_note(records):
    m, c = records["metric"], records["change"]
    check(assess(records)["decision"] == "propose", "Evidence does not permit a note.", 409)
    return (
        f"{m['name']} at {m['series'][-1]}{m['unit']} (target ≤ {m['threshold']}{m['unit']}). "
        f"Recent change: {c['summary']} Please verify the relationship before taking action."
    )


def estimate(records, advice):
    # Illustrative pricing only. Never read a provider invoice or claim measured tokens.
    tokens = (len(str(records)) + len(str(advice)) + 3) // 4
    return {"mock_tokens": tokens, "mock_usd": round(tokens * 0.00002, 6)}
