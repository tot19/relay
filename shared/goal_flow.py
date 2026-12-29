# SPDX-License-Identifier: Apache-2.0
"""Temporal owns overlap, waits and retries. No business evidence in a signal."""

import asyncio
from datetime import timedelta
from temporalio import workflow
from temporalio.common import RetryPolicy
from .scope import WorkRef


@workflow.defn
class Monitor:
    def __init__(self):
        self.initial = None
        self.dirty = False
        self.lock = asyncio.Lock()

    @workflow.update
    async def register(self, cmd: dict) -> dict:
        async with self.lock:
            ref = WorkRef(cmd["team"], cmd["id"])
            if ref.watch_id != workflow.info().workflow_id or self.initial is not None:
                return {
                    "error": "Goal already registered or wrong scope.",
                    "status": 409,
                }
            reply = await workflow.execute_activity(
                "register_goal",
                dict(cmd, run=workflow.info().run_id),
                start_to_close_timeout=timedelta(seconds=8),
                retry_policy=RetryPolicy(maximum_attempts=3),
            )
            if "error" not in reply:
                self.initial = cmd
            return reply

    @workflow.signal
    def changed(self):
        self.dirty = True

    @workflow.run
    async def run(self) -> str:
        try:
            await workflow.wait_condition(lambda: self.initial is not None, timeout=60)
        except asyncio.TimeoutError:
            await workflow.wait_condition(workflow.all_handlers_finished)
            if self.initial is None:
                return "unregistered"
        cmd = self.initial
        due = workflow.now() + timedelta(seconds=cmd["interval"])
        cycle = 0
        reason = "created"
        while cycle < 120:
            if cycle:
                try:
                    await workflow.wait_condition(
                        lambda: self.dirty,
                        timeout=max(0.001, (due - workflow.now()).total_seconds()),
                    )
                    reason = "event"
                except asyncio.TimeoutError:
                    reason = "timer"
            if workflow.now() >= due:
                reason = "timer"
                due = workflow.now() + timedelta(seconds=cmd["interval"])
            self.dirty = False
            cycle += 1
            tick = dict(
                team=cmd["team"],
                id=cmd["id"],
                run=workflow.info().run_id,
                cycle=cycle,
                reason=reason,
            )
            terminal = await workflow.execute_activity(
                "goal_tick",
                tick,
                start_to_close_timeout=timedelta(seconds=12),
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=1),
                    maximum_interval=timedelta(seconds=8),
                ),
            )
            if terminal:
                break
        await workflow.wait_condition(workflow.all_handlers_finished)
        return "stopped"
