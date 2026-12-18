import json

import httpx
import pytest

from core.model import ModelClient, ModelError
from core.wire import request_body, stream_reply


def sse(*items):
    return [
        (
            "data: "
            + (item if isinstance(item, str) else json.dumps(item, ensure_ascii=False))
            + "\r\n\r\n"
        ).encode()
        for item in items
    ]


def test_chunks():
    raw = b"".join(
        sse(
            {"choices": [{"delta": {"content": "你好"}}]},
            {"choices": [{"finish_reason": "stop", "delta": {}}]},
            {"choices": [], "usage": {"total_tokens": 12}},
            "[DONE]",
        )
    )
    parts = []
    assert (
        stream_reply([bytes([c]) for c in raw], False, parts.append)["total_tokens"]
        == 12
    )
    assert parts == ["你好"]
    with pytest.raises(ValueError):
        stream_reply([raw[:-10]], False, parts.append)


def test_interleaving():
    first = [
        {"index": i, "id": str(i), "function": {"name": "add", "arguments": "{"}}
        for i in (1, 0)
    ]
    last = [{"index": i, "function": {"arguments": '"a":1,"b":2}'}} for i in (0, 1)]
    frames = sse(
        {"choices": [{"delta": {"tool_calls": first}}]},
        {"choices": [{"finish_reason": "tool_calls", "delta": {"tool_calls": last}}]},
        "[DONE]",
    )
    assert [c["id"] for c in stream_reply(frames, False, print)["tool_calls"]] == [
        "0",
        "1",
    ]


def test_anthropic(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "test")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://example.org")

    def serve(req):
        assert req.url.path == "/v1/messages"
        assert json.loads(req.content)["max_tokens"] == 1024
        return httpx.Response(
            200,
            content=b"".join(
                sse(
                    {
                        "type": "message_start",
                        "message": {"usage": {"input_tokens": 5}},
                    },
                    {
                        "type": "content_block_start",
                        "index": 0,
                        "content_block": {
                            "type": "tool_use",
                            "id": "a",
                            "name": "add",
                            "input": {},
                        },
                    },
                    {
                        "type": "content_block_delta",
                        "index": 0,
                        "delta": {
                            "type": "input_json_delta",
                            "partial_json": '{"a":1,"b":2}',
                        },
                    },
                    {"type": "content_block_stop", "index": 0},
                    {
                        "type": "message_delta",
                        "delta": {"stop_reason": "tool_use"},
                        "usage": {"output_tokens": 3},
                    },
                    {"type": "message_stop"},
                )
            ),
        )

    r = ModelClient(
        "x", protocol="anthropic", stream=True, transport=httpx.MockTransport(serve)
    ).complete([], [])
    assert r.total_tokens == 8 and r.tool_calls[0].id == "a"
    body = request_body(
        "x",
        [
            r.model_dump(),
            {"role": "tool", "content": '{"result":3}', "tool_call_id": "a"},
        ],
        [],
        True,
        True,
    )
    assert body["messages"][-1]["content"][0]["tool_use_id"] == "a"


def test_retry(monkeypatch):
    monkeypatch.setenv("BASE_URL", "https://example.org")
    monkeypatch.setenv("API_KEY", "fake")
    rs = iter(
        [
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(
                200,
                json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]},
            ),
        ]
    )
    r = ModelClient("x", transport=httpx.MockTransport(lambda req: next(rs))).complete(
        [], []
    )
    assert r.attempts == 2 and r.total_tokens is None
    with pytest.raises(ModelError, match="invalid_reply"):
        ModelClient(
            "x",
            stream=True,
            transport=httpx.MockTransport(lambda req: httpx.Response(200, content=b"")),
        ).complete([], [])


def test_non_stream_messages(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://example.org/v1")

    def serve(req):
        assert req.headers["x-api-key"] == "test" and req.url.path == "/v1/messages"
        return httpx.Response(
            200,
            json={
                "role": "assistant",
                "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "42"}],
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 2,
                    "cache_read_input_tokens": 3,
                },
            },
        )

    r = ModelClient(
        "x", protocol="anthropic", transport=httpx.MockTransport(serve)
    ).complete([], [])
    assert r.content == "42" and r.total_tokens == 15
