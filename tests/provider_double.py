# SPDX-License-Identifier: Apache-2.0
"""Protocol fixtures only. No vendor hosts are contacted. Real clients serialize and sign."""

import json
import struct
import zlib
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
import sys, os
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from relay.model_wire import main
from relay.routing import TOOLS


def frames(work, first, bedrock=False):
    function = dict(
        decision="propose",
        reason="Review the synthetic incident.",
        refs=["ticket", "change", "metric"],
    )
    args = json.dumps({"work_id": work})
    if bedrock:
        yield dict(messageStart=dict(role="assistant"))
        if first:
            for i, name in enumerate(TOOLS):
                yield dict(
                    contentBlockStart=dict(
                        contentBlockIndex=i,
                        start=dict(toolUse=dict(name=name, toolUseId=f"turn_{i}")),
                    )
                )
                for part in [args[:5], args[5:]]:
                    yield dict(
                        contentBlockDelta=dict(
                            contentBlockIndex=i, delta=dict(toolUse=dict(input=part))
                        )
                    )
                yield dict(contentBlockStop=dict(contentBlockIndex=i))
        else:
            for part in [json.dumps(function)[:8], json.dumps(function)[8:]]:
                yield dict(
                    contentBlockDelta=dict(contentBlockIndex=0, delta=dict(text=part))
                )
            yield dict(contentBlockStop=dict(contentBlockIndex=0))
        yield dict(messageStop=dict(stopReason="tool_use" if first else "end_turn"))
        yield dict(
            metadata=dict(
                usage=dict(
                    inputTokens=51,
                    outputTokens=13,
                    totalTokens=70,
                    cacheReadInputTokens=4,
                    cacheWriteInputTokens=2,
                ),
                metrics=dict(latencyMs=54),
            )
        )
        return

    def chat(data, stop=None):
        return dict(choices=[dict(index=0, delta=data, finish_reason=stop)])

    yield chat(dict(role="assistant", content=None))
    if first:
        yield chat(
            dict(
                tool_calls=[
                    dict(
                        index=i,
                        id=f"turn_{i}",
                        type="function",
                        function=dict(name=name, arguments=""),
                    )
                    for i, name in enumerate(TOOLS)
                ]
            )
        )
        for part in [args[:6], args[6:]]:
            yield chat(
                dict(
                    tool_calls=[
                        dict(index=i, function=dict(arguments=part)) for i in (2, 0, 1)
                    ]
                )
            )
    else:
        for part in [json.dumps(function)[:7], json.dumps(function)[7:]]:
            yield chat(dict(content=part))
    yield chat({}, "tool_calls" if first else "stop")
    yield dict(
        choices=[],
        usage=dict(
            prompt_tokens=55,
            completion_tokens=15,
            total_tokens=70,
            prompt_tokens_details={"cached_tokens": 4},
        ),
    )


def sse_data(work, first):
    return (
        b": heartbeat\r\n\r\n"
        + b"".join(
            b"data: " + json.dumps(x).encode() + b"\r\n\r\n"
            for x in frames(work, first)
        )
        + b"data: [DONE]\r\n\r\n"
    )


def eventwire(event):
    name, data = next(iter(event.items()))
    headers = {
        ":message-type": "event",
        ":event-type": name,
        ":content-type": "application/json",
    }
    head = b"".join(
        bytes([len(k)]) + k.encode() + b"\x07" + struct.pack(">H", len(v)) + v.encode()
        for k, v in headers.items()
    )
    body = json.dumps(data).encode()
    pre = struct.pack(">II", len(head) + len(body) + 16, len(head))
    msg = pre + struct.pack(">I", zlib.crc32(pre)) + head + body
    return msg + struct.pack(">I", zlib.crc32(msg))


class Raw:
    def __init__(self, data):
        self.body = data

    def stream(self, *args, **kwargs):
        for i in range(0, len(self.body), 83):
            yield self.body[i : i + 83]

    def close(self):
        pass


