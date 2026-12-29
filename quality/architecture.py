# SPDX-License-Identifier: Apache-2.0
"""Static boundary checks for Relay's deployable Python. This is a review gate, not isolation."""

import ast
from collections import Counter
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import tokenize

ROOT = Path(__file__).resolve().parents[1]
FLOW = {
    "shared/goal_flow.py",
    "shared/lineage.py",
    "shared/investigation.py",
    "shared/probe_flow.py",
    "shared/scope.py",
}
IMPORTS = {
    "asyncio",
    "datetime.timedelta",
    "temporalio.workflow",
    "temporalio.common.RetryPolicy",
    "temporalio.exceptions.ActivityError",
    ".scope.WorkRef",
    "dataclasses.dataclass",
    "typing.Literal",
}
PURE = set(
    """ValueError any attempt.startswith dataclass isinstance len row.get self.work.startswith
RetryPolicy WorkRef activity asyncio.Lock cmd.get dict error result.get self.inspect self.persist self.transition
timedelta w.get w.update workflow.all_handlers_finished workflow.execute_activity workflow.execute_local_activity workflow.info workflow.now
workflow.now().timestamp workflow.wait_condition workflow_id""".split()
) | {"(self.work or {}).get", "WorkRef('atlas', work).diagnostic"}
DB = set(
    "execute fetch fetchval fetchrow executemany executescript copy_records_to_table raw_connection cursor prepare".split()
)
NETWORK = set(
    "http httpx aiohttp urllib requests socket urllib3 smtplib ftp ftplib grpc uvicorn websockets ssl websocket telnetlib".split()
)
PROC = set("subprocess multiprocessing pty ctypes".split())
CONNECTION = set(
    "connect request urlopen urlretrieve listen bind sendto serve_forever getaddrinfo create_connection open_connection create_server start_server create_datagram_endpoint".split()
)
DISPATCH = {
    "execute_update": "event",
    "execute_update_with_start_workflow": "event",
    "WithStartWorkflowOperation": "workflow_id",
    "start_workflow": "wid",
}
GUARDS = {
    "shared/inference.py": {
        "environment",
        "permitted",
        "exchange",
        "investigate",
        "run_investigator",
    },
    "relay/routing.py": {"bindings", "select", "approved_calls", "unique", "strict"},
    "relay/model_wire.py": {
        "openai_request",
        "openai_call",
        "bedrock_request",
        "bedrock_call",
        "main",
        "sse",
    },
    "relay/streams.py": {"chat", "converse", "usage", "validated", "aggregate"},
    "relay/dsh_bridge.py": {"Scenario.next_block", "Scenario.verify", "run"},
    "relay/session.py": {"execute"},
    "relay/providers.py": {"dsh"},
    "multi.py": {"run_worker", "main"},
    "shared/barrier.py": {"guard", "ready", "paired", "target_db"},
    "shared/ready.py": {"healthy"},
    "shared/lineage.py": {"Lineage.run", "Lineage.checkpoint"},
    "shared/deployment.py": {"bootstrap", "lineage", "attested", "stamp"},
    "shared/receipts.py": {"bound", "existing", "deliver", "mirror"},
    "shared/checkpoint.py": {
        "read",
        "publish",
        "pause",
        "frozen",
        "rows",
        "current",
        "state_digest",
        "replay",
        "reconcile",
        "examine",
        "decision",
        "release",
        "operate",
    },
    "relay/pacing.py": {
        "Pressure.__init__",
        "fraction",
        "delay",
        "next_retry",
        "timing",
    },
    "tools/client.py": {"main", "exchange", "main.send"},
    "shared/api.py": {
        "failure",
        "Operations.call",
        "application.handle",
        "application.lifespan",
        "identity",
    },
    "shared/public_mcp.py": {"Endpoint.__init__.call", "Endpoint.__call__"},
    "shared/authority.py": {
        "scoped",
        "Admission.__init__",
        "Admission.slot",
        "Admission.turn",
    },
    "shared/commands.py": {"submit", "normalize", "transmit"},
    "shared/delivery.py": {
        "Ticket.load",
        "RetryGate.__init__",
        "RetryGate.suspect",
        "RetryGate.allowed",
        "summary",
        "lookup",
        "claim",
        "settle",
        "result",
        "follow",
        "uncertain",
        "pump",
        "reconcilers",
    },
    "shared/views.py": {"query", "draft_guide", "manage_guide", "board", "show"},
    "shared/goal_flow.py": {"Monitor.run", "Monitor.changed", "Monitor.register"},
    "shared/goals.py": {
        "goal_request",
        "register_remote",
        "notify_goal",
        "GoalActivities.goal_tick",
        "GoalActivities.register_goal",
    },
    "shared/goal_rules.py": {
        "running",
        "affordable",
        "fresh_claim",
        "evaluate",
        "observe",
        "reference",
    },
    "shared/decision_rules.py": {
        "queue_item",
        "decide",
        "transition",
        "audit",
        "invalidate",
        "issue_id",
    },
    "shared/decision_store.py": {
        "decision",
        "evidence_state",
        "dispatch_notice",
        "inbox",
    },
    "shared/goal_store.py": {
        "validate_assignment",
        "read_goal",
        "save_goal",
        "active_role",
        "source",
        "remember",
        "replay_command",
        "register",
        "halt",
        "control",
        "live",
        "finish",
        "reserve",
        "checked_input",
        "publish_finding",
        "present",
    },
    "shared/experience.py": {
        "eligible",
        "remember",
        "recall",
        "capture_review",
        "review_stamp",
        "lock_asset",
        "Fact.validate",
        "Fact.digest",
    },
    "shared/knowledge.py": {
        "active",
        "verified",
        "latest",
        "checked",
        "catalog",
        "reuse",
    },
    "shared/provenance.py": {
        "Exact.locate",
        "exact_hit",
        "admissible",
        "seal",
        "endorsement",
        "margin",
        "bundle",
    },
    "shared/activities.py": {
        "Activities.commit_note",
        "Activities.project",
        "Activities.admitted",
        "Activities.inspect_work",
    },
    "shared/investigation.py": {
        "activity",
        "Investigation.command",
        "Investigation.transition",
        "Investigation.inspect",
    },
    "shared/probe_store.py": {"admit", "cancel", "dispatch", "authority"},
    "shared/scope.py": {
        "WorkRef.watch_id",
        "WorkRef.workflow_id",
        "WorkRef.diagnostic",
        "WorkRef.__post_init__",
    },
    "shared/config.py": {
        "profile",
        "authenticate",
        "connect_temporal",
        "connect_db",
        "authorized",
        "oidc_subject",
    },
    "relay/contracts.py": {"Principal.require"},
    "shared/contract.py": {"resolve"},
}
SUPPRESS = re.compile(
    r"(?i)#\s*(?:(?:\w+\s*:\s*)?(?:noqa|ignore|nosec|disable|off|skip)\b|type\s*:\s*ignore|pragma\s*:|relay[- ]|(?:ruff|pylint|pyright|mypy|coverage|bandit)\s*:)"
)
SQL = re.compile(
    r"(?is)^\s*(select\s+.+\s+from\b|update\s+\w+\s+set\b|insert\s+into\b|delete\s+from\b|alter\s+table\b|drop\s+table\b|create\s+table\b)"
)


