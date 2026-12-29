#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Relay Ops Lab. Run 'python3 lab.py' for the local dashboard."""

import argparse
import json
import os
import sys

from relay import api, evidence, providers
from relay.contracts import TEAMS, Problem, check, identity, integer
from relay.service import Lab


def parser():
    tool = argparse.ArgumentParser(description=__doc__)
    tool.add_argument("--team", choices=TEAMS)
    sub = tool.add_subparsers(dest="command")
    sub.add_parser("serve", help="start loopback dashboard (default)").add_argument(
        "--port", type=int, default=8765
    )
    for command in ("list", "seed", "recover", "mcp"):
        sub.add_parser(command)
    sub.add_parser("reset").add_argument("--confirm", choices=["erase-lab"], required=True)
    sub.add_parser("eval").add_argument("--trials", type=int, default=3)
    for name in ("signal", "ask"):
        arg = sub.add_parser(name)
        arg.add_argument("case")
        arg.add_argument("--event-id")
        arg.add_argument("--defer", action="store_true")
        if name == "signal":
            arg.add_argument("--incident")
            arg.add_argument("--seq", type=int, default=1)
        else:
            arg.add_argument("goal")
    for name in ("show", "approve", "review", "retry", "propose"):
        arg = sub.add_parser(name)
        arg.add_argument("id")
        if name in ("approve", "review"):
            arg.add_argument("--rev", type=int, required=True)
        if name == "review":
            arg.add_argument("verdict", choices=["accept", "revise", "reject"])
            arg.add_argument("--seconds", type=int, required=True)
            arg.add_argument("--comment", default="")
    publish = sub.add_parser("publish")
    publish.add_argument("name")
    publish.add_argument("version", type=int)
    return tool


def run(args):
    os.umask(0o077)
    lab = Lab()
    command = args.command or "serve"
    if command == "serve":
        evidence.mode()
        providers.configured()
        lab.seed()
        return api.serve(lab, integer(getattr(args, "port", 8765), 1, 65535))
    if command in ("seed", "reset"):
        check(
            not os.getenv("RELAY_ACCESS_FILE"),
            "Stop the service and use a local maintenance shell.",
            403,
        )
        if command == "reset":
            lab.reset()
        lab.seed()
        return {"seeded": True}
    p = identity(args.team, os.getenv("RELAY_TOKEN", ""))
    if command == "mcp":
        check(evidence.mode() == "mcp", "Install requirements-mcp.lock and enable MCP.")
        return evidence.server(
            lambda wid, kind: lab.records(identity(p.team, os.getenv("RELAY_TOKEN", "")), wid)[kind]
        ).run(transport="stdio")
    if command == "list":
        return lab.dashboard(p)
    if command == "recover":
        p.require("start")
        return {"processed": lab.recover(p.team)}
    if command == "eval":
        return lab.evaluate(p, args.trials)
    if command in ("signal", "ask"):
        options = (
            {"goal": args.goal} if command == "ask" else {"incident": args.incident, "seq": args.seq}
        )
        result = lab.intake(p, args.case, event_id=args.event_id, defer=args.defer, **options)
        w = lab.show(p, result["id"])
        return {
            **result,
            "team": p.team,
            "status": w["status"],
            "rev": w["rev"],
            "fragment": f"#/{p.team}/inbox/{w['id']}",
        }
    if command == "approve":
        lab.approve(p, args.id, args.rev)
    if command == "review":
        lab.review(p, args.id, args.rev, args.verdict, args.seconds, args.comment)
    if command == "propose":
        return lab.propose(p, args.id)
    if command == "publish":
        lab.publish(p, args.name, args.version)
        return {"published": True}
    if command == "retry":
        lab.retry(p, args.id)
    return lab.show(p, args.id)


if __name__ == "__main__":
    if sys.version_info < (3, 11):
        sys.exit("Use Python 3.11 or newer.")
    try:
        outcome = run(parser().parse_args())
        if outcome is not None:
            print(json.dumps(outcome, indent=2, ensure_ascii=False))
    except (Problem, OSError, ValueError, KeyError) as error:
        print(f"Relay: {error}", file=sys.stderr)
        sys.exit(1)
