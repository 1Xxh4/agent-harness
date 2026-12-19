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

## M3 开发验证

在 feat/m3-durable-runtime 从 12bc9cf 开始。M2 原 57 项与 Ruff 基线通过。引入 Alembic 与 AES-GCM，在隔离 PostgreSQL 15 上验证空库与 M2 历史库迁移、回退、并发领取、接管与幂等。11 项恢复与控制用例通过，包括模拟崩溃窗口和受控写操作待核对。原 M2 API 测试现在显式调用 Worker，保留原业务断言，新增的队列事件单独验证。未调用外部计费模型。

### M3 最终本地证据，待人工验收

- 原分支 main 基线 12bc9cf，本地分支 feat/m3-durable-runtime。开启 M3_TEST_URL 和 CHECK_DOCKER=1 后，88 项通过，含原 57 项和新增 31 项。Starlette TestClient 有 1 条 HTTPX 弃用警告。Ruff、格式、uv lock 和依赖兼容检查通过。CI 工作流加入 PostgreSQL 服务，尚未推送，未验证远端运行。
- Alembic 0001 在独立 M3 Compose 新卷运行。另以 pg_dump 只读复制现有 M2 的 2 条记录到临时内存 PostgreSQL 15，升级、降级、再升级逐行摘要一致，进入新队列 0 条。未对原数据库执行迁移。
- 独立进程测试中用 SIGKILL 终止保存了工具结果的 Worker，退出码 -9，新进程恢复后工具只执行一次。独立两个进程运行 8 个任务，两个领取者均有记录，8 个成功，各一次领取。
- 最终 Docker 镜像复测见 [M3 脱敏事件](evidence/m3-recovery.json)。同键提交 5 次仅返回任务 ca2f65a1-2893-49ff-892d-d6499b88f588，改请求返回 409。在 tool_saved 杀掉持有者并重启 API。另一 Worker 接管，最终结果 42，attempt_count=2，fencing_token=2，tool_calls=1。SQL 确认仅一条 worker:1:0 成功记录。Last-Event-ID=5 从 6 继续。原 Worker 已重启。
- 通过 ego lite 在 18503 提交 94201cda-0589-45ff-9e84-0081d9a17ee8，实际点击暂停、恢复和取消。页面、API 和 PostgreSQL 均为 cancelled，两次尝试、一次工具、13 条有序事件。另一次幂等验证 dae122d3-c8d4-49c3-9766-82b99e1c2c89 最终 succeeded。
- 此轮使用真实 PostgreSQL、操作系统进程、浏览器与 Docker，推理为离线或测试模型。副作用工具是受控测试替身。未验证真实计费模型中断、外部支付、跨机故障和远端 CI，不保证任意外部操作精确执行一次。

## 2026-12-18 M3 人工验收进行中

本轮报告见 [M3_ACCEPTANCE](M3_ACCEPTANCE.md)。A 通过，F 接口与 G 游标验证通过，H 隔离库迁移专项 3 项通过。浏览器控制权被用户接管，其余人工场景阻塞。发现 API 与 Worker 模型配置不一致，已分别重建并核实离线。在线调用费用未知。等待所有者确认及后续人工验收，尚未签收。

### 2026-12-18 M3 所有者已签收

项目所有者确认完成人工核验，授权发布 M3 基线。原验收记录中的 BLOCKED、失败和配置异常均保留，详见 [M3 验收报告](M3_ACCEPTANCE.md)。未新增截图或推断逐项人工结果。

Codex 独立复跑 M1 至 M3 全量测试，使用临时 PostgreSQL 15 和 Docker。88 项通过，0 失败，0 跳过，1 条弃用警告。包括迁移、双 Worker 争抢与进程强制终止恢复。Ruff、格式、uv 锁文件和依赖兼容检查通过。未发起真实计费模型调用。M4 尚未开始。

### 2026-12-18 M4 本地复测，等待所有者签收

从 v0.2.0 创建 feat/m4-context-security，原 88 项先行通过。查阅 TypeSafe Swagger、OpenAPI 与 Quick start 后实现适配器。未找到项目或终端的 Jev 凭证，未请求付费服务。完成候选路由、上下文预算、权限审批、独立 MCP 目录和固定 Docker 作业验证。修正测试替身对 sandbox 命令的候选选择与离线提示。独立 Compose 数据卷迁移成功，两名 Worker 实际领取。旧 M3 数据库未迁移。

最终 125 passed，0 跳过，1 条弃用警告。Ruff、73 文件格式、uv lock 与依赖兼容检查通过。页面摘录及已知限制见 [M4 验收](M4_ACCEPTANCE.md)。未提交、推送或开展 M5。

### 2026-12-19 M4 独立复验

基于未提交的 M4 工作区重新构建独立镜像并启动专用 PostgreSQL、API、UI 和两个 Worker。本轮 125 passed、0 failed、0 skipped、1 warning。Ego Lite 动作、审批恢复、回归及 API 与数据库对照已记录。真实 Jev 请求等待预算确认，当前 M4 工作区远程 CI 待验证。详见 [M4 独立复验](M4_ACCEPTANCE.md)。

### 2026-12-19 M4 开发阶段结束

所有者确认真实 Jev 调用和返回正常，同意结束 M4 开发阶段，无需重复人工签收。Codex 上次独立复验的真实 Jev 调用为 0 次，本轮没有增加真实模型调用。提交前在确认归属的独立测试环境另行复跑，125 项通过，0 失败，0 跳过，1 条弃用警告，用时 29.26 秒。详情见 [M4 验收报告](M4_ACCEPTANCE.md)。后续 M5 基线使用远端 feat/m4-context-security 实际提交 SHA，M4 本次交付范围为开发分支。
