from core.model import ModelError
from tests.runtime_client import RuntimeClient


def test_api(tmp_path, monkeypatch):
    monkeypatch.delenv("MODEL", raising=False)
    with RuntimeClient(f"sqlite:///{tmp_path}/tasks.db") as c:
        assert c.get("/health").json()["mode"] == "offline"
        assert c.get("/tasks/no").status_code == 404
        for data in [
            {"prompt": " "},
            {"prompt": "x", "review": True},
            {"prompt": "go", "model": "x"},
        ]:
            assert c.post("/tasks", json=data).status_code == 422
        r = c.post("/tasks", json={"prompt": "19+23"})
        assert r.status_code == 202
        task = c.get("/tasks/" + r.json()["id"]).json()
        assert task["status"] == "succeeded" and "42" in task["result"]
        assert len(
            [
                e
                for e in task["events"]
                if e["kind"] in {"model", "tool_start", "tool_end", "answer"}
            ]
        ) == 5 and "19+23" not in str(task["events"])
        assert c.get("/tasks").json()[0]["id"] == task["id"]


def test_failure(tmp_path):
    class Broken:
        def complete(self, *args):
            raise ModelError("model_timeout")

    with RuntimeClient(f"sqlite:///{tmp_path}/tasks.db", Broken()) as c:
        key = c.post("/tasks", json={"prompt": "x"}).json()["id"]
        task = c.get("/tasks/" + key).json()
        assert task["status"] == "failed" and task["error"] == "model_timeout"
