# SPDX-License-Identifier: Apache-2.0
"""Deterministic Temporal code. All I/O and time-dependent policy run in activities."""

import asyncio
from datetime import timedelta

from temporalio import workflow
from .scope import WorkRef
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError


async def activity(name, payload, *, inspect=False):
    # Only idempotent admission checks and the deterministic rules reader
    # run beside the workflow task. A lost marker permits re-execution.
    policy = RetryPolicy(
        initial_interval=timedelta(seconds=1),
        maximum_interval=timedelta(seconds=8),
        maximum_attempts=(1 if payload["work"]["engine"] == "routed" else 3)
        if inspect
        else 0,
    )
    if name == "admitted" or (
        name == "inspect_work" and payload["work"]["engine"] == "rules"
    ):
        return await workflow.execute_local_activity(
            name,
            payload,
            start_to_close_timeout=timedelta(seconds=8),
            local_retry_threshold=timedelta(seconds=1),
            retry_policy=policy,
        )
    return await workflow.execute_activity(
        name,
        payload,
        start_to_close_timeout=timedelta(seconds=40 if inspect else 8),
        retry_policy=policy,
    )


def error(message, status=409):
    return {"error": message, "status": status}


@workflow.defn
class Investigation:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.work = None
        self.seen = {}
        self.done = False

    @workflow.run
    async def run(self, identity: str):
        self.identity = identity
        await workflow.wait_condition(
            lambda: self.done and workflow.all_handlers_finished()
        )
        return self.work["status"]

    @workflow.update
    async def command(self, cmd: dict) -> dict:
        async with self.lock:
            key = cmd["event_id"]
            try:
                identity = WorkRef(cmd["team"], cmd["id"]).workflow_id
            except (KeyError, ValueError, TypeError):
                return error("Invalid workflow scope.", 403)
            if workflow.info().workflow_id != identity:
                return error("Wrong workflow scope.", 403)
            if key in self.seen:
                digest, previous = self.seen[key]
                return (
                    dict(previous, duplicate=True)
                    if digest == cmd["digest"]
                    else error("Key collision.")
                )
            if self.done:
                return error("Investigation is closed.")
            if not await activity("admitted", cmd):
                return error("Request is no longer authorized.", 403)
            outcome = await self.transition(cmd)
            if "error" not in outcome:
                self.seen[key] = (cmd["digest"], outcome)
            return outcome

    async def transition(self, cmd):
        action = cmd["action"]
        w = self.work
        if action in ("signal", "request"):
            if w:
                if action != "signal" or w["source"] != "signal":
                    return error("Request identity conflict.")
                if cmd["seq"] <= w["rev"]:
                    return await self.persist(
                        cmd, dict(w), "ignored", "Older or equal revision ignored."
                    )
                if w.get("written"):
                    return error("Incident frozen after a note.")
                if "version" in cmd and cmd["version"] != w["version"]:
                    return error("Stale work version. Refresh first.")
            return await self.inspect(cmd)
        if not w:
            return error("Work not found.", 404)
        if cmd["version"] != w["version"] or cmd["rev"] != w["rev"]:
            return error("Stale work version. Refresh first.")
        if action == "steer":
            return await self.persist(
                cmd, dict(w, goal=cmd["goal"]), "steered", cmd["goal"]
            )
        if action == "cancel":
            if w.get("written"):
                return error("A recorded note requires review.")
            return await self.persist(
                cmd, dict(w, status="cancelled"), "cancelled", cmd["reason"]
            )
        if action == "retry":
            if w["status"] != "failed":
                return error("Retry is available only after failure.")
            return await self.inspect(cmd)
        if action == "approve":
            if w["status"] != "approval" or w["result"]["manifest"] != cmd["manifest"]:
                return error("Proposal changed or already resolved.")
            if w["requester"] == cmd["actor"]:
                return error("A different lead must approve.", 403)
            receipt = await activity("record_note", {"cmd": cmd, "work": w})
            if not receipt["ok"]:
                return error("Authority or evidence changed. No note recorded.", 403)
            return await self.persist(
                cmd,
                dict(w, status="review", written=True),
                "approved",
                "One mock note recorded.",
                receipt=receipt,
            )
        if action == "review":
            if w["status"] != "review" and not (
                w["status"] == "approval" and cmd["verdict"] != "accept"
            ):
                return error("Resolve approval before accepting.")
            review = {k: cmd[k] for k in ("actor", "verdict", "comment", "seconds")}
            return await self.persist(
                cmd,
                dict(w, review=review, status="closed"),
                "review",
                "Outcome marked " + cmd["verdict"] + ".",
                review=review,
            )
        return error("Unknown operation.", 400)

    async def inspect(self, cmd):
        if cmd["action"] == "retry":
            w = dict(self.work, requester=cmd["actor"])
        else:
            w = {
                "team": cmd["team"],
                "id": cmd["id"],
                "incident": cmd["incident"],
                "source": "signal" if cmd["action"] == "signal" else "user",
                "ticket": "INC-" + cmd["id"][4:14],
                "rev": cmd["seq"],
                # A new telemetry revision must not silently drop a teammate's handoff.
                "goal": self.work["goal"] if self.work else cmd["goal"],
                "requester": cmd["actor"],
                "review": None,
                "fixture": cmd["fixture"],
                "engine": cmd["engine"],
                "written": False,
                "created": (self.work or {}).get("created", workflow.now().timestamp()),
            }
        w.update(status="triaging", result=None, attempts=0)
        admission = await self.persist(
            cmd, w, cmd["action"], "Evidence collection requested.", final=False
        )
        if "error" in admission:
            return admission
        try:
            inspected = await activity(
                "inspect_work", {"work": self.work, "cmd": cmd}, inspect=True
            )
        except ActivityError:
            return await self.persist(
                cmd,
                dict(
                    self.work,
                    status="failed",
                    attempts=1 if self.work["engine"] == "routed" else 3,
                ),
                "failed",
                "Triage failed. Inspect worker configuration and access.",
            )
        if inspected and "fault" in inspected:
            return await self.persist(
                cmd,
                dict(self.work, status="failed", attempts=1),
                "failed",
                "Provider attempt stopped. Refresh before any explicit retry.",
                provider_failure=inspected["fault"],
            )
        if not inspected or not await activity("admitted", cmd):
            return await self.persist(
                cmd,
                dict(self.work, status="failed"),
                "failed",
                "Authorization expired during triage.",
            )
        result = inspected["result"]
        state = "approval" if result["note"] and cmd["team"] == "atlas" else "review"
        return await self.persist(
            cmd,
            dict(self.work, result=result, status=state, attempts=inspected["attempt"]),
            "evidence",
            result["reason"],
            records=inspected["records"],
            artifacts=["ticket", "metric", "change"],
            attempt_id=result["attempt_id"],
            session_id=result.get("session_id"),
        )

    async def persist(self, cmd, w, kind, message, *, final=True, records=None, **data):
        w = dict(
            w,
            updated=workflow.now().timestamp(),
            version=(self.work or {}).get("version", 0) + 1,
        )
        event = {
            "at": w["updated"],
            "rev": w["rev"],
            "actor": cmd["actor"],
            "kind": kind,
            "message": message,
            "data": dict(
                data,
                event_id=cmd["event_id"],
                role=cmd["role"],
                requested_version=cmd.get("version"),
            ),
        }
        outcome = {
            "id": w["id"],
            "rev": w["rev"],
            "version": w["version"],
            "status": w["status"],
            "intake": "reordered"
            if kind == "ignored"
            else "created"
            if w["version"] == 2 and cmd["action"] in ("signal", "request")
            else "updated",
        }
        accepted = await activity(
            "project",
            {
                "cmd": cmd,
                "work": w,
                "event": event,
                "records": records,
                "outcome": outcome if final else None,
            },
        )
        if not accepted:
            if kind == "evidence":
                return await self.persist(
                    cmd,
                    dict(self.work, status="failed"),
                    "failed",
                    "Membership changed.",
                )
            return error("Projection no longer authorized.", 403)
        self.work = w
        self.done = w["status"] in ("closed", "cancelled")
        return outcome
