from mcp.server.fastmcp import FastMCP

from core.tools import ADD, Pair

server = FastMCP("harness")


@server.tool()
def add(a: int, b: int) -> int:
    """Add two integers."""
    return ADD.run(Pair(a=a, b=b))


if __name__ == "__main__":
    server.run(transport="stdio")
