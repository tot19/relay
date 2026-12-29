# From a watch to a reviewed guide

## Run the acceptance demo

Use an isolated non-root Linux x86-64 host with glibc, CPython 3.12, a writable temporary directory and available loopback ports. Follow [native acquisition and digests](ADOPTION.md) for PostgreSQL 16.16 and Temporal CLI 1.11.0. The prepared core trial needs only the shared lock and those two tools. The scripted demonstration also needs the optional DSH, MCP and browser profiles. See the [dependency review](../THIRD_PARTY.md) and [mirror setup](../quality/SKILL.md) including Chromium provenance. Set MIRROR to your approved local directory.

```sh
sha256sum -c SHA256SUMS
python3.12 -m venv .venv
. .venv/bin/activate
export PG_BIN="$MIRROR/pg/bin" TEMPORAL_BIN="$MIRROR/bin/temporal"
export CHROMIUM_PATH="$MIRROR/bin/chromium"
python -m pip install --no-index --find-links="$MIRROR/wheels" --require-hashes \
  -r requirements-shared.lock -r requirements-ui.lock -r requirements-mcp.lock -r requirements-dsh.lock
python -m pip check
```

**One command from the extracted source root** after provisioning

```sh
python tests/adopter.py
```

Keep Python assertions enabled. This is a headless operator walkthrough with generated identities, native databases, a development server and separate processes. It creates its own temporary stores. It never attaches to a configured site. Each PASS corresponds to an observation. The final RESULT is JSON containing synthetic IDs, call names, audit timestamps and modeled workload. The script cleans up on normal exit. On failure retain the log for private triage and verify the test processes stopped. A clean rerun starts a new site.

| Step | What to verify |
| --- | --- |
| Intake and steering | The CLI submits an incident. A viewer opens the same ID over MCP. The operator changes the investigation goal and starts a watch in Chromium. The browser closes. |
| Independent decision | The operator names a lead before the qualifying revision. A new event and a durable timer fire. The DSH session and FastMCP read ticket, metric and change. A second browser at 390 px opens the lead's one review link. REST, CLI and MCP agree on the decision ID and evidence. The target is empty. |
| Interrupted approval | Unauthorized approval fails. The named lead submits a separate versioned approval. The test worker stops with exit 78 after the target receipt commits but before its local copy. The notice is hidden while the approval is unresolved. A replacement worker reconciles one note. |
| Recurring toil | Two outcomes are explicitly accepted, each with its own mock note. An operator proposes a fixed guide. Another person publishes it. A third incident recalls it against current evidence. Its target remains unwritten. |
| Review effort | Open Value to distinguish held or escalated evidence, repeat categories and eligible draft opportunities. The ledger uses accepted fixture minutes, all entered review seconds and simulated text-length tokens. Watch checks are counted separately. There is no individual productivity ranking or verified saving. |

The optional DSH 0.3.0rc2 session uses a deterministic local responder. No provider credential or weights are required. For observation without optional tools run `python tools/try_shared.py`. Sign in as avi, open Watch on the seeded Atlas pool incident, set the timer to 4 seconds and enter bea as review owner. Close the tab while keeping the launcher open. Reopen the printed link with Bea's separate token. Inspect the metric, then pause the watch. The next refresh removes the decision. End with Ctrl+C. See [team setup](../README.md#run-the-shared-trial).

## When should a finding interrupt someone?

Only an independent Atlas lead can be named, and only with a live team membership and write grant. Omitting the owner leaves an inspectable routine finding. Assignment controls are for the watch initiator or a lead and act on future openings only. The change invalidates the prior assignment. Quotas and expiry are those of the [watch](GOALS.md). No permanent subscription or notification broker is added.

A verified finding queues a small candidate in the same locked PostgreSQL watch row. A **later** Temporal wake serializes dispatch against other writers. A shared per-work admission lock and locked member, work, journal and snapshot reads protect the decision. The source must still match the opening, policy, threshold, plan, revision, digest and proposal manifest. A gap in the intervening journal defers. Only a complete sequence of ignored older signals may change the version without changing identity. The notice carries the original decision version. Always fetch the latest work before issuing any approval.

| Audit phase | Meaning |
| --- | --- |
| routine | No assignment or independent approval needed. The finding is still available while its evidence is current. |
| pending | A later wake has yet to revalidate it. A retry of its own publication is insufficient. |
| deferred | Evidence, authority, consent or proof is unavailable, stale or changing. Recheck on subsequent active wakes. A fenced site refuses the request. A paused, exhausted or restored watch cannot silently resume publication. |
| issued | A named reviewer had a current decision at commit. The first issued_at survives redelivery and temporary deferral. A fresh read must pass all checks again. |
| suppressed | Explicit healthy revision, resolution, supersession, intent change, reassignment or watch control. This opening cannot be reissued. |

GET goals exposes the latest outcome and timestamps per opening plus the most recent deferral reason, without the internal proposal or notice ID. A historical issue is not evidence of current permission. GET decisions returns only the authenticated recipient's currently actionable rows. The inbox renders a link, never an automatic effect. Reads and the next wake may differ if facts have changed. There is no guaranteed human attention, browser delivery, push, message queue or external communication. Previously displayed pixels cannot be withdrawn. Watch termination bounds retries and projection retention. See [the API matrix](SURFACES.md).

## Check the limits independently

Run `python tests/decisions.py` with the same setup. [The pre-change plan](quality/DECISIONS.md) and [original acceptance cases](quality/ATTENTION-09.md) define the comparison. Eight initially matching findings include one actionable, two terminal suppressions, four deferrals and one unassigned finding. The worker exits at the durable issue before activity acknowledgement. Restart two workers and redeliver the transaction twice. Check the immutable ID and timestamp, immediate read denial, evidence repair, changed intent, identity withdrawal and site fence. No approvals, receipts or grants are expected.

The [TLC model](../quality/Decision.tla) abstracts one opening and a recipient. Dispatch and read each assume an atomic locked view. Seven independent gates can be withdrawn, proof can disappear and return, and a commit acknowledgement can be lost. Safety covers uniqueness and refusing stale reads, invalid commits and loss on missing evidence. A reachability witness requires deferral, repair, issue, crash and replay. Ten defective variants must produce counterexamples. The model omits SQL implementation details, fairness, arbitrary post-commit corruption, multi-site loss and physical delivery. Compare the traces with the real drill and seeded application properties. The model does not prove the implementation.
