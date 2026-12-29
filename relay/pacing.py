# SPDX-License-Identifier: Apache-2.0
"""Deterministic jitter, client launch deadlines and database-time receipt age."""

from math import ceil
from .contracts import Problem, fingerprint


class Pressure(Problem):
    """Only a transient capacity refusal carries a retry hint."""

    def __init__(self, oldest_s: float):
        self.after = 4 if oldest_s >= 30 else 2 if oldest_s >= 8 else 1
        super().__init__(f"Intake busy. Keep the same event ID. Retry-After: {self.after}", 429)


def fraction(key: str, epoch: int) -> float:
    return int(fingerprint([key, epoch])[:12], 16) / (16**12 - 1)


def delay(key: str, epoch: int) -> float:
    """Spread retries over the upper half of a capped interval in seconds."""
    if epoch < 1:
        raise ValueError("Expected a live delivery epoch")
    cap = 1 << min(epoch, 4)
    return cap * (0.5 + 0.5 * fraction(key, epoch))


def next_retry(hint: str | None, index: int, key: str, remaining: float) -> float | None:
    if not (0 <= index < 4 and hint in {str(n) for n in range(1, 17)}):
        return None
    wait = int(hint) + (0.05 + 0.2 * fraction(key, index)) * (1 << index)
    return wait if wait < remaining else None


def timing(row) -> dict:
    """A due time is a lower bound. It never expires an admitted command."""
    now, end = row["sampled_at"], row["finished_at"]
    age = max(0, int(((end or now) - row["accepted_at"]).total_seconds() * 1000))
    due = max(row["due_at"], row["lease_until"] or row["due_at"])
    return dict(
        age_ms=age,
        overdue=end is None and age >= 30000,
        eligible_in_ms=max(0, ceil((due - now).total_seconds() * 1000)) if end is None else None,
    )
