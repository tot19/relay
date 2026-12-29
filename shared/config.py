# SPDX-License-Identifier: Apache-2.0
"""Shared deployment. No automatic discovery of remote endpoints or demo principals."""

import hashlib
import json
import os
from pathlib import Path

import asyncpg
from temporalio.client import Client
from .runtime import cluster, db_tls, engine_tls, mounted, service_host

from relay.contracts import Principal, Problem, check, integer

QUEUE = "relay-12-eval"
HERE = Path(__file__).resolve().parent


def port(key, default):
    return integer(int(os.getenv(key, str(default))), 1, 65535)


def private_file(path):
    file = Path(path)
    check(
        file.is_file() and not file.is_symlink() and not file.stat().st_mode & 0o077,
        "Use a private regular file with mode 0600.",
        503,
    )
    return file.read_text().strip()


def provider():
    engine = os.getenv("RELAY_PROVIDER", "rules")
    check(engine in ("rules", "local", "dsh", "routed"), "Invalid shared provider.")
    return engine


def profile():
    from relay import providers, evidence

    engine = provider()
    check(
        os.getenv("RELAY_MEMORY_PROVIDER", "postgres-exact") == "postgres-exact",
        "Unsupported memory provider.",
    )
    check(
        os.getenv("RELAY_PROFILE", "self-hosted") == "self-hosted",
        "Only self-hosted deployment is available.",
    )
    check(
        os.getenv("RELAY_EXECUTION", "disabled") == "disabled",
        "Untrusted execution is disabled.",
    )
    if cluster():
        check(engine == "rules", "Cluster profile supports deterministic triage only.")
        check(
            os.getenv("RELAY_PROBE") is None,
            "Keep probe credentials outside the application deployment.",
        )
    check(os.getenv("RELAY_MCP", "off") in ("off", "enabled"), "Unknown MCP mode.")
    auth = os.getenv("RELAY_AUTH", "local")
    settings = ("RELAY_ISSUER", "RELAY_AUDIENCE", "RELAY_JWKS")
    check(auth in ("local", "oidc"), "Unsupported authentication mode.")
    if auth == "oidc":
        check(
            all(os.getenv(name) for name in settings)
            and Path(os.environ["RELAY_JWKS"]).is_file(),
            "Pin a local JWKS, issuer and audience.",
        )
    else:
        check(
            not any(name in os.environ for name in settings),
            "Set RELAY_AUTH=oidc for JWT configuration.",
        )
    if engine == "local":
        providers.model_endpoint()
    else:
        check(
            not any(k in os.environ for k in ("RELAY_MODEL", "RELAY_MODEL_URL")),
            "Local model settings require RELAY_PROVIDER=local.",
        )
    if engine == "routed":
        from relay.routing import bindings

        bindings()
    if engine in ("dsh", "routed"):
        check(evidence.mode() == "mcp", "DSH requires pinned MCP.")
    else:
        check(
            os.getenv("RELAY_TOOLS", "direct") == "direct",
            "Rules and local shared profiles require direct fixtures.",
        )


async def connect_db(*, target=False):
    profile()

    async def setup(conn):
        check(
            not await conn.fetchval(
                "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user"
            ),
            "Refusing a database identity that bypasses row security.",
            503,
        )
        await conn.set_type_codec(
            "jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads
        )

    secret = (
        mounted("db-pass").read_text().strip()
        if cluster()
        else private_file(os.environ["RELAY_DB_PASSWORD_FILE"])
    )
    check(len(secret) >= 24, "Set a random database password.", 503)
    # Host selection is explicit and cluster mode mandates server certificate verification.
    return await asyncpg.create_pool(
        host=service_host("PG"),
        port=port("RELAY_PG_PORT", 5432),
        user="relay",
        database="relay_target" if target else "relay",
        password=secret,
        ssl=db_tls(),
        min_size=1,
        max_size=1 if target else 8,
        init=setup,
        timeout=6,
        command_timeout=15,
        server_settings={
            "application_name": "relay-12-eval",
            "search_path": "public",
            "relay.protocol": "12",
            "TimeZone": "UTC",
        },
    )


async def connect_temporal(*, lazy=False):
    return await Client.connect(
        service_host("TEMPORAL") + ":" + str(port("RELAY_TEMPORAL_PORT", 7233)),
        namespace=os.getenv("RELAY_NAMESPACE", "default"),
        tls=engine_tls(),
        lazy=lazy,
    )


def oidc_subject(token):
    """Verify a JWT access token against an operator-pinned offline JWKS. Never fetch keys."""
    import jwt

    try:
        issuer, audience = os.environ["RELAY_ISSUER"], os.environ["RELAY_AUDIENCE"]
        check(issuer and audience, "Missing issuer or audience.")
        header = jwt.get_unverified_header(token)
        check(
            header.get("alg") == "RS256" and isinstance(header.get("kid"), str),
            "Invalid JWT.",
        )
        jwks = json.loads(Path(os.environ["RELAY_JWKS"]).read_text())["keys"]
        keys = [
            k
            for k in jwks
            if k.get("kid") == header["kid"]
            and k["kty"] == "RSA"
            and k.get("use", "sig") == "sig"
            and k.get("alg", "RS256") == "RS256"
        ]
        check(len(keys) == 1, "No unique signing key.")
        claims = jwt.decode(
            token,
            jwt.PyJWK.from_dict(keys[0], algorithm="RS256").key,
            algorithms=["RS256"],
            audience=audience,
            issuer=issuer,
            options={"require": ["exp", "sub", "iat", "iss", "aud"]},
        )
        check(isinstance(claims["sub"], str) and claims["sub"], "Invalid subject.")
        return claims["sub"]
    except Exception:
        raise Problem("Invalid identity token.", 401) from None


async def authenticate(pool, token, team=None):
    check(
        isinstance(token, str) and 0 < len(token) <= 8192,
        "Sign in with your own access token.",
        401,
    )
    mode = os.getenv("RELAY_AUTH", "local")
    if mode == "local":
        digest = hashlib.sha256(token.encode()).hexdigest()
        row = await pool.fetchrow(
            "SELECT actor,team,role FROM members WHERE token_hash=$1 AND active", digest
        )
    elif mode == "oidc":
        row = await pool.fetchrow(
            "SELECT actor,team,role FROM members WHERE subject=$1 AND active",
            oidc_subject(token),
        )
    else:
        raise Problem("Invalid authentication configuration.", 503)
    check(row, "Invalid or disabled account.", 401)
    p = Principal(row["team"], row["actor"], row["role"])
    p.require("read")
    check(not team or team == p.team, "Team denied.", 403)
    return p


async def authorized(conn, cmd, grant, *, lock=False):
    """Recheck the active role and exact admitted request at every sensitive boundary."""
    from relay.contracts import fingerprint

    if cmd.get("digest") != fingerprint(
        {k: v for k, v in cmd.items() if k != "digest"}
    ):
        return False
    row = await conn.fetchrow(
        """
        SELECT m.role FROM members m JOIN requests r ON r.actor=m.actor AND r.team=m.team
        WHERE m.active AND m.actor=$1 AND m.team=$2 AND r.event_id=$3 AND r.work_id=$4
        AND r.digest=$5 AND r.failure IS NULL"""
        + (" FOR SHARE OF m" if lock else ""),
        cmd["actor"],
        cmd["team"],
        cmd["event_id"],
        cmd["id"],
        cmd["digest"],
    )
    return bool(
        row
        and row["role"] == cmd["role"]
        and grant in Principal(cmd["team"], cmd["actor"], row["role"]).grants
    )
