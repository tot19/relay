# SPDX-License-Identifier: Apache-2.0
"""Deployment marker only. No customer data, activity or administrative endpoint."""

from temporalio import workflow


@workflow.defn
class Lineage:
    @workflow.run
    async def run(self):
        await workflow.wait_condition(lambda: False)

    @workflow.signal
    def checkpoint(self, epoch: str):
        self.epoch = epoch
