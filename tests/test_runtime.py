import json

import httpx
import pytest

from core.model import ModelClient
from core.runtime import Agent, Limit, Offline
from core.tools import ADD, Registry


def test_loop():
    events = []
    assert "42" in Agent(Offline(), Registry(ADD)).run("19+23", events.append)
    assert [e["kind"] for e in events] == [
        "model",
        "tool_start",
        "tool_end",
        "model",
        "answer",
    ]


def test_limits():
    for options, error in [
        ({"max_steps": 1}, "step_limit"),
        ({"max_bytes": 2}, "context_limit"),
    ]:
        events = []
        with pytest.raises(Limit, match=error):
            Agent(Offline(), Registry(ADD), **options).run("2+3", events.append)
        assert all(e["kind"] != "tool_start" for e in events)


def test_http_roundtrip(monkeypatch):
    monkeypatch.setenv("API_KEY", "fake")
    monkeypatch.setenv("BASE_URL", "https://example.org")

    def respond(req):
        body = json.loads(req.content)
        assert body["tools"]
        m = body["messages"]
        if len(m) == 2:
            message = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": str(i),
                        "type": "function",
                        "function": {"name": "add", "arguments": '{"a":1,"b":2}'},
                    }
                    for i in range(2)
                ],
            }
        else:
            assert [x["tool_call_id"] for x in m[3:]] == ["0", "1"]
            assert json.loads(m[-1]["content"]) == {"result": 3}
            message = {"role": "assistant", "content": "done"}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    assert (
        Agent(
            ModelClient("fake", transport=httpx.MockTransport(respond)), Registry(ADD)
        ).run("go")
        == "done"
    )
