"""Explicit offline HTTP protocol fixture. No network or estimated accuracy."""

import json

import httpx


def respond(request):
    body = json.loads(request.content)
    prompt = body["state"]
    q = body["questions"]
    high = "+" in prompt and "?" not in prompt
    deep = "分析" in prompt

    def choose(k, name):
        if name not in q[k]["criteria"]:
            name = "none"
        return {
            "type": "choice",
            "choice": name,
            "probabilities": {x: float(x == name) for x in q[k]["criteria"]},
            "confidence": 0.95 if high or deep else 0.4,
        }

    return httpx.Response(
        200,
        json={
            "model": "fixture",
            "usage": {"input_tokens": 0, "output_tokens": 0},
            "answers": {
                "task": choose("task", "math" if high else "files"),
                "tool": choose(
                    "tool",
                    "sandbox_add"
                    if prompt.startswith("sandbox ")
                    else ("add" if high else "read_text"),
                ),
                "deep": {"type": "noul", "noul": float(deep)},
                "complexity": {
                    "type": "score",
                    "score": float(deep),
                    "legend": dict(enumerate(q["complexity"]["criteria"])),
                    "probabilities": {"0": float(not deep), "1": float(deep)},
                    "confidence": 0.96,
                },
            },
        },
    )
