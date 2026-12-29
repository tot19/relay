# SPDX-License-Identifier: Apache-2.0
"""Check the old gap or a real accepted review and fact lifecycle on disposable services."""

import asyncio, sys, os, time, json
from pathlib import Path

ROOT = Path.cwd()
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from cold import rig
from prior_knowledge import outcome, API
from shared.config import connect_db, authenticate
from shared.authority import scoped
from relay.contracts import Problem
from relay import VERSION


async def exercise(f):
    from shared.experience import Fact, remember, recall

    pool = await connect_db()
    try:
        owner, other, viewer = [
            await authenticate(pool, f.tokens[k]) for k in ("bea", "cal", "dev")
        ]
        now = int(time.time())

        def fact(rev, n, at=now):
            return Fact("ci-1", "queue", rev, n, at, at + 600, 1, 1, "test-" + str(rev))

        async with scoped(pool, owner.team, actor=owner) as db:
            assert await remember(db, owner, fact(2, 1))
            assert not await remember(db, owner, fact(2, 1))
            assert await remember(db, owner, fact(1, 3))
            try:
                await remember(db, owner, fact(2, 0))
            except Problem as e:
                assert e.status == 409
            else:
                raise AssertionError("ambiguous event")
            assert not await db.fetchval(
                "select count(*) from memory_events where team='harbor'"
            )
        async with scoped(pool, other.team, actor=other) as db:
            assert not await recall(db, other, "ci-1", "queue", 1, 1)
            try:
                await remember(db, other, fact(2, 2))
            except Problem as e:
                assert e.status == 403
            else:
                raise AssertionError("harbor cannot publish")
            try:
                await recall(db, viewer, "ci-1", "queue", 1, 1)
            except Problem:
                pass
            else:
                raise AssertionError("identity swap")
        async with scoped(pool, viewer.team, actor=viewer) as db:
            try:
                await remember(db, viewer, fact(3, 2))
            except Problem:
                pass
            else:
                raise AssertionError("viewer wrote")
            x = await recall(db, viewer, "ci-1", "queue", 1, 1)
            assert x[0].code == 1 and x[0].revision == 2
            assert not await recall(db, viewer, "ci-1", "queue", 2, 1)
            assert not await recall(db, viewer, "ci-1", "queue", 1, 2)
        async with scoped(pool, owner.team, actor=owner) as db:
            async with db.transaction():
                await remember(db, owner, fact(3, None))
            assert not await recall(db, owner, "ci-1", "queue", 1, 1)
            assert await remember(db, owner, fact(4, 2, now - 1200))
            assert not await recall(db, owner, "ci-1", "queue", 1, 1)
            assert await remember(db, owner, fact(5, 3))
        async with scoped(pool, viewer.team, actor=viewer) as db:
            assert (await recall(db, viewer, "ci-1", "queue", 1, 1))[0].code == 3
            try:
                async with db.transaction():
                    await db.execute(
                        "DELETE FROM memory_events WHERE team=$1", viewer.team
                    )
            except Exception as e:
                assert "append only" in str(e)
            else:
                raise AssertionError("mutable ledger")
        await transfer(pool, owner, viewer, now)
        await commands(pool, owner, viewer, now)
        f.sql("REINDEX INDEX memory_lookup")
        f.sql("UPDATE members SET active=false WHERE actor='bea'")
        async with scoped(pool, viewer.team, actor=viewer) as db:
            assert not await recall(db, viewer, "ci-1", "queue", 1, 1)
        assert not f.call("dev", API + "work/" + f.current + "/knowledge")["matches"]
        print(
            "PASS append-only, actor, team, supersession, expiry, retraction, rebuild and revocation",
            flush=True,
        )
    finally:
        await pool.close()


async def transfer(pool, owner, viewer, now):
    # Only numeric episode positions transferred from MIT MERIT; no customer or refund fields.
    from shared.experience import Fact, remember, recall

    schedules = json.loads((ROOT / "bench/schedules.json").read_bytes())
    assert len(schedules) == 24
    for idx, record in enumerate(schedules):
        ci = "ci-m" + str(idx)
        plant, update, probe = record["positions"]
        for t in range(6):
            if t == plant or t == update:
                code = (record["seed"] + int(t == update)) % 4
                async with scoped(pool, owner.team, actor=owner) as db:
                    assert await remember(
                        db,
                        owner,
                        Fact(
                            ci,
                            "dns",
                            t + 1,
                            code,
                            now,
                            now + 600,
                            1,
                            1,
                            "obs-" + str(90000 + 10 * idx + t),
                        ),
                    )
            if t == probe:
                async with scoped(pool, viewer.team, actor=viewer) as db:
                    (head,) = await recall(db, viewer, ci, "dns", 1, 1)
                    assert (
                        head.revision == update + 1
                        and head.code == (record["seed"] + 1) % 4
                    )
    print("PASS 24 transferred update schedules (12 timing pairs)", flush=True)


