import os
from threading import Lock

from core.model import ModelClient, ModelError


class RequestBudget:
    """Per API process. Includes retries. Zero means no operator cap."""

    def __init__(self, limit):
        self.limit = limit
        self.used = 0
        self.lock = Lock()

    def __call__(self):
        with self.lock:
            if self.limit and self.used >= self.limit:
                raise ModelError("request_budget")
            self.used += 1


def configured():
    protocol = os.getenv("MODEL_PROTOCOL", "openai")
    models = {}
    budget = RequestBudget(int(os.getenv("MODEL_REQUEST_CAP", "0")))
    for name in os.getenv("MODEL", "").split(","):
        name = name.strip()
        if name:
            models[name] = ModelClient(
                name,
                protocol=protocol,
                stream=os.getenv("MODEL_STREAM") == "1",
                timeout=90,
                before_request=budget,
                retries=1,
            )
    return models


def settings_version():
    import hashlib

    from service.tasks import VERSION

    values = [
        os.getenv(k, "")
        for k in (
            "MODEL_PROTOCOL",
            "MODEL_STREAM",
            "WORKSPACE_ROOT",
            "ENABLE_MCP",
            "BASE_URL",
            "ANTHROPIC_BASE_URL",
            "RUNTIME_REVISION",
        )
    ]
    for key in (
        "MODEL",
        "JEV_ENABLED",
        "JEV_MODEL",
        "JEV_FIXTURE",
        "JEV_THRESHOLD",
        "CONTEXT_PROFILES",
        "ALLOW_PIN",
        "MCP_DISABLED",
        "APPROVAL_TTL",
        "ENABLE_SANDBOX",
    ):
        if os.getenv(key):
            values.append((key, os.environ[key]))
    return VERSION + "-" + hashlib.sha256(repr(values).encode()).hexdigest()[:16]


async def resources(model=None):
    from pathlib import Path

    from core.mcp_client import catalog, disabled, discover
    from core.runtime import Offline
    from core.tools import ADD, Registry, ToolError
    from core.workspace import TEXT_STATS, workspace_tools

    models = (
        {"injected": model}
        if model is not None
        else configured() or {"offline": Offline()}
    )
    tools = [ADD, TEXT_STATS]
    permissions = {"compute"}
    if os.getenv("ALLOW_PIN") == "1":
        from core.tools import PIN

        tools.append(PIN)
        permissions.add("task.pin")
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
    if os.getenv("ENABLE_MCP") == "1":
        for alias, permission, discover_fn in [
            ("mcp_add", "mcp.add", discover),
            ("catalog_lookup", "catalog.read", catalog),
        ]:
            if disabled(alias):
                continue
            try:
                tools.extend(await discover_fn())
            except ToolError:
                continue
            permissions.add(permission)
    if os.getenv("ENABLE_SANDBOX") == "1":
        from core.isolation import SANDBOX

        tools.append(SANDBOX)
        permissions.add("sandbox.add")
    return models, Registry(*tools, permissions=frozenset(permissions))
