---
name: verify-relay
description: Verify a synthetic Relay change or the exact 1.2.0-eval source archive on a private non-root Linux host. Gather failures, controls and release evidence without publishing or changing infrastructure.
---

# Verify Relay

Run from the source root. Start with [the risk matrix](../docs/quality/RISKS.md) and the invariant affected by the change. Write a failing observation first. Preserve its input and output. Correct the construction or authority boundary, reinforce it structurally, then repeat the observation through the interface a user employs. Never run an arbitrary archive, alter a live tenant, enable external effects or copy secrets into a report.

## 1. Prepare an isolated verification host

Use the supported Linux x86-64, CPython 3.12 platform with assertions enabled. Put tools, local mirrors and evidence **outside** the source tree. Use an empty database and Temporal development server for every test. The [trial](../docs/ADOPTION.md), [image and chart instructions](../docs/KUBERNETES.md), [OpenShell lint](../docs/SANDBOX.md) and [third-party inventory](../THIRD_PARTY.md) identify sources, exact releases and terms. The quality environment runs additional, optional product adapters. Obtain approval for their license exceptions first.

Mirror the seven hash-locked dependency sets on a matching staging host. Use one wheel directory or separate the three quality wheels. Mirror the TLC release from [v1.8.0](https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar). The checker pins its SHA-256. No plugin or external skill installation is needed.

```sh
export MIRROR="$HOME/relay-mirror"
mkdir -p "$MIRROR/wheels" "$MIRROR/test-wheels"
python3 -m pip download -d "$MIRROR/wheels" -r requirements-shared.lock \
  -r requirements-mcp.lock -r requirements-dsh.lock -r requirements-ui.lock -r requirements-oidc.lock -r requirements-bedrock.lock
python3 -m pip download -d "$MIRROR/test-wheels" -r requirements-quality.lock
```

On the verification host expose Java 21, Node 24, GNU tar, sha256sum, cmp, Helm 3.19.0, kubeconform 0.7.0, Syft 1.38.0 and umoci 0.6.0 on PATH. Adjust the absolute mirror paths as needed. Use a command shell dedicated to this run. The DSH profile uses a synthetic responder. Remove any cloud or provider settings. Tests need working loopback sockets. No-index installation does not establish network isolation.

```sh
export MIRROR="$HOME/relay-mirror"
export PATH="$MIRROR/bin:$PATH"
export PG_BIN="$MIRROR/pg/bin" TEMPORAL_BIN="$MIRROR/bin/temporal"
export CHROMIUM_PATH="$MIRROR/bin/chromium" OPENSHELL_CLI="$MIRROR/bin/openshell"
export RELAY_WHEELS="$MIRROR/wheels" RELAY_TEST_WHEELS="$MIRROR/test-wheels"
export RELAY_SCHEMAS="$MIRROR/schemas" RELAY_BASE_OCI="$MIRROR/base"
export TLC_JAR="$MIRROR/tla2tools.jar"
echo "660e7b331afbf57249801377f8352d12d953c838bf94e1dedd6b4c42bc6766c8  $TLC_JAR" | sha256sum -c -
python3 -m venv ../verify-env
. ../verify-env/bin/activate
python -m pip install --isolated --no-cache-dir --no-index --require-hashes \
  --find-links "$RELAY_WHEELS" --find-links "$RELAY_TEST_WHEELS" \
  -r requirements-shared.lock -r requirements-mcp.lock -r requirements-dsh.lock \
  -r requirements-ui.lock -r requirements-oidc.lock -r requirements-bedrock.lock -r requirements-quality.lock
```

The measured browser is Chromium 158.0.8127.0 from the separately acquired @sparticuz/chromium 158.0.1 archive. Its extracted Linux executable SHA-256 was `78af8b346e62fd075f14f898754c867a217302095cac0efb5560f9307aff3121`. The doctor expects PostgreSQL 16.16, Temporal CLI 1.11.0 with server 1.33.0 and OpenShell 0.1.14. Use the protected runner image or verify tool digests before running. Version probes alone do not authenticate binaries.

## 2. Launch and drive

```sh
python -B quality/verify.py doctor --out ../preflight
python -B quality/verify.py fast --out ../change
python -B quality/verify.py all --out ../evidence-12-eval
```

**One release command** is the last line. Earlier commands are optional. Choose a new destination for each run. The doctor checks the external tools, locks, architecture, source and web syntax. Fast adds the full unit profile, generated tests, TLC and the full set of code mutants. All adds three real database mutants, a two-API and two-worker outage exercise, a six-window legacy load gate, the ten-window [fixed arrival protocol](../docs/quality/PRESSURE.md), service and UI tests, OpenShell policy lint, coverage, a clean core environment, chart, two core image builds with separate installer paths, SBOM comparison and repeatable archive. Missing tools, unexpected skips, absent expected failure markers, timeouts and differing archives fail the gate. A separate 240-second budget covers the [native recovery drill](../docs/RECOVERY.md) only. The added guide integration, bounded model and metadata checks have separate limits of 260, 90 and 12 seconds. The retained budgets for all other work are 90, 360 and 1,200 seconds respectively. Individual limits are committed in `verify.py` and recorded alongside elapsed time. These allow variation on a shared host. They are regression tripwires, not service latency objectives. Never raise a budget without two controlled repetitions, the cause, a reviewed decision and a follow-up gate.

