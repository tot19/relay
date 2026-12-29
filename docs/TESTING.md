# Reproducing the checks

Use the [release verification runbook](../quality/SKILL.md) for the mandatory full gate, negative controls, exact pins, budget and artifact checks. Commands below run individual subsets for diagnosis. A green subset cannot substitute for the release gate.

Use the [native tools](ADOPTION.md) and an activated Python 3.12 environment. Tests use local ephemeral ports, temporary directories and generated synthetic identities. Run as a non-root user. No network service or account is needed outside the host.

```sh
python3 -S -m unittest discover -s tests -v
python -m pip install -r requirements-shared.lock
export PG_BIN="$HOME/relay-tools/pg/bin"
export TEMPORAL_BIN="$HOME/relay-tools/cli/temporal"
export PYTHON="$PWD/.venv/bin/python"
sh ci/shared.sh
```

Core discovery skips tests for unavailable optional profiles. The shared script also launches the trial through its CLI and runs the full real service integration. The checked CI definition runs core, wheel policy, chart and service jobs. Supply a trusted nonprivileged Linux amd64 shell runner with a Python 3.12 shared venv (`PYTHON`), `PG_BIN`, `TEMPORAL_BIN`, `RELAY_WHEELS`, Helm, kubeconform and `RELAY_SCHEMAS`. The service job includes the synthetic OpenShell lifecycle with its gateway test double. For a client MCP deployment set `RELAY_TEST_MCP=1` and include the MCP lock in the service environment. Reproduce the [offline image and chart gates](KUBERNETES.md) separately for every site release. Do not run untrusted changes on a privileged or networked project runner.

## Optional suites

After reviewing the terms, install all optional wheels together. Use a pre-approved Chromium binary already present on your machine. Omit browser flags for a headless API-only test. Use the same hashed files with `--no-index --find-links` when disconnected.

```sh
python -m pip install -r requirements-shared.lock -r requirements-oidc.lock \
  -r requirements-ui.lock -r requirements-mcp.lock -r requirements-dsh.lock -r requirements-bedrock.lock
python -m pip check
export CHROMIUM_PATH=/absolute/path/to/chromium
RELAY_TEST_SHARED=1 RELAY_TEST_UI=1 RELAY_TEST_MCP=1 RELAY_TEST_DSH=1 RELAY_TEST_OIDC=1 sh ci/check.sh
python tests/public_smoke.py
python tests/provider_smoke.py
python tests/adopter.py
python tests/decisions.py
python tests/goals_smoke.py
python tests/goals_faults.py
python tests/probe_smoke.py
TEST_BROWSER=1 TEST_OIDC=1 python tests/shared_smoke.py
TEST_PROVIDER=local TEST_QUICK=1 python tests/shared_smoke.py
TEST_PROVIDER=dsh TEST_QUICK=1 python tests/shared_smoke.py
```

- `tests/public_smoke.py` starts real services and four official MCP client sessions. It checks the eleven exposed tools, tenant hiding, viewer refusal, event deduplication across transports, steering conflicts, revocation, trace redaction and an independent approval through REST. Every v1 operation is exercised and checked against the generated JSON Schemas. The retry case checks a 409 conflict on a healthy run. To review contract changes run `python3 -BS -m shared.contract > docs/openapi.json` and inspect the diff.
- `tests/probe_smoke.py` runs the real diagnostic workflow and PostgreSQL on synthetic fixtures. Only the gateway is replaced. It exercises allocation and cleanup errors, late provisioning, effective policy mismatch, altered evidence, duplicate requests, revoked permission, work cancellation, expiring grants and replacement resource refusal. Follow [the separate live procedure](SANDBOX.md) before allowing credentials.
- Unit and adapter tests exercise failure recovery, stale, missing and high-impact evidence, policy constraints, CLI and API round trips, access-file downgrade, duplicate identities, real FastMCP stdio, in-memory and scoped HTTP denials, real DSH tool events and offline JWT verification.
- The shared test spawns real PostgreSQL, Temporal, API and worker processes. It checks team and role denial, reordered intake, concurrent steering with one 409, stale approval, one target write after duplicate approval, one ledger entry and a historical duplicate after closure.
- A test-only process exits with code 73 immediately after the target transaction and before acknowledging the Temporal activity. A replacement worker must reconcile the original receipt on a later attempt. The test then stops and restarts the persistent Temporal dev server, API and worker and reviews the same case. A separate test revokes a queued approver before restarting the worker and checks that the target remains empty.
- The browser extension creates three independent contexts including a 390 px lead, waits for polling, opens evidence, approves, completes a review and verifies a foreign team's empty view. The offline browser suite covers signal advance, replay, metric and change details, scores, ledger, publishing and mobile layout.
- The optional identity extension starts the API with operator-pinned disposable verification keys, validates a locally signed token and rejects an incorrect audience, forged role and team, disabled subject and local bearer. It skips interactive issuer login. `TEST_QUICK=1` omits recovery and denials. The local provider test uses a loopback wire fixture. The DSH profile requires three real MCP reads whose hashes match persisted evidence.

