# 开发记录

2026-12-18 基线审计。main 无提交，远端名 github，已有文件未跟踪，.env 已忽略。Python 3.14、uv、HTTPX、pytest 和 Ruff 已有。CLI 已读模型名和输入，generate 抛出 NotImplementedError。pytest 未收集到测试。Docker 套接字与默认 PostgreSQL 当时不可用。

模型适配层首轮 5 项通过，使用 HTTPX MockTransport。uv 已更新依赖与锁文件。

工具注册与执行累计 11 项通过，覆盖重名、越权、严格类型、多余字段、异常与输出上限。

循环与上下文累计 14 项通过，CLI 离线 19+23 返回 42，HTTP 模拟验证双调用 ID 配对。

SQLAlchemy 存储累计 15 项通过，SQLite 验证状态迁移与持久化。

双角色交接累计 16 项，FastAPI 累计 18 项。后台执行依赖进程，无自动恢复。Starlette 测试客户端提示 HTTPX 兼容路径将弃用。

Streamlit AppTest 修正相对路径后通过。MCP stdio 子进程实测通过，CLI 可选 --mcp。

## 2026-12-18 本地集成

- OrbStack 已启动。Compose 构建成功，PostgreSQL 15、API、Streamlit 均运行。本地端口 18080 和 18501。配置文件 .env.compose 已忽略。
- ego lite 实际提交 19 + 23，页面显示 succeeded、模型 2 次、工具 1 次。数据库核对同一任务 36f3ba34-3996-4d15-98e5-d0d2914ee21c，有 5 条事件和结果 42。
- CHECK_DOCKER=1 uv run --locked python -m pytest -q 共 27 项通过。容器权限和资源探针通过，真实 30 秒等待任务触发 8 秒超时并确认容器已清除。Starlette TestClient 的 httpx 兼容路径有一条弃用警告。
- 未调用真实供应商，未测线上复核、并发负载、宕机恢复或跨租户访问。当前仅一种加法工具，MCP 与隔离是两种独立 CLI 后端。下一阶段按路线图 P2 推进。

## 2026-12-18 第二轮独立复核与规划

状态为 **M1 自动化基线已复跑，人工签收待定。M2 未获准、未开发**。本节取代上文旧 P2 顺序，详见[新路线图](ROADMAP.md)。本轮仅改文档，未提交、推送、修改业务代码或读取环境文件中的凭证值。

- main 无提交，所有项目文件未跟踪，远端名 github。未查询远端记录。Git 忽略 .env 和 .env.compose，Docker 构建上下文采用白名单。.env 文件权限为 0644，建议所有者确认后收紧至 0600。未改权限。
- 根目录 main.py 和 ui.py 为入口，core/ 含模型、循环、工具、MCP、隔离和复核，service/ 含 API 与存储，tests/ 有 9 个测试模块。已读项目代码、测试、README、AGENTS、全部原有 docs 及部署和 CI 配置。
- macOS 本机 Python 3.14.9，uv 0.11.6。锁文件离线校验解析 63 个包，当前安装环境检查 59 个包兼容。前者为锁定集合，后者为本机环境。FastAPI 0.168.3、HTTPX 0.29.0、MCP 1.30.0、psycopg 3.3.10、Pydantic 2.14.4、SQLAlchemy 2.1.10、Streamlit 1.68.0、Uvicorn 0.58.0、pytest 9.2.0、Ruff 0.17.6。
- uv.lock SHA256 为 `7a4d68c7af48f18648f6ef2ff0a3c625ab84921e58c180bf4e43272196beb55d`。本轮代码与配置摘要为 `7194c0d355d3d0dfbfbbefd892723adb89013f2ad6fbd0b44fd46aece461a817`，生成方式见 TESTING。摘要不替代版本控制。
- Ruff 检查及格式通过。默认 25 通过、2 跳过，启用 Docker 后 27 通过，均有 1 条 Starlette TestClient 的 HTTPX 弃用警告。临时 PostgreSQL 15 内存数据目录单独复跑 test_store 通过 1 项，已关闭临时容器。该用例与全套重复，不累加。API 测试仍用 SQLite。
- 本机 CLI 与 MCP CLI 均实得 42。Compose 配置校验通过，已有 API 与数据库容器健康，UI 容器运行，API /health 返回 offline，Streamlit /_stcore/health 返回 ok。此次未重新部署、提交页面任务、调用付费模型或验证远端 CI。历史浏览器记录属于上轮证据。
- 空注册表配 Offline 输入 19+23，观察到 tool_end 状态 tool_denied 后仍有 answer。结合 service/api.py 的成功分支，确认现有终态不足以证明工具成功。M2 的 2.5 将单列业务校验。
- 三张 Mermaid 流程图已用临时目录的 Mermaid 11 解析通过。未做页面渲染验收。开发计划和目标架构均未改变系统现状。

