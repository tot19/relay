# SPDX-License-Identifier: Apache-2.0
"""A real DSH tool loop with a deterministic, local Messages-compatible responder."""

import hmac
import json
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from deepseek_harness import DeepSeekHarness

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from relay.contracts import EVIDENCE, check, fingerprint
from relay.policy import assess

TOOLS = tuple("mcp__relay__read_" + key for key in EVIDENCE)


def chunks(block, suffix):
    # Streaming protocol counters are placeholders and never enter the cost ledger.
    is_tool = block["type"] == "tool_use"
    message = dict(
        id="msg_relay_" + str(suffix),
        type="message",
        role="assistant",
        content=[],
        model="relay-fixture",
        stop_reason=None,
        stop_sequence=None,
        usage=dict(input_tokens=1, output_tokens=0),
    )
    yield "message_start", {"message": message}
    if is_tool:
        start = dict(block, input={})
        delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
    else:
        start = {"type": "text", "text": ""}
        delta = {"type": "text_delta", "text": block["text"]}
    yield "content_block_start", dict(index=0, content_block=start)
    yield "content_block_delta", dict(index=0, delta=delta)
    yield "content_block_stop", dict(index=0)
    yield (
        "message_delta",
        dict(
            delta=dict(
                stop_reason="tool_use" if is_tool else "end_turn", stop_sequence=None
            ),
            usage=dict(output_tokens=1),
        ),
    )
    yield "message_stop", {}


class Scenario:
    """Request one tool per step. The initial prompt contains no evidence or answers."""

    def __init__(self, wid, goal, plan=None):
        self.plan = plan
        self.wid = wid
        self.prompt = "Review synthetic work " + wid + ".\nGoal: " + json.dumps(goal)
        self.calls = []
        self.records = {}
        self.answer = None

    def next_block(self, request):
        names = [t["name"] for t in request.get("tools", [])]
        check(sorted(names) == sorted(TOOLS), "Unexpected DSH tool catalog.")
        messages = request["messages"]
        check(
            self.answer is None and len(messages) == 1 + 2 * len(self.calls),
            "Unexpected turn.",
        )
        check(messages[0]["content"][0]["text"] == self.prompt, "Unexpected prompt.")
        if self.calls:
            blocks = messages[-1]["content"]
            check(
                len(blocks) == 1 and blocks[0]["type"] == "tool_result",
                "Missing tool response.",
            )
            returned = blocks[0]
            check(
                returned["tool_use_id"] == self.calls[-1]["call_id"]
                and not returned.get("is_error"),
                "Rejected or mismatched tool response.",
            )
            content = returned["content"]
            check(
                len(content) == 1 and content[0]["type"] == "text",
                "Expected a single JSON record.",
            )
            record = json.loads(content[0]["text"])
            self.calls[-1]["sha256"] = fingerprint(record)
            self.records[EVIDENCE[len(self.calls) - 1]] = record
        if len(self.calls) < len(TOOLS):
            name = TOOLS[len(self.calls)]
            if self.plan is not None:
                tool = self.plan[len(self.calls)]
                check(
                    tool["name"] == name and tool["input"] == {"work_id": self.wid},
                    "Invalid provider plan.",
                )
                call_id = tool["id"]
            else:
                call_id = "toolu_" + secrets.token_hex(8)
            self.calls.append({"call_id": call_id, "name": name})
            return {
                "type": "tool_use",
                "id": call_id,
                "name": name,
                "input": {"work_id": self.wid},
            }
        self.answer = (
            assess(self.records)
            if self.plan is None
            else {"verified": fingerprint(self.records)}
        )
        return {"type": "text", "text": json.dumps(self.answer)}

    def verify(self, result):
        check(
            result.finish_reason == "completed"
            and self.answer is not None
            and json.loads(result.final_response) == self.answer,
            "Incomplete DSH turn.",
        )
        actual = [e["data"] for e in result.events if e["type"] == "tool/call"]
        check(
            len([e for e in result.events if e["type"] == "tool/result"]) == len(TOOLS),
            "Missing result events.",
        )
        for event, call in zip(actual, self.calls, strict=True):
            check(
                event["name"] == call["name"]
                and event["callId"] == call["call_id"]
                and json.loads(event["arguments"]) == {"work_id": self.wid},
                "Mismatched DSH call.",
            )


def run(packet):
    scenario = Scenario(packet["work_id"], packet["goal"], packet.get("plan"))
    nonce = secrets.token_hex(32)

    class Model(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/v1/messages" or not hmac.compare_digest(
                self.headers.get("x-api-key", "").encode(), nonce.encode()
            ):
                return self.send_error(403)
            try:
                size = int(self.headers["Content-Length"])
                check(0 < size <= 256_000, "Bad message size.")
                block = scenario.next_block(json.loads(self.rfile.read(size)))
            except Exception:
                return self.send_error(400)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for kind, event in chunks(block, len(scenario.records)):
                body = json.dumps(dict(type=kind, **event))
                self.wfile.write(f"event: {kind}\ndata: {body}\n\n".encode())

    home = Path.cwd()
    with HTTPServer(("127.0.0.1", 0), Model) as model:
        threading.Thread(target=model.serve_forever, daemon=True).start()
        with DeepSeekHarness(
            dsh_home=str(home / "harness"),
            cwd=str(home),
            runtime_cwd=str(home),
            profile="sdk-minimal",
            patches=(str(HERE / "dsh.patch.yml"),),
            provider="deepseek-official",
            model="relay-fixture",
            max_tokens=512,
            base_url=f"http://127.0.0.1:{model.server_port}/v1",
            api_key=nonce,
            initialize_timeout_seconds=10,
            request_timeout_seconds=10,
        ) as harness:
            result = harness.run(scenario.prompt, session_id=packet["session_id"])
            check(result.session_id == packet["session_id"], "Different DSH session.")
            scenario.verify(result)
            return {
                "session_id": result.session_id,
                "calls": scenario.calls,
                "advice": scenario.answer,
                "records": scenario.records,
            }


if __name__ == "__main__":
    print(json.dumps(run(json.load(sys.stdin))))