The added provider lanes have individual budgets of 45 seconds for properties, 85 for TLC and 245 for the full protocol test. Leave loopback 30000 free. No real cloud settings or inference are used. The TLA+ abstraction models one admission, three reads, two turns and one acknowledged throttle. Check both the reachable success trace and the eight defective cases. It assumes atomic authority observations and durable claims. It cannot prove the implementation correct or account for vendor billing.

For manual inspection run `python tools/try_shared.py`. With `RELAY_MCP=enabled` the same disposable server offers MCP. Use separate credentials as in [the README](../README.md). The harness creates its own databases, so a manual instance is unnecessary for automation.

| Feature | Where to drive | Where to look |
| --- | --- | --- |
| [Provider policy](../docs/PROVIDERS.md) | tests/provider_smoke.py, tests/provider_properties.py, quality/inference_model.py | provider_smoke.log, provider_properties.log, provider_model.log, tlc-inference-*.log |
| Decision owner and replay | [Operator](../docs/OPERATOR.md), tests/adopter.py, tests/decisions.py | adopter.log, decisions.log, decision_model.log, decision_properties.log, tlc-decision-*.log |
| Recurring objective | [Watch demo](../docs/GOALS.md), tests/goals_smoke.py, tests/goals_faults.py | goals.log, goal_faults.log, goal_properties.log, goal_model.log, tlc-goal-*.log |
| Reviewed guides, expiration and restore | [Use a guide](../docs/KNOWLEDGE.md), tests/knowledge_smoke.py | knowledge.log, knowledge_model.log, memory_profile.log and report.json |
| Identity, roles, scoped resources | `tests/public_smoke.py`, `tests/quality_smoke.py` | `mcp.log`, `quality.log`, `report.json` |
| Durable admission, capacity, lease fencing, effect races | `python tests/replicas.py` | `replicas.log`, `mutant-epoch.log`, [failure map](../docs/quality/DELIVERY.md) |
| Fairness and recovery | [Run serially on a reserved host](../docs/TESTING.md#comparing-pressure) | `outage.log`, `pressure.json`, `pacing.log` and `tlc-fairness-*.log` |
| Replicated load and backpressure | `RELAY_EVIDENCE=/absolute/new-existing-folder python tests/soak.py` then `python quality/load_budget.py /absolute/new-existing-folder/soak.json` | `soak.json`, `load_budget.log`, [assumptions](../docs/quality/DELIVERY.md) |
| Review, ambiguous delivery, replay | `tests/shared_smoke.py` | `recovery.log`, actual mock row, replay event count |
| Generated histories, hostile inputs | `tests/properties.py` at seed 411823 plus offsets | `properties.log`, `mutant-*.log` with shrinking traces |
| Actor ordering and receipt | `quality/model.py` | `tlc-*.log`, [assumptions](../docs/quality/MODEL.md) |
| Native restore, version isolation, receipt reconciliation | `python tests/restore.py` | `restore.log`, `tlc-restore-*.log`, per-store hashes and time to readiness |
| Diagnostic expiry and cleanup | `tests/probe_smoke.py`, CLI policy lint | `sandbox.log`, `lint.log`. Gateway double only |
| Handoff and DSH receipts | `TEST_PROVIDER=dsh TEST_BROWSER=1 TEST_OIDC=1 TEST_QUICK=1 python tests/shared_smoke.py` | `collaboration.log`, `browser.log`, `local.log` |
| Distribution | `ci/chart.sh`, `ci/oci.sh`, `quality/rebuild_image.py`, `tools/package.py` | `chart.log`, `core.spdx.json`, `inventory.log`, `source.zip` |

## 3. Evidence and cleanup

`report.json` is atomically updated after each step. Inspect status, exact elapsed times, return codes, log digests, model traces, seeded samples, version numbers and branch data. `coverage.json` includes uncovered lines and edges. A crash leaves partial evidence. Save the smallest failing trace before fixing it. Private logs may contain machine paths, transient identifiers or diagnostic data. Share only separately reviewed, redacted evidence. Disposable services normally stop via context managers. Interrupt the manual launcher with Ctrl+C. A hard kill may leave processes. Verify the owned temporary cluster and PID before stopping it. Use a disposable runner and discard its workspace after retaining approved reports. No broad process cleanup or cluster mutation is needed.

For archive verification run a **separately trusted copy** of `quality/independent.py` from outside the extracted tree. Use the reviewed ZIP digest and policy pin from the publisher or a protected release channel. The checker verifies the exact file set, mode, paths, checksums and policy, then creates a fresh venv. It launches via the supported core entry point and drives the original 15 HTTP observations plus asynchronous polling, exact command replay and scope checks using only the standard library and four principals. It checks teardown and exact rebuild, then reruns the full gate when `--full` is present. This is process and client independence. It does not constitute independent human audit.

```sh
export RELAY_GOLDEN_SHA256="$REVIEWED_POLICY_SHA256"
python3 -IBS /trusted/independent.py ../candidate.zip --sha256 "$REVIEWED_ZIP_SHA256" \
  --out ../acceptance --full
```

## 4. Protect the checks

Review [the structural contract](../docs/quality/POLICY.md) before changing any gate. In CI use a protected pipeline definition and a runner-owned preflight that verifies the hash of `quality/trust.sha256` against the independent protected `RELAY_GOLDEN_SHA256` and checks every listed digest before executing repository code. The job runs `sh ci/quality.sh` with an absolute, new `RELAY_EVIDENCE_PATH`. A local developer pin by itself cannot stop a writer who controls both the repository and the runner.
