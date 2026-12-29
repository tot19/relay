# Model scope and runtime correspondence

[Receipt.tla](../../quality/Receipt.tla) is a finite safety specification. The runner checks the exact TLC JAR digest, fixes seed 411823, fingerprint index 0 and one worker, enumerates successors to exhaustion and checks for semantic violations. Deadlock checking is off because cancellation and completion can be terminal. There is no fairness, availability, crash frequency, eventual cleanup, liveness or unbounded proof. Fingerprint collision risk in TLC is nonzero.

## State and assumptions

One stable work key, four actor classes, two eligible leads, a requester and a foreign actor. Each actor can submit one immutable ticket at revision 1 or 2. There is one evidence advance and at most one lost reply followed by a reconciliation. Active leads can be revoked irreversibly. The model abstracts comparison of the version and revision into one freshness value, treats the owner as the admitted immutable command identity and assumes a trusted workflow service, non-forged command bytes and atomic storage. The target commit is a single linearization point ordered against membership revocation. Any successful in-flight effect ordered earlier can survive revocation. The model excludes PostgreSQL implementation details, reactivation, multi-work deadlocks, digest collisions, split-brain and malformed client input.

| Transition | Runtime check |
| --- | --- |
| Submit and Take | `shared/commands.py` normalizes, binds actor, team, event and digest, then submits under a validated work key. `Investigation.command` holds a workflow-local lock and verifies scope and admission. Concurrent edits in `tests/shared_smoke.py` give one success and one conflict |
| NewEvidence and Cancel | `Investigation.transition` compares versions before an effect. `tests/properties.py` drives stale edits, frozen approvals, retries, cancellation and reordered signals. The burst exercise checks the stored high-water mark |
| Revoke, Deny and Commit | `Activities.commit_note` verifies current work, exact command, fresh evidence and active independent lead, then locks and inserts one synthetic target row. `tests/quality_smoke.py` observes PostgreSQL blocking with `pg_blocking_pids`. Queued revocation in `tests/shared_smoke.py` prevents a new row |
| Lose and Reconcile | The real test worker exits with code 73 after the mock commit. Revocation occurs before the retry, then a replacement recovers the matching receipt. The service is restarted from persistent history and the Python SDK replays the closed history. A direct changed digest and a separately recomputed different command are refused. Client response loss is exercised separately |

Safety requires no commit by an invalid or stale actor, at most one effect, no note after winning cancellation, correct ownership on recovery and exactly one note on successful completion. The false `NoRecovery` invariant is a positive reachability control. TLC must produce a trace involving loss, revocation and recovery. Reaching revocation before observing loss is compatible with revocation after a crash because no intervening write is allowed. Five fault modes relax scope, version, revocation, effect uniqueness or receipt binding. Each must fail the safety invariant. An exception or timeout is a gate failure.

Run `python quality/model.py` with the pinned `TLC_JAR` and an optional existing `RELAY_EVIDENCE` directory. The transition count is TLC generated states minus the sole initial state, including repeated destinations. Failing searches stop at the first counterexample. Their counts are partial. The tests cross-check selected traces and additional fields omitted by the abstraction. TLC does not prove the Python, SQL, Temporal SDK or service deployment.

## Delivery, crash and reordering

[Delivery.tla](../../quality/Delivery.tla) checks a second finite safety contract. One immutable pending approval has a stable update ID. The environment can acquire up to three transport epochs, lose one process, expire a lease, deliver distinct in-flight copies in any order, revoke, supersede, cancel, decide, project or reject. The model identifies claimants by epoch. An epoch can send once, and a lost process can no longer send or acknowledge. Already-sent messages may still arrive. Temporal deduplication and atomic target ordering are assumptions represented by one decision for the update. Other commands are abstracted as invalidation or cancellation. Time is abstracted as expiry. There is no claim about liveness at the epoch bound or under infinite failures.

| Formal path | Executable check |
| --- | --- |
| Accept, Claim, Crash, Expire, Claim | `tests/replicas.py` kills the process before the RPC, waits for a second epoch on another API and verifies completion without client repair |
| Send, duplicate or reordered Arrive | Concurrent approval from separate APIs uses the same Update ID. Lost replies and the worker crash exercise receipt reconciliation. `tests/quality_smoke.py` also shuffles distinct incident revisions |
| Reject after expiry or a newer epoch | `tests/delivery_state.py` drives real PostgreSQL deadline and epoch comparisons. `quality/mutations.py` removes the epoch guard in a disposable copy |
| Revoke, Cancel, Supersede and Decide | Queued revocation, approval against stale evidence, and an approval versus cancellation race check the losing path and exact note count |
| Project | Projection and terminal receipt must agree, including under duplicate delivery. The worker marks observation before completion. A separate real admission test reads that intermediate status |

