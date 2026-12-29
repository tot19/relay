# SPDX-License-Identifier: Apache-2.0
"""A real Temporal outage, cold API restart, aged receipts and exactly one mock write."""

from copy import copy
import argparse
import json
import time
import subprocess

from fleet import fleet, stop, port, PY
from pressure import reservation, send
from shared_smoke import version

API = "/api/v1/"


def cold(f):
    stop(f.clients[1].api)
    other = copy(f)
    other.api_port = port()
    other.api = f.launch(PY, "multi.py", "serve", "--port", str(other.api_port))
    limit = time.monotonic() + 9
    while time.monotonic() < limit and other.api.poll() is None:
        try:
            if other.request("avi", API + "board")[0] == 200:
                f.clients[1] = other
                return True
        except OSError:
            pass
        time.sleep(0.15)
    stop(other.api)
    return False


def stats(f):
    return json.loads(
        f.sql("""SELECT json_object_agg(team,t) FROM
        (SELECT team,count(*) AS depth, round(max(extract(epoch FROM clock_timestamp()-accepted_at)),2) AS age_s,
            max(attempts) AS max_attempts,sum(attempts) AS sends,
            count(*) FILTER (WHERE attempts=0) AS waiting
        FROM requests WHERE payload IS NOT NULL GROUP BY team)t""")
    )


def trial(f, baseline):
    w = f.call("avi", API + "signals", dict(case="pool", event_id="before-loss"))
    path = "work/" + w["id"]
    w = f.call("avi", API + path)
    approve = dict(event_id="single", manifest=w["result"]["manifest"], **version(w))
    # Launch can return before the second worker has connected.
    f.until(lambda: (f.home / "process.log").read_text().count("Relay worker ready") == 2)
    assert f.live()
    stop(f.server)
    assert f.server.poll() is not None
    lost = time.monotonic()
    events = []
    for i in range(16):
        body = dict(case="cart", event_id=f"loss-{i}")
        status, row, _ = send(f.clients[i % 2], "avi", "signals", body)
        assert status == 202 and row["state"] == "accepted"
        events.append((body, row["id"]))
    assert send(f.clients[0], "avi", "signals", events[1][0])[1]["id"] == events[1][1]
    assert send(f.clients[1], "avi", "signals", dict(events[0][0], case="pool"))[0] == 409
    excess = dict(case="pool", event_id="overflow")
    code, _, hint = send(f, "avi", "signals", excess)
    assert code == 429 and f.count("SELECT count(*) FROM requests WHERE event_id='overflow'") == 0
    assert send(f, "bea", path + "/approve", approve)[0] == 202
    assert send(f.clients[1], "bea", path + "/approve", approve)[0] == 202
    peer = send(f.clients[1], "cal", "signals", dict(case="old", event_id="loss-0"))
    assert peer[0] == 202 and peer[1]["id"] != events[0][1]
    observed = [stats(f)]
    restarted = cold(f)
    if restarted:
        assert f.clients[1].request(None, "/admission-ready")[0] == 200
        assert f.clients[1].request(None, "/ready")[0] == 503
        assert f.clients[1].request("cal", API + "deliveries/loss-1")[0] == 404
        assert f.clients[1].call("avi", API + "deliveries/loss-0")["id"] == events[0][1]
    while time.monotonic() - lost < 41:
        time.sleep(2)
        observed.append(stats(f))
    last = observed[-1]
    assert last["atlas"]["depth"] == 17 and last["harbor"]["depth"] == 1
    assert last["atlas"]["age_s"] >= 30 and f.count("SELECT count(*) FROM mock_notes") == 0
    aged = f.call("avi", API + "deliveries/loss-0")
    code, _, late = send(f, "avi", "signals", excess)
    assert code == 429 and f.count("SELECT count(*) FROM requests WHERE event_id='overflow'") == 0
    print("BEFORE RECOVERY", aged["state"], [x.poll() for x in f.workers], last, flush=True)
    assert aged["state"] == "accepted" and all(x.poll() is None for x in f.workers)
    if not baseline:
        cmd = [PY, "tools/client.py", "--port", str(f.api_port), "--token-file", str(f.home / "avi")]
        observed_cli = json.loads(f.shell(*cmd, "deliveries/loss-0"))
        assert observed_cli["id"] == aged["id"] and observed_cli["overdue"]
        rejected = subprocess.run(
            [*cmd, "--post", "--retry-for", "1", "signals"],
            text=True,
            input=json.dumps(excess),
            capture_output=True,
            env=f.env,
            timeout=10,
        )
        assert rejected.returncode == 1 and json.loads(rejected.stdout)["code"] == "overloaded"
        print("PASS CLI aged receipt and refusal beyond retry budget", flush=True)
    down = round(time.monotonic() - lost, 2)
    print("OUTAGE", down, last, "cold", restarted, "hints", hint, late, flush=True)
    started = time.monotonic()
    f.start_server()
    if not restarted:
        f.clients[1] = f.api_node()
    assert f.live()
    f.until(
        lambda: f.count("SELECT count(*) FROM requests WHERE team='harbor' AND payload IS NOT NULL")
        == 0,
        100,
    )
    peer_s = round(time.monotonic() - started, 3)
    f.until(lambda: f.count("SELECT count(*) FROM requests WHERE payload IS NOT NULL") == 0, 100)
    all_s = round(time.monotonic() - started, 3)
    assert f.count("SELECT count(*) FROM requests WHERE response IS NOT NULL") == 19
    assert f.count("SELECT count(*) FROM snapshots") == 54
    assert f.count("SELECT count(*) FROM mock_notes") == 1
    assert f.count("SELECT count(*) FROM requests WHERE event_id='overflow'") == 0
    assert f.clients[1].call("bea", API + path + "/approve", approve)["duplicate"]
    assert len(f.call("avi", API + path)["notes"]) == 1
    assert (
        f.request("cal", API + path)[0] == 404
        and f.request("avi", API + "work/" + peer[1]["id"])[0] == 404
    )
    for body, wid in events:
        final = f.clients[1].call("avi", API + "deliveries/" + body["event_id"])
        assert final["state"] == "completed" and final["id"] == wid
    assert f.call("cal", API + "signals", dict(case="old", event_id="after"))["version"] == 2
    result = dict(
        baseline=baseline,
        outage_s=down,
        cold_ready=restarted,
        first_hint=hint,
        late_hint=late,
        overdue=aged.get("overdue"),
        age_ms=aged.get("age_ms"),
        samples=observed,
        peer_recovery_s=peer_s,
        drain_s=all_s,
        accepted=18,
        completed=18,
        notes=1,
        overflow_admitted=False,
        workers_survived=True,
    )
    print("RESULT " + json.dumps(result), flush=True)
    if baseline:
        assert not restarted and hint is None and late is None and "overdue" not in aged
    else:
        assert (
            restarted
            and hint in ("1", "2")
            and late == "4"
            and aged["overdue"]
            and aged["age_ms"] >= 30000
        )
        assert aged["eligible_in_ms"] is not None and last["atlas"]["waiting"] == 0
        # During a confirmed outage, first dispatches continue. Retries should go quiet.
        assert last["harbor"]["waiting"] == 0
        assert all(last[k]["sends"] == observed[-4][k]["sends"] for k in last), "dispatch storm"
        assert not final["overdue"] and final["eligible_in_ms"] is None
        assert final["age_ms"] == f.call("avi", API + "deliveries/loss-15")["age_ms"]


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--baseline", action="store_true")
    opts = p.parse_args()
    with reservation(), fleet() as system:
        trial(system, opts.baseline)
