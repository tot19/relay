# SPDX-License-Identifier: Apache-2.0
"""Disposable 2x2 process fixture. Reuse the public launcher test's production entry points."""

from contextlib import contextmanager, ExitStack
from copy import copy
import os
from pathlib import Path
import tempfile
import time

from shared_smoke import System, PY, port, wait_for, stop


class Fleet(System):
    def shell(self, *args):
        # Four asyncpg pools of up to eight connections plus inspection.
        return super().shell(
            *(
                x.replace("max_connections=30", "max_connections=48") if isinstance(x, str) else x
                for x in args
            )
        )

    def api_node(self, kind=None):
        p = port()
        proc = (
            self.launch(PY, "tests/fault_process.py", kind, str(p))
            if kind
            else self.launch(PY, "multi.py", "serve", "--port", str(p))
        )
        client = copy(self)
        client.api, client.api_port = proc, p
        wait_for(lambda: client.request("avi", "/api/v1/board")[0] == 200)
        return client

    def pair(self):
        self.clients = [self, self.api_node()]
        self.workers = [self.worker, self.launch(PY, "multi.py", "worker")]
        assert self.live()

    def live(self):
        processes = [c.api for c in self.clients] + self.workers
        return len({p.pid for p in processes}) == 4 and all(p.poll() is None for p in processes)

    def pause(self):
        for proc in self.workers:
            stop(proc)

    def resume(self, fault=False):
        self.workers = [
            self.launch(PY, "tests/fault_process.py", "worker")
            if fault
            else self.launch(PY, "multi.py", "worker")
            for _ in range(2)
        ]

    def count(self, query):
        return int(self.sql(query))

    def until(self, check, timeout=25):
        deadline = time.monotonic() + timeout
        while not check():
            if time.monotonic() >= deadline:
                raise TimeoutError("Missing expected durable state")
            time.sleep(0.12)


@contextmanager
def fleet():
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="replicas-") as tmp, ExitStack() as stack:
        f = Fleet(Path(tmp), stack)
        f.start()
        f.pair()
        yield f
