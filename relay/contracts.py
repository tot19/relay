# SPDX-License-Identifier: Apache-2.0
"""Input validation and the small, explicit authorization boundary."""

import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEAMS = {"atlas": "Atlas", "harbor": "Harbor"}
GRANTS = {
    "viewer": {"read"},
    "operator": {"read", "start", "review", "eval", "propose"},
    "lead": {"read", "start", "review", "eval", "propose", "write", "publish"},
}
ACTIONS = {"propose", "hold", "escalate", "abstain"}
EVIDENCE = ("ticket", "metric", "change")


class Problem(Exception):
    def __init__(self, message, status=400):
        self.status = status
        super().__init__(message)


def check(condition, message, status=400):
    if not condition:
        raise Problem(message, status)


def identifier(value):
    check(
        isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value),
        "Use an ID of 1–64 letters, digits, hyphens or underscores.",
    )
    return value


def integer(value, lo=1, hi=1_000_000):
    check(type(value) is int and lo <= value <= hi, f"Expected an integer in [{lo}, {hi}].")
    return value


def line(value, length=300):
    check(isinstance(value, str) and 0 < len(value.strip()) <= length, f"Enter 1–{length} characters.")
    return value.strip()


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def load_cases():
    path = Path(os.environ.get("RELAY_CASES", ROOT / "fixtures" / "cases.json"))
    cases = {}
    for c in json.loads(path.read_text(encoding="utf-8")):
        key = identifier(c["key"])
        check(key not in cases, "Duplicate fixture ID.")
        for field in ("title", "service", "region", "category", "metric"):
            line(c[field], 100)
        check(isinstance(c["unit"], str) and len(c["unit"]) <= 12, "Bad unit.")
        integer(c["severity"], 1, 4)
        integer(c["manual_min"], 1, 1440)
        integer(c["threshold"])
        check(isinstance(c["series"], list) and len(c["series"]) <= 120, "Invalid series.")
        for point in c["series"]:
            integer(point, 0, 100_000_000)
        for age in ("metric_age", "change_age"):
            if c[age] is not None:
                integer(c[age], 0)
        if c["change"] is not None:
            line(c["change"])
        check(type(c["correlated"]) is bool and c["expected"] in ACTIONS, "Invalid rubric.")
        check(c["required"] and set(c["required"]) <= set(EVIDENCE), "Unknown evidence source.")
        cases[key] = c
    check(0 < len(cases) <= 100, "Provide 1–100 fixtures.")
    return cases


@dataclass(frozen=True)
class Principal:
    team: str
    actor: str = "local"
    role: str = "lead"

    @property
    def grants(self):
        check(self.team in TEAMS and self.role in GRANTS, "Unknown scope.", 403)
        denied = {"write", "publish"} if self.team == "harbor" else set()
        return GRANTS[self.role] - denied

    def require(self, action):
        check(action in self.grants, "Permission denied for this team or role.", 403)


def identity(team, token=""):
    path = os.getenv("RELAY_ACCESS_FILE")
    if path is None:
        p = Principal(team or "atlas")
    else:
        check(isinstance(token, str) and 0 < len(token) <= 512, "Access token required.", 401)
        digest = hashlib.sha256(token.encode()).hexdigest()
        try:
            file = Path(path)
            check(
                file.is_file() and not file.is_symlink() and not file.stat().st_mode & 0o077,
                "An owner-only access file is required.",
                503,
            )
            records = json.loads(file.read_text(encoding="utf-8"))
            check(
                isinstance(records, list)
                and all(
                    isinstance(r, dict)
                    and r.get("team") in TEAMS
                    and r.get("role") in GRANTS
                    and re.fullmatch("[a-f0-9]{64}", r.get("sha256", ""))
                    and identifier(r["actor"])
                    for r in records
                )
                and len({r["sha256"] for r in records})
                == len({r["actor"] for r in records})
                == len(records),
                "Invalid or duplicate access record.",
                503,
            )
        except (OSError, ValueError, TypeError, KeyError):
            raise Problem("Invalid access configuration.", 503) from None
        entry = next((row for row in records if hmac.compare_digest(digest, row["sha256"])), None)
        check(entry, "Unknown access token.", 401)
        p = Principal(entry["team"], identifier(entry["actor"]), entry["role"])
        check(not team or team == p.team, "Access token cannot select this team.", 403)
    p.require("read")
    return p
