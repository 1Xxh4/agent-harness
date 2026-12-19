"""PostgreSQL queue. All decisions under the task row lock, no external I/O."""

import hashlib
import random
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, timedelta
from uuid import uuid4

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from service.schema import Checkpoint, Task, TaskAttempt, TaskEvent, ToolExecution
from service.store import now

ACTIVE = ("running", "pause_requested", "cancel_requested")
WAITING = ("queued", "recovery_pending")
FINAL = ("succeeded", "cancelled", "failed", "reconciliation_required")
VERSION = "m3.1"
MAX_RETRIES = 3


class Conflict(Exception):
    pass


class LostLease(Exception):
    pass


class Halt(Exception):
    pass


def utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def clock(db):
    if db.bind.dialect.name == "postgresql":
        return db.scalar(select(func.clock_timestamp()))
    return now()


@dataclass(frozen=True)
class Lease:
    task_id: str
    worker: str
    token: int


def record(db, t, event, stamp):
    t.event_seq += 1
    if event["kind"] != "payload_expired":
        t.updated_at = stamp
    data = {
        **event,
        "seq": t.event_seq,
        "at": stamp.isoformat(),
        "model_alias": t.model_alias,
        "attempt": t.attempt_count,
        "since_start_ms": round((stamp - utc(t.created_at)).total_seconds() * 1000),
    }
    db.add(TaskEvent(task_id=t.task_id, seq=t.event_seq, data=data))


def close_attempt(db, t, outcome, stamp):
    if t.worker_id is not None:
        attempt = db.get_one(TaskAttempt, (t.task_id, t.fencing_token))
        attempt.ended_at = stamp
        attempt.outcome = outcome
    t.worker_id = None
    t.lease_expires_at = None
    t.preview = None


def release(db, t, status, stamp, error=None):
    close_attempt(db, t, status, stamp)
    t.status = status
    t.error = error
    t.updated_at = stamp
    if status in FINAL:
        from service.approvals import end

        end(db, t, stamp, "cancelled" if status == "cancelled" else "invalidated")
        t.expires_at = stamp + timedelta(hours=24)
    record(
        db,
        t,
        {
            "kind": status,
            "reason": error or ("final_answer" if status == "succeeded" else status),
        },
        stamp,
    )


def stop_requested(db, t, stamp):
    if t.status == "cancel_requested":
        release(db, t, "cancelled", stamp)
    elif utc(t.deadline) <= stamp:
        release(db, t, "failed", stamp, "deadline_exceeded")
    elif t.status == "pause_requested":
        release(db, t, "paused", stamp)
    else:
        return False
    return True


def schedule(db, t, stamp, reason, delay=None):
    t.retry_reason = reason
    if t.status == "cancel_requested" or utc(t.deadline) <= stamp:
        stop_requested(db, t, stamp)
        return
    if t.retries >= MAX_RETRIES:
        release(db, t, "failed", stamp, "retry_limit")
        return
    wait = delay if delay is not None else random.uniform(0.5, 1) * 2**t.retries
    t.available_at = stamp + timedelta(seconds=wait)
    t.retries += 1
    release(
        db, t, "paused" if t.status == "pause_requested" else "recovery_pending", stamp
    )


