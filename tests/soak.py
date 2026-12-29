# SPDX-License-Identifier: Apache-2.0
"""Closed-loop synthetic fleet measurements. Reuse identical driver and fixture for 0.4."""

import asyncio
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import random
from statistics import median
from threading import Event, Thread, Barrier
import time

import asyncpg

from fleet import fleet, PY, wait_for

SEED = 501739
WINDOW = 12
WARM = 2
TIERS = (2, 8, 28)
REPS = 2
TEAMS = ("atlas", "harbor")
ACTORS = {"atlas": "avi", "harbor": "cal"}
API = "/api/v1/"
CLOCK = time.perf_counter


def usage(f):
    pages = os.sysconf("SC_PAGE_SIZE")
    ticks = os.sysconf("SC_CLK_TCK")
    cpu, rss = 0, 0
    for proc in [c.api for c in f.clients] + f.workers + [f.server]:
        try:
            row = Path(f"/proc/{proc.pid}/stat").read_text().rsplit(")", 1)[-1].split()
            cpu += (int(row[11]) + int(row[12])) / ticks
            rss += int(row[21]) * pages
        except (OSError, ValueError, IndexError):
            return None, None
    return round(cpu, 4), round(rss / (1 << 20), 2)


def machine():
    info = {"logical_cpus": os.cpu_count(), "affinity": len(os.sched_getaffinity(0)), "memory_kib": None}
    try:
        info["memory_kib"] = int(Path("/proc/meminfo").read_text().splitlines()[0].split()[1])
    except (OSError, ValueError, IndexError):
        pass
    for key in ("cpu.max", "memory.max"):
        try:
            info[key] = Path("/sys/fs/cgroup", key).read_text().strip()
        except OSError:
            info[key] = None
    return info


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
            depths = []
            for team in TEAMS:
                async with db.transaction():
                    await db.execute("SELECT set_config('relay.team',$1,true)", team)
                    depths.append(
                        await db.fetchval("SELECT count(*) FROM requests WHERE response IS NULL")
                    )
            samples.append([CLOCK(), *depths, *usage(f)])
            await asyncio.sleep(0.25)
    finally:
        await db.close()


def work_id(key, team):
    return "RUN-" + sha256(json.dumps([team, key]).encode()).hexdigest()[:20].upper()


def percentiles(data):
    ordered = sorted(data)
    assert ordered
    return [round(median(ordered), 2), *(ordered[math.ceil(len(ordered) * q) - 1] for q in (0.95, 0.99))]


