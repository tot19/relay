# SPDX-License-Identifier: Apache-2.0
"""Observe the missing feature on an isolated 0.8 installation before implementation."""
from cold import rig
import json
API="/api/v1/"
if __name__=="__main__":
    with rig() as lab:
        start=lab.call("avi",API+"signals",dict(case="pool",event_id="watch-prior"))
        wid=start["id"]
        doc=lab.call(None,"/openapi.json")
        rows=dict(status=start["status"],openapi=len(doc["paths"]),
            create=lab.request("avi",API+"goals",dict(work_id=wid,threshold=10,interval=10,event_id="goal-first"))[0],
            get=lab.request("dev",API+"goals/"+wid)[0],
            control=lab.request("avi",API+"goals/"+wid+"/control",dict(operation="pause",event_id="stop",version=1))[0],
            target=lab.admin("relay_target","SELECT count(*) FROM receipts"))
        print("RESULT "+json.dumps(rows))
        assert rows==dict(status="approval",openapi=18,create=404,get=404,control=404,target="0")

