# SPDX-License-Identifier: Apache-2.0
"""Optional offline trial. A fixed local constrained reader, no function or command channel."""

import argparse, hashlib, http.client, json, os, socket, subprocess, sys, tempfile, time, random, resource
from pathlib import Path
from contextlib import contextmanager

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score import report, write, line, score_one, ARMS, PILOT, inputs_digest

WEIGHTS = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"


def sha(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def server(args):
    if args.port:
        assert not args.model and not args.server and 1024 <= args.port <= 65535
        yield args.port
        return
    assert args.model and args.server and sha(args.model) == WEIGHTS
    with (
        tempfile.TemporaryDirectory() as home,
        (args.out / "reader.log").open("wb") as log,
    ):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        argv = [
            str(args.server.resolve()),
            "-m",
            str(args.model.resolve()),
            "--offline",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "-ngl",
            "0",
            "-t",
            "3",
            "-tb",
            "3",
            "-np",
            "1",
            "-c",
            "1024",
            "--no-webui",
            "--no-cache-prompt",
            "--cache-ram",
            "0",
        ]
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            cwd=home,
            env={
                "HOME": home,
                "PATH": "/usr/bin:/bin",
                "HF_HUB_OFFLINE": "1",
                "LLAMA_OFFLINE": "1",
                "LC_ALL": "C",
            },
        )
        try:
            for _ in range(300):
                assert proc.poll() is None, "local reader exited"
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                try:
                    c.request("GET", "/health")
                    if c.getresponse().status == 200:
                        break
                except OSError:
                    pass
                finally:
                    c.close()
                time.sleep(0.1)
            else:
                raise RuntimeError("local reader not ready")
            yield port
        finally:
            proc.terminate()
            try:
                proc.wait(15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def ask(port, model, r, arm):
    text = (
        "Select one read-only test A, B, C or D. Use LIVE if supplied. Otherwise copy the matching previous test for this topic. If none, guess.\nTopic: "
        + r["family"]
        + "\nPrevious tests for this asset:\n"
    )
    text += "\n".join(t + " = " + c for t, c in r["packet"][arm]) or "(none)"
    text += "\nLIVE: " + (r["live"] or "(none)") + "\nTest for " + r["family"] + " ="
    payload = dict(
        model=model,
        messages=[dict(role="user", content=text)],
        temperature=0,
        seed=120037,
        max_tokens=2,
        stream=False,
        cache_prompt=False,
        grammar="root ::= [ABCD]",
    )
    t = time.perf_counter()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    result = dict(answer=None, prompt_sha256=hashlib.sha256(text.encode()).hexdigest())
    try:
        conn.request(
            "POST",
            "/v1/chat/completions",
            json.dumps(payload),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("protocol")
        body = json.loads(response.read(65537))
        value = body["choices"][0]["message"]["content"]
        usage = body["usage"]
        n, m = usage["prompt_tokens"], usage["completion_tokens"]
        assert type(n) is type(m) is int and 0 < n < 1022 and 0 < m <= 2
        cached = body.get("timings", {}).get(
            "cache_n", usage.get("prompt_tokens_details", {}).get("cached_tokens")
        )
        if cached:
            raise ValueError("cache hit")
        assert value in list("ABCD")
        result.update(answer=value, prompt=n, completion=m, cache=cached)
    except Exception as exc:
        result["failure"] = type(exc).__name__
    finally:
        conn.close()
    result["inference_ms"] = round(1000 * (time.perf_counter() - t), 4)
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", type=Path)
    ap.add_argument("--model", type=Path)
    ap.add_argument(
        "--port",
        type=int,
        help="instead use a trusted loopback llama.cpp server (adopter run)",
    )
    ap.add_argument("--alias", default="local")
    ap.add_argument("--data", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    args.out.mkdir(mode=0o700)
    write(
        args.out / "config.json",
        dict(
            weights=sha(args.model) if args.model else None,
            server=sha(args.server) if args.server else None,
            alias=args.alias,
            seed=120037,
            positions=PILOT,
            reader=sha(__file__),
            cache_prompt=False,
            temperature=0,
        ),
    )
    t = time.monotonic()
    rng = random.Random(120037)
    rows = []
    with server(args) as port:
        smoke = ask(
            port, args.alias, dict(family="demo", live="B", packet={"raw": []}), "raw"
        )
        write(args.out / "smoke.json", smoke)
        print("protocol smoke", smoke, flush=True)
        assert smoke["answer"] is not None
        if not args.data:
            return
        dataset = [
            json.loads(x) for x in (args.data / "stream.jsonl").read_text().splitlines()
        ]
        ref = json.loads((args.data / "structural.json").read_text())
        assert len(dataset) == 504 and ref["fixture"] == inputs_digest(dataset)
        with (args.out / "calls.jsonl").open("x") as file:
            for r in dataset:
                if r["i"] not in PILOT:
                    continue
                methods = [k for k in ARMS if k != "ondemand"]
                rng.shuffle(methods)
                for arm in methods:
                    result = score_one(r, arm, **ask(port, args.alias, r, arm))
                    line(file, result)
                    rows.append(result)
                if len(rows) % 126 == 0:
                    print(len(rows), round(time.monotonic() - t, 1), flush=True)
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    assert len(rows) == 1008
    summary = report(rows, ref["fixture"], "inference")
    summary["compute"] = dict(
        wall_s=time.monotonic() - t,
        cpu_s=(usage.ru_stime + usage.ru_utime) if args.server else None,
        peak_rss_kib=usage.ru_maxrss if args.server else None,
    )
    write(args.out / "quality.json", summary)
    print(summary["decision"])
    assert not summary["errors"]


if __name__ == "__main__":
    assert __debug__
    main()
