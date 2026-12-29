#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Sourced by the official Postgres entry point on a fresh application volume.
(
  set -eu
  psql -v ON_ERROR_STOP=1 --username postgres --dbname postgres <<'SQL'
\getenv relay_secret RELAY_APP_PASSWORD
CREATE ROLE relay LOGIN PASSWORD :'relay_secret' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE DATABASE relay OWNER relay;
CREATE DATABASE relay_target OWNER relay;
REVOKE CONNECT ON DATABASE relay_target FROM PUBLIC;
GRANT CONNECT ON DATABASE relay_target TO relay;
REVOKE CONNECT ON DATABASE relay FROM PUBLIC;
GRANT CONNECT ON DATABASE relay TO relay;
SQL
)
