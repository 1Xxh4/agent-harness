import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.model import ModelError, Reply
from service.api import create_app
from service.config import RequestBudget
from service.events import Previews


def test_sse(tmp_path, monkeypatch):
    monkeypatch.delenv("MODEL", raising=False)
    with TestClient(create_app(f"sqlite:///{tmp_path}/test.db")) as c:
        assert (
            c.post(
                "/tasks", json={"prompt": "go", "model_alias": "missing"}
            ).status_code
            == 422
        )
        key = c.post("/tasks", json={"prompt": "1+2"}).json()["id"]
        endpoint = f"/tasks/{key}/events"
        events = c.get(endpoint, headers={"Last-Event-ID": "3"}).text
        assert (
            "id: 3" not in events and "id: 4" in events and "data: succeeded" in events
        )
        assert c.get("/tasks/other/events").status_code == 404


def test_budget_and_preview():
    budget = RequestBudget(1)
    budget()
    with pytest.raises(ModelError, match="request_budget"):
        budget()
    p = Previews()
    p.append("a", "x" * 20000)
    assert not p.get("b") and len(p.get("a")) == 16000
    p.clear("a")
    assert not p.get("a")


def test_csv_task(tmp_path, monkeypatch):
    class Script:
        def complete(self, messages, tools):
            assert any(t["function"]["name"] == "analyze_csv" for t in tools)
            if len(messages) == 2:
                name, args = "list_files", {}
            else:
                value = json.loads(messages[-1]["content"])["result"]
                if isinstance(value, dict):
                    return Reply(role="assistant", content=value["total"])
                name, args = (
                    "analyze_csv",
                    {"path": next(f for f in value if f.endswith(".csv"))},
                )
            return Reply(
                role="assistant",
                tool_calls=[
                    {
                        "id": name,
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)},
                    }
                ],
            )

    monkeypatch.setenv("WORKSPACE_ROOT", str(Path("workspace").resolve()))
    with TestClient(create_app(f"sqlite:///{tmp_path}/demo.db", Script())) as c:
        key = c.post("/tasks", json={"prompt": "分析"}).json()["id"]
        task = c.get("/tasks/" + key).json()
        assert task["result"] == "1250.00"
        assert [e["status"] for e in task["events"] if e["kind"] == "tool_end"] == [
            "ok",
            "ok",
        ]


def test_aliases(tmp_path, monkeypatch):
    from core.model import ModelClient
    from service import config

    monkeypatch.setenv("MODEL", "first,second")
    monkeypatch.setenv("MODEL_PROTOCOL", "openai")
    monkeypatch.setenv("API_KEY", "test-only")
    monkeypatch.setenv("BASE_URL", "https://example.org")

    def fake(self, *args, **kwargs):
        return Reply(role="assistant", content=self.model)

    monkeypatch.setattr(ModelClient, "infer", fake)
    with TestClient(create_app(f"sqlite:///{tmp_path}/demo.db")) as c:
        assert c.get("/health").json()["models"] == ["first", "second"]
        for name in ("second", "first"):
            key = c.post("/tasks", json={"prompt": "hi", "model_alias": name}).json()[
                "id"
            ]
            assert c.get("/tasks/" + key).json()["result"] == name
    assert set(config.configured()) == {"first", "second"}
