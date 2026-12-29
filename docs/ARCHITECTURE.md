# Architecture and recovery

```text
Browser, v1 REST clients or authenticated MCP clients
      | individual bearer
      v
API replicas  <--------> PostgreSQL membership, outbox and receipts
      | authenticated Temporal Update with Start or Update
      v
relay/{team}/{work_id}         Temporal OSS history, task queues, timers, retry
      |
      v
Worker activities  -----> PostgreSQL read models, journal and snapshots
      |                  ^ one transaction per projection
      |---- rules or local advice
      |---- optional routed model -> validated plan -> DSH reads -> advice
      |---- optional DSH -> scoped FastMCP -> authorized synthetic evidence
      |
      +---- independent lead approval -> mock note and unique target receipt
```

## Ownership

`multi.py` provides schema initialization, account provisioning, revocation, export, worker and API entry points. `shared/api.py` reads authenticated status from PostgreSQL. `shared/commands.py` normalizes input and stores the command, its hash and a receipt key atomically before sending the command to the Temporal namespace `default` locally or `relay` in the chart, queue `relay-12-eval`. Multiple API instances may serve the same team. PostgreSQL holds membership, immutable snapshots, admitted request digests, projection versions, reviews, skills, evaluations and the simulated ticket target. The ledger derives from team work. Shared precedent links require the [current approved and revalidated guide](KNOWLEDGE.md). An API-side transport loop drains unsent or uncertain commands. Temporal remains the sole investigation workflow engine.

`shared/investigation.py` owns all transitions and ordering. `workflow.now` and a workflow-local asynchronous lock provide deterministic timestamps and serialization during replay. A Temporal Update with Start creates or reuses the team and incident workflow. A successful command is deduplicated in workflow history and the projection transaction. Interactive mutations include revision and version. Concurrent writers with the same starting version cannot both change state. Close and cancellation are terminal. Cancellation is serialized behind work already in progress. It cannot interrupt an in-flight operation or retract a committed note.

`shared/activities.py` does external work. Inspections have a 40-second start-to-close timeout and at most three attempts. Routed work instead has one durable reservation and one activity attempt. A pending cancellation can stop further routed sends before its own workflow transition. See [model routing](PROVIDERS.md) for deadlines and in-flight limitations. Other transactional activities retry transient exceptions with bounded backoff. Returning an authorization refusal is a business outcome. Long-lived faults can stall the queue and need operational intervention. A failed inspection may be retried explicitly. Each evaluation has a fresh attempt identifier. The workflow never runs model or network code directly.

## Admission and scope

`WorkRef` validates team and work before constructing `relay/{team}/{work}`. Only an Atlas reference can add a diagnostic attempt. HTTP and MCP use the same typed principal and `Operations.call`. The entry point resolves the route and checks its grant before choosing an adapter. `scoped` opens a database transaction, sets the team locally and locks the actor row for membership-sensitive operations. Failed authorization closes the transaction. The nine resource policies also filter unqualified reads and reject out-of-scope inserts. Members remain a global authentication directory.

