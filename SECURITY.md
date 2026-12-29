# Security boundary

Evaluate only synthetic incidents on dedicated private infrastructure. The trust domain includes the OS, local administrator, API, Temporal service, all workers, PostgreSQL, installed binaries, browser and configured loopback model. Loopback offers no protection from another untrusted local process. An attacker with database, worker, service network or Temporal control access is outside the application authorization model. No production endpoint, hosted credential, confidential input or live tool is required or supported.

## Enforced in shared mode

- One database actor maps to one team and role. A viewer reads. An operator also starts, steers, cancels, reviews, evaluates and proposes. A lead can additionally approve and publish, except Harbor disallows both. A lead cannot approve a proposal they requested or publish a draft they authored.
- Random tokens are generated per actor and only their SHA-256 digests persist in the database. Alternatively use pinned-key JWT validation. Scope comes from PostgreSQL. Browsers keep credentials in memory. No account selector or ambient cookie substitutes for a token.
- Requests reject unknown fields, forged team assertions, invalid origins and untrusted hosts. All shared reads select by team. Work IDs are identifiers, never authorization. Evidence, approvals and active roles are rechecked at sensitive boundaries. Membership revocation blocks the next request and queued effects that have not passed their authorization transaction.
- The model has no write interface. A per-attempt FastMCP listener checks a random bearer, deadline, method and exact work scope. None of these evidence tools accepts a path, shell command, team override or write. The separate client-facing MCP server can create and steer synthetic investigations through the same authenticated command layer as REST. It never grants a model approval authority. The mock target rechecks approval and commits under an idempotent key. The [sandbox gate](docs/SANDBOX.md) is separate.
- Local exports omit prompts and evidence. API assets are served with a same-origin content policy. Shared startup rejects unknown profiles and arbitrary execution settings. The one-person demo defaults to open access and is inappropriate for shared users.

## Residual risks and operating rules

Use an isolated network and block Internet egress at the infrastructure boundary. No untrusted code or third-party plugins. A restricted environment, read-only DSH settings, a Temporal deterministic workflow sandbox and URL validation do not isolate a process. Privileged operators can change data or replay histories. Integrity digests detect inconsistencies without providing signed or append-only audit records. Temporal histories and local files can contain prompts and evidence. Protect backups, delete expired data and avoid logging tokens. Role changes cannot withdraw already-read data. Revocation cannot undo a committed note or immediately stop a running model. JWT expiry is checked on admission. Later activity checks use membership and request digest. Revoke membership when disabling pending work.

The single-host topology has no transport TLS, Temporal service authorization, per-tenant database roles, distributed rate limiting, secret manager, key rotation service, automated retention, workload attestation or audited SSO. Compose credentials can be inspected by engine administrators. Authorize only trusted infrastructure users, limit process and request resources, and review registry advisories and licenses. Production adoption requires independent controls at identity, service, network, sandbox, gateway and target layers.

## Kubernetes and client boundaries

The [chart](docs/KUBERNETES.md) requires PostgreSQL TLS verification, Temporal mTLS, API HTTPS, scoped Secret references, non-root containers and no API server token. These settings need live proof. Enforce a restricted namespace, controlled labels, default-deny ingress and egress, verified DNS, workload quotas and supply-chain verification at admission. DNS and other policies can create bypasses. Never trust an unvalidated collector, load balancer, extra service or forwarding header. Avoid logging headers, prompts, tool arguments or evidence at any layer. The service still shares a database role and worker trust domain across teams. Nine shared resource tables enforce PostgreSQL row security with transaction-local `relay.team` and matching write checks. The global membership table bootstraps authentication. A role with neither superuser nor BYPASSRLS is mandatory. A service process can set the tenant parameter and the schema owner can change policies. These controls contain missing predicates, while compromise of that service or owner remains outside the boundary. Split migration and runtime ownership and use independent infrastructure trust domains before handling mutually untrusted tenants.

Role checks lock the current membership row through each authorized database transaction. A completed revocation blocks the next check. A read or effect already ordered before revocation can finish. Projection may reconcile an identical committed receipt after revocation. In-flight network delivery, old evidence in browser memory, pending diagnostic cleanup and worker control require separate controls. See the [ordering model](docs/quality/MODEL.md).

Only enable the public MCP endpoint for trusted private clients. A user's bearer can also be used against REST. Use a dedicated low-privilege member, keep tokens outside chat and model contexts and disable untrusted plugin clients. Use separate audiences and policies at a self-hosted gateway before granting third-party clients narrower delegated authority. Evidence text is untrusted input. Operator-only OpenShell credentials never belong in the Relay chart or an MCP caller. [The test procedure](docs/SANDBOX.md) explains the difference between expiring application authority and actual workload termination.

