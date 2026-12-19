"""Independent read-only MCP fixture. No shell, file paths or network."""

from mcp.server.fastmcp import FastMCP

server = FastMCP("catalog")


@server.tool()
def lookup(code: str) -> str:
    return {"A1": "paper", "B2": "pencil"}.get(code, "unknown")


if __name__ == "__main__":
    server.run(transport="stdio")
