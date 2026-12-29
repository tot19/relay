# SPDX-License-Identifier: Apache-2.0
"""Value types shared by deterministic workflows and service adapters. No I/O."""

from dataclasses import dataclass
from typing import Literal

Team = Literal["atlas", "harbor"]


@dataclass(frozen=True, slots=True)
class WorkRef:
    team: Team
    work: str

    def __post_init__(self):
        if (
            self.team not in ("atlas", "harbor")
            or not isinstance(self.work, str)
            or len(self.work) != 24
            or not self.work.startswith("RUN-")
            or any(c not in "0123456789ABCDEF" for c in self.work[4:])
        ):
            raise ValueError("Invalid work scope")

    @property
    def workflow_id(self) -> str:
        return f"relay/{self.team}/{self.work}"

    @property
    def watch_id(self) -> str:
        return f"{self.workflow_id}/watch"

    def diagnostic(self, attempt: str) -> str:
        if (
            self.team != "atlas"
            or not isinstance(attempt, str)
            or len(attempt) != 20
            or not attempt.startswith("TRY-")
            or any(c not in "0123456789abcdef" for c in attempt[4:])
        ):
            raise ValueError("Invalid diagnostic scope")
        return f"{self.workflow_id}/probe/{attempt}"

    def matches(self, row: dict) -> bool:
        return self.team == row.get("team") and self.work == row.get("id")
