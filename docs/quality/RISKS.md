**0.6** adds [overload and outage acceptance checks](PRESSURE.md) and [bounded recovery progress](MODEL.md#fair-turns-after-recovery).

**Historical 0.4 checks.** See the [0.5 delivery acceptance contract](DELIVERY.md) for the next comparison. The original observed.json is historical.

# Acceptance matrix for the quality foundation

Starting point is the unchanged 0.3.0 archive with SHA-256 `efc63ae53ebc85e74f7d6af6c49c658bd9fab623ad06fec15fce9be893a8f3ab`. The 38 prior opt-in tests passed. The following risks came from reading its service and storage boundaries. A hypothesis becomes a finding only after a failing observable check. Commands run from a clean tree in the verification environment described in [the runbook](../../quality/SKILL.md). Use `python quality/verify.py all --out /tmp/relay-evidence` for the complete gate.

| Priority | Risk and invariant | Reproducible check | Evidence required |
| --- | --- | --- | --- |
| P0 | SQL reads rely on repeated team predicates. A foreign work key, event, history, evidence, approval, report, skill and diagnostic must not cross teams even when IDs coincide. Unscoped app data access must fail closed. | `python tests/quality_smoke.py` and `python tests/public_smoke.py` | Non-superuser DB policy and connection reuse, direct HTTP and official MCP results |
| P0 | Identity can go stale between authentication and use. A revocation or role downgrade ordered before admission, read, grant, cancellation or target authorization must win. An already committed note must remain reconcilable. | `python tests/quality_smoke.py` and `python tests/shared_smoke.py` | Paused requests, held membership locks, ordering, actual target rows, no cross-actor receipt |
| P0 | An acknowledgement can disappear after the effect. Only the same admitted scope and approved version may reconcile exactly one note, even after actor revocation. An approval cannot pass a cancellation or newer revision. | `python quality/model.py` and `python tests/shared_smoke.py` | TLC exhaustive completion, negative counterexample, real worker exit 73, durable service restart, matching receipt |
| P0 | Duplicate events, reordered signals and stale CAS updates may grow queues or change the proposed outcome. Success must deduplicate, lower revisions never replace newer evidence and the system must bound admission while preserving a close path. | `python tests/properties.py` and `python tests/quality_smoke.py` | Shrinkable generated action sequences, burst readback, event limits and terminal actions |
| P0 | A diagnostic may be revoked or get lost during provisioning. Never repeat an uncertain invocation or remove a replacement object. Close authority before cleanup. | `python tests/probe_smoke.py` and `python3 -S tests/openshell_probe.py --cli "$OPENSHELL_CLI"` | Real Temporal activities with a test double, separate real policy lint. Live enforcement remains blocked |
| P1 | Structural regressions can silently bypass a gate. Reject unknown privileged call sites, loss of identity checks, nondeterministic workflows, unscoped IDs, parse errors and suppression drift. | `python quality/architecture.py` and `python quality/verify.py fast --out /tmp/relay-fast` | Pinned exception identities, failing mutants, line and branch floors, no regenerated baseline |
| P1 | Work may be fast because no work happened. Measure a named fixed scenario and read back each outcome. Preserve user-visible continuity and isolate identities. | `python tests/quality_smoke.py` and `TEST_BROWSER=1 TEST_OIDC=1 python tests/shared_smoke.py` | Per-run latency samples, achieved throughput, exact counts, independent browser contexts and JWT denial |
| P1 | Local checks can miss release drift. Test exact extracted artifacts and prove the inventory, secret scan, build and manifest checks ran. | `python quality/verify.py all --out /tmp/relay-release` and `python3 -BS tools/package.py --verify ../release.zip` | Fresh no-index installs, recomposed digest, independent client observations, image SBOM and strict Helm render |

## Decision trail

1. Preserve previous releases and use a new empty application database and Temporal namespace. Do not replay the new workflow against old histories without an upgrade review.
2. Start with scoped construction and transactional checks, then enforce architecture mechanically, then exercise generated and real behavior. Treat model and runtime disagreement as a release blocker.
3. Do not infer deployment security, enterprise-scale capacity or financial savings from this isolated test. Keep shell and remediation paths closed.

## Reproduce the pre-fix observation

Only for the exact 0.4.0 test file shipped here. Extract the trusted original 0.3.0 ZIP into a **new disposable directory**, verify its SHA-256 above and check its internal manifest first. With the native test prerequisites active, use `OLD` for the absolute path of that disposable source root. The command removes the two imports and seven later assertions that require the newer transaction helper or fault injector. It leaves the original 36 comparisons. Never change the prior archival ZIP.

```sh
(cd "$OLD" && sha256sum -c SHA256SUMS)
sed -e '24,25d;130,135d;202,257d' tests/quality_smoke.py > "$OLD/tests/quality_smoke.py"
(cd "$OLD" && python tests/quality_smoke.py)
```

Expected exit 1 with all 36 named observations and the 17 failures in [observed.json](observed.json). An exception before the results line is an invalid reproduction. A second extraction reproduced the same vector. Run `python tests/quality_smoke.py` unmodified on 0.4.0 for all 43 positive observations. The separate ZIP acceptance run records the complete verified command and product digests.
