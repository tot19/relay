# Evaluation acceptance before implementation

Reproduce the missing notice API on the untouched 0.9 extraction with tests/prior_decisions.py. Freeze the 0.9 backlog as the protocol. Every scenario uses a synthetic incident. No connector, outbound delivery, execution or inferred consent.

| Risk | Observable invariant | Executable check |
| --- | --- | --- |
| Routine work interrupts someone | Default unassigned watch produces an inspectable finding and zero notices | tests/decisions.py |
| Lost dispatch acknowledgement | Kill a worker after the transaction. Two returning pollers, signal replay and retries yield one stable issued ID | tests/decisions.py |
| Cleared, moved or missing authority | Hold dispatch after equal qualifying findings. Require one current decision, explicit clear and reassignment suppressions, exact deferrals for unavailable evidence and inactive recipient | tests/decisions.py |
| Readback bypass | Recheck permission, assignment, episode, evidence, decision identity, pending intent and withdrawal on use. Deny foreign and revoked sessions | tests/decisions.py and tests/adopter.py |
| Stale receipt, policy or restored state | Hide and refuse while uncertain. Count zero approval or target effects before independent approval. Preserve cold restore fences | tests/adopter.py and tests/goals_faults.py |
| Decision implies approval | Require an independent interactive actor, the current work version and a real proposal manifest. Crash after target commit, then reconcile exactly once | tests/adopter.py |
| Unreproducible assertions | Pin adversarial seeds and independent outcomes. Reject weakened fingerprints. Require bounded TLC counterexamples for broken gates | tests/decision_properties.py and quality/decision_model.py |
| Release drift | Keep prior contracts, masks, clocks, mutation checks, floors and all load windows. Compare a second extraction and an isolated operator run | quality/independent.py and evidence checker |
