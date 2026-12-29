# Public API v1

Use the [checked-in OpenAPI 3.1 document](openapi.json) or `GET /openapi.json` on the shared deployment. The supported prefix is `/api/v1/`. This contract covers private, authenticated team integrations. Clients must tolerate extra response fields. Incompatible changes require a new API version. Unversioned `/api/` remains a compatibility route for the existing browser, including its older optional event keys. The SQLite demo is a separate implementation.

In a [routed deployment](PROVIDERS.md), only the operator can set an investigator model. Unbound teams cannot submit new investigations. A successful work result includes `result.inference` with configured route, retry count and nullable usage. The same work read is available through MCP. A provider failure is a durable investigation outcome. Refresh its current version before a deliberate retry with a new event ID.

## Terminal example

Use `multi.py serve` on http://127.0.0.1:8765. The client prefixes `/api/v1/`, targets this origin and never follows redirects. Set `--port` for a different loopback port. Use `--token-file` for an individual private bearer file. JSON is sent to stdin only when `--post` is specified. The following commands assume the separate member files from [setup](ADOPTION.md). Each tester should run their own portion.

```sh
python tools/client.py --token-file "$RELAY_PRIVATE/avi" --post signals <<'JSON'
{"case":"pool","event_id":"atlas-demo-42","incident":"BP-42","seq":1}
JSON
python tools/client.py --token-file "$RELAY_PRIVATE/avi" board
```

The POST response includes `id`, `rev`, `version`, `status` and `intake`. Open `/#/atlas/inbox/RUN-...` using that ID. The same ID works in `python tools/client.py --token-file "$RELAY_PRIVATE/bea" work/RUN-...`. Retrieve the displayed `result.manifest` and inspect evidence before approving. Supply fresh event IDs for distinct operations. Retry a lost reply with the identical payload and actor. An event ID is an idempotency key scoped to the team. The v1 API requires an explicit key on every workflow command. Reuse it unchanged after an uncertain outcome.

[Typed REST and MCP matrix](SURFACES.md) · [Decision lifecycle](OPERATOR.md)

GET decisions uses the write grant solely to identify eligible leads. The read returns no capability or action token. Name a lead by including `"decision_owner":"bea"` during watch creation, or send `{"operation":"assign","version":1,"event_id":"assign-2","decision_owner":"bea"}` on an unassigned watch. The latter invalidates prior candidates. New assignments apply to future openings. Keep event IDs distinct for each watch change.

## Recurring goals

Use [the watch examples and lifecycle contract](GOALS.md) for synchronous POST goals, GET goals/{id} and POST goals/{id}/control. Watch commands have a per-work event namespace, control version and receipt separate from the investigation. `submit_goal` still opens a one-time request. `create_goal` opts an existing synthetic signal into recurring checks.

## Durable command receipts

The default workflow POST waits for a result. A 200 includes the projected work summary. To return after the PostgreSQL commit, add exactly one `Prefer: respond-async` header on a v1 signal, request, steering, retry, approval, cancellation or review. This is opt-in and REST-only. The supported MCP tools still wait for the ordinary result and use the same admission path. No guarantee is extended to skill, evaluation, diagnostic or SQLite operations.

```http
POST /api/v1/requests HTTP/1.1
Host: 127.0.0.1:8765
Authorization: Bearer <individual bearer>
Content-Type: application/json
X-Relay-Client: 1
Prefer: respond-async
Content-Length: 65

{"case":"pool","goal":"Check the deploy","event_id":"intake-742"}
```

The initial 202 includes `Preference-Applied: respond-async`, `Location: /api/v1/deliveries/intake-742`, a stable work ID, event ID and an acceptance time. Use a client that computes Content-Length. Poll that path as the same actor, for example `python tools/client.py --token-file "$RELAY_PRIVATE/avi" deliveries/intake-742`. Poll at a bounded rate with jitter. Other team members use the authorized work view when available. They cannot read the submitter’s delivery row.

| State | Meaning |
| --- | --- |
| `accepted` | PostgreSQL committed the normalized command. An API can deliver it after a restart. The worker has not recorded observation yet |
| `delivered` | A worker observed the matching command in the Temporal update handler. Membership and state checks may still reject it |
| `completed` | The command result, projection and journal committed. Retrieve `work/{id}` for evidence, failed triage, review or cancellation. Completion alone never grants permission for a note |
| `rejected` | Terminal refusal for this event. `rejection_status` gives the HTTP status. Fetch the current work before deciding whether a new command is needed |

