"""Submission and observation only. Execution belongs to service.worker."""

import json
import os
import time
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import inspect, select, text

from service.config import resources
from service.protection import Vault
from service.schema import Checkpoint, Task, TaskEvent, ToolExecution
from service.store import Store
from service.store import Task as Legacy
from service.tasks import FINAL, Conflict, Queue, clock, utc


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    prompt: str = Field(min_length=1, max_length=4000)
    review: bool = False
    model_alias: str | None = None
    deadline_seconds: int = Field(default=180, ge=1, le=3600, strict=True)


def summary(t):
    return {"id": t.task_id, "status": t.status, "created": utc(t.created_at)}


def legacy_summary(t):
    return {"id": t.id, "status": t.status, "created": utc(t.created), "legacy": True}


def create_app(url=None, model=None, *, vault=None):
    @asynccontextmanager
    async def lifespan(api):
        store = Store(url or os.environ["DATABASE_URL"])
        try:
            if store.engine.dialect.name != "postgresql" and url is None:
                raise RuntimeError("PostgreSQL required")
            queue = Queue(store, vault or Vault())
            inspector = inspect(store.engine)
            if not inspector.has_table("runtime_tasks") or not inspector.has_table(
                "runtime_approvals"
            ):
                raise RuntimeError("run alembic upgrade head")
            api.state.legacy = inspector.has_table("harness_tasks")
            api.state.queue = queue
            api.state.models, api.state.registry = await resources(model)
            yield
        finally:
            store.engine.dispose()

    api = FastAPI(lifespan=lifespan)

    @api.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse(status_code=422, content={"detail": "invalid_request"})

    @api.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    from core.decision.router import mode
    from service import approvals
    from service.schema import Approval

    @api.get("/approvals")
    def waiting():
        with api.state.queue.store.sessions() as db:
            return [
                approvals.public(a)
                for a in db.scalars(
                    select(Approval)
                    .filter_by(status="pending")
                    .order_by(Approval.created_at)
                )
            ]

    @api.post("/tasks/{key}/approvals/{aid}/{action}")
    def decide(
        key: str,
        aid: str,
        action: Literal["approve", "reject"],
        x_harness_action: str = Header(),
    ):
        if x_harness_action != "review":
            raise HTTPException(403, "approval_header_required")
        try:
            return approvals.decide(api.state.queue, key, aid, action)
        except LookupError:
            raise HTTPException(404, "unknown_approval") from None

    @api.get("/health")
    def health():
        with api.state.queue.store.engine.connect() as db:
            db.execute(text("SELECT 1"))
        return {
            "mode": "offline" if list(api.state.models) == ["offline"] else "live",
            "decision_mode": mode(),
            "approvals": True,
            "models": list(api.state.models),
            "tools": [s["function"]["name"] for s in api.state.registry.schemas()],
        }

    @api.post("/tasks", status_code=202)
    def submit(
        request: Request,
        idempotency_key: str | None = Header(
            None, min_length=1, max_length=128, pattern=r"^[!-~]+$"
        ),
    ):
        models = api.state.models
        alias = (
            request.model_alias
            if request.model_alias is not None
            else next(iter(models))
        )
        if alias not in models or (request.review and alias == "offline"):
            raise HTTPException(422, "invalid_model")
        return summary(
            api.state.queue.submit(
                request.prompt,
                alias,
                request.review,
                idempotency_key,
                request.deadline_seconds,
            )
        )

    @api.get("/tasks")
    def recent():
        with api.state.queue.store.sessions() as db:
            rows = [
                summary(t)
                for t in db.scalars(
                    select(Task).order_by(Task.created_at.desc()).limit(20)
                )
            ]
            if api.state.legacy:
                rows.extend(
                    legacy_summary(t)
                    for t in db.scalars(
                        select(Legacy).order_by(Legacy.created.desc()).limit(20)
                    )
                )
        return sorted(rows, key=lambda x: x["created"], reverse=True)[:20]

    def snapshot(key, cursor=0):
        q = api.state.queue
        with q.store.sessions() as db:
            if db.bind.dialect.name == "postgresql":
                db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            t = db.get(Task, key)
            if not t:
                old = db.get(Legacy, key) if api.state.legacy else None
                if not old:
                    raise HTTPException(404, "unknown_task")
                return {
                    **legacy_summary(old),
                    "result": old.result,
                    "error": old.error,
                    "events": [
                        {**e, "seq": i}
                        for i, e in enumerate(old.events, 1)
                        if i > cursor
                    ],
                }
            cp = db.get_one(Checkpoint, key)
            rows = db.scalars(
                select(TaskEvent)
                .where(
                    TaskEvent.task_id == key,
                    TaskEvent.seq > cursor,
                    TaskEvent.seq <= t.event_seq,
                )
                .order_by(TaskEvent.seq)
            )
            events = [dict(e.data) for e in rows]
            stamp = clock(db)
            visible = not t.expires_at or utc(t.expires_at) > stamp
            if visible:
                for e in events:
                    if e["kind"] == "tool_end" and e["name"] in {
                        "add",
                        "analyze_csv",
                        "text_stats",
                        "mcp_add",
                    }:
                        row = db.get(ToolExecution, (key, e["logical_id"]))
                        if row and row.result:
                            e["result"] = q.vault.open(
                                key + ":" + row.logical_id, row.result
                            ).get("result")
            return {
                **summary(t),
                "approvals": [
                    approvals.public(a)
                    for a in db.scalars(select(Approval).filter_by(task_id=key))
                ],
                "updated_at": utc(t.updated_at),
                "config_version": t.config_version,
                "next_attempt_at": utc(t.available_at)
                if t.status == "recovery_pending"
                else None,
                "deadline": utc(t.deadline),
                "attempt_count": t.attempt_count,
                "worker_id": t.worker_id,
                "turn": t.turn,
                "model_requests": t.model_requests,
                "tool_calls": t.tool_calls,
                "retry_reason": t.retry_reason,
                "retries": t.retries,
                "checkpoint": cp.position,
                "elapsed_ms": round(
                    (
                        (utc(t.updated_at) if t.status in FINAL else stamp)
                        - utc(t.created_at)
                    ).total_seconds()
                    * 1000
                ),
                "events": events,
                "error": t.error,
                "result": q.vault.open(key + ":result", t.result)
                if visible and t.result
                else None,
                "preview": q.vault.open(key + ":preview", t.preview)
                if t.preview
                else "",
                "expired": cp.payload is None or not visible,
            }

    @api.get("/tasks/{key}")
    def detail(key: str):
        return snapshot(key)

    @api.post("/tasks/{key}/{action}")
    def control(key: str, action: Literal["pause", "cancel", "resume"]):
        try:
            return summary(api.state.queue.control(key, action))
        except LookupError:
            raise HTTPException(404, "unknown_or_legacy_task") from None

    @api.get("/tasks/{key}/events")
    def stream_events(key: str, last_event_id: int = Header(0, ge=0)):
        initial = snapshot(key, last_event_id)

        def feed():
            data = initial
            cursor = last_event_id
            last_ping = time.monotonic()
            while True:
                for event in data["events"]:
                    cursor = event["seq"]
                    yield f"id: {cursor}\nevent: trace\ndata: {json.dumps(event)}\n\n"
                if data["status"] in FINAL or data.get("legacy"):
                    yield f"event: end\ndata: {data['status']}\n\n"
                    break
                if time.monotonic() - last_ping >= 5:
                    yield ": heartbeat\n\n"
                    last_ping = time.monotonic()
                time.sleep(0.5)
                data = snapshot(key, cursor)

        return StreamingResponse(
            feed(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store"},
        )

    return api


app = create_app()
