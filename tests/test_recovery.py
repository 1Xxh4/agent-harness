import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import pytest
from sqlalchemy import select

from core.model import ModelError
from core.runtime import Offline
from core.tools import ADD, Pair, Registry, Tool
from service.schema import Checkpoint, Task, TaskEvent, ToolExecution
from service.store import now
from service.tasks import Conflict
from service.worker import Worker
from tests.test_queue import expire


class Crash(BaseException):
    pass


def worker(q, model=None, tool=ADD, **kw):
    return Worker(q, {"offline": model or Offline()}, Registry(tool), **kw)


def get(q, key):
    with q.store.sessions() as db:
        return db.get_one(Task, key)


@pytest.mark.parametrize("point", ["model_saved", "tool_inflight", "tool_saved"])
def test_restore(durable, point):
    key = durable.submit("19+23").task_id

    def hook(position):
        if position == point:
            raise Crash

    with pytest.raises(Crash):
        worker(durable, hook=hook).once()
    expire(durable, key)
    assert worker(durable).once()
    t = get(durable, key)
    assert (t.status, t.model_requests, t.tool_calls) == (
        "succeeded",
        2,
        2 if point == "tool_inflight" else 1,
    )
    assert "42" in durable.vault.open(key + ":result", t.result)
    with durable.store.sessions() as db:
        assert db.scalar(select(ToolExecution)).status == "succeeded"
        assert b"19+23" not in db.get_one(Checkpoint, key).payload


def test_unknown_side_effect(durable, monkeypatch):
    from service.checkpoints import Journal

    writes = []
    tool = Tool("add", "controlled write", Pair, lambda p: writes.append(1) or 42)
    key = durable.submit("19+23").task_id
    original = Journal.save

    def interrupt(self, position, *args):
        if position == "tool_saved":
            raise Crash
        original(self, position, *args)

    monkeypatch.setattr(Journal, "save", interrupt)
    with pytest.raises(Crash):
        worker(durable, tool=tool).once()
    expire(durable, key)
    assert not worker(durable, tool=tool).once()
    assert writes == [1] and get(durable, key).status == "reconciliation_required"
    with durable.store.sessions() as db:
        assert db.scalar(select(ToolExecution)).status == "unknown"
    with pytest.raises(Conflict):
        durable.control(key, "resume")


@pytest.mark.parametrize(
    "action,expected", [("pause", "paused"), ("cancel", "cancelled")]
)
def test_running_control(durable, action, expected):
    key = durable.submit("19+23").task_id
    entered, proceed = Event(), Event()

    class Block(Offline):
        def complete(self, *args):
            entered.set()
            assert proceed.wait(8)
            return super().complete(*args)

    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(worker(durable, Block()).once)
        assert entered.wait(3)
        assert durable.control(key, action).status == action + "_requested"
        assert durable.control(key, action).status == action + "_requested"
        proceed.set()
        job.result()
    assert get(durable, key).status == expected and get(durable, key).tool_calls == 0
    if action == "pause":
        durable.control(key, "resume")
        assert worker(durable).once()
        assert get(durable, key).model_requests == 2
        assert get(durable, key).status == "succeeded"


@pytest.mark.parametrize(
    "code,status,requests",
    [
        ("model_http_429", "retry_limit", 4),
        ("model_http_401", "model_http_401", 1),
        ("model_timeout", "model_timeout", 1),
    ],
)
def test_retry(durable, code, status, requests):
    class Broken:
        def complete(self, *args):
            raise ModelError(code)

    key = durable.submit("test").task_id
    initial = get(durable, key).deadline
    for i in range(requests):
        assert worker(durable, Broken()).once()
        with durable.store.sessions.begin() as db:
            t = db.get_one(Task, key)
            assert t.deadline == initial and t.model_requests == i + 1
            if i < requests - 1:
                assert t.status == "recovery_pending" and t.available_at > t.updated_at
                t.available_at = now() - timedelta(seconds=1)
    assert get(durable, key).error == status
    if code == "model_timeout":
        with durable.store.sessions() as db:
            assert any(
                e.data.get("possible_duplicate_cost")
                for e in db.scalars(select(TaskEvent))
            )


def test_expired_deadline(durable):
    key = durable.submit("1+2", seconds=1).task_id
    durable.claim("old")
    expire(durable, key)
    with durable.store.sessions.begin() as db:
        db.get_one(Task, key).deadline = now() - timedelta(seconds=1)
    assert not worker(durable).once()
    assert get(durable, key).error == "deadline_exceeded"


def test_heartbeat(durable):
    durable.lease_seconds = 0.6
    key = durable.submit("1+2").task_id

    def hold(position):
        if position == "tool_saved":
            time.sleep(1)
            assert not durable.claim("other")

    worker(durable, hook=hold).once()
    assert get(durable, key).status == "succeeded"


