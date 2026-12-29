# SPDX-License-Identifier: Apache-2.0
"""Release checks at a real PG dispatch boundary on a disposable Temporal task queue."""

import asyncio, json
from concurrent.futures import ThreadPoolExecutor
from goals_smoke import (
    API,
    status,
    until,
    advance,
    command,
    ok,
    CHECKS,
    rig,
    PY,
    stop,
    worker_pair,
    evidence_check,
    WorkRef,
)
from knowledge_smoke import member, effects
from restore import op
from pressure import send
from shared_smoke import wait_for
from shared.config import connect_db
from shared.decision_store import dispatch_notice
from unittest.mock import patch
import os


def notices(f, who="bea"):
    return f.call(who, API + "decisions")["notices"]


def score(f, wid, reason):
    g = until(f, wid, lambda x: x["attention"][0]["reason"] == reason, 45)
    assert len(g["attention"]) == g["reported"] == 1
    return g["attention"][0]


async def redeliver(f, wid, run):
    # Drive two additional activity transactions over independent connections,
    # even if the server redelivers the failed activity to only one poller.
    with patch.dict(os.environ, f.env, clear=True):
        pool = await connect_db()
        try:
            ref = WorkRef("atlas", wid)
            tick = dict(run=run, cycle=2)
            await asyncio.gather(*(dispatch_notice(pool, ref, tick) for _ in range(2)))
            await dispatch_notice(pool, ref, dict(tick, run="wrong-run"))
            await dispatch_notice(pool, ref, dict(tick, cycle=1))
        finally:
            await pool.close()


