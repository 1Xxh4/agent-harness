# 架构与决策

## M1 原始设计（历史快照）

保留 ADR 001 的同步 generate 接口和 HTTPX。新增 Model 协议支持多轮，核心只依赖协议和显式注入的工具。单次推理失败直接结束，避免隐式重试导致重复费用。

Streamlit → FastAPI → 任务服务 → 自研循环 → 模型或注册工具。服务通过事件回调连接 SQLAlchemy，循环无需知道数据库和页面。CLI 可直接使用循环。

## 运行边界

- 模型返回 Reply。含工具请求时，先追加整条 assistant 消息，再逐一追加带相同 tool_call_id 的 tool 消息。最多每轮 8 个调用，每个角色 6 轮，末轮拒绝新动作。请求前按序列化消息和工具定义计算 32000 字节预算，不拆散调用对。HTTPX 25 秒为单阶段超时，无全局墙钟期限。
- 注册表同时生成 JSON Schema 和验证输入。参数上限 8192 字符，输出上限 4096 字节。工具拒绝或出错时返回固定错误，模型可继续作答。任务成功表示拿到最终回复，需另查事件判断工具是否成功。
- 本地内置加法在当前进程执行，不能隔离任意插件。CLI 的 MCP 只启动指定本地模块，发现后仅接受 add，15 秒异步超时。独立进程不提供安全隔离。
- CLI 容器模式只经 stdin 传整数，固定镜像和程序，无宿主目录挂载，非 root、无网络、根只读、丢弃 capabilities、禁止提权、96 MiB、0.5 CPU、16 个进程。8 秒后按唯一容器名强制清理，清理最多等 5 秒。依赖可信 Docker 守护进程与本地镜像，守护进程失联可能残留容器。禁止接收任意程序或挂载 Docker socket 到 API。
- 在线复核用同一模型的两个独立上下文。执行者有加法权限，复核者无工具。草稿只在内存传递。角色间未实现独立身份和对抗性隔离。

## 任务与数据

POST /tasks 校验后提交 queued 并返回 202。FastAPI BackgroundTasks 在线程中启动 running，最终 succeeded 或 failed。GET /tasks 返回最近 20 条摘要，GET /tasks/{id} 返回详情。GET /health 检查数据库和模式，不拨测模型。

SQLAlchemy 每次变更独立提交，PostgreSQL 对目标行加锁。每次事件追加重写 JSON，适用于当前短任务。记录 UTC 时间、步骤、工具名和状态等元数据，最终答案明文保存。SQLite 供本地单进程使用。启动建表不负责升级旧表。进程退出可能留下 queued 或 running，目前没有自动重放。客户端只轮询当前活跃任务。

## 2026-12-18 目标架构草案

上文记录当前实现。下图是 M1 至 M7 的目标，括号标出主要交付阶段。保留单仓库与模块化 Python 应用，只有可靠调度需要单独的 worker 进程。图中的组件不等于独立微服务。未验收能力见[路线图](ROADMAP.md)。

### 1. 最终系统架构

```mermaid
flowchart TB
    UI["Streamlit 控制台"] --> API["FastAPI 任务、事件、审批"]
    CLI["可信本机 CLI"] --> Loop
    API --> Auth["身份与租户 M6"]
    Auth --> App["任务服务与配置快照"]
    App --> SQL["SQLAlchemy 仓储"]
    SQL --> PG[("PostgreSQL 任务、事件、检查点、策略")]
    Worker["独立 Worker M3"] -->|领取任务与续租| SQL
    Worker --> Team["角色调度 M5"]
    Team --> Loop["自研 Agent Loop"]
    Loop --> Ctx["上下文与预算 M4"]
    Loop --> Router["模型配置选择 M2"]
    Router --> HTTP["HTTPX 流式与普通请求"]
    HTTP --> Models["已配置模型"]
    Loop --> Policy["工具权限与审批 M4"]
    Policy -->|等待审批| SQL
    Policy -->|允许| Registry["注册与参数校验"]
    Registry --> Pure["可信纯函数"]
    Registry --> MCP["许可的 MCP 服务"]
    Registry --> Isolation["隔离执行端 M4"]
    Isolation --> Box["固定 Docker 作业"]
    Loop --> Events["事件与 Trace M2 至 M5"]
    Events --> SQL
    API -->|读取已授权事件| SQL
```

