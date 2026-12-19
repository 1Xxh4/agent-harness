# Agent Harness

用 Python 自研的多轮工具调用运行时。Streamlit 提交和控制任务，FastAPI 负责接口，独立 Worker 从 PostgreSQL 领取任务。任务可以在已保存的步骤继续执行。详细限制见[架构](docs/ARCHITECTURE.md)和[验收记录](docs/PROGRESS.md)。当前面向本地单用户，未提供登录或租户隔离，请勿暴露到公网。

## 快速试跑

安装 uv、Python 3.14 和 Docker Compose，在项目根目录执行。CLI 无需数据库，直接运行一次，不提供持久恢复。

```sh
uv sync --locked
uv run python main.py --offline --prompt '19 + 23'
uv run python main.py --offline --mcp --prompt '19 + 23'
uv run python -m pytest -q
```

离线 CLI 默认注册整数加法，控制台另有受控命令。两条命令应返回 42。固定 Docker 计算使用 `docker pull python:3.14-slim` 后把 `--mcp` 换成 `--isolated`。完整 PostgreSQL、Docker 测试配置见[测试指南](docs/TESTING.md)。

## M4 本地控制台

首次启动创建单独文件。不要覆盖已有密钥，数据库密码和 32 字节数据密钥都要安全备份。Compose 不会自动迁入其他项目的旧卷。

```sh
test -f .env.m4 || (umask 077 && printf 'POSTGRES_PASSWORD=%s\nHARNESS_DATA_KEY=%s\nAPI_PORT=18094\nUI_PORT=18514\nMODEL=\nALLOW_PIN=1\nJEV_FIXTURE=1\nJEV_ENABLED=0\nLEASE_SECONDS=5\nOFFLINE_STEP_DELAY=8\n' "$(openssl rand -hex 24)" "$(openssl rand -hex 32)" > .env.m4)
MODEL='' JEV_ENABLED=0 JEV_FIXTURE=1 docker compose --env-file .env.m4 -p harness-m4 up -d --build --scale worker=2
docker compose --env-file .env.m4 -p harness-m4 ps -a
```

