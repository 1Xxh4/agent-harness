import os
from uuid import uuid4

import httpx
import streamlit as st

st.set_page_config(page_title="Agent Harness", layout="wide")
url = os.getenv("HARNESS_API", "http://127.0.0.1:8000").rstrip("/")


def request(path, data=None):
    try:
        headers = {}
        if "/approvals/" in path:
            headers["X-Harness-Action"] = "review"
        if path == "/tasks" and data:
            headers["Idempotency-Key"] = st.session_state.setdefault(
                "submission", str(uuid4())
            )
        r = httpx.request(
            "GET" if data is None else "POST",
            url + path,
            json=data,
            headers=headers,
            timeout=5,
            trust_env=False,
        )
        r.raise_for_status()
        return r.json()
    except httpx.HTTPError:
        st.error("请求失败，请检查 API 服务和输入长度。")
        st.stop()


health = request("/health")
mode = health["mode"]
models = health.get("models", ["offline"])
selected = st.sidebar.selectbox("模型", models)
st.sidebar.caption("可用工具 · " + ", ".join(health.get("tools", [])))
st.sidebar.title("Agent Harness")
st.sidebar.caption(
    "离线 · 确定性测试模型" if mode == "offline" else "在线 · 模型已配置"
)
if health.get("approvals"):
    st.sidebar.caption(
        "决策模式 · "
        + health["decision_mode"]
        + ("（测试替身）" if health["decision_mode"] == "fixture" else "")
    )
    st.sidebar.subheader("待审批")
    for item in request("/approvals"):
        if st.sidebar.button(
            item["summary"] + " · " + item["task_id"][:8], key=item["approval_id"]
        ):
            st.session_state.current = item["task_id"]
st.sidebar.subheader("最近任务")
if st.sidebar.button("刷新列表"):
    st.rerun()
for row in request("/tasks"):
    if st.sidebar.button(f"{row['id'][:8]}  ·  {row['status']}", key=row["id"]):
        st.session_state.current = row["id"]

st.title("任务控制台")
with st.form("submit"):
    prompt = st.text_area(
        "任务内容", value="19 + 23" if mode == "offline" else "", max_chars=4000
    )
    if mode == "offline":
        st.caption(
            "离线命令 · 19 + 23 / read 文件名 / pin reviewed / catalog A1 / sandbox 19+23（需对应工具）"
        )
    review = st.checkbox("由第二个 Agent 复核回答", disabled=mode == "offline")
    if st.form_submit_button("运行任务", type="primary"):
        if prompt.strip():
            st.session_state.current = request(
                "/tasks", {"prompt": prompt, "review": review, "model_alias": selected}
            )["id"]
            st.session_state.pop("submission", None)
            st.rerun()
        else:
            st.warning("请输入任务内容")