def test_target_idempotency_key(durable, monkeypatch):
    from service.checkpoints import Journal

    ledger = {}
    attempts = []

    def target(pair, execution_key):
        attempts.append(execution_key)
        if execution_key not in ledger:
            ledger[execution_key] = pair.a + pair.b
        return ledger[execution_key]

    tool = Tool(
        "add",
        "controlled idempotent target",
        Pair,
        lambda _: pytest.fail("unkeyed"),
        keyed_run=target,
    )
    uid = durable.submit("19+23").task_id
    original = Journal.save

    def interrupt(self, position, *args):
        if position == "tool_saved":
            raise Crash
        original(self, position, *args)

    with monkeypatch.context() as patch:
        patch.setattr(Journal, "save", interrupt)
        with pytest.raises(Crash):
            worker(durable, tool=tool).once()
    expire(durable, uid)
    worker(durable, tool=tool).once()
    assert attempts == [uid + ":worker:1:0"] * 2 and len(ledger) == 1
    assert get(durable, uid).status == "succeeded"


def test_model_interrupted_before_save(durable):
    class Killed(Offline):
        def complete(self, *args):
            raise Crash

    uid = durable.submit("19+23").task_id
    with pytest.raises(Crash):
        worker(durable, Killed()).once()
    expire(durable, uid)
    worker(durable).once()
    assert get(durable, uid).model_requests == 3
    with durable.store.sessions() as db:
        assert any(
            e.data.get("possible_duplicate_cost") for e in db.scalars(select(TaskEvent))
        )


def test_persisted_limits(durable):
    uid = durable.submit("19+23").task_id
    with durable.store.sessions.begin() as db:
        db.get_one(Task, uid).model_requests = 6
    worker(durable).once()
    assert get(durable, uid).error == "request_limit"
    uid = durable.submit("19+23").task_id
    with durable.store.sessions.begin() as db:
        db.get_one(Task, uid).tool_calls = 12
    worker(durable).once()
    assert get(durable, uid).error == "tool_limit"


def test_batch_resume(durable):
    import json

    from core.model import Reply

    class Batch:
        def complete(self, messages, tools):
            if len(messages) == 2:
                return Reply(
                    role="assistant",
                    tool_calls=[
                        {
                            "id": f"secret-{i}",
                            "type": "function",
                            "function": {
                                "name": "add",
                                "arguments": json.dumps({"a": i, "b": 1}),
                            },
                        }
                        for i in (1, 2)
                    ],
                )
            assert [m["tool_call_id"] for m in messages[-2:]] == [
                "secret-1",
                "secret-2",
            ]
            assert [json.loads(m["content"])["result"] for m in messages[-2:]] == [2, 3]
            return Reply(role="assistant", content="done")

    uid = durable.submit("batch").task_id

    def halt_first(pos):
        if pos == "tool_saved":
            raise Crash

    with pytest.raises(Crash):
        worker(durable, Batch(), hook=halt_first).once()
    with durable.store.sessions() as db:
        assert [
            x.status
            for x in db.scalars(
                select(ToolExecution).order_by(ToolExecution.logical_id)
            )
        ] == ["succeeded", "pending"]
    expire(durable, uid)
    worker(durable, Batch()).once()
    t = get(durable, uid)
    assert t.status == "succeeded" and t.tool_calls == t.model_requests == 2
    with durable.store.sessions() as db:
        assert "secret-" not in str([e.data for e in db.scalars(select(TaskEvent))])


def test_safe_tool_crash_before_result(durable, monkeypatch):
    from service.checkpoints import Journal

    uid = durable.submit("20+22").task_id
    reads = []
    tool = Tool(
        "add", "safe probe", Pair, lambda p: reads.append(1) or 42, replay_safe=True
    )
    original = Journal.save

    def crash(self, position, *args):
        if position == "tool_saved":
            raise Crash
        original(self, position, *args)

    with monkeypatch.context() as patch:
        patch.setattr(Journal, "save", crash)
        with pytest.raises(Crash):
            worker(durable, tool=tool).once()
    expire(durable, uid)
    worker(durable, tool=tool).once()
    assert len(reads) == 2 and get(durable, uid).status == "succeeded"


def test_review_does_not_repeat_worker(durable):
    from core.model import Reply

    class Dual:
        def complete(self, messages, tools):
            if tools:
                return Reply(role="assistant", content="draft")
            assert "draft" in messages[-1]["content"]
            return Reply(role="assistant", content="verified")

    uid = durable.submit("draft request", review=True).task_id

    def stop(pos):
        if pos == "review":
            raise Crash

    with pytest.raises(Crash):
        worker(durable, Dual(), hook=stop).once()
    expire(durable, uid)
    worker(durable, Dual()).once()
    t = get(durable, uid)
    assert (
        t.model_requests == 2
        and durable.vault.open(uid + ":result", t.result) == "verified"
    )


def test_configuration_mismatch(durable):
    uid = durable.submit("private", version="other").task_id
    worker(durable).once()
    t = get(durable, uid)
    assert t.model_requests == 0 and t.error == "config_changed"


def test_finish_saved_before_death(durable):
    uid = durable.submit("simple").task_id

    def stop(pos):
        if pos == "model_saved":
            raise Crash

    with pytest.raises(Crash):
        worker(durable, hook=stop).once()
    expire(durable, uid)
    worker(durable).once()
    t = get(durable, uid)
    assert t.status == "succeeded" and t.model_requests == 1
