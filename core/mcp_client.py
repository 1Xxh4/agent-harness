"""Discover approved tools on the bundled stdio server, never model-supplied commands."""

import asyncio
import os
import sys
from contextlib import asynccontextmanager
from functools import partial

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import Field

from core.tools import Inputs, Pair, Tool, ToolError


@asynccontextmanager
async def session(server="math"):
    modules = {"math": "core.mcp_server", "catalog": "core.catalog_server"}
    if server not in modules:
        raise ToolError("untrusted_server")
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", modules[server]],
        env={
            "HOME": "/tmp",
            "USER": "worker",
            "LOGNAME": "worker",
            "SHELL": "",
            "PATH": "/usr/bin:/bin",
        },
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
    if (name, type(pair)) not in (("add", Pair), ("lookup", Code)):
        raise ToolError("tool_denied")
    alias = "mcp_add" if name == "add" else "catalog_lookup"
    if disabled(alias):
        raise ToolError("tool_denied")
    async with session("math" if name == "add" else "catalog") as client:
        reply = await client.call_tool(name, pair.model_dump())
    if reply.isError or not isinstance(reply.structuredContent, dict):
        raise ToolError("mcp_failed")
    value = reply.structuredContent.get("result")
    if (
        set(reply.structuredContent) != {"result"}
        or len(reply.model_dump_json().encode()) > 4096
    ):
        raise ToolError("mcp_invalid_result")
    if name == "lookup":
        if value not in ("paper", "pencil", "unknown"):
            raise ToolError("mcp_invalid_result")
        return value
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
                "Add integers via trusted MCP",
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


class Code(Inputs):
    code: str = Field(pattern="^[A-Z][0-9]$")


def disabled(alias):
    return alias in os.getenv("MCP_DISABLED", "").split(",")


async def catalog():
    if disabled("catalog_lookup"):
        return ()
    async with session("catalog") as client:
        page = await client.list_tools()
    entries = [i for i in page.tools if i.name == "lookup"]
    if len(entries) != 1:
        raise ToolError("mcp_schema_changed")
    s = entries[0].inputSchema
    props = s.get("properties", {})
    if (
        s.get("type") != "object"
        or s.get("required") != ["code"]
        or set(props) != {"code"}
        or props["code"].get("type") != "string"
    ):
        raise ToolError("mcp_schema_changed")
    return (
        Tool(
            "catalog_lookup",
            "Read public product by code e.g. A1",
            Code,
            partial(sync_call, "lookup"),
            "catalog.read",
            16,
            replay_safe=True,
        ),
    )
