# SPDX-License-Identifier: Apache-2.0
"""Allow only explicitly selected local or in-cluster service addresses."""

import os
from pathlib import Path
import re
import ssl
from temporalio.service import TLSConfig
from relay.contracts import check

MOUNT = Path("/run/relay")


def cluster():
    mode = os.getenv("RELAY_DEPLOYMENT", "local")
    check(mode in ("local", "kubernetes"), "Unknown deployment profile.")
    return mode == "kubernetes"


def service_host(component):
    if not cluster():
        check(
            "RELAY_" + component + "_HOST" not in os.environ,
            "Remote hosts require the Kubernetes profile.",
        )
        return "127.0.0.1"
    host = os.environ["RELAY_" + component + "_HOST"]
    check(
        re.fullmatch(r"[a-z0-9][a-z0-9-]*\.[a-z0-9][a-z0-9-]*\.svc\.[a-z0-9.-]+", host),
        "Require an in-cluster service DNS name.",
    )
    return host


def hosts(port):
    if cluster():
        values = [f"{service_host('API')}:{port}"]
        ingress = os.environ.get("RELAY_HTTPS_AUTHORITY")
        if ingress:
            check(re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?", ingress), "Invalid TLS authority.")
            values.append(ingress)
        return values
    return [f"127.0.0.1:{port}", f"localhost:{port}"]


def mounted(name):
    # Kubernetes projected Secret files resolve through an atomic symlink within the volume.
    path = (MOUNT / name).resolve(strict=True)
    check(
        path.is_relative_to(MOUNT) and path.is_file() and path.stat().st_mode & 0o037 == 0,
        "Unsafe projected Secret mode or path.",
        503,
    )
    return path


def db_tls():
    if not cluster():
        return False
    context = ssl.create_default_context(cafile=str(mounted("postgres-ca.crt")))
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


def engine_tls():
    return (
        TLSConfig(
            server_root_ca_cert=mounted("temporal-ca.crt").read_bytes(),
            client_cert=mounted("temporal-client.crt").read_bytes(),
            client_private_key=mounted("temporal-client.key").read_bytes(),
        )
        if cluster()
        else False
    )


def server_options():
    if cluster():
        return dict(
            host="0.0.0.0", ssl_certfile=str(mounted("api.crt")), ssl_keyfile=str(mounted("api.key"))
        )
    return dict(host="127.0.0.1")
