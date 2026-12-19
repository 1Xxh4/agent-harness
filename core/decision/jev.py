import httpx

from .schemas import DecisionResult

TASKS = {
    "math": "Arithmetic",
    "files": "Workspace lookup or analysis",
    "other": "Other or ambiguous",
}
LEVELS = ["One simple operation", "Complex planning or multiple steps"]


def questions(tools):
    return {
        "task": {"type": "choice", "instructions": "Classify task", "criteria": TASKS},
        "tool": {
            "type": "choice",
            "instructions": "Best single tool",
            "criteria": {**tools, "none": "No single fit"},
        },
        "complexity": {
            "type": "score",
            "instructions": "Rate planning complexity",
            "criteria": LEVELS,
        },
        "deep": {
            "type": "noul",
            "instructions": "Requires deep reasoning or more than one tool",
        },
    }


class JevAdapter:
    def __init__(self, key, model="jev-latest", transport=None):
        self.key, self.model, self.transport = key, model, transport

    def decide(self, prompt, tools, timeout):
        with (
            httpx.Client(
                trust_env=False, transport=self.transport, timeout=timeout
            ) as client,
            client.stream(
                "POST",
                "https://api.typesafe.ai/v1/systemone",
                headers={"Authorization": "Bearer " + self.key},
                json={
                    "model": self.model,
                    "state": prompt,
                    "questions": questions(tools),
                },
            ) as r,
        ):
            r.raise_for_status()
            buf = bytearray()
            for chunk in r.iter_bytes():
                buf.extend(chunk)
                if len(buf) > 65536:
                    raise ValueError("large_response")
        result = DecisionResult.model_validate_json(buf)
        a = result.answers
        for item, opts in [(a.task, TASKS), (a.tool, {**tools, "none": ""})]:
            if set(item.probabilities) != set(opts) or item.choice not in opts:
                raise ValueError("invalid_choice")
        if set(a.complexity.probabilities) != {"0", "1"} or a.complexity.legend != {
            "0": LEVELS[0],
            "1": LEVELS[1],
        }:
            raise ValueError("invalid_score")
        return result
