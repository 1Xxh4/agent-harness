"""Durable queue. The original harness_tasks table is deliberately outside this metadata."""

from datetime import datetime
from typing import ClassVar

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict] = {
        datetime: DateTime(timezone=True),
        bytes: LargeBinary,
        str: Text,
    }


class Task(Base):
    __tablename__ = "runtime_tasks"
    task_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    status: Mapped[str]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    deadline: Mapped[datetime]
    available_at: Mapped[datetime]
    attempt_count: Mapped[int] = mapped_column(default=0)
    fencing_token: Mapped[int] = mapped_column(default=0)
    worker_id: Mapped[str | None]
    lease_expires_at: Mapped[datetime | None]
    idempotency_key: Mapped[str | None] = mapped_column(unique=True)
    fingerprint: Mapped[str]
    config_version: Mapped[str]
    model_alias: Mapped[str]
    review: Mapped[bool]
    model_requests: Mapped[int] = mapped_column(default=0)
    tool_calls: Mapped[int] = mapped_column(default=0)
    retries: Mapped[int] = mapped_column(default=0)
    event_seq: Mapped[int] = mapped_column(default=0)
    turn: Mapped[int] = mapped_column(default=0)
    retry_reason: Mapped[str | None]
    error: Mapped[str | None]
    result: Mapped[bytes | None]
    preview: Mapped[bytes | None]
    expires_at: Mapped[datetime | None]
    __table_args__ = (
        Index("ix_due", "status", "available_at"),
        Index("ix_lease", "lease_expires_at"),
        Index("ix_expiry", "expires_at"),
    )


class TaskAttempt(Base):
    __tablename__ = "runtime_attempts"
    task_id: Mapped[str] = mapped_column(ForeignKey(Task.task_id), primary_key=True)
    token: Mapped[int] = mapped_column(primary_key=True)
    worker_id: Mapped[str]
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    outcome: Mapped[str | None]


class Checkpoint(Base):
    __tablename__ = "runtime_checkpoints"
    task_id: Mapped[str] = mapped_column(ForeignKey(Task.task_id), primary_key=True)
    position: Mapped[str]
    payload: Mapped[bytes | None]
    updated_at: Mapped[datetime]


class ToolExecution(Base):
    __tablename__ = "runtime_tools"
    task_id: Mapped[str] = mapped_column(ForeignKey(Task.task_id), primary_key=True)
    logical_id: Mapped[str] = mapped_column(primary_key=True)
    call_id: Mapped[str]
    name: Mapped[str]
    status: Mapped[str]
    replay_safe: Mapped[bool]
    result: Mapped[bytes | None]


class TaskEvent(Base):
    __tablename__ = "runtime_events"
    task_id: Mapped[str] = mapped_column(ForeignKey(Task.task_id), primary_key=True)
    seq: Mapped[int] = mapped_column(primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)


class Approval(Base):
    __tablename__ = "runtime_approvals"
    approval_id: Mapped[str] = mapped_column(primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey(Task.task_id))
    logical_id: Mapped[str]
    tool_name: Mapped[str]
    summary: Mapped[str]
    digest: Mapped[str]
    resource: Mapped[str]
    risk: Mapped[str]
    policy_version: Mapped[str]
    status: Mapped[str]
    created_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    decided_at: Mapped[datetime | None]
    pinned_at: Mapped[datetime | None]
    __table_args__ = (
        Index("ix_approval_due", "status", "expires_at"),
        UniqueConstraint("task_id", "logical_id"),
    )
