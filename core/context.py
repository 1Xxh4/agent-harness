"""Build a bounded request view. Never mutate the checkpoint transcript."""

import itertools
import json
import os
import re
from dataclasses import dataclass


class Limit(RuntimeError):
    pass


def size(data):
    return len(json.dumps(data, ensure_ascii=False).encode())


@dataclass(frozen=True)
class ContextManager:
    window: int = 32768
    turn: int = 32768
    task: int = 200000
    reasoning: int = 0
    excerpt: int = 768

    def __post_init__(self):
        if any(type(n) != int or n < 0 for n in vars(self).values()):
            raise ValueError("invalid_budget")

    @classmethod
    def configured(cls, alias):
        profiles = json.loads(os.getenv("CONTEXT_PROFILES") or "{}")
        return cls(**profiles.get(alias, profiles.get("*", {})))

    def reserve(self, state, amount):
        if state.get("charged", 0) + amount > self.task:
            raise Limit("token_budget")
        state["charged"] = state.get("charged", 0) + amount

    def settle(self, state, reserved, actual):
        # Keep the conservative charge for unknown or interrupted requests.
        if actual is not None:
            state["actual"] = state.get("actual", 0) + actual
            state["charged"] += actual - reserved
        else:
            state["unknown"] = state.get("unknown", 0) + 1
        if state["charged"] > self.task:
            state["fatal"] = "token_budget"

    def build(self, messages, schemas, state, byte_cap):
        output = 1024 + self.reasoning
        budget = (
            min(self.turn, self.window, self.task - state.get("charged", 0)) - output
        )
        view = list(messages)
        before = size([messages, schemas])

        # UTF-8 byte upper estimate with framing margin, not a provider tokenizer.
        def estimate():
            return size([view, schemas]) + 128 + 16 * len(view)

        sources = []
        terms = set(re.findall(r"\w+", messages[1]["content"].lower()))
        groups = []
        for i, m in enumerate(messages):
            if m["role"] == "assistant":
                groups.append(i)
            if m["role"] != "tool" or len(m["content"].encode()) <= self.excerpt:
                continue
            try:
                data = json.loads(m["content"])
            except ValueError, RecursionError:
                raise Limit("compression_failed") from None
            if not isinstance(data, dict) or not ("result" in data or "error" in data):
                raise Limit("compression_failed")
            if "error" in data:
                continue
            result = data["result"]
            if isinstance(result, dict):
                brief = {
                    k: result[k]
                    for k in (
                        "total",
                        "records",
                        "valid",
                        "anomaly_count",
                        "characters",
                        "lines",
                    )
                    if k in result
                }
                if not brief:
                    brief = str(result)[:100]
            else:
                lines = str(result).splitlines()
                ranked = sorted(
                    lines, key=lambda line: -sum(t in line.lower() for t in terms)
                )
                brief = " ".join(ranked)[:120]
            ref = f"{state.get('role', 'worker')}/messages/{i}"
            reduced = json.dumps(
                {"result": brief, "untrusted_excerpt": True, "ref": ref},
                ensure_ascii=False,
            )
            if len(reduced.encode()) < len(m["content"].encode()):
                view[i] = {**m, "content": reduced}
                sources.append(i)
        compact = view.copy()
        removed = []
        # Evict complete old call/result groups, retaining recent and relevant evidence.
        spans = list(itertools.pairwise(groups))

        def relevance(span):
            text = json.dumps(messages[span[0] : span[1]], ensure_ascii=False).lower()
            return sum(t in text for t in terms)

        for a, b in sorted(spans, key=relevance):
            if estimate() <= budget and size([view, schemas]) <= byte_cap:
                break
            if any(x["role"] not in ("assistant", "tool") for x in messages[a:b]):
                continue
            removed.extend(range(a, b))
            view = [v for i, v in enumerate(compact) if i not in removed]
            # Identify by original index even when providers reuse call IDs.
            if len(view) != len(messages) - len(removed):
                raise Limit("compression_failed")
        after = size([view, schemas])
        if after > byte_cap:
            raise Limit("context_limit")
        if estimate() > budget:
            raise Limit("token_budget")
        meta = {
            "original_estimate": before + 128 + 16 * len(messages),
            "estimated": estimate(),
            "schema_tokens": size(schemas),
            "reserved": output,
            "before": before,
            "bytes": after,
            "version": "extract-v1",
            "sources": sources,
            "removed": removed,
            "task_budget": self.task,
        }
        return view, meta
