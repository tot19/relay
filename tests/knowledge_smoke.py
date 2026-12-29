# SPDX-License-Identifier: Apache-2.0
"""Exercise the public entry points and the worker/authority boundary on disposable real services."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
import sys
import json
from cold import rig
from prior_knowledge import API, outcome
from shared_smoke import version, PY, ROOT

sys.path.insert(0, str(ROOT))
from knowledge_eval import evaluate
from relay.contracts import fingerprint, load_cases, Problem
from shared.api import Operations
from shared.authority import scoped
from shared.config import connect_db, authenticate
from shared.views import find
from shared.knowledge import reuse
from shared.provenance import NAME
from restore import snapshot, op, capture, resume, restore, LOG

CHECKS = []


def ok(tag, condition):
    assert condition, tag
    CHECKS.append(tag)
    print("PASS", tag, flush=True)


def member(f, actor, role):
    path = f.home / actor
    f.shell(PY, "multi.py", "member", "atlas", role, actor, "--out", path)
    f.tokens[actor] = path.read_text().strip()


def effects(f):
    return f.admin("relay_target", "SELECT count(*) FROM receipts")


def evidence(f, wid):
    path = API + "work/" + wid
    w = f.call("dev", path)
    return fingerprint(
        {
            k: f.call("dev", path + "/evidence/" + str(w["rev"]) + "/" + k)["body"]
            for k in ("ticket", "metric", "change")
        }
    )


def skill(i, action="publish"):
    return f"{API}skills/{NAME}/{i}/{action}"


def hint(f, wid):
    return f.call("dev", API + "work/" + wid + "/knowledge")["matches"]


async def race(f, pool, wid):
    p = await authenticate(pool, f.tokens["dev"])
    async with scoped(pool, p.team, actor=p) as db:
        w = await find(db, p, wid)
        assert (await reuse(db, p, w, load_cases()))["matches"]
        update = asyncio.create_task(
            asyncio.to_thread(f.sql, "UPDATE members SET active=false WHERE actor='ren'")
        )
        for _ in range(80):
            if (
                f.sql(
                    "SELECT count(*) FROM pg_stat_activity WHERE query LIKE 'UPDATE members SET active=false%' AND wait_event_type='Lock'"
                )
                == "1"
            ):
                break
            await asyncio.sleep(0.04)
        else:
            raise AssertionError("No observable membership lock wait")
        ok("reviewer revoke waits for the scoped read", not update.done())
    await asyncio.wait_for(update, 10)
    async with scoped(pool, p.team, actor=p) as db:
        ok(
            "stale work object conveys no authority",
            not (await reuse(db, p, w, load_cases()))["matches"],
        )
    assert not hint(f, wid)
    f.sql("UPDATE members SET active=true,role='viewer' WHERE actor='ren'")
    ok("role change refuses prior evidence", not hint(f, wid))
    f.sql("UPDATE members SET role='operator' WHERE actor='ren'")
    assert hint(f, wid)
    # Capture an authenticated caller before dispatch, then revoke that caller.
    ops = Operations()
    ops.pool = pool
    f.sql("UPDATE members SET active=false WHERE actor='dev'")
    try:
        await ops.call(p, "GET", ["work", wid, "knowledge"], {})
    except Problem as exc:
        ok("preauthenticated client rejected", exc.status == 403)
    else:
        raise AssertionError("stale caller")
    f.sql("UPDATE members SET active=true WHERE actor='dev'")


def browser(f, wid):
    from playwright.sync_api import sync_playwright, expect

    with sync_playwright() as pw:
        app = pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"], headless=True)
        for width in [390, 1280]:
            page = app.new_page(viewport={"width": width, "height": 860})
            page.set_default_timeout(9000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            url = f"http://127.0.0.1:{f.api_port}/#/atlas/"
            page.goto(url + "inbox/" + wid)
            page.locator('[name="token"]').fill(f.tokens["dev"])
            page.locator("#signin button").click()
            expect(page.locator("#identity")).to_contain_text("dev")
            page.goto(url + "inbox/" + wid)
            expect(page.locator("[data-knowledge]")).to_contain_text("percentage points")
            assert not page.locator('[data-act="approve"]').count()
            page.goto(url + "skills")
            expect(page.locator("[data-proof]")).to_contain_text("margin-check/1")
            assert not errors and page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            assert not page.locator('[data-act="retire"]').count()
            page.close()
        app.close()
        ok("browser displays proof and margin at 390 and 1280", True)


def accepted(f):
    member(f, "ren", "operator")
    member(f, "liv", "lead")
    src = outcome(f, "original-a", reviewer="ren")
    path = API + "work/" + src
    f.call("avi", path + "/propose", {}, 409)
    other = outcome(f, "original-b", "cart", reviewer="ren")
    w = f.call("avi", API + "signals", dict(case="pool", event_id="live"))
    wid = w["id"]
    assert not hint(f, wid)
    assert f.call("bea", path + "/propose", {}) == dict(name=NAME, version=1)
    assert f.call("bea", path + "/propose", {})["version"] == 1
    ok(
        "draft does not appear as memory",
        not hint(f, wid) and not f.call("dev", API + "work/" + wid)["memory"],
    )
    f.call("bea", skill(1), {}, 409)
    f.call("avi", skill(1), {}, 403)
    f.call("cal", skill(1), {}, 403)
    f.call("cal", API + "work/" + wid + "/knowledge", status=404)
    ok("independent lead and cross-team denials", not f.call("cal", API + "board")["skills"])
    key = f"WHERE work_id='{src}' AND kind='metric'"
    original = f.sql("SELECT digest FROM snapshots " + key)
    f.sql("UPDATE snapshots SET digest='bad' " + key)
    f.call("liv", skill(1), {}, 409)
    ok("damaged evidence blocked before publication", not f.call("dev", API + "board")["skills"])
    f.sql("UPDATE snapshots SET digest='" + original + "' " + key)
    with ThreadPoolExecutor(2) as pool:
        got = list(pool.map(lambda _: f.request("liv", skill(1), {})[0], range(2)))
    ok("single concurrent publication", sorted(got) == [200, 409])
    before = hint(f, wid)
    ok(
        "closed cases supply citations only",
        set(before[0]["guide"]["bundle"]["ids"]) == {src, other}
        and "INJECTION-TRAP" not in json.dumps(before)
        and before[0]["result"]["excess"] == 11,
    )
    card = before[0]["guide"]
    wrong = dict(**version(w), manifest=card["manifest"], event_id="reuse-as-authority")
    f.call("bea", API + "work/" + wid + "/approve", wrong, 409)
    ok("guide manifest cannot authorize an effect", effects(f) == "2")
    f.sql("REINDEX INDEX skill_catalog_pkey")
    ok("index rebuild preserves proof", hint(f, wid) == before)
    # Each transaction rolls back after exercising the real verifier against that fault.
    return src, other, wid


async def faults(f, pool, wid, src):
    principal = await authenticate(pool, f.tokens["dev"])
    cases = load_cases()
    checks = {
        "revised source": (
            "UPDATE work_view SET body=jsonb_set(body,'{rev}','9') WHERE id=$1",
            src,
        ),
        "stale approval": ("UPDATE mock_notes SET manifest='bad' WHERE work_id=$1", src),
        "superseded verdict": (
            "UPDATE work_view SET body=jsonb_set(body,'{review,verdict}','\"reject\"') WHERE id=$1",
            src,
        ),
        "false historical review": (
            "UPDATE journal SET entries=jsonb_set(entries,'{actor}','\"other\"') WHERE work_id=$1 AND entries->>'kind'='review'",
            src,
        ),
        "stale initiator role": (
            """UPDATE journal SET entries=jsonb_set(entries,'{data,role}','"lead"') WHERE work_id=$1 AND entries->>'kind'='signal'""", src),
        "wrong initiator": (
            "UPDATE work_view SET body=jsonb_set(body,'{requester}','\"other\"') WHERE id=$1",
            src,
        ),
        "damaged source digest": ("UPDATE snapshots SET digest='other' WHERE work_id=$1", src),
        "missing current metric": ("DELETE FROM snapshots WHERE work_id=$1 AND kind='metric'", wid),
        "tampered instructions": (
            "UPDATE skill_catalog SET bundle=jsonb_set(bundle,'{steps}','[\"authorize-note\"]') WHERE name=$1",
            NAME,
        ),
        "malformed proof": (
            "UPDATE skill_catalog SET bundle=jsonb_set(bundle,'{ids}','[]') WHERE name=$1",
            NAME,
        ),
        "untrusted creator": ("UPDATE skill_catalog SET author='dev' WHERE name=$1", NAME),
        "obsolete policy": (
            "UPDATE skill_catalog SET bundle=jsonb_set(bundle,'{policy}','\"old\"') WHERE name=$1",
            NAME,
        ),
        "expired publication": (
            "UPDATE skill_catalog SET expires=created+.00001 WHERE name=$1",
            NAME,
        ),
        "stale digest": ("UPDATE skill_catalog SET manifest='old' WHERE name=$1", NAME),
    }
    async with scoped(pool, principal.team, actor=principal) as db:
        w = await find(db, principal, wid)
        for label, (query, key) in checks.items():
            tx = db.transaction()
            await tx.start()
            try:
                assert not (await db.execute(query, key)).endswith(" 0")
                ok(label, not (await reuse(db, principal, w, cases))["matches"])
            finally:
                await tx.rollback()
    assert hint(f, wid)


async def experiments(f, src, other, wid):
    os.environ.update(f.env)
    pool = await connect_db()
    try:
        await faults(f, pool, wid, src)
        await race(f, pool, wid)
        truth = {w: evidence(f, w) for w in (src, other)}
        comparison = await evaluate(f, pool, truth)
        ok("paired scoring with zero new effects", effects(f) == "2")
        return comparison
    finally:
        await pool.close()


def history(f, wid):
    new = outcome(f, "source-c", reviewer="ren")
    path = API + "work/" + new + "/propose"
    proposal = f.call("avi", path, {})
    assert proposal["version"] == 2
    f.call("bea", skill(1), {}, 409)
    ok("superseded version never used while draft pending", not hint(f, wid))
    f.call("liv", skill(2), {})
    assert hint(f, wid)[0]["guide"]["version"] == 2
    f.call("dev", skill(2, "retire"), {}, 403)
    f.call("cal", skill(2, "retire"), {}, 403)
    cut, early = snapshot(f, "K")
    resume(f, cut, early)
    f.clients()
    assert hint(f, wid)
    op(f, "revoke", "ren")
    assert not hint(f, wid)
    op(f, "pause")
    f.halt()
    now = capture(f, "witness", "current")
    restore(f, "K", "K", "K")
    r = resume(f, cut, now)
    f.clients()
    ok(
        "restored review cannot revive revoked source",
        r["revoked"] == 1 and not hint(f, wid) and not f.call("dev", API + "board")["skills"],
    )
    f.call("bea", skill(2, "retire"), {})
    f.call("bea", skill(2, "retire"), {}, 409)
    f.call("avi", path, {}, 409)
    ok(
        "tombstone scrubs every version",
        f.sql(
            "SELECT count(*) FROM skill_catalog WHERE stage='retired' AND bundle='{}' AND manifest IS NULL"
        )
        == "2",
    )
    op(f, "pause")
    f.halt()
    tombstone = capture(f, "witness", "after-deletion")
    restore(f, "K", "K", "K")
    resume(f, cut, tombstone, denied="Catalog changed")
    ok(
        "deleted catalog cannot resurrect after restore",
        f.sql("SELECT serving FROM relay_control") == "f" and effects(f) == "3",
    )
    return LOG


if __name__ == "__main__":
    assert __debug__
    with rig() as f:
        src, other, wid = accepted(f)
        browser(f, wid)
        evaluation = asyncio.run(experiments(f, src, other, wid))
        history_log = history(f, wid)
        print(
            "RESULT "
            + json.dumps(
                dict(
                    checks=CHECKS,
                    paired=evaluation,
                    history=history_log,
                    training_writes=3,
                    extra_writes=0,
                ),
                sort_keys=True,
            )
        )