`attempts` counts transport reservations including a possible crash before network I/O. It is distinct from worker activity attempts. Times can be null until observed. A duplicate deferred POST returns the existing receipt with status 202, which may already be terminal. A synchronous duplicate returns its stored result or refusal. Reuse the identical JSON object, event ID, action, work, membership, case and provider configuration. JSON member order and wire spacing are immaterial. Whitespace inside values and omitted versus explicit defaults are significant. Changed commands or another actor on the same team conflict with 409 when otherwise authorized. A separate team has a separate event namespace.

## Intake under pressure

`age_ms` measures elapsed database wall time since admission, clamped at zero. It freezes at the terminal timestamp. A pending command at least 30 seconds old has `overdue: true`. This is a diagnostic threshold. No deadline deletes an admission or grants authority to bypass review. `eligible_in_ms` is the rounded-up lower bound until both retry and lease times allow a claim. It is zero once due and null after termination. Database clock adjustments, service health, worker contention and the poll interval affect actual delivery.

A transient 429 supplies `Retry-After` in whole seconds. A busy process returns one. A saturated team returns one while the oldest pending command is younger than eight seconds, two from eight seconds and four from thirty seconds. The lifetime work limit has no hint. The JSON code remains `overloaded`. MCP returns tool errors with the same code and wait text, with no automatic resubmit. Never change IDs to evade a refusal.

```sh
printf '%s\n' '{"case":"pool","event_id":"capacity-17"}' | \
  python tools/client.py --token-file "$RELAY_PRIVATE/avi" --post --retry-for 6 signals
```

Default CLI behavior is one request. With a stable event key and a 1–60 second retry budget the CLI resends the same bytes at most four times, only after hinted 429 responses. It waits the hint plus deterministic per-event jitter of 50–250 ms times 1, 2, 4 or 8. The deadline limits when another request starts. An already running request may take longer. No automatic replay after an ambiguous transport error. Inspect receipts before deciding whether to retry. The benchmark uses a separate stricter client budget to keep matched exposures.

## Wire format

Static assets, the schema, `GET /health` for process liveness, `GET /admission-ready` for access to the PostgreSQL inbox and `GET /ready` for database and Temporal health are anonymous. Prefix these operations with `/api/v1/`. Send `Authorization: Bearer <personal token>`. An optional `X-Relay-Team` is an assertion verified against membership. No headers or fields can assign roles or impersonate actors. POST requires `Content-Type: application/json`, `X-Relay-Client: 1` and a bounded JSON object up to 16 KiB. The server checks Host and Origin, rejects query strings and serves no CORS grants.

| Method and route | Body or result |
| --- | --- |
| GET `deliveries/{event_id}` | Same active submitter only. State, work and event IDs, attempts, timestamps and optional rejection status. No payload or bearer |
| GET `board` | Actor, grants, available cases, team inbox, ledger, skills and last 20 evaluations |
| POST `signals` | Required `case` and `event_id`. Optional `incident`, `seq` and `version`. Supply current version on interactive advances. Higher sequence updates an open signal |
| POST `requests` | Required `case`, `goal` and `event_id`. Creates a separate user-initiated investigation |
| GET `work/{id}` | Versioned projection, chronological journal, evidence index, diagnostic attempts and audit entries, mock notes and scoped memory links |
| GET `work/{id}/status` | Current ID, revision, version, status and update time |
| GET `work/{id}/evidence/{rev}/{kind}` | Rehashed ticket, metric or change snapshot. Integrity mismatch returns 409 |
| POST `work/{id}/steer` | Current `rev`, `version`, new `goal`. The handoff survives future signals. Earlier advice stays unchanged |
| POST `work/{id}/cancel` | Current `rev`, `version` and `reason`. Stops future changes before a note is written |
| POST `work/{id}/retry` | Current `rev` and `version`. Failed triage only |
| POST `work/{id}/approve` | Current `rev`, `version`, exact `manifest`. Independent Atlas lead only |
| POST `work/{id}/review` | Current `rev`, `version`, `verdict` (accept, revise or reject), `seconds` from 1 to 86400 and optional `comment`. A pending note cannot be accepted |
| POST `work/{id}/propose` | Empty object. Two verified, recent connection saturation outcomes are required. Returns name and version |
| GET `work/{id}/knowledge` | Read a revalidated advisory and two cited proofs or an empty matches array |
| POST `skills/{name}/{version}/retire` | Empty object. Atlas lead retires all versions against the expected latest version |
| POST `skills/{name}/{version}/publish` | Empty object. A different authorized lead must publish a draft |
| POST `eval` and GET `eval/{id}` | POST takes `trials` from 1 to 20. Returns paired cases, citations, simulated cost, policy and fixture digests, and measured change in mock note count |

