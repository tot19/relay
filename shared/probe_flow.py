# SPDX-License-Identifier: Apache-2.0
"""Isolated diagnostic lifecycle in Temporal. No gateway credentials or evidence in history."""

from datetime import timedelta
from temporalio import workflow
from .scope import WorkRef
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

QUEUE = "relay-atlas-probe-v1"


def workflow_id(work, attempt):
    return WorkRef("atlas", work).diagnostic(attempt)


@workflow.defn
class Diagnostic:
    @workflow.run
    async def run(self, ref: dict) -> dict:
        if workflow.info().workflow_id != workflow_id(ref["work"], ref["attempt"]):
            return {"result": "wrong-workflow"}
        retry = RetryPolicy(initial_interval=timedelta(seconds=1), maximum_attempts=3)
        result = "interrupted"
        try:
            result = await workflow.execute_activity(
                "probe_execute",
                ref,
                start_to_close_timeout=timedelta(seconds=145),
                heartbeat_timeout=timedelta(seconds=10),
                retry_policy=retry,
            )
        except ActivityError:
            result = "failed"
        finally:
            try:
                cleanup = await workflow.execute_activity(
                    "probe_cleanup",
                    ref,
                    start_to_close_timeout=timedelta(seconds=55),
                    retry_policy=retry,
                )
            except ActivityError:
                cleanup = "reconcile-required"
        return {"result": result, "cleanup": cleanup}