API 无 Docker 套接字。CLI 直连仅用于本机开发，不提供托管任务权限。托管请求只接受配置别名，模型不能指定 URL、凭证、命令、挂载或租户。审批和工具权限均由服务端执法。M6 交付前保持单用户回环访问。

### 2. Agent 执行流程

```mermaid
flowchart TD
    A["提交请求，校验身份与幂等键"] --> B["持久化输入引用与配置快照"]
    B --> C["Worker 领取租约，加载检查点"]
    C --> D{"暂停、取消或过期？"}
    D -->|暂停| P["保存安全边界，释放租约"]
    P -->|获准恢复| C
    D -->|取消或过期| T["记录终态，释放租约"]
    D -->|继续| X{"已有待处理的工具批次？"}
    X -->|是| L
    X -->|否| E{"步数与上下文预算足够？"}
    E -->|否| F["记录失败原因"]
    E -->|是| G["请求模型，发布临时文本增量"]
    G --> H{"完整回复通过校验？"}
    H -->|否| R{"允许安全重试？"}
    R -->|有剩余预算| C
    R -->|否| F
    H -->|是| I{"存在工具调用？"}
    I -->|否| J["检查任务要求、未解决错误及结果"]
    J --> T
    I -->|是| K{"仍可继续下一轮？"}
    K -->|否| F
    K -->|是| L["逐项检查调用 ID、参数与权限"]
    L --> M{"决策"}
    M -->|拒绝| N["生成结构化错误"]
    M -->|待批| O["持久化调用摘要并等待"]
    O -->|审批决定后重新校验| C
    M -->|允许| Q["检查执行记录，执行或复用结果"]
    Q -->|副作用结果未知| U["挂起并人工对账"]
    Q -->|结果确定| V["按调用 ID 回填并保存进度"]
    N --> V
    V --> W{"还有待处理调用？"}
    W -->|是| L
    W -->|否| D
    F --> T
```

恢复点必须含阶段和未处理调用游标。图中 C 回到 D 后按游标恢复，若已有未完成工具批次则直接从 L 继续，不能再次请求模型。等待审批期间取消优先。重试次数与截止时间跨重启保留。M2 仍用 BackgroundTasks，流中断只报错，不自动执行或重放半截请求。

### 3. 核心模块依赖

箭头表示导入或实现接口的方向。虚线表示计划中的适配关系。运行时只接收注入的能力，SQLAlchemy、FastAPI、Streamlit 和 MCP SDK 留在外围。

```mermaid
flowchart LR
    UI["ui.py"] -->|HTTP| API["service/api.py"]
    API --> S["service/tasks.py M3"]
    W["service/worker.py M3"] --> S
    S --> DB["service/store.py"]
    DB --> ORM["SQLAlchemy"]
    S --> Team["core/team.py"]
    Team --> Run["core/runtime.py"]
    Main["main.py"] --> Run
    Run --> Model["core/model.py Model 与 Reply"]
    Run --> Tools["core/tools.py Registry"]
    Tools --> Model
    Run -.-> Events["core/events.py 事件契约"]
    Run -.-> Context["core/context.py 预算策略"]
    Tools -.-> Policy["core/policy.py 权限接口"]
    HTTP["HTTPX ModelClient"] -.-> Model
    Client["core/mcp_client.py"] --> Tools
    Server["core/mcp_server.py"] --> Tools
    Docker["core/isolation.py"] --> Tools
    StoreEvents["service/events.py"] -.-> Events
```

### 增量演进与兼容约束

| 阶段 | 保留 | 新边界及故障处理 |
|---|---|---|
| M2 | `generate`、`complete`、`Agent.run`、离线加法、旧任务查询 | 先聚合模型片段为 Reply 再执行。文本增量有界、短期、按任务隔离，结构化事件与最终状态可查询。 |
| M3 | PostgreSQL 与 SQLAlchemy | 先迁移再切换 worker。新表承载执行尝试、检查点、工具执行记录和顺序事件。旧记录保留只读历史，无输入不推断恢复。 |
| M4 | 注册表与现有容器探针 | 先验证参数，再用规范化参数、任务、主体、策略版本绑定审批。拒绝优先，任何变化需重新审批。 |
| M5 | 顺序复核 | 受限并行，共享总预算，分支各自持有上下文。父子 span 通过任务、尝试和调用 ID 关联。 |
| M6 | Streamlit 与 FastAPI | 从受信会话取得租户并约束所有读写和事件订阅。租户不明的历史记录先隔离。 |
| M7 | Compose 与 GitHub Actions | 锁定构建输入，验证全新部署、升级与备份恢复。部署证据与性能结果按版本归档。 |

