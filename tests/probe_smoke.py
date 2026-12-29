# SPDX-License-Identifier: Apache-2.0
"""Real app, Temporal and PostgreSQL. The OpenShell driver alone is a TEST DOUBLE."""

import asyncio
from contextlib import ExitStack
import json
import logging
import os
from pathlib import Path
import sys
import tempfile

from shared_smoke import ROOT, System, version

sys.path.insert(0, str(ROOT))
from relay.contracts import Problem  # noqa: E402
from sandbox import worker  # noqa: E402
from shared.authority import scoped  # noqa: E402
from shared.config import authenticate, connect_db, connect_temporal  # noqa: E402
from shared.openshell import sha  # noqa: E402
from shared.probe_activity import DiagnosticActivities  # noqa: E402
from shared.probe_store import admit, dispatch, cancel, receipt  # noqa: E402


class FakeGateway:
    """A test double that never starts a process or contacts a real gateway."""

    profile = {
        "gateway": "fake",
        "workspace": "test-atlas",
        "effective": "a" * 64,
        "image": "test-only",
        "policy": "test",
    }

    def __init__(self):
        self.reset()

    def reset(self, mode="normal"):
        self.mode = mode
        self.live = {}
        self.created = self.executed = self.deleted = 0
        self.running = asyncio.Event()

    async def find(self, c):
        return self.live.get(c["name"])

    async def create(self, c):
        self.created += 1
        if self.mode == "uncertain":
            raise Problem("Lost create acknowledgement", 503)
        self.live[c["name"]] = {"id": "original", "phase": "Ready"}
        if self.mode == "lost-create":
            raise Problem("Lost create acknowledgement", 503)

    async def verify(self, c):
        return "wrong" if self.mode == "drift" else self.profile["effective"]

    async def run_probe(self, c, payload):
        self.executed += 1
        doc = json.loads(payload)
        assert doc["team"] == "atlas" and doc["work"] == c["work"] and doc["attempt"] == c["attempt"]
        assert list(sorted(doc)) == ["attempt", "evidence", "fixture", "revision", "team", "work"]
        assert sha(payload) == c["input_sha"] and b"token" not in payload
        self.running.set()
        if self.mode == "pending":
            await asyncio.sleep(20)
        if self.mode == "lost-exec":
            raise Problem("Lost execution acknowledgement", 503)
        return sha(b"RELAY_PROBE_OK " + sha(payload).encode())

    async def delete(self, c):
        self.deleted += 1
        self.live.pop(c["name"])
        if self.mode == "lost-delete":
            raise Problem("Lost removal acknowledgement", 503)


async def denied(fn):
    try:
        await fn
    except Problem as exc:
        assert exc.status in (403, 404, 409)
    else:
        raise AssertionError("Expected access denial")