def digest(node):
    return sha256(ast.dump(node, include_attributes=False).encode()).hexdigest()


class Inspect(ast.NodeVisitor):
    def __init__(self, path):
        self.path, self.flow = path, path in FLOW
        self.stack, self.problems, self.sites, self.found, self.aliases = (
            [],
            [],
            [],
            set(),
            {},
        )

    @property
    def symbol(self):
        return ".".join(self.stack) or "@"

    def reject(self, n, why):
        self.problems.append(f"{self.path}:{getattr(n, 'lineno', 0)} {why}")

    def record(self, n, rule):
        self.sites.append(f"{rule} {self.path} {self.symbol} {digest(n)}")

    def visit_ClassDef(self, n):
        self.stack.append(n.name)
        self.generic_visit(n)
        self.stack.pop()

    def visit_FunctionDef(self, n):
        self.stack.append(n.name)
        if self.symbol in GUARDS.get(self.path, set()):
            self.found.add(self.symbol)
            self.record(n, "authority")
        if self.path == "shared/api.py" and self.symbol == "Operations.call":
            lead = [ast.unparse(x) for x in n.body[:2]]
            if (
                lead
                != [
                    "_, grant = resolve(method, route, body, legacy=not versioned)",
                    "p.require(grant)",
                ]
                or len(n.args.args) < 2
                or ast.unparse(n.args.args[1]) != "p: Principal"
            ):
                self.reject(n, "typed principal and unconditional grant required")
        self.generic_visit(n)
        self.stack.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Import(self, n):
        for item in n.names:
            name = (
                "." * n.level + (n.module or "") + "."
                if isinstance(n, ast.ImportFrom)
                else ""
            ) + item.name
            self.aliases[item.asname or item.name.split(".")[0]] = (
                name
                if item.asname
                else name.split(".")[0]
                if isinstance(n, ast.Import)
                else name
            )
            mod = name.split(".")[0]
            if mod in {"boto3", "botocore", "openai"} or "model_wire" in name.split(
                "."
            ):
                if (
                    self.path != "relay/model_wire.py"
                    or self.symbol != "bedrock_call"
                    or mod != "botocore"
                    or item.asname
                ):
                    self.reject(n, "unscoped vendor import")
                self.record(n, "provider")
            if (
                self.path in {"relay/routing.py", "relay/streams.py"}
                and mod in NETWORK | PROC
            ):
                self.reject(n, "transport in policy or reducer")
            if "inference" in name.split(".") and (
                self.path != "shared/activities.py"
                or self.symbol != "Activities.inspect_work"
                or name != ".inference.run_investigator"
                or item.asname
            ):
                self.reject(n, "unscoped provider entry")
            if self.path == "shared/decision_rules.py" and (
                item.asname
                or name not in {"dataclasses.dataclass", "relay.contracts.fingerprint"}
            ):
                self.reject(n, "impure decision import")
            if (
                "decision_store" in name.split(".")
                or "decision_rules" in name.split(".")
            ) and (
                item.asname
                or self.path
                not in {
                    "shared/api.py",
                    "shared/goals.py",
                    "shared/goal_store.py",
                    "shared/decision_store.py",
                }
            ):
                self.reject(n, "unscoped decision import")
            if "experience" in name.split("."):
                if (self.path, name) not in {
                    ("shared/activities.py", ".experience.capture_review"),
                    ("shared/knowledge.py", ".experience.review_stamp"),
                } or item.asname:
                    self.reject(n, "unscoped experience import")
                self.record(n, "experience")
            if self.path == "shared/experience.py" and (
                item.asname
                or name
                not in {
                    "time",
                    "dataclasses.dataclass",
                    "relay.contracts.fingerprint",
                    "relay.contracts.check",
                    "relay.contracts.integer",
                    "relay.contracts.identifier",
                    "relay.contracts.Principal",
                }
            ):
                self.reject(n, "unsafe experience import")
            surface = self.path in {"shared/knowledge.py", "shared/provenance.py"}
            if surface and (
                item.asname
                or name
                not in {
                    "dataclasses.dataclass",
                    "typing.Protocol",
                    "time",
                    "relay.contracts.fingerprint",
                    "relay.contracts.Principal",
                    "relay.policy.assess",
                    "relay.policy.fixed_note",
                    "relay.evidence.snapshot",
                    ".experience.review_stamp",
                    ".activities.manifest",
                    ".scope.WorkRef",
                    ".provenance.Exact",
                    ".provenance.Locator",
                    ".provenance.Hit",
                    ".provenance.NAME",
                    ".provenance.TITLE",
                    ".provenance.exact_hit",
                    ".provenance.admissible",
                    ".provenance.bundle",
                    ".provenance.margin",
                    ".provenance.RETENTION",
                }
            ):
                self.reject(n, "unsafe knowledge import")
            if "knowledge" in name.split(".") or "provenance" in name.split("."):
                if (
                    self.path not in {"shared/knowledge.py", "shared/views.py"}
                    and not (
                        self.path == "shared/goal_rules.py"
                        and name == ".provenance.margin"
                    )
                ) or item.asname:
                    self.reject(n, "unscoped knowledge import")
                self.record(n, "knowledge")
            if item.name == "*" or (self.flow and (name not in IMPORTS or item.asname)):
                self.reject(n, "unreviewable or nondeterministic import")
            if mod in NETWORK | PROC | {
                "sqlite3",
                "asyncpg",
                "psycopg",
                "sqlalchemy",
                "importlib",
                "builtins",
                "mcp",
                "temporalio",
            }:
                self.record(n, "adapter")
            if name.endswith(
                (
                    ".transmit",
                    ".claim",
                    ".settle",
                    ".lookup",
                    ".reconcilers",
                    ".follow",
                    ".uncertain",
                    ".Ticket",
                    ".submit",
                    ".query",
                    ".normalize",
                    ".commit_note",
                    ".authenticate",
                    ".Operations",
                    ".Principal",
                    ".scoped",
                )
            ):
                self.record(n, "capability")

    visit_ImportFrom = visit_Import

    def visit_Constant(self, n):
        if isinstance(n.value, str):
            if "memory_events" in n.value.lower():
                if (self.path, self.symbol) not in {
                    ("shared/checkpoint.py", "@"),
                    ("shared/checkpoint.py", "current"),
                    ("shared/experience.py", "remember"),
                    ("shared/experience.py", "recall"),
                    ("shared/experience.py", "capture_review"),
                    ("shared/knowledge.py", "verified"),
                }:
                    self.reject(n, "unscoped experience SQL")
                self.record(n, "experience")
            if "goal_watch" in n.value.lower():
                if (self.path, self.symbol) not in {
                    ("shared/checkpoint.py", "@"),
                    ("shared/checkpoint.py", "current"),
                    ("shared/checkpoint.py", "release"),
                    ("shared/activities.py", "Activities.project"),
                    ("shared/decision_store.py", "inbox"),
                    ("shared/goal_store.py", "read_goal"),
                    ("shared/goal_store.py", "save_goal"),
                    ("shared/goal_store.py", "register"),
                }:
                    self.reject(n, "unscoped goal storage")
                self.record(n, "watch")
            if "skill_catalog" in n.value.lower() and self.path.startswith("shared/"):
                if (self.path, self.symbol) not in {
                    ("shared/checkpoint.py", "@"),
                    ("shared/checkpoint.py", "current"),
                    ("shared/deployment.py", "bootstrap"),
                    ("shared/knowledge.py", "latest"),
                    ("shared/knowledge.py", "reuse"),
                    ("shared/views.py", "draft_guide"),
                    ("shared/views.py", "manage_guide"),
                }:
                    self.reject(n, "unscoped knowledge SQL")
                self.record(n, "knowledge")
            if SQL.search(n.value):
                self.record(n, "statement")
            if (
                n.value.startswith(("relay/", "/probe/"))
                and self.path != "shared/scope.py"
            ):
                self.reject(n, "construct workflow IDs only via WorkRef")
            if n.value == "RUN-" and self.path not in {
                "shared/scope.py",
                "shared/commands.py",
            }:
                self.reject(n, "derive work keys only in normalize")

    def visit_Attribute(self, n):
        if n.attr in DB | CONNECTION | set(DISPATCH) | {
            "system",
            "popen",
            "submit",
            "commit_note",
        }:
            if not (isinstance(self.parent, ast.Call) and self.parent.func is n):
                self.record(n, "indirect")
        self.generic_visit(n)

    def visit(self, n):
        parent = getattr(self, "current", None)
        self.parent, self.current = parent, n
        super().visit(n)
        self.current = parent

    def visit_Call(self, n):
        name = ast.unparse(n.func)
        root, _, tail = name.partition(".")
        resolved = self.aliases.get(root, root) + ("." + tail if tail else "")
        mod = resolved.split(".")[0]
        leaf = resolved.split(".")[-1]
        operations = {
            "capture_review": {("shared/activities.py", "Activities.project")},
            "review_stamp": {
                ("shared/knowledge.py", "verified"),
                ("shared/experience.py", "capture_review"),
            },
            "remember": {
                ("shared/goal_store.py", "control"),
                ("shared/goal_store.py", "register"),
            },
            "recall": set(),
        }
        if leaf in operations:
            if (self.path, self.symbol) not in operations[leaf]:
                self.reject(n, "unscoped experience call")
            self.record(n, "experience")
        vendor = {
            "run_investigator": ("shared/activities.py", "Activities.inspect_work"),
            "investigate": ("shared/inference.py", "run_investigator"),
            "converse_stream": ("relay/model_wire.py", "bedrock_call"),
            "create_client": ("relay/model_wire.py", "bedrock_call"),
        }
        if leaf in vendor:
            if (self.path, self.symbol) != vendor[leaf]:
                self.reject(n, "unscoped provider dispatch")
            self.record(n, "provider")
        if self.path in ("shared/inference.py", "relay/model_wire.py") and leaf in {
            "commit_note",
            "submit",
            "dispatch",
            "record_note",
            "approve",
        }:
            self.reject(n, "provider effect forbidden")
        if self.path.startswith("shared/"):
            readers = {
                "reuse": {("shared/views.py", "query"), ("shared/views.py", "show")},
                "catalog": {("shared/views.py", "board")},
                "checked": {
                    ("shared/knowledge.py", "catalog"),
                    ("shared/knowledge.py", "reuse"),
                    ("shared/views.py", "draft_guide"),
                    ("shared/views.py", "manage_guide"),
                },
                "verified": {
                    ("shared/knowledge.py", "checked"),
                    ("shared/knowledge.py", "reuse"),
                    ("shared/views.py", "draft_guide"),
                },
                "draft_guide": {("shared/views.py", "query")},
                "manage_guide": {("shared/views.py", "query")},
                "locate": {("shared/knowledge.py", "reuse")},
                "margin": {
                    ("shared/knowledge.py", "reuse"),
                    ("shared/goal_rules.py", "evaluate"),
                },
            }
            if leaf in readers:
                if (self.path, self.symbol) not in readers[leaf]:
                    self.reject(n, "unscoped knowledge entry")
                self.record(n, "knowledge")
            if self.path in {"shared/knowledge.py", "shared/provenance.py"}:
                if leaf in {
                    "execute",
                    "executemany",
                    "commit_note",
                    "record_note",
                    "deliver",
                    "submit",
                    "advise",
                    "open",
                    "read_text",
                    "write_text",
                }:
                    self.reject(n, "knowledge must be read only")
                if leaf in DB and (
                    not n.args
                    or not ast.unparse(n.args[0]).strip("'\"").startswith("SELECT ")
                ):
                    self.reject(n, "knowledge requires reviewed SELECT")
        if self.path == "shared/decision_rules.py" and name not in {
            "dataclass",
            "fingerprint",
            "issue_id",
            "transition",
            "item.update",
            "item.items",
            "g.get",
            "work.get",
            "(work.get('result') or {}).get",
            "dict",
        }:
            self.reject(n, "impure decision call")
        if (
            self.path == "shared/decision_store.py"
            and leaf in DB
            and (
                not n.args
                or not isinstance(n.args[0], ast.Constant)
                or not str(n.args[0].value).startswith("SELECT ")
            )
        ):
            self.reject(n, "decision requires reviewed SELECT")
        if self.path.startswith(("shared/goal", "shared/decision")):
            if leaf in {
                "submit",
                "deliver",
                "commit_note",
                "mirror",
                "record_note",
                "approval",
                "approve",
                "admit",
                "dispatch",
                "advise",
                "execute_workflow",
                "start_workflow",
                "propose",
                "reuse",
                "apply",
                "send_signal_with_start",
            }:
                self.reject(n, "no effect or implicit memory in goal")
            if self.path == "shared/goal_flow.py" and leaf == "execute_activity":
                permitted = {
                    "Monitor.register": "'register_goal'",
                    "Monitor.run": "'goal_tick'",
                }
                if not n.args or ast.unparse(n.args[0]) != permitted.get(self.symbol):
                    self.reject(n, "goal activity not reviewed")
            if (
                self.path == "shared/goals.py"
                and leaf == "get_workflow_handle"
                and (
                    self.symbol != "notify_goal"
                    or not n.args
                    or ast.unparse(n.args[0]) != "ref.watch_id"
                )
            ):
                self.reject(n, "watch requires WorkRef")
        watch_sites = {
            "dispatch_notice": ("shared/goals.py", "GoalActivities.goal_tick"),
            "inbox": ("shared/api.py", "Operations.call"),
            "queue_item": ("shared/goal_store.py", "publish_finding"),
            "evidence_state": ("shared/decision_store.py", "decision"),
            "publish_finding": ("shared/goals.py", "GoalActivities.goal_tick"),
            "register_remote": ("shared/goals.py", "goal_request"),
            "goal_request": ("shared/api.py", "Operations.call"),
            "reserve": ("shared/goals.py", "GoalActivities.goal_tick"),
            "checked_input": ("shared/goals.py", "GoalActivities.goal_tick"),
        }
        if leaf in watch_sites:
            where = (self.path, self.symbol)
            if where != watch_sites[leaf] and not (
                leaf == "checked_input"
                and where == ("shared/goals.py", "GoalActivities.goal_tick.authorize")
            ):
                self.reject(n, "unscoped goal entry")
            self.record(n, "watch")
        if (
            self.flow
            and name not in PURE
            and not (
                self.path == "shared/goal_flow.py"
                and self.symbol == "Monitor.run"
                and name in {"max", "(due - workflow.now()).total_seconds"}
            )
        ):
            self.reject(n, "unapproved workflow operation " + name)
        if leaf in {
            "eval",
            "exec",
            "__import__",
            "import_module",
            "system",
            "popen",
        } or any(
            k.arg == "shell"
            and not (isinstance(k.value, ast.Constant) and k.value.value is False)
            for k in n.keywords
        ):
            self.reject(n, "unsafe dynamic execution")
        if leaf in {"getattr", "setattr", "globals", "locals", "vars", "compile"}:
            self.record(n, "dynamic")
        if leaf in DB or mod in {"asyncpg", "sqlite3", "psycopg", "sqlalchemy"}:
            self.record(n, "sql")
        if mod in NETWORK or leaf in CONNECTION:
            self.record(n, "network")
        if mod in PROC or leaf.startswith(
            ("create_subprocess", "spawn", "execv", "execl", "fork", "posix_spawn")
        ):
            self.record(n, "process")
        if leaf in {"turn", "slot", "allowed", "suspect"} and self.path.startswith(
            "shared/"
        ):
            expected = {
                "turn": ("shared/commands.py", "submit"),
                "slot": ("shared/api.py", "Operations.call"),
                "allowed": ("shared/delivery.py", "pump"),
                "suspect": ("shared/delivery.py", "pump"),
            }
            if (self.path, self.symbol) != expected[leaf]:
                self.reject(n, "unscoped pacing capability")
            self.record(n, "pacing")
        if leaf in {
            "transmit",
            "claim",
            "settle",
            "follow",
            "uncertain",
            "lookup",
            "reconcilers",
        }:
            sites = {
                "transmit": {
                    ("shared/commands.py", "submit"),
                    ("shared/delivery.py", "pump"),
                },
                "claim": {("shared/delivery.py", "pump")},
                "settle": {
                    ("shared/commands.py", "transmit"),
                    ("shared/delivery.py", "uncertain"),
                },
                "follow": {("shared/commands.py", "submit")},
                "uncertain": {("shared/commands.py", "transmit")},
                "lookup": {("shared/views.py", "query")},
                "reconcilers": {("shared/api.py", "application.lifespan")},
            }
            # The standalone SQLite demo has one unrelated instance method of the same name.
            local_claim = (self.path, self.symbol, name) == (
                "relay/workflow.py",
                "Workflow.triage",
                "self.claim",
            )
            if not local_claim and (self.path, self.symbol) not in sites[leaf]:
                self.reject(n, "unscoped outbox access")
            self.record(n, "delivery")
        protected = {
            "stamp": {
                ("shared/deployment.py", "bootstrap"),
                ("shared/checkpoint.py", "operate"),
            },
            "release": {("shared/checkpoint.py", "operate")},
            "operate": {("multi.py", "main")},
            "bootstrap": {("multi.py", "main")},
            "paired": {
                ("shared/receipts.py", "deliver"),
                ("shared/receipts.py", "existing"),
            },
            "deliver": {("shared/activities.py", "Activities.commit_note")},
            "mirror": {("shared/activities.py", "Activities.commit_note")},
            "target_db": {
                ("shared/deployment.py", "bootstrap"),
                ("shared/deployment.py", "attested"),
                ("shared/barrier.py", "paired"),
                ("shared/checkpoint.py", "operate"),
                ("shared/checkpoint.py", "pause"),
            },
        }
        if leaf in protected and (
            self.path.startswith("shared/") or self.path == "multi.py"
        ):
            if (self.path, self.symbol) not in protected[leaf]:
                self.reject(n, "unscoped recovery capability")
            self.record(n, "restore")
        if leaf == "signal" and (self.path, self.symbol) not in {
            ("shared/deployment.py", "stamp"),
            ("shared/goals.py", "notify_goal"),
        }:
            self.reject(n, "unscoped deployment marker")
        if leaf in DISPATCH:
            site = (
                ("shared/deployment.py", "stamp")
                if leaf == "start_workflow" and self.path == "shared/deployment.py"
                else ("shared/probe_store.py", "dispatch")
                if leaf == "start_workflow"
                else ("shared/goals.py", "register_remote")
                if self.path == "shared/goals.py"
                and leaf
                in {"WithStartWorkflowOperation", "execute_update_with_start_workflow"}
                else ("shared/commands.py", "transmit")
            )
            if (self.path, self.symbol) != site or not any(
                k.arg == "id" and ast.unparse(k.value) == DISPATCH[leaf]
                for k in n.keywords
            ):
                self.reject(n, "Temporal admission and scoped ID required")
        if leaf == "execute_local_activity" and (self.path, self.symbol) != (
            "shared/investigation.py",
            "activity",
        ):
            self.reject(n, "unreviewed local activity")
        if leaf in {
            "execute_local_activity",
            "signal",
            "start_update",
            "execute_workflow",
            "start_workflow",
            "get_workflow_handle",
            "cancel",
            "execute_activity",
            "execute_update",
            "execute_update_with_start_workflow",
            "WithStartWorkflowOperation",
        }:
            self.record(n, "temporal")
        if leaf in {
            "submit",
            "normalize",
            "commit_note",
            "query",
        } and self.path.startswith("shared/"):
            site = (
                ("shared/activities.py", "Activities.record_note")
                if leaf == "commit_note"
                else ("shared/api.py", "Operations.call")
            )
            if (self.path, self.symbol) != site:
                self.reject(n, "bypassed central dispatch")
        if leaf in {
            "submit",
            "call",
            "query",
            "identity",
            "authenticate",
            "normalize",
            "authorized",
            "scoped",
            "commit_note",
            "Principal",
            "require",
            "WorkRef",
            "admit",
            "authority",
            "dispatch",
            "resolve",
            "Route",
            "tool",
        }:
            self.record(n, "capability")
        self.generic_visit(n)


