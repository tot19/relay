# SPDX-License-Identifier: Apache-2.0
"""One versioned operation table for the supported REST and MCP surface."""

from relay.contracts import check

CODES = {
    400: "invalid_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "too_large",
    429: "overloaded",
    500: "internal_error",
    503: "unavailable",
}
# method, route, operation ID, grant, required fields, optional fields
ROUTES = (
    ("GET", "decisions", "listDecisions", "write", "", ""),
    (
        "POST",
        "goals",
        "createGoal",
        "start",
        "work_id event_id threshold interval",
        "decision_owner",
    ),
    ("GET", "goals/{id}", "getGoal", "read", "", ""),
    (
        "POST",
        "goals/{id}/control",
        "controlGoal",
        "start",
        "operation event_id version",
        "threshold decision_owner",
    ),
    ("GET", "deliveries/{event_id}", "delivery", "read", "", ""),
    ("GET", "work/{id}/knowledge", "knowledge", "read", "", ""),
    ("GET", "board", "board", "read", "", ""),
    ("GET", "work/{id}", "getWork", "read", "", ""),
    ("GET", "work/{id}/status", "status", "read", "", ""),
    ("GET", "work/{id}/evidence/{rev}/{kind}", "evidence", "read", "", ""),
    ("GET", "eval/{report}", "getEvaluation", "read", "", ""),
    ("POST", "signals", "signal", "start", "case event_id", "incident seq version"),
    ("POST", "requests", "request", "start", "case goal event_id", ""),
    ("POST", "work/{id}/steer", "steer", "start", "event_id rev version goal", ""),
    ("POST", "work/{id}/cancel", "cancel", "start", "event_id rev version reason", ""),
    ("POST", "work/{id}/retry", "retry", "start", "event_id rev version", ""),
    (
        "POST",
        "work/{id}/approve",
        "approve",
        "write",
        "event_id rev version manifest",
        "",
    ),
    (
        "POST",
        "work/{id}/review",
        "review",
        "review",
        "event_id rev version verdict seconds",
        "comment",
    ),
    ("POST", "work/{id}/propose", "propose", "propose", "", ""),
    ("POST", "skills/{name}/{version}/publish", "publish", "publish", "", ""),
    ("POST", "skills/{name}/{version}/retire", "retire", "publish", "", ""),
    ("POST", "eval", "evaluate", "eval", "", "trials"),
)


def resolve(method, route, body, *, legacy=False):
    for verb, path, action, grant, required, extra in ROUTES:
        parts = path.split("/")
        if len(parts) != len(route) or not all(
            a == b or (a.startswith("{") and b) for a, b in zip(parts, route)
        ):
            continue
        check(method == verb, "Unsupported method.", 405)
        keys = set(required.split())
        if legacy and "event_id" in keys:
            keys.remove("event_id")
            extra += " event_id"
        check(
            keys <= body.keys() <= keys | set(extra.split()),
            "Missing or unexpected fields.",
        )
        for key in {"goal", "comment", "reason"} & body.keys():
            check(
                isinstance(body[key], str)
                and len(body[key]) <= field(key)["maxLength"],
                "Invalid text.",
            )
        return action, grant
    check(False, "Unknown route.", 404)


def field(k):
    if k in ("seq", "rev", "version", "seconds", "trials", "report"):
        return {
            "type": "integer",
            "minimum": 1,
            "maximum": {"seconds": 86400, "trials": 20, "report": 1000000}.get(
                k, 1000000
            ),
        }
    if k in ("threshold", "interval"):
        lo, hi = (1, 40) if k == "threshold" else (4, 60)
        return {"type": "integer", "minimum": lo, "maximum": hi}
    if k == "operation":
        return {
            "type": "string",
            "enum": ["pause", "steer", "resume", "cancel", "assign"],
        }
    if k == "kind":
        return {"type": "string", "enum": ["ticket", "metric", "change"]}
    if k == "verdict":
        return {"type": "string", "enum": ["accept", "revise", "reject"]}
    if k in ("comment", "reason", "goal"):
        return {
            "type": "string",
            "minLength": 0 if k == "comment" else 1,
            "maxLength": 500 if k == "comment" else 300,
        }
    return {"type": "string", "pattern": "^[a-zA-Z0-9_-]{1,64}$"}


