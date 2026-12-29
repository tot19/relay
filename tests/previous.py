# SPDX-License-Identifier: Apache-2.0
"""Optional historical check. Runs only the exact released 0.6 or 0.7 archive with isolated synthetic stores."""

import asyncio
from contextlib import ExitStack
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from cold import rig
from pressure import send
from shared_smoke import PY, ROOT, stop, wait_for, version

sys.path.insert(0, str(ROOT))
from temporalio.client import Client, WorkflowHistory
from temporalio.worker import Replayer
from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest
from temporalio.api.taskqueue.v1 import TaskQueue
from temporalio.api.enums.v1 import TaskQueueType
from shared.scope import WorkRef
from shared.investigation import Investigation
from shared.checkpoint import replay
from relay.contracts import Problem

PIN = "609eff082d37b27ee595cb3faba0ab21d996440942a1ba4ac8d70a3d9789bada"


async def exported(f, wid):
    client = await Client.connect("127.0.0.1:" + str(f.temporal_port))
    ref = WorkRef("atlas", wid)
    raw = (await client.get_workflow_handle(ref.workflow_id).fetch_history()).to_json()
    history = WorkflowHistory.from_json(ref.workflow_id, raw)
    assert (
        history.events[0].workflow_execution_started_event_attributes.task_queue.name
        == queue
    )
    await Replayer(workflows=[Investigation]).replay_workflow(history)
    try:
        await replay(client, ref)
    except Problem as exc:
        assert "Incompatible history queue" in str(exc)
    else:
        raise AssertionError("adopted incompatible deployment")
    return dict(
        events=len(history.events),
        sha256=sha256(raw.encode()).hexdigest(),
        replay=True,
        automatic_adoption=False,
    )


async def polling(f, queue):
    client = await Client.connect("127.0.0.1:" + str(f.temporal_port))
    response = await client.workflow_service.describe_task_queue(
        DescribeTaskQueueRequest(
            namespace="default",
            task_queue=TaskQueue(name=queue),
            task_queue_type=TaskQueueType.TASK_QUEUE_TYPE_WORKFLOW,
        )
    )
    return len(response.pollers) > 0


def exercise(root):
    spec = importlib.util.spec_from_file_location(
        "previous", root / "tests/shared_smoke.py"
    )
    previous = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(previous)
    data = {}
    with tempfile.TemporaryDirectory(prefix="former-") as folder, ExitStack() as stack:
        f = previous.System(Path(folder), stack)
        f.start()
        start = f.call("avi", "/api/v1/signals", dict(case="pool", event_id="from-six"))
        path = "/api/v1/work/" + start["id"]
        data["approval"] = asyncio.run(exported(f, start["id"]))
        work = f.call("bea", path)
        approved = f.call(
            "bea",
            path + "/approve",
            dict(
                **version(work),
                event_id="review-six",
                manifest=work["result"]["manifest"],
            ),
        )
        f.call(
            "avi",
            path + "/review",
            dict(
                **version(approved), verdict="accept", seconds=15, event_id="closed-six"
            ),
        )
        data["closed"] = asyncio.run(exported(f, start["id"]))
        mixed_rollout(root, data, f)
    return data


def mixed_rollout(root, data, prior):
    with rig() as f:
        stop(f.worker)
        old = subprocess.Popen(
            [PY, "multi.py", "worker"], cwd=root, env=f.env, stdout=f.log, stderr=f.log
        )
        f.stack.callback(stop, old)
        if previous_version in ("0.7.0", "0.8.0", "0.9.0", "1.0.0-eval", "1.1.0-eval"):
            # Protocol-aware binaries must refuse the other cohort's live database.
            assert old.wait(timeout=15) != 0
            assert (
                "Deployment paused, unbound or incompatible"
                in (f.home / "process.log").read_text()
            )
            assert not asyncio.run(polling(f, queue))
            old, previous_site = prior.worker, prior
        else:
            previous_site = f
        wait_for(lambda: asyncio.run(polling(previous_site, queue)))
        status, receipt, _ = send(
            f, "avi", "signals", dict(case="pool", event_id="during-rollout")
        )
        assert status == 202
        wait_for(lambda: f.sql("SELECT attempts FROM requests") != "0")
        assert f.sql("SELECT delivered_at IS NULL FROM requests") == "t"
        f.worker = f.launch(PY, "multi.py", "worker")
        wait_for(
            lambda: f.sql("SELECT response->>'status' FROM requests") == "approval"
        )
        assert old.poll() is None and f.worker.poll() is None
        assert asyncio.run(polling(previous_site, queue))
        assert asyncio.run(polling(f, "relay-12-eval"))
        assert f.sql("SELECT count(*) FROM work_view") == "1"
        assert f.call("avi", "/api/v1/work/" + receipt["id"])["status"] == "approval"
        data["mixed"] = {
            "separate_queues": [queue, "relay-12-eval"],
            "accepted": 1,
            "completed": 1,
        }
        data["mixed"]["old_worker_denied_new_site"] = previous_site is not f


if __name__ == "__main__":
    checksums = {
        "069ae902a4670d3c386a284182e61833a2066db7d951dec353ee3b9451783423": (
            "1.1.0-eval",
            "relay-11-eval",
        ),
        "368ea0890a3a9ec3038c4fb1026f68f940180564a5adcd748aab5fe2574d1d6a": (
            "0.8.0",
            "relay-08",
        ),
        "c6962c735b366948e00a037286e32b9f67fea6eef42733a2d793ef7f7d0834ae": (
            "1.0.0-eval",
            "relay-10-eval",
        ),
        "09ea580cacb7fabb3dd8c9526baa85a408737c32f19110e1093dbef9841b40fe": (
            "0.9.0",
            "relay-09",
        ),
        PIN: ("0.6.0", "relay-v2"),
        "a064a6e851b02bec06998d441e1a1ed2c06e4799f426d82d6b781e6d9155d6f4": (
            "0.7.0",
            "relay-07",
        ),
    }
    digest = sha256(Path(sys.argv[1]).read_bytes()).hexdigest()
    if not __debug__ or digest not in checksums:
        raise SystemExit(
            "Use the exact reviewed 0.6.0, 0.7.0, 0.8.0, 0.9.0, 1.0.0-eval or 1.1.0-eval source ZIP with assertions enabled."
        )
    previous_version, queue = checksums[digest]
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="older-") as tmp:
        with ZipFile(sys.argv[1]) as src:
            src.extractall(tmp)
        print(
            "RESULT "
            + json.dumps(exercise(Path(tmp) / ("relay-ops-lab-" + previous_version)))
        )
