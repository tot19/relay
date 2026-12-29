# SPDX-License-Identifier: Apache-2.0
"""Test process only. The watch remains live on Temporal until the test releases dispatch."""

import asyncio, os, runpy, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared import goals

real = goals.dispatch_notice
hold = Path.home() / "hold-notices"
victim = Path.home() / "after-issue"


async def fault(pool, ref, tick):
    while hold.exists():
        await asyncio.sleep(0.05)
    await real(pool, ref, tick)
    if victim.exists() and victim.read_text() == ref.work:
        os._exit(84)


goals.dispatch_notice = fault
sys.argv = ["multi.py", "worker"]
runpy.run_path("multi.py", run_name="__main__")