def inspect(path, source):
    v = Inspect(path)
    try:
        tree = ast.parse(source, filename=path)
        compile(tree, path, "exec", dont_inherit=True)
        for t in tokenize.generate_tokens(StringIO(source).readline):
            if t.type == tokenize.COMMENT and SUPPRESS.search(t.string):
                v.problems.append(f"{path}:{t.start[0]} inline suppression")
        v.visit(tree)
        for symbol in sorted(GUARDS.get(path, set()) - v.found):
            v.problems.append(f"{path} missing boundary {symbol}")
    except (SyntaxError, ValueError, tokenize.TokenError, RecursionError) as exc:
        v.problems.append(f"{path} parse failure {exc}")
    return v.sites, v.problems


def runtime():
    for folder in ("shared", "relay"):
        for p in sorted((ROOT / folder).rglob("*")):
            if p.is_symlink():
                raise ValueError("symlink in runtime tree")
    files = (
        set(ROOT.glob("*.py"))
        | set((ROOT / "shared").rglob("*.py"))
        | set((ROOT / "relay").rglob("*.py"))
    )
    files.update(
        ROOT / f
        for f in [
            "tools/client.py",
            "tools/team_access.py",
            "tools/fixture_model.py",
            "tools/try_shared.py",
            "deploy/create_config.py",
        ]
    )
    if any(f.is_symlink() or f.resolve() != f for f in files):
        raise ValueError("linked source")
    return {
        str(f.relative_to(ROOT)): f.read_text(encoding="utf-8") for f in sorted(files)
    }


def scan(sources):
    sites, errors = [], []
    for name, src in sources.items():
        found, bad = inspect(name, src)
        sites.extend(found)
        errors.extend(bad)
    return sites, errors


def compare(sites, reviewed):
    live, allowed = Counter(sites), Counter(reviewed)
    return sorted((live - allowed).elements()), sorted((allowed - live).elements())


def main():
    from guard import verify

    verify()
    sources = runtime()
    sites, errors = scan(sources)
    reviewed = (ROOT / "quality/golden.txt").read_text().splitlines()
    added, unused = compare(sites, reviewed)
    if errors or added:
        raise SystemExit("\n".join(errors + ["Unreviewed " + a for a in added]))
    print(
        "RESULT "
        + json.dumps(
            dict(
                modules=len(sources),
                sites=len(sites),
                retired=unused,
                rules=Counter(s.split()[0] for s in sites),
            )
        )
    )


if __name__ == "__main__":
    main()
