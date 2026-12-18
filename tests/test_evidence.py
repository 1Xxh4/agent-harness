"""Offline audit of recorded runs, never counted as live calls."""

import json
from pathlib import Path


def test_recorded_tasks():
    sales, doc = json.loads(Path("docs/evidence/m2-live.json").read_text())
    for task in (sales, doc):
        events = task["events"]
        assert task["status"] == "succeeded" and events[-1]["reason"] == "final_answer"
        assert all(e["model_alias"] != "offline" for e in events)
        started = [
            (e["call_id"], e["name"]) for e in events if e["kind"] == "tool_start"
        ]
        completed = [
            (e["call_id"], e["name"])
            for e in events
            if e["kind"] == "tool_end" and e["status"] == "ok"
        ]
        assert started == completed and len(set(started)) > 1
        for e in events:
            if e["kind"] == "model_end":
                assert e["total_tokens"] == e["input_tokens"] + e["output_tokens"]
    summary = next(
        e["result"]
        for e in sales["events"]
        if e["kind"] == "tool_end" and e["name"] == "analyze_csv"
    )
    assert summary["total"] == "1250.00" and "1250.00" in sales["result"]
    assert (summary["records"], summary["valid"], summary["anomaly_count"]) == (
        10,
        5,
        5,
    )
    assert [a["record"] for a in summary["anomalies"]] == [4, 5, 8, 9, 10]
    assert {"search_text", "read_text", "mcp_add"} <= {
        e.get("name") for e in doc["events"] if e["kind"] == "tool_end"
    }
    assert any(
        e.get("name") == "mcp_add" and e.get("result") == 5 for e in doc["events"]
    )
    assert "policy.md" in doc["result"] and "5 个工作日" in doc["result"]
