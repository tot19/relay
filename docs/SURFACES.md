# Supported shared API

The private REST base is `/api/v1/`. Send a per-person bearer and JSON. Use `X-Relay-Client: 1` for writes. MCP is opt-in at `/mcp`. [Authentication, examples and errors](API.md) and the generated [OpenAPI 3.1 contract](openapi.json) cover the shared service. Identifiers are case-sensitive strings. Work IDs are RUN- followed by 20 uppercase hex digits. Use work_id in MCP wherever REST has id. All versions, revisions, sequence numbers, intervals and trial counts are integers. Inputs with ? are optional. E means event_id string and V means rev and version integers. Non-numeric fields below are strings.

| Operation | MCP equivalent | Grant | Request → response |
| --- | --- | --- | --- |
| GET board | list_investigations | read | Team work, grants, catalog, ledger → MCP returns work summaries only |
| POST signals | — | start | E, case, incident?, seq?, version? → work summary |
| POST requests | submit_goal | start | E, case, goal → one-time work summary |
| GET deliveries/{event_id} | — | read | Own delivery → pending or terminal receipt |
| GET work/{id} | get_investigation | read | Current work, history, artifacts, notes, probes and verified hint |
| GET work/{id}/status | investigation_status | read | Work ID, V, status, update time |
| GET work/{id}/evidence/{rev}/{kind} | get_evidence | read | ticket, metric or change → digest and body |
| POST work/{id}/steer | steer_investigation | start | E, V, goal → work summary |
| POST work/{id}/cancel | — | start | E, V, reason → work summary |
| POST work/{id}/retry | — | start | E, V → work summary |
| POST work/{id}/approve | — | write | E, V, manifest → summary of mock note decision by independent lead |
| POST work/{id}/review | — | review | E, V, verdict, seconds, comment? → work summary |
| POST goals | create_goal | start | E, work_id, interval 4–60, threshold 1–40, decision_owner? → watch receipt |
| GET goals/{id} | get_goal | read | goal object or null, including scoped findings and decision history |
| POST goals/{id}/control | control_goal | start | E, watch version, operation, threshold only for steer, decision_owner only for assign → watch receipt |
| GET decisions | list_decisions | write | Empty body → notices array, at most eight, only the authenticated recipient |
| GET work/{id}/knowledge | related_knowledge | read | matches array of zero or one revalidated guide and current evidence |
| POST work/{id}/propose | — | propose | Empty object → guide name and version |
| POST skills/{name}/{version}/publish | — | publish | Empty object → published boolean, different reviewer |
| POST skills/{name}/{version}/retire | — | publish | Empty object → retired boolean |
| POST eval | — | eval | trials? 1–20 → paired result |
| GET eval/{report} | — | read | Integer report ID → paired result |

The launch defaults are local identities, deterministic advice and no execution. All grants are team-scoped. A lead in Harbor cannot publish or write. Watch control requires its owner or a team lead and a fresh version. A watch receipt contains id, goal_id, run, state and version. A notification ID is an opaque digest and never a capability. The named owner sees only current items with decision `review_mock_note`, work_id, work_version, goal_id, run, opening, revision, owner, evidence_digest and issued_at in Unix seconds. Fetch the work again before any independent approval.

Use a fresh E for each logical command. On uncertain acknowledgement reuse the same principal, target and exact body. Watch event IDs have a separate per-work scope. Normal workflow POSTs support asynchronous HTTP 202 admission and subsequent delivery lookup. Skill operations, watches and MCP are synchronous. Status 403 indicates an insufficient grant, 404 a hidden or absent resource, 409 an incompatible state or changed payload and 429 a quota. Honor Retry-After when present. A 503 can require refresh or reconciliation. See [dispatch semantics](OPERATOR.md).