打开[任务控制台](http://127.0.0.1:18514)和[接口文档](http://127.0.0.1:18094/docs)。迁移容器退出码 0 表示成功。输入 `19 + 23`，观察模型、工具、检查点和租约接管事件。演示配置在离线模式每次保存模型或工具结果后等待 8 秒，便于点击暂停、恢复和取消。正常使用设置 OFFLINE_STEP_DELAY=0 并重新创建 Worker。停止服务且保留卷用 `docker compose --env-file .env.m4 -p harness-m4 down`。

### 决策、上下文和审批

M4 以 v0.2.0 为基线。当前为本地验收版本。详见[验收](docs/M4_ACCEPTANCE.md)、[安全边界](docs/SECURITY_BOUNDARY.md)、[架构与流程图](docs/ARCHITECTURE.md)。使用独立项目和新端口，避免旧 Worker 同时消费。升级已有库前备份并排空旧任务，核对密钥后停写，执行 Alembic upgrade head。0002 添加 runtime_approvals，已有审批历史时拒绝降级。新旧配置指纹不一致将停止运行。

| 配置或输入 | 作用 |
|---|---|
| JEV_FIXTURE=1 且 MODEL 为空 | 使用有明确标识的本地 HTTP 测试替身，免凭证 |
| JEV_ENABLED=1、JEV_FIXTURE=0 | 启用真实 TypeSafe 请求，默认关闭。仅在授权后给 Worker 注入 TYPESAFE_API_KEY。JEV_MODEL 默认 jev-latest，JEV_THRESHOLD 默认 0.8，允许 0.5 至 1。缺密钥回退 |
| CONTEXT_PROFILES | JSON 示例 `{"*":{"window":32768,"turn":32768,"task":200000,"reasoning":0,"excerpt":768}}`。可将 * 换成模型别名，未填字段使用默认值。输出预留 1024，excerpt 单位为字节。CLI 离线关闭 Jev |
| read policy.md、read ../private.txt | 对比许可与拒绝。只开放管理员授权目录 |
| pin reviewed、pin archive | ALLOW_PIN=1 时请求写入本任务标记，APPROVAL_TTL 默认 120 秒且受总期限约束 |
| catalog A1 | ENABLE_MCP=1 时查询只读目录。MCP_DISABLED 接受逗号分隔的 mcp_add、catalog_lookup，改配置后统一重启 |
| sandbox 19+23 | 仅受信原生模式可给 API 和 Worker 配置 ENABLE_SANDBOX=1，实际容器由 Worker 启动。默认 Compose 不挂载 Docker Socket |

GET /approvals 查看待审列表。POST /tasks/{id}/approvals/{approval_id}/approve 或 reject 需要 X-Harness-Action 请求头值 review。仅限可信本机使用。切换真实模式前检查 API 和 Worker 生效配置，避免继承终端中的在线变量。

协议依据为 [TypeSafe Quick start](https://docs.typesafe.ai/introduction/quickstart)、[Swagger](https://api.typesafe.ai/docs) 和 [OpenAPI](https://api.typesafe.ai/openapi.json)。使用 Bearer 鉴权请求 POST /v1/systemone，发送 model、state、questions，读取 model、answers 和 usage。Score 在这里仅使用两级 rubric。没有真实模型联调结论。

### 提交和控制

```sh
curl -sS http://127.0.0.1:18094/tasks -H 'Content-Type: application/json' -H 'Idempotency-Key: demo-001' -d '{"prompt":"19 + 23","deadline_seconds":180}'
```

同键同参数返回原 ID，更改参数返回 409。换一个键才能创建新任务。用返回 ID 替换 `{id}`，GET `/tasks/{id}` 查详情，POST `/tasks/{id}/pause`、`/resume`、`/cancel` 分别请求暂停、恢复和取消。GET `/tasks/{id}/events` 使用 Last-Event-ID 续读事件。暂停仍消耗总期限，取消不会撤销已有外部操作。出现 reconciliation_required 请停止自动化并核查外部系统。

## 本地进程和真实模型

先在私有环境设置 DATABASE_URL（postgresql+psycopg 驱动）和 HARNESS_DATA_KEY（64 位十六进制）。API 与 Worker 共享数据库、密钥和配置，分别在继承相同变量的终端启动。Python 不自动读取 .env。若指向旧库，先备份并停止旧版本写入，执行迁移后旧 harness_tasks 可只读查看。SQLite 文件保留原样，独立 Worker 只支持 PostgreSQL。

```sh
uv run alembic upgrade head
uv run uvicorn service.api:app --host 127.0.0.1 --port 8000
# 第二个终端
uv run python -m service.worker
# 第三个终端
uv run streamlit run ui.py --server.address=127.0.0.1 --server.port=8501
```

| 配置 | 含义 |
|---|---|
| WORKER_CONCURRENCY、LEASE_SECONDS | 每进程 1 至 16 个任务槽，默认 1。租约默认 15 秒，每 1/3 租期续期 |
| MODEL | 留空使用离线加法。逗号分隔多个同网关模型名，按配置展示，未自动探测在线状态 |
| MODEL_PROTOCOL | openai 使用 BASE_URL 和 API_KEY。anthropic 使用 ANTHROPIC_BASE_URL 和 ANTHROPIC_AUTH_TOKEN 或 ANTHROPIC_API_KEY。只允许 HTTPS 或回环 HTTP |
| MODEL_STREAM、MODEL_REQUEST_CAP | 设为 1 开启 SSE 模型流。请求上限按 Worker 进程计数，0 为不额外限制，进程重启会重置此项。每个任务另有持久预算 |
| WORKSPACE_ROOT、ENABLE_MCP | 明确指定 POSIX 绝对路径授权单层只读工作区，设 ENABLE_MCP=1 注册受信 stdio 加法。Compose 默认使用三个合成样例 |
| RUNTIME_REVISION | 工具实现或模型兼容性改变时更新，配置版本不匹配的任务停止执行 |

Compose 的 Anthropic 变量使用 HARNESS_ANTHROPIC_BASE_URL、HARNESS_ANTHROPIC_AUTH_TOKEN 或 HARNESS_ANTHROPIC_API_KEY。容器内回环地址指向容器自身。使用宿主机 Magpie 时按本地进程方式设置 MODEL_PROTOCOL=anthropic、实际 MODEL 名、MODEL_STREAM=1、ENABLE_MCP=1 和 `WORKSPACE_ROOT="$PWD/workspace"`。真实调用可能计费，文件内容会传给模型，请只使用合成数据。

### 两个 M2 样例

- 读取工作区内的销售数据，计算销售总额、统计销售记录数量、识别异常数据并生成分析总结。应有 10 行、5 行异常、有效金额 1250.00。
- 请检索工作区文档中关于退货的说明，查阅原文，汇总退货规则，并通过 MCP 工具核算审核和退款到账合计需要几个工作日。请给出来源文件名。预期 policy.md，2 + 3 = 5 个工作日。

[M2 真实模型轨迹](docs/evidence/m2-live.json)是历史记录。M3 使用离线模型和受控测试验证调度，未再次调用付费模型。输入、检查点、工具结果与答案加密保存，终态后保留 24 小时，清理依赖 Worker 在线。最终答案和流式预览可能包含业务内容。

## 工程文档

[学习指南](docs/CORE_LEARNING.md) · [架构](docs/ARCHITECTURE.md) · [协作规则](AGENTS.md) · [路线图](docs/ROADMAP.md) · [任务清单](docs/DEVELOPMENT_PLAN.md) · [进度](docs/PROGRESS.md) · [验收](docs/TESTING.md)
