# 0.5 reliability acceptance contract

This is the test plan for the unchanged 0.4.0 source digest `6dfe6a7b5a25b45286c80b204ace9bf03f354f27c7d3abbfa1bbb1c4171c9b7e`. Use sealed synthetic deployments with two API processes, two worker processes, real PostgreSQL and Temporal. Run the baseline against a separate verified extraction with only the test drivers copied in. Never repurpose another release's database. Fixed seed 501739. No hosted services or production credentials.

| Priority | Observable boundary | Executable acceptance condition |
| --- | --- | --- |
| P0 | API death in transaction | `tests/replicas.py` must observe rollback and no workflow projection |
| P0 | API death immediately before start or update RPC | A committed request is individually recoverable without a repeat POST. A second API finishes it. With both APIs down, restart recovers a durable asynchronous acknowledgement |
| P0 | API death after the server returned start or update success | The original work, journal and single effect remain visible. An exact retry returns the matching receipt. A changed actor, role or command cannot reuse it |
| P0 | Worker death at the target, cancellation, loss of authority | Kill the writer after target commit but before activity acknowledgement, restart, and assert exactly one effect. A revoked pending actor cannot execute. Approval racing cancellation yields one winning transition. Observe receipt status from the correct principal only |
| P0 | Reconciler crash, duplicate deliveries, lease expiry | Force a stale claim to lose to a new epoch. Refuse stale lease completion. Test the real storage transition functions on generated interleavings. TLC must exhaust its finite model, reach recovery and find counterexamples when critical guards are removed |
| P1 | Admission pressure | With workers stopped, compare 20 Atlas starts across two API instances. Require an enforced team ceiling of 16 outstanding regular commands, four additional closing positions, and an independently admitted Harbor command. Restart workers and read back all admitted outcomes |
| P1 | Steady load | `tests/soak.py` tests the same loopback topology, mixed fixture order, concurrency tiers, warmup, fixed measurement and drain accounting on both versions. Correlate every success to a receipt and three snapshots. Report bounded latency, overload, retry, saturation and CPU/RSS signals without capacity extrapolation |
| P1 | No regressions | Reuse every existing verification gate from a clean extraction. Check per-file floors, the reviewed AST delta and deliberate failures, independent bootstrap pin, exact source and core image rebuild, SBOM, Helm rendering, secrets and prior archive digests |

The baseline mode must demonstrate the pre-fix failure directly. A timeout, unrelated crash or setup error cannot count as a reproduced failure. Release only when the same scenario and all mandatory gates run on the corrected bytes.

## Reproduction

Prepare the [offline gate environment](../../quality/SKILL.md), then create two private writable extraction roots. Keep baseline logs outside both roots. Verify the trusted older ZIP digest and internal checksums before copying any test code. Use the absolute paths of that unpacked 0.4 directory and an empty evidence directory for `OLD` and `OUT`. Launch the commands below from 0.5. Do not run two load drivers at once. Unset `TEST_PROVIDER`, `RELAY_COVERAGE` and proxy or inherited application settings.

```sh
(cd "$OLD" && sha256sum -c SHA256SUMS)
cp tests/fleet.py tests/fault_process.py tests/replicas.py tests/soak.py "$OLD/tests/"
mkdir "$OUT/v04" "$OUT/v05"
(cd "$OLD" && python -B tests/replicas.py --baseline && RELAY_EVIDENCE="$OUT/v04" python -B tests/soak.py)
python -B tests/replicas.py
RELAY_EVIDENCE="$OUT/v05" python -B tests/soak.py
python -BS quality/load_budget.py "$OUT/v05/soak.json"
```

The baseline uses the identical fleet and load driver. Its branch in the crash driver deliberately expects the original unrecoverable row and 20 pending admissions. The final checks for receipt headers, role revocation, four closing reservations and claim generation run only on 0.5. The pre-change observation took 11.777 seconds including fault process setup. The other team finished while one Atlas admission had no associated projection or replayable payload. This establishes a missing recovery mechanism for that row. It cannot establish a general recovery-time baseline.