## M2 开发记录，2026-12-18

用户批准进入 M2。基线代码摘要与 M1 一致，首次 Git 提交尚未创建。原 27 项全部通过，Compose 的 API、UI 与 PostgreSQL 只读检查通过。M2 以本轮指定的销售 CSV 和文档检索替代原订单示例。
- 工具与工作区首轮 16 项通过。MCP 发现、参数、冲突和断连等 4 项通过。模型旧协议回归与新增分片测试通过。
- 初版重复调用控制误拒了同轮不同 ID 的同参调用。已改为同轮复用并逐 ID 回填，跨轮完全重复终止。修复后循环与限制测试 8 项通过。
- 已从本机 Streamlit 发起两个真实任务，见 [脱敏轨迹](evidence/m2-live.json)。机密值未写入证据，调用 ID 截短，文档查询和读取正文未保留在证据事件中。真机环境为本机 FastAPI + 临时 SQLite，非 Compose 内的 PostgreSQL。未改动原有 .env 或 .env.compose。

### M2 验证结论，等待人工签收

本机 Magpie 初始 DeepSeek 路由关闭，尝试 3 次收到 HTTP 404。查询模型列表后，使用可达的 303/qwen4:35b-a3b，经 Anthropic Messages 接口完成非流式 17+25=42（报告 50 token）和下列两次流式任务。共 11 次推理端点请求，另有 4 次模型目录查询，合计 15 次网关请求。推理 max_tokens 不超过 1024。未核算费用。两项任务均关闭复核，工具顺序由模型选择。

| 任务与 ID 前缀 | 轮数 | 工具及返回 | 报告 token | 应用侧单次耗时 |
|---|---:|---|---:|---:|
| 销售 4a1ed9cb | 3 | list_files、analyze_csv。10 条，5 有效，5 异常，1250.00 | 3643 | 7992 ms |
| 售后 88d0107d | 4 | search_text、list_files、两次 read_text、mcp_add。policy.md，2+3=5 工作日 | 5096 | 7158 ms（以轨迹为准） |

上述仅为两次独立观测，不能外推吞吐或平均性能。模型名与 token 均来自所用网关，未独立核实上游权重或账单。真实验证后增加了外层等待期限和协议校验，后续验证使用自动化测试，未再次消费模型配额。

- 默认 55 项通过、2 项 Docker 跳过。开启 Docker 共 57 项通过，含原 27 项及 30 项新增，真实调用不计入 pytest。Starlette TestClient 仍有一条弃用警告。Ruff、格式与 uv 锁校验通过。
- Compose 重新构建启动通过，UI 健康端点正常。API 容器发现 7 个工具、仅含 3 个工作区样例。离线 POST 任务 b7428b46-92ab-474d-b153-5f2501c8d5cc 返回 42，数据库同 ID 有 5 条事件，验证 SSE 从第 4 条后续读到终态。此轮没有从容器调用真实供应商。
- 运行时仍依赖当前进程，未提供恢复、多租户或自动业务正确性保证。尚未验证远端 CI、另一种真实模型或通用外部 MCP。停在 M2 人工验收。
