from core.mcp_client import MCP_ADD
from core.runtime import Agent, Offline
from core.tools import Registry


def test_stdio():
    assert "42" in Agent(Offline(), Registry(MCP_ADD)).run("19+23")
