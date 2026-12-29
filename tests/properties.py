# SPDX-License-Identifier: Apache-2.0
"""Generated checks against real command parsing, policy and Temporal workflow code."""

import asyncio
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from hypothesis import given, seed, settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, rule, invariant, run_state_machine_as_test

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from relay.contracts import Principal, Problem, load_cases, fingerprint
from relay.evidence import snapshot
from relay.pacing import delay, next_retry
from relay.policy import assess, fixed_note
from shared import investigation as flow
from shared.commands import normalize
from shared.activities import manifest
from shared.scope import WorkRef
from shared.openshell import ownership, WORKSPACE

SEED = 411823
COUNTS = Counter()
CASES = load_cases()
AVI = Principal("atlas", "avi", "operator")
BEA = Principal("atlas", "bea", "lead")
PEER = Principal("atlas", "peer", "lead")
HARBOR = Principal("harbor", "cal", "lead")
STRICT = settings(max_examples=200, deadline=None, database=None)
values = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.binary(max_size=5),
    st.text(max_size=70),
    st.sampled_from(
        ["..", "/", "atlas/../harbor", "a" * 65, "\u0000", "\ud800", "-", "A_7", "x\n"]
    ),
)
ids = st.from_regex(r"[a-zA-Z0-9_-]{1,40}", fullmatch=True)


@seed(603117)
@STRICT
@given(
    name=st.sampled_from(["admitted", "project", "record_note", "inspect_work"]),
    provider=st.sampled_from(["rules", "local", "dsh"]),
)
def placement(name, provider):
    COUNTS["placement"] += 1
    use_local = name == "admitted" or (name == "inspect_work" and provider == "rules")
    with (
        patch.object(flow.workflow, "execute_activity", AsyncMock(return_value="queue")),
        patch.object(flow.workflow, "execute_local_activity", AsyncMock(return_value="worker")),
    ):
        result = asyncio.run(
            flow.activity(name, {"work": {"engine": provider}}, inspect=name == "inspect_work")
        )
        assert result == ("worker" if use_local else "queue"), "wrong local activity placement"


@seed(603117)
@STRICT
@given(
    key=ids,
    epoch=st.integers(1, 2**63 - 1),
    i=st.integers(0, 5),
    hint=st.integers(1, 16),
    remaining=st.floats(min_value=0, max_value=60),
)
def pacing(key, epoch, i, hint, remaining):
    COUNTS["pacing"] += 1
    pause = delay(key, epoch)
    cap = min(16, 2 ** min(epoch, 8))
    assert cap / 2 <= pause <= cap and pause == delay(key, epoch), "unbounded recovery delay"
    client = next_retry(str(hint), i, key, remaining)
    allowed = next_retry(str(hint), i, key, 60)
    if i >= 4:
        assert allowed is None
    else:
        assert hint < allowed <= hint + 0.25 * (2**i)
    assert client == (allowed if allowed and allowed < remaining else None), (
        "retry outside deadline"
    )


