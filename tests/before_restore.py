# SPDX-License-Identifier: Apache-2.0
"""Negative controls. Run with cold.py on a disposable extraction of Relay 0.6.0 only."""
import json
import time
from cold import rig, stop, PY
from pressure import send
from shared_smoke import version


with rig() as f:
    f.halt()
    stop(f.server)
    f.history("empty")
    f.start_server()
    f.clients()
    api = "/api/v1/"
    w = f.call("avi", api + "signals", dict(case="pool", event_id="source"))
    path = api + "work/" + w["id"]
    w = f.call("avi", path)
    intent = dict(**version(w), manifest=w["result"]["manifest"], event_id="old-approval")
    f.halt()
    stop(f.server)
    data = dict(database=f.dump("before"), temporal=f.history("before"))
    f.start_server()
    f.clients()
    f.call("bea", path + "/approve", intent)
    first = f.sql("select at from mock_notes")
    f.shell(PY, "multi.py", "revoke", "bea")
    assert first and f.request("bea", path)[0] == 401
    f.halt()
    stop(f.server)
    f.load("before")
    f.history("before", restore=True)
    f.start_server()
    f.clients()
    data["revoked_now_http"] = f.request("bea", path)[0]
    assert data["revoked_now_http"] == 200 and f.sql("select count(*) from mock_notes") == "0"
    f.call("bea", path + "/approve", intent)
    second = f.sql("select at from mock_notes")
    assert second and first != second
    data["same_command_commit_times"] = [first, second]
    f.halt()
    stop(f.server)
    f.history("empty", restore=True)
    f.start_server()
    f.clients()
    assert f.request(None, "/ready")[0] == 200
    current = f.call("avi", path)
    data["missing_history_http"] = send(f, "avi", "work/" + w["id"] + "/review",
        dict(**version(current), event_id="stranded", verdict="accept", seconds=9))[0]
    assert data["missing_history_http"] == 202
    time.sleep(3)
    data["pending"] = f.sql("select count(*) from requests where payload is not null and event_id='stranded'")
    assert data["pending"] == "1"
    print("RESULT " + json.dumps(data), flush=True)
