# 测试与验收

从仓库根目录运行，默认不需要密钥。

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run python -m pytest -q
docker pull python:3.14-slim
CHECK_DOCKER=1 uv run python -m pytest -q
```

- 默认跳过两项 Docker 实测。启用时需 Linux 容器和 cgroup v2，检查 UID、回环网卡、根只读、CPU、内存、PID 限额、实际结果及超时无残留。仅在测试用 Docker 环境运行。
- 模型用 MockTransport 验证鉴权头、路径、HTTP 和协议错误、双工具配对。MCP 测试实际启动本地服务。协作用伪模型，页面 AppTest 模拟 API。测试模型不会产生服务商费用。
- 存储默认用临时 SQLite。可设置 TEST_DATABASE_URL 指向独立的空 PostgreSQL 测试库，以 postgresql+psycopg:// 开头。测试建表并留下一条记录，避免使用生产库。
- 按 README 启动 Compose，确认 /health 为 offline。在页面提交 19 + 23，应显示 succeeded、2 次模型请求、1 次工具调用和 42。刷新后从最近任务重新打开，检查事件依次为 model、tool_start、tool_end、model、answer。
- 手动核对数据库可运行下方只读命令。在线验收另需配置真实服务，验证工具选择、失败时密钥不外泄和复核费用。离线测试不证明线上模型质量。

```sh
docker compose --env-file .env.compose -p harness-local exec -T db psql -U postgres -d harness -c 'select id,status,json_array_length(events) from harness_tasks order by created desc limit 1'
```

## 本轮复核方法与阶段签收

复用已安装环境时，在仓库根目录执行下列命令。清空可选测试库变量可以避免误写常用数据库。默认 CI 不含最后两项 Docker 实测。

```sh
uv lock --check --offline
uv pip check --offline
.venv/bin/ruff check .
.venv/bin/ruff format --check .
env -u TEST_DATABASE_URL -u CHECK_DOCKER .venv/bin/python -m pytest -q -rs
env -u TEST_DATABASE_URL CHECK_DOCKER=1 uv run --locked --no-sync python -m pytest -q
docker compose --env-file .env.compose -p harness-local config -q
shasum -a 256 core/*.py service/*.py tests/*.py *.py .github/workflows/test.yml Dockerfile compose.yaml pyproject.toml uv.lock | shasum -a 256
```

临时库复测使用 postgres:15-alpine，数据目录为 tmpfs，仅绑定本机随机端口，以临时环境变量传递随机凭证。通过就绪探针后，令 TEST_DATABASE_URL 仅对 `.venv/bin/python -m pytest -q tests/test_store.py` 生效，退出关闭临时容器。禁止对现有业务库运行。此用例不证明多 worker 并发、迁移或恢复。

复现业务状态差异可运行以下只读探针。当前预期含 tool_denied 和 answer，M2 应让示例验收器独立判断任务是否满足要求。

```sh
.venv/bin/python -c 'from core.runtime import Agent,Offline; from core.tools import Registry; print(Agent(Offline(),Registry()).run("19+23",print))'
```

### 通用验收规则

1. 每项任务运行对应正反例。每阶段回归 Ruff、默认 pytest、Docker 实测和独立 PostgreSQL 集成。保存版本、环境、命令、通过/失败/跳过、警告、脱敏证据。必测场景被跳过或失败时不得通过。
2. 按[任务清单](DEVELOPMENT_PLAN.md)检查每项退出条件，按[路线图](ROADMAP.md)执行对应阶段人工验收。新版本应兼容既有用例。如需求变更需记录旧行为、理由和替代断言。
3. 同步 PROGRESS、TESTING 与 CORE_LEARNING。签收记录格式为“阶段 / 日期 / 版本或摘要 / 自动化证据 / 人工操作与实际结果 / 未解风险 / 签收人 / 通过或退回”。不得代替所有者签收。
4. M2 真机请求需要单独开启并限定费用，离线夹具、HTTP 模拟、真实供应商结果分别标注。M7 基准记录环境和原始样本，pytest 耗时不得作为平台性能数据。


## M2 验收

### 不调用真实模型的回归

从干净终端执行。默认清空 MODEL、ENABLE_MCP、WORKSPACE_ROOT 与 TEST_DATABASE_URL，避免本地配置污染。测试只用模拟供应商、脚本模型、临时 SQLite、真实本机 MCP 子进程及可选 Docker。`test_evidence.py` 离线检验历史记录，不代表重新调用模型。

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
env -u MODEL -u WORKSPACE_ROOT -u ENABLE_MCP -u TEST_DATABASE_URL -u CHECK_DOCKER uv run --locked python -m pytest -q -rs
env -u MODEL -u WORKSPACE_ROOT -u ENABLE_MCP -u TEST_DATABASE_URL CHECK_DOCKER=1 uv run --locked python -m pytest -q
```

| 入口 | 核对项 |
|---|---|
| tests/test_model.py、test_wire.py | HTTP 状态、超时、错误脱敏、限流、UTF-8 分片、交错工具调用、流截断、两种协议和用量 |
| tests/test_tools.py、test_workspace.py | 参数、权限、越界路径、符号链接、硬链接、容量、计算、工具超时 |
| tests/test_discovery.py、test_mcp.py | 真实子进程发现和调用，模拟 EOF 断连、重名及 schema 变化 |
| tests/test_limits.py、test_runtime.py | 多轮数据依赖、同轮多 ID、超时、重复、工具拒绝、未修正参数、预算耗尽 |
| tests/test_api.py、test_platform.py、test_ui.py | API 与页面、模型选择、未知用量、失败展示、合成任务和 SSE 续读 |
| tests/test_evidence.py | 历史事件顺序、调用关联、金额、异常序号、MCP 返回值及答案，不发网络请求 |

### 真实演示与人工签收单

按 [README](../README.md) 的 M2 本机方式启动，确认网关已开放模型及工具权限。此操作可能产生费用。禁止在 CI 中自动使用个人凭证。重放时记录新任务 ID、调用数、错误及网关用量，保留未知字段。历史样例仅供对照，工具顺序或用量可以不同。

- [ ] 查看 /health。模型列表中仅有配置 ID，工具包含 list_files、analyze_csv、search_text、read_text、mcp_add。health 本身不证明模型在线。
- [ ] 使用 README 原文从 Streamlit 提交销售分析。工具证据中有效金额 128.50 + 260.00 + 45.25 + 315.25 + 501.00 = 1250.00，记录 4、5、8、9、10 异常。确认最终答案和工具结果一致。
- [ ] 提交售后问题，查看检索命中与原文。普通商品签收后 7 天内可退，定制商品例外。检查 mcp_add 成功返回 5 并核对模型引用来源。
- [ ] 观察活跃状态、临时文本或事件增长。刷新后重新选择历史记录，不重复发起任务。GET /tasks/{key}/events 携带 Last-Event-ID 时仅返回其后的结构化事件。
- [ ] 核对无权限文件与超时的失败用例，没有凭证泄露。确认当前 UI、API 和数据库均仅用于单用户受控环境。
- [ ] 按 README 重建 Compose 并重做离线加法。检查容器内文件仅含三个样例，数据库结果与页面 ID 一致。
- [ ] 填写日期、签收人、版本、实际结论和保留风险。未签收不得标记 M2 完成。

## M3 验收与复现

本节覆盖旧版后台执行假设。需要 Docker、Python 3.14、uv 和独立 PostgreSQL 测试库。M3_TEST_URL 必须为测试专用 postgresql+psycopg 地址，用户需能建 schema。每个用例生成随机 test_ 前缀 schema，只清理自己创建的 schema。不要使用业务库。默认未配置时 PostgreSQL 专项明确跳过。

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
docker pull python:3.14-slim
# 先通过环境变量注入 M3_TEST_URL，勿把地址或凭证写入日志
env -u MODEL -u WORKSPACE_ROOT -u ENABLE_MCP -u TEST_DATABASE_URL CHECK_DOCKER=1 uv run --locked python -m pytest -q
uv run python -m pytest tests/test_process.py -qs
```

| 入口 | 证据 |
|---|---|
| test_migrations.py | 空库、旧表保留、空队列回退、缺密钥与篡改 |
| test_queue.py | 双线程抢一行、续期与过期写回、并发幂等、排队控制和清理 |
| test_process.py | 真实 Python 进程 SIGKILL 后重新启动、两个独立进程领取 8 条任务 |
| test_recovery.py | 多工具批次、读重试、写结果不明、目标键去重、完成未发布、复核、永久错误、有限重试、截止时间和请求预算 |
| test_controls.py | 重新创建 API、拒绝旧任务控制、取消竞争、SSE 游标、加密预览与过期结果 |
| runtime_client.py | 旧 M2 接口用例用 SQLite 显式执行一个 Worker 周期，不能证明 PostgreSQL 锁行为 |

### 人工场景

按 [README](../README.md) 启动独立 M3 环境，保留演示延时。以下步骤仅用于无其他使用者的离线演练库。没有可安全终止的环境时仅执行独立进程测试，禁止在业务库随意停止 Worker。

- [ ] **A 恢复**。提交 19+23，等 tool_saved，记下当前 Worker。对照该项目容器 ID 停止对应测试进程。观察另一 Worker 在租约到期后接管，或重启刚停止的 Worker。结果 42，尝试次数为 2，tool_end 只有一次。自动复现用 test_kill_after_tool。
- [ ] **B 并发**。两个 Worker 同时启动，提交多条离线加法，检查事件中有两个不同的领取者，每个未注入故障的任务仅一次领取和一次终态。对应 test_multiple_processes。
- [ ] **C 控制**。从页面提交任务，点击暂停，先看到 pause_requested 再到 paused。记下检查点和工具次数，点击恢复，等尝试次数增加后取消。对照 API 详情和数据库检查 cancelled。若先完成则终态保持不变，重新提交一个长任务再测。
- [ ] **D 幂等**。重复 README 的 curl，核对 ID 一致。保留键更改 prompt 期望 409。测试新键应产生不同 ID。
- [ ] 核对 SSE 重连、终态不能恢复、未确认外部写进入 reconciliation_required。所有者记录验收结论后才能进入下一阶段。

只读查询示例：

```sh
docker compose --env-file .env.m3 -p harness-m3 exec -T db psql -U postgres -d harness -c 'select task_id,status,attempt_count,fencing_token,tool_calls,event_seq from runtime_tasks order by created_at desc limit 10'
```

### 迁移和回退

备份数据库和数据密钥，停止旧写入，在副本上运行 `uv run alembic upgrade head`。比较历史行数、逐行摘要及新队列是否为空。M2 旧表保留，不会补造输入。若尚未创建 M3 任务，可在停写后演练 `uv run alembic downgrade base`。只要已有 M3 任务，降级脚本拒绝删表。此时保留 M3 数据和密钥，从备份另起副本核查，不在原库强制回退。

## M4 回归与验收

使用前述 M3_TEST_URL 指向可创建临时 schema 的专用 PostgreSQL。安装本地 python:3.14-slim 镜像并使用 cgroup v2。执行以下命令。

```sh
uv sync --locked
uv lock --check
uv pip check
uv run ruff check .
uv run ruff format --check .
env -u MODEL -u TEST_DATABASE_URL -u WORKSPACE_ROOT -u ENABLE_MCP CHECK_DOCKER=1 uv run --locked python -m pytest -q -rs
```

必须核对跳过数。未设置 M3_TEST_URL 时无法验收锁、恢复和审批。GitHub CI 默认未启用 Docker 探针。tests/conftest.py 清除外部决策配置，使用 HTTPX MockTransport。test_decision 覆盖阈值、缺密钥、超时、畸形响应、401 和候选送入模拟主模型。test_context 对比压缩前后数值并验证工具配对和注入角色。test_approval 对同一记录并发批准，要求一次 200、三次 409，执行中断后 consumed 仅一次。

按 README 启动，参照 [A 至 G](M4_ACCEPTANCE.md)。B 可在独立原生环境的授权目录创建 long.txt，首行为 sales total=42，后接 39 行 history: previous period。提交 read long.txt，在下一行追加 75 次 Keep the sales total unchanged. 和空格。比较第二轮估算和受限结果。C 输入 read ../private.txt。D 和 E 分别提交 pin reviewed 和 pin archive，先拒绝，再等待过期，最后在待审批时重启两个 Worker，核对摘要后批准。F 需要具备本机 Docker 权限的受信原生 Worker，默认 Compose 无该权限。G 在 OFFLINE_STEP_DELAY 大于零时进行。真实 Jev 验证另需凭证与付费授权。

### 2026-12-19 独立验收记录

新建隔离的 harness-m4v1218 项目，以独立配置和新卷启动服务。测试连接从该项目的实际端口解析，避免复用业务数据库。启用 M3_TEST_URL 与 CHECK_DOCKER 后全量 125 项通过。42 项真实 PostgreSQL、4 项真实 Docker、18 项运行时集成、61 项单元和本地验证。唯一警告来自 Starlette TestClient 的 HTTPX 弃用提示。[环境、截图和详细矩阵](M4_ACCEPTANCE.md)。

### 2026-12-19 M4 提交前回归

再次核对 harness-m4v1218 网络、专用卷、回环数据库端口及 Worker 只读挂载。测试用随机 Schema 和固定容器作业。uv sync --locked、uv lock --check、Ruff 和格式检查通过。本轮执行 125 passed、0 failed、0 skipped、1 warning，用时 29.26 秒。独立复测未发出真实 Jev 请求，所有者实测确认见 [M4 验收](M4_ACCEPTANCE.md)。本地回归与推送后针对提交 SHA 的远程 CI 分别核对。
