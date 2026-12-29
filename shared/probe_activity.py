# SPDX-License-Identifier: Apache-2.0
"""Activity boundary for the fixed diagnostic. Reconcile by label, name, workspace and resource ID."""

import asyncio
import contextlib
from temporalio import activity
from relay.contracts import Problem, check
from . import probe_store as store
from .openshell import sha
from .authority import scoped


class DiagnosticActivities:
    def __init__(self, pool, driver):
        self.pool = pool
        self.driver = driver

    async def validate(self, ref):
        async with scoped(self.pool, "atlas", snapshot=True) as db:
            row = await store.read_receipt(db, ref)
            c = row["claim"]
            check(
                c["pins"] == self.driver.profile
                and row["fresh"]
                and not row["revoked_by"]
                and not row["clean"],
                "Expired or revoked diagnostic.",
                403,
            )
            w, data = await store.authority(db, c["work"], c["attempt"], c["actor"])
            check(
                c["version"] == w["version"]
                and c["revision"] == w["rev"]
                and sha(data) == c["input_sha"],
                "Work or evidence changed.",
                403,
            )
            return row, data

    async def guarded(self, ref, operation, *args):
        await self.validate(ref)
        task = asyncio.create_task(operation(*args))
        try:
            while not task.done():
                activity.heartbeat()
                await asyncio.wait([task], timeout=0.35)
                await self.validate(ref)
            return task.result()
        finally:
            if not task.done():
                task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    @activity.defn(name="probe_execute")
    async def execute(self, ref: dict) -> str:
        row = await store.receipt(self.pool, ref)
        claim = row["claim"]
        check(activity.info().workflow_id == claim["workflow"], "Wrong Temporal identity.", 403)
        if row["stage"] == "passed":
            return "passed"
        try:
            return await self.perform(ref)
        except Problem as exc:
            if exc.status == 503:
                raise
            await store.finish(self.pool, ref, "blocked")
            return "blocked"

    async def perform(self, ref):
        row, data = await self.validate(ref)
        c = row["claim"]
        # A lost exec acknowledgement never launches the command twice.
        check(row["stage"] != "executing", "Unknown diagnostic outcome.", 403)
        found = await self.guarded(ref, self.driver.find, c)
        if row["stage"] == "issued":
            check(found is None, "Unexpected pre-existing resource.", 403)
            await store.transition(self.pool, ref, "issued", "allocating")
            await self.guarded(ref, self.driver.create, c)
            found = await self.guarded(ref, self.driver.find, c)
        # Retry after lost creation response may bind only the same labeled object.
        check(found is not None, "Provisioning unconfirmed.", 503)
        resource = found["id"]
        if row["stage"] in ("issued", "allocating"):
            await store.transition(self.pool, ref, "allocating", "bound", resource)
        else:
            check(resource == row["resource"], "Resource identity changed.", 403)
        check(str(found.get("phase", "")).lower() == "ready", "Awaiting sandbox readiness.", 503)
        effective = await self.guarded(ref, self.driver.verify, c)
        check(effective == c["pins"]["effective"], "Effective policy changed.", 403)
        current = await self.guarded(ref, self.driver.find, c)
        check(current and current["id"] == resource, "Resource identity changed.", 403)
        await store.transition(self.pool, ref, "bound", "executing", resource)
        proof = await self.guarded(ref, self.driver.run_probe, c, data)
        check(
            proof == sha(b"RELAY_PROBE_OK " + c["input_sha"].encode()),
            "Unverified diagnostic receipt.",
            403,
        )
        await store.transition(self.pool, ref, "executing", "passed", resource, proof)
        return "passed"

    @activity.defn(name="probe_cleanup")
    async def cleanup(self, ref: dict) -> str:
        row = await store.receipt(self.pool, ref)
        if activity.in_activity():
            check(
                activity.info().workflow_id == row["claim"]["workflow"], "Wrong cleanup identity.", 403
            )
        if row["clean"]:
            return row["cleanup"]
        # Close execution authority first. Cleanup uses the operator identity, never the former grant.
        await store.finish(self.pool, ref, "reconcile-required")
        row = await store.receipt(self.pool, ref)
        c = row["claim"]
        check(
            c["pins"]["gateway"] == self.driver.profile["gateway"]
            and c["pins"]["workspace"] == self.driver.profile["workspace"],
            "Wrong gateway.",
        )
        if row["stage"] == "issued":
            return await store.finish(self.pool, ref, "unused", clean=True)
        found = await self.driver.find(c)
        if found:
            if row["resource"] is None:
                # Creation returned no ID. Persist the observed owner before attempting deletion.
                async with scoped(self.pool, "atlas") as db:
                    await db.execute(
                        """UPDATE probe_grants SET resource=$2 WHERE attempt=$1
                    AND resource IS NULL AND digest=$3""",
                        c["attempt"],
                        found["id"],
                        ref["digest"],
                    )
                row = await store.receipt(self.pool, ref)
            check(row["resource"] == found["id"], "Refusing to delete a replacement object.", 403)
            await self.driver.delete(c)
            check(await self.driver.find(c) is None, "Awaiting confirmed removal.", 503)
        elif row["resource"] is None:
            # Absence cannot settle a late create. Leave this visible for the TTL reconciler.
            raise Problem("Create outcome unknown. Reconcile after gateway audit.", 503)
        return await store.finish(self.pool, ref, "removed", clean=True)