def experiment(f):
    f.halt()
    member(f, "ren", "lead")
    member(f, "liv", "lead")
    f.env.update(RELAY_MCP="enabled")
    hold = f.home / "hold-notices"
    hold.touch()
    f.clients()
    stop(f.worker)
    f.worker = f.launch(PY, "tests/decision_process.py")
    names = (
        "open",
        "clear",
        "missing",
        "moved",
        "revoked",
        "routine",
        "stale",
        "policy",
    )
    ids = {key: advance(f, "pair-" + key, "pool", 1)["id"] for key in names}
    w = ids["open"]
    for owner in ("avi", "cal", "dev"):
        f.call(
            "avi",
            API + "goals",
            dict(
                work_id=w,
                threshold=10,
                interval=4,
                event_id="bad-" + owner,
                decision_owner=owner,
            ),
            409,
        )
    runs = {}
    for case, wid in ids.items():
        fields = (
            {}
            if case == "routine"
            else dict(decision_owner="ren" if case == "revoked" else "bea")
        )
        body = dict(
            work_id=wid, threshold=10, interval=4, event_id="sub-" + case, **fields
        )
        r = f.call("avi", API + "goals", body)
        assert f.call("avi", API + "goals", body) == r
        runs[case] = r["run"]
    assert len(set(runs.values())) == len(ids)
    initial = {}
    for key, wid in ids.items():
        g = until(f, wid, lambda x: x["attention"], 45)
        proof = evidence_check(f, g)
        a = g["attention"][0]
        assert a["phase"] == ("routine" if key == "routine" else "pending")
        assert (
            proof["via"] == "mcp" and proof["excess"] == 11 and a["issued_at"] is None
        )
        initial[key] = dict(
            work=wid,
            goal=g["goal_id"],
            run=g["run"],
            digest=proof["source"]["digest"],
            version=a["work_version"],
            opening=a["opening"],
            phase=a["phase"],
            owner=g["decision_owner"],
        )
    ok("eight matched verified findings, no early notice", not notices(f))
    assert advance(f, "pair-clear", "quiet", 2)["id"] == ids["clear"]
    move = ids["moved"]
    command(f, move, "assign", 1, "unknown", code=409, decision_owner="cal")
    command(f, move, "assign", 1, "same", code=409, decision_owner="bea")
    command(f, move, "assign", 1, "missing", code=400)
    command(f, move, "pause", 1, "surplus", code=400, decision_owner="liv")
    change = command(f, move, "assign", 1, "move", decision_owner="liv")
    assert command(f, move, "assign", 1, "move", decision_owner="liv") == change
    command(f, move, "assign", 1, "again", code=409, decision_owner="bea")
    op(f, "revoke", "ren")
    missing = ids["missing"]
    metric = f"WHERE work_id='{missing}' AND kind='metric'"
    digest = f.sql("SELECT digest FROM snapshots " + metric)
    f.sql("UPDATE snapshots SET digest='damaged' " + metric)
    f.sql(f"UPDATE snapshots SET captured=captured-901 WHERE work_id='{ids['stale']}'")
    f.sql(f"""UPDATE goal_watch SET body=jsonb_set(body,'{{policy}}','"changed"')
              WHERE work_id='{ids["policy"]}'""")
    (f.home / "after-issue").write_text(w)
    hold.unlink()
    assert f.worker.wait(40) == 84
    before = notices(f)
    assert (
        len(before) == 1 and before[0]["work_id"] == w and before[0]["owner"] == "bea"
    )
    assert before[0]["evidence_digest"] == initial["open"]["digest"]
    # Prove the lost-ack retry alone is idempotent, then force an overlapping
    # command. A pending request intentionally hides even a previously issued row.
    asyncio.run(redeliver(f, w, runs["open"]))
    assert notices(f) == before
    assert advance(f, "pair-open", "pool", 1)["duplicate"]
    packet = dict(case="pool", incident="pair-open", seq=1, event_id="reordered-pair")
    assert send(f, "avi", "signals", packet)[0] == 202
    assert notices(f) == []
    asyncio.run(redeliver(f, w, runs["open"]))
    blocked = score(f, w, "pending_update")
    assert blocked["issued_at"] == before[0]["issued_at"] and not notices(f)
    f.halt()
    f.clients()
    worker_pair(f)
    wait_for(
        lambda: f.sql(
            "SELECT payload IS NULL FROM requests WHERE event_id='reordered-pair'"
        )
        == "t",
        timeout=50,
    )
    assert advance(f, "pair-open", "pool", 1, "reordered-pair")["intake"] in (
        "reordered",
        "duplicate",
    )
    assert (
        f.sql(
            f"SELECT entries->>'kind' FROM journal WHERE work_id='{w}' ORDER BY version DESC LIMIT 1"
        )
        == "ignored"
    )
    settled = status(f, w)["timers"]
    asyncio.run(redeliver(f, w, runs["open"]))
    again = until(f, w, lambda x: x["timers"] > settled, 45)
    assert (
        again["attention"][0]["last_deferred"] == "pending_update"
        and again["attention"][0]["phase"] == "issued"
    ), again["attention"]
    ok(
        "overlapping admission deferred while pending, complete ignored journal preserved original issue",
        notices(f) == before,
    )
    with ThreadPoolExecutor(2) as threads:
        assert list(threads.map(lambda _: notices(f), range(2))) == [before, before]
    ok(
        "post-commit exit 84, two pollers, concurrent redelivery, timer and signal replay yielded one identical notice",
        not notices(f, "liv"),
    )
    wanted = dict(
        open="decision_required",
        clear="cleared",
        missing="unavailable",
        moved="reassigned",
        revoked="authority_unavailable",
        routine="unassigned",
        stale="stale",
        policy="consent_unavailable",
    )
    observed = {k: score(f, ids[k], v) for k, v in wanted.items()}
    assert (
        observed["clear"]["checked_revision"] == 2
        and not status(f, ids["clear"])["findings"]
    )
    assert not any(a["issued_at"] for k, a in observed.items() if k != "open")
    assert observed["open"]["issued_at"] == before[0]["issued_at"]
    assert (
        status(f, ids["routine"])["findings"]
        and status(f, move)["decision_owner"] == "liv"
    )
    assert not notices(f, "liv")
    for actor, code in [("dev", 403), ("avi", 403), ("cal", 403), ("ren", 401)]:
        f.call(actor, API + "decisions", status=code)
    f.call("cal", API + "goals/" + w, status=404)
    ok(
        "verified clear, reassignment, routine, missing proof, staleness, policy and membership have separate outcomes",
        notices(f) == before,
    )
    f.sql(f"UPDATE snapshots SET digest='{digest}' " + metric)
    restored = score(f, missing, "decision_required")
    assert restored["last_deferred"] == "unavailable" and {
        n["work_id"] for n in notices(f)
    } == {w, missing}
    command(f, missing, "pause", 1, "pause")
    assert notices(f) == before
    command(f, missing, "resume", 2, "resume")
    assert notices(f) == before
    # Authority and evidence disappear after issue, before another dispatch.
    clause = f"WHERE work_id='{w}' AND kind='change'"
    back = f.sql("SELECT digest FROM snapshots " + clause)
    f.sql("UPDATE snapshots SET digest='gone' " + clause)
    assert notices(f) == []
    score(f, w, "unavailable")
    f.sql(f"UPDATE snapshots SET digest='{back}' " + clause)
    assert score(f, w, "decision_required")["issued_at"] == before[0]["issued_at"]
    assert notices(f) == before
    work = f.call("avi", API + "work/" + w)
    f.call(
        "avi",
        API + "work/" + w + "/steer",
        dict(
            event_id="changed-intent",
            rev=work["rev"],
            version=work["version"],
            goal="Check one other cause.",
        ),
    )
    assert notices(f) == []
    score(f, w, "decision_changed")
    ok(
        "repair permits one issue, stale displays fail closed and changed intent ends the decision",
        notices(f) == [],
    )
    op(f, "revoke", "bea")
    f.call("bea", API + "decisions", status=401)
    op(f, "pause")
    f.call("liv", API + "decisions", status=503)
    ok(
        "no approval, receipt or sandbox grant",
        effects(f) == "0"
        and f.sql("SELECT count(*) FROM journal WHERE entries->>'kind'='approved'")
        == "0"
        and f.sql("SELECT count(*) FROM probe_grants") == "0",
    )
    return dict(
        initial=initial,
        dispatch=observed,
        pending=blocked,
        notice=before[0],
        recovery=restored,
        post_commit_exit=84,
        matched=8,
        actionable=1,
        issued=len(before),
        duplicates=len(before) - len(set(n["notice_id"] for n in before)),
        false_interruptions=sum(n["work_id"] != w for n in before),
        missed=int(w not in [n["work_id"] for n in before]),
        deferred=sum(a["phase"] == "deferred" for a in observed.values()),
        suppressed=sum(a["phase"] == "suppressed" for a in observed.values()),
        receipts=int(effects(f)),
        checks=CHECKS,
    )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    with rig() as system:
        result = experiment(system)
    print("RESULT", json.dumps(result, sort_keys=True))
