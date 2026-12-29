# SPDX-License-Identifier: Apache-2.0
"""Loopback-only OpenAI chat completions wire fixture. Does no inference."""

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from relay.policy import assess


class Reply(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            size = int(self.headers.get("content-length", "0"))
            if not (self.path == "/v1/chat/completions" and 0 < size <= 65536):
                return self.send_error(400)
            request = json.loads(self.rfile.read(size))
            evidence = json.loads(request["messages"][-1]["content"])["evidence"]
            reply = {
                "choices": [{"message": {"role": "assistant", "content": json.dumps(assess(evidence))}}]
            }
        except Exception:
            return self.send_error(400)
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=11434)
    with HTTPServer(("127.0.0.1", parser.parse_args().port), Reply) as httpd:
        httpd.serve_forever()
