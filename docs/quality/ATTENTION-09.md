# Next integrated acceptance · Decide when to interrupt

**Backlog only.** Relay 0.9 records scoped, inspectable findings. It has no dispatch queue or decision-notice UI. No test in this release claims delivery of a notice. Keep the frozen source unchanged.

## First priority · Pair the same finding with different current states

In the same disposable PostgreSQL and Temporal rig as tests/goals_smoke.py and tests/goals_faults.py, create three Atlas synthetic incidents, owned watches and equivalent valid connection findings using the real evidence tools. Keep a record of each goal, work ID, opening, source digest, pending decision version and named decision owner. The watch owner Avi is the requesting operator. Use Bea as the independent, authorized decision owner only where a current decision genuinely requires her. Pause dispatch after the three candidates become durable. No real connector, approval or action is involved.

| Current state at dispatch | Required behavior | Checks after restart and replay |
| --- | --- | --- |
| A · Same valid evidence, named authorized owner and outstanding decision | Exactly one in-app decision notice for Bea with a current evidence link | Duplicate signal, timer and redelivery after a crash produce the same notice identity and a count of one |
| B · Verified healthy revision or explicit resolution has superseded the decision | Zero notices. Record the affirmative clear or resolution with its new revision in the scoped audit | Old derived inputs cannot restore the alert. Keep the historical finding count. Do not expose stale content |
| C · Source unreadable, evidence missing, authority uncertain or restore fenced | Defer, with zero notices and an auditable unavailable reason. Never infer a clear from absence | Restore valid inputs and repeat all checks. If the decision already closed, suppress for that explicit reason |

Also run matched cases for an already answered decision, an unnamed owner, revoked membership, a changed policy, a reader from Harbor and a routine finding that requires no decision. No unauthorized reader may see notice content or infer a foreign resource. In every case, approval, mock receipt, probe and outbound-message deltas must be zero.

## Acceptance boundary

- Keep the durable finding, the latest authorization check and any in-app notice separate. A wake, a cached candidate and a previous approval cannot grant permission.
- Link dispatch to the existing goal, material opening and exact decision identity. Re-read the current owner, team, decision version, policy and authoritative source at dispatch and on every retrieval. Always audit a specific suppression or deferral reason without copying evidence bodies.
- Force loss of the acknowledgement after a successful notice commit and replay the same wake from two workers. Validate uniqueness at the persistence boundary and through two authenticated sessions. Require a counterexample if uniqueness or the current-decision check is removed.
- Score actionable notices, duplicates, false interruptions, deferrals, explicit suppressions and missed current decisions separately. Preserve chronological evidence. No synthetic time figure may be counted as real labor saved.

## Following adoption decision

Once the attention contract passes, evaluate a single authenticated read-only event adapter in shadow mode. Use independently labeled clears, reopens and ownership changes before considering any expansion. Keep operational remediation, external communications and manager dashboards outside this scope.
