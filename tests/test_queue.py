import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest

from service.protection import Vault
from service.schema import Checkpoint, Task, TaskAttempt
from service.store import now
from service.tasks import Conflict, LostLease, Queue, release


@pytest.fixture
def queue(pg):
    return Queue(pg, Vault(os.urandom(32)))


def expire(q, key):
    with q.store.sessions.begin() as db:
        db.get_one(Task, key).lease_expires_at = now() - timedelta(seconds=1)


def test_race(queue):
    gate = Barrier(2)

    def claim(worker):
        gate.wait()
        return queue.claim(worker)

    key = queue.submit("prompt").task_id
    with ThreadPoolExecutor(2) as pool:
        leases = list(pool.map(claim, ["a", "b"]))
    assert leases.count(None) == 1
    old = next(x for x in leases if x)
    queue.heartbeat(old)
    expire(queue, key)
    lease = queue.claim("c")
    assert lease.token == 2
    with pytest.raises(LostLease):
        queue.heartbeat(old)
    with pytest.raises(LostLease), queue.owned(old) as (db, t, stamp):
        release(db, t, "succeeded", stamp)
    with queue.owned(lease) as (db, t, stamp):
        assert db.get_one(TaskAttempt, (key, 1)).outcome == "expired"
        release(db, t, "succeeded", stamp)


def test_idempotent(queue):
    with ThreadPoolExecutor(4) as pool:
        results = list(
            pool.map(lambda _: queue.submit("same", key="one").task_id, range(8))
        )
    assert len(set(results)) == 1
    with pytest.raises(Conflict):
        queue.submit("changed", key="one")
    assert queue.submit("same", key="two").task_id != results[0]


def test_queued(queue):
    uid = queue.submit("hidden").task_id
    for action, status in [
        ("pause", "paused"),
        ("resume", "queued"),
        ("cancel", "cancelled"),
    ]:
        for _ in range(2):
            assert queue.control(uid, action).status == status
    assert not queue.claim("a")
    with queue.store.sessions.begin() as db:
        assert b"hidden" not in db.get_one(Checkpoint, uid).payload
        db.get_one(Task, uid).expires_at = now() - timedelta(seconds=1)
    assert queue.purge() == 1
    with queue.store.sessions() as db:
        assert db.get_one(Checkpoint, uid).payload is None
