import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from service.api import create_app
from service.checkpoints import Journal
from service.migrate import upgrade
from service.schema import Task, TaskEvent
from service.store import Base
from service.tasks import Conflict
from service.worker import Worker


def test_restart_and_reconnect(durable):
    url = durable.store.engine.url

    def client():
        return TestClient(create_app(url, vault=durable.vault))

    headers = {"Idempotency-Key": "same"}
    with client() as c:
        res = c.post("/tasks", headers=headers, json={"prompt": "19+23"}).json()
        assert res["status"] == "queued"
        path = "/tasks/" + res["id"]
        assert c.post(path + "/pause").json()["status"] == "paused"
        assert "19+23" not in c.get(path).text
        assert "private" not in c.post("/tasks", json={"other": "private"}).text
    with client() as c:
        assert (
            c.post("/tasks", headers=headers, json={"prompt": "19+23"}).json()["id"]
            == res["id"]
        )
        assert (
            c.post("/tasks", headers=headers, json={"prompt": "changed"}).status_code
            == 409
        )
        assert c.post(path + "/resume").json()["status"] == "queued"
        s = c.app.state
        assert Worker(s.queue, s.models, s.registry).once()
        task = c.get(path).json()
        assert task["status"] == "succeeded"
        assert "19+23" not in json.dumps(task)
        assert "payload" not in task and "prompt" not in task
        assert c.post(path + "/cancel").status_code == 409

        def seq(cursor):
            lines = c.get(
                path + "/events", headers={"Last-Event-ID": str(cursor)}
            ).text.splitlines()
            return [int(line[4:]) for line in lines if line.startswith("id: ")]

        assert seq(0) == list(range(1, len(task["events"]) + 1))
        assert seq(4) == seq(0)[4:] and not seq(len(task["events"]))
    with pytest.raises(RuntimeError, match="Refusing"):
        upgrade(durable.store.engine, down=True)


def test_old_not_claimed(durable):
    store = durable.store
    Base.metadata.create_all(store.engine)
    store.create("legacy")
    store.change("legacy", status="running")
    assert not durable.claim("new")
    with TestClient(create_app(store.engine.url, vault=durable.vault)) as c:
        assert c.get("/tasks/legacy").json()["legacy"]
        assert c.post("/tasks/legacy/resume").status_code == 404


def test_finish_cancel_race(durable):
    for _ in range(5):
        uid = durable.submit("1+2").task_id
        lease = durable.claim("worker")
        gate = Barrier(2)

        def cancel(uid=uid, gate=gate):
            gate.wait()
            try:
                durable.control(uid, "cancel")
            except Conflict:
                pass

        with ThreadPoolExecutor(1) as pool:
            job = pool.submit(cancel)
            gate.wait()
            Journal(durable, lease).finish("3")
            job.result()
        with durable.store.sessions() as db:
            task = db.get_one(Task, uid)
            assert task.status in ("cancelled", "succeeded")
            assert (task.result is not None) == (task.status == "succeeded")
            assert (
                sum(
                    e.data["kind"] in ("cancelled", "succeeded")
                    for e in db.scalars(select(TaskEvent).filter_by(task_id=uid))
                )
                == 1
            )


def test_preview_encryption_and_retention(durable):
    from datetime import timedelta
    from threading import Event

    from core.model import Reply
    from core.tools import Registry
    from service.schema import Checkpoint
    from service.store import now

    entered, go = Event(), Event()

    class Stream:
        def complete(self, *args):
            raise AssertionError

        def infer(self, messages, tools, *, deadline, delta):
            delta("partial")
            entered.set()
            assert go.wait(6)
            return Reply(role="assistant", content="answer")

    uid = durable.submit("sensitive_input").task_id
    with (
        TestClient(create_app(durable.store.engine.url, vault=durable.vault)) as c,
        ThreadPoolExecutor(1) as pool,
    ):
        f = pool.submit(Worker(durable, {"offline": Stream()}, Registry()).once)
        assert entered.wait(3)
        data = c.get("/tasks/" + uid)
        assert (
            data.json()["preview"] == "partial" and "sensitive_input" not in data.text
        )
        with durable.store.sessions() as db:
            assert b"partial" not in db.get_one(Task, uid).preview
        go.set()
        f.result()
        with durable.store.sessions.begin() as db:
            task = db.get_one(Task, uid)
            assert b"answer" not in task.result and task.preview is None
            task.expires_at = now() - timedelta(seconds=1)
        assert c.get("/tasks/" + uid).json()["result"] is None
        durable.purge()
        with durable.store.sessions() as db:
            assert db.get_one(Task, uid).result is None
            assert db.get_one(Checkpoint, uid).payload is None
