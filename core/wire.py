"""Provider wire formats only. No access to tools or task state."""

import json


def request_body(model, messages, tools, anthropic, stream):
    body = {"model": model, "max_tokens": 1024, "stream": stream}
    if not anthropic:
        body["messages"] = messages
        if tools:
            body["tools"] = tools
        if stream:
            body["stream_options"] = {"include_usage": True}
        return body
    body["messages"] = []
    if tools:
        body["tools"] = [
            {
                "name": f["name"],
                "description": f["description"],
                "input_schema": f["parameters"],
            }
            for f in (t["function"] for t in tools)
        ]
    for msg in messages:
        role = msg["role"]
        if role == "system":
            body["system"] = msg["content"]
        elif role == "tool":
            block = {
                "type": "tool_result",
                "tool_use_id": msg["tool_call_id"],
                "content": msg["content"],
                "is_error": "error" in json.loads(msg["content"]),
            }
            if body["messages"][-1]["role"] != "user":
                body["messages"].append({"role": "user", "content": []})
            body["messages"][-1]["content"].append(block)
        elif msg.get("tool_calls"):
            blocks = []
            if msg.get("content"):
                blocks.append({"type": "text", "text": msg["content"]})
            for call in msg["tool_calls"]:
                fn = call["function"]
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": call["id"],
                        "name": fn["name"],
                        "input": json.loads(fn["arguments"]),
                    }
                )
            body["messages"].append({"role": role, "content": blocks})
        else:
            body["messages"].append(msg)
    return body


def usage(raw):
    raw = raw or {}
    inp = raw.get("input_tokens", raw.get("prompt_tokens"))
    out = raw.get("output_tokens", raw.get("completion_tokens"))
    if type(inp) is int and "input_tokens" in raw:
        inp += sum(
            raw.get(k, 0)
            for k in ("cache_read_input_tokens", "cache_creation_input_tokens")
        )
    return {
        "input_tokens": inp,
        "output_tokens": out,
        "total_tokens": raw.get(
            "total_tokens", inp + out if type(inp) is int and type(out) is int else None
        ),
    }


def function_call(block):
    return {
        "id": block["id"],
        "type": "function",
        "function": {
            "name": block["name"],
            "arguments": json.dumps(block["input"], ensure_ascii=False),
        },
    }


def parse(data, anthropic):
    if not anthropic:
        choice = data["choices"][0]
        if choice.get("finish_reason") not in (None, "stop", "tool_calls"):
            raise ValueError("incomplete")
        message = choice["message"].copy()
        if message.get("tool_calls") is None:
            message.pop("tool_calls", None)
        if choice.get("finish_reason") and (
            choice["finish_reason"] == "tool_calls"
        ) != bool(message.get("tool_calls")):
            raise ValueError("inconsistent")
        return {**message, **usage(data.get("usage"))}
    if data["stop_reason"] not in ("end_turn", "stop_sequence", "tool_use"):
        raise ValueError("incomplete")
    blocks = data["content"]
    if (data["stop_reason"] == "tool_use") != any(
        b["type"] == "tool_use" for b in blocks
    ):
        raise ValueError("inconsistent")
    return {
        "role": data["role"],
        "content": "".join(b["text"] for b in blocks if b["type"] == "text"),
        "tool_calls": [function_call(b) for b in blocks if b["type"] == "tool_use"],
        **usage(data.get("usage")),
    }


def frames(chunks):
    pending = b""
    lines = []
    for chunk in chunks:
        pending += chunk
        while b"\n" in pending:
            line, pending = pending.split(b"\n", 1)
            line = line.rstrip(b"\r")
            if line.startswith(b"data:"):
                lines.append(line[5:].lstrip())
            elif not line and lines:
                yield b"\n".join(lines).decode()
                lines = []


def stream_reply(chunks, anthropic, delta):
    calls = {}
    text = []
    stats = {}
    finish = None
    opened = set()
    for raw in frames(chunks):
        if raw == "[DONE]" and not anthropic:
            break
        item = json.loads(raw)
        part = ""
        if anthropic:
            kind = item["type"]
            if kind == "error":
                raise ValueError("stream_error")
            if kind == "message_start":
                stats.update(item["message"].get("usage") or {})
            elif kind == "message_delta":
                stats.update(item.get("usage") or {})
                finish = item["delta"].get("stop_reason")
            elif kind == "message_stop":
                break
            elif kind == "content_block_start":
                i = item["index"]
                if i in opened:
                    raise ValueError("duplicate")
                opened.add(i)
                block = item["content_block"]
                if block["type"] == "tool_use":
                    calls[i] = function_call(block)
                    if not block["input"]:
                        calls[i]["function"]["arguments"] = ""
                elif block["type"] == "text":
                    part = block["text"]
            elif kind == "content_block_stop":
                opened.remove(item["index"])
            elif kind == "content_block_delta":
                i = item["index"]
                if i not in opened:
                    raise ValueError("index")
                change = item["delta"]
                if change["type"] == "text_delta":
                    part = change["text"]
                elif change["type"] == "input_json_delta":
                    calls[i]["function"]["arguments"] += change["partial_json"]
        else:
            stats.update(item.get("usage") or {})
            if "error" in item:
                raise ValueError("stream_error")
            if not item.get("choices"):
                continue
            choice = item["choices"][0]
            if finish:
                raise ValueError("late_delta")
            finish = choice.get("finish_reason")
            change = choice["delta"]
            part = change.get("content") or ""
            for c in change.get("tool_calls") or []:
                i = c["index"]
                if type(i) is not int or not 0 <= i < 8:
                    raise ValueError("index")
                slot = calls.setdefault(
                    i,
                    {
                        "id": "",
                        "type": "function",
                        "function": {"name": "", "arguments": ""},
                    },
                )
                if c.get("id"):
                    if slot["id"] and slot["id"] != c["id"]:
                        raise ValueError("id")
                    slot["id"] = c["id"]
                for k in ("name", "arguments"):
                    slot["function"][k] += (c.get("function") or {}).get(k) or ""
        if part:
            if not isinstance(part, str):
                raise ValueError("text")
            text.append(part)
            delta(part)
    else:
        raise ValueError("truncated")
    if opened or finish not in (
        ("end_turn", "stop_sequence", "tool_use")
        if anthropic
        else ("stop", "tool_calls")
    ):
        raise ValueError("incomplete")
    if bool(calls) != (finish in ("tool_calls", "tool_use")):
        raise ValueError("inconsistent")
    for call in calls.values():
        fn = call["function"]
        if anthropic and not fn["arguments"]:
            fn["arguments"] = "{}"
        if not isinstance(json.loads(fn["arguments"]), dict):
            raise TypeError("arguments")
    return {
        "role": "assistant",
        "content": "".join(text),
        "tool_calls": [calls[i] for i in sorted(calls)],
        **usage(stats),
    }
