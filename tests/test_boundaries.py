import asyncio
import os
import subprocess
import uuid

import pytest

from core import mcp_client as m
from core.isolation import command
from core.tools import PIN, Function, Pair, Registry, Tool, ToolError


def test_catalog(monkeypatch):
    async def foreign():
        async with m.session("outside"):
            pass

    with pytest.raises(ToolError, match="untrusted"):
        asyncio.run(foreign())
    (tool,) = asyncio.run(m.catalog())
    reg = Registry(tool, permissions={"catalog.read"})
    fn = Function(name=tool.name, arguments='{"code":"A1"}')
    assert "paper" in reg.execute(fn)
    with monkeypatch.context() as patch:

        async def broken(*args):
            raise EOFError

        patch.setattr(m.ClientSession, "call_tool", broken)
        assert "mcp_disconnected" in reg.execute(fn)
    assert "paper" in reg.execute(fn)
    monkeypatch.setenv("MCP_DISABLED", "catalog_lookup")
    assert "tool_denied" in reg.execute(fn) and not asyncio.run(m.catalog())


def test_deny_network_and_pin():
    calls = []
    t = Tool("fetch", "", Pair, calls.append, "network")
    r = Registry(t, PIN, permissions={"network", "task.pin"})
    assert "tool_denied" in r.execute(Function(name="fetch", arguments='{"a":1,"b":1}'))
    assert "tool_denied" in r.execute(
        Function(name="pin_task", arguments='{"label":"reviewed"}')
    )
    assert calls == []


@pytest.mark.skipif(not os.getenv("CHECK_DOCKER"), reason="Docker opt in")
def test_workspace_isolated():
    for _ in range(2):
        args = command("harness-probe-" + uuid.uuid4().hex)
        assert not any(x.startswith(("-v", "--mount", "--volume")) for x in args)
        args[-1] = """import os
assert os.getcwd()=='/job'
assert not os.path.exists('/var/run/docker.sock')
assert not os.path.exists('/job/marker')
open('marker','w').write('ok')
assert not os.path.exists('/app/workspace')
"""
        subprocess.run(args, timeout=12, check=True)


def test_no_read(monkeypatch, tmp_path):
    from core import workspace

    calls = []
    reg = Registry(*workspace.workspace_tools(tmp_path), permissions={"workspace.read"})
    monkeypatch.setattr(workspace, "read", lambda *a: calls.append(a))
    assert "tool_denied" in reg.execute(
        Function(name="read_text", arguments='{"path":"../private.txt"}')
    )
    assert not calls


def test_bad_output(monkeypatch):
    from types import SimpleNamespace

    async def wrong(*args):
        return SimpleNamespace(
            isError=False,
            structuredContent={"result": "wrong"},
            model_dump_json=lambda: "x" * 5000,
        )

    monkeypatch.setattr(m.ClientSession, "call_tool", wrong)
    with pytest.raises(ToolError, match="mcp_invalid_result"):
        asyncio.run(m.call("lookup", m.Code(code="A1")))


def test_cleanup_alarm(monkeypatch):
    from core import isolation

    def error(cmd, **kw):
        if cmd[1] == "run":
            raise subprocess.TimeoutExpired(cmd, 8)
        return subprocess.CompletedProcess(cmd, 1, stderr=b"unavailable")

    monkeypatch.setattr(subprocess, "run", error)
    with pytest.raises(ToolError, match="sandbox_cleanup_failed"):
        isolation.isolated_add(Pair(a=1, b=1))


@pytest.mark.skipif(not os.getenv("CHECK_DOCKER"), reason="Docker opt in")
def test_failed_job_removed(monkeypatch):
    from core import isolation

    token = uuid.uuid4().hex
    monkeypatch.setattr(isolation, "PROGRAM", "raise SystemExit(9)")
    monkeypatch.setattr(
        isolation, "uuid", type("Id", (), {"uuid4": lambda: uuid.UUID(token)})
    )
    with pytest.raises(ToolError, match="sandbox_exit"):
        isolation.isolated_add(Pair(a=1, b=1))
    assert not subprocess.check_output(
        ["docker", "ps", "-aq", "--filter", f"name=harness-job-{token}"]
    ).strip()
