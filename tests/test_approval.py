import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from core.runtime import Offline
from core.tools import ADD, PIN, Registry
from service.api import create_app
from service.approvals import decide
from service.protection import Vault
from service.schema import Approval, Checkpoint, Task, TaskEvent
from service.store import now
from service.tasks import Queue
from service.worker import Worker
from tests.test_process import process, wait_for
from tests.test_queue import expire
from tests.test_recovery import Crash, get


def worker(q, **kw):
    return Worker(
        q,
        {"offline": Offline()},
        Registry(ADD, PIN, permissions={"compute", "task.pin"}),
        **kw,
    )


def pending(q):
    uid = q.submit("pin reviewed").task_id
    assert worker(q).once()
    assert get(q, uid).status == "waiting_approval"
    with q.store.sessions() as db:
        return uid, db.scalar(select(Approval)).approval_id


@pytest.mark.parametrize("action", ["cancel", "reject", "expire", "tamper", "approve"])
def test_approval(durable, action):
    q = durable
    uid, aid = pending(q)
    if action == "cancel":
        q.control(uid, "cancel")
    elif action == "expire":
        with q.store.sessions.begin() as db:
            db.get(Task, uid).available_at = db.get(Approval, aid).expires_at = (
                now() - timedelta(seconds=1)
            )
        assert not worker(q).once()
    else:
        decide(q, uid, aid, "reject" if action == "reject" else "approve")
        if action == "tamper":
            with q.store.sessions.begin() as db:
                c = db.get(Checkpoint, uid)
                state = q.vault.open(uid, c.payload)
                state["batch"][0]["call"]["function"]["arguments"] = (
                    '{"label":"archive"}'
                )
                c.payload = q.vault.seal(uid, state)
        worker(q).once()
    t = get(q, uid)
    assert (t.error or t.status) == {
        "cancel": "cancelled",
        "reject": "approval_rejected",
        "expire": "approval_expired",
        "tamper": "approval_mismatch",
        "approve": "succeeded",
    }[action]
    with q.store.sessions() as db:
        assert bool(db.get(Approval, aid).pinned_at) == (action == "approve")


def test_one_consumer(durable):
    q = durable
    uid, aid = pending(q)
    with TestClient(create_app(q.store.engine.url, vault=q.vault)) as c:
        assert c.get("/approvals").json()[0]["approval_id"] == aid
        path = f"/tasks/{uid}/approvals/{aid}/approve"
        assert c.post(path).status_code == 422

        def approve(_):
            return c.post(path, headers={"x-harness-action": "review"}).status_code

        with ThreadPoolExecutor(4) as pool:
            assert sorted(pool.map(approve, range(4))) == [200, 409, 409, 409]

    def crash(p):
        if p == "tool_inflight":
            raise Crash

    with pytest.raises(Crash):
        worker(q, hook=crash).once()
    expire(q, uid)
    worker(q).once()
    assert get(q, uid).status == "succeeded"
    with q.store.sessions() as db:
        assert (
            sum(
                e.data.get("status") == "consumed"
                for e in db.scalars(select(TaskEvent))
            )
            == 1
        )


def test_kill_waiting(pg, monkeypatch):
    monkeypatch.setenv("ALLOW_PIN", "1")
    monkeypatch.setenv("MODEL", "")
    key = os.urandom(32)
    q = Queue(pg, Vault(key))
    uid = q.submit("pin reviewed").task_id
    with process(pg, key, 0) as child:
        wait_for(pg, lambda db: db.get(Task, uid).status == "waiting_approval", [child])
        child.kill()
        assert child.wait() == -9
    with pg.sessions() as db:
        aid = db.scalar(select(Approval)).approval_id
    with process(pg, key, 0) as other:
        decide(q, uid, aid, "approve")
        wait_for(pg, lambda db: db.get(Task, uid).status == "succeeded", [other])


def test_durable_decision_budget(durable, monkeypatch):
    monkeypatch.setenv("JEV_FIXTURE", "1")
    monkeypatch.setenv("CONTEXT_PROFILES", '{"offline":{"task":2500}}')
    q = durable
    uid = q.submit("19+23").task_id

    def crash(p):
        if p == "tool_saved":
            raise Crash

    with pytest.raises(Crash):
        worker(q, hook=crash).once()
    expire(q, uid)
    worker(q).once()
    assert get(q, uid).error == "token_budget"
    with q.store.sessions() as db:
        assert (
            sum(e.data["kind"] == "decision" for e in db.scalars(select(TaskEvent)))
            == 1
        )


@pytest.mark.parametrize("position", ["decision_inflight", "decision_saved"])
def test_no_second_jev_request(durable, monkeypatch, position):
    from core.decision import fixture

    original = fixture.respond
    requests = []

    def counted(req):
        requests.append(req.url.path)
        return original(req)

    monkeypatch.setattr(fixture, "respond", counted)
    monkeypatch.setenv("JEV_FIXTURE", "1")
    monkeypatch.setenv("MODEL", "")
    uid = durable.submit("19+23").task_id

    def stop(p):
        if p == position:
            raise Crash

    with pytest.raises(Crash):
        worker(durable, hook=stop).once()
    expire(durable, uid)
    worker(durable).once()
    assert get(durable, uid).status == "succeeded"
    assert len(requests) == int(position == "decision_saved")
    with durable.store.sessions() as db:
        state = durable.vault.open(uid, db.get(Checkpoint, uid).payload)
        assert state["decision"]["reason"] == (
            "shortlist" if requests else "decision_outcome_unknown"
        )


def test_revoke_grant(durable):
    uid, aid = pending(durable)
    decide(durable, uid, aid, "approve")
    Worker(durable, {"offline": Offline()}, Registry(PIN)).once()
    assert get(durable, uid).status == "failed"
    with durable.store.sessions() as db:
        assert not db.get(Approval, aid).pinned_at
