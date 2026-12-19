import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

from core.model import Function
from core.policy import Decision, evaluate

# Only trusted bounded operations. A timeout stops waiting, not a running thread.
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="tool")


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Pin(Inputs):
    label: Literal["reviewed", "archive"]


class Pair(Inputs):
    a: int
    b: int


class ToolError(Exception):
    """Internal fixed error codes only."""


@dataclass(frozen=True)
class Tool[T: Inputs]:
    name: str
    description: str
    inputs: type[T]
    run: Callable[[T], object]
    permission: str = "compute"
    timeout: float = 3
    replay_safe: bool = False
    keyed_run: Callable[[T, str], object] | None = None


class Registry:
    def __init__(
        self, *tools: Tool, permissions: frozenset[str] = frozenset({"compute"})
    ):
        self._tools = {}
        self.permissions = permissions
        for tool in tools:
            Function(name=tool.name, arguments="{}")
            if tool.name in self._tools:
                raise ValueError("duplicate_tool")
            self._tools[tool.name] = tool

    def policy(self, fn):
        return evaluate(self._tools.get(fn.name), self.permissions, fn)

    def replay_safe(self, name):
        tool = self._tools.get(name)
        return bool(tool and (tool.replay_safe or tool.keyed_run))

    def keyed(self, name):
        tool = self._tools.get(name)
        return bool(tool and tool.keyed_run)

    def schemas(self):
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.inputs.model_json_schema(),
                },
            }
            for t in self._tools.values()
            if t.permission in self.permissions
        ]

    def execute(
        self,
        fn: Function,
        *,
        remaining: float | None = None,
        execution_key: str | None = None,
    ) -> str:
        tool = self._tools.get(fn.name)
        verdict = self.policy(fn)
        if verdict.decision != Decision.ALLOW:
            return json.dumps({"error": verdict.error or "tool_denied"})
        args = tool.inputs.model_validate_json(fn.arguments)
        timeout = (
            min(tool.timeout, remaining) if remaining is not None else tool.timeout
        )
        if timeout <= 0:
            return '{"error":"tool_timeout"}'
        if tool.keyed_run:
            if not execution_key:
                return '{"error":"missing_execution_key"}'
            job = _pool.submit(tool.keyed_run, args, execution_key)
        else:
            job = _pool.submit(tool.run, args)
        try:
            result = json.dumps(
                {"result": job.result(timeout)}, ensure_ascii=False, allow_nan=False
            )
            if len(result.encode()) > 4096:
                return '{"error":"output_limit"}'
            return result
        except TimeoutError:
            job.cancel()
            return '{"error":"tool_timeout"}'
        except ToolError as exc:
            return json.dumps({"error": str(exc)})
        except Exception:  # noqa: BLE001 - redact plugin errors
            return '{"error":"tool_failed"}'


ADD = Tool("add", "Add two integers", Pair, lambda p: p.a + p.b, replay_safe=True)


def no_direct_pin(args):
    raise ToolError("tool_denied")


PIN = Tool(
    "pin_task",
    "Pin a review or archive marker on this task. Requires human approval.",
    Pin,
    no_direct_pin,
    "task.pin",
    replay_safe=True,
)
