# SPDX-License-Identifier: Apache-2.0
"""Run private process crashes and outage pressure against disposable real services."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import time

from fleet import fleet, stop, PY
from shared_smoke import version

API = "/api/v1/"
SIGNAL = API + "signals"
observed = {}


def record(name, value):
    assert name not in observed
    observed[name] = value
    print(name, json.dumps(value), flush=True)


def posted(node, who, path, body):
    conn = http.client.HTTPConnection("127.0.0.1", node.api_port, timeout=15)
    try:
        conn.request(
            "POST",
            path,
            json.dumps(body),
            {
                "Prefer": "respond-async",
                "Content-Type": "application/json",
                "X-Relay-Client": "1",
                "Authorization": "Bearer " + node.tokens[who],
            },
        )
        r = conn.getresponse()
        assert r.status == 202, r.status
        assert r.getheader("Preference-Applied") == "respond-async"
        assert r.getheader("Location") == API + "deliveries/" + body["event_id"]
        data = json.loads(r.read())
        assert data["state"] == "accepted" and data["event_id"] == body["event_id"]
        return data
    finally:
        conn.close()


def disconnect(node, who, path, body, expect):
    try:
        node.request(who, path, body)
    except (http.client.RemoteDisconnected, ConnectionResetError):
        pass
    else:
        raise AssertionError("Injected API unexpectedly returned")
    assert node.api.wait(10) == expect


def remain(f, event):
    return f.count(
        f"SELECT count(*) FROM requests WHERE team='atlas' AND event_id='{event}' AND response IS NULL"
    )


def done(f, event):
    return (
        f.count(
            f"SELECT count(*) FROM requests WHERE team='atlas' AND event_id='{event}' AND response IS NOT NULL"
        )
        == 1
    )


def replace(f, kind):
    stop(f.clients[1].api)
    f.clients[1] = f.api_node(kind)
    assert f.live()
    return f.clients[1]


def gap(f, baseline):
    body = dict(case="pool", event_id="cut-rollback")
    disconnect(replace(f, "rollback"), "avi", SIGNAL, body, 74)
    assert f.count("SELECT count(*) FROM requests") == f.count("SELECT count(*) FROM work_view") == 0
    record("uncommitted_rolled_back", True)
    body = dict(case="pool", event_id="cut-before-start")
    start = time.monotonic()
    disconnect(replace(f, "before-start"), "avi", SIGNAL, body, 75)
    assert remain(f, body["event_id"]) == 1
    # Prove the second API and workers can process unrelated work without a resubmit.
    peer = f.call("cal", SIGNAL, body)
    assert f.call("cal", API + "work/" + peer["id"])["status"] == "review"
    if baseline:
        time.sleep(10)
        assert remain(f, body["event_id"]) == 1
        assert not f.count("SELECT count(*) FROM work_view WHERE team='atlas'")
        assert (
            f.count(
                "SELECT count(*) FROM information_schema.columns WHERE table_name='requests' AND column_name='payload'"
            )
            == 0
        )
        record(
            "post_commit",
            dict(
                seconds=round(time.monotonic() - start, 3),
                pending=1,
                other_team_completed=True,
                client_resubmitted=False,
                recoverable_payload=False,
            ),
        )
        replace(f, None)
        return
    f.until(lambda: done(f, body["event_id"]))
    record(
        "post_commit",
        dict(
            seconds=round(time.monotonic() - start, 3),
            pending=0,
            other_team_completed=True,
            client_resubmitted=False,
        ),
    )
    wid = f.sql("SELECT work_id FROM requests WHERE team='atlas' AND event_id='cut-before-start'")
    path = API + "work/" + wid
    assert wid != peer["id"]
    w = f.call("avi", path)
    assert len(w["history"]) == 2 and len(w["artifacts"]) == 3
    assert f.call("avi", SIGNAL, body)["duplicate"]
    assert f.request("bea", SIGNAL, body)[0] == 409
    assert f.request("avi", SIGNAL, dict(body, case="old"))[0] == 409
    for actor in ("cal", "bea", "dev"):
        if actor == "cal":
            assert f.call(actor, API + "deliveries/cut-before-start")["id"] == peer["id"]
        else:
            assert f.request(actor, API + "deliveries/cut-before-start")[0] == 404
    assert f.request("cal", path)[0] == 404
    ticket = f.call("avi", API + "deliveries/cut-before-start")
    assert ticket["state"] == "completed" and ticket["attempts"] >= 2 and "payload" not in ticket
    record("recovered_epoch", ticket["attempts"])
    for kind in ("after-start", "before-update", "after-update"):
        node = replace(f, kind)
        event = "cut-" + kind
        new = kind.endswith("start")
        body = (
            dict(case="pool", event_id=event) if new else dict(**version(w), event_id=event, goal=event)
        )
        target = SIGNAL if new else path + "/steer"
        disconnect(node, "avi", target, body, 75 if kind.startswith("before") else 76)
        f.until(lambda: done(f, event))
        result = f.call("avi", target, body)
        assert result["duplicate"]
        stored = f.call("avi", API + "work/" + result["id"])
        if new:
            assert len(stored["history"]) == 2
        else:
            assert stored["goal"] == event and stored["version"] == w["version"] + 1
            w = stored
        record(kind, "single projection, no client repair")
    replace(f, None)


def pressure(f, baseline):
    assert f.live()
    close = f.call("avi", SIGNAL, dict(event_id="reserve", case="pool"))
    f.pause()
    prefix = "pressure-"

    def submit(i):
        body = dict(case="pool", event_id=prefix + str(i))
        return f.clients[i % 2].request("avi", SIGNAL, body)

    q = "SELECT count(*) FROM requests WHERE team='atlas' AND event_id LIKE 'pressure-%' AND response IS NULL"
    with ThreadPoolExecutor(24) as ex:
        pending = [ex.submit(submit, i) for i in range(20)]
        try:
            f.until(lambda: f.count(q) + sum(p.done() for p in pending) == 20, 20)
            depth = f.count(q)
            overload = sum(p.done() and p.result()[0] == 429 for p in pending)
            assert (depth, overload) == ((20, 0) if baseline else (16, 4)), (depth, overload)
            close_future = ex.submit(
                f.clients[1].request,
                "avi",
                API + "work/" + close["id"] + "/cancel",
                dict(**version(close), event_id="reserved-close", reason="outage"),
            )
            harbor = ex.submit(f.request, "cal", SIGNAL, dict(case="cart", event_id="peer"))
            f.until(
                lambda: f.count(
                    "SELECT count(*) FROM requests WHERE event_id IN ('reserved-close','peer')"
                )
                == 2
            )
            record(
                "outage",
                dict(
                    placed=20, depth=depth, overloaded=overload, close_admitted=True, peer_admitted=True
                ),
            )
        finally:
            f.resume()
        results = [p.result(65) for p in pending]
        assert sum(status == 200 for status, _ in results) == depth, [s for s, _ in results]
        assert close_future.result(60)[1]["status"] == "cancelled"
        assert harbor.result(60)[0] == 200
    assert f.count(q) == 0 and f.live()
    record("drained", depth)


def effect(f):
    w = f.call("avi", SIGNAL, dict(event_id="fault-work", case="pool"))
    path = API + "work/" + w["id"]
    w = f.call("avi", path)
    f.pause()
    f.resume(fault=True)
    intent = dict(**version(w), manifest=w["result"]["manifest"], event_id="effect-once")
    with ThreadPoolExecutor(2) as ex:
        futures = [ex.submit(c.request, "bea", path + "/approve", intent) for c in f.clients]
        f.until(lambda: any(p.poll() == 73 for p in f.workers), 40)
        assert f.count("SELECT count(*) FROM mock_notes WHERE event_id='effect-once'") == 1
        f.pause()
        f.resume()
        replies = [r.result(65)[0] for r in futures]
        assert replies == [200, 200], replies
    result = f.call("avi", path)
    assert len(result["notes"]) == sum(e["kind"] == "approved" for e in result["history"]) == 1
    assert result["history"][-1]["data"]["receipt"]["reconciled"]
    record("effect", dict(worker_exit=73, notes=1, approvals=1, replies=replies))
    w = f.call("avi", SIGNAL, dict(event_id="race-work", case="pool"))
    path = API + "work/" + w["id"]
    w = f.call("avi", path)
    with ThreadPoolExecutor(2) as ex:
        a = ex.submit(
            f.request,
            "bea",
            path + "/approve",
            dict(**version(w), event_id="race-ok", manifest=w["result"]["manifest"]),
        )
        b = ex.submit(
            f.clients[1].request,
            "avi",
            path + "/cancel",
            dict(**version(w), event_id="race-stop", reason="racing"),
        )
        statuses = [a.result()[0], b.result()[0]]
    assert sorted(statuses) == [200, 409]
    final = f.call("dev", path)
    assert final["status"] in ("cancelled", "review") and len(final["notes"]) == int(statuses[0] == 200)
    record("cancel_race", dict(statuses=statuses, notes=len(final["notes"])))


def marker_loss(f):
    # PostgreSQL already observed the command, but Temporal cannot have recorded the
    # local result yet. Revoke before a replacement worker re-executes the check.
    f.pause()
    f.shell(PY, "multi.py", "member", "atlas", "operator", "moment", "--out", f.home / "moment")
    f.tokens["moment"] = (f.home / "moment").read_text().strip()
    crashed = f.launch(PY, "tests/fault_process.py", "observation")
    row = posted(f.clients[1], "moment", SIGNAL, dict(case="pool", event_id="lost-marker"))
    assert crashed.wait(35) == 77
    receipt = f.call("moment", API + "deliveries/lost-marker")
    assert receipt["state"] == "delivered" and receipt["delivered_at"]
    timestamp = "SELECT delivered_at::text FROM requests WHERE team='atlas' AND event_id='lost-marker'"
    first = f.sql(timestamp)
    f.shell(PY, "multi.py", "revoke", "moment")
    f.resume()
    f.until(
        lambda: f.sql("SELECT failure->>'status' FROM requests WHERE event_id='lost-marker'") == "403",
        55,
    )
    assert first and f.sql(timestamp) == first
    assert f.request("moment", API + "deliveries/lost-marker")[0] == 401
    assert f.request("bea", API + "work/" + row["id"])[0] == 404
    assert f.count("SELECT count(*) FROM mock_notes WHERE event_id='lost-marker'") == 0
    record("lost_local_marker", dict(exit=77, observation_preserved=True, outcome=403, visible=False))


def acknowledged(f):
    # Stop both workers. A worker receipt cannot be observed before workers return.
    f.pause()
    body = dict(case="pool", event_id="acknowledged")
    accepted = posted(f, "avi", SIGNAL, body)
    assert posted(f.clients[1], "avi", SIGNAL, body)["id"] == accepted["id"]
    posted(f, "avi", SIGNAL, dict(body, event_id="revoked-pending"))
    for c in f.clients:
        c.api.kill()
        c.api.wait(10)
    assert remain(f, "acknowledged") and remain(f, "revoked-pending")
    f.clients = [f.api_node(), f.api_node()]
    f.resume()
    f.until(lambda: done(f, "acknowledged") and done(f, "revoked-pending"), 40)
    assert f.clients[1].call("avi", API + "deliveries/acknowledged")["state"] == "completed"
    record("accepted_across_total_outage", True)
    f.pause()
    f.shell(
        __import__("sys").executable,
        "multi.py",
        "member",
        "atlas",
        "operator",
        "short",
        "--out",
        f.home / "short",
    )
    f.tokens["short"] = (f.home / "short").read_text().strip()
    job = posted(f.clients[0], "short", SIGNAL, dict(case="cart", event_id="revoked-before-delivery"))
    f.shell(__import__("sys").executable, "multi.py", "revoke", "short")
    f.resume()
    f.until(
        lambda: f.sql("SELECT failure->>'status' FROM requests WHERE event_id='revoked-before-delivery'")
        == "403",
        45,
    )
    assert f.clients[0].request("short", API + "deliveries/revoked-before-delivery")[0] == 401
    assert f.clients[0].request("bea", API + "work/" + job["id"])[0] == 404
    assert (
        f.count(
            "SELECT count(*) FROM requests WHERE payload IS NOT NULL OR finished_at IS NULL OR lease_until IS NOT NULL"
        )
        == 0
    )
    record("revocation", dict(outcome=403, work_visible=False))
    record("residual_commands", 0)


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--baseline", action="store_true")
    baseline = a.parse_args().baseline
    with fleet() as system:
        gap(system, baseline)
        pressure(system, baseline)
        if not baseline:
            effect(system)
            marker_loss(system)
            acknowledged(system)
        assert system.live()
        if not baseline:
            from delivery_state import exercise

            active = system.clients[0].call("avi", SIGNAL, dict(case="pool", event_id="reserve-count"))
            system.pause()
            for node in system.clients:
                stop(node.api)
            record("generated_leases", exercise(system, active))
    print("RESULT " + json.dumps(dict(baseline=baseline, observed=observed), sort_keys=True))
