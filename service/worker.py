"""Run with python -m service.worker. One executor per configured slot."""

import asyncio
import logging
import os
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from copy import copy
from threading import Event, Thread
from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError

from core.context import ContextManager
from core.model import ModelClient
from core.runtime import Agent, Limit
from core.team import review_prompt
from core.tools import Registry
from service.checkpoints import Journal
from service.config import resources, settings_version
from service.protection import Vault
from service.store import Store
from service.tasks import Halt, LostLease, Queue


def renew(queue, lease, done):
    while not done.wait(queue.lease_seconds / 3):
        try:
            queue.heartbeat(lease)
        except LostLease, SQLAlchemyError:
            return


class Worker:
    def __init__(self, queue, models, registry, *, name=None, hook=None, delay=0):
        self.queue = queue
        self.models = models
        self.registry = registry
        self.name = name or f"{socket.gethostname()}-{uuid4().hex[:8]}"
        self.hook = hook
        self.delay = delay

    def once(self):
        lease = self.queue.claim(self.name)
        if not lease:
            return False
        self.execute(lease)
        return True

    def execute(self, lease):
        done = Event()
        heart = Thread(target=renew, args=(self.queue, lease, done), daemon=True)
        heart.start()
        journal = Journal(self.queue, lease)

        def save(position, state, event):
            journal.save(position, state, event)
            if self.hook:
                self.hook(position)
            if self.delay and position in ("model_saved", "tool_saved"):
                time.sleep(self.delay)

        try:
            try:
                task, state, seconds = journal.load()
                if (
                    task.config_version != settings_version()
                    or task.model_alias not in self.models
                ):
                    raise Limit("config_changed")
                if state.get("decision_pending") and not state.get("decision"):
                    state["decision"] = {
                        "candidate": None,
                        "mode": "unknown",
                        "reason": "decision_outcome_unknown",
                    }
                    state.pop("decision_pending")
                    save(
                        "decision_saved",
                        state,
                        {
                            "kind": "decision",
                            "possible_duplicate_cost": True,
                            **state["decision"],
                        },
                    )
                model = self.models[task.model_alias]
                if isinstance(model, ModelClient):
                    model = copy(model)
                    model.retries = 0
                    model.durable = True
                deadline = time.monotonic() + seconds
                while True:
                    registry = (
                        self.registry if state["role"] == "worker" else Registry()
                    )
                    agent = Agent(
                        model,
                        registry,
                        context=ContextManager.configured(task.model_alias),
                        deadline_seconds=deadline - time.monotonic(),
                    )
                    result = agent.run(
                        state["prompt"],
                        state=state,
                        checkpoint=save,
                        delta=journal.delta,
                    )
                    if not task.review or state["role"] == "reviewer":
                        break
                    prompt = review_prompt(state["prompt"], result)
                    state = {
                        **{
                            k: state[k]
                            for k in ("charged", "actual", "unknown", "decision")
                            if k in state
                        },
                        "worker_messages": state["messages"],
                        "role": "reviewer",
                        "prompt": prompt,
                        "task_id": task.task_id,
                    }
                    save("review", state, {"kind": "review"})
                journal.finish(result)
            except Halt, LostLease, SQLAlchemyError:
                raise
            except Exception as exc:  # noqa: BLE001 - record only sanitized failure codes
                journal.fail(exc)
        except Halt, LostLease:
            return
        finally:
            done.set()
            heart.join(timeout=1)

    def loop(self):
        last = 0
        while True:
            try:
                if time.monotonic() - last > 30:
                    self.queue.purge()
                    last = time.monotonic()
                if not self.once():
                    time.sleep(0.25)
            except Exception:  # noqa: BLE001 - do not log task data
                logging.getLogger(__name__).error(
                    "worker cycle interrupted, lease recovery enabled"
                )
                time.sleep(1)


def main():
    store = Store(os.environ["DATABASE_URL"])
    if store.engine.dialect.name != "postgresql":
        raise RuntimeError("worker requires PostgreSQL")
    models, registry = asyncio.run(resources())
    queue = Queue(store, Vault(), float(os.getenv("LEASE_SECONDS", "15")))
    count = int(os.getenv("WORKER_CONCURRENCY", "1"))
    if not 1 <= count <= 16:
        raise ValueError("invalid_concurrency")
    delay = (
        float(os.getenv("OFFLINE_STEP_DELAY", "0"))
        if list(models) == ["offline"]
        else 0
    )
    if not 0 <= delay <= 30:
        raise ValueError("invalid_delay")
    with ThreadPoolExecutor(count) as pool:
        jobs = [
            pool.submit(Worker(queue, models, registry, delay=delay).loop)
            for _ in range(count)
        ]
        for job in jobs:
            job.result()


if __name__ == "__main__":
    main()
