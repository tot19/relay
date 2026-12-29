# SPDX-License-Identifier: Apache-2.0
"""Single assistant turn parsers. Never emit a tool until the whole turn validates."""

from .contracts import check, integer
from .routing import approved_calls, strict


def count(v):
    return integer(v, 0, 100_000_000)


def usage(raw, bedrock):
    if raw is None:
        return None
    check(type(raw) is dict, "Invalid usage.")
    a, b, t = (
        ("inputTokens", "outputTokens", "totalTokens")
        if bedrock
        else ("prompt_tokens", "completion_tokens", "total_tokens")
    )
    inp, out, total = (count(raw[k]) for k in (a, b, t))
    if bedrock:
        read = raw.get("cacheReadInputTokens")
        write = raw.get("cacheWriteInputTokens")
    else:
        details = (
            {}
            if raw.get("prompt_tokens_details") is None
            else raw["prompt_tokens_details"]
        )
        check(type(details) is dict, "Invalid token details.")
        read = details.get("cached_tokens")
        write = None
    for v in read, write:
        if v is not None:
            count(v)
    check(
        total == inp + out + (int(read or 0) + int(write or 0) if bedrock else 0),
        "Invalid usage total.",
    )
    if not bedrock and read is not None:
        check(read <= inp, "Invalid cache count.")
    return dict(
        input_tokens=total - out,
        provider_input_tokens=inp,
        output_tokens=out,
        total_tokens=total,
        cached_read_tokens=read,
        cache_write_tokens=write,
    )


def aggregate(rounds):
    values = {}
    for name in (
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "cached_read_tokens",
        "cache_write_tokens",
    ):
        items = [(r or {}).get(name) for r in rounds]
        values[name] = sum(items) if all(x is not None for x in items) else None
    return dict(**values, cost_usd=None, rounds=rounds)


def delta(current, text):
    check(
        type(text) is str and len(current) + len(text) <= 4096,
        "Invalid output fragment.",
    )
    return current + text


def validated(first, work, stop, content, calls, raw, bedrock):
    expected = (
        ("tool_use" if first else "end_turn")
        if bedrock
        else ("tool_calls" if first else "stop")
    )
    check(stop == expected, "Incomplete response.")
    if first:
        check(not content.strip(), "Unexpected first-turn text.")
        value = approved_calls(calls, work)
    else:
        check(not calls, "Unexpected follow-up tool.")
        value = strict(content)
        check(
            type(value) is dict and set(value) == {"decision", "refs", "reason"},
            "Unexpected model response.",
        )
    return dict(value=value, usage=usage(raw, bedrock))


def chat(events, work, first):
    calls = {}
    text = ""
    stop = raw = None
    done = False
    for i, line in enumerate(events):
        check(i < 1024 and not done, "Unexpected data after stream.")
        if line == "[DONE]":
            done = True
            continue
        ev = strict(line)
        check(
            "error" not in ev
            and ev.get("object", "chat.completion.chunk") == "chat.completion.chunk",
            "Stream refused.",
        )
        choices = ev["choices"]
        check(
            isinstance(choices, list) and len(choices) <= 1, "Single response required."
        )
        if choices:
            c = choices[0]
            check(stop is None and count(c["index"]) == 0, "Unexpected choice.")
            d = c["delta"]
            check(
                set(d)
                <= {
                    "role",
                    "content",
                    "tool_calls",
                    "refusal",
                    "function_call",
                    "reasoning_content",
                    "reasoning",
                }
                and not any(
                    d.get(k)
                    for k in (
                        "refusal",
                        "function_call",
                        "reasoning_content",
                        "reasoning",
                    )
                )
                and d.get("role", "assistant") == "assistant",
                "Unexpected content.",
            )
            if d.get("content") is not None:
                text = delta(text, d["content"])
            for part in d.get("tool_calls") or []:
                idx = integer(part["index"], 0, 2)
                check(
                    part.get("type", "function") == "function" and first,
                    "Invalid tool fragment.",
                )
                call = calls.setdefault(idx, {"arguments": ""})
                fn = part["function"]
                for key, val in (("name", fn.get("name")), ("id", part.get("id"))):
                    if val is not None:
                        check(key not in call, "Duplicate function header.")
                        call[key] = val
                call["arguments"] = delta(call["arguments"], fn.get("arguments", ""))
            stop = c.get("finish_reason")
        if ev.get("usage") is not None:
            check(stop is not None and raw is None, "Unexpected usage.")
            raw = ev["usage"]
    check(done, "Missing stream boundary.")
    return validated(
        first, work, stop, text, [calls[k] for k in sorted(calls)], raw, False
    )


def converse(events, work, first):
    calls = []
    text = ""
    stop = raw = block = None
    started = False
    index = 0
    for i, event in enumerate(events):
        check(i < 1024 and len(event) == 1, "Invalid event.")
        name, x = next(iter(event.items()))
        if name == "messageStart":
            check(i == 0 and x["role"] == "assistant", "Unexpected role.")
            started = True
            continue
        check(started, "Missing stream start.")
        if name == "metadata":
            check(
                stop is not None and raw is None and isinstance(x["usage"], dict),
                "Invalid metadata.",
            )
            raw = x["usage"]
            continue
        check(stop is None, "Late event.")
        if name == "messageStop":
            check(block is None and type(x["stopReason"]) is str, "Open content block.")
            stop = x["stopReason"]
            continue
        check(count(x["contentBlockIndex"]) == index, "Disordered block.")
        if name == "contentBlockStart":
            check(
                first and block is None and set(x["start"]) == {"toolUse"},
                "Unexpected start.",
            )
            tool = x["start"]["toolUse"]
            block = {"name": tool["name"], "id": tool["toolUseId"], "arguments": ""}
        elif name == "contentBlockDelta":
            d = x["delta"]
            if first:
                check(block is not None and set(d) == {"toolUse"}, "Expected a tool.")
                block["arguments"] = delta(block["arguments"], d["toolUse"]["input"])
            else:
                check(set(d) == {"text"}, "Expected final text.")
                text = delta(text, d["text"])
                block = {}
        else:
            check(name == "contentBlockStop" and block is not None, "Missing block.")
            if first:
                calls.append(block)
            index += 1
            block = None
    return validated(first, work, stop, text, calls, raw, True)