The safe search visited 4,363 distinct states out of 13,944 generated states including the initial state. The required recovery trace goes through a first-epoch crash, expiry, a second claim, at least two arrivals and successful projection. The safety predicate requires a payload exactly while pending, at most one effect, no stale refusal, no invalid write, and the corresponding effect count on each terminal outcome. The six mutations test lost payload, stale refusal, duplicate decision, authority bypass, stale or cancelled effect and premature success. Each must yield an invariant violation with a trace. An evaluation error is never treated as a counterexample.

## Fair turns after recovery

[Fairness.tla](../../quality/Fairness.tla) models a finite cohort of three eligible commands in each of four distinct ordinary and closing lanes across two teams. Each lane contains two healthy commands and one that can keep losing its lease forever. The latter may never complete. A turn ends in success or moves the failed attempt behind already eligible peers. The pulse bit makes an otherwise identical retry visible to the temporal formula. An outage can last any finite number of turns. `WF(Recover)` assumes stable restoration including working health probes. Weak fairness per lane requires continuous eligibility to result in turns. Each turn represents finite completion, failed send or re-eligibility after crash, including expiry of any wait.

`Safety` preserves the partition of pending and completed identities without duplicates. `Progress` requires eventual completion of **every healthy command** in all four lanes. The good graph has 5,396 distinct states, 21,748 generated states including the initial state and 21,747 successor checks. `NoRecovery` is false after an outage turn, restoration and progress. `drop` deletes work on failure. `hog` retains the repeatedly failing head. `starve` disables the peer lane. The latter two must yield liveness counterexamples with a recovered state and a cycle. A tool failure cannot count as a counterexample.

| Correspondence | Runtime observation |
| --- | --- |
| FIFO turn | A cancelled admission waiter releases capacity, with independent peer and closing progress in `test_pacing.py` |
| Rotate on lease loss | A previously claimed row with an expired lease yields to an earlier eligible peer in real PostgreSQL. The `rotation` mutant removes the eligibility-time comparison |
| Outage and recovery | `tests/outage.py` observes all first attempts, a quiet interval, a cold API restart, later progress and a single target note after Temporal returns |
| Pause and restore | `RetryGate` health checks coalesce. Waiting rows retain payloads. `tests/replicas.py` interrupts the worker after a database observation and revokes the actor before the local result can replay |
| Progress under exposure | The fixed healthy schedule checks in-window completions by team, final Harbor refusals and receipt conservation. The original lease and approval models remain mandatory |

This abstraction assumes fair access to locks, finite retries for healthy operations after restoration, a live API and compatible worker and a forward-moving database clock. Rows skipped by a lock eventually become available. New arrivals cannot indefinitely overtake an eligible peer. The model does not establish these assumptions, prove the Python or SQL implementation, handle continuous failures of healthy commands, place a bound on real time or ensure admission for an unbounded request stream.


## Independent restore points

[Restore.tla](../../quality/Restore.tla) explores one key, four points per app, workflow and target (missing, before effect, committed without mirror, projected), three surviving target states and independent flags for active identity, verified authority, missing admissions and acknowledgment. A matching cut and matching latest effect state are necessary. Projection repair never calls the target. No stale permit, active old grant, unacknowledged loss, duplicate effect or false projection may escape. The positive witness loads a committed receipt with revoked authority and an acknowledged loss, then repairs the projection.

The initial model run visited 3,118 distinct states and generated 3,127 successors. Removing any one of cut equality, receipt freshness, current revocation, pin checks, grant invalidation, explicit loss acceptance or idempotent repair produced a counterexample. `tests/restore.py` exercises actual combinations. Hypothesis calls decision and reconciliation with 560 generated inputs. Two runtime mutants additionally test cut and identity checks. The model assumes serialized maintenance, an independently trustworthy latest receipt and identity, exact binding and no hidden writer. It proves neither actual SQL behavior nor progress through irrecoverable loss.
