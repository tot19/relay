# SPDX-License-Identifier: Apache-2.0
"""Test worker only. Kill or hold exactly one synthetic publication in a private test rig."""

import asyncio, os, runpy, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared import goals

real = goals.publish_finding
marker = Path.home() / "trip"
waiting = Path.home() / "waiting"


async def interrupted(pool, ref, *args):
    mode = None
    if marker.exists():
        target, how = marker.read_text().split()
        if target == ref.work:
            marker.unlink()
            mode = how
            if mode == "before":
                os._exit(75)
            if mode == "hold":
                waiting.touch()
                async with asyncio.timeout(9):
                    while waiting.exists():
                        await asyncio.sleep(0.02)
    result = await real(pool, ref, *args)
    if mode == "after":
        os._exit(76)
    return result


goals.publish_finding = interrupted
sys.argv = ["multi.py", "worker"]
runpy.run_path("multi.py", run_name="__main__")
