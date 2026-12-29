# Relay Ops Lab 1.2.0-eval

An Apache-2.0 reference implementation for investigating synthetic incidents together. Start an investigation, inspect its evidence, hand it to a different approver and recover from a lost write acknowledgement. Follow the same work ID in the inbox, API, terminal and Temporal history.

**For evaluation on self-hosted infrastructure with synthetic data.** No service registration, license key, hosted model, telemetry collector, weights or real infrastructure access is required. All tickets, alerts, changes, metrics and note targets are synthetic. The source archive includes no third-party binaries. Review [the license inventory](THIRD_PARTY.md) and [release gates](docs/RELEASE.md) before selecting a runtime distribution.

[How memory works](docs/MEMORY.md) explains what survives a restart, which approvals stay local to one case and how to reproduce the evidence. Version 1.2 adds a scoped review ledger and verifies prior work in fewer database round trips. The optional local reader trial measures a constrained diagnostic task. Its results are separate from the release gates. Use a fresh site.

## Start here

| Objective | Command after setup |
| --- | --- |
| Explore a disposable team inbox with core dependencies | [Shared trial](#run-the-shared-trial) · `python tools/try_shared.py` |
| Verify the full operator journey with the optional DSH and Chromium profiles | [Guided acceptance](docs/OPERATOR.md) · `python tests/adopter.py` |
| Exercise OpenAI and Bedrock protocol doubles and an OpenAI-compatible loopback endpoint | [Model setup and limits](docs/PROVIDERS.md) · `python tests/provider_smoke.py` |
| Compare current evidence with the frozen prior release | [Paired memory benchmark](docs/BENCHMARK.md) · `python -IB bench/regress.py --old /private/relay-ops-lab-1.1.0-eval.zip --out ../trial` |
| Challenge the decision boundary | [Eight matched cases](docs/quality/DECISIONS.md) · `python tests/decisions.py` |
| Reproduce release checks | [Verification runbook](quality/SKILL.md) · `python quality/verify.py all --out ../evidence-12-eval` |

The seeded Atlas incident can be watched without keeping a browser open. Name bea as the optional review owner to see a current decision in her inbox. Leave the field empty for routine findings. Changing the owner never forwards an earlier decision. [See the system diagram](docs/ARCHITECTURE.md#evaluation-boundaries), [REST and MCP matrix](docs/SURFACES.md), [threat model](SECURITY.md) and [adoption gates](docs/RELEASE.md). Stop at synthetic evaluation until an adopter has verified their own deployment.

## Select a model only when needed

[Model routing](docs/PROVIDERS.md) binds a reviewed destination to a team and the incident investigator. Two streamed turns surround three scoped, read-only DSH/FastMCP calls. Credentials stay on the worker. Only synthetic protocol tests have run for the hosted routes. Rules remain the offline default. Use a new protocol 12 site and keep earlier releases separate.

## Keep watching after you close the browser

[Run the two-client demo](docs/GOALS.md) on a shared signal. Open **Watch** and choose a margin and timer. A real Temporal workflow checks new evidence and wakes after missed notifications. Another teammate can inspect a verified finding on the original link. Pause, steer or end the watch without approving anything. The scope is one fixed advisory objective, with synthetic data and a ten-minute limit.

## Try a reviewed guide

Two accepted outcomes can become one time-limited, read-only check. [Follow the guided exercise](docs/KNOWLEDGE.md) to compare a fresh alert against both source revisions, see the current metric margin, revoke access or retire the guide. Reuse requires an explicit proposal and a separate lead decision. It cannot post a note. The default uses an exact PostgreSQL lookup with no extra service. Use a fresh shared site for this release.

## Recover a shared investigation

Run `python tests/restore.py` with the shared prerequisites below for a one-command native recovery drill. It replaces only its own disposable databases. A separate PostgreSQL database owns the synthetic note. The [recovery guide](docs/RECOVERY.md) covers fencing, lost records, current identity, replay, intentional refusal and queue isolation. Use a fresh site for this release.

## Intake while Temporal is unavailable

With PostgreSQL available the API can start, accept a bounded number of commands and show their age. Request `Prefer: respond-async` and save the returned `Location`. Check it with the same identity after a disconnect. An overdue command remains durable until a terminal outcome. For temporary 429 responses, the CLI supports [bounded, opt-in retries](docs/API.md#intake-under-pressure). See the [frozen pressure protocol](docs/quality/PRESSURE.md) and [reproduction instructions](docs/TESTING.md#comparing-pressure). Use new histories on the isolated relay-12-eval queue.

## Recovery across API replicas

Once accepted, a synthetic workflow command can survive the loss of its submitting API. The next healthy replica can deliver the same command to Temporal using a short PostgreSQL transport lease. Try [asynchronous submission and receipt lookup](docs/API.md#durable-command-receipts). A command finishing can leave the investigation open for a separate decision. [Failure and load tests](docs/quality/DELIVERY.md) cover API death, worker replacement, duplicates and overload.

## Quality foundation

Review [measured gates and known failures](docs/RELEASE.md) and the [risk matrix](docs/quality/RISKS.md). The release retains transaction-scoped team policies, membership checks at use, receipt binding and bounded command admission. The [verification runbook](quality/SKILL.md) includes the offline setup, architecture rules, seeded properties, bounded TLC model, mutation controls, browser path and archive acceptance. From the prepared environment run `python quality/verify.py all --out ../evidence-12-eval`. The ordinary shared trial below requires only the core profile and its local service binaries.

## Deployment and integration

- **[Kubernetes](docs/KUBERNETES.md)** is the primary deployment target. Build an OCI image offline, reference it by digest and deploy a private Helm release against separately managed Temporal OSS and PostgreSQL. Scale the API and workers independently. The chart was rendered and validated. A live cluster and a container runtime are still required for runtime acceptance.
- **[REST v1 and MCP](docs/API.md)** share per-request identity, team policy and Temporal admission. Use [OpenAPI 3.1](docs/openapi.json) or connect a trusted client to the optional Streamable HTTP endpoint. The public contract is for private networks. The default API exposes no MCP endpoint.
- **[Execution isolation](docs/SANDBOX.md)** is a separate gate. The only adapter accepts a fixed synthetic diagnostic, is off by default and requires an operator-controlled OpenShell gateway. The real linter and application state machine were tested. The gateway was a test double.
- **[License policy](THIRD_PARTY.md)** checks the 12 core Python distributions and every bundled license hash in a clean build. See [the machine-readable profile](licenses/application.json). OS, native SDK and optional profiles have separate terms, including copyleft and unresolved entries. No whole-stack permissive clearance is claimed.

Use a separate database and Temporal namespace for this release. Keep previous environments intact until an adopter has validated migrations, replay and rollback.

## Run the shared trial

The tested target is non-root Linux x86-64 with glibc and CPython 3.12. Provide a PostgreSQL 16.16 bin directory with server and client tools and Temporal CLI 1.11.0. [Exact acquisition, hashes and offline setup](docs/ADOPTION.md) are included. From the extracted directory run the following.

```sh
sha256sum -c SHA256SUMS
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-shared.lock
export PG_BIN="$(pg_config --bindir)"
export TEMPORAL_BIN="$(command -v temporal)"
python tools/try_shared.py
```

The single launch command creates a private, temporary PostgreSQL cluster with two databases, a Temporal development server with persistent history for the life of the trial, a worker, an API and a seeded investigation. Open the printed loopback link and use individual tokens from the printed temporary directory. Each file is named for its actor. Only the OS operator can read this directory. Use separate browser profiles and give each tester only their own token. This launcher is for simulated users on one trusted computer. Ctrl+C removes trial data. For a persistent local lab use [Compose](docs/ADOPTION.md). For the MCP trial, review its optional dependencies, install `requirements-mcp.lock` in the same venv and run `RELAY_MCP=enabled python tools/try_shared.py`.

1. Sign in as `avi`, the Atlas operator. Open **Evidence** and inspect the metric, change and ticket. Select **Update goal** and leave a handoff.
2. Open the same link as `bea`, the Atlas lead. Verify the proposal and click **Approve mock note**. Only a different authorized lead can approve. The first browser refreshes within about five seconds when visible and no dialog is open.
3. Return to Avi and record **Review outcome** with elapsed seconds. Repeat with **New run** → **Cart connections exhausted**. After accepting both outcomes as Avi, open Value and click **Propose runbook**. As Bea choose **Publish guide** in Skills. Open a new cart alert to see the current margin and the two source references before making any decision.
4. With a separate profile open the base URL at `/` as Harbor lead `cal`. Atlas work is inaccessible. Atlas viewer `dev` can inspect the case without changing it.
5. Try an ambiguous signal, advance it with a new revision or open a user request. The six-case scorecard compares two deterministic policies. Each run keeps the corpus and policy digests. Manual time is a fixture estimate, review time is user-reported, and tokens and cost are simulated. Verified savings stay unset.

The dashboard uses local assets. Phone layout is tested at 390 px. No listener is exposed to your LAN. For a physical phone use a private authenticated HTTPS route to the Kubernetes API deployment. No public preview or external tunnel is configured.

## What runs

| Surface | Implementation |
| --- | --- |
| Shared execution | Temporal OSS Python SDK, one workflow per team and work ID, serialized updates, retrying activities, separate API and worker processes |
| Shared data | PostgreSQL members, admitted command hashes, audit timeline, evidence, tickets, skills, evaluations and review data. Ledger and related work derive from these rows |
| Identity | Per-member random bearer or offline validation of signed tokens against a pinned JWKS. Server-side membership determines scope |
| Advice | Deterministic by default. Optional loopback chat-completions endpoint or a pinned DSH session that actually calls FastMCP with a deterministic streaming responder |
| Effects | A synthetic receipt in relay_target keyed by team and work, mirrored in relay. Real operations tools and arbitrary code execution are disabled |
| Isolation | [OpenShell](docs/SANDBOX.md) diagnostic workflow, expiring grant, evidence binding, revocation and reconciliation. Live containment remains unverified |

## One-person offline demo

```sh
python3 -S lab.py
```

Open http://127.0.0.1:8765/ on the same machine. The offline demo uses a separate SQLite store, a team switcher and seeded reviews. It has no shared workers and defaults to open local access. Keep it on a private machine. Its simple historical links and catalog are for training only. The provenance checks and paired evaluation require shared mode. Use a fresh `RELAY_HOME` to isolate experiments. To reseed only the disposable demo, stop it and run `python3 -S lab.py reset --confirm erase-lab`. An access-file-protected database cannot be reopened in demo mode. Existing offline users should start with a fresh directory. No database migration or import from earlier versions is provided.

## Further reading

- [Installation, persistence, model and identity configuration](docs/ADOPTION.md)
- [Shared REST and terminal contracts](docs/API.md) and [workflow design](docs/ARCHITECTURE.md)
- [Threat model and reporting](SECURITY.md), [test commands](docs/TESTING.md) and [release checklist](docs/RELEASE.md)
- [Contribution terms](CONTRIBUTING.md), [license](LICENSE), [notice](NOTICE) and [third-party provenance](THIRD_PARTY.md)
