# 从 19 + 23 看懂 Agent

先在根目录运行 `uv run python main.py --offline --prompt '19 + 23'`。模型先说“请调用 add”，程序检查参数、执行并反馈 42，模型第二轮才给答案。对照 tests/test_runtime.py 的事件顺序读下面的模块。

| 模块与入口 | 为什么需要，解决什么问题 | 数据怎么走 | 权衡 | 面试问题 | 独立练习 |
|---|---|---|---|---|---|
| 模型适配 core/model.py · ModelClient.complete | 隔离供应商协议，区分网络故障与坏回复 | messages 和 schemas 经 HTTPX 变成 Reply | 同步易调试，会占用线程 | HTTP 200 缺字段和超时分别怎么办？ | 模拟截断回复，断言不会执行工具 |
| 注册 core/tools.py · Registry.schemas | 明确哪些能力可见，避免任意函数暴露 | Tool 和 Inputs 生成 JSON Schema | 静态许可易审计，扩展需显式注册 | 为什么描述不能代替权限？ | 增加乘法并验证重名拒绝 |
| 执行 core/tools.py · Registry.execute | 阻止模型传错类型或多余字段 | Function → 严格校验 → 回调 → 有界 JSON | 统一错误隐藏细节，进程内无法约束恶意函数 | 为什么拒绝把 true 当 1？ | 测试超长多字节返回值 |
| 循环 core/runtime.py · Agent.run | 让模型根据工具结果继续，同时防止无限重试 | Reply → 调用列表 → 按 ID 反馈 → 再推理 | 顺序执行便于追踪，慢工具会阻塞后续调用 | 为什么末轮不执行工具？ | 写一个一直请求工具的模型，统计实际调用数 |
| 上下文 core/runtime.py · max_bytes | 防止历史无限增长 | 每次推理前把历史与工具定义编码并计量 | 字节预算简单，无法精确代表 token | 删除一半历史为什么可能破坏协议？ | 只按完整轮次裁剪，保留系统要求 |
| MCP core/mcp_client.py · remote_add 与 core/mcp_server.py | 让不同进程用统一协议交换能力 | 初始化 → 发现 → 调用 → 校验结构化结果 | 每次启动进程有开销，避免会话串用 | 服务返回陌生工具能直接执行吗？ | 构造缺失 add 的测试服务 |
| 容器 core/isolation.py · isolated_add | 给固定计算限制权限和资源 | JSON 从标准输入进入容器，整数从标准输出返回 | 启动成本高，仍依赖宿主和镜像可信 | 为什么客户端超时后还要清理容器？ | 阅读 test_docker，增加禁止提权探针 |
| 协作 core/team.py · collaborate | 让第二个角色检查草稿且不重复调用工具 | 请求 → 执行者 → 草稿 → 无工具复核者 | 多一轮费用，同模型可能重复犯错 | 怎样防止复核者继承权限？ | 用伪模型验证两个上下文相互独立 |
| 任务 service/api.py · submit 和 execute | 提交后无需等待推理完成 | POST → 任务 ID → 后台执行 → 查询详情 | 简单，重启丢失执行现场 | 202 是否意味着执行成功？ | 写进程退出后的状态对账设计 |
| 存储 service/store.py · Store.change | 保存状态并拒绝终态回退 | 根据 ID 读取、检查迁移、提交事务 | 行锁保证串行更新，JSON 追加会重写 | 如何防止重复消费？ | 用测试库并发申请同一任务 |
| 可观测性 core/runtime.py · emit | 追查停在哪一步且少存敏感数据 | 事件 → 回调 → UTC 时间 → 数据库 | 缺少原文时无法完整重放 | 成功任务为何可能包含失败事件？ | 用时间戳计算一次工具耗时 |
| 页面 ui.py · monitor | 让使用者看到任务和调用过程 | 表单 → API → 轮询 → 指标和事件表 | 轮询实现简单，有刷新间隔 | 怎样避免刷新重复提交？ | 给 AppTest 增加失败状态用例 |

建议按前三行阅读接口，再跟踪循环，最后从浏览器一路查到数据库。做练习时先写失败测试，修改后只运行相关文件，再跑全套。

## M1 复核练习与 M2 阅读准备

先看 tests/test_runtime.py 的 test_http_roundtrip。两次工具请求在**同一轮**返回，下一轮直接结束。它证明调用 ID 可以配对。要证明先查订单再算金额，第二次工具的输入必须依赖第一次的输出，通常至少经历查、算、答三轮。

再按 [TESTING](TESTING.md) 用空注册表运行。沿 core/tools.py 的 tool_denied、core/runtime.py 的 answer、service/api.py 的 succeeded 逐步跟踪。工具失败可以作为数据交给模型修正，这是保留恢复机会的设计选择。面试时可以追问“怎么证明模型真的做完了事？”独立练习是写出一个模型猜对最终金额但没有调用工具的反例，并说明检查器需要哪些证据。

最后比较 service/store.py 的 Task 字段与 Agent.run 的局部变量。数据库能查到上次状态，但没有下一轮需要的输入、消息和调用游标。试画出工具成功后进程退出的时间线，分别标注哪些动作可以重试、哪些必须人工确认。对应的 M2 校验器与 M3 检查点均为计划内容。


