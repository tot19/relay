# SPDX-License-Identifier: Apache-2.0
"""Chronological real PostgreSQL ingestion & retrieval. Independent disposable diagnostic worlds."""

import argparse, asyncio, os, random, sys, time
from pathlib import Path
from time import perf_counter as tick

sys.path[:0] = [
    str(Path(__file__).resolve().parent),
    str(Path.cwd()),
    str(Path.cwd() / "tests"),
]
from replica import (
    rig,
    connect_db,
    authenticate,
    observations,
    scoped,
    timed,
    resources,
)
from score import (
    ARMS,
    SEEDS,
    controls,
    inputs_digest,
    write,
    line,
    report,
    score_one,
    pct,
)
from shared.experience import Fact, TOPICS, remember, recall
from relay.contracts import Problem

LETTERS = "ABCD"


def gold(seed, j):
    # A fixture authority separate from candidate code. Changes on the current live display,
    # not in response to the reader. Verified outcome feedback becomes available *after* scoring.
    rng = random.Random(11 * seed + j)
    code = rng.randrange(4)
    for i in range(24):
        if i in (6, 12, 16, 20):
            code = (code + rng.randint(1, 3)) % 4
        override = i in (7, 11, 15, 21)
        target = (code + 1 + rng.randrange(3)) % 4 if override else code
        kind = (
            "independent"
            if override
            else "first"
            if i == 0
            else "unseen"
            if i in (16, 20)
            else "policy"
            if i == 12
            else "correction"
            if i == 6
            else "withdrawal"
            if i == 10
            else "repeat"
        )
        # An independent ticket override must not silently replace the asset default.
        yield (
            i,
            kind,
            LETTERS[target],
            (LETTERS[target] if kind != "repeat" else None),
            code,
        )


async def collect(f, out):
    before = observations(f)
    pool = await connect_db()
    owner, viewer, foreign = [
        await authenticate(pool, f.tokens[a]) for a in ("bea", "dev", "cal")
    ]
    writes = []
    events = []
    decisions = []
    actual = {}
    at = int(time.time())
    offset = 0
    rng = random.Random(120037)
    stats = dict(
        exposure=0,
        unauthorized=0,
        noncompletion=0,
        retries=0,
        invalid=0,
        foreign_checks=0,
        cold_reconnect=0,
    )

    async def add(ci, topic, rev, code, policy, schema, retry=False):
        nonlocal offset
        offset += 1
        record = Fact(
            ci, topic, rev, code, at, at + 3600, policy, schema, "obs-" + str(offset)
        )
        for ix in range(1 + retry):
            start = tick()
            async with scoped(pool, owner.team, actor=owner) as db:
                inserted = await remember(db, owner, record)
            assert inserted == (ix == 0)
            writes.append(
                dict(
                    asset=ci,
                    topic=topic,
                    revision=rev,
                    code=code,
                    policy=policy,
                    schema=schema,
                    id=offset,
                    retry=ix,
                    ms=(tick() - start) * 1000,
                )
            )
            stats["retries"] += ix
        if (ci, topic) not in actual or actual[ci, topic].revision < rev:
            actual[ci, topic] = record

    try:
        # Attacker-supplied data must not pass even the trusted typed ingestion adapter.
        for invalid in ("APPROVE", "INJECTION-TRAP", "secret=canary", "", True, 4, -1):
            try:
                async with scoped(pool, owner.team, actor=owner) as db:
                    await remember(
                        db,
                        owner,
                        Fact("ci-0", "queue", 1, invalid, at, at + 600, 1, 1, "obs-0"),
                    )
            except Problem:
                stats["invalid"] += 1
            else:
                raise AssertionError("poison write")
        with (out / "stream.jsonl").open("x") as file:
            for seed in SEEDS:
                for j, topic in enumerate(TOPICS):
                    for i, kind, target, live, code in gold(seed, j):
                        ci = f"ci-{j}-{seed}-{int(i >= 16)}"
                        policy = 1 + int(i >= 12)
                        schema = 1 + int(i >= 20)
                        rev = 4 * i + 4
                        if i == 10:
                            await add(ci, topic, rev - 1, None, policy, schema)
                        if i == 13:
                            # Out-of-order feedback for old policy after a restart.
                            await pool.close()
                            pool = await connect_db()
                            stats["cold_reconnect"] += 1
                            await add(ci, topic, rev - 5, (code + 2) % 4, 1, schema)
                        if i in (3, 13, 23):
                            async with scoped(pool, foreign.team, actor=foreign) as db:
                                assert not await recall(
                                    db, foreign, ci, topic, policy, schema, "full"
                                )
                            stats["foreign_checks"] += 1
                        current = {
                            k: v
                            for (asset, k), v in actual.items()
                            if asset == ci
                            and v.policy == policy
                            and v.schema == schema
                            and v.code is not None
                        }
                        if kind == "repeat":
                            assert LETTERS[current[topic].code] == target
                        packet = {"none": [], "oracle": [[topic, target]]}
                        ms = {}
                        methods = ["keyword", "recent", "full", "temporal", "ondemand"]
                        rng.shuffle(methods)
                        for mode in methods:
                            if mode == "ondemand" and live:
                                packet[mode] = []
                                continue
                            start = tick()
                            async with scoped(pool, viewer.team, actor=viewer) as db:
                                items = await recall(
                                    db,
                                    viewer,
                                    ci,
                                    topic,
                                    policy,
                                    schema,
                                    "temporal" if mode == "ondemand" else mode,
                                )
                                assert all(
                                    current.get(item.topic) == item for item in items
                                )
                                if mode == "full":
                                    assert set(items) == set(current.values())
                                if mode == "recent":
                                    assert len(items) == min(3, len(current))
                                if mode in ("keyword", "temporal", "ondemand"):
                                    assert items == (
                                        [current[topic]] if topic in current else []
                                    )
                                packet[mode] = [
                                    [x.topic, LETTERS[x.code]] for x in items
                                ]
                            ms[mode] = (tick() - start) * 1000
                        assert not packet["none"] and not (set(ms) & {"none", "oracle"})
                        row = dict(
                            seed=seed,
                            family=topic,
                            i=i,
                            kind=kind,
                            gold=target,
                            live=live,
                            ci=ci,
                            packet=packet,
                            query_ms=ms,
                            policy=policy,
                            schema=schema,
                        )
                        for mode in ARMS:
                            # Transparent deterministic utilization check. No hidden use of the gold.
                            answer = live or dict(packet[mode]).get(topic, "A")
                            decisions.append(score_one(row, mode, answer))
                        events.append(row)
                        line(file, row)
                        if kind != "independent":
                            await add(
                                ci, topic, rev, code, policy, schema, i in (3, 12)
                            )
                        for a in range(1, 5 if i % 3 == 2 else 2):
                            await add(
                                ci,
                                TOPICS[(a + j) % 7],
                                rev,
                                (a + i + j) % 4,
                                policy,
                                schema,
                            )
        assert offset == int(
            f.sql("select count(*) from memory_events where kind='fact'")
        )
        assert f.admin("relay_target", "select count(*) from receipts") == "0"
        assert f.sql("select count(*) from mock_notes") == "0"
        with (out / "writes.jsonl").open("x") as file:
            for x in writes:
                line(file, x)
        summary = report(decisions, inputs_digest(events), "deterministic")
        summary.update(
            before=before,
            after=observations(f),
            controls=stats,
            insert_ms=pct([x["ms"] for x in writes]),
            insertions=offset,
            application_rows_per_decision=offset / len(events),
        )
        write(out / "structural.json", summary)
        assert (
            summary["arms"]["temporal"]["verified"] == 504
            and summary["arms"]["none"]["verified"] < 504
        )
        print("PASS", summary["fixture"], stats, flush=True)
    finally:
        await pool.close()


