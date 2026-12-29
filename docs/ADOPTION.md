# Native trial and local Compose

For the primary deployment see [Kubernetes](KUBERNETES.md). The following commands apply to the local profile. Use a private non-root Linux x86-64 host. The profile binds the API and its clients to IPv4 loopback. Restrict local users and processes. Do not expose PostgreSQL or unauthenticated Temporal to other users. All downloads are acquisition steps on a connected build machine. Mirror them under your organization's control before isolated use.

## Native prerequisites

Tested against Python 3.12, PostgreSQL 16.16 and Temporal CLI 1.11.0 with OSS Server 1.33.0. Set `PG_BIN` to the directory containing `postgres`, `initdb`, `pg_ctl`, `psql`, `pg_dump`, `pg_restore` and `createdb`. If necessary, the upstream PostgreSQL release can be built without installing anything system-wide. Use an empty tools directory outside the project. A C compiler, GNU make, Perl, tar and bzip2 are needed.

```sh
set -eu
mkdir -p "$HOME/relay-tools/cli"
cd "$HOME/relay-tools"
curl -fL https://ftp.postgresql.org/pub/source/v16.16/postgresql-16.16.tar.bz2 -o pg.tar.bz2
echo "9d5cd8633043b75740d5d59749c6b7365e6aeb53c47098b1a5e80bb18f87881a  pg.tar.bz2" | sha256sum -c -
tar xjf pg.tar.bz2
(cd postgresql-16.16 && ./configure --prefix="$HOME/relay-tools/pg" --without-icu --without-readline --without-zlib CFLAGS=-O1 && make -s -j3 install)
curl -fL https://github.com/temporalio/cli/releases/download/v1.11.0/temporal_cli_1.11.0_linux_amd64.tar.gz -o cli.tar.gz
echo "aa4f18975ef08c367052549568e06f94038a6c3755c4581fa1556f5eb62fa24f  cli.tar.gz" | sha256sum -c -
tar xzf cli.tar.gz -C cli temporal LICENSE
export PG_BIN="$HOME/relay-tools/pg/bin" TEMPORAL_BIN="$HOME/relay-tools/cli/temporal"
"$PG_BIN/postgres" --version
"$TEMPORAL_BIN" --version
```

Go back to the source directory, create the venv and install the shared lock as in the README. Use the two exports above in place of path discovery. `python tools/try_shared.py --check` runs through the seeded approval state via the shared terminal client, then cleans up. Omit `--check` to keep the services running. The trial reserves the bootstrap login for setup and test inspection. Relay connects as a separate NOSUPERUSER NOBYPASSRLS role named `relay`. Keep prior histories and databases separate. Initialize two new databases. Review [the empty-schema exception and restore limits](RECOVERY.md). It starts Temporal's development server with version checks disabled. That server uses its own local history file. The application never uses SQLite in shared mode.

## Persistent reference with Compose

This topology requires a current Compose v2 implementation with `--wait`, digest-pinned Linux AMD64 images, an internal network that supports loopback port forwarding and the same host Python venv. The API and worker stay on the host. The two database services use separate volumes and networks. The app uses a non-superuser database owner. The history bootstrap service has broad access to its own database. This is a single-host evaluation configuration. The Docker engine was unavailable during verification.

1. Mirror both image digests from `deploy/compose.yaml`. On a connected staging engine, pull each exact `image:` value with `docker pull --platform linux/amd64`. Preserve manifest digests through transfer. On the target verify both exact references with `docker image inspect`. The reference uses `pull_policy: never`. Validate host port isolation with the selected engine.
2. In the activated venv, create a **new directory** for secrets and start the databases and Temporal. The administration tool refuses to overwrite an existing directory. Store these secrets outside the source tree. Compose environment values can be read by engine administrators, including through expanded config output.

```sh
umask 077
export RELAY_PRIVATE="$HOME/.relay-v12-eval-private"
python deploy/create_config.py "$RELAY_PRIVATE"
export RELAY_DB_PASSWORD_FILE="$RELAY_PRIVATE/db-pass"
docker compose --env-file "$RELAY_PRIVATE/compose.env" -f deploy/compose.yaml config --quiet
docker compose --env-file "$RELAY_PRIVATE/compose.env" -f deploy/compose.yaml up -d --wait --pull never
python multi.py init
python multi.py member atlas operator avi --out "$RELAY_PRIVATE/avi"
python multi.py member atlas lead bea --out "$RELAY_PRIVATE/bea"
python multi.py member harbor lead cal --out "$RELAY_PRIVATE/cal"
python multi.py member atlas viewer dev --out "$RELAY_PRIVATE/dev"
```