def verify(data, packet, aws):
    initial = not packet["proof"]
    text = json.dumps(data)
    assert packet["work"] in text and "UNTRUSTED_GOAL" not in text
    if initial:
        tools = data["toolConfig"]["tools"] if aws else data["tools"]
        assert [x["toolSpec" if aws else "function"]["name"] for x in tools] == list(
            TOOLS
        )
        assert "series" not in text
    else:
        assert "series" in text and all("turn_" + str(i) in text for i in range(3))
        if aws:
            assert len(data["messages"][-1]["content"]) == 3
        else:
            assert len(data["messages"]) == 5 and "tools" not in data


def intercepted(packet, mode="normal"):
    import httpx
    from botocore.awsrequest import AWSResponse
    from botocore.httpsession import URLLib3Session

    checks = []

    def aws(_, req):
        assert (
            req.method == "POST"
            and urlsplit(req.url).netloc == "bedrock-runtime.us-east-1.amazonaws.com"
            and req.url.endswith("/converse-stream")
        )
        assert "/model/amazon.nova-pro-v1" in req.url
        h = req.headers["Authorization"].decode()
        assert (
            h.startswith("AWS4-HMAC-SHA256 Credential=FAKE")
            and "/us-east-1/bedrock/aws4_request" in h
            and "Signature=" in h
        )
        assert req.headers["X-Amz-Security-Token"] == b"synthetic-session"
        verify(json.loads(req.body), packet, True)
        checks.append("signed")
        if mode in ("auth", "throttled"):
            code = "AccessDeniedException" if mode == "auth" else "ThrottlingException"
            return AWSResponse(
                req.url,
                403 if mode == "auth" else 429,
                {"content-type": "application/json", "x-amzn-errortype": code},
                Raw(b'{"message":"SENSITIVE-SENTINEL"}'),
            )
        events = frames(packet["work"], not packet["proof"], True)
        return AWSResponse(
            req.url,
            200,
            {"content-type": "application/vnd.amazon.eventstream"},
            Raw(b"".join(map(eventwire, events))),
        )

    def op(_, req):
        assert (
            req.method == "POST"
            and str(req.url) == "https://api.openai.com/v1/chat/completions"
        )
        assert (
            req.headers["authorization"]
            == "Bearer "
            + (Path(os.environ["RELAY_OPENAI_KEY_DIR"]) / (packet["team"] + ".openai"))
            .read_text()
            .strip()
        )
        body = json.loads(req.content)
        assert (
            body["store"] is False
            and body["stream"]
            and body["model"] == "gpt-4.1-mini"
        )
        verify(body, packet, False)
        checks.append("bearer")
        if mode != "normal":
            return httpx.Response(
                {"auth": 401, "throttled": 429, "redirect": 307}[mode],
                headers={"location": "https://not-permitted.invalid"},
                content=b"SENSITIVE-SENTINEL",
            )
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            stream=httpx.ByteStream(sse_data(packet["work"], not packet["proof"])),
        )

    with ExitStack() as s:
        s.enter_context(
            patch(
                "socket.socket.connect", side_effect=AssertionError("No vendor network")
            )
        )
        s.enter_context(patch.object(URLLib3Session, "send", aws))
        s.enter_context(patch.object(httpx.HTTPTransport, "handle_request", op))
        result = main(packet)
    assert checks == (["signed"] if packet["provider"] == "bedrock" else ["bearer"]), (
        checks
    )
    assert "SENSITIVE-SENTINEL" not in str(result)
    return result


if __name__ == "__main__":
    assert __debug__
    packet = json.load(sys.stdin)
    assert (
        "RELAY_DB_PASSWORD_FILE" not in os.environ and "RELAY_GRANT" not in os.environ
    )
    assert ("AWS_ACCESS_KEY_ID" in os.environ) == (packet["provider"] == "bedrock")
    assert ("RELAY_OPENAI_KEY_DIR" in os.environ) == (packet["provider"] == "openai")
    print(json.dumps(intercepted(packet)))
