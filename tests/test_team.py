from core.model import Reply
from core.runtime import Agent, Offline
from core.team import collaborate
from core.tools import ADD, Registry


def test_team():
    class Reviewer:
        def complete(self, messages, tools):
            assert not tools and "42" in messages[-1]["content"]
            return Reply(role="assistant", content="checked")

    events = []
    assert (
        collaborate(
            Agent(Offline(), Registry(ADD)),
            Agent(Reviewer(), Registry()),
            "19+23",
            events.append,
        )
        == "checked"
    )
    assert events[0]["agent"] == "worker" and events[-1]["agent"] == "reviewer"
