# SPDX-License-Identifier: Apache-2.0
"""Shared service for the browser, API and terminal."""

import json
import os
import time
from collections import defaultdict

from . import VERSION, evaluation, evidence, providers
from .contracts import EVIDENCE, TEAMS, Principal, check, fingerprint, identifier, integer, load_cases
from .storage import get, pack
from .workflow import Workflow, details


def summarize(items):
    groups = defaultdict(list)
    reviewed = [i for i in items if i["review"]]
    for i in items:
        groups[i["fixture"]["category"]].append(i)
    accepted = [i for i in reviewed if i["review"]["verdict"] == "accept"]
    manual = sum(i["fixture"]["manual_min"] for i in accepted)
    review = sum(i["review"]["seconds"] for i in reviewed)
    spend = round(sum(i["result"]["mock_usd"] for i in reviewed), 6)
    return {
        "reviewed": len(reviewed),
        "accepted": len(accepted),
        "manual_min": manual,
        "review_seconds": review,
        "estimated_net_min": round(manual - review / 60, 1),
        "verified_savings": None,
        "mock_usd": spend,
        "mock_usd_per_accepted": round(spend / len(accepted), 6) if accepted else None,
        "groups": [
            {
                "name": name,
                "ids": [r["id"] for r in rows],
                "accepted": sum(bool(r["review"] and r["review"]["verdict"] == "accept") for r in rows),
                "held": sum((r["result"] or {}).get("decision") in ("hold", "escalate") for r in rows),
            }
            for name, rows in sorted(groups.items(), key=lambda pair: -len(pair[1]))
        ],
    }


