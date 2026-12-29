# SPDX-License-Identifier: Apache-2.0
"""Private fault entry point. Never imported by an application or included in an image."""

from contextlib import asynccontextmanager
import os
from pathlib import Path
import runpy
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from temporalio.client import Client, WorkflowHandle
from shared import commands
from shared.activities import Activities

kind = sys.argv[1]
if kind == "orphan":
    from shared import receipts

    async def dead(app, saved):
        os._exit(78)

    receipts.mirror = dead
    sys.argv = ["multi.py", "worker"]
elif kind == "observation":
    from temporalio import activity

    observe = Activities.admitted

    @activity.defn(name="admitted")
    async def lost(self, cmd: dict) -> bool:
        result = await observe(self, cmd)
        if result and cmd["event_id"] == "lost-marker":
            os._exit(77)
        return result

    Activities.admitted = lost
    sys.argv = ["multi.py", "worker"]
elif kind == "worker":
    original = Activities.commit_note

    async def cut(self, cmd, work):
        result = await original(self, cmd, work)
        if result.get("ok") and not result["reconciled"]:
            os._exit(73)
        return result

    Activities.commit_note = cut
    sys.argv = ["multi.py", "worker"]
else:
    if kind == "rollback":
        real = commands.scoped

        @asynccontextmanager
        async def interrupted(*args, **kw):
            async with real(*args, **kw) as conn:
                yield conn
                os._exit(74)

        commands.scoped = interrupted
    else:
        when, what = kind.split("-")
        assert when in ("before", "after") and what in ("start", "update")
        cls, name = (
            (Client, "execute_update_with_start_workflow")
            if what == "start"
            else (WorkflowHandle, "execute_update")
        )
        fn = getattr(cls, name)

        async def cut(self, *args, **kwargs):
            if args[1]["event_id"].startswith("cut-"):
                if when == "before":
                    os._exit(75)
                await fn(self, *args, **kwargs)
                os._exit(76)
            return await fn(self, *args, **kwargs)

        setattr(cls, name, cut)
    sys.argv = ["multi.py", "serve", "--port", sys.argv[2]]
runpy.run_path("multi.py", run_name="__main__")