async def commands(pool, owner, viewer, now):
    # Generate actual chronological SQL transitions and revoke under a held read lock.
    from shared.experience import Fact, remember, recall
    from hypothesis import given, settings, seed, strategies as st

    histories = []

    @seed(1237)
    @settings(max_examples=38, deadline=None, database=None)
    @given(
        st.lists(
            st.tuples(
                st.integers(1, 9),
                st.one_of(st.none(), st.integers(0, 3)),
                st.integers(1, 2),
                st.integers(1, 2),
            ),
            min_size=4,
            max_size=18,
        )
    )
    def generated(stream):
        histories.append(stream)

    generated()
    steps = 0
    for n, history in enumerate(histories):
        heads = {}
        for rev, code, policy, schema in history:
            steps += 1
            r = Fact(
                "ci-a" + str(n),
                "disk",
                rev,
                code,
                now,
                now + 600,
                policy,
                schema,
                "obs-" + str(n * 100 + rev),
            )
            old = heads.setdefault(rev, r)
            try:
                async with scoped(pool, owner.team, actor=owner) as db:
                    await remember(db, owner, r)
                assert old == r
            except Problem as e:
                assert e.status == 409 and old != r
            high = heads[max(heads)]
            expected = (
                [high]
                if high.code != None and high.policy == policy and high.schema == schema
                else []
            )
            async with scoped(pool, viewer.team, actor=viewer) as db:
                assert (
                    await recall(db, viewer, r.asset, r.topic, policy, schema)
                    == expected
                )
    assert len(histories) == 38

    async def retire():
        async with scoped(pool, owner.team, actor=owner) as db:
            await remember(
                db,
                owner,
                Fact("ci-1", "queue", 6, None, now, now + 600, 1, 1, "test-6"),
            )

    async with scoped(pool, viewer.team, actor=viewer) as db:
        assert await recall(db, viewer, "ci-1", "queue", 1, 1)
        wait = asyncio.create_task(retire())
        for _ in range(60):
            if await db.fetchval(
                "SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND NOT granted)"
            ):
                break
            await asyncio.sleep(0.025)
        else:
            raise AssertionError("did not observe the waiting writer")
        assert not wait.done()
    await asyncio.wait_for(wait, 4)
    async with scoped(pool, viewer.team, actor=viewer) as db:
        assert not await recall(db, viewer, "ci-1", "queue", 1, 1)
    async with scoped(pool, owner.team, actor=owner) as db:
        await remember(
            db, owner, Fact("ci-1", "queue", 7, 2, now, now + 600, 1, 1, "test-7")
        )
    print(
        "PASS generated commands",
        len(histories),
        steps,
        "and simultaneous retraction",
        flush=True,
    )


async def newer(f):
    from shared.experience import remember, Fact

    pool = await connect_db()
    try:
        leader = await authenticate(pool, f.tokens["liv"])
        now = int(time.time())
        async with scoped(pool, leader.team, actor=leader) as db:
            assert await remember(
                db,
                leader,
                Fact("ci-1", "queue", 8, None, now, now + 600, 1, 1, "test-8"),
            )
    finally:
        await pool.close()


def recovery(f):
    from restore import snapshot, resume, restore, capture, op

    from shared_smoke import PY

    path = f.home / "liv"
    f.shell(PY, "multi.py", "member", "atlas", "lead", "liv", "--out", path)
    f.tokens["liv"] = path.read_text().strip()
    cut, witness = snapshot(f, "ledger")
    resume(f, cut, witness)
    asyncio.run(newer(f))
    op(f, "pause")
    now = capture(f, "witness", "latest")
    restore(f, "ledger", "ledger", "ledger")
    resume(f, cut, now, denied="Catalog changed")
    print("PASS restored observation cannot undo later withdrawal", flush=True)


def main(f):
    a = outcome(f, "case-01")
    outcome(f, "case-02", "cart")
    f.current = f.call("avi", API + "signals", dict(case="pool", event_id="w"))["id"]
    anchor = API + "work/" + a + "/propose"
    g = f.call("avi", anchor, {})
    f.call("bea", API + "skills/" + g["name"] + "/1/publish", {})
    uri = API + "work/" + f.current + "/knowledge"
    original = f.call("dev", uri)
    assert original["matches"]
    exists = f.sql("select to_regclass('memory_events') is not null") == "t"
    print(
        "Observed", VERSION, "guide visible", True, "review ledger", exists, flush=True
    )
    if VERSION == "1.1.0-eval":
        assert not exists
        return
    assert (
        exists
        and f.sql("select count(*) from memory_events where kind='episode'") == "2"
    )
    assert (
        f.sql(
            "select count(*) from memory_events e where e::text like '%INJECTION-TRAP%'"
        )
        == "0"
    )
    f.halt()
    f.clients()
    assert f.call("dev", uri) == original
    f.sql("UPDATE members SET role='viewer' WHERE actor='avi'")
    assert not f.call("dev", uri)["matches"]
    f.sql("UPDATE members SET role='operator' WHERE actor='avi'")
    assert f.call("dev", uri) == original
    os.environ.update(f.env)
    asyncio.run(exercise(f))
    assert f.admin("relay_target", "select count(*) from receipts") == "2"
    print("PASS restart and no extra receipt", flush=True)


if __name__ == "__main__":
    assert __debug__
    with rig() as f:
        main(f)
        if VERSION != "1.1.0-eval":
            recovery(f)
