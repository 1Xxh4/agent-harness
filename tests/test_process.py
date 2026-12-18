"""Real OS workers and PostgreSQL, no provider traffic."""

import os
import subprocess
import sys
import time
from contextlib import contextmanager

from sqlalchemy import select

from service.protection import Vault
from service.schema import Checkpoint, Task, TaskEvent, ToolExecution
from service.tasks import Queue


@contextmanager
def process(pg, key, delay):
    env = {
        **os.environ,
        "DATABASE_URL": pg.engine.url.render_as_string(hide_password=False),
        "HARNESS_DATA_KEY": key.hex(),
        "MODEL": "",
        "LEASE_SECONDS": "1.2",
        "WORKER_CONCURRENCY": "1",
        "OFFLINE_STEP_DELAY": str(delay),
    }
    child = subprocess.Popen(
        [sys.executable, "-m", "service.worker"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        yield child
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=8)


def wait_for(pg, condition, children):
    limit = time.monotonic() + 25
    while time.monotonic() < limit:
        assert all(c.poll() is None for c in children)
        with pg.sessions() as db:
            if condition(db):
                return
        time.sleep(0.05)
    raise AssertionError("worker did not reach requested checkpoint")


def test_kill_after_tool(pg):
    key = os.urandom(32)
    q = Queue(pg, Vault(key))
    uid = q.submit("19+23").task_id
    with process(pg, key, 1.5) as first:
        wait_for(
            pg, lambda db: db.get_one(Checkpoint, uid).position == "tool_saved", [first]
        )
        first.kill()
        assert first.wait(timeout=5) == -9
    with process(pg, key, 0) as second:
        wait_for(pg, lambda db: db.get_one(Task, uid).status == "succeeded", [second])
    with pg.sessions() as db:
        t = db.get_one(Task, uid)
        events = [
            e.data["kind"]
            for e in db.scalars(select(TaskEvent).order_by(TaskEvent.seq))
        ]
        print("SIGKILL", uid, t.attempt_count, t.fencing_token, events)
        assert t.attempt_count == t.fencing_token == 2 and t.model_requests == 2
        assert (
            t.tool_calls == events.count("tool_start") == events.count("tool_end") == 1
        )
        assert len(db.scalars(select(ToolExecution)).all()) == 1
        assert "42" in q.vault.open(uid + ":result", t.result)


def test_multiple_processes(pg):
    key = os.urandom(32)
    q = Queue(pg, Vault(key))
    for i in range(8):
        q.submit(f"{i}+2")
    with process(pg, key, 0.12) as a, process(pg, key, 0.12) as b:
        wait_for(
            pg,
            lambda db: all(t.status == "succeeded" for t in db.scalars(select(Task))),
            [a, b],
        )
    with pg.sessions() as db:
        assert all(
            t.attempt_count == t.tool_calls == 1 for t in db.scalars(select(Task))
        )
        events = [e.data for e in db.scalars(select(TaskEvent))]
        workers = {e["worker"] for e in events if e["kind"] == "claimed"}
        print(
            "workers",
            len(workers),
            "terminal",
            sum(e["kind"] == "succeeded" for e in events),
        )
        assert len(workers) == 2 and sum(e["kind"] == "succeeded" for e in events) == 8
