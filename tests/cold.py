# SPDX-License-Identifier: Apache-2.0
"""Native cold cuts for our throwaway System only. Never connect to supplied infrastructure."""

from contextlib import ExitStack, contextmanager
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile

from shared_smoke import System, stop, wait_for, PY


@contextmanager
def rig(*, migration=False):
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="relay-cold-") as root, ExitStack() as stack:
        sys = Cold(Path(root), stack)
        sys.migration = migration
        try:
            sys.start()
            yield sys
        except Exception:
            sys.log.flush()
            log = (sys.home / "process.log").read_text(errors="replace")
            for value in list(sys.tokens.values()) + [(sys.home / "db-pass").read_text().strip()]:
                log = log.replace(value, "[removed]")
            print(log[-1800:], flush=True)
            raise


class Cold(System):
    replica = 0
    migrated = False

    def shell(self, *args):
        if self.migration and args == (PY, "multi.py", "init"):
            schema = (Path(__file__).resolve().parents[1] / "shared/schema.sql").read_text().split(
                "\n-- This compatibility"
            )[0].rstrip() + "\n"
            assert (
                sha256(schema.encode()).hexdigest()
                == "9665afbe58464877a7f980f36767d91c36feeb432eed4f942f0953b5594cab81"
            )
            self.sql("SET ROLE relay;" + schema)
            self.sql(
                "INSERT INTO members(actor,team,role,subject) VALUES('old','atlas','viewer','old')"
            )
            upgrade = (PY, "multi.py", "upgrade-empty")
            if os.getenv("RELAY_COVERAGE"):
                self.env["COVERAGE_FILE"] = os.environ["RELAY_COVERAGE"]
                upgrade = (
                    PY,
                    "-m",
                    "coverage",
                    "run",
                    "--rcfile=quality/coverage.ini",
                    *upgrade[1:],
                )
            try:
                super().shell(*upgrade)
            except subprocess.CalledProcessError:
                assert "require_empty" in (self.home / "process.log").read_text()
                assert self.sql("SELECT count(*) FROM members") == "1"
                assert self.sql("SELECT to_regclass('relay_control') IS NULL") == "t"
            else:
                raise AssertionError("unsafe migration")
            self.sql("DELETE FROM members WHERE actor='old'")
            super().shell(*upgrade)
            self.migrated = True
        return super().shell(*args)

    def halt(self):
        stop(self.api)
        stop(self.worker)

    def clients(self):
        self.api = self.launch(PY, "multi.py", "serve", "--port", str(self.api_port))
        self.worker = self.launch(PY, "multi.py", "worker")
        wait_for(lambda: self.request(None, "/health")[0] == 200)

    def pg_cmd(self, tool, name, *args):
        assert name in ("postgres", "relay", "relay_target")
        return subprocess.check_output(
            [
                self.pg / tool,
                "-h",
                "127.0.0.1",
                "-p",
                str(self.db_port),
                "-U",
                "relay_admin",
                "-d",
                name,
                *args,
            ],
            timeout=20,
            stderr=self.log,
            env=dict(self.env, PGPASSFILE=str(self.home / ".pgpass")),
            text=True,
        ).strip()

    def admin(self, name, query):
        return self.pg_cmd("psql", name, "-X", "-At", "-v", "ON_ERROR_STOP=1", "-c", query)

    def dump(self, label, name="relay"):
        dest = self.home / (name + label + ".dump")
        assert not dest.exists()
        self.pg_cmd("pg_dump", name, "-Fc", "-f", dest)
        return sha256(dest.read_bytes()).hexdigest()

    def load(self, label, name="relay"):
        assert name in ("relay", "relay_target")
        assert self.api.poll() is not None and self.worker.poll() is not None
        self.replica += 1
        self.admin("postgres", f"ALTER DATABASE {name} RENAME TO saved_{self.replica}")
        self.admin("postgres", f"CREATE DATABASE {name} OWNER relay")
        self.pg_cmd(
            "pg_restore",
            name,
            "--exit-on-error",
            "--single-transaction",
            self.home / (name + label + ".dump"),
        )

    def history(self, label, restore=False):
        assert self.server.poll() is not None
        source, dest = self.home / "history.db", self.home / (label + ".sqlite")
        if restore:
            source, dest = dest, source
        else:
            assert not dest.exists()
        with ExitStack() as stack:
            db = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
            stack.callback(db.close)
            target = sqlite3.connect(dest)
            stack.callback(target.close)
            db.backup(target)
            assert target.execute("pragma integrity_check").fetchone() == ("ok",)
        return sha256(dest.read_bytes()).hexdigest()
