import os

import httpx

from .base import DecisionModel
from .jev import JevAdapter


def mode():
    if os.getenv("JEV_FIXTURE") == "1":
        return "disabled" if os.getenv("MODEL") else "fixture"
    return "jev" if os.getenv("JEV_ENABLED") == "1" else "disabled"


def configured():
    if mode() == "fixture":
        from .fixture import respond

        return JevAdapter("fixture", transport=httpx.MockTransport(respond))
    if mode() == "jev" and os.getenv("TYPESAFE_API_KEY"):
        return JevAdapter(
            os.environ["TYPESAFE_API_KEY"], os.getenv("JEV_MODEL", "jev-latest")
        )
    return None


def route(model: DecisionModel | None, prompt, schemas, timeout, threshold):
    tools = {s["function"]["name"]: s["function"]["description"] for s in schemas}
    data = {"mode": mode(), "threshold": threshold, "candidate": None}
    if model is None:
        return dict(data, reason="missing_key")
    try:
        result = model.decide(prompt, tools, min(5, timeout))
        a = result.answers
        confidence = min(a.task.confidence, a.tool.confidence, a.complexity.confidence)
        data.update(result.model_dump(), confidence=confidence)
        if (
            confidence < threshold
            or a.deep.noul > 1 - threshold
            or a.complexity.score >= 0.5
        ):
            reason = "low_confidence" if confidence < threshold else "needs_planning"
        elif a.task.choice == "other" or a.tool.choice not in tools:
            reason = "ambiguous"
        else:
            reason = "shortlist"
            data["candidate"] = a.tool.choice
        return dict(data, reason=reason)
    except httpx.TimeoutException, TimeoutError:
        return dict(data, reason="decision_timeout")
    except httpx.HTTPError, ValueError, TypeError:
        return dict(data, reason="decision_unavailable")
