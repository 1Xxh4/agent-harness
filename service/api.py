import json
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from core.mcp_client import discover
from core.model import ModelError
from core.runtime import Agent, Limit, Offline
from core.team import collaborate
from core.tools import ADD, Registry, ToolError
from core.workspace import TEXT_STATS, workspace_tools
from service.config import configured
from service.events import Previews
from service.store import Base, Store


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    prompt: str = Field(min_length=1, max_length=4000)
    review: bool = False
    model_alias: str | None = None


class Summary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    status: str
    created: datetime


class Detail(Summary):
    result: str | None
    error: str | None
    events: list[dict]
    preview: str = ""


def create_app(url=None, model=None):
    store = Store(url or os.getenv("DATABASE_URL", "sqlite:///harness.db"))
    previews = Previews()
    catalog = {"injected": model} if model is not None else configured()
    live = bool(catalog)
    if not live:
        catalog = {"offline": Offline()}
    tools = [ADD, TEXT_STATS]
    permissions = {"compute"}
    if os.getenv("WORKSPACE_ROOT"):
        root = Path(os.environ["WORKSPACE_ROOT"])
        if (
            not root.is_absolute()
            or root == Path("/")
            or not root.is_dir()
            or root.resolve() != root
        ):
            raise ValueError("invalid_workspace")
        tools.extend(workspace_tools(root))
        permissions.add("workspace.read")

    @asynccontextmanager
    async def lifespan(app):
        registered = list(tools)
        if os.getenv("ENABLE_MCP") == "1":
            registered.extend(await discover())
            permissions.add("mcp.add")
        app.state.registry = Registry(*registered, permissions=frozenset(permissions))
        Base.metadata.create_all(store.engine)
        try:
            yield
        finally:
            store.engine.dispose()

    api = FastAPI(lifespan=lifespan)

    def execute(key, request):
        store.change(key, status="running")

        start = time.monotonic()
        alias = request.model_alias or next(iter(catalog))
        selected = catalog[alias]

        def emit(event):
            if event["kind"] == "model":
                previews.clear(key)
            store.change(
                key,
                event={
                    **event,
                    "model_alias": alias,
                    "since_start_ms": round((time.monotonic() - start) * 1000),
                },
            )

        try:
            worker = Agent(selected, api.state.registry)
            if request.review:
                result = collaborate(
                    worker, Agent(selected, Registry()), request.prompt, emit
                )
            else:
                result = worker.run(
                    request.prompt, emit, delta=lambda part: previews.append(key, part)
                )
        except Exception as exc:  # noqa: BLE001 - redact internal failures
            reason = (
                str(exc)
                if isinstance(exc, (ModelError, Limit, ToolError))
                else "internal_error"
            )
            emit({"kind": "failed", "reason": reason})
            store.change(key, status="failed", error=reason)
        else:
            store.change(key, status="succeeded", result=result)
        finally:
            previews.clear(key)

    @api.get("/health")
    def health():
        with store.engine.connect() as db:
            db.execute(text("SELECT 1"))
        return {
            "mode": "live" if live else "offline",
            "models": list(catalog),
            "tools": [s["function"]["name"] for s in api.state.registry.schemas()],
        }

    @api.post("/tasks", status_code=202)
    def submit(request: Request, background: BackgroundTasks):
        if request.review and not live:
            raise HTTPException(422, "review_requires_model")
        if request.model_alias is not None and request.model_alias not in catalog:
            raise HTTPException(422, "unknown_model")
        key = str(uuid4())
        store.create(key)
        background.add_task(execute, key, request)
        return {"id": key, "status": "queued"}

    @api.get("/tasks", response_model=list[Summary])
    def recent():
        return store.recent()

    @api.get("/tasks/{key}", response_model=Detail)
    def detail(key: str):
        task = store.get(key)
        if not task:
            raise HTTPException(404, "unknown_task")
        return Detail.model_validate(task).model_copy(
            update={"preview": previews.get(key)}
        )

    @api.get("/tasks/{key}/events")
    def stream_events(key: str, last_event_id: int = Header(0, ge=0)):
        if not store.get(key):
            raise HTTPException(404, "unknown_task")

        def feed():
            cursor = last_event_id
            last_ping = time.monotonic()
            while task := store.get(key):
                for event in task.events[cursor:]:
                    cursor += 1
                    yield f"id: {cursor}\nevent: trace\ndata: {json.dumps(event)}\n\n"
                if task.status not in ("queued", "running"):
                    yield f"event: end\ndata: {task.status}\n\n"
                    break
                if time.monotonic() - last_ping >= 5:
                    yield ": heartbeat\n\n"
                    last_ping = time.monotonic()
                time.sleep(0.5)

        return StreamingResponse(
            feed(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store"},
        )

    return api


app = create_app()
