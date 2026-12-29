# SPDX-License-Identifier: Apache-2.0
"""Delivery boundary for the opt-in two-turn investigator. No DB transaction spans model I/O."""

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from relay import session
from relay.contracts import check
from relay.policy import safe_advice
from relay.routing import AGENT, select
from relay.streams import aggregate
from .config import authorized
from .authority import scoped

ENTRY = Path(__file__).resolve().parents[1] / "relay" / "model_wire.py"
FAULTS = {"throttled", "auth", "unavailable", "invalid_or_interrupted"}


class ModelFailure(Exception):
    pass


def environment(route, home):
    # No user profile, CLI command, proxy, service URL, session grant or database password.
    allow = ["RELAY_ROUTE_SHA256", "RELAY_ROUTE_FILE"]
    if route.provider != "compatible":
        allow.append("RELAY_CLOUD_APPROVAL")
    if route.provider == "openai":
        allow.append("RELAY_OPENAI_KEY_DIR")
    if route.provider == "bedrock":
        allow.extend(
            [
                "AWS_ACCESS_KEY_ID",
                "AWS_SECRET_ACCESS_KEY",
                "AWS_SESSION_TOKEN",
                "AWS_ROLE_ARN",
                "AWS_WEB_IDENTITY_TOKEN_FILE",
                "AWS_ROLE_SESSION_NAME",
                "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
                "AWS_EC2_METADATA_DISABLED",
            ]
        )
    return dict(
        HOME=home,
        LANG="C.UTF-8",
        PATH="/usr/bin:/bin",
        AWS_STS_REGIONAL_ENDPOINTS="regional",
        **{k: os.environ[k] for k in allow if k in os.environ},
    )


async def permitted(pool, cmd, w, route, attempt, *, reserve=False):
    if select(cmd["team"], AGENT) != route:
        return False
    async with scoped(pool, cmd["team"]) as db:
        if not await authorized(db, cmd, "start", lock=True):
            return False
        live = await db.fetchval(
            """SELECT body FROM work_view WHERE team=$1 AND id=$2 AND version=$3
        AND NOT EXISTS (SELECT 1 FROM requests WHERE team=$1 AND work_id=$2
          AND ((payload->>'action'='cancel' AND payload->>'version'=$3::bigint::text)
           OR (payload->>'action'='signal' AND (payload->>'seq')::bigint > $4)))
        FOR SHARE""",
            cmd["team"],
            cmd["id"],
            w["version"],
            w["rev"],
        )
        if live != w or live["status"] != "triaging":
            return False
        args = (cmd["team"], cmd["event_id"], cmd["digest"], attempt)
        if reserve:
            return bool(
                await db.fetchval(
                    """UPDATE requests SET model_attempt=$4
            WHERE team=$1 AND event_id=$2 AND digest=$3 AND payload IS NOT NULL AND model_attempt IS NULL
            RETURNING true""",
                    *args,
                )
            )
        return bool(
            await db.fetchval(
                """SELECT 1 FROM requests WHERE team=$1 AND event_id=$2
             AND digest=$3 AND payload IS NOT NULL AND model_attempt=$4""",
                *args,
            )
        )


async def exchange(route, wid, proof, guard):
    packet = json.dumps(
        dict(
            team=route.team,
            work=wid,
            digest=route.digest,
            provider=route.provider,
            proof=proof,
        )
    ).encode()
    for index in range(route.retries + 1):
        await guard()
        with tempfile.TemporaryDirectory(prefix="relay-turn-") as home:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-IB",
                str(ENTRY),
                cwd=home,
                env=environment(route, home),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            running = asyncio.create_task(process.communicate(packet))
            try:
                async with asyncio.timeout(route.timeout):
                    while not running.done():
                        await asyncio.wait([running], timeout=0.3)
                        await guard()
                    output, _ = await running
            finally:
                if process.returncode is None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                await process.wait()
                await asyncio.gather(running, return_exceptions=True)
        check(
            not process.returncode and len(output) <= 32768, "Invalid provider output."
        )
        result = json.loads(output)
        if "fault" not in result:
            return result, index
        fault = result["fault"]
        if fault != "throttled" or index == route.retries:
            raise ModelFailure(fault if fault in FAULTS else "unavailable")
        # Only an explicit pre-stream throttle admits one retry. Never retry lost responses.
        await asyncio.sleep(0.4)
    raise ModelFailure("throttled")


async def investigate(pool, cmd, w, raw, attempt):
    route = select(cmd["team"], AGENT)
    if route.digest != cmd.get("model_policy") or not await permitted(
        pool, cmd, w, route, attempt, reserve=True
    ):
        raise ModelFailure("fenced")

    async def guard():
        if not await permitted(pool, cmd, w, route, attempt):
            raise ModelFailure("withdrawn")

    loop = asyncio.get_running_loop()

    def authorize():
        asyncio.run_coroutine_threadsafe(guard(), loop).result(timeout=3)
        return raw

    async with asyncio.timeout(32):
        plan, r1 = await exchange(route, w["id"], None, guard)
        await guard()
        context = dict(
            w,
            goal="Read the approved synthetic evidence only.",
            attempt_id=attempt,
            tool_plan=plan["value"],
            due=time.time() + 13,
        )
        records, _, extra = await asyncio.wait_for(
            asyncio.to_thread(session.execute, context, authorize), 15
        )
        check(
            records == raw
            and [r["call_id"] for r in extra["calls"]]
            == [r["id"] for r in plan["value"]],
            "Unverified evidence.",
        )
        final, r2 = await exchange(
            route, w["id"], dict(calls=plan["value"], records=records), guard
        )
        await guard()
        advice = safe_advice(final["value"], records)
        extra["inference"] = dict(
            agent=AGENT,
            provider=route.provider,
            model=route.model,
            policy=route.digest,
            region=route.region or None,
            retries=r1 + r2,
            usage=aggregate([plan["usage"], final["usage"]]),
        )
        return records, advice, extra


async def run_investigator(pool, cmd, w, raw, attempt):
    try:
        return await investigate(pool, cmd, w, raw, attempt)
    except ModelFailure as exc:
        return {"fault": str(exc)}
    except TimeoutError:
        return {"fault": "deadline"}
    except Exception:
        return {"fault": "invalid_or_interrupted"}