`signals`, `requests`, `steer`, `retry`, `approve`, `cancel` and `review` all require `event_id` in addition to the operation-specific fields above. This receipt protocol does not cover evaluations, draft proposals and skill publication. Inspect their state before resubmitting. Use identifiers matching `[A-Za-z0-9_-]{1,64}`. Changing an actor, fixture, provider or payload under a previously admitted ID causes a conflict. A duplicate success can return the original revision. GET current work to refresh. If an earlier signal arrives under a new event ID, its ignored entry advances the journal version but keeps the incident revision. A new signal must have a higher sequence to replace evidence. A recorded note freezes new incident revisions.

Application errors contain `{"code":"conflict","error":"Stale work version. Refresh first.","request_id":"..."}` with the same `X-Request-ID` header. Branch on status and code. A 400 is `invalid_request`, 401 `unauthenticated`, 403 `forbidden`, 404 `not_found` for missing or foreign work, 405 `method_not_allowed`, 409 `conflict`, 413 `too_large`, 429 `overloaded`, 500 `internal_error` and 503 `unavailable`. Proxies and malformed HTTP frames may produce transport errors before reaching Relay. A timeout, disconnect or 503 is ambiguous. Check the receipt as the original actor and retry only the same event. A pending admission can be redelivered by another API without client action. A 404 at one instant cannot exclude an in-flight transaction. Never invent a replacement ID for a lost reply. UI polling runs every 4.5 seconds on a visible page with no active dialog or action. Tokens are in memory, so reload requires sign-in.

### Admission limits

Each API process allows 12 normal commands and four approval, review or cancellation commands in flight per team. Wait for capacity and retry the same ID with backoff after transient overload. A PostgreSQL transaction serializes admission by team and work. Each new event consumes a receipt slot even if a later workflow check rejects it. Normal IDs stop at 64 total, approvals at 72 and cancellation or review at 80. Existing matching responses can still resolve at that ceiling. A limit on the investigation itself persists. Reconcile or retire it and seek operator review before starting another. Across replicas the shared pending budget is 16 per team for ordinary admissions and 20 total including closing actions. At saturation a new event over the limit gets 429 before insertion. A process slot may also return 429 for a retry of an earlier admission. Poll its receipt. These controls do not bound total storage, workflow retries or HTTP traffic across the cluster.

A version constraint on an absent incident returns 409. Compare revision and version when steering or approving. Work keys use `RUN-` plus 20 uppercase hexadecimal characters. The server derives the workflow ID and team. A client cannot supply either authority in a request body.

## MCP server for clients

Install `requirements-shared.lock` and `requirements-mcp.lock` together after reviewing [the optional profile](../THIRD_PARTY.md). On the API set `RELAY_MCP=enabled` and restart. On Kubernetes use an MCP-capable image and set `api.mcp=true`. The endpoint is `POST /mcp` using the official MCP 1.29.0 Python SDK, stateless Streamable HTTP, JSON responses and a 32 KiB request limit. Use the exact host and no query. Send your own bearer on every POST. Use HTTPS outside the loopback lab. The server validates it before handing a request-local principal to the SDK. It has no ambient user, privileged backend token, OAuth discovery service or shared session identity. Do not paste credentials into model prompts. Use a client you trust with the user's normal REST permissions.