@st.fragment(run_every=1 if st.session_state.get("watching") else None)
def monitor():
    task = request("/tasks/" + st.session_state.current)
    status = task["status"]
    active = not task.get("legacy") and status in {
        "queued",
        "running",
        "pause_requested",
        "cancel_requested",
        "waiting_approval",
        "recovery_pending",
    }
    if active != st.session_state.get("watching", False):
        st.session_state.watching = active
        st.rerun()
    events = task["events"]
    st.caption(task["id"])
    if task.get("legacy"):
        st.info("历史任务 · 只读")
    else:
        st.caption(
            f"创建于 {task.get('created', '—')} · Worker {task.get('worker_id') or '—'} · 尝试 {task.get('attempt_count', 0)} 次"
        )
        st.caption(
            f"检查点 {task.get('checkpoint', '—')} · 重试 {task.get('retries', 0)} 次 · 原因 {task.get('retry_reason') or '—'}"
        )
        if status == "recovery_pending":
            st.info(f"暂时失败，将在 {task.get('next_attempt_at')} 后重试")
        if task.get("expired"):
            st.info("任务内容已过保留期")
        if status in ("pause_requested", "cancel_requested"):
            st.info("控制请求已登记，等待当前调用结束并保存进度。")
        if status == "reconciliation_required":
            st.warning("外部操作结果未知，已停止自动重试，请核对目标系统。")
        actions = []
        if status in ("queued", "running", "recovery_pending"):
            actions.append(("暂停", "pause"))
        if status == "paused":
            actions.append(("恢复", "resume"))
        if status in (
            "queued",
            "running",
            "paused",
            "pause_requested",
            "waiting_approval",
            "recovery_pending",
        ):
            actions.append(("取消", "cancel"))
        for col, (label, action) in zip(st.columns(2), actions, strict=False):
            if col.button(label, key=task["id"] + action):
                request("/tasks/" + task["id"] + "/" + action, {})
                st.rerun()
    a, b, c = st.columns(3)
    a.metric("状态", task["status"])
    b.metric("推理回合", task.get("turn", sum(e["kind"] == "model" for e in events)))
    c.metric("工具调用", sum(e["kind"] == "tool_start" for e in events))
    ends = [e for e in events if e["kind"] == "model_end"]
    totals = [e.get("total_tokens") for e in ends]
    known = (
        bool(totals)
        and len(ends) == sum(e["kind"] == "model" for e in events)
        and all(v is not None for v in totals)
    )
    elapsed = task.get(
        "elapsed_ms", events[-1].get("since_start_ms") if events else None
    )
    st.caption(f"模型 · {events[0].get('model_alias', '未知') if events else selected}")
    d, f, g = st.columns(3)
    d.metric("实际 Token", sum(totals) if known else "未知")
    f.metric(
        "总耗时（含等待）", f"{elapsed / 1000:.2f} s" if elapsed is not None else "未知"
    )
    g.metric(
        "结束原因", task["error"] or (events[-1].get("reason", "—") if events else "—")
    )
    for item in task.get("approvals", []):
        with st.container(border=True):
            st.subheader("操作审批 · " + item["status"])
            st.text(
                f"{item['tool_name']} · {item['summary']} · {item['resource']} · 风险 {item['risk']} · {item['policy_version']}"
            )
            st.caption(
                f"仅写入当前任务标记 · 到期 {item['expires_at']} · {item['digest'][:16]}"
            )
            if item["status"] == "pending" and status == "waiting_approval":
                for col, label, op in zip(
                    st.columns(2), ["批准", "拒绝"], ["approve", "reject"], strict=True
                ):
                    if col.button(label, key=op + item["approval_id"]):
                        request(
                            f"/tasks/{task['id']}/approvals/{item['approval_id']}/{op}",
                            {},
                        )
                        st.rerun()
    for e in events:
        if e["kind"] == "decision":
            st.text(
                f"决策 {e['mode']} · {e.get('task_type', '—')} · 候选 {e.get('candidate') or '全量'} · 置信度 {e.get('confidence', '未知')} · 路由 {e['reason']}"
            )
            if e.get("usage") and e["mode"] == "jev":
                st.caption(
                    f"Jev 用量 · 输入 {e['usage']['input_tokens']} · 输出 {e['usage']['output_tokens']}"
                )
        elif e["kind"] == "policy":
            st.text(
                f"策略 {e['decision']} · {e['name']} · 风险 {e['risk']} · {e['resource']}"
            )
        elif e["kind"] == "tool_end" and e["name"] == "sandbox_add":
            st.text("Docker 固定作业 · " + e["status"])
        elif e["kind"] == "model" and "estimated" in e:
            st.caption(
                f"第 {e['step']} 轮 · 估算输入 {e['estimated']}（工具 {e['schema_tokens']}） · 输出与推理预留 {e['reserved']} · 请求时累计 {e['charged']} / {e['task_budget']}"
            )
            if e["sources"] or e["removed"]:
                st.text(
                    f"压缩 {e['version']} · {e['before']} → {e['bytes']} 字节 · 估算 Token {e['original_estimate']} → {e['estimated']}"
                )
    if active and task.get("preview"):
        st.caption("生成中 · 临时文本")
        st.text(task["preview"])
    if task["error"]:
        st.error(task["error"])
    if task["result"]:
        st.text(task["result"])
    if events:
        st.subheader("执行时间线")
        st.dataframe(
            [
                {
                    k: v
                    for k, v in e.items()
                    if k not in {"result", "policy", "usage", "sources", "removed"}
                }
                for e in events
            ],
            hide_index=True,
        )
        for e in events:
            if e["kind"] == "tool_end":
                with st.expander(
                    f"{e.get('name')} · {e.get('status')} · {e.get('call_id', '')}"
                ):
                    st.json(e)


if "current" in st.session_state:
    monitor()
