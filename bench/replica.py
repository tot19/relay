# SPDX-License-Identifier: Apache-2.0
"""Test-only paired child, importing the chosen release from a private verified extraction."""

import asyncio, json, os, sys, time
from contextlib import AsyncExitStack
from pathlib import Path
from hashlib import sha256
from time import perf_counter as tick

ROOT = Path.cwd()
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from cold import rig
from prior_knowledge import API, outcome
from shared.config import connect_db, authenticate
from shared.authority import scoped
from shared.views import find
from shared.knowledge import reuse
from relay import VERSION
from relay.contracts import load_cases
from shared.provenance import NAME


def respond(**payload):
    print(
        "DATA " + json.dumps(payload, separators=(",", ":"), allow_nan=False),
        flush=True,
    )


def timed(fn, *args):
    start = tick()
    ret = fn(*args)
    return ret, round((tick() - start) * 1000, 4)


def resources(pids):
    # Sum resident pages, includes shared pages in every backend. No host-wide process scan.
    cpu = rss = 0
    for pid in set(pids) | {os.getpid()}:
        text = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        cpu += (int(text[11]) + int(text[12])) / os.sysconf("SC_CLK_TCK")
        rss += int(text[21]) * os.sysconf("SC_PAGE_SIZE")
    return cpu, rss


def observations(f):
    return json.loads(
        f.sql("""SELECT json_build_object('database',pg_database_size(datname),
        'index',(SELECT sum(pg_indexes_size(relid)) FROM pg_stat_user_tables),
        'wal',pg_wal_lsn_diff(pg_current_wal_insert_lsn(),'0/0'),
        'hit',blks_hit,'blocks',blks_read) FROM pg_stat_database WHERE datname='relay'""")
    )


def seed(f):
    before = observations(f)
    a, t1 = timed(outcome, f, "memory-a")
    b, t2 = timed(outcome, f, "memory-b", "cart")
    path = API + "work/" + a + "/propose"
    _, draft = timed(f.call, "avi", path, {})
    _, publish = timed(f.call, "bea", API + "skills/" + NAME + "/1/publish", {})
    ids = [
        f.call(who, API + "signals", dict(case="pool", event_id="memory-fresh"))["id"]
        for who in ("avi", "cal")
    ]
    assert ids[0] != ids[1]
    assert f.request("cal", API + "work/" + ids[0] + "/knowledge")[0] == 404
    assert f.request("dev", API + "work/" + ids[1] + "/knowledge")[0] == 404
    assert f.admin("relay_target", "select count(*) from receipts") == "2"
    respond(
        kind="seed",
        version=VERSION,
        fixture=sha256((ROOT / "fixtures/cases.json").read_bytes()).hexdigest(),
        ids=[a, b, *ids],
        writes_ms=[t1, t2],
        proposal_ms=draft,
        publish_ms=publish,
        before=before,
        after=observations(f),
    )
    return [a, b], ids


async def serve(f):
    os.environ.update(f.env)
    refs, ids = seed(f)
    cases = load_cases()
    pool = await connect_db()
    actors = [await authenticate(pool, f.tokens[a]) for a in ["dev", "cal"]]

    def verify(d, idx):
        matches = d["matches"]
        if idx:
            assert not matches
        else:
            (one,) = matches
            assert set(one["guide"]["bundle"]["ids"]) == set(refs)
            assert one["result"]["excess"] == 11 and "INJECTION-TRAP" not in str(d)

    async def one(idx, count=False):
        actor = actors[idx]
        queries = []
        async with scoped(pool, actor.team, actor=actor) as db:
            if count:
                db.add_query_logger(queries.append)
            try:
                w = await find(db, actor, ids[idx])
                verify(await reuse(db, actor, w, cases), idx)
                if count:
                    await asyncio.sleep(0)
            finally:
                if count:
                    db.remove_query_logger(queries.append)
        return len(queries)

    old = 0
    try:
        for msg in sys.stdin:
            size, n, rep = json.loads(msg)
            if not size:
                break
            if size != old:
                # Indexed surrounding work with no qualifying review. Never clone authority.
                await pool.close()
                f.halt()
                before = observations(f)
                _, write = timed(
                    f.sql,
                    f"""INSERT INTO work_view(team,id,version,body)
                 SELECT team,id,1,jsonb_build_object('team',team,'id',id,'version',1,
                    'status','cancelled','fixture',jsonb_build_object('category','inactive'))
                 FROM (SELECT CASE WHEN i%2=0 THEN 'atlas' ELSE 'harbor' END team,
                   'RUN-'||lpad(i::text,20,'0') id FROM generate_series({old + 1},{size}) i) x""",
                )
                f.sql("ANALYZE work_view")
                old = size
                f.shell(
                    f.pg / "pg_ctl",
                    "-D",
                    f.home / "data",
                    "-m",
                    "fast",
                    "-w",
                    "-l",
                    f.home / "postgres.log",
                    "restart",
                )
                f.clients()
                a = tick()
                pool = await connect_db()
                count = await one(0, True)
                cold = round(1000 * (tick() - a), 4)
                reads = []
                for i in range(12):
                    idx = int(i % 4 == 3)
                    result, t = timed(
                        f.call,
                        ("dev", "cal")[idx],
                        API + "work/" + ids[idx] + "/knowledge",
                    )
                    verify(result, idx)
                    reads.append([idx, t])
                respond(
                    kind="growth",
                    size=size,
                    write_ms=write,
                    connection_first_ms=cold,
                    statements=count,
                    public_get_ms=reads,
                    before=before,
                    after=observations(f),
                )
            # New client connections per pair avoid measuring a retired asyncpg backend after its query cap.
            await pool.close()
            pool = await connect_db()
            async with AsyncExitStack() as stack:
                pids = [
                    (await stack.enter_async_context(pool.acquire())).get_server_pid()
                    for _ in range(n)
                ]

            async def sample(seconds):
                start = tick()

                async def lane(i):
                    rows = []
                    # Identical predictable request prefixes per lane. Hit, hit, hit, scoped miss.
                    while (a := tick()) < start + seconds:
                        idx = int((i + len(rows)) % 4 == 3)
                        await one(idx)
                        b = tick()
                        rows.append(
                            [idx, round(1000 * (b - a), 5), int(b <= start + seconds)]
                        )
                    return rows

                return await asyncio.gather(*(lane(i) for i in range(n)))

            await sample(0.5)
            before = resources(pids)
            rows = await sample(2)
            after = resources(pids)
            respond(
                kind="window",
                size=size,
                clients=n,
                rep=rep,
                rows=rows,
                cpu_s=round(after[0] - before[0], 6),
                rss=max(after[1], before[1]),
                db=observations(f),
            )
    finally:
        await pool.close()
    assert f.admin("relay_target", "select count(*) from receipts") == "2"
    assert f.sql("SELECT count(*) FROM mock_notes") == "2"
    respond(kind="done")


if __name__ == "__main__":
    assert __debug__ and sys.flags.isolated
    with rig() as system:
        asyncio.run(serve(system))