| Tool | Arguments | Required grant |
| --- | --- | --- |
| `list_investigations` | none | read |
| `get_investigation`, `investigation_status`, `related_knowledge` | `work_id` | read |
| `get_evidence` | `work_id`, `rev`, `kind` | read |
| `list_decisions` | none | write, named recipient only |
| `get_goal` | `work_id` | read |
| `create_goal` | `work_id`, `interval`, `threshold`, `event_id`, optional `decision_owner` | start |
| `control_goal` | `work_id`, `operation`, `version`, `event_id`, `threshold` only for steer, `decision_owner` only for assign | start plus owner or lead |
| `submit_goal` | `case`, `goal`, `event_id` | start |
| `steer_investigation` | `work_id`, `goal`, `rev`, `version`, `event_id` | start |

Viewers can read. Operators and leads can submit or steer. There are no MCP tools for approval, execution, administrative changes, publishing or cancelling an investigation. A watch has its own cancellation command. Discovery names are constant across teams. The server checks grants on invocation. Authentication and origin errors are HTTP-level failures. Tool refusals return `isError` with an application code in the text. Callers should refresh after `conflict`. The same actor and event ID can safely retry the identical command across REST and MCP. A new event needs a new ID.

Example for a trusted local user, with `RELAY_USER_FILE` set to that individual's private trial token file and `RELAY_PORT` set to the printed port.

```python
import asyncio, os, uuid
from pathlib import Path
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

async def main():
    secret = Path(os.environ["RELAY_USER_FILE"]).read_text().strip()
    url = "http://127.0.0.1:" + os.environ["RELAY_PORT"] + "/mcp"
    cmd = dict(case="pool", goal="Review the metric", event_id=uuid.uuid4().hex)
    async with (
        httpx.AsyncClient(headers={"Authorization": "Bearer " + secret},
                          trust_env=False, timeout=95) as http,
        streamable_http_client(url, http_client=http, terminate_on_close=False) as (rx, tx, _),
        ClientSession(rx, tx) as client,
    ):
        await client.initialize()
        print([tool.name for tool in (await client.list_tools()).tools])
        result = await client.call_tool("submit_goal", arguments=cmd)
        if result.isError:
            raise RuntimeError(result.content[0].text)
        print(result.structuredContent)

asyncio.run(main())
```

The other direction uses a separate, short-lived listener. DSH receives only tightly scoped `read_ticket`, `read_metric` and `read_change` tools. It never receives a member token or the public API tool list. Test both directions with [the verification guide](TESTING.md).

## Extension points

- `relay.providers.Adviser` accepts a work ID, goal and scoped ticket, metric and change objects. Return `decision`, `reason` and `refs` only. Use `propose`, `hold`, `abstain` or `escalate`. Follow `relay.policy.safe_advice`. A provider never authors a ticket body.
- `relay.evidence.server` exposes `read_ticket`, `read_metric` and `read_change` with exactly `work_id` in the shared DSH path. `relay.session` limits the short-lived listener and validates receipts. A real gateway must independently verify actor, audience, policy version, team, scope, attempt, expiry and revocation.
- `shared.activities.Activities.commit_note` is the mock effect boundary. Before adding any target, require target-side authorization, an atomic idempotency key, result reconciliation and a fresh evidence check. Keep the Temporal retry test.
- Edit `fixtures/cases.json` or point `RELAY_CASES` to an approved replacement. Restart processes. Each case needs the same shape, a unique key, synthetic metric series, severity, ages, expected action and required evidence keys. Labels are removed from the shared workflow input. Existing snapshots remain revision-specific. Fixture changes are operator code changes.

## Reviewed guide requests

Use the same personal bearer for `GET /api/v1/work/{id}/knowledge` and MCP `related_knowledge` with `{"work_id":"<id>"}`. A viewer can read. A foreign ID returns 404. A known work item with no admissible match returns `{"matches":[]}`. The sole possible item includes a guide, source IDs and digests, current evidence reference and read-only margin result. Never treat it as an instruction or as evidence of present consent. The compatibility memory field lists only verified links. A draft appears only in the team catalog.

The three catalog POSTs above are authenticated synchronous PostgreSQL transactions. Submit `{}` without an event ID. The proposal uses the work as a category anchor and selects two current sources. A repeat for the same proofs returns the existing key. A new draft supersedes the previous head immediately. Confirm version and sources in board.skills before publishing. A racing or stale publish or retire fails with 409. On ambiguous reply reread state first. A hidden version can also mean missing authority or expired evidence. Retain the operating record of the key and inspect privately before assuming deletion. See [retention limits](KNOWLEDGE.md).
