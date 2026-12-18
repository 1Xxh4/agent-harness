import httpx
from streamlit.testing.v1 import AppTest


def test_ui(monkeypatch):
    def respond(method, url, **opts):
        if url.endswith("/health"):
            body = {"mode": "offline"}
        elif method == "POST":
            assert opts["json"]["prompt"] == "19 + 23"
            body = {"id": "abc"}
        elif url.endswith("/tasks"):
            body = []
        else:
            body = {
                "id": "abc",
                "status": "succeeded",
                "events": [{"kind": "model"}],
                "error": None,
                "result": "42",
            }
        return httpx.Response(200, json=body, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", respond)
    app = AppTest.from_file("../ui.py", default_timeout=15).run()
    app.button[0].click().run()
    assert not app.exception and app.text[0].value == "42"


def test_failed_view(monkeypatch):
    def respond(method, url, **kwargs):
        if url.endswith("/health"):
            body = {"mode": "live", "models": ["sample"]}
        elif url.endswith("/tasks"):
            body = [{"id": "task", "status": "failed"}]
        else:
            body = {
                "id": "task",
                "status": "failed",
                "events": [
                    {"kind": "model"},
                    {
                        "kind": "failed",
                        "reason": "model_timeout",
                        "since_start_ms": 30000,
                    },
                ],
                "error": "model_timeout",
                "result": None,
            }
        return httpx.Response(200, json=body, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", respond)
    app = AppTest.from_file("../ui.py", default_timeout=15).run()
    next(b for b in app.button if "failed" in b.label).click().run()
    assert not app.exception and app.error[0].value == "model_timeout"
    assert next(m for m in app.metric if m.label == "实际 Token").value == "未知"
