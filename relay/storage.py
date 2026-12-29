# SPDX-License-Identifier: Apache-2.0
"""Short SQLite transactions. No connection is shared across threads."""

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .contracts import ROOT, check

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS work (
 team TEXT NOT NULL, id TEXT NOT NULL, incident TEXT NOT NULL, source TEXT NOT NULL,
 goal TEXT NOT NULL, ticket TEXT NOT NULL, rev INTEGER NOT NULL, status TEXT NOT NULL,
 fixture TEXT NOT NULL, result TEXT, review TEXT, created REAL NOT NULL, updated REAL NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0, last_error TEXT,
 PRIMARY KEY(team,id), UNIQUE(team,incident), UNIQUE(team,ticket)
);
CREATE TABLE IF NOT EXISTS signals (
 team TEXT NOT NULL, event_id TEXT NOT NULL, work_id TEXT NOT NULL, digest TEXT NOT NULL,
 PRIMARY KEY(team,event_id), FOREIGN KEY(team,work_id) REFERENCES work(team,id)
);
CREATE TABLE IF NOT EXISTS history (
 idx INTEGER PRIMARY KEY, team TEXT, work_id TEXT, rev INTEGER, at REAL, actor TEXT,
 kind TEXT, message TEXT, data TEXT, FOREIGN KEY(team,work_id) REFERENCES work(team,id)
);
CREATE INDEX IF NOT EXISTS history_by_work ON history(team,work_id,idx);
CREATE TABLE IF NOT EXISTS artifacts (
 team TEXT, work_id TEXT, rev INTEGER, kind TEXT, body TEXT, digest TEXT, at REAL,
 PRIMARY KEY(team,work_id,rev,kind), FOREIGN KEY(team,work_id) REFERENCES work(team,id)
);
CREATE TABLE IF NOT EXISTS mock_notes (
 team TEXT, work_id TEXT, ticket TEXT, body TEXT, at REAL,
 PRIMARY KEY(team,work_id), FOREIGN KEY(team,work_id) REFERENCES work(team,id)
);
CREATE TABLE IF NOT EXISTS skills (
 team TEXT, name TEXT, version INTEGER, stage TEXT, bundle TEXT, created REAL, author TEXT,
 publisher TEXT, published REAL, PRIMARY KEY(team,name,version)
);
CREATE TABLE IF NOT EXISTS evaluations (
 id INTEGER PRIMARY KEY, team TEXT, at REAL, actor TEXT, report TEXT
);
"""
TABLES = ("settings", "signals", "history", "artifacts", "mock_notes", "work", "skills", "evaluations")
APP_ID = 0x524C5931


def pack(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def get(db, team, work_id):
    row = db.execute("SELECT * FROM work WHERE team=? AND id=?", (team, work_id)).fetchone()
    check(row, "Work not found.", 404)
    return row


def event(db, work, actor, kind, message, **data):
    db.execute(
        "INSERT INTO history(team,work_id,rev,at,actor,kind,message,data) VALUES(?,?,?,?,?,?,?,?)",
        (work["team"], work["id"], work["rev"], time.time(), actor, kind, message, pack(data)),
    )


class Store:
    def __init__(self, home=None):
        folder = Path(home or os.getenv("RELAY_HOME", ROOT / ".relay"))
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = folder / "relay.sqlite3"
        with self.connection() as db:
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            empty = not db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
            check(app_id == APP_ID or empty, "This database belongs to a different application.")
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(f"BEGIN IMMEDIATE;\nPRAGMA application_id={APP_ID};\n" + SCHEMA + "COMMIT;")

        with self.connection(True) as db:
            mode = "protected" if "RELAY_ACCESS_FILE" in os.environ else "demo"
            check(
                mode == "demo" or os.environ["RELAY_ACCESS_FILE"].strip(),
                "Empty access-file setting.",
                403,
            )
            db.execute("INSERT OR IGNORE INTO settings VALUES('access-mode',?)", (mode,))
            saved = db.execute("SELECT value FROM settings WHERE key='access-mode'").fetchone()[0]
            check(saved == mode, "Select the original access mode or a new RELAY_HOME.", 403)

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def reset(self):
        with self.connection(write=True) as db:
            for name in TABLES:
                if name == "settings":
                    db.execute("DELETE FROM settings WHERE key<>'access-mode'")
                else:
                    db.execute(f"DELETE FROM {name}")