class Queue:
    def __init__(self, store, vault, lease_seconds=15):
        if lease_seconds <= 0:
            raise ValueError("lease_seconds")
        self.store = store
        self.vault = vault
        self.lease_seconds = lease_seconds

    def submit(
        self, prompt, alias="offline", review=False, key=None, seconds=180, version=None
    ):
        from service.config import settings_version

        version = version or settings_version()
        digest = hashlib.sha256(key.encode()).hexdigest() if key else None
        fingerprint = self.vault.fingerprint([prompt, alias, review, seconds])
        try:
            with self.store.sessions.begin() as db:
                stamp = clock(db)
                uid = str(uuid4())
                task = Task(
                    task_id=uid,
                    status="queued",
                    created_at=stamp,
                    updated_at=stamp,
                    deadline=stamp + timedelta(seconds=seconds),
                    available_at=stamp,
                    config_version=version,
                    model_alias=alias,
                    review=review,
                    idempotency_key=digest,
                    fingerprint=fingerprint,
                )
                db.add(task)
                db.flush()
                db.add(
                    Checkpoint(
                        task_id=uid,
                        position="initial",
                        payload=self.vault.seal(
                            uid, {"prompt": prompt, "role": "worker", "task_id": uid}
                        ),
                        updated_at=stamp,
                    )
                )
                record(db, task, {"kind": "queued"}, stamp)
                return task
        except IntegrityError:
            if not digest:
                raise
            with self.store.sessions() as db:
                existing = db.scalar(select(Task).filter_by(idempotency_key=digest))
                if not existing:
                    raise
                if existing.fingerprint != fingerprint:
                    raise Conflict("idempotency_mismatch") from None
                return existing

    def claim(self, worker):
        with self.store.sessions.begin() as db:
            stamp = clock(db)
            due = or_(
                and_(
                    Task.status.in_(WAITING),
                    or_(Task.available_at <= stamp, Task.deadline <= stamp),
                ),
                and_(Task.status.in_(ACTIVE), Task.lease_expires_at <= stamp),
                and_(Task.status == "waiting_approval", Task.available_at <= stamp),
                and_(Task.status == "paused", Task.deadline <= stamp),
            )
            t = db.scalar(
                select(Task)
                .where(due)
                .order_by(Task.available_at, Task.task_id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if not t:
                return None
            if t.status == "waiting_approval":
                from service.approvals import end

                end(db, t, stamp, "expired")
                release(db, t, "failed", stamp, "approval_expired")
                return None
            if t.status in ACTIVE:
                close_attempt(db, t, "expired", stamp)
                cp = db.get_one(Checkpoint, t.task_id)
                executing = db.scalar(
                    select(ToolExecution).filter_by(
                        task_id=t.task_id, status="executing"
                    )
                )
                if executing:
                    if not executing.replay_safe:
                        executing.status = "unknown"
                        release(
                            db,
                            t,
                            "reconciliation_required",
                            stamp,
                            "tool_outcome_unknown",
                        )
                        return None
                    executing.status = "pending"
                if cp.position == "model_inflight":
                    record(
                        db,
                        t,
                        {
                            "kind": "model_outcome_unknown",
                            "possible_duplicate_cost": True,
                        },
                        stamp,
                    )
                if stop_requested(db, t, stamp):
                    return None
                t.retry_reason = "lease_expired"
                if t.retries >= MAX_RETRIES:
                    release(db, t, "failed", stamp, "retry_limit")
                    return None
                t.retries += 1
                record(db, t, {"kind": "lease_expired"}, stamp)
            if stop_requested(db, t, stamp):
                return None
            t.preview = None
            t.worker_id = worker
            t.attempt_count += 1
            t.fencing_token += 1
            t.lease_expires_at = stamp + timedelta(seconds=self.lease_seconds)
            t.status = "running"
            db.add(
                TaskAttempt(
                    task_id=t.task_id,
                    token=t.fencing_token,
                    started_at=stamp,
                    worker_id=worker,
                )
            )
            record(
                db,
                t,
                {"kind": "claimed", "worker": worker, "token": t.fencing_token},
                stamp,
            )
            return Lease(t.task_id, worker, t.fencing_token)

    @contextmanager
    def owned(self, lease):
        with self.store.sessions.begin() as db:
            t = db.get_one(Task, lease.task_id, with_for_update=True)
            stamp = clock(db)
            if (
                t.status not in ACTIVE
                or t.worker_id != lease.worker
                or t.fencing_token != lease.token
                or utc(t.lease_expires_at) <= stamp
            ):
                raise LostLease
            expiry = utc(t.lease_expires_at)
            yield db, t, stamp
            # A delayed transaction must not commit a stale write after lease expiry.
            if clock(db) >= expiry:
                raise LostLease

    def heartbeat(self, lease):
        with self.owned(lease) as (_, t, stamp):
            t.lease_expires_at = stamp + timedelta(seconds=self.lease_seconds)
            t.updated_at = stamp

    def control(self, uid, action):
        with self.store.sessions.begin() as db:
            t = db.get(Task, uid, with_for_update=True)
            if not t:
                raise LookupError
            stamp = clock(db)
            status = t.status
            if action == "cancel":
                if status in ("cancelled", "cancel_requested"):
                    return t
                if status in (*WAITING, "paused", "waiting_approval"):
                    release(db, t, "cancelled", stamp)
                    return t
                if status not in ACTIVE:
                    raise Conflict("already_finished")
                t.status = "cancel_requested"
            elif action == "pause":
                if status in ("pause_requested", "paused"):
                    return t
                if status in WAITING:
                    t.status = "paused"
                elif status == "running":
                    t.status = "pause_requested"
                else:
                    raise Conflict("cannot_pause")
            elif action == "resume":
                if status in (*WAITING, "running"):
                    return t
                if status != "paused":
                    raise Conflict("cannot_resume")
                t.status = "queued"
            else:
                raise LookupError
            record(db, t, {"kind": t.status}, stamp)
            return t

    def purge(self):
        with self.store.sessions.begin() as db:
            stamp = clock(db)
            tasks = db.scalars(
                select(Task)
                .where(Task.expires_at <= stamp)
                .limit(50)
                .with_for_update(skip_locked=True)
            ).all()
            for t in tasks:
                t.result = t.preview = t.expires_at = None
                db.get_one(Checkpoint, t.task_id).payload = None
                db.execute(
                    update(ToolExecution)
                    .where(ToolExecution.task_id == t.task_id)
                    .values(result=None)
                )
                record(db, t, {"kind": "payload_expired"}, stamp)
            return len(tasks)