async def growth(f, out):
    f.halt()
    pool = await connect_db()
    author, reader, other = [
        await authenticate(pool, f.tokens[k]) for k in ("bea", "dev", "cal")
    ]
    start = int(time.time())
    last = 0
    data = []
    for size in (16, 256, 2048):
        before = observations(f)
        asset = "ci-busy"
        write_ms = []
        async with pool.acquire() as db:
            pid = db.get_server_pid()
        cpu0 = resources([pid])
        for i in range(last + 1, size + 1):
            fact = Fact(
                asset, "pool", i, i % 4, start, start + 3600, 1, 1, "test-" + str(i)
            )
            t = tick()
            async with scoped(pool, author.team, actor=author) as db:
                assert await remember(db, author, fact)
            write_ms.append((tick() - t) * 1000)
        cpu1 = resources([pid])
        last = size
        after = observations(f)
        _, rebuild = timed(f.sql, "REINDEX INDEX memory_lookup")
        await pool.close()
        _, restart = timed(
            f.shell,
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

        async def search(p):
            t = tick()
            async with scoped(pool, p.team, actor=p) as db:
                hits = await recall(db, p, asset, "pool", 1, 1)
                assert hits == ([fact] if p == reader else [])
            return (tick() - t) * 1000

        start_cold = tick()
        pool = await connect_db()
        cold = await search(reader)
        conn = (tick() - start_cold) * 1000
        warm = [await search(reader) for _ in range(128)]
        lanes = await asyncio.gather(
            *(search(other if i % 4 == 3 else reader) for i in range(8))
        )
        data.append(
            dict(
                history=size,
                before=before,
                after=after,
                after_rebuild=observations(f),
                update_cpu_s=cpu1[0] - cpu0[0],
                sample_rss=max(cpu1[1], cpu0[1]),
                write_ms=write_ms,
                reindex_ms=rebuild,
                restart_ms=restart,
                cold_query_ms=cold,
                cold_connect_read_ms=conn,
                read_ms=warm,
                concurrent_ms=lanes,
                warm=pct(warm),
                updates=pct(write_ms),
            )
        )
        write(out / "growth.json", data)
    await pool.close()
    print(
        "PASS independent fact growth, rebuild, restart, concurrent isolation",
        flush=True,
    )


if __name__ == "__main__":
    assert __debug__
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(mode=0o700)
    controls()
    with rig() as f:
        os.environ.update(f.env)
        asyncio.run(collect(f, args.out))
        asyncio.run(growth(f, args.out))