3. Distribute only individual files using your private mechanism. In separate terminals with the same venv, private database password file and profile, run `python multi.py worker` and `python multi.py serve`. Visit http://127.0.0.1:8765/ and select **New run**. Seed by posting a signal as Avi using [the client](API.md). More worker processes can poll the same task queue. Additional API processes need distinct `--port` values. Restart using the existing secrets and volumes, skipping member creation. Use `python multi.py revoke avi` to disable an actor. Use `python multi.py export atlas` for local JSON Lines telemetry.
4. Stop API and workers, then `docker compose --env-file "$RELAY_PRIVATE/compose.env" -f deploy/compose.yaml down`. Volumes persist. For reset prefer a fresh Compose project name with `-p` and new credentials after stopping the previous project. Deleting volumes loses all investigation state. Back up Temporal history, application projections and membership together. Restore to a separate environment and reconcile target receipts first.

For independently provisioned services supply two private databases `relay` and `relay_target` on the same endpoint owned by a login named `relay`, and the `default` Temporal namespace. Provision via supported upstream migrations. Set `RELAY_PG_PORT` and `RELAY_TEMPORAL_PORT` for trusted local listeners or separately managed authenticated sidecars. Ports default to 5432 and 7233. A password file must be a private regular file, at least 24 random characters. No remote DSN, fallback engine or embedded identity is accepted. Test service connections before onboarding users.

## Identity and advice profiles

`RELAY_PROFILE=self-hosted`, `RELAY_AUTH=local`, `RELAY_PROVIDER=rules`, `RELAY_TOOLS=direct` and `RELAY_EXECUTION=disabled` are the effective shared defaults. Use `RELAY_TOOLS=mcp` for DSH and routed profiles. Unset unused model and JWT variables. The process rejects ambiguous configurations. Use the same provider across API and workers. The API alone accepts the optional `RELAY_MCP=enabled` setting for [client access](API.md). No application option enables arbitrary execution.

**Self-hosted token issuer.** Install `requirements-oidc.lock` alongside the shared lock. Configure `RELAY_AUTH=oidc`, `RELAY_ISSUER` (exact issuer), `RELAY_AUDIENCE` (dedicated access-token audience) and `RELAY_JWKS` (trusted local JWKS file). Create a subject mapping with `python multi.py member atlas operator avi --subject 'stable-subject'` in a fresh deployment. A subject is scoped to one configured issuer. Reprovision before changing issuers. Users supply an RS256 JWT access token issued for this API. Never accept an ID token for that audience. Publish an overlapping key set before rotation and replace it atomically. The API checks the signature, unique key ID, issuer, audience, expiry, issuance time and active subject mapping. Map only a single issuer per database. No provider discovery, login flow, refresh, introspection or automatic key rotation is implemented. Short token lifetimes and immediate membership revocation are operator responsibilities.

**Local advice endpoint.** With a separately licensed and approved local GGUF file and [llama.cpp v1.2.0](https://github.com/ggml-org/llama.cpp/blob/v1.2.0/tools/server/README.md), a compatible example is `llama-server -m /models/approved.gguf --alias relay-local --host 127.0.0.1 --port 11434`. Use an isolated host, restricted model directory and deployment-specific resource limits. Record the exact weight digest, source, license, use restrictions, tokenizer and derivatives before use. No particular model is selected or distributed. For a zero-weight wire test use `python tools/fixture_model.py` instead. Set `RELAY_PROVIDER=local`, `RELAY_MODEL=relay-local` and `RELAY_MODEL_URL=http://127.0.0.1:11434/v1` on API and workers. The client only posts to the loopback chat-completions path with an 8-second timeout, 64 KiB response cap and no forwarding or tools. A malformed or unavailable model can cause activity retries. Test before adopting large models.

**Optional DSH.** Review [the separate terms](../THIRD_PARTY.md) before installing `python -m pip install -r requirements-shared.lock -r requirements-mcp.lock -r requirements-dsh.lock`. Set `RELAY_PROVIDER=dsh` and `RELAY_TOOLS=mcp`. The trusted bridge runs a pinned pre-release binary in a fresh temporary directory with a minimal environment, a loopback streaming responder, no inherited user credentials and three single-attempt read tools. Inspect **Execution receipts** in a run. This adapter intentionally has no external model or shell operation. Its runtime process has the OS user's underlying rights. Do not run it on a sensitive host. A container, sandbox or gateway integration would require its own verification.

**Routed investigator.** Follow the [separate configuration and offline tests](PROVIDERS.md). No hosted route belongs in a disconnected environment.

## Disconnected operation

On a matching staging host use `python -m pip download -d wheelhouse -r requirements-shared.lock` and append each approved optional `-r` pair. Mirror Python, native tools, wheels and any images with hashes. Inside the isolated environment install via `python -m pip install --no-index --find-links wheelhouse -r requirements-shared.lock`. Keep the wheelhouse outside the source release. Set `PIP_NO_INDEX=1`, `PIP_DISABLE_PIP_VERSION_CHECK=1` and `TEMPORAL_VERSION_CHECK_DISABLED=1` for runtime processes. No internet is needed by the rules path. Deny external traffic independently at the VM or network layer and verify [the isolated smoke test](TESTING.md). Disable optional collectors and browser updates. An application URL allowlist alone cannot enforce network isolation.

Shared memory defaults to RELAY_MEMORY_PROVIDER=postgres-exact. This is the sole supported option. See [provider boundaries and retention](KNOWLEDGE.md).