## Disclosure

Report issues privately to the maintainer or security contact of the adopting deployment. This source snapshot has no hosted disclosure inbox. Before publication designate one and define response timelines. Include affected version, setup, expected behavior and a minimal synthetic reproducer. Remove all secrets, private evidence, customer data and internal addresses. Do not post sensitive details publicly.

## Pending command storage

The pending PostgreSQL record contains the authorized command and approved synthetic fixture, goal or review text. Limit access to trusted service identities and encrypted storage. Protect WAL, replicas, backups and Temporal history under the same controls. Success or refusal clears the live payload but cannot erase previous storage copies. Long outages may retain a pending command indefinitely. Never put credentials, personal information or real incident details in payloads. Revocation blocks future membership checks. Delivery is allowed to reach Temporal to resolve a previously accepted request. A still-active or reactivated account with the same role is not a distinct membership epoch. Keep disabled principals disabled, never reassign actors and reconcile outstanding admissions before any reenrollment. Per-team limits cannot protect against privileged service compromise or establish hard network isolation.


## Recovery authority

The [cold recovery procedure](docs/RECOVERY.md) requires an external change record, two independently verified private input pins, the latest authoritative membership and target inventory, and exclusive fencing of all processes. Operator manifests are sensitive and unsigned. In particular, database OIDs, application-supplied protocol tags and build strings cannot establish identity. A compromised database owner, dishonest operator or unannounced replacement of a running store is out of scope. The second database has forced tenant RLS and shares the login and host. Split privileges and fault domains for real deployment. Never sign off on unknown receipt status, reuse a backup witness, or manually change control flags to force availability.

## Reviewed guide threat boundary

Read [authority and retention](docs/KNOWLEDGE.md). Treat old comments, goals and every index answer as untrusted. Never reuse an approval. The proofs assume trusted application code, database writers, operator witness and clocks. They cannot detect a privileged coordinated rewrite, prevent a reader retaining an earlier result or provide complete data erasure. Track expiry and retire keys explicitly. Keep external memory services and untrusted execution disabled.

## Recurring watch

Treat both worker and Temporal histories as trusted tenant infrastructure. Restrict direct signal, update, poll and history access. A wake conveys no membership or approval. Restrict fixture and policy edits, monitor clock skew and archived digests, and isolate the optional MCP/DSH profiles. See [authorization, retention, replay and cold fences](docs/GOALS.md). Do not interpret a database projection as proof that a worker is currently polling.

## Decision inbox and stale clients

An attacker may replay an old notice, switch teams, submit a stale manifest, race reassignment or present partial evidence. A notice has no action endpoint. The API derives team and actor from each authenticated principal and rechecks active membership, live assignment and the latest work before returning any notice. Assignment requires a separate authorized lead. Evidence gaps and in-flight requests block publication. A pause, reassignment or policy fence prevents old consent from being reused. Only an independently submitted current approval can create a synthetic receipt. Keep local tokens private, never share the launcher's account directory, and discard stale tabs. Browser refresh is polling, not revocation of data already read.

Trust the service operators, protected PostgreSQL and Temporal histories, clock, approved deployment cohort and recovery process. A privileged database writer or compromised API is outside this threat model. All drills use disposable data. A real adopter must gate ingestion, retention, server-side audit, key rotation, CNI and recovery as described in the [release decision](docs/RELEASE.md).

## Optional inference egress

Default deny. The core and Kubernetes evaluation use rules. Treat [hosted inference](docs/PROVIDERS.md) as an explicit exception limited to a separate synthetic native deployment. Require reviewed egress and residency, dedicated IAM or key scopes, trusted operator-controlled paths, secure rotation, provider-side quotas, OS limits and billing monitoring. Worker children use filtered environments under the same trusted OS identity. This does not isolate secrets from malicious local code. Require a dedicated machine or separate deployment per trust domain. Protect unencrypted loopback. Deny arbitrary plugins and sensitive custom fixtures. A model never confers an approval, skill promotion or permission. A dispatched request can be processed and billed after withdrawal. Disable inference while reconciling any ambiguous state.

## Version 1.2 memory evaluation

Only trusted test ingestion may add diagnostic records. Append-only protects against ordinary app updates. A database owner or a compromised service process can subvert it. A one-day use window does not physically delete durable synthetic evidence. Do not ingest PII. The optional loopback model benchmark accepts trusted binaries only, starts no public listener and is outside the product trust boundary.