### Instrumentation and bounds

`tests/fault_process.py` terminates a test process before transaction context exit (74), immediately before Update or Update-with-Start (75), after the awaited Temporal call and before the HTTP response (76), or after the mock target transaction and before acknowledging the activity (73). A separate test kills both API processes after HTTP 202 while both workers are stopped. No application switch can activate the test injector. Network ambiguity before a Temporal reply is also exercised by `tests/quality_smoke.py`. Real APIs, workers, temporal dev server, PostgreSQL and real SDK calls participate. The transport exception in that test is synthetic.

`tests/delivery_state.py` checks six parallel claims, epoch expiry, stale releases, cross-team withholding, worker observation and terminal scrubbing. With polling deliberately stopped, it drives Hypothesis against the real storage helpers with 45 examples configured and up to 16 steps. The reported history count counts constructions including Hypothesis exploration. Database time is advanced for a selected receipt by changing its deadline in the isolated fixture. The stateful test leaves a separate quota fixture for disposal. The completed outage and effect scenario checks for zero residual payloads **before** these new deliberate reservations. A disposable-code mutant removes only the epoch comparison. Its failing assertion must identify the stale claim on the newer lease.

### Fixed load protocol

The uninstrumented driver uses two distinct HTTP processes and two workers. PostgreSQL 16.16 allows 48 connections in the disposable fixture. Temporal CLI 1.11.0 uses Server 1.33.0 with local dev persistence. The driver repeats concurrency 2, 8 and 28 in that order twice on one deployment per version. Two seconds of warmup are excluded before every fixed twelve-second window. Each closed-loop lane issues one signal at a time with a unique event and incident. Lane 1 of each four uses Harbor and the others Atlas. Actors are evenly split at concurrency 2. Requests alternate APIs. The fixture sequence uses `501739 + 10000 * repetition + 100 * concurrency + lane`. The first 429 triggers one retry of the same event on the other API after 90 ms. A second 429 ends that offered event after another 90 ms wait.

Successful starts, including those draining after each window, must have a matching team and computed work ID, committed response, work projection and three snapshots. Successful responses complete a workflow command and may still need human review. Throughput counts only completions inside the window. Latency is client elapsed time including a possible retry for successful submissions through drain. p50 is the median, p95 and p99 use nearest rank. Rejected events have separate counts and raw timings. No work may be left without a response and these signals must create zero notes. Every batch includes two foreign work denials. Saturation changes how many events are offered. The trial does not imply a fixed arrival rate or production capacity.

`soak.json` contains per-event observations and roughly 250 ms samples, with schemas in the file. Depth counts unresolved rows per team in the success-only fixture. It is a sample, with a separate deterministic saturation test. CPU estimates use process CPU deltas divided by observed wall time. Peak RSS sums the two APIs, two workers and Temporal, including potentially shared pages. PostgreSQL, clients and other processes are excluded. The host exposed nine logical CPUs in affinity and 10,206,448 KiB of memory. No cgroup quota was observable. No dedicated hardware, cluster network, long soak or availability objective was tested.

### Budget decision

The first development runs on 0.5 yielded 40–41, 80–87 and 47–121 in-window completions and maximum successful p99 of 1,386, 2,024 and 5,754 ms respectively, rounded up. Based on this variation the gate requires respectively 12, 36 and 18 completions per window with p99 at most 4, 7 and 15 seconds. All tiers must drain within 20 seconds, show at least 20 samples and complete at least two commands per team inside each window. No final overload is permitted at 2 or 8 lanes. At 28 the development trial refused 123/198 and 132/278 offered events. The tripwire permits up to 85 percent overload there to catch collapse on a shared runner. Every tier requires zero unexpected errors and sampled pending depth at most 16 per team. Two intentional sample corruptions must fail the verifier. Budgets are conservative regression checks for this fixture. Compare the separately supplied clean release measurements with these calibration observations before changing them.
