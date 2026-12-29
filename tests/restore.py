# SPDX-License-Identifier: Apache-2.0
"""Disposable native restore and rollout drill. No input DSNs, endpoints, snapshots or credentials."""

import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from cold import rig, stop, PY
from pressure import send
from shared_smoke import ROOT, version, wait_for

sys.path.insert(0, str(ROOT))
from relay.contracts import fingerprint
from shared.config import connect_db, authenticate
from shared.probe_store import admit

API = "/api/v1/"
TARGET = "relay_target"
LOG = {"observations": [], "backups": {}}


def observe(label, value=True):
    print(label, value, flush=True)
    LOG["observations"].append([label, value])


def op(f, *args, denied=None):
    cmd = [PY, "multi.py", *args]
    if os.getenv("RELAY_COVERAGE"):
        cmd = [PY, "-m", "coverage", "run", "--rcfile=quality/coverage.ini", *cmd[1:]]
    proc = subprocess.run(
        cmd,
        cwd=ROOT,
        env=dict(f.env, COVERAGE_FILE=os.getenv("RELAY_COVERAGE", str(f.home / ".coverage"))),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=35,
    )
    if denied:
        assert proc.returncode and denied in proc.stdout, (
            denied,
            proc.returncode,
            proc.stdout[-700:],
        )
        observe("refused", denied)
    else:
        assert proc.returncode == 0, proc.stdout[-1100:]
        return proc.stdout.strip()


def capture(f, operation, name):
    path = f.home / name
    output = json.loads(op(f, operation, "--out", path))
    assert output["sha256"] == sha256(path.read_bytes()).hexdigest()
    return path, output["sha256"]


def resume(f, cut, witness, loss=None, denied=None):
    response = op(
        f,
        "resume",
        "--seal",
        cut[0],
        "--seal-sha256",
        cut[1],
        "--witness",
        witness[0],
        "--witness-sha256",
        witness[1],
        *(["--ack-lost", loss] if loss else []),
        denied=denied,
    )
    if denied:
        assert f.sql("SELECT serving FROM relay_control") == "f"
        return
    result = json.loads(response)
    assert result["serving"] and result["replays"]
    return result


def snapshot(f, label):
    op(f, "pause")
    assert f.request(None, "/admission-ready")[0] == 503
    assert f.request(None, "/ready")[0] == 503
    assert f.request("avi", API + "board")[0] == 503
    assert send(f, "avi", "signals", dict(case="cart", event_id="fenced"))[0] == 503
    assert not f.sql("select event_id from requests where event_id='fenced'")
    f.halt()
    cut = capture(f, "seal", "cut" + label)
    witness = capture(f, "witness", "witness" + label)
    stop(f.server)
    LOG["backups"][label] = {
        "app": f.dump(label),
        "temporal": f.history(label),
        "target": f.dump(label, TARGET),
        "seal": cut[1],
    }
    f.start_server()
    return cut, witness


def restore(f, app, temporal, target):
    start = time.monotonic()
    stop(f.server)
    f.load(app)
    f.load(target, TARGET)
    f.history(temporal, restore=True)
    f.start_server()
    assert f.sql("SELECT serving FROM relay_control") == "f"
    assert f.admin(TARGET, "SELECT serving FROM relay_control") == "f"
    observe(
        "restore",
        dict(app=app, history=temporal, target=target, seconds=round(time.monotonic() - start, 3)),
    )


async def grant(f, w):
    os.environ.update(f.env)
    pool = await connect_db()
    try:
        actor = await authenticate(pool, f.tokens["bea"])
        await admit(pool, actor, w["id"], w["result"]["attempt_id"], {"test": "disabled"})
    finally:
        await pool.close()


def proposal(f, event):
    start = f.call("avi", API + "signals", dict(case="pool", event_id=event))
    path = "work/" + start["id"]
    w = f.call("bea", API + path)
    return path, w, dict(**version(w), manifest=w["result"]["manifest"], event_id=event + "-ok")


