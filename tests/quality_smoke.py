# SPDX-License-Identifier: Apache-2.0
"""Observable release checks. Uses disposable fixtures and genuine PostgreSQL and Temporal."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
import random
from statistics import median
import sys
import tempfile
import time

from shared_smoke import System, ROOT, version

sys.path.insert(0, str(ROOT))
from relay.contracts import Problem, load_cases
from shared.api import Operations
from shared.activities import Activities
from shared.commands import normalize
from shared.config import authenticate, connect_db, connect_temporal
from shared.authority import scoped
from relay.contracts import fingerprint
from shared.probe_store import admit, cancel

SEED = 411823
API = "/api/v1/"
CHECKS = {}
OBS = {}


def check(label, condition):
    if label in CHECKS:
        raise RuntimeError("Duplicate assertion")
    CHECKS[label] = bool(condition)
    print("PASS" if condition else "FAIL", label, flush=True)


async def forbidden(f):
    try:
        await f
    except Problem as e:
        return e.status in (401, 403, 404)
    return False


async def boundaries(s):
    os.environ.update(s.env)
    pool = await connect_db()
    ops = Operations()
    ops.pool = pool
    call = s.call
    try:
        who = {k: await authenticate(pool, v) for k, v in s.tokens.items()}
        task = {"incident": "TWIN", "case": "pool", "event_id": "same-id"}
        left, right = [call(a, API + "signals", task) for a in ("avi", "cal")]
        wid = left["id"]
        path = API + "work/" + wid
        w = call("avi", path)
        check(
            "same incident and event ID isolated",
            wid != right["id"] and len(call("cal", API + "board")["work"]) == 1,
        )
        check(
            "foreign resource reads hidden",
            all(
                s.request("cal", path + suffix)[0] == 404
                for suffix in (
                    "",
                    "/status",
                    "/evidence/1/metric",
                    "/evidence/1/change",
                    "/evidence/1/ticket",
                )
            ),
        )
        check(
            "foreign updates denied",
            all(
                s.request("cal", path + "/" + action, body)[0] in {403, 404}
                for action, body in (
                    ("propose", {}),
                    ("approve", dict(**version(w), event_id="other", manifest=w["result"]["manifest"])),
                    ("review", dict(**version(w), event_id="other", verdict="accept", seconds=1)),
                    ("retry", dict(**version(w), event_id="other")),
                    ("cancel", dict(**version(w), event_id="other", reason="invalid")),
                )
            ),
        )
        report = call("avi", API + "eval", {"trials": 1})
        check("foreign evaluation hidden", s.request("cal", API + "eval/" + str(report["id"]))[0] == 404)
        # Two barriers. Hold the exact principal after admission auth and before operation dispatch.
        claim = await admit(pool, who["bea"], wid, w["result"]["attempt_id"], {"effective": "f" * 64})
        s.sql("UPDATE members SET active=false WHERE actor='avi'")
        check(
            "revoked preauthenticated board", await forbidden(ops.call(who["avi"], "GET", ["board"], {}))
        )
        count = s.sql("SELECT count(*) FROM eval_runs")
        check(
            "revoked preauthenticated eval",
            await forbidden(ops.call(who["avi"], "POST", ["eval"], {}))
            and count == s.sql("SELECT count(*) FROM eval_runs"),
        )
        check(
            "revoked diagnostic cancellation",
            await forbidden(cancel(pool, who["avi"], wid, claim["attempt"])),
        )
        s.sql("UPDATE members SET active=true,role='viewer' WHERE actor='avi'")
        check("stale elevated role", await forbidden(ops.call(who["avi"], "POST", ["eval"], {})))
        s.sql("UPDATE members SET role='operator' WHERE actor='avi'")
        await cancel(pool, who["avi"], wid, claim["attempt"])
        intent = dict(**version(w), event_id="exact", manifest=w["result"]["manifest"])
        cmd = normalize(who["bea"], "approve", wid, intent, load_cases())
        ok = call("bea", path + "/approve", intent)
        # Exercise the exact activity recovery branch after actor revocation.
        s.sql("UPDATE members SET active=false WHERE actor='bea'")
        target = Activities(pool)
        exact = await target.commit_note(cmd, w)
        check(
            "same committed receipt after revocation",
            exact.get("reconciled") and len(call("avi", path)["notes"]) == 1,
        )
        for field, value in dict(
            team="harbor", id=right["id"], version=99, action="steer", digest="bad"
        ).items():
            changed = await target.commit_note(dict(cmd, **{field: value}), w)
            check("reconciliation rejects changed " + field, not changed["ok"])
        changed = dict(cmd, role="operator")
        changed["digest"] = fingerprint({k: v for k, v in changed.items() if k != "digest"})
        check(
            "valid new digest cannot impersonate old receipt",
            not (await target.commit_note(changed, w))["ok"],
        )
        check("one target row after all retries", s.sql("SELECT count(*) FROM mock_notes") == "1")
        s.sql("UPDATE members SET active=true WHERE actor='bea'")
        call(
            "avi", path + "/review", dict(**version(ok), event_id="close", seconds=21, verdict="accept")
        )
        check("post-close identical receipt", call("bea", path + "/approve", intent)["duplicate"])
        check("post-close actor change denied", s.request("avi", path + "/approve", intent)[0] == 403)
        other = call("avi", API + "signals", dict(task, incident="PAIR", event_id="pair"))
        otherpath = API + "work/" + other["id"]
        proposal = call("avi", otherpath)
        approved = call(
            "bea",
            otherpath + "/approve",
            dict(**version(other), event_id="pair-approve", manifest=proposal["result"]["manifest"]),
        )
        call(
            "avi",
            otherpath + "/review",
            dict(**version(approved), event_id="pair-close", seconds=20, verdict="accept"),
        )
        skill = call("avi", path + "/propose", {})
        check(
            "foreign skill invisible and unpublishable",
            not call("cal", API + "board")["skills"]
            and s.request("cal", API + "skills/" + skill["name"] + "/1/publish", {})[0] == 403,
        )
        tables = (
            "work_view",
            "journal",
            "snapshots",
            "requests",
            "mock_notes",
            "eval_runs",
            "skill_catalog",
            "probe_grants",
            "probe_audit",
        )
        async with pool.acquire() as db:
            check(
                "database role cannot bypass RLS",
                not await db.fetchval(
                    "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user"
                ),
            )

            async def counts():
                return [await db.fetchval("SELECT count(*) FROM " + table) for table in tables]

            check("no default tenant visible", not any(await counts()))
            async with db.transaction():
                await db.execute("SELECT set_config('relay.team','atlas',true)")
                check("positive tenant controls populated", all(await counts()))
            async with db.transaction():
                await db.execute("SELECT set_config('relay.team','harbor',true)")
                visible = await counts()
                check("no foreign reads without WHERE", visible == [1, 2, 3, 1, 0, 0, 0, 0, 0])
                tag = await db.execute("UPDATE skill_catalog SET stage=stage WHERE team='atlas'")
                check("foreign SQL update touches no rows", tag == "UPDATE 0")
            check("tenant setting expires on the same connection", not any(await counts()))
        check(
            "version supplied for missing work rejected",
            s.request(
                "avi", API + "signals", dict(task, incident="NEVER", version=999, event_id="missing")
            )[0]
            == 409,
        )
        # A real competing UPDATE must be blocked by the read's membership lock.
        async with pool.acquire() as other:
            async with scoped(pool, "atlas", actor=who["dev"]) as reader:
                pid = await other.fetchval("SELECT pg_backend_pid()")
                change = asyncio.create_task(
                    other.execute("UPDATE members SET active=false WHERE actor='dev'")
                )
                blocked = False
                for _ in range(100):
                    if await reader.fetchval("SELECT pg_backend_pid() = ANY(pg_blocking_pids($1))", pid):
                        blocked = True
                        break
                    await asyncio.sleep(0.01)
                check(
                    "authorized read locks membership through transaction", blocked and not change.done()
                )
            check(
                "revocation resumes at transaction exit", await asyncio.wait_for(change, 3) == "UPDATE 1"
            )
            check(
                "next read sees revocation", await forbidden(ops.call(who["dev"], "GET", ["board"], {}))
            )
            await other.execute("UPDATE members SET active=true WHERE actor='dev'")
        real = await connect_temporal()

        class FaultTransport:
            replies = 0

            async def execute_update_with_start_workflow(self, *args, **kwargs):
                if self.replies == 0:
                    await real.execute_update_with_start_workflow(*args, **kwargs)
                self.replies += 1
                raise TimeoutError("synthetic transport loss")

        fault = ops.client = FaultTransport()
        post = {"case": "pool", "event_id": "after-rpc", "incident": "UNCERTAIN"}
        resolved = await ops.call(who["avi"], "POST", ["signals"], post)
        retry = call("avi", API + "signals", post)
        check(
            "lost response after Temporal success returns durable receipt",
            fault.replies == 1 and retry["duplicate"] and retry["id"] == resolved["id"],
        )
        post = dict(post, event_id="before-rpc", incident="OUTAGE")
        try:
            await ops.call(who["avi"], "POST", ["signals"], post)
        except Problem as e:
            check("unconfirmed delivery returns pending", e.status == 503)
        else:
            check("unconfirmed delivery returns pending", False)
        delivered = call("avi", API + "signals", post)
        check(
            "same event redelivery recovers unconfirmed command",
            fault.replies == 2
            and len(call("avi", API + "work/" + delivered["id"])["history"]) == 2
            and call("avi", API + "signals", post)["duplicate"],
        )
    finally:
        await pool.close()


def storm(s):
    origin = dict(case="pool", incident="STORM", seq=8, event_id="storm")

    def post(cmd):
        return s.request("avi", API + "signals", cmd)

    with ThreadPoolExecutor(max_workers=6) as threads:
        replies = list(threads.map(post, [origin] * 12))
        ids = {r.get("id") for code, r in replies}
        check(
            "concurrent duplicates share one work",
            all(code == 200 for code, _ in replies) and len(ids) == 1,
        )
        path = API + "work/" + replies[0][1]["id"]
        first = s.call("avi", path)
        check(
            "one inspection for 12 deliveries",
            len(first["history"]) == 2 and len(first["artifacts"]) == 3,
        )
        seq = [1, 7, 20, 4, 8, 12, 9, 6, 15, 3, 19, 5] * 2
        random.Random(SEED).shuffle(seq)
        delivered = list(
            threads.map(post, [dict(origin, seq=n, event_id="storm-" + str(n)) for n in seq])
        )
        after = s.call("avi", path)
        check(
            "shuffled signal high-water mark",
            all(c == 200 for c, r in delivered)
            and after["rev"] == 20
            and sum(e["kind"] == "signal" for e in after["history"]) == len(after["artifacts"]) // 3,
        )
        stale = dict(**version(first), event_id="stale", manifest=first["result"]["manifest"])
        check(
            "stale ordering cannot authorize a note",
            s.request("bea", path + "/approve", stale)[0] == 409 and not s.call("bea", path)["notes"],
        )
        flood = list(threads.map(post, [dict(origin, seq=2, event_id=f"load-{i}") for i in range(62)]))
        group = {k: sum(code == k for code, _ in flood) for k in (200, 429)}
        check("event budget with explicit overload", group[429] > 0 and sum(group.values()) == 62)
        last = s.call("avi", path)
        check(
            "storm receipts stay bounded",
            int(s.sql("SELECT count(*) FROM requests WHERE work_id='" + first["id"] + "'")) <= 64,
        )
        check("duplicate still resolves at limit", post(origin)[1].get("duplicate"))
        final = s.call(
            "avi", path + "/cancel", dict(**version(last), event_id="stop", reason="end test")
        )
        check(
            "close path reserved under overload",
            final["status"] == "cancelled" and not s.call("avi", path)["notes"],
        )
        return {
            "duplicate_clients": 6,
            "duplicate_posts": 12,
            "sequences": seq,
            "load": group,
            "version": last["version"],
        }


def benchmark(s):
    batches = []
    rng = random.Random(SEED)
    for batch in range(3):
        cases = [rng.choice(["pool", "cart", "old"]) for i in range(12)]

        def send(i):
            start = time.perf_counter_ns()
            reply = s.call("avi", API + "signals", dict(case=cases[i], event_id=f"perf-{batch}-{i}"))
            duration = (time.perf_counter_ns() - start) / 1e6
            return reply["id"], duration

        with ThreadPoolExecutor(max_workers=4) as ex:
            start = time.perf_counter_ns()
            results = list(ex.map(send, range(len(cases))))
            elapsed = (time.perf_counter_ns() - start) / 1e9
        ids = {wid for wid, _ in results}
        check(
            "benchmark readback " + str(batch),
            len(ids) == 12
            and all(len(s.call("dev", API + "work/" + wid)["artifacts"]) == 3 for wid in ids),
        )
        values = [round(t, 3) for _, t in results]
        batches.append(
            dict(
                cases=cases,
                latency_ms=values,
                p50_ms=median(values),
                p95_ms=sorted(values)[-1],
                elapsed_s=round(elapsed, 5),
                outcomes_per_s=round(len(ids) / elapsed, 3),
            )
        )
    return dict(seed=SEED, concurrency=4, rounds=batches)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root, ExitStack() as stack:
        system = System(Path(root), stack)
        system.start()
        asyncio.run(boundaries(system))
        OBS["storm"] = storm(system)
        OBS["benchmark"] = benchmark(system)
    print("RESULT " + json.dumps(dict(checks=CHECKS, **OBS), sort_keys=True), flush=True)
    if not all(CHECKS.values()):
        raise SystemExit("Failed checks: " + ", ".join(k for k, v in CHECKS.items() if not v))
