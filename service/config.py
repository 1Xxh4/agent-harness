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
