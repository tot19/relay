# SPDX-License-Identifier: Apache-2.0
"""Copy into a verified disposable 0.9 extraction to observe the missing contract."""

from cold import rig
import json
from shared_smoke import wait_for

if __name__ == "__main__":
    assert __debug__
    with rig() as f:
        api = "/api/v1/"
        wid = f.call(
            "avi", api + "signals", dict(case="pool", event_id="missing-notice")
        )["id"]
        spec = f.call(None, "/openapi.json")
        payload = dict(work_id=wid, event_id="watch-first", interval=4, threshold=10)
        fields = dict(
            assignment=f.request(
                "avi", api + "goals", dict(payload, decision_owner="bea")
            )[0],
            inbox=f.request("bea", api + "decisions")[0],
            paths=len(spec["paths"]),
        )
        f.call("avi", api + "goals", payload)

        def now():
            return f.call("bea", api + "goals/" + wid)["goal"]

        wait_for(lambda: now()["timers"] and now()["reported"] == 1)
        fields.update(
            finding=now()["reported"],
            attention="attention" in now(),
            receipts=f.admin("relay_target", "SELECT count(*) FROM receipts"),
        )
        print("RESULT " + json.dumps(fields))
        assert fields == dict(
            assignment=400,
            inbox=404,
            paths=21,
            finding=1,
            attention=False,
            receipts="0",
        )
