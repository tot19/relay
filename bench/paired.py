# SPDX-License-Identifier: Apache-2.0
"""Run from a reviewed candidate. The baseline is verified before it is ever imported."""

import argparse, json, math, os, random, subprocess as sp, sys, tempfile, zipfile, time
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OLD = "069ae902a4670d3c386a284182e61833a2066db7d951dec353ee3b9451783423"
METRICS = ("qps", "p95", "cpu_per", "rss")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def summarize(row):
    obs = [r for lane in row["rows"] for r in lane]
    x = sorted(r[1] for r in obs)
    k = sum(r[2] for r in obs)
    assert k and sum(r[0] for r in obs) and row["cpu_s"] > 0
    p = lambda u: x[math.ceil(len(x) * u) - 1]
    return dict(
        size=row["size"],
        clients=row["clients"],
        rep=row["rep"],
        qps=k / 2,
        inside=k,
        drained=len(x) - k,
        p50=p(0.5),
        p95=p(0.95),
        p99=p(0.99),
        rss=row["rss"],
        cpu_per=row["cpu_s"] / k,
    )


def analyze(folder, aa, policy):
    result = [json.loads(p.read_text()) for p in sorted(folder.glob("pair*.json"))]
    assert len(result) == 24
    sites = [json.loads((folder / f"{tag}-seed.json").read_text()) for tag in "AB"]
    assert (
        sites[0]["ids"] == sites[1]["ids"]
        and sites[0]["fixture"] == sites[1]["fixture"]
    )
    assert sites[0]["version"] == "1.1.0-eval" and sites[1]["version"] == (
        "1.1.0-eval" if aa else "1.2.0-eval"
    )
    diff = {}
    rows = []
    for x in result:
        a, b = [summarize(x[k]) for k in "AB"]
        assert all(a[k] == b[k] for k in ("size", "clients", "rep"))
        rows.append({"A": a, "B": b, "order": x["order"]})
    for k in METRICS:
        changes = [math.log(row["B"][k] / row["A"][k]) for row in rows]
        tol = (
            min(math.log(1.4), max(math.log(1.15), 2 * median(map(abs, changes))))
            if aa
            else policy["metrics"][k]["tolerance_log"]
        )
        gen = random.Random(120037)
        groups = [changes[i : i + 4] for i in range(0, 24, 4)]
        boot = sorted(
            math.exp(median([v for g in gen.choices(groups, k=6) for v in g]))
            for _ in range(2000)
        )
        diff[k] = dict(
            ratio=math.exp(median(changes)),
            interval=[boot[49], boot[1949]],
            tolerance_log=tol,
            within=(median(changes) >= -tol if k == "qps" else median(changes) <= tol),
        )
    counts = {
        tag: [
            json.loads(p.read_text())["statements"]
            for p in sorted(folder.glob(tag + "-growth*.json"))
        ]
        for tag in "AB"
    }
    assert len(counts["A"]) == len(counts["B"]) == 3
    statements = (
        counts["A"] == counts["B"] if aa else max(counts["B"]) + 6 <= min(counts["A"])
    )
    out = dict(
        sites=sites,
        statement_counts=counts,
        metrics=diff,
        windows=rows,
        calibration=aa,
        passed=statements and (aa or all(m["within"] for m in diff.values())),
    )
    (folder / "comparison.json").write_text(json.dumps(out, indent=2))
    print(
        "RESULT",
        json.dumps({k: v for k, v in out.items() if k not in ("sites", "windows")}),
        flush=True,
    )
    assert out["passed"], "Performance regression. Retain all samples."
    return out


@contextmanager
def replica(root, out, tag):
    env = {
        k: v
        for k, v in os.environ.items()
        if k in ("PG_BIN", "TEMPORAL_BIN", "LANG", "LC_ALL", "PATH", "LD_LIBRARY_PATH")
    }
    env.update(PYTHONDONTWRITEBYTECODE="1", TEMPORAL_VERSION_CHECK_DISABLED="1")
    with (out / (tag + ".log")).open("w") as log:
        p = sp.Popen(
            [sys.executable, "-IB", str(HERE / "replica.py")],
            cwd=root,
            env=env,
            stdin=sp.PIPE,
            stdout=sp.PIPE,
            stderr=log,
            text=True,
        )

        def read():
            while line := p.stdout.readline():
                if line.startswith("DATA "):
                    return json.loads(line[5:])
                log.write(line)
            raise RuntimeError("Stopped replica. Inspect " + tag + ".log")

        try:
            data = read()
            assert data["kind"] == "seed"
            (out / f"{tag}-seed.json").write_text(json.dumps(data))

            def window(size, n, r):
                p.stdin.write(json.dumps([size, n, r]) + "\n")
                p.stdin.flush()
                data = read()
                if data["kind"] == "growth":
                    (out / f"{tag}-growth-{size}.json").write_text(json.dumps(data))
                    data = read()
                assert data["kind"] == "window"
                return data

            yield window
            p.stdin.write("[0,0,0]\n")
            p.stdin.flush()
            assert read()["kind"] == "done"
        finally:
            p.stdin.close()
            assert p.wait(timeout=55) == 0


def run(opts):
    import platform

    assert __debug__ and digest(opts.old) == OLD
    out = opts.out.resolve()
    out.mkdir(mode=0o700, exist_ok=False)
    policy = None
    if not opts.calibrate:
        assert opts.policy and digest(opts.policy) == opts.pin
        policy = json.loads(opts.policy.read_bytes())
        assert policy["calibration"] and policy["passed"]
    host = dict(
        arch=platform.machine(),
        kernel=platform.release(),
        python=platform.python_version(),
        cpu=next(
            (
                l.split(":")[-1].strip()
                for l in Path("/proc/cpuinfo").read_text().splitlines()
                if l.startswith("model name")
            ),
            None,
        ),
        mem=Path("/proc/meminfo").read_text().splitlines()[0],
        cpus=os.cpu_count(),
        prior=OLD,
        scripts=[digest(HERE / s) for s in ("replica.py", "paired.py")],
        policy=opts.pin,
        start=time.time(),
    )
    (out / "host.json").write_text(json.dumps(host))
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        with zipfile.ZipFile(opts.old) as z:
            z.extractall(tmp)
        first = Path(tmp) / "relay-ops-lab-1.1.0-eval"
        replicas = [
            stack.enter_context(replica(root, out, tag))
            for tag, root in zip("AB", [first, first if opts.calibrate else ROOT])
        ]
        idx = 0
        for size in (16, 256, 2048):
            for n in (1, 6):
                for r in range(4):
                    pair = {"order": "AB" if (idx + size + n) % 2 == 0 else "BA"}
                    for tag in pair["order"]:
                        pair[tag] = replicas["AB".index(tag)](size, n, r)
                        (out / f"pair{idx:02d}.json").write_text(
                            json.dumps(pair, separators=(",", ":"))
                        )
                    idx += 1
                    print(idx, size, n, r, flush=True)
    analyze(out, opts.calibrate, policy)


if __name__ == "__main__":
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--old", type=Path, required=True)
    arg.add_argument("--out", type=Path, required=True)
    arg.add_argument("--calibrate", action="store_true")
    arg.add_argument("--policy", type=Path)
    arg.add_argument("--pin")
    run(arg.parse_args())
