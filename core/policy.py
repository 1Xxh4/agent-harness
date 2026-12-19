"""Deterministic capabilities granted by a trusted registry, never by model output."""

from dataclasses import dataclass
from enum import StrEnum

from pydantic import ValidationError

VERSION = "local-v1"


class Decision(StrEnum):
    ALLOW = "ALLOW"
    DENY = "DENY"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    resource: str
    risk: str
    error: str | None = None

    def public(self):
        return {
            "decision": self.decision.value,
            "resource": self.resource,
            "risk": self.risk,
            "policy_version": VERSION,
            "error": self.error,
        }


def evaluate(tool, grants, fn):
    from core.workspace import permitted

    resource = tool.permission if tool else "unknown"
    risk = {
        "compute": "low",
        "workspace.read": "read",
        "task.pin": "write",
        "mcp.add": "read",
        "catalog.read": "read",
        "sandbox.add": "fixed_job",
    }.get(resource, "blocked")

    def deny(code="tool_denied"):
        return Verdict(Decision.DENY, resource, risk, code)

    if not tool or resource not in grants or risk == "blocked":
        return deny()
    try:
        args = tool.inputs.model_validate_json(fn.arguments)
    except ValidationError:
        return deny("invalid_arguments")
    if resource in {"catalog.read", "mcp.add"}:
        from core.mcp_client import disabled

        if disabled(fn.name):
            return deny()
    if (
        resource == "workspace.read"
        and hasattr(args, "path")
        and not permitted(args.path)
    ):
        return deny()
    if resource == "task.pin":
        return (
            Verdict(Decision.REQUIRE_APPROVAL, resource, risk)
            if fn.name == "pin_task"
            else deny()
        )
    return Verdict(Decision.ALLOW, resource, risk)