@seed(SEED)
@STRICT
@given(key=values)
def input_domains(key):
    COUNTS["parse"] += 1
    valid = isinstance(key, str) and bool(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", key))
    try:
        normalize(AVI, "signal", None, dict(case="pool", event_id=key), CASES)
    except Problem:
        assert not valid
    else:
        assert valid, "invalid identifier admitted"


@seed(SEED + 1)
@STRICT
@given(key=ids, n=st.integers(min_value=1, max_value=1000000))
def tenant_binding(key, n):
    COUNTS["binding"] += 1
    body = dict(case="cart", event_id=key, incident=key, seq=n)
    a, b, c, d = (normalize(user, "signal", None, body, CASES) for user in (AVI, BEA, HARBOR, AVI))
    assert a == d and a["id"] == b["id"] and a["id"] != c["id"], "tenant namespace collision"
    assert len({r["digest"] for r in (a, b, c)}) == 3, "missing actor or tenant"
    assert WorkRef(a["team"], a["id"]).workflow_id == "relay/atlas/" + a["id"]
    assert not {"expected", "required"} & a["fixture"].keys()
    for bad in ("role", "team", "actor", "id", "engine", "manifest"):
        try:
            normalize(AVI, "signal", None, {**body, bad: "atlas"}, CASES)
        except Problem:
            continue
        raise AssertionError("identity injection")


@seed(SEED + 2)
@STRICT
@given(
    age=st.one_of(st.none(), st.integers(0, 90)),
    severity=st.integers(1, 4),
    correlated=st.booleans(),
    series=st.lists(st.integers(0, 5000), max_size=10),
)
def evidence_policy(age, severity, correlated, series):
    COUNTS["policy"] += 1
    case = dict(
        CASES["pool"], metric_age=age, severity=severity, correlated=correlated, series=series
    )
    evidence = snapshot(case, "INC-TEST", 1)
    decision = assess(evidence)
    if severity == 1:
        assert decision["decision"] == "escalate", "severity bypass"
    elif age is None or age > 15 or not series:
        assert decision["decision"] == "hold", "freshness bypass"
    elif not correlated or series[-1] <= case["threshold"]:
        assert decision["decision"] == "abstain"
    else:
        assert decision["decision"] == "propose"
    if decision["decision"] == "propose":
        assert set(decision["refs"]) == set(evidence)
    w = dict(team="atlas", id="RUN-" + "A" * 20, ticket="INC-TEST", rev=1, requester="avi")
    result = dict(
        decision,
        note=fixed_note(evidence) if decision["decision"] == "propose" else None,
        attempt_id="try",
    )
    original = manifest(w, result, evidence)
    for changed in (dict(w, team="harbor"), dict(w, rev=2), dict(w, requester="bea")):
        assert manifest(changed, result, evidence) != original, "unbound manifest"
    assert manifest(w, result, {**evidence, "metric": {}}) != original


@seed(SEED + 3)
@STRICT
@given(foreign=ids, which=st.sampled_from(["name", "workspace", "owner", "scope", "page"]))
def diagnostic_claim(foreign, which):
    COUNTS["diagnostic"] += 1
    claim = dict(name="relay-random", owner="owner", input_sha="a" * 64)
    item = dict(
        name=claim["name"],
        workspace=WORKSPACE,
        id="id",
        labels={"relay-claim": "owner", "relay-scope": "a" * 32},
    )
    page = dict(sandboxes=[item], next_page_token="")
    assert ownership(page, claim) == item
    bad = foreign + "/other"
    if which in ("name", "workspace"):
        item[which] = bad
    elif which == "page":
        page["next_page_token"] = bad
    else:
        item["labels"]["relay-" + ("claim" if which == "owner" else "scope")] = bad
    try:
        result = ownership(page, claim)
    except Problem:
        return
    assert result is None, "foreign resource adopted"


@seed(SEED + 4)
class InvestigationMachine(RuleBasedStateMachine):
    """Replace clocks and activity I/O only. The workflow, action guards and update lock are production code."""

    def __init__(self):
        super().__init__()
        COUNTS["machines"] += 1
        self.loop = asyncio.new_event_loop()
        self.authorized = True
        self.receipts = []
        self.seq = 1
        self.version = 2
        self.status = "approval"
        self.commands = []
        self.counter = 0
        self.requester = "avi"
        self.subject = flow.Investigation()
        self.goal = "Assess incident evidence."
        self.start = normalize(
            AVI, "signal", None, dict(case="pool", incident="PROP", seq=1, event_id="first"), CASES
        )
        self.wid = self.start["id"]
        self.ref = WorkRef("atlas", self.wid)
        self.clock = SimpleNamespace(
            info=lambda: SimpleNamespace(workflow_id=self.ref.workflow_id),
            now=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        assert self.drive(self.start)["status"] == "approval"

    def teardown(self):
        self.loop.close()

    async def io(self, name, payload, **kwargs):
        if name == "admitted":
            return self.authorized
        if name == "project":
            return True
        if name == "inspect_work":
            w = payload["work"]
            r = snapshot(w["fixture"], w["ticket"], w["rev"])
            result = dict(
                assess(r),
                note=fixed_note(r),
                attempt_id="try-" + str(w["rev"]),
                manifest=self.proof(w["rev"]),
            )
            return dict(result=result, attempt=1, records=r)
        assert name == "record_note"
        self.receipts.append(payload["cmd"]["event_id"])
        return {"ok": True}

    def proof(self, n):
        return fingerprint(["review", n])

    def drive(self, cmd):
        COUNTS["commands"] += 1
        with patch.object(flow, "activity", self.io), patch.object(flow, "workflow", self.clock):
            result = self.loop.run_until_complete(self.subject.command(cmd))
        if "error" not in result and not result.get("duplicate"):
            self.commands.append(cmd)
        return result

    def key(self):
        self.counter += 1
        return "id" + str(self.counter)

    @rule(seq=st.integers(1, 15), lead=st.booleans())
    def signal(self, seq, lead):
        user = BEA if lead else AVI
        cmd = normalize(
            user,
            "signal",
            None,
            dict(case="pool", incident="PROP", seq=seq, event_id=self.key()),
            CASES,
        )
        result = self.drive(cmd)
        allowed = self.status == "approval" or (self.status == "review" and seq <= self.seq)
        assert ("error" not in result) == allowed, "signal after freeze"
        if allowed:
            if seq > self.seq:
                self.seq = seq
                self.requester = user.actor
                self.version += 2
            else:
                assert result["intake"] == "reordered", "nonmonotone revision"
                self.version += 1

    @rule(data=st.data(), conflict=st.booleans())
    def replay(self, data, conflict):
        old = data.draw(st.sampled_from(self.commands))
        value = self.drive(dict(old, digest="changed") if conflict else old)
        if conflict:
            assert value["status"] == 409, "event key reused"
        else:
            assert value["duplicate"], "receipt replayed as a new command"

    @rule(
        action=st.sampled_from(["steer", "approve", "cancel", "review", "retry"]),
        freshness=st.sampled_from(["current", "current", "old-version", "old-rev", "altered"]),
        actor=st.sampled_from([BEA, PEER, HARBOR]),
        active=st.booleans(),
    )
    def update(self, action, freshness, actor, active):
        if actor == HARBOR and action == "approve":
            try:
                normalize(actor, action, self.wid, {}, CASES)
            except Problem as exc:
                assert exc.status == 403
            else:
                raise AssertionError("foreign approval grant")
            return
        key = self.key()
        body = dict(
            event_id=key,
            rev=self.seq + (freshness == "old-rev"),
            version=self.version + (freshness == "old-version"),
        )
        body.update(
            {
                "steer": dict(goal=key),
                "approve": dict(
                    manifest="wrong" if freshness == "altered" else self.proof(self.seq)
                ),
                "cancel": dict(reason="stop"),
                "review": dict(seconds=5, verdict="accept"),
                "retry": {},
            }[action]
        )
        cmd = normalize(actor, action, self.wid, body, CASES)
        self.authorized = active
        result = self.drive(cmd)
        self.authorized = True
        allowed = (
            self.status in ("approval", "review")
            and active
            and actor.team == "atlas"
            and freshness not in ("old-version", "old-rev")
            and (
                action == "steer"
                or (action == "cancel" and self.status == "approval")
                or (
                    action == "approve"
                    and self.status == "approval"
                    and actor.actor != self.requester
                    and freshness != "altered"
                )
                or (action == "review" and self.status == "review")
            )
        )
        assert ("error" not in result) == allowed, "authorization or CAS disagreement"
        if allowed:
            self.version += 1
            if action == "steer":
                self.goal = key
            else:
                self.status = {"approve": "review", "cancel": "cancelled", "review": "closed"}[
                    action
                ]

    @rule()
    def approve_current(self):
        self.update("approve", "current", PEER, True)

    @rule()
    def stale_edit(self):
        self.update("steer", "old-version", PEER, True)

    @invariant()
    def projection(self):
        w = self.subject.work
        assert (w["rev"], w["version"], w["status"], w["goal"]) == (
            self.seq,
            self.version,
            self.status,
            self.goal,
        ), "projection mismatch"
        assert len(self.receipts) == int(self.status in ("review", "closed")), (
            "duplicated or lost effect"
        )
        assert self.subject.done == (self.status in ("closed", "cancelled"))


@seed(701157)
@settings(max_examples=360, deadline=None, database=None)
@given(
    field=st.sampled_from(
        ["site", "app", "histories", "epoch", "target", "members", "commands", "build", "pending"]
    ),
    mismatch=st.booleans(),
    revoked=st.booleans(),
    lost=st.booleans(),
    acknowledge=st.booleans(),
    age=st.sampled_from([-1, 0, 1, 899, 900, 901]),
    lag=st.sampled_from([0, 1, 9, 11]),
)
def restore_decisions(field, mismatch, revoked, lost, acknowledge, age, lag):
    from shared.checkpoint import BUILD, decision

    cut = dict(
        kind="seal",
        site="one",
        epoch="two",
        build=BUILD,
        at=90,
        app="pg",
        generation=2,
        histories={"one": 2},
        target="receipt",
        knowledge="inventory",
        members={"lead": ["binding", True]},
        commands=["a"],
        pending=0,
    )
    actual = dict(cut)
    now = dict(cut, kind="witness", members={"lead": ["binding", not revoked]}, at=100 - lag)
    if mismatch:
        actual[field] = None
    if lost:
        now["commands"] = ["a", "b"]
    ack = fingerprint(["b"]) if acknowledge else None
    try:
        withdrawn, n = decision(cut, actual, now, 100 - lag + age, ack)
    except Problem:
        allowed = False
    else:
        allowed = True
        assert withdrawn == (["lead"] if revoked else []), "revocation resurrected"
        assert n == int(lost), "loss omitted"
    assert allowed == (not mismatch and lag <= 10 and 0 <= age <= 900 and lost == acknowledge), (
        "unsafe restore"
    )
    COUNTS["restore_decisions"] += 1


@seed(701158)
@STRICT
@given(
    variant=st.sampled_from(
        ["team", "work_id", "event_id", "ticket", "body", "actor", "manifest", "command_digest"]
    ),
    replacement=ids,
    mirrored=st.booleans(),
    mutate=st.booleans(),
    missing=st.booleans(),
)
def receipt_pair(variant, replacement, mirrored, mutate, missing):
    from shared.checkpoint import reconcile

    key = ("atlas", "a")
    item = dict(
        team="atlas",
        work_id="a",
        event_id="b",
        ticket="c",
        body="d",
        actor="e",
        manifest="f",
        command_digest="g",
        at=2.0,
    )
    other = dict(item)
    if mutate:
        other[variant] = replacement + "!"
    cmd = dict(
        action="approve", team="atlas", id="a", event_id="b", actor="e", manifest="f", digest="g"
    )
    work = dict(ticket="c", result={"note": "d"})
    try:
        reconcile(
            {key: item} if mirrored else {},
            {} if missing else {key: other},
            {key: cmd},
            {key: work},
        )
    except Problem:
        ok = False
    else:
        ok = True
    assert ok == (not mutate and not missing), "receipt mismatch accepted"
    COUNTS["receipt_pairs"] += 1


@seed(810271)
@settings(max_examples=500, deadline=None, database=None)
@given(
    age=st.integers(-10, 30),
    ver=st.integers(1, 4),
    team=st.sampled_from(("atlas", "harbor")),
    fault=st.sampled_from(
        (
            "clean",
            "draft",
            "retired",
            "superseded",
            "endorsement",
            "self",
            "changed",
            "foreign",
            "miss",
        )
    ),
)
def reuse_guard(age, ver, team, fault):
    from shared.provenance import Hit, NAME, bundle, seal, endorsement, admissible, exact_hit

    expected = bundle([dict(id="a"), dict(id="b")], "maker", "operator")
    row = dict(
        team="atlas",
        name=NAME,
        version=2,
        created=100,
        expires=120,
        bundle=expected,
        author="maker",
        publisher="maker" if fault == "self" else "lead",
        stage=fault if fault in ("draft", "retired", "superseded") else "approved",
    )
    row["manifest"] = seal(row)
    row["endorsement"] = endorsement(row, row["publisher"])
    head = Hit("atlas", NAME, 2, row["manifest"])
    hit = (
        None
        if fault == "miss"
        else Hit("harbor" if fault == "foreign" else "atlas", NAME, ver, row["manifest"])
    )
    if fault == "changed":
        row["bundle"] = dict(expected, steps=["send prior approval"])
    if fault == "endorsement":
        row["endorsement"] = "prior"
    allowed = bool(exact_hit(hit, head, team) and admissible(row, team, 100 + age, expected))
    # Guarantee a reachable success branch for each sample plus exact edge checks.
    row.update(
        stage="approved", publisher="lead", bundle=expected, endorsement=endorsement(row, "lead")
    )
    assert admissible(row, "atlas", 100 + age, expected) == (0 <= age < 20), (
        "knowledge expiry bypass"
    )
    assert exact_hit(Hit("atlas", NAME, ver, head.manifest), head, "atlas") == (ver == 2), (
        "index version bypass"
    )
    assert allowed == (team == "atlas" and 0 <= age < 20 and ver == 2 and fault == "clean"), (
        "unsafe guide admission"
    )
    COUNTS["guide_decisions"] += 1


@seed(810272)
@STRICT
@given(
    ops=st.lists(
        st.sampled_from(
            ("draft", "retire", "publish", "age", "capture", "lookup", "revoke", "restore")
        ),
        min_size=2,
        max_size=32,
    )
)
def reuse_trace(ops):
    from shared.provenance import Hit, NAME, bundle, seal, endorsement, admissible, exact_hit
    from shared.checkpoint import decision
    from shared.barrier import BUILD

    state = "draft"
    owner = True
    version = 1
    age = 0
    cached = None
    saved = None
    expected = bundle([dict(id="a"), dict(id="b")], "author", "operator")
    for op in ops:
        if op == "draft":
            state = "draft"
            version += 1
            age = 0
        if op == "retire":
            state = "retired"
        if op == "revoke":
            owner = False
        if op == "age":
            age += 7
        if op == "publish" and owner and state == "draft" and age < 10:
            state = "approved"
        row = dict(
            team="atlas",
            name=NAME,
            version=version,
            created=0,
            expires=10,
            bundle=expected,
            author="author",
            publisher="lead",
            stage=state,
        )
        row["manifest"] = seal(row)
        row["endorsement"] = endorsement(row, "lead")
        head = Hit("atlas", NAME, version, row["manifest"])
        cut = dict(
            kind="seal",
            site="lab",
            build=BUILD,
            at=4,
            generation=1,
            commands=[],
            target="r",
            knowledge=fingerprint(row),
            members={"lead": ["x", owner]},
        )
        if op == "lookup":
            cached = head
        if op == "capture":
            saved = cut
        if op == "restore" and saved:
            try:
                revoked, _ = decision(saved, saved, dict(cut, kind="witness"), 5, None)
            except Problem:
                assert cut["knowledge"] != saved["knowledge"]
            else:
                assert saved["knowledge"] == cut["knowledge"], "restored stale guide"
                assert ("lead" in revoked) == (not owner), "revocation resurrected"
            COUNTS["guide_restores"] += 1
        actual = (
            owner and exact_hit(cached, head, "atlas") and admissible(row, "atlas", age, expected)
        )
        assert actual == (
            owner
            and cached is not None
            and cached.version == version
            and state == "approved"
            and age < 10
        )
        COUNTS["guide_transitions"] += 1


if __name__ == "__main__":
    if sys.argv[1:] != ["guide"]:
        restore_decisions()
    reuse_guard()
    reuse_trace()
    if sys.argv[1:] == ["guide"]:
        print("RESULT " + json.dumps(COUNTS))
        sys.exit()
    receipt_pair()
    placement()
    pacing()
    input_domains()
    tenant_binding()
    evidence_policy()
    diagnostic_claim()
    run_state_machine_as_test(
        InvestigationMachine,
        settings=settings(max_examples=120, stateful_step_count=35, deadline=None, database=None),
    )
    assert COUNTS["commands"] > 1000
    print("RESULT " + json.dumps(dict(seed=SEED, counts=COUNTS), sort_keys=True))
