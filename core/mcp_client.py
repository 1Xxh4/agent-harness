"""Discover approved tools on the bundled stdio server, never model-supplied commands."""

import asyncio
import sys
from contextlib import asynccontextmanager
from functools import partial

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from core.tools import Pair, Tool, ToolError


@asynccontextmanager
async def session():
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "core.mcp_server"], env={}
    )
    try:
        async with (
            asyncio.timeout(15),
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            yield client
    except TimeoutError:
        raise ToolError("mcp_timeout") from None
    except Exception:  # noqa: BLE001 - redact transport and exception groups
        raise ToolError("mcp_disconnected") from None


async def call(name, pair):
    async with session() as client:
        reply = await client.call_tool(name, pair.model_dump())
    if reply.isError or not isinstance(reply.structuredContent, dict):
        raise ToolError("mcp_failed")
    value = reply.structuredContent.get("result")
    if type(value) is not int:
        raise ToolError("mcp_invalid_result")
    return value


def sync_call(name, pair):
    return asyncio.run(call(name, pair))


def convert(items):
    result = []
    for item in items:
        if item.name != "add":
            continue
        if result:
            raise ToolError("duplicate_tool")
        schema = item.inputSchema
        props = schema.get("properties", {})
        if (
            schema.get("type") != "object"
            or set(props) != {"a", "b"}
            or set(schema.get("required", [])) != set(props)
            or any(v.get("type") != "integer" for v in props.values())
        ):
            raise ToolError("mcp_schema_changed")
        result.append(
            Tool(
                "mcp_" + item.name,
                (item.description or item.name)[:160] + " via MCP",
                Pair,
                partial(sync_call, item.name),
                "mcp.add",
                16,
                replay_safe=True,
            )
        )
    if not result:
        raise ToolError("missing_tool")
    return tuple(result)


async def discover():
    async with session() as client:
        page = await client.list_tools()
    return convert(page.tools)


def legacy_add(pair):
    tool = asyncio.run(discover())[0]
    return tool.run(pair)


MCP_ADD = Tool("add", "Add two integers via local MCP", Pair, legacy_add, timeout=32)