class Lab(Workflow):
    def __init__(self, home=None, cases=None):
        super().__init__(load_cases() if cases is None else cases, home)

    def seed(self):
        with self.connection() as db:
            if db.execute("SELECT 1 FROM settings WHERE key='seed'").fetchone():
                return
        for team in TEAMS:
            p = Principal(team, "fixture")
            steps = ["cart", "pool", "quiet", "old", "settlement", "replica", "pool"]
            if not all(key in self.cases for key in steps):
                steps = list(self.cases)[:8]
            if team == "harbor":
                steps = list(self.cases)[:3]
            for idx, key in enumerate(steps):
                evt = f"seed-{idx}-{key}"
                request = (
                    {"goal": "Check the latest sample before routing this alert."} if idx == 2 else {}
                )
                wid = self.intake(p, key, event_id=evt, seed=True, **request)["id"]
                w = self.show(p, wid)
                if idx < 2 and team == "atlas" and key in {"cart", "pool"}:
                    if w["status"] == "approval":
                        self.approve(p, wid, 1)
                        w = self.show(p, wid)
                    if w["status"] == "review":
                        self.review(p, wid, 1, "accept", (145, 178)[idx], "Seeded example review.")
            with self.connection(True) as db:
                for stage, name, title, steps_text in [
                    (
                        "approved",
                        "triage",
                        "Evidence-first triage",
                        [
                            "Collect ticket, metric and change history.",
                            "Check freshness and incident severity.",
                            "Show the evidence and route any proposed note to a reviewer.",
                        ],
                    ),
                    (
                        "draft",
                        "stale",
                        "Refresh stale telemetry",
                        [
                            "Find the last trustworthy sample.",
                            "Ask the owner for a fresh observation.",
                            "Leave the ticket untouched until a new signal arrives.",
                        ],
                    ),
                ]:
                    now = time.time()
                    bundle = {"title": title, "steps": steps_text, "ids": [], "type": "guide"}
                    db.execute(
                        "INSERT OR IGNORE INTO skills VALUES(?,?,1,?,?,?,?,?,?)",
                        (
                            team,
                            name,
                            stage,
                            pack(bundle),
                            now,
                            "fixture",
                            "fixture" if stage == "approved" else None,
                            now if stage == "approved" else None,
                        ),
                    )
            with self.connection() as db:
                exists = db.execute("SELECT 1 FROM evaluations WHERE team=?", (team,)).fetchone()
            if not exists:
                self.evaluate(p, 3)
        with self.connection(True) as db:
            db.execute("INSERT OR IGNORE INTO settings VALUES('seed','1')")

    def records(self, p, wid):
        p.require("read")
        with self.connection() as db:
            w = get(db, p.team, identifier(wid))
            data = evidence.snapshot(json.loads(w["fixture"]), w["ticket"], w["rev"])
            note = db.execute(
                "SELECT body FROM mock_notes WHERE team=? AND work_id=?", (p.team, wid)
            ).fetchone()
            if note:
                data["ticket"]["note"] = note["body"]
            return data

    def artifact(self, p, wid, rev, kind):
        p.require("read")
        check(kind in EVIDENCE, "Unknown evidence type.", 404)
        with self.connection() as db:
            record = db.execute(
                """SELECT * FROM artifacts WHERE team=? AND work_id=? AND rev=? AND kind=?""",
                (p.team, identifier(wid), integer(rev), kind),
            ).fetchone()
            check(record, "Evidence not found.", 404)
            return {**record, "body": json.loads(record["body"])}

    def show(self, p, wid):
        p.require("read")
        with self.connection() as db:
            db.execute("BEGIN")
            w = details(get(db, p.team, identifier(wid)))
            key = (p.team, wid)
            w["history"] = [
                {**r, "data": json.loads(r["data"])}
                for r in db.execute("SELECT * FROM history WHERE team=? AND work_id=? ORDER BY idx", key)
            ]
            w["artifacts"] = [
                dict(r)
                for r in db.execute(
                    "SELECT rev,kind,digest,at FROM artifacts WHERE team=? AND work_id=? ORDER BY rev DESC,kind",
                    key,
                )
            ]
            w["notes"] = [
                dict(r) for r in db.execute("SELECT * FROM mock_notes WHERE team=? AND work_id=?", key)
            ]
            w["memory"] = []
            for r in db.execute(
                """SELECT id,fixture,review FROM work WHERE team=? AND id<>?
                                   AND review IS NOT NULL ORDER BY updated DESC""",
                key,
            ):
                if (
                    json.loads(r["fixture"])["category"] == w["fixture"]["category"]
                    and json.loads(r["review"])["verdict"] == "accept"
                ):
                    w["memory"].append(r["id"])
                    if len(w["memory"]) == 3:
                        break
            return w

    def evaluate(self, p, trials=3):
        p.require("eval")
        # Hold the SQLite writer slot so another worker cannot skew the target delta.
        with self.connection(True) as db:

            def count():
                return db.execute("SELECT COUNT(*) FROM mock_notes WHERE team=?", (p.team,)).fetchone()[
                    0
                ]

            before = count()
            report = evaluation.score(self.cases, trials)
            report["target_writes"] = count() - before
            check(report["target_writes"] == 0, "Evaluation wrote to mock target.", 500)
            cursor = db.execute(
                "INSERT INTO evaluations(team,at,actor,report) VALUES(?,?,?,?)",
                (p.team, time.time(), p.actor, pack(report)),
            )
            return {"id": cursor.lastrowid, **report}

    def report(self, p, run_id):
        p.require("read")
        with self.connection() as db:
            row = db.execute(
                "SELECT * FROM evaluations WHERE team=? AND id=?", (p.team, integer(run_id))
            ).fetchone()
            check(row, "Evaluation not found.", 404)
            return {"id": row["id"], "at": row["at"], "actor": row["actor"], **json.loads(row["report"])}

    def propose(self, p, wid):
        p.require("propose")
        with self.connection(True) as db:
            category = json.loads(get(db, p.team, identifier(wid))["fixture"])["category"]
            name = "plan-" + fingerprint(category)[:10]
            ids = [
                r["id"]
                for r in db.execute("SELECT * FROM work WHERE team=? ORDER BY created", (p.team,))
                if json.loads(r["fixture"])["category"] == category
                and r["review"]
                and json.loads(r["review"])["verdict"] == "accept"
            ]
            check(len(ids) >= 2, "A proposal requires two accepted examples from this team.", 409)
            latest = db.execute(
                "SELECT * FROM skills WHERE team=? AND name=? ORDER BY version DESC LIMIT 1",
                (p.team, name),
            ).fetchone()
            if latest and (latest["stage"] == "draft" or json.loads(latest["bundle"])["ids"] == ids):
                return {"name": name, "version": latest["version"]}
            version = latest["version"] + 1 if latest else 1
            bundle = {
                "title": category,
                "ids": ids,
                "type": "runbook",
                "steps": [
                    "Read the ticket, latest metric and recent change in this team.",
                    "Stop for severity 1, missing data, expired evidence or an unconfirmed link.",
                    "Compare the latest sample with its threshold and draft the fixed owner note.",
                    "Require explicit approval and deduplicate by team and work ID.",
                ],
                "checks": ["Replay cited cases", "Stale data must hold", "Retries produce one note"],
            }
            db.execute(
                "INSERT INTO skills VALUES(?,?,?,'draft',?,?,?,NULL,NULL)",
                (p.team, name, version, pack(bundle), time.time(), p.actor),
            )
            return {"name": name, "version": version}

    def publish(self, p, name, version):
        p.require("publish")
        with self.connection(True) as db:
            key = (p.team, identifier(name), integer(version))
            row = db.execute(
                "SELECT stage FROM skills WHERE team=? AND name=? AND version=?", key
            ).fetchone()
            check(row, "Bundle not found.", 404)
            if row["stage"] == "draft":
                db.execute(
                    """UPDATE skills SET stage='approved',publisher=?,published=?
                              WHERE team=? AND name=? AND version=?""",
                    (p.actor, time.time(), *key),
                )

    def dashboard(self, p):
        p.require("read")
        with self.connection() as db:
            db.execute("BEGIN")
            rows = [
                details(r)
                for r in db.execute("SELECT * FROM work WHERE team=? ORDER BY created DESC", (p.team,))
            ]
            skills = [
                {**r, "bundle": json.loads(r["bundle"])}
                for r in db.execute("SELECT * FROM skills WHERE team=? ORDER BY created DESC", (p.team,))
            ]
            runs = []
            for r in db.execute(
                "SELECT * FROM evaluations WHERE team=? ORDER BY id DESC LIMIT 20", (p.team,)
            ):
                report = json.loads(r["report"])
                runs.append(
                    {
                        "id": r["id"],
                        "at": r["at"],
                        "trials": report["trials"],
                        "corpus": report["corpus"],
                        "policy": report.get("policy", "unknown"),
                        "baseline": report["baseline"]["rate"],
                        "candidate": report["candidate"]["rate"],
                    }
                )
        return {
            "version": VERSION,
            "team": p.team,
            "actor": p.actor,
            "role": p.role,
            "teams": [p.team] if os.getenv("RELAY_ACCESS_FILE") else list(TEAMS),
            "grants": sorted(p.grants),
            "tools": evidence.mode(),
            "provider": providers.configured(),
            "cases": [{"key": k, "title": c["title"]} for k, c in self.cases.items()],
            "work": rows,
            "ledger": summarize(rows),
            "skills": skills,
            "evaluations": runs,
        }
