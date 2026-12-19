"""Commit the execution cursor, its ledger and the public event atomically."""

import json
import time

from core.model import ModelError
from service.schema import Checkpoint, ToolExecution
from service.tasks import Halt, record, release, schedule, stop_requested, utc


class Journal:
    def __init__(self, queue, lease):
        self.queue = queue
        self.lease = lease
        self.buffer = ""
        self.last_preview = 0

    def load(self):
        with self.queue.owned(self.lease) as (db, t, stamp):
            if not stop_requested(db, t, stamp):
                cp = db.get_one(Checkpoint, t.task_id)
                return (
                    t,
                    self.queue.vault.open(t.task_id, cp.payload),
                    (utc(t.deadline) - stamp).total_seconds(),
                )
        raise Halt

    def delta(self, part):
        self.buffer = (self.buffer + part)[-16000:]
        if time.monotonic() - self.last_preview < 0.25:
            return
        with self.queue.owned(self.lease) as (_, t, stamp):
            if utc(t.deadline) > stamp:
                t.preview = self.queue.vault.seal(t.task_id + ":preview", self.buffer)
        self.last_preview = time.monotonic()

    def save(self, position, state, event):
        before = position.endswith("_inflight")
        self.buffer = ""
        self.last_preview = 0
        with self.queue.owned(self.lease) as (db, t, stamp):
            if before and stop_requested(db, t, stamp):
                stopped = True
            else:
                stopped = self._save(db, t, stamp, position, state, event)
                if not stopped and not before:
                    stopped = stop_requested(db, t, stamp)
        if stopped:
            raise Halt

    def _save(self, db, t, stamp, position, state, event):
        uid = t.task_id
        cp = db.get_one(Checkpoint, uid)
        t.preview = None
        t.updated_at = stamp
        role = state["role"]
        if position == "model_inflight":
            if t.model_requests >= (12 if t.review else 6):
                release(db, t, "failed", stamp, "request_limit")
                return True
            t.model_requests += 1
        elif position == "model_saved":
            t.turn += 1
            for item in state["batch"]:
                call = item["call"]
                db.add(
                    ToolExecution(
                        task_id=uid,
                        logical_id=item["logical_id"],
                        call_id=self.queue.vault.fingerprint([uid, call["id"]])[:24],
                        name=call["function"]["name"],
                        status="pending",
                        replay_safe=item["safe"],
                    )
                )
        elif position in ("tool_inflight", "tool_saved"):
            row = db.get_one(ToolExecution, (uid, event["logical_id"]))
            if position == "tool_inflight":
                if row.status != "pending":
                    raise RuntimeError("unexpected_tool_state")
                if t.tool_calls >= 12:
                    release(db, t, "failed", stamp, "tool_limit")
                    return True
                from sqlalchemy import select

                from service.approvals import pin
                from service.schema import Approval

                policy = event["policy"]
                record(
                    db,
                    t,
                    {
                        "kind": "policy",
                        "name": row.name,
                        "logical_id": row.logical_id,
                        **policy,
                    },
                    stamp,
                )
                item = state["batch"][0]
                if row.name != event["name"] or item["logical_id"] != row.logical_id:
                    release(db, t, "failed", stamp, "approval_mismatch")
                    return True
                if policy["decision"] == "REQUIRE_APPROVAL":
                    if not pin(self.queue, db, t, stamp, item, policy):
                        if t.status == "waiting_approval":
                            cp.position = "waiting_approval"
                        cp.updated_at = stamp
                        return True
                    state.setdefault("receipts", {})[row.logical_id] = json.dumps(
                        {"result": {"pinned": True}}
                    )
                elif db.scalar(
                    select(Approval).filter_by(task_id=uid, logical_id=row.logical_id)
                ):
                    release(db, t, "failed", stamp, "approval_mismatch")
                    return True
                elif policy["decision"] == "DENY" and policy["error"] == "tool_denied":
                    row.status = "failed"
                    release(db, t, "failed", stamp, "tool_denied")
                    return True
                state["keyed_inflight"] = state["batch"][0]["keyed"]
                row.status = "executing"
                t.tool_calls += 1
            else:
                if row.status != "executing":
                    raise RuntimeError("unexpected_tool_state")
                error = event["status"]
                if (not row.replay_safe or state.get("keyed_inflight")) and error in (
                    "tool_timeout",
                    "tool_failed",
                    "output_limit",
                    "mcp_disconnected",
                    "mcp_timeout",
                ):
                    row.status = "unknown"
                    release(
                        db, t, "reconciliation_required", stamp, "tool_outcome_unknown"
                    )
                    return True
                state.pop("keyed_inflight", None)
                row.status = "succeeded" if error == "ok" else "failed"
                row.result = self.queue.vault.seal(
                    uid + ":" + row.logical_id,
                    json.loads(state["messages"][-1]["content"]),
                )
        cp.payload = self.queue.vault.seal(uid, state)
        cp.position = position
        cp.updated_at = stamp
        if event:
            public = {k: v for k, v in event.items() if k != "result"}
            if "call_id" in public:
                public["call_id"] = self.queue.vault.fingerprint(
                    [uid, public["call_id"]]
                )[:24]
            record(db, t, {**public, "agent": role}, stamp)
        if position == "model_saved" and "answer" in state:
            record(
                db, t, {"kind": "answer", "step": state["turn"], "agent": role}, stamp
            )
        return False

    def finish(self, result):
        with self.queue.owned(self.lease) as (db, t, stamp):
            if stop_requested(db, t, stamp):
                return
            t.result = self.queue.vault.seal(t.task_id + ":result", result)
            release(db, t, "succeeded", stamp)

    def fail(self, exc):
        from cryptography.exceptions import InvalidTag

        from core.runtime import Limit

        reason = str(exc) if isinstance(exc, (ModelError, Limit)) else "internal_error"
        if isinstance(exc, InvalidTag):
            reason = "payload_unreadable"
        with self.queue.owned(self.lease) as (db, t, stamp):
            cp = db.get_one(Checkpoint, t.task_id)
            if cp.position == "tool_inflight":
                from sqlalchemy import select

                row = db.scalar(
                    select(ToolExecution).filter_by(
                        task_id=t.task_id, status="executing"
                    )
                )
                if row and not row.replay_safe:
                    row.status = "unknown"
                    release(
                        db, t, "reconciliation_required", stamp, "tool_outcome_unknown"
                    )
                    return
                if row:
                    row.status = "pending"
            if cp.position == "model_inflight" and reason in (
                "model_timeout",
                "model_network",
                "deadline_exceeded",
                "internal_error",
            ):
                record(
                    db,
                    t,
                    {
                        "kind": "model_outcome_unknown",
                        "possible_duplicate_cost": True,
                    },
                    stamp,
                )
            if reason in ("model_connect", "model_http_429", "model_http_503"):
                cp.position = "retry_wait"
                record(db, t, {"kind": "retry", "reason": reason}, stamp)
                schedule(db, t, stamp, reason)
            elif t.status == "cancel_requested":
                release(db, t, "cancelled", stamp)
            else:
                release(db, t, "failed", stamp, reason)
