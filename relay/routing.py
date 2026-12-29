# SPDX-License-Identifier: Apache-2.0
"""A trusted operator binds one allowed model to each (team, investigator)."""

import json
import os
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from .contracts import TEAMS, EVIDENCE, check, identifier, integer

AGENT = "incident-investigator"
TOOLS = tuple("mcp__relay__read_" + k for k in EVIDENCE)


def unique(pairs):
    result = {}
    for k, v in pairs:
        check(k not in result, "Duplicate JSON key.")
        result[k] = v
    return result


def strict(text):
    return json.loads(text, object_pairs_hook=unique, parse_constant=invalid)


def invalid(_):
    raise ValueError("Invalid constant")


@dataclass(frozen=True)
class Binding:
    team: str
    agent: str
    provider: str
    model: str
    region: str
    port: int
    timeout: int
    retries: int
    digest: str


def bindings():
    try:
        path = Path(os.environ["RELAY_ROUTE_FILE"])
        check(
            path.is_absolute()
            and not path.is_symlink()
            and path.is_file()
            and path.stat().st_size <= 4096
            and not path.stat().st_mode & 0o022,
            "Invalid route file.",
        )
        data = path.read_bytes()
        digest = sha256(data).hexdigest()
        check(digest == os.environ["RELAY_ROUTE_SHA256"], "Model policy changed.")
        routes = strict(data)
        check(
            type(routes) is list and 1 <= len(routes) <= len(TEAMS),
            "Expected explicit routes.",
        )
        result = {}
        aws = False
        for row in routes:
            name = row["provider"]
            team = row["team"]
            check(
                name in ("openai", "bedrock", "compatible")
                and team in TEAMS
                and team not in result
                and row["agent"] == AGENT,
                "Invalid provider scope.",
            )
            extra = {"bedrock": {"region"}, "compatible": {"port"}, "openai": set()}[
                name
            ]
            check(
                set(row)
                == {"team", "agent", "provider", "model", "timeout", "retries"} | extra,
                "Unknown route setting.",
            )
            model = row["model"]
            check(
                re.fullmatch(
                    r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}"
                    if name != "compatible"
                    else r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}",
                    model,
                )
                and ".." not in model,
                "Invalid model.",
            )
            region = row.get("region", "")
            port = row.get("port", 0)
            if name == "bedrock":
                check(
                    not aws
                    and region
                    in {
                        "us-east-1",
                        "us-east-2",
                        "us-west-2",
                        "eu-west-1",
                        "eu-central-1",
                        "ap-southeast-1",
                        "ap-northeast-1",
                    }
                    and not model.startswith("arn:"),
                    "Use one IAM boundary, a reviewed region and a model ID.",
                )
                aws = True
            if name == "compatible":
                check(
                    type(port) is int and port in (8000, 11434, 30000),
                    "Unsupported loopback listener.",
                )
            else:
                check(
                    os.getenv("RELAY_CLOUD_APPROVAL") == digest,
                    "Cloud inference not approved.",
                )
            result[team] = Binding(
                team,
                AGENT,
                name,
                model,
                region,
                port,
                integer(row["timeout"], 2, 10),
                integer(row["retries"], 0, 1),
                digest,
            )
        return result
    except Exception:
        raise ValueError("Missing or invalid operator model policy.") from None


def select(team, agent):
    row = bindings().get(team)
    check(row and agent == row.agent, "No model authorized for this scope.", 403)
    return row


def approved_calls(items, work_id):
    check(type(items) is list and len(items) == 3, "Three tool requests required.")
    seen = {}
    for item in items:
        check(
            set(item) == {"name", "id", "arguments"}
            and item["name"] in TOOLS
            and item["name"] not in seen,
            "Invalid model tool.",
        )
        identifier(item["id"])
        check(strict(item["arguments"]) == {"work_id": work_id}, "Tool outside scope.")
        seen[item["name"]] = item
    check(len({c["id"] for c in items}) == 3, "Duplicate call ID.")
    return [
        {"name": k, "id": seen[k]["id"], "input": {"work_id": work_id}} for k in TOOLS
    ]
