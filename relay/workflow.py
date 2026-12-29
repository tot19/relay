# SPDX-License-Identifier: Apache-2.0
"""State transitions, including durable intake, optimistic attempts and the approval outbox."""

import json
import secrets
import time

from . import evidence, providers
from .contracts import check, fingerprint, identifier, integer, line
from .policy import estimate, fixed_note
from .storage import Store, event, get, pack


def new_id(prefix):
    return prefix + "-" + secrets.token_hex(5).upper()


def details(row):
    w = dict(row)
    for field in ("fixture", "result", "review"):
        w[field] = json.loads(w[field]) if w[field] else None
    w["fixture"].pop("expected", None)
    w["fixture"].pop("required", None)
    return w


class Workflow(Store):
    def __init__(self, cases, home=None):
        super().__init__(home)
        self.cases = cases

    def intake(
        self, p, case, *, goal=None, incident=None, seq=1, event_id=None, defer=False, seed=False
    ):
        p.require("start")
        fixture = self.cases.get(identifier(case))
        check(fixture, "Unknown case.", 404)
        seq = integer(seq)
        check(type(defer) is bool, "defer must be a boolean.")
        source = "user" if goal is not None else "signal"
        if source == "user":
            check(incident is None and seq == 1, "Requests start a new work thread.")
        goal = line(goal) if goal is not None else "Triage the signal and gather evidence for the owner."
        event_id = identifier(event_id) if event_id is not None else new_id("EV")
        incident = (
            identifier(incident)
            if incident is not None
            else ("ASK-" if source == "user" else "BP-") + fingerprint(event_id)[:8].upper()
        )
        digest = fingerprint([case, source, goal, incident, seq])
        now = time.time()
        with self.connection(True) as db:
            prior = db.execute(
                "SELECT * FROM signals WHERE team=? AND event_id=?", (p.team, event_id)
            ).fetchone()
            if prior:
                check(prior["digest"] == digest, "Event ID reused with different content.", 409)
                return {"id": prior["work_id"], "intake": "duplicate"}
            previous = db.execute(
                "SELECT * FROM work WHERE team=? AND incident=?", (p.team, incident)
            ).fetchone()
            if previous:
                wid = previous["id"]
                check(source == previous["source"] == "signal", "Request ID collision.", 409)
                if seq <= previous["rev"]:
                    result = "reordered"
                    event(
                        db,
                        previous,
                        p.actor,
                        "ignored",
                        f"Ignored revision {seq} of {incident}.",
                        event_id=event_id,
                    )
                else:
                    check(
                        previous["status"] not in {"applying", "closed"}
                        and not db.execute(
                            "SELECT 1 FROM mock_notes WHERE team=? AND work_id=?", (p.team, wid)
                        ).fetchone(),
                        "This incident is frozen. Start a new incident.",
                        409,
                    )
                    result = "advanced"
                    db.execute(
                        """UPDATE work SET rev=?,fixture=?,status='queued',result=NULL,
                                  attempts=0,due=0,last_error=NULL,updated=? WHERE team=? AND id=?""",
                        (seq, pack(fixture), now, p.team, wid),
                    )
            else:
                wid = new_id("RUN")
                result = "created"
                db.execute(
                    """INSERT INTO work(team,id,incident,source,goal,ticket,rev,status,fixture,created,updated)
                              VALUES(?,?,?,?,?,?,?,'queued',?,?,?)""",
                    (
                        p.team,
                        wid,
                        incident,
                        source,
                        goal,
                        "INC-" + wid[4:11],
                        seq,
                        pack(fixture),
                        now,
                        now,
                    ),
                )
            db.execute("INSERT INTO signals VALUES(?,?,?,?)", (p.team, event_id, wid, digest))
            if result != "reordered":
                event(
                    db,
                    get(db, p.team, wid),
                    p.actor,
                    source,
                    f"{incident} · {fixture['title']}",
                    event_id=event_id,
                    engine="rules" if seed else providers.configured(),
                    transport=evidence.mode(),
                    goal=goal,
                )
        if not defer and result != "reordered":
            self.triage(p.team, wid, seed=seed)
        return {"id": wid, "intake": result}

    def claim(self, team, wid):
        with self.connection(True) as db:
            w = get(db, team, wid)
            if w["status"] not in {"queued", "triaging", "retry"} or w["due"] > time.time():
                return None
            if w["attempts"] >= 3:
                db.execute(
                    "UPDATE work SET status='failed',last_error='Attempt limit' WHERE team=? AND id=?",
                    (team, wid),
                )
                event(db, w, "worker", "failed", "Interrupted repeatedly. Retry manually.")
                return None
            db.execute(
                """UPDATE work SET status='triaging',attempts=attempts+1,due=?,updated=?
                          WHERE team=? AND id=?""",
                (time.time() + 45, time.time(), team, wid),
            )
            return details(get(db, team, wid))

    @staticmethod
    def owns(current, claim):
        return (
            current["status"] == "triaging"
            and current["rev"] == claim["rev"]
            and current["attempts"] == claim["attempts"]
            and current["due"] == claim["due"]
        )

    def triage(self, team, wid, *, seed=False):
        w = self.claim(team, wid)
        if not w:
            return
        started = time.monotonic()
        try:
            with self.connection() as db:
                seen = db.execute(
                    "SELECT data FROM history WHERE team=? AND work_id=? AND rev=? AND kind IN ('signal','user') ORDER BY idx DESC LIMIT 1",
                    (team, wid, w["rev"]),
                ).fetchone()
            selected = json.loads(seen["data"])
            via, provider = selected["transport"], selected["engine"]
            check(via == "direct" or evidence.mode() == "mcp", "Original MCP profile unavailable.")
            check(
                provider == "rules" or provider == providers.configured(),
                "Original provider unavailable.",
            )
            raw = evidence.snapshot(w["fixture"], w["ticket"], w["rev"])
            records = evidence.collect(wid, raw, via)
            check(records == raw, "Evidence transport mismatch.")
            response = providers.advise(provider, wid, w["goal"], records)
            note = fixed_note(records) if response["decision"] == "propose" else None
        except Exception as err:
            # Do not persist provider responses, tokens, stack traces or environment values.
            with self.connection(True) as db:
                if self.owns(get(db, team, wid), w):
                    state = "retry" if w["attempts"] < 3 else "failed"
                    error = type(err).__name__
                    event(
                        db,
                        w,
                        "worker",
                        state,
                        f"Attempt {w['attempts']} stopped ({error}). Check adapters.",
                    )
                    db.execute(
                        "UPDATE work SET status=?,last_error=?,due=?,updated=? WHERE team=? AND id=?",
                        (state, error, time.time() + 2 ** w["attempts"], time.time(), team, wid),
                    )
            return

        elapsed = round((time.monotonic() - started) * 1000, 2)
        result = dict(
            response,
            via=via,
            provider=provider,
            note=note,
            elapsed_ms=elapsed,
            **estimate(records, response),
        )
        state = "approval" if note and team == "atlas" else "review"
        with self.connection(True) as db:
            if not self.owns(get(db, team, wid), w):
                return
            for kind, body in records.items():
                db.execute(
                    "INSERT INTO artifacts VALUES(?,?,?,?,?,?,?)",
                    (team, wid, w["rev"], kind, pack(body), fingerprint(body), time.time()),
                )
            event(
                db,
                w,
                via,
                "evidence",
                "Captured ticket, metric window and change history.",
                artifacts=list(records),
            )
            event(db, w, provider, "advice", response["reason"], **result)
            if state == "approval":
                event(db, w, "policy", state, "One mock work note awaits approval.")
            elif note:
                event(db, w, "policy", state, "Team is read-only for tickets. No write permitted.")
            db.execute(
                "UPDATE work SET result=?,status=?,updated=?,due=0,last_error=NULL WHERE team=? AND id=?",
                (pack(result), state, time.time(), team, wid),
            )

    def approve(self, p, wid, rev, *, defer=False):
        p.require("write")
        with self.connection(True) as db:
            w = get(db, p.team, wid)
            check(w["rev"] == integer(rev), "Stale revision. Refresh the work item.", 409)
            if db.execute(
                "SELECT 1 FROM mock_notes WHERE team=? AND work_id=?", (p.team, wid)
            ).fetchone():
                if w["status"] != "applying":
                    return
            if w["status"] != "applying":
                check(w["status"] == "approval", "This work has no pending note.", 409)
                event(db, w, p.actor, "approved", f"Approved one work note on {w['ticket']}.")
                db.execute(
                    "UPDATE work SET status='applying',updated=? WHERE team=? AND id=?",
                    (time.time(), p.team, wid),
                )
        if not defer:
            self.apply(p.team, wid)

    def apply(self, team, wid, *, after_commit=None):
        # Two commits make a lost response after the target write testable. The target
        # accepts an idempotency key, which is not a guarantee of any external ITSM.
        with self.connection(True) as db:
            w = get(db, team, wid)
            if w["status"] != "applying":
                return
            result = json.loads(w["result"])
            records = evidence.snapshot(json.loads(w["fixture"]), w["ticket"], w["rev"])
            check(
                team == "atlas" and fixed_note(records) == result["note"], "Invalid write intent.", 409
            )
            db.execute(
                """INSERT INTO mock_notes VALUES(?,?,?,?,?)
                          ON CONFLICT(team,work_id) DO NOTHING""",
                (team, wid, w["ticket"], result["note"], time.time()),
            )
        if after_commit:
            after_commit()
        with self.connection(True) as db:
            w = get(db, team, wid)
            if w["status"] == "applying":
                event(db, w, "mock-itsm", "receipt", f"Note recorded on {w['ticket']}.", key=wid)
                db.execute(
                    "UPDATE work SET status='review',updated=? WHERE team=? AND id=?",
                    (time.time(), team, wid),
                )

    def review(self, p, wid, rev, verdict, seconds, comment=""):
        p.require("review")
        check(verdict in ("accept", "revise", "reject"), "Unknown verdict.")
        check(isinstance(comment, str) and len(comment) <= 500, "Comment too long.")
        data = {
            "verdict": verdict,
            "seconds": integer(seconds, 1, 86400),
            "comment": comment.strip(),
            "actor": p.actor,
        }
        with self.connection(True) as db:
            w = get(db, p.team, wid)
            check(w["rev"] == integer(rev), "This review is stale.", 409)
            if w["review"] == pack(data):
                return
            check(
                w["status"] == "review" or (w["status"] == "approval" and verdict != "accept"),
                "Resolve any pending approval before accepting. A review is final.",
                409,
            )
            event(db, w, p.actor, "review", f"Outcome marked {verdict}.", **{"review": data})
            db.execute(
                "UPDATE work SET review=?,status='closed',updated=? WHERE team=? AND id=?",
                (pack(data), time.time(), p.team, wid),
            )

    def retry(self, p, wid):
        p.require("start")
        with self.connection(True) as db:
            w = get(db, p.team, wid)
            check(w["status"] in {"failed", "retry"}, "No failed attempt to retry.", 409)
            event(db, w, p.actor, "retry", "Retry requested.")
            db.execute(
                "UPDATE work SET status='queued',due=0,attempts=0 WHERE team=? AND id=?", (p.team, wid)
            )
        self.triage(p.team, wid)

    def recover(self, team=None):
        with self.connection() as db:
            ready = db.execute(
                """SELECT team,id,status FROM work WHERE
                (team=? OR ? IS NULL) AND (status='applying' OR
                (status IN ('queued','triaging','retry') AND due<=?)) ORDER BY updated LIMIT 25""",
                (team, team, time.time()),
            ).fetchall()
        for w in ready:
            if w["status"] == "applying":
                self.apply(w["team"], w["id"])
            else:
                self.triage(w["team"], w["id"])
        return len(ready)