设计选择均待相应阶段确认。先用 PostgreSQL 处理任务领取和租约，避免额外队列。若实测争锁或延迟超出事先约定的目标，再评估独立消息系统。

## M2 现行架构与运行边界

本节优先于前文 M1 快照和远期草案。保留同步 Agent.run 与 HTTPX。FastAPI 在同进程后台执行，未增加任务队列、恢复机制或数据库迁移。

```mermaid
sequenceDiagram
    participant UI as Streamlit
    participant API as FastAPI
    participant DB as SQLAlchemy
    participant Agent as Agent.run
    participant Model as HTTPX
    participant Tools as Registry
    UI->>API: POST /tasks + model_alias
    API->>DB: queued
    API-->>UI: 202 和任务 ID
    API->>Agent: 后台启动，注入目录和事件回调
    loop 步数和时间仍有余量
        Agent->>Model: messages + 准许的 schemas
        Model-->>API: 文本增量进入内存预览
        Model-->>Agent: 完整 Reply 与可选用量
        Agent->>DB: 经回调记录模型事件
        alt 工具请求
            Agent->>Tools: 按权限、名称和参数执行
            Tools-->>Agent: 结果或错误，按 ID 回填
            Agent->>DB: 经回调写入工具详情
        else 最终回复或终止
            Agent-->>API: 文本或受控错误码
            API->>DB: 状态与结果
        end
    end
    UI->>API: GET 任务详情，活跃时每秒刷新
    API-->>UI: 事件、用量、预览或最终回复
```

### 协议与预算

- `service/config.py` 根据 MODEL 配置同一协议的模型集合。客户端只提交集合中已有的 ID，不能指定请求地址、密钥或运行命令。`Model` 提供 complete，`IncrementalModel` 增加 infer。`core/wire.py` 转换消息、按索引聚合流、转换用量。`Reply` 的统计字段不进入下一轮请求。
- 单角色默认 6 轮，12 次工具请求，每轮最多 8 个，32000 字节上下文，180 秒截止，API 模型请求预算 90 秒，单次输出最多 1024 token，响应体限制 512 KiB。每次推理和工具等待受剩余期限限制。复核者为另一个角色，另有预算。请求计数上限可跨模型共享，只在单个 API 进程内有效。
- 默认对建立连接失败或短暂 429 至多重试一次，尊重短 Retry-After，较长等待直接报错。已开始的流、读超时、鉴权失败不自动重发。超时会停止等待和后续调用，无法撤销已发送请求或保证停止计费。
- 同一批同参调用复用结果并分别配对 ID，跨轮完全重复中止。参数类错误允许修正，未消除的工具错误禁止直接成功。工具拒绝或超时立即结束。`final_answer` 只表示循环得到答案，业务正确性另检。

### 工具与数据

能力由服务端注入。compute 包括 add 和 text_stats。workspace.read 仅在授权目录配置后启用 list_files、read_text、search_text 和 analyze_csv。mcp.add 只允许固定本地服务发现的 add，映射为 mcp_add。无任意 Shell、任意 HTTP 或任意 MCP 启动参数。

目录通过逐级 dir_fd 和 O_NOFOLLOW 打开，文件检查普通类型和单硬链接，禁止隐藏、绝对、含路径分隔符或上跳的名字。仅单层目录，最多检查 128 项，每文件不超过 64 KiB，文本读取最多 1000 字符，搜索最多 8 条。金额按 Decimal 求和，ID 存在时保留第一条有效记录，排除缺失、格式异常、非正数及重复有效 ID。异常只返回前 15 条，工具序列化上限 4096 字节。工具线程超时后可能继续运行，仅接入可信有界函数，不提供任意代码沙箱。

### 事件与隐私

GET /tasks/{key}/events 使用 SSE 顺序号和 Last-Event-ID 续读，结束时返回 end，客户端收到后应关闭连接。数据库保存结构化事件和工具返回内容，当前单用户模式下所有可访问 API 的人均能查到。禁止使用含个人信息或密钥的工作区。模型临时文本只放在进程内，每任务保留最后 16000 字符，最多 64 个任务，新一轮和任务结束时清理。UI 轮询详情，独立 SSE 提供结构化事件，不重放临时文本。