def spec():
    base = {
        "type": "object",
        "properties": {
            "id": field("id"),
            "rev": field("rev"),
            "version": field("version"),
            "status": {"type": "string"},
        },
        "required": ["id", "rev", "version", "status"],
    }
    obj = {"type": "object"}
    receipt = dict(
        obj,
        required=[
            "id",
            "event_id",
            "state",
            "attempts",
            "accepted_at",
            "delivered_at",
            "finished_at",
            "rejection_status",
            "overdue",
            "age_ms",
            "eligible_in_ms",
        ],
        properties=dict(
            id=field("id"),
            event_id=field("event_id"),
            state={"enum": ["accepted", "delivered", "completed", "rejected"]},
            attempts={"type": "integer", "minimum": 0},
            accepted_at={"type": "string", "format": "date-time"},
            delivered_at={"type": ["string", "null"]},
            finished_at={"type": ["string", "null"]},
            rejection_status={"type": ["integer", "null"]},
            overdue={"type": "boolean"},
            age_ms={"type": "integer", "minimum": 0},
            eligible_in_ms={"type": ["integer", "null"], "minimum": 0},
        ),
        additionalProperties=False,
    )
    responses = {
        "delivery": receipt,
        "board": dict(
            obj,
            required=["actor", "role", "team", "work", "grants"],
            properties={
                "actor": field("actor"),
                "role": {"type": "string"},
                "team": {"type": "string"},
                "grants": {"type": "array", "items": {"type": "string"}},
                "work": {"type": "array", "items": base},
            },
        ),
        "evidence": dict(
            obj,
            required=["digest", "kind", "body", "rev"],
            properties={
                "kind": field("kind"),
                "body": obj,
                "digest": {"type": "string"},
                "rev": field("rev"),
            },
        ),
        "getEvaluation": dict(obj, required=["id", "baseline", "candidate"]),
        "evaluate": dict(obj, required=["id", "baseline", "candidate"]),
        "knowledge": dict(
            obj,
            required=["matches"],
            additionalProperties=False,
            properties={
                "matches": {
                    "type": "array",
                    "maxItems": 1,
                    "items": dict(
                        obj,
                        required=["guide", "current", "result"],
                        additionalProperties=False,
                        properties={
                            "guide": dict(
                                obj,
                                required=[
                                    "team",
                                    "name",
                                    "version",
                                    "bundle",
                                    "manifest",
                                    "created",
                                    "expires",
                                    "publisher",
                                ],
                            ),
                            "current": dict(
                                obj,
                                required=[
                                    "id",
                                    "rev",
                                    "version",
                                    "evidence",
                                    "captured",
                                ],
                            ),
                            "result": dict(
                                obj,
                                required=[
                                    "advisory",
                                    "excess",
                                    "unit",
                                    "check",
                                    "evidence",
                                ],
                                properties={
                                    "advisory": {"const": True},
                                    "excess": {"type": "integer", "minimum": 1},
                                },
                            ),
                        },
                    ),
                }
            },
        ),
        "retire": dict(obj, required=["retired"]),
        "publish": dict(obj, required=["published"]),
        "propose": dict(obj, required=["version", "name"]),
        "getWork": dict(
            base,
            required=base["required"] + ["history", "artifacts", "probes", "notes"],
        ),
    }
    responses["createGoal"] = responses["controlGoal"] = dict(
        obj, required=["id", "goal_id", "version", "run", "state"]
    )
    digest = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
    notice = {
        "notice_id": digest,
        "work_id": field("id"),
        "goal_id": {"type": "string"},
        "run": {"type": "string"},
        "owner": field("id"),
        "opening": field("version"),
        "issued_at": {"type": "number"},
        "revision": field("rev"),
        "evidence_digest": digest,
        "decision": {"const": "review_mock_note"},
        "work_version": field("version"),
    }
    responses["listDecisions"] = dict(
        obj,
        required=["notices"],
        properties={
            "notices": dict(
                type="array",
                maxItems=8,
                items=dict(
                    obj,
                    required=list(notice),
                    properties=notice,
                    additionalProperties=False,
                ),
            )
        },
    )
    responses["getGoal"] = dict(
        obj,
        required=["goal"],
        properties={
            "goal": {
                "type": ["object", "null"],
                "required": [
                    "id",
                    "team",
                    "owner",
                    "goal_id",
                    "run",
                    "version",
                    "state",
                    "threshold",
                    "interval",
                    "limits",
                    "cursor",
                    "history",
                    "changes",
                    "findings",
                    "attention",
                    "decision_owner",
                ],
            }
        },
    )
    problem = dict(
        obj,
        required=["error", "code", "request_id"],
        properties={
            "code": {"type": "string", "enum": list(CODES.values())},
            "error": {"type": "string"},
            "request_id": {"type": "string"},
        },
    )
    paths = {}
    for method, path, action, grant, required, extra in ROUTES:
        params = [
            {"name": s[1:-1], "in": "path", "required": True, "schema": field(s[1:-1])}
            for s in path.split("/")
            if s.startswith("{")
        ]
        params.append(
            {
                "name": "X-Relay-Team",
                "in": "header",
                "required": False,
                "description": "Optional assertion. Must match authenticated membership.",
                "schema": field("team"),
            }
        )
        answer = responses.get(action, base)
        op = {
            "operationId": action,
            "summary": f"{action} (requires {grant})",
            "x-relay-grant": grant,
            "parameters": params,
            "responses": {
                "200": {
                    "description": "Team-scoped result",
                    "content": {"application/json": {"schema": answer}},
                },
                **{
                    str(k): {
                        "description": v,
                        "content": {
                            "application/json": {
                                "schema": {"$ref": "#/components/schemas/Error"}
                            }
                        },
                    }
                    for k, v in CODES.items()
                },
            },
        }
        if "event_id" in required.split() and not path.startswith("goals"):
            op["responses"]["429"]["headers"] = {
                "Retry-After": {
                    "description": "Temporary admission pressure only. Minimum wait in seconds before replay of this exact event.",
                    "schema": {"type": "integer", "enum": [1, 2, 4]},
                }
            }
            op["parameters"].append(
                {
                    "name": "Prefer",
                    "in": "header",
                    "required": False,
                    "schema": {"enum": ["respond-async"]},
                }
            )
            op["responses"]["202"] = {
                "description": "Durably accepted. Poll Location under the same principal.",
                "headers": {"Location": {"schema": {"type": "string"}}},
                "content": {"application/json": {"schema": receipt}},
            }
        if method == "POST":
            properties = {k: field(k) for k in (required + " " + extra).split()}
            schema = dict(obj, additionalProperties=False, properties=properties)
            if required:
                schema["required"] = required.split()
            op["parameters"].append(
                {
                    "in": "header",
                    "name": "X-Relay-Client",
                    "required": True,
                    "schema": {"type": "string", "enum": ["1"]},
                }
            )
            op["requestBody"] = {
                "required": True,
                "content": {"application/json": {"schema": schema}},
            }
            op["x-relay-idempotency"] = (
                "goal-event-id"
                if path.startswith("goals")
                else "team-event-id"
                if "event_id" in properties
                else "no-retry-guarantee"
            )
        paths["/api/v1/" + path] = {method.lower(): op}
    return {
        "openapi": "3.1.0",
        "info": {"title": "Relay investigation API", "version": "1.2.0"},
        "paths": paths,
        "security": [{"bearer": []}],
        "components": {
            "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
            "schemas": {"Error": problem},
        },
    }


if __name__ == "__main__":
    import json

    print(json.dumps(spec(), indent=2, sort_keys=True))
