# Agent Harness

用 Python 自研的有界工具调用循环。可以在命令行试跑，在 Streamlit 提交任务，通过 FastAPI 查询状态和事件。当前适合单用户本地开发和集成验证，尚未提供身份认证、租户隔离或可靠任务恢复。请勿直接暴露到公网。

## 一分钟跑通

安装 uv 和 Python 3.14，在仓库根目录运行以下命令。

```sh
uv sync --locked
uv run python main.py --offline --prompt '19 + 23'
uv run python main.py --offline --mcp --prompt '19 + 23'
uv run python -m pytest -q
```

离线模型只识别两个最多 12 位的整数相加。预期看到 42。第二条计算命令经过独立 MCP stdio 服务。要试固定任务容器隔离，先执行 `docker pull python:3.14-slim`，再将 `--mcp` 换成 `--isolated`。这两个切换参数用于 CLI。API 另可注册 mcp_add。

## 本地页面

两个终端分别运行下面两行。默认数据库为当前目录的 harness.db。打开 [控制台](http://127.0.0.1:8501) 或 [API 文档](http://127.0.0.1:8000/docs)。

```sh
uv run uvicorn service.api:app --host 127.0.0.1
uv run streamlit run ui.py --server.address=127.0.0.1
```

## PostgreSQL 与 Docker Compose

首次运行生成独立的本机配置。已有配置时保留原文件，数据库卷会继续使用初始化时的密码。不要提交或公开这个文件。

```sh
test -f .env.compose || (umask 077 && printf 'POSTGRES_PASSWORD=%s\nAPI_PORT=18080\nUI_PORT=18501\nMODEL=\n' "$(openssl rand -hex 24)" > .env.compose)
docker compose --env-file .env.compose -p harness-local up -d --build --wait
```

访问 [Docker 控制台](http://127.0.0.1:18501) 和 [接口文档](http://127.0.0.1:18080/docs)。使用 `docker compose --env-file .env.compose -p harness-local down` 停止并保留数据卷。若自定义数据库密码，请使用 URL 安全字符。

## M2 真实模型与工作区

两个实测任务的[脱敏轨迹](docs/evidence/m2-live.json)与[复核步骤](docs/TESTING.md)可离线查看。模型通过工具决定先查什么、再算什么。工作区只放合成资料。读取结果会发给配置的模型，写入任务事件并展示给本机控制台。不要把项目根目录、个人资料或密钥目录作为工作区。

### 在本机运行两个演示

终端 A 使用已授权的环境变量。下面示例使用本机 Magpie 的 Anthropic Messages 接口，需已有 ANTHROPIC_BASE_URL 和 ANTHROPIC_AUTH_TOKEN 或 ANTHROPIC_API_KEY。模型名改成当前网关实际开放的 ID。运行任务可能计费，示例上限为每个 API 进程 8 次模型请求，含重试，重启清零。

```sh
export MODEL_PROTOCOL=anthropic
export MODEL='303/qwen4:35b-a3b'
export MODEL_STREAM=1 MODEL_REQUEST_CAP=8 ENABLE_MCP=1
export WORKSPACE_ROOT="$PWD/workspace"
uv run --locked uvicorn service.api:app --host 127.0.0.1 --port 8000
```

终端 B 运行 `uv run --locked streamlit run ui.py --server.address=127.0.0.1 --server.port=8501`。打开 [本机控制台](http://127.0.0.1:8501)，检查所选模型，保持复核关闭，分别提交下列任务。

1. **销售分析**。读取工作区内的销售数据，计算销售总额、统计销售记录数量、识别异常数据并生成分析总结。
2. **文档检索与 MCP**。请检索工作区文档中关于退货的说明，查阅原文，汇总退货规则，并通过 MCP 工具核算审核和退款到账合计需要几个工作日。请给出来源文件名。

展开工具事件检查程序输出。样例应得 10 行、5 行有效、5 行异常、有效金额 1250.00。退货审核 2 个工作日，到账另需 3 个工作日，mcp_add 应返回 5。若任务结束却没有相应工具证据，请按验收失败处理。模型可能改变调用顺序或耗尽预算。

### 配置说明

| 环境变量 | 行为 |
|---|---|
| MODEL | 为空时为离线加法。API 支持逗号分隔的模型 ID，使用同一服务和协议。只列出配置项，未自动拨测每个 ID |
| MODEL_PROTOCOL | openai 默认使用 API_KEY 与 BASE_URL，例如 HTTPS 的 /v1 前缀。anthropic 接受带或不带 /v1 的 ANTHROPIC_BASE_URL，优先 Bearer，其次 x-api-key |
| MODEL_STREAM | 设为 1 启用兼容的 SSE 流。普通文本和工具请求均受 1024 输出 token 上限约束 |
| MODEL_REQUEST_CAP | API 进程请求数上限，默认 0 表示不额外限制。每个 Agent 仍有步数和工具预算 |
| WORKSPACE_ROOT | 明确指定的绝对路径，未设置时本机 API 不注册文件工具。仅支持 POSIX，单层 UTF-8 .txt、.md、.csv |
| ENABLE_MCP | 设为 1，启动时发现并校验内置 stdio 服务的 add，注册为 mcp_add |
| DATABASE_URL | 本机默认 SQLite。部署使用 PostgreSQL 与 psycopg，例如 postgresql+psycopg 驱动 |

Compose 默认提供合成工作区和本地 MCP。要接入容器可达的 HTTPS Anthropic 服务，在专用环境中配置 MODEL、MODEL_PROTOCOL、MODEL_STREAM 和 HARNESS_ANTHROPIC_BASE_URL、HARNESS_ANTHROPIC_AUTH_TOKEN 或 HARNESS_ANTHROPIC_API_KEY。容器内回环地址指向容器本身，本机回环网关请使用上面的双终端方式。默认不把宿主机的 Anthropic 凭证转发给容器。

CLI 保留 `uv run python main.py --model '单个模型ID' --prompt '请用工具计算 19+23'`，读取 MODEL_PROTOCOL 和 MODEL_STREAM，工具仍是加法。文件工具和完整管理能力通过 API 使用。Python 不自动加载 .env，不要提交任何真实密钥。

## 工程文档

从 [学习指南](docs/CORE_LEARNING.md) 入手，查看 [架构](docs/ARCHITECTURE.md)、[开发规范](AGENTS.md)、[路线图](docs/ROADMAP.md)、[进度](docs/PROGRESS.md) 和 [验收](docs/TESTING.md)。
