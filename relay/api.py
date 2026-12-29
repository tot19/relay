# SPDX-License-Identifier: Apache-2.0
"""Small loopback-only HTTP entry point. No generic filesystem handler or update route."""

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .contracts import ROOT, Problem, check, identifier, identity
from .storage import pack

WEB = {
    "": ("index.html", "text/html"),
    "app.js": ("app.js", "text/javascript"),
    "style.css": ("style.css", "text/css"),
    "mark.svg": ("mark.svg", "image/svg+xml"),
}


def number(s):
    check(s.isascii() and s.isdigit() and len(s) <= 9, "Invalid number.")
    return int(s)


def endpoint(lab, p, method, path, body):
    def fields(required=(), optional=()):
        check(
            isinstance(body, dict) and set(required) <= body.keys() <= set(required) | set(optional),
            "Missing or unexpected request fields.",
        )
        return body

    if method == "GET":
        match path:
            case ["board"]:
                return lab.dashboard(p)
            case ["work", wid]:
                return lab.show(p, wid)
            case ["work", wid, "evidence", rev, kind]:
                return lab.artifact(p, wid, number(rev), kind)
            case ["eval", run_id]:
                return lab.report(p, number(run_id))
    if method == "POST":
        match path:
            case ["signals"]:
                return lab.intake(p, **fields(["case"], ["seq", "incident", "event_id", "defer"]))
            case ["requests"]:
                fields(["case", "goal"], ["event_id", "defer"])
                check(isinstance(body["goal"], str), "Provide a request goal.")
                return lab.intake(p, **body)
            case ["work", wid, "approve"]:
                lab.approve(p, identifier(wid), **fields(["rev"]))
                return lab.show(p, wid)
            case ["work", wid, "review"]:
                lab.review(p, identifier(wid), **fields(["rev", "verdict", "seconds"], ["comment"]))
                return lab.show(p, wid)
            case ["work", wid, "retry"]:
                fields()
                lab.retry(p, identifier(wid))
                return lab.show(p, wid)
            case ["work", wid, "propose"]:
                fields()
                return lab.propose(p, identifier(wid))
            case ["skills", name, version, "publish"]:
                fields()
                lab.publish(p, name, number(version))
                return {"published": True}
            case ["eval"]:
                return lab.evaluate(p, **fields([], ["trials"]))
    raise Problem("Route not found.", 404)


def make_server(lab, port=8765):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Relay"
        sys_version = ""

        def setup(self):
            super().setup()
            self.connection.settimeout(15)

        def log_message(self, *args):
            pass

        def send_bytes(self, data, mime, status=200):
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; frame-ancestors 'none'; "
                "object-src 'none'; base-uri 'none'; form-action 'none'",
            )
            self.end_headers()
            self.wfile.write(data)

        def reply(self, data, status=200):
            self.send_bytes(pack(data).encode("utf-8"), "application/json", status)

        def handle_api(self):
            host = self.headers.get("Host")
            check(
                host in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"},
                "Loopback hosts only.",
                403,
            )
            check(
                self.headers.get("Origin", "http://" + host) == "http://" + host,
                "Cross-origin request refused.",
                403,
            )
            target = urlsplit(self.path)
            check(not target.scheme and not target.netloc and not target.query, "Invalid request path.")
            path = target.path[1:]
            if self.command == "GET" and path in WEB:
                filename, mime = WEB[path]
                return self.send_bytes((ROOT / "web" / filename).read_bytes(), mime)
            if path == "health" and self.command == "GET":
                return self.reply({"status": "ok"})
            check(path.startswith("api/"), "Route not found.", 404)
            auth = self.headers.get("Authorization", "")
            p = identity(
                self.headers.get("X-Relay-Team"), auth[7:] if auth.startswith("Bearer ") else ""
            )
            body = {}
            if self.command == "POST":
                check(
                    self.headers.get("X-Relay-Client") == "1"
                    and self.headers.get_content_type() == "application/json",
                    "Use JSON and X-Relay-Client: 1.",
                    403,
                )
                check("Transfer-Encoding" not in self.headers, "Chunked bodies unsupported.")
                size = number(self.headers.get("Content-Length", "0"))
                check(0 < size <= 16384, "Limit JSON to 16 KiB.", 413)
                try:
                    body = json.loads(self.rfile.read(size))
                except (ValueError, RecursionError):
                    raise Problem("Malformed JSON.") from None
            self.reply(endpoint(lab, p, self.command, path[4:].split("/"), body))

        def do_GET(self):
            try:
                self.handle_api()
            except Problem as exc:
                self.reply({"error": str(exc)}, exc.status)
            except (ConnectionError, TimeoutError):
                return
            except Exception as exc:
                logging.error("Request failed (%s)", type(exc).__name__)
                self.reply({"error": "Internal lab error. Check configuration."}, 500)

        do_POST = do_GET

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(lab, port):
    stop = threading.Event()

    def worker():
        while not stop.wait(2):
            try:
                lab.recover()
            except Exception as exc:
                logging.error("Recovery paused (%s)", type(exc).__name__)

    with make_server(lab, port) as server:
        thread = threading.Thread(target=worker, daemon=True, name="relay-recovery")
        thread.start()
        print(f"Relay Ops Lab · http://127.0.0.1:{server.server_port} · synthetic data only", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            thread.join(2)