def cold_drill(f):
    assert f.migrated
    observe("empty 0.6 upgraded, nonempty migration rolled back")
    op(f, "init")
    legacy = "SET ROLE relay; UPDATE members SET active=true WHERE false"
    try:
        f.sql(legacy)
    except subprocess.CalledProcessError:
        assert "Incompatible application protocol" in (f.home / "process.log").read_text()
    else:
        raise AssertionError("legacy mutation succeeded")
    observe("legacy writer rejected")
    f.env["RELAY_WORKER_BUILD"] = "relay-0.6.0"
    op(f, "worker", denied="Worker build mismatch")
    del f.env["RELAY_WORKER_BUILD"]
    first, _, original = proposal(f, "first")
    f.call("bea", API + first + "/approve", original)
    one = f.admin(TARGET, "select at from receipts")
    assert one and f.sql("select at from mock_notes") == one
    peer = f.call("cal", API + "signals", dict(case="old", event_id="first"))
    assert peer["id"] != first.split("/")[1]
    f.call("cal", API + first, status=404)
    cut_a, live_a = snapshot(f, "A")
    assert resume(f, cut_a, live_a)["target_count"] == 1
    f.clients()
    assert f.call("bea", API + first + "/approve", original)["duplicate"]
    path, w, approval = proposal(f, "second")
    asyncio.run(grant(f, w))
    assert f.sql("SELECT count(*) FROM probe_grants WHERE revoked_by is null") == "1"
    stop(f.worker)
    legacy_worker = f.launch(PY, "tests/legacy_queue.py")
    wait_for(lambda: "Legacy queue polling" in (f.home / "process.log").read_text())
    assert send(f, "bea", path + "/approve", approval)[0] == 202
    wait_for(lambda: f.sql("SELECT attempts FROM requests WHERE event_id='second-ok'") != "0")
    assert f.sql("SELECT delivered_at IS NULL FROM requests WHERE event_id='second-ok'") == "t"
    f.worker = f.launch(PY, "tests/fault_process.py", "orphan")
    assert f.worker.wait(35) == 78 and legacy_worker.poll() is None
    stop(legacy_worker)
    observe("legacy poller isolated during new worker death")
    assert f.sql("SELECT count(*) FROM mock_notes") == "1"
    assert f.admin(TARGET, "SELECT count(*) FROM receipts") == "2"
    target_rows = f.admin(TARGET, "SELECT * FROM receipts ORDER BY team,work_id")
    observe("target committed before local mirror")
    cut_b, live_b = snapshot(f, "B")
    checkpoint = json.loads(cut_b[0].read_text())
    assert checkpoint["pending"] == 1
    assert resume(f, cut_b, live_b)["committed_pending"] == 1
    # Acknowledged post-cut admission is subsequently lost. Only ingress runs here.
    op(f, "revoke", "bea")
    f.api = f.launch(PY, "multi.py", "serve", "--port", str(f.api_port))
    wait_for(lambda: f.request("avi", API + "board")[0] == 200)
    assert f.request("bea", API + "board")[0] == 401
    assert send(f, "cal", "signals", dict(case="old", event_id="post-cut"))[0] == 202
    LOG["cut_to_lost_ack_s"]=round(time.time()-checkpoint["at"],3)
    loss = f.sql("SELECT digest FROM requests WHERE event_id='post-cut'")
    assert loss
    op(f, "pause")
    f.halt()
    now = capture(f, "witness", "trusted")
    LOG["cut_to_loss_observation_s"] = round(
        json.loads(now[0].read_text())["at"] - checkpoint["at"], 3
    )
    op(f, "seal", "--out", f.home / "pending", denied="Pending intent lacks committed proof")
    # Wrong app, wrong target, lost or stale history, stale target authority, unapproved loss.
    restore(f, "A", "B", "B")
    resume(f, cut_b, now, denied="Skewed application and target")
    restore(f, "B", "B", "A")
    resume(f, cut_b, now, denied="Skewed application and target")
    restore(f, "A", "A", "A")
    resume(f, cut_a, now, denied="Current receipts differ")
    restore(f, "B", "A", "B")
    resume(f, cut_b, now, denied="Temporal lineage mismatch")
    op(f, "worker", denied="Deployment paused")
    op(f, "witness", "--out", f.home / "untrusted", denied="Restored stores cannot issue authority")
    stop(f.server)
    f.history("B", restore=True)
    f.start_server()
    resume(f, cut_b, (now[0], "0" * 64), denied="Operator pin mismatch")
    resume(f, cut_b, live_b, denied="Backup-time witness rejected")
    resume(f, cut_b, now, denied="Operator decision required for 1 absent requests")
    f.admin(TARGET, "UPDATE receipts SET body='different' WHERE event_id='first-ok'")
    resume(f, cut_b, now, denied="Missing or different target receipt")
    started = time.monotonic()
    restore(f, "B", "B", "B")
    result = resume(f, cut_b, now, loss=fingerprint([loss]))
    assert result["revoked"] == result["absent"] == result["committed_pending"] == 1
    assert result["target_count"] == 2 and len(result["replays"]) == 3
    assert f.sql("select revoked_by from probe_grants") == "restore"
    observe("resumed", result)
    f.clients()
    assert f.request(None, "/ready")[0] == 200
    LOG["restore_to_ready_s"] = round(time.monotonic() - started, 3)
    assert f.request("bea", API + path)[0] == 401
    assert f.request("cal", API + path)[0] == 404
    assert f.request("cal", API + "deliveries/post-cut")[0] == 404
    wait_for(
        lambda: f.sql("select response->>'status' from requests where event_id='second-ok'")
        == "review",
        45,
    )
    LOG["restore_to_reconciled_s"] = round(time.monotonic() - started, 3)
    repaired = f.call("avi", API + path)
    assert len(repaired["notes"]) == 1 and repaired["history"][-1]["data"]["receipt"]["reconciled"]
    assert f.sql("SELECT count(*) FROM mock_notes") == "2"
    assert f.admin(TARGET, "SELECT * FROM receipts ORDER BY team,work_id") == target_rows
    assert f.call("avi", API + "signals", dict(case="pool", event_id="first"))["duplicate"]
    assert f.request("bea", API + path + "/approve", approval)[0] == 401
    assert f.call("avi", API + first)["notes"][0]["at"] == float(one)
    observe("two immutable receipts after duplicate and revoked replay")
    # Stop everything, point at a brand new Temporal store, leave app and target active.
    f.halt()
    stop(f.server)
    f.temporal_port = int(f.env["RELAY_TEMPORAL_PORT"])
    (f.home / "history.db").rename(f.home / "retired.db")
    for ext in ("-wal", "-shm", "-journal"):
        p = f.home / ("history.db" + ext)
        if p.exists():
            p.rename(f.home / ("retired.db" + ext))
    f.start_server()
    op(f, "worker", denied="Temporal lineage missing")
    op(f, "serve", "--port", str(f.api_port), denied="Temporal lineage missing")
    LOG.update(target_effects=2, loss_count=1, revocations=1, grant_revivals=0)


if __name__ == "__main__":
    assert __debug__
    with rig(migration=True) as machine:
        cold_drill(machine)
    print("RESULT " + json.dumps(LOG))