A short PostgreSQL advisory transaction lock orders quota checks and receipt creation. It is released before the Temporal RPC. The workflow still owns mutation ordering. Workflow update IDs are the admitted event IDs. A transport failure triggers a scoped lookup for a committed response. [Delivery receipts](API.md#durable-command-receipts) and [the bounded models](quality/MODEL.md) describe ordering and the externally visible contract.

### Transport state machine

1. `submit` locks current membership for the transaction and serializes team capacity and work admission in that order. One `requests` row is both receipt and outbox. Its primary key is team and event. A unique binding includes the work, actor and digest. PostgreSQL checks that exactly one of pending payload, refusal or successful response is present. Pending data includes the normalized action, fixture, provider name, principal fields and input digest. No bearer is copied. Existing IDs do not reserve more storage.
2. Synchronous admission holds the first eight-second transport lease. Deferred admission is immediately due. Each API runs two ordinary senders and one closing sender per team. They select by the later of retry time and lease expiry, then acceptance time and ID with `FOR UPDATE SKIP LOCKED`. An empty poll sleeps half a second. Claims use the PostgreSQL clock and increment the attempt number. `Ticket.load` rechecks the work reference, actor, event and digest. I/O starts after commit. An expired or replaced sender may still be running. Only a live epoch may release a lease or record a refusal. A live sender can reschedule an ambiguous RPC after a deterministic jittered delay of 1–2, 2–4, 4–8 then 8–16 seconds, keyed by command digest and claim epoch. Background calls time out after six seconds including lazy connect, leaving two seconds of nominal lease margin. Inline calls can still wait 80 seconds and lose ownership. The PostgreSQL epoch condition stays authoritative. An API crash leaves a recoverable expiry.
3. All deliveries use the same [Temporal Python SDK client](https://python.temporal.io/temporalio.client.Client.html). Initiators use Update-with-Start with USE_EXISTING and REJECT_DUPLICATE. Follow-ups use the validated work handle. The same event key is the Update ID. Older RPCs may arrive late and a single operation can outlive its lease. Temporal orders updates. A workflow lock, admission digest, current versions, unique journal rows and unique mock target key protect effects independently of transport ownership. Delivery order across commands is unspecified. Two commands can both be accepted yet compete for the same version. The losing command is rejected or an older signal is recorded as ignored.
4. The worker records observation, rechecks authorization, then projects a successful outcome with its terminal receipt and clears the pending payload in the same transaction. This worker receipt is authoritative even if the sender has died. A committed note can be reconciled after a lost activity acknowledgment using only the matching receipt. A deterministic Update refusal terminates the command via a live sender. A terminal closed work projection without a matching success also fences further changes. Unknown infrastructure errors retain the command. No caller token or admin impersonation is used for replay.

### Pacing and recovery

Each authenticated team has independent process-local admission slots and FIFO turns for ordinary and closing work. Within a lane a single transaction enters the connection pool. Queued callers leave on cancellation. No RPC waits inside this turn. Separate processes still serialize at the shared team lock. Authentication and reads share pool capacity. The FIFO turn cannot order other API replicas, guarantee backend service or bound total traffic.

Each API uses a lazy Temporal client. After an uncertain background send, `RetryGate` coalesces the SDK health probe locally with a one-second timeout. On a failed check it spaces probes by 1–2 then 2–4 seconds. First attempts continue until the shared intake budgets fill. Repeated claims pause until a healthy response. A worker lease stays recoverable through process death. The next replica can independently probe. A working gRPC health service is required. If it lies or becomes unreachable while updates still work, repeat attempts can stall. Alert on overdue receipts and verify health queries from each API. No cross-team credential, queue data or command is copied through this gate.

The Temporal SDK runs the idempotent `admitted` observation and the short deterministic rules inspection as [Local Activities](https://docs.temporal.io/local-activity). There are eight local slots per worker, eight regular slots and eight database connections. A lost workflow task can repeat a local check before a marker is durable. The first observation timestamp is write-once. Commands still require matching membership and current state at projection or mock effect commit. Inspection uses immutable fixture inputs. A repeated read can generate another attempt ID before the result is recorded. All model-backed inspections, projections and target writes use ordinary scheduled Activities. Incompatible histories need versioned deployment or migration before any real rollout. Use a fresh namespace and database for this evaluation.

### Operating limits

Keep at least one healthy API and worker and ensure database and Temporal durability. Each API adds six sender loops across the two fixed teams. There are still per-process admission slots, queue limits in PostgreSQL and bounded waits on Temporal RPCs. Idle polling and retries cost resources. Independent closing capacity improves access during a burst but does not guarantee fairness, preemption or a delivery deadline. The workflow lock can serialize several long updates. If every API is down, pending rows wait until one returns. Broken inputs, permanent infrastructure faults, a missing workflow or integrity failures may require operator intervention. Failed starts can leave empty Temporal histories waiting for work. There is no automatic dead-letter discard, retention job, history rollover, or rolling upgrade support.

Set `RELAY_TRACE_LOG=1` for local request and reconciler events. Correlate a work ID with the Temporal workflow ID and the PostgreSQL event receipt. A reconciliation line includes the team, work ID, first 16 digest characters, attempt epoch and outcome when available. The digest prefix is diagnostic only. Delivery receipt state is authoritative. For scoped service diagnostics inspect pending count, oldest acceptance and highest epoch under a transaction-local team as a trusted operator. Avoid dumping payloads.

```sql
BEGIN READ ONLY;
SELECT set_config('relay.team', 'atlas', true);
SELECT count(*) AS pending, min(accepted_at) AS oldest, max(attempts) AS max_epoch
FROM requests WHERE team = 'atlas' AND payload IS NOT NULL;
COMMIT;
```

Investigate sustained growth, repeated retries or old admissions before resending. Restore the same task queue and compatible workers. Reconcile the event and target receipt before operator repair. Never free capacity by deleting a pending row or changing its digest.

## API and workload boundaries

`shared/contract.py` declares the supported route table and generates OpenAPI. Both `shared/api.py` and `shared/public_mcp.py` call `Operations.call` with a verified principal. The MCP server has no database mutation implementation. It uses the same command admission, team reads and version checks as REST. Authentication is repeated per HTTP request. The browser uses compatibility routes and polls the same projection.

The optional Atlas diagnostic uses a second workflow `relay/atlas/{work_id}/probe/{attempt_id}` on `relay-atlas-probe-v1`. An independent operator issues a bounded claim against existing evidence. Temporal sees an ID and claim digest. A separate trusted worker resolves exact inputs, verifies authority and coordinates creation, a single fixed check and cleanup. The investigation never waits for a diagnostic or treats its result as an approval. [Lifecycle and recovery](SANDBOX.md) describe the residual risks.

## Evidence and effects

Triage projects a pending state, reads a synthetic ticket, metric and change log, validates advice and projects the snapshots atomically with the journal entry. The DSH adapter creates a new session per attempt. A fixed Messages-compatible streaming responder selects real MCP reads and evaluates their results deterministically. The harness discovers tools, calls them via streamable HTTP and emits call and result events. The worker checks session, names, arguments, unique call IDs and evidence hashes. Its short-lived capability is bound to a work ID and isolated endpoint. Each read checks that the original admission and active member remain valid. No database secret goes into the bridge environment. The responder is a protocol fixture, with no model quality claim.

Only policy code may form a note from fresh fixture evidence. Approval binds team, work, requester, revision, ticket, attempt, decision, citations, evidence digests and exact note. An independent lead must supply the current version and digest. The worker locks the current application view and membership, recomputes evidence and commits a unique receipt to the paired relay_target database before writing the application mirror. A retry after commit may acknowledge an identical prior receipt without reauthorizing a new effect. Any changed receipt fields fail closed. Projection of the approved outcome follows separately. A reader can temporarily see a committed note before the approved transition. This is at-least-once execution with one idempotent mock effect.

## Operation and limits

The six-case evaluation runs the deterministic baseline and candidate on identical inputs. A trial passes only with the expected action and every required citation. A short shared lock excludes application mirror changes during the count comparison. This checks only application-visible notes. The [native recovery drill](RECOVERY.md) separately counts actual target rows. The scoring function has no effect capability. Repeated deterministic trials check reproducibility. They add no statistical coverage. Cost per accepted outcome divides simulated spend across reviewed runs by accepted reviews. Estimated net minutes subtract reported time on all reviews from manual estimates on accepted work only. No labor savings are verified.

The shared service caps admitted event IDs per work and commands in flight per process. Workflow history, activity retries, new work and total journals can still grow. Before long-running use test server-directed deployment upgrades, continue-as-new, deployment-wide quotas, retention, cleanup of abandoned admissions, pagination, populated schema migration, native cluster backup and failover testing. Avoid changing deterministic code for in-flight workflows without replay and compatibility tests. A new schema or deployment should use a separate task queue and namespace. Do not replay live effects during recovery.

The `lab.py` one-person demo shares policy, fixtures and UI assets but has independent SQLite persistence, its own local recovery logic and simpler authentication. Never mix its data or APIs with shared mode. The UI exposes only actions granted by the current server. Real AgentGateway, enterprise memory, schedulers, cloud models, ticketing integrations, remote execution and incident webhooks are outside this implementation.

## Recurring objective

[The watch contract](GOALS.md) uses shared/goal_flow.py for serialized waits, shared/goals.py for API admission and SDK calls, shared/goal_store.py for transactional fencing and shared/goal_rules.py for pure threshold and suppression logic. Signal projection sends a wake only after commit. A lost wake is recoverable from the current head. No watch may call the note or execution adapters.

## Evaluation boundaries

```mermaid
flowchart LR
  U["Browser and CLI"] --> A["API · principal and team grants"]
  M["MCP client"] --> A
  A --> P[("PostgreSQL · team work, journal, watch and guide")]
  A --> T["Temporal OSS · investigation and watch"]
  T --> W["Worker · admission and current evidence checks"]
  W --> P
  W --> F["Synthetic fixtures"]
  W --> D["Optional DSH · deterministic responder"]
  D --> R["Scoped read-only FastMCP"]
  R --> F
  W -->|"separate approved command"| N[("Synthetic target · unique receipt")]
  A -->|"revalidated recipient view"| I["In-app decisions"]
```

Each watch holds up to eight findings with a decision candidate per opening. No separate task broker or privileged side channel is needed. Worker activity dispatch and reader validation share [the same policy](../shared/decision_store.py). Only a later wake may publish. Issuance is the database mutation under lock, never an outbound send. A user sees a fresh projection at the next poll. The full [operator journey](OPERATOR.md) and [surface matrix](SURFACES.md) identify the typed boundaries.

## Version 1.2 memory evaluation

The [1.2 evidence ledger](MEMORY.md) is a typed, append-only application projection. It adds no service. Review writes share the journal transaction. Fresh guide reads rebind every approval, initiator, membership and source. Numeric diagnostic imports are limited to a trusted test port.
