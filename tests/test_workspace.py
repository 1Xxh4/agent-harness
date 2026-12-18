import json
import time
from pathlib import Path

import pytest

from core.tools import Function, Registry, Tool
from core.workspace import TEXT_STATS, Text, workspace_tools


def run(root, name, allowed=True, **args):
    reg = Registry(
        *workspace_tools(root),
        TEXT_STATS,
        permissions=frozenset(
            {"compute", "workspace.read"} if allowed else {"compute"}
        ),
    )
    return json.loads(reg.execute(Function(name=name, arguments=json.dumps(args))))


def test_data():
    root = Path("workspace").absolute()
    assert "sales.csv" in run(root, "list_files")["result"]
    data = run(root, "analyze_csv", path="sales.csv")["result"]
    assert (data["total"], data["records"], data["valid"], data["anomaly_count"]) == (
        "1250.00",
        10,
        5,
        5,
    )
    assert "退货" in run(root, "read_text", path="policy.md")["result"]
    assert run(root, "search_text", query="退款")["result"][0]["file"] == "policy.md"
    assert run(root, "text_stats", text="甲乙")["result"]["characters"] == 2


@pytest.mark.parametrize(
    "path",
    [
        "../secret.txt",
        "/etc/passwd",
        ".env",
        "inside/../x.md",
        "link.txt",
        "hard.txt",
        "x.txt\x00",
        "a\\b.txt",
    ],
)
def test_deny(tmp_path, path):
    root = tmp_path / "safe"
    root.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("hidden")
    (root / "link.txt").symlink_to(secret)
    (root / "hard.txt").hardlink_to(secret)
    assert "error" in run(root, "read_text", path=path)
    assert not run(root, "list_files")["result"]
    assert not run(root, "search_text", query="hidden")["result"]
    assert "error" in run(root, "list_files", False)


def test_boundaries(tmp_path):
    link = tmp_path / "root"
    link.symlink_to(tmp_path)
    assert "error" in run(link, "list_files")
    (tmp_path / "big.txt").write_text("x" * 65537)
    assert run(tmp_path, "read_text", path="big.txt")["error"] == "file_limit"
    slow = Tool("slow", "test", Text, lambda p: time.sleep(0.1), timeout=0.01)
    assert "tool_timeout" in Registry(slow).execute(
        Function(name="slow", arguments='{"text":"x"}')
    )
