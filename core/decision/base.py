from typing import Protocol

from .schemas import DecisionResult


class DecisionModel(Protocol):
    def decide(
        self, prompt: str, tools: dict[str, str], timeout: float
    ) -> DecisionResult: ...
