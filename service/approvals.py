"""Lock the task before its approvals. Approval and execution are separate transactions."""

import os
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select

from core.policy import VERSION
from core.tools import Pin
from service.schema import Approval
from service.tasks import Conflict, clock, record, release, utc


def public(a):
    return {
        k: getattr(a, k)
        for k in (
            "approval_id",
            "task_id",
            "logical_id",
            "tool_name",
            "summary",
            "digest",
            "resource",
            "risk",
            "policy_version",
            "status",
            "created_at",
            "expires_at",
            "decided_at",
            "pinned_at",
        )
    }


def end(db, t, stamp, status):
    for a in db.scalars(
        select(Approval)
        .filter_by(task_id=t.task_id)
        .where(Approval.status.in_(("pending", "approved")))
    ):
        a.status = status
        a.decided_at = a.decided_at or stamp


def decide(queue, uid, aid, action):
    from service.schema import Task

    with queue.store.sessions.begin() as db:
        t = db.get(Task, uid, with_for_update=True)
        a = db.get(Approval, aid)
        if not t or not a or a.task_id != uid:
            raise LookupError
        stamp = clock(db)
        if t.status != "waiting_approval" or a.status != "pending":
            raise Conflict("approval_closed")
        a.decided_at = stamp
        if stamp >= utc(a.expires_at):
            a.status = "expired"
            release(db, t, "failed", stamp, "approval_expired")
        elif action == "approve":
            a.status = "approved"
            t.status = "queued"
            t.available_at = stamp
        elif action == "reject":
            a.status = "rejected"
            release(db, t, "failed", stamp, "approval_rejected")
        else:
            raise Conflict("invalid_action")
        record(
            db, t, {"kind": "approval", "approval_id": aid, "status": a.status}, stamp
        )
        return public(a)


def pin(queue, db, t, stamp, item, policy):
    """The durable side effect is the pinned_at field on this unique receipt."""
    fn = item["call"]["function"]
    label = Pin.model_validate_json(fn["arguments"]).label
    logical = item["logical_id"]
    digest = queue.vault.fingerprint(
        [t.task_id, logical, fn["name"], label, policy, "local"]
    )
    a = db.scalar(select(Approval).filter_by(task_id=t.task_id, logical_id=logical))
    if not a:
        expiry = min(
            utc(t.deadline),
            stamp + timedelta(seconds=max(1, int(os.getenv("APPROVAL_TTL", "120")))),
        )
        a = Approval(
            approval_id=str(uuid4()),
            task_id=t.task_id,
            logical_id=logical,
            tool_name=fn["name"],
            summary=label,
            digest=digest,
            resource=policy["resource"],
            risk=policy["risk"],
            policy_version=VERSION,
            status="pending",
            created_at=stamp,
            expires_at=expiry,
        )
        db.add(a)
        t.available_at = expiry
        release(db, t, "waiting_approval", stamp)
        return False
    if (a.digest, a.summary, a.tool_name, a.policy_version, a.resource, a.risk) != (
        digest,
        label,
        fn["name"],
        VERSION,
        policy["resource"],
        policy["risk"],
    ):
        release(db, t, "failed", stamp, "approval_mismatch")
        return False
    if a.status == "consumed" and a.pinned_at:
        return True
    if a.status != "approved" or stamp >= utc(a.expires_at):
        a.status = "expired"
        release(db, t, "failed", stamp, "approval_expired")
        return False
    a.status = "consumed"
    a.pinned_at = stamp
    record(
        db,
        t,
        {"kind": "approval", "approval_id": a.approval_id, "status": "consumed"},
        stamp,
    )
    return True