## M2 从销售分析读懂真实 Agent

先对照 [真实记录](evidence/m2-live.json)。销售任务第三轮才得到总结。售后任务的第一轮同时请求两个工具。下面按代码入口拆解。每个模块都给出练习，建议先写失败测试。

### 1. 模型适配器

```mermaid
flowchart LR
    A["统一消息与工具"] --> B["wire.request_body"]
    B --> C["Chat Completions 或 Messages"]
    C --> D["parse 或 stream_reply"]
    D --> E["Reply 文本、调用和用量"]
```

`core/model.py` 的 ModelClient.infer 与 `core/wire.py` 隔离协议差异。Messages 需要独立 system 和 tool_result 内容块，Chat Completions 使用 role=tool。适配器把差异收在一处，代价是每种协议都需独立契约测试。用量字段不回传给下一轮。面试题：供应商缺 usage 为什么不能填零？练习：给部分用量和缓存命中写测试。

### 2. Function Calling 与权限

```mermaid
flowchart LR
    S["Registry.schemas"] --> M["模型选择名称和参数"]
    M --> V["名称、权限、严格类型"]
    V --> T["工具执行"]
    T --> J["result 或 error"]
    J --> R["同一 call_id 回填"]
    R --> M
```

`core/tools.py` 的 Registry 在列出和执行工具时都检查权限。工具定义说明可用能力，实际授权取决于服务端。执行线程允许主循环按期限返回，无法强杀正在运行的函数。面试题：为什么已有 JSON Schema 仍要再次校验？练习：模拟两个相同参数、不同 ID 的请求，检查只执行一次并分别回填。

### 3. 多轮决策与终止

```mermaid
flowchart TD
    A["检查预算"] --> B["请求模型"]
    B --> C{"有工具请求？"}
    C -->|有| D["检查调用数、重复与剩余时间"]
    D --> E["执行并追加消息"]
    E --> A
    C -->|无| F{"有未修正错误？"}
    F -->|有| G["失败"]
    F -->|无| H["返回回答"]
```

`core/runtime.py` 的 Agent.run 保存本次任务的局部历史。工具结果让下一轮看到新证据。跨轮同参调用被阻止，可能影响合理的重复查询。末轮拒绝新调用，避免没有机会消化结果。面试题：为什么有最终文本也可能失败？练习：写一个先错参后修正的脚本模型，再比较重复错参和无条件回答两种结果。

### 4. 工作区与确定性计算

```mermaid
flowchart LR
    A["授权根目录"] --> B["逐级禁止跟随链接"]
    B --> C["普通文件与容量检查"]
    C --> D["UTF-8 解码"]
    D --> E["文本搜索或 CSV 校验"]
    E --> F["Decimal 汇总与异常清单"]
```

`core/workspace.py` 的 directory、read 和 analyze 将文件边界与金额核算放在程序里。限制为单层小文件简化授权，也限制了大数据能力。面试题：为什么仅检查路径字符串前缀不够？练习：创建指向目录外的链接并验证列表、读取和搜索均不会泄露内容。再构造先无效后有效的同 ID 记录。

### 5. MCP 与注册表

```mermaid
flowchart LR
    S["已批准的本地服务"] --> L["list_tools"]
    L --> V["convert 核对 add 契约"]
    V --> R["注册 mcp_add"]
    R --> M["模型选择"]
    M --> C["call_tool"]
    C --> O["校验整数结果"]
```

`core/mcp_client.py` 的 discover 和 convert 负责发现，call 负责执行。`core/mcp_server.py` 使用已有 ADD。前缀避免和本机 add 冲突。短会话降低状态串用概率，但每次调用都启动进程。面试题：如何应对服务偷偷变更 schema？练习：让服务返回布尔值，验证客户端拒绝把它当整数。

### 6. 流式输出与前端

```mermaid
flowchart TD
    A["HTTPX 字节块"] --> B["SSE 分帧"]
    B --> C["临时文本"]
    B --> D["聚合完整工具参数"]
    D --> E["运行事件落库"]
    C --> F["任务详情"]
    E --> F
    F --> G["Streamlit 每秒轮询"]
    E --> H["独立 SSE 订阅"]
```

`core/wire.py` 按帧解析，不能把网络分块当作完整 JSON。`service/events.py` 临时保存预览。`service/api.py` 通过回调记录持久事件，`ui.py` 的 monitor 读取并计算指标。短任务可能直接显示最终文本。轮询实现简单，精度受刷新间隔限制。面试题：为什么断流时不得执行半截参数？练习：把中文字符拆成多个字节块，删去结束标记，断言没有工具执行。

### 7. 模型目录、预算与证据

```mermaid
flowchart LR
    A["环境配置"] --> B["受控模型目录"]
    B --> C["按任务选择 ID"]
    C --> D["请求次数上限"]
    D --> E["模型事件与用量"]
    E --> F["独立核验业务结果"]
```

`service/config.py` 的 configured 与 RequestBudget 防止前端任意指定地址和无限重试。计数器仅覆盖单进程，不能用作计费系统。`tests/test_evidence.py` 通过程序返回和最终回答交叉核对已有记录。面试题：为什么复查历史轨迹不算新的真实推理？练习：复制一份样例并删除 MCP 调用事件，验证即便答案为 5 也会验收失败。