See [delivery checks and the load protocol](quality/DELIVERY.md) for the two-replica fault and backpressure gates. The fleet driver uses four independent service processes and a temporary real database and server. Run load alone on the host.

## Comparing pressure

Read [the protocol frozen before the changes](quality/PRESSURE.md). Keep other suites and builds off this host. A local file lock excludes another pressure or outage process for the same UID. The CI resource group serializes this project's jobs. Reserve a runner separately to exclude other workloads. The original six-window driver and its exact timing floors still run.

To inspect a single clean candidate with the provided v0.5 raw measurements, set the variables in [the offline runbook](../quality/SKILL.md). The full suite also runs these gates against the protected reference. `RELAY_EVIDENCE` must be a private, new directory outside the source. Extract the separate evidence ZIP and point `PRIOR` to its `measurements/v05/pressure.json`.

```sh
export RELAY_EVIDENCE="$(mktemp -d)"
python tests/outage.py
python tests/pressure.py
python -BS quality/pressure_gate.py "$RELAY_EVIDENCE/pressure.json" --baseline "$PRIOR"
```

The optional raw-file comparison requires the archived host signature and SHA-256. Omit `--baseline` to use just the protected historical totals. To reproduce the old exposure, unpack the exact 0.5 source into an isolated directory. Copy only `tests/pressure.py` and `tests/outage.py` into its tests directory. In that copy run `python tests/outage.py --baseline`, then run the same pressure driver with another private directory. An independent new measurement will have a different digest. Keep it separately and compare `audit(prior,baseline=True)` with `audit(candidate)` via `compare` in `quality/pressure_gate.py`. Never replace the CI reference with a passing rerun.

Seed 603117 fixes fixtures and benchmark retry jitter. The production helper derives jitter from stable event or delivery identity. The harness sends a reproducible common wire workload to both versions. Observed timing, OS scheduling and generated credentials vary. The waiter budget limits new retries only. All first sends occur even if a slow prior response caused lateness. See `lateness_ms`. The guard reconstructs keys, actors by lane, fixtures, hints, node choice, deadlines, counts and latency distributions from the raw records. The live driver independently compares each durable event to its team, work, results, snapshots and journal. Redistributing the source does not embed personal machine paths or API tokens.

## Offline and packaging gates

Mirror packages, tools and approvals first. On a console-only disposable Linux VM with only the loopback interface, prevent host proxying or forwarding and remove shared service sockets. Run `sh ci/isolated.sh`. It checks that only loopback is present before and after the full shared test. Inspect independent network logs for attempted egress. This host denied interface enumeration, so this guard could not establish isolation here. No-index installation and browser origin checks are separate, narrower results.

For sandbox verification follow [the OpenShell operator procedure](SANDBOX.md). Run the source release checks from a clean tree.

```sh
python3 -S tools/package.py ../candidate.zip
python3 -S tools/package.py --verify ../candidate.zip
unzip -q ../candidate.zip -d ../fresh
cd ../fresh/relay-ops-lab-1.2.0-eval
sha256sum -c SHA256SUMS
```

Create a new venv outside the extracted tree. Repeat the applicable suites from the extraction and compare a second independently built archive. Packaging uses `tools/files.txt`, rejects symlinks, path escapes, oversized files and duplicate entries, and fixes timestamps and permissions. Review each newly included file for secrets before distribution.


## Disaster recovery and version boundaries

Run `python tests/restore.py` from the shared environment. The [operator guide](RECOVERY.md) describes the native fault sequence and optional exact prior-release comparison. The latter needs the historical ZIP separately. The normal gate uses the same pinned old workflow bytes in a real queue-isolated poller. The historical command also starts the original full worker. Only the complete suite needs quality dependencies.

## Reviewed guide acceptance

Follow the [provenance guide](KNOWLEDGE.md) for controlled provider, restore and paired tests. Run the full verification suite once against the exact source ZIP, including all prior service, pressure, coverage and mutation checks. A missing or stale source must yield no shared precedent. Never lower a floor to admit a change.

Run `python tests/goal_properties.py` with Hypothesis and `python quality/goal_model.py` with the pinned TLC JAR. See the [frozen watch protocol](quality/GOALS.md). Copy only tests/prior_goals.py to a disposable 0.8 extraction to reproduce its three missing routes. Never run the fault worker against a persistent deployment.

## Version 1.2 memory evaluation

See [the 1.2 memory regression](BENCHMARK.md). The regular release suite includes an exhaustive experience model, eligibility mutants, generated commands on real PostgreSQL, withdrawal after restore and a golden stream digest. Paired timing windows and offline model calls run separately on an idle host.
