import asyncio
from types import SimpleNamespace

import pytest

from core import mcp_client as m
from core.tools import Function, Pair, Registry, ToolError


def test_discover():
    (tool,) = asyncio.run(m.discover())
    registry = Registry(tool, permissions=frozenset({"mcp.add"}))
    assert registry.schemas()[0]["function"]["name"] == "mcp_add"
    assert "42" in registry.execute(
        Function(name="mcp_add", arguments='{"a":20,"b":22}')
    )
    assert "invalid_arguments" in registry.execute(
        Function(name="mcp_add", arguments='{"a":true}')
    )
    assert "tool_denied" in Registry(tool).execute(
        Function(name="mcp_add", arguments="{}")
    )


def test_conflict():
    item = SimpleNamespace(
        name="add", description="", inputSchema=Pair.model_json_schema()
    )
    with pytest.raises(ToolError, match="duplicate_tool"):
        m.convert([item, item])
    item.inputSchema = {}
    with pytest.raises(ToolError, match="schema_changed"):
        m.convert([item])


def test_disconnect(monkeypatch):
    async def closed(*args, **kwargs):
        raise EOFError

    monkeypatch.setattr(m.ClientSession, "call_tool", closed)
    with pytest.raises(ToolError, match="mcp_disconnected"):
        asyncio.run(m.call("add", Pair(a=1, b=2)))
