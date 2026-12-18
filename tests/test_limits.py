import json

import pytest

from core.model import Reply
from core.runtime import Agent, Limit, Offline
from core.tools import ADD, Registry


def call(name="add", args=None):
    return Reply(
        role="assistant",
        tool_calls=[
            {
                "id": "first",
                "type": "function",
                "function": {
                    "name": name,
                    "arguments": json.dumps(
                        args if args is not None else {"a": 1, "b": 2}
                    ),
                },
            }
        ],
    )


class Plan:
    def __init__(self, *replies):
        self.steps = iter(replies)

    def complete(self, messages, tools):
        return next(self.steps)


def test_limits():
    for opts, reason in [
        ({"max_turns": 1}, "step_limit"),
        ({"max_calls": 0}, "tool_limit"),
        ({"deadline_seconds": 0}, "deadline_exceeded"),
    ]:
        with pytest.raises(Limit, match=reason):
            Agent(Offline(), Registry(ADD), **opts).run("1+1")


@pytest.mark.parametrize(
    "plan,reason",
    [
        (Plan(call(), call()), "repeated_call"),
        (Plan(call("unknown")), "tool_denied"),
        (
            Plan(call(args={}), Reply(role="assistant", content="fake")),
            "unresolved_tool_error",
        ),
    ],
)
def test_reject(plan, reason):
    with pytest.raises(Limit, match=reason):
        Agent(plan, Registry(ADD)).run("go")


def test_steps():
    class Check:
        def complete(self, messages, tools):
            if len(messages) == 2:
                return call()
            assert messages[-1]["tool_call_id"] == "first"
            n = json.loads(messages[-1]["content"])["result"]
            if len(messages) == 4:
                return call(args={"a": n, "b": 3})
            return Reply(role="assistant", content=str(n))

    assert Agent(Check(), Registry(ADD)).run("go") == "6"


def test_blocked_model():
    import time

    class Slow:
        def complete(self, messages, tools):
            time.sleep(0.2)
            return Reply(role="assistant", content="late")

    with pytest.raises(Limit, match="deadline_exceeded"):
        Agent(Slow(), Registry(), deadline_seconds=0.02).run("go")
