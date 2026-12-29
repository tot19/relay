# SPDX-License-Identifier: Apache-2.0
"""Poll the v0.6 queue with the pinned legacy workflow and no effect capabilities."""

import asyncio
from hashlib import sha256
from pathlib import Path
import sys
from shared_smoke import ROOT

sys.path.insert(0, str(ROOT))
from temporalio.worker import Worker
from shared.config import connect_temporal

# Use exactly the legacy workflow pinned by the 1.0 release. The current one
# has a different retry contract and must never masquerade as this poller.
FIXTURE = ROOT / "tests/frozen06"
WORKFLOW = "daedb36c55d29fa7059e89847d6c4655a0ae2d82a3a3423a29b80101d011daf3"
SCOPE = "0c014ff155ab4ac615985885f41434b659bfb95c8820c68d54a3846eeb01e9c2"


async def poll():
    for name, expected in [("investigation.py", WORKFLOW), ("scope.py", SCOPE)]:
        path = FIXTURE / name
        assert path.resolve() == path and sha256(path.read_bytes()).hexdigest() == expected
    from frozen06 import investigation, scope

    assert Path(investigation.__file__).resolve() == FIXTURE / "investigation.py"
    assert Path(scope.__file__).resolve() == FIXTURE / "scope.py"
    async with Worker(
        await connect_temporal(),
        workflows=[investigation.Investigation],
        task_queue="relay-v2",
        build_id="relay-0.6.0",
    ):
        await asyncio.sleep(0.75)
        print("Legacy queue polling", WORKFLOW, flush=True)
        await asyncio.Event().wait()


asyncio.run(poll())
