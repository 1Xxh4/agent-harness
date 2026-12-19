import httpx
import pytest

from core.decision.fixture import respond
from core.decision.jev import JevAdapter
from core.decision.router import configured, route
from core.tools import ADD, Registry

schemas = Registry(ADD).schemas()


@pytest.mark.parametrize(
    "prompt,threshold,reason",
    [
        ("1+2", 0.8, "shortlist"),
        ("1+2", 0.99, "low_confidence"),
        ("未知", 0.8, "low_confidence"),
        ("分析报告", 0.8, "needs_planning"),
    ],
)
def test_route(prompt, threshold, reason):
    def handler(r):
        assert (
            r.url.path == "/v1/systemone"
            and r.headers["authorization"] == "Bearer fixture"
        )
        return respond(r)

    r = route(
        JevAdapter("fixture", transport=httpx.MockTransport(handler)),
        prompt,
        schemas,
        1,
        threshold,
    )
    assert r["reason"] == reason and r["usage"]["input_tokens"] == 0
    assert bool(r["candidate"]) == (reason == "shortlist")


@pytest.mark.parametrize("timeout", [True, False])
def test_unavailable(timeout):
    def handler(r):
        if timeout:
            raise httpx.ReadTimeout("private")
        return httpx.Response(200, json={})

    r = route(
        JevAdapter("fixture", transport=httpx.MockTransport(handler)),
        "hi",
        schemas,
        1,
        0.8,
    )
    assert r["reason"] == ("decision_timeout" if timeout else "decision_unavailable")
    assert "private" not in str(r)


def test_disabled(monkeypatch):
    monkeypatch.delenv("JEV_FIXTURE", raising=False)
    monkeypatch.setenv("JEV_ENABLED", "0")
    assert configured() is None


@pytest.mark.parametrize(
    "task,reason,count",
    [
        ("19+23", "shortlist", 1),
        ("查找未说明的资料", "low_confidence", 2),
        ("分析多个文件", "needs_planning", 2),
        ("missing", "missing_key", 2),
    ],
)
def test_mock_llm_receives_selected_schemas(monkeypatch, task, reason, count):
    import json

    from core.model import ModelClient
    from core.runtime import Agent
    from core.workspace import TEXT_STATS

    monkeypatch.setenv("MODEL", "")
    monkeypatch.setenv("API_KEY", "fixture")
    monkeypatch.setenv("BASE_URL", "https://example.org")
    monkeypatch.setenv("JEV_FIXTURE", "0" if task == "missing" else "1")
    monkeypatch.setenv("JEV_ENABLED", "1")
    seen = []

    def reply(req):
        seen.append([t["function"]["name"] for t in json.loads(req.content)["tools"]])
        return httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]}
        )

    model = ModelClient("test", transport=httpx.MockTransport(reply))
    state = {}
    assert Agent(model, Registry(ADD, TEXT_STATS)).run(task, state=state) == "ok"
    assert state["decision"]["reason"] == reason
    assert len(seen) == 1 and len(seen[0]) == count


def test_wire_error_redacted():
    def reject(req):
        return httpx.Response(401, json={"detail": "private"})

    r = route(
        JevAdapter("private", transport=httpx.MockTransport(reject)),
        "hello",
        schemas,
        1,
        0.8,
    )
    assert r["reason"] == "decision_unavailable" and "private" not in str(r)
