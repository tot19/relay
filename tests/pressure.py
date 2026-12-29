# SPDX-License-Identifier: Apache-2.0
"""Paired deferred-arrival benchmark. Never start a background build during this test."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import asyncio
import fcntl
import http.client
import json
import os
from pathlib import Path
import random
import stat
from threading import Event, Barrier
import time

import asyncpg

from fleet import fleet, wait_for
from soak import usage, machine, work_id, percentiles, API, TEAMS, ACTORS

SEED = 603117
RUN = [(n, 12) for _ in range(3) for n in (2, 8, 28)] + [(28, 60)]
CLK = time.perf_counter
DEADLINE = 1.7


@contextmanager
def reservation():
    path = f"/tmp/relay-pressure-{os.getuid()}.lock"
    fd = os.open(path, os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW, 0o600)
    try:
        meta = os.fstat(fd)
        assert meta.st_uid == os.getuid() and stat.S_ISREG(meta.st_mode)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def send(node, actor, path, body):
    conn = http.client.HTTPConnection("127.0.0.1", node.api_port, timeout=12)
    try:
        headers = {
            "Content-Type": "application/json",
            "X-Relay-Client": "1",
            "Prefer": "respond-async",
            "Authorization": "Bearer " + node.tokens[actor],
        }
        conn.request("POST", API + path, json.dumps(body), headers)
        response = conn.getresponse()
        return response.status, json.loads(response.read()), response.getheader("Retry-After")
    finally:
        conn.close()


def scheduler(f):
    # Linux schedstat field two is run-queue wait in ns for the process leader.
    try:
        values = [
            int(Path(f"/proc/{p.pid}/schedstat").read_text().split()[1])
            for p in [c.api for c in f.clients] + f.workers + [f.server]
        ]
        return sum(values) or None
    except (OSError, ValueError, IndexError):
        return None


async def sample(f, stop, samples):
    db = await asyncpg.connect(
        user="relay",
        host="127.0.0.1",
        port=f.db_port,
        database="relay",
        password=(f.home / "db-pass").read_text().strip(),
        ssl=False,
        timeout=5,
    )
    try:
        while not stop.is_set():
            probe = CLK()
            teams = []
            for team in TEAMS:
                async with db.transaction():
                    await db.execute("SELECT set_config('relay.team',$1,true)", team)
                    record = await db.fetchrow("""SELECT count(*),coalesce(extract(epoch from clock_timestamp()-min(accepted_at)),0)::float8,
                    coalesce(sum(attempts),0)::bigint FROM requests WHERE payload IS NOT NULL""")
                    teams.extend([record[0], round(record[1], 4), record[2]])
            samples.append([CLK(), *teams, round((CLK() - probe) * 1000, 3), *usage(f), scheduler(f)])
            await asyncio.sleep(0.25)
    finally:
        await db.close()


def lane(f, barrier, t0, index, n, key, seconds):
    team = "harbor" if index % 4 == 1 else "atlas"
    rows = []
    barrier.wait()
    for ordinal in range(seconds // 2):
        event = f"{key}-{index}-{ordinal}"
        t = t0[0] + ordinal * 2
        rng = random.Random(f"{SEED}/{event}")
        body = {"event_id": event, "incident": event, "case": rng.choice(("pool", "cart", "old"))}
        attempts = []
        hint = None
        next_attempt = t
        for i in range(3):
            if i:
                delay = int(hint) + rng.uniform(0.05, 0.25) * 2 ** (i - 1) if hint else 0.09
                next_attempt = CLK() + delay
                if next_attempt >= t + DEADLINE:
                    break
            time.sleep(max(0, next_attempt - CLK()))
            started = CLK()
            if i and started >= t + DEADLINE:
                break
            node = (index + ordinal + i) % 2
            status, data, hint = send(f.clients[node], ACTORS[team], "signals", body)
            attempts.append(
                [status, round((started - t) * 1000, 3), round((CLK() - t) * 1000, 3), hint, node]
            )
            if status == 202:
                assert data["state"] == "accepted" and data["id"] == work_id(event, team)
                break
            if status != 429:
                break
        rows.append(dict(key=event, team=team, case=body["case"], offset=ordinal * 2, attempts=attempts))
    return rows


def totals(rows, samples, team=None):
    rows = [x for x in rows if team is None or x["team"] == team]
    wins = [x for x in rows if x["attempts"][-1][0] == 202]
    assert wins
    out = dict(
        offered=len(rows),
        attempts=sum(len(x["attempts"]) for x in rows),
        retries=sum(len(x["attempts"]) - 1 for x in rows),
        first_429=sum(x["attempts"][0][0] == 429 for x in rows),
        responses_429=sum(a[0] == 429 for x in rows for a in x["attempts"]),
        final_429=sum(x["attempts"][-1][0] == 429 for x in rows),
        unexpected=sum(a[0] not in (202, 429) for x in rows for a in x["attempts"]),
        accepted=len(wins),
        refusal=sum(x.get("refused", False) for x in wins),
        completed=sum(bool(x.get("finished")) for x in wins),
        in_window=sum(x.get("inside", False) for x in wins),
        dispatches=sum(x["epochs"] for x in wins),
        admission_ms=percentiles([x["attempts"][-1][2] for x in wins]),
        complete_ms=percentiles([x["finished"] for x in wins if x.get("finished")]),
        observed_ms=percentiles([x["observed"] for x in wins if x.get("observed") is not None]),
        lateness_ms=percentiles([x["attempts"][0][1] for x in rows]),
    )
    if team:
        pos = 1 if team == "atlas" else 4
        out.update(max_pending=max(v[pos] for v in samples), max_age_s=max(v[pos + 1] for v in samples))
    else:
        a, b = samples[0], samples[-1]
        out.update(
            teams={k: totals(rows, samples, k) for k in TEAMS},
            mean_cores=round((b[8] - a[8]) / (b[0] - a[0]), 3),
            peak_mib=max(v[9] for v in samples),
            probe_ms=percentiles([v[7] for v in samples]),
            max_gap_ms=round(max(j[0] - i[0] for i, j in zip(samples, samples[1:])) * 1000, 3),
            leader_wait_ms=round((b[10] - a[10]) / 1e6, 3)
            if a[10] and b[10] and b[10] >= a[10]
            else None,
        )
    return out


def execute(f, key, n, duration, samples, warm=False):
    t0 = []

    def start():
        t0.extend((CLK(), time.time()))

    barrier = Barrier(n + 1, action=start, timeout=15)
    with ThreadPoolExecutor(n) as pool:
        futures = [pool.submit(lane, f, barrier, t0, i, n, key, duration) for i in range(n)]
        barrier.wait()
        rows = [x for job in futures for x in job.result(duration + 40)]
    cutoff = t0[0] + duration
    time.sleep(max(0, cutoff - CLK()))
    f.until(lambda: f.count("SELECT count(*) FROM requests WHERE payload IS NOT NULL") == 0, 90)
    drain = round(CLK() - cutoff, 4)
    assert f.live()
    scoped = f"""SELECT coalesce(json_agg(json_build_array(r.event_id,r.team,r.work_id,r.response->>'id',w.id,
      (SELECT count(*) FROM snapshots s WHERE s.team=r.team AND s.work_id=r.work_id),r.failure IS NOT NULL,
      extract(epoch from r.accepted_at),extract(epoch from r.delivered_at),extract(epoch from r.finished_at),r.attempts,
      (SELECT count(*) FROM journal j WHERE j.team=r.team AND j.work_id=r.work_id))), '[]')
      FROM requests r LEFT JOIN work_view w ON w.team=r.team AND w.id=r.work_id WHERE r.event_id LIKE '{key}-%'"""
    receipts = json.loads(f.sql(scoped))
    assert len(rows) == n * duration // 2
    lookup = {r[0]: r for r in receipts}
    assert len(receipts) == len(lookup)
    for row in rows:
        event, team = row["key"], row["team"]
        code = row["attempts"][-1][0]
        assert code in (202, 429), row
        if code == 429:
            assert event not in lookup
            continue
        _, who, wid, rid, view, snaps, failed, at, seen, end, epochs, entries = lookup.pop(event)
        assert who == team and wid == rid == view == work_id(event, team) and snaps == 3 and entries == 2
        assert not failed and at <= seen <= end
        scheduled = t0[1] + row["offset"]
        row.update(
            refused=failed,
            epochs=epochs,
            inside=end <= t0[1] + duration,
            inserted=round((at - scheduled) * 1000, 3),
            observed=round((seen - at) * 1000, 3),
            finished=round((end - scheduled) * 1000, 3),
        )
    assert not lookup
    for team, actor in (("atlas", "cal"), ("harbor", "avi")):
        success = next(x for x in rows if x["team"] == team and x.get("finished"))
        assert f.request(actor, API + "work/" + work_id(success["key"], team))[0] == 404
    if warm:
        return
    window = [[round(v[0] - t0[0], 5), *v[1:]] for v in samples if t0[0] <= v[0] <= cutoff]
    assert len(window) > 3 and abs((time.time() - t0[1]) - (CLK() - t0[0])) < 0.25
    result = dict(key=key, lanes=n, seconds=duration, drain_s=drain, **totals(rows, window))
    print(
        "WINDOW",
        key,
        n,
        result["accepted"],
        result["final_429"],
        result["retries"],
        result["in_window"],
        result["teams"]["harbor"]["final_429"],
        flush=True,
    )
    return dict(summary=result, samples=window, rows=rows)


def drive():
    out = Path(os.environ["RELAY_EVIDENCE"]) / "pressure.json"
    assert not out.exists()
    started = CLK()
    result = dict(
        seed=SEED,
        deadline_s=DEADLINE,
        machine=machine(),
        warmup_s=2,
        schedule=RUN,
        attempt_fields="http start_ms finish_ms retry_after_s api",
        samples="elapsed_s atlas_pending atlas_age_s atlas_active_epochs harbor_pending harbor_age_s harbor_active_epochs pg_probe_ms cpu_s rss_mib leader_wait_ns",
        driver_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
        batches=[],
    )

    def flush():
        result["elapsed_s"] = round(CLK() - started, 3)
        temp = out.with_suffix(".pending")
        temp.write_text(json.dumps(result, separators=(",", ":")) + "\n")
        temp.replace(out)

    with reservation(), fleet() as f:
        result["version"] = f.call("avi", API + "board")["version"]
        f.call("avi", API + "signals", dict(case="pool", event_id="seed"))
        samples = []
        stop = Event()
        with ThreadPoolExecutor(1) as monitor:
            task = monitor.submit(asyncio.run, sample(f, stop, samples))
            try:
                wait_for(lambda: samples or task.done())
                for idx, (lanes, duration) in enumerate(RUN):
                    execute(f, "warm" + str(idx), 2, 2, samples, True)
                    result["batches"].append(execute(f, "wave" + str(idx), lanes, duration, samples))
                    flush()
            finally:
                stop.set()
                task.result(10)
        assert f.count("SELECT count(*) FROM mock_notes") == 0
    flush()
    print("RESULT " + json.dumps(dict(result, batches=[b["summary"] for b in result["batches"]])))


if __name__ == "__main__":
    drive()