def measure(f, rep, lanes, warm, samples):
    prefix = f"t{lanes}r{rep}{'w' if warm else 'm'}-"
    duration = WARM if warm else WINDOW
    first = []
    barrier = Barrier(lanes + 1, action=lambda: first.append(CLOCK()), timeout=15)

    def user(i):
        who = TEAMS[int(i % 4 == 1)]
        rng = random.Random(SEED + 10000 * rep + 100 * lanes + i)
        observations = []
        ordinal = 0
        barrier.wait()
        until = first[0] + duration
        while CLOCK() < until:
            start = CLOCK()
            key = prefix + str(i) + "-" + str(ordinal)
            ordinal += 1
            body = {"event_id": key, "incident": key, "case": rng.choice(("pool", "cart", "old"))}
            node = (i + ordinal) % 2
            status, result = f.clients[node].request(ACTORS[who], API + "signals", body)
            retry = status == 429
            if retry:
                time.sleep(0.09)
                status, result = f.clients[1 - node].request(ACTORS[who], API + "signals", body)
                if status == 429:
                    time.sleep(0.09)
            finished = CLOCK()
            if status == 200:
                assert result["id"] == work_id(key, who) and result["status"] in ("approval", "review")
            observations.append(
                [
                    key,
                    who,
                    body["case"],
                    status,
                    retry,
                    round((finished - start) * 1000, 2),
                    finished <= until,
                ]
            )
        return observations

    with ThreadPoolExecutor(lanes) as ex:
        calls = [ex.submit(user, i) for i in range(lanes)]
        barrier.wait()
        rows = [r for c in calls for r in c.result(95)]
    end = CLOCK()
    assert f.live()
    successful = [r for r in rows if r[3] == 200]
    assert all(r[3] in (200, 429) for r in rows)
    # No response-only success. Verify scoped projection and snapshots for every receipt.
    sql = f"""select coalesce(json_agg(json_build_array(r.event_id,r.team,r.work_id,r.response->>'id',w.id,
      (select count(*) from snapshots s where s.team=r.team and s.work_id=r.work_id))), '[]')
      from requests r left join work_view w on w.team=r.team and w.id=r.work_id where r.event_id like '{prefix}%'"""
    db = json.loads(f.sql(sql))
    expected = {
        (key, team, work_id(key, team), work_id(key, team), work_id(key, team), 3)
        for key, team, *_ in successful
    }
    assert set(map(tuple, db)) == expected and len(successful) == len(db)
    for team, other in (("atlas", "cal"), ("harbor", "avi")):
        key = next(r[0] for r in successful if r[1] == team)
        assert f.request(other, API + "work/" + work_id(key, team))[0] == 404
    if warm:
        return
    sampled = [
        (round(t - first[0], 3), a, b, c, r)
        for t, a, b, c, r in samples
        if first[0] <= t <= first[0] + duration
    ]
    assert len(sampled) >= 3
    completed = sum(r[-1] for r in successful)
    per = {}
    for index, team in enumerate(TEAMS, 1):
        group = [r for r in successful if r[1] == team]
        assert group
        per[team] = dict(
            accepted=len(group),
            completed_window=sum(r[-1] for r in group),
            overloaded=sum(r[1] == team and r[3] == 429 for r in rows),
            high=max(v[index] for v in sampled),
            ms=percentiles([r[-2] for r in group]),
        )
    cpu = [(t, c) for t, _, _, c, _ in sampled if c is not None]
    elapsed = cpu[-1][0] - cpu[0][0] if len(cpu) > 1 else 0
    a = dict(
        rep=rep,
        concurrency=lanes,
        window_s=duration,
        drain_s=round(end - first[0] - duration, 3),
        offered=len(rows),
        attempts=len(rows) + sum(r[4] for r in rows),
        accepted=len(db),
        completed=len(successful),
        completed_window=completed,
        retries=sum(r[4] for r in rows),
        overloaded=len(rows) - len(db),
        errors=sum(r[3] not in (200, 429) for r in rows),
        window_per_s=round(completed / duration, 3),
        ms=percentiles([r[-2] for r in successful]),
        mean_cores=round((cpu[-1][1] - cpu[0][1]) / elapsed, 3) if elapsed else None,
        peak_rss_mib=max((v[-1] for v in sampled if v[-1] is not None), default=None),
        teams=per,
    )
    print("BATCH", json.dumps(a), flush=True)
    return dict(summary=a, samples=sampled, observations=rows)


if __name__ == "__main__":
    result = dict(
        machine=machine(),
        seed=SEED,
        warmup_s=WARM,
        tiers=TIERS,
        repetitions=REPS,
        sample_fields="seconds atlas_pending harbor_pending cumulative_cpu_s rss_mib",
        unit_fields="event team fixture final_status retried latency_ms inside_window",
        batches=[],
    )
    with fleet() as f:
        result["version"] = f.call("avi", API + "board")["version"]
        # Establish worker readiness outside all timings.
        f.call("avi", API + "signals", dict(case="pool", event_id="seed"))
        samples = []
        stopped = Event()
        with ThreadPoolExecutor(1) as monitor:
            watcher = monitor.submit(asyncio.run, sample(f, stopped, samples))
            try:
                wait_for(lambda: samples or watcher.done())
                for rep in range(REPS):
                    for level in TIERS:
                        measure(f, rep, level, True, samples)
                        result["batches"].append(measure(f, rep, level, False, samples))
            finally:
                stopped.set()
                watcher.result(10)
        assert f.count("select count(*) from requests where response is null") == 0
        assert f.count("select count(*) from mock_notes") == 0
    path = os.getenv("RELAY_EVIDENCE")
    if path:
        (Path(path) / "soak.json").write_text(json.dumps(result, separators=(",", ":")) + "\n")
    print("RESULT " + json.dumps({**result, "batches": [r["summary"] for r in result["batches"]]}))