async def exercise(s):
    os.environ.update(s.env)
    db = await connect_db()
    client = await connect_temporal()
    gateway = FakeGateway()
    p = {name: await authenticate(db, token) for name, token in s.tokens.items()}
    acts = DiagnosticActivities(db, gateway)

    async def alter(sql, key):
        async with scoped(db, "atlas") as conn:
            await conn.execute(sql, key)

    async def case(key="pool"):
        result = await asyncio.to_thread(s.call, "avi", "/api/signals", {"case": key})
        w = await asyncio.to_thread(s.call, "bea", "/api/work/" + result["id"])
        return w, w["result"]["attempt_id"]

    async def request(mode):
        gateway.reset(mode)
        w, t = await case()
        ref = await admit(db, p["bea"], w["id"], t, gateway.profile)
        return w, ref

    async def result(ref):
        return await asyncio.wait_for((await dispatch(client, ref)).result(), 40)

    try:
        async with worker(client, db, gateway):
            w, ref = await request("normal")
            for name in ("avi", "dev", "cal"):
                await denied(admit(db, p[name], w["id"], ref["attempt"], gateway.profile))
            await denied(cancel(db, p["cal"], w["id"], ref["attempt"]))
            await denied(receipt(db, dict(ref, digest="bad")))
            await denied(admit(db, p["bea"], w["id"], "TRY-stale", gateway.profile))
            wrong, t = await case("cart")
            await denied(admit(db, p["bea"], wrong["id"], t, gateway.profile))
            assert ref == await admit(db, p["bea"], w["id"], ref["attempt"], gateway.profile)
            a, b = await asyncio.gather(result(ref), result(ref))
            assert a == b == {"result": "passed", "cleanup": "removed"}, (a, b)
            assert await acts.cleanup(ref) == "removed"
            assert (gateway.created, gateway.executed, gateway.deleted) == (1, 1, 1)
            show = s.call("avi", "/api/work/" + w["id"])
            assert show["probes"][0]["clean"] and not show["notes"]
            print(
                "PASS duplicate dispatch, exact work/attempt, actor, foreign tenant, input binding and cleanup",
                flush=True,
            )

            for mode, outcome in (
                ("lost-create", "passed"),
                ("lost-delete", "passed"),
                ("lost-exec", "blocked"),
                ("drift", "blocked"),
            ):
                w, ref = await request(mode)
                answer = await result(ref)
                assert answer == {"result": outcome, "cleanup": "removed"}, (mode, answer)
                assert (gateway.created, gateway.executed, gateway.deleted) == (
                    1,
                    0 if mode == "drift" else 1,
                    1,
                )
            print("PASS lost create, exec and delete acknowledgements and policy drift", flush=True)

            w, ref = await request("uncertain")
            assert (await result(ref)) == {"result": "failed", "cleanup": "reconcile-required"}
            pending = await receipt(db, ref)
            assert not pending["clean"] and pending["revoked_by"]
            assert (gateway.created, gateway.executed, gateway.deleted) == (1, 0, 0)
            gateway.live[pending["claim"]["name"]] = {"id": "late"}
            assert await acts.cleanup(ref) == "removed"
            assert await acts.cleanup(ref) == "removed" and gateway.deleted == 1
            print(
                "PASS unconfirmed create remains visible until late receipt and reconciliation",
                flush=True,
            )

            for mode in ("expire", "tamper"):
                w, ref = await request("normal")
                if mode == "expire":
                    await alter(
                        "UPDATE probe_grants SET expires=clock_timestamp() WHERE attempt=$1",
                        ref["attempt"],
                    )
                else:
                    await alter("UPDATE snapshots SET digest='changed' WHERE work_id=$1", ref["work"])
                assert (await result(ref)) == {"result": "blocked", "cleanup": "unused"}
                assert gateway.created == 0
            for mode in ("cancel", "work-cancel", "revoke"):
                w, ref = await request("pending")
                handle = await dispatch(client, ref)
                await asyncio.wait_for(gateway.running.wait(), 15)
                if mode == "cancel":
                    await cancel(db, p["avi"], w["id"], ref["attempt"])
                elif mode == "work-cancel":
                    await asyncio.to_thread(
                        s.call,
                        "avi",
                        "/api/work/" + w["id"] + "/cancel",
                        {**version(w), "reason": "Check cancellation"},
                    )
                else:
                    await asyncio.to_thread(s.shell, sys.executable, "multi.py", "revoke", "bea")
                assert await asyncio.wait_for(handle.result(), 16) == {
                    "result": "blocked",
                    "cleanup": "removed",
                }
                assert gateway.deleted == 1 and not gateway.live
            print(
                "PASS expiry, evidence integrity, diagnostic cancellation, work cancellation and live revocation",
                flush=True,
            )
            # Simulate a late gateway reply after an abandoned create. Cleanup can run after revocation.
            c = (await receipt(db, ref))["claim"]
            await alter(
                "UPDATE probe_grants SET clean=false,cleanup=NULL,resource='original' WHERE attempt=$1",
                ref["attempt"],
            )
            gateway.live[c["name"]] = {"id": "replacement"}
            await denied(acts.cleanup(ref))
            assert gateway.deleted == 1
            gateway.live[c["name"]] = {"id": "original"}
            assert await acts.cleanup(ref) == "removed" and await acts.cleanup(ref) == "removed"
            assert gateway.deleted == 2
            print("PASS replacement ID refused, operator reconciliation and repeat cleanup", flush=True)
    finally:
        await db.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.ERROR)
    with tempfile.TemporaryDirectory(prefix="relay-probe-") as temp, ExitStack() as stack:
        system = System(Path(temp), stack)
        system.start()
        print("OpenShell TEST DOUBLE only. Real PostgreSQL and Temporal.", flush=True)
        asyncio.run(exercise(system))
