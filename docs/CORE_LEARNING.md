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

## M3 从一条中断的加法任务学恢复

先查看[真实容器事件](evidence/m3-recovery.json)。任务被领取两次，工具只完成一次。以下每一步都能在本地测试中独立复现。

### 1. Worker 和任务队列

```mermaid
flowchart LR
    A["POST 提交"] --> B["数据库 queued"]
    B --> C["空闲 Worker 领取"]
    C --> D["执行 Agent"]
    D --> E["事务保存结果"]
```

入口为 `service/api.py` 的 submit、`service/tasks.py` 的 Queue.submit 与 `service/worker.py` 的 Worker.loop。先把任务写进数据库，API 即使退出，另一个进程也能找到任务。每个槽一次只执行一条。轮询简单，空闲也有查询成本。面试题：为什么 HTTP 202 不能代表执行成功？练习：关闭测试 Worker 只保留 API，提交 3 个任务，再启动两个槽观察分配。

### 2. PostgreSQL 并发行锁

```mermaid
flowchart LR
    A["筛选到期工作"] --> B["锁一条并跳过已锁行"]
    B --> C["写领取人和代次"]
    C --> D["提交释放行锁"]
    D --> E["发模型请求"]
```

看 Queue.claim 的 `with_for_update(skip_locked=True)`。两个进程同时读时，后到者跳过别人锁住的行。模型请求在事务结束后才开始。提高吞吐的代价是无法严格保证先进先出。面试题：用普通 SELECT 再 UPDATE 会怎样？练习：在独立测试库锁住最早一条，让第二个 Worker 领取下一条。

### 3. 租约与心跳

```mermaid
flowchart TD
    A["领取并写入到期时间"] --> B{"仍在续约？"}
    B -->|是| C["按数据库时间延长"]
    C --> B
    B -->|否| D["到期后允许接管"]
```

看 `service/worker.py` 的 renew 和 Queue.heartbeat。租约是有时限的执行权，心跳用短事务延长时限。短租约恢复快，短暂网络故障也更容易触发接管。面试题：为什么不用每台机器的本地时间？练习：把测试租期缩短到一次模型等待时间以内，比较有心跳和无心跳的结果。

### 4. Fencing Token

```mermaid
flowchart LR
    A["甲持有代次 1"] --> B["租期失效"]
    B --> C["乙领取代次 2"]
    C --> D{"甲迟到的写入仍为 1？"}
    D -->|是| E["拒绝写入"]
```

看 Queue.owned 和 `tests/test_queue.py`。每次领取递增代次。写入必须匹配任务、领取者、当前代次和有效期。即使同一进程名被复用，旧票也不能覆盖新结果。代价是每次写回要检查数据库。这只能约束受检查的写入。面试题：它能撤销已经发出的支付请求吗？练习：人为过期后让同名 Worker 重新领取，使用旧票尝试写入。

### 5. 状态机

```mermaid
flowchart LR
    A["运行中"] --> B["请求暂停"]
    B --> C["保存当前结果"]
    C --> D["已暂停"]
    D --> E["恢复排队"]
    A --> F["请求取消"]
    F --> G["安全点取消"]
```

看 Queue.control、stop_requested 和 Journal.finish。点击暂停首先登记意图，任务到了安全点才真正暂停。这样会有等待时间，但能保存已返回的结果。面试题：取消与完成同时到达如何确定唯一终态？练习：用两个线程争抢同一行，统计终态事件条数，并读[完整转换表](ARCHITECTURE.md)。

### 6. Checkpoint

```mermaid
flowchart LR
    A["保存完整模型回复"] --> B["写待处理工具批次"]
    B --> C["记录执行意图"]
    C --> D["工具返回"]
    D --> E["保存结果并推进游标"]
    E --> F["下一项或下一轮"]
```

看 `core/runtime.py` 的 Agent.run 和 `service/checkpoints.py` 的 Journal.save。持久化角色、消息、模型调用 ID、剩余工具和已确认结果。批次里第一项已完成时，恢复只取下一项。每次加密写整个最新状态便于检查，代价是数据库写入增加，不能任选旧版本恢复。面试题：只保存回合数会遗漏什么？练习：在 test_batch_resume 中加入第三个调用，在第二次返回后中断。

### 7. 幂等性

```mermaid
flowchart TD
    A["提交键摘要"] --> B{"已有记录？"}
    B -->|无| C["新建任务"]
    B -->|有| D{"请求指纹一致？"}
    D -->|是| E["返回原 ID"]
    D -->|否| F["409 冲突"]
```

看 Queue.submit、`core/tools.py` 的 keyed_run 和 `tests/test_recovery.py` 的 test_target_idempotency_key。提交键防止重复建任务，外部写还需目标端按任务与逻辑调用键去重。唯一约束占用索引空间，外部契约还要单独核实。面试题：模型返回的调用 ID 为什么不能独自承担跨任务幂等？练习：并发提交同键不同金额，再验证目标端写入计数。

### 8. 重试与退避

```mermaid
flowchart LR
    A["请求失败"] --> B{"可安全重试且有预算？"}
    B -->|是| C["计算退避和随机抖动"]
    C --> D["保存下次领取时间"]
    D --> E["释放执行槽"]
    B -->|否| F["失败或待核对"]
```

看 Journal.fail、`service/tasks.py` 的 schedule 和 `core/model.py`。持久调度时关闭适配器内部自动重试，防止两层重试相乘。可重试错误写入下次时间，等待期间不占槽。代价是增加恢复延迟。面试题：模型读超时为何可能已经产生费用？练习：依次返回 429、429、成功，比较请求预算、重试数与已完成轮数。

### 9. 崩溃恢复的一致性边界

```mermaid
flowchart TD
    A["接管任务"] --> B{"结果已提交？"}
    B -->|是| C["复用结果"]
    B -->|否| D{"只读或目标端能去重？"}
    D -->|是| E["有限重试"]
    D -->|否| F["unknown，停止并人工核对"]
```

看 Queue.claim、Journal._save、`tests/test_process.py` 和 test_unknown_side_effect。数据库与外部服务之间可能发生“外部已写、数据库尚未确认”的中断。保守处理会牺牲自动完成率，但可以避免盲目重复写。面试题：为什么不能承诺所有操作 exactly-once？练习：比较 test_safe_tool_crash_before_result、test_target_idempotency_key 与 test_unknown_side_effect，分别写出调用次数、实际写入次数和最终状态。

## M4 决策、上下文与安全

### System One 与 LLM

入口为 core/decision/schemas.py、jev.py。Choice 返回分类分布，Score 返回有序等级的期望，本项目使用两级，Noul 只有成立概率。主模型仍承担自然语言和最终回答。一次并行提问减少往返，也让多项判断共用同一份状态。

```mermaid
flowchart LR
  N0["状态"] --> N1["类型化问题"] --> N2["结构化结果"]
```

面试题　为何不能把 Noul 当作置信度？

独立练习　构造一个缺失 legend 的 Score 并验证拒收。

### 混合路由

入口为 core/decision/router.py、core/runtime.py。三项置信度取最小值。默认 0.8，复杂度达到 0.5 或深度推理概率超过 1 减阈值则保留全部可见工具。否则仅在任务明确、候选有效时缩小集合。缩小可省 Schema 成本，也可能遗漏工具。

```mermaid
flowchart LR
  N0["决策"] --> N1["阈值与复杂度"] --> N2["主模型候选集合"]
```

面试题　阈值升高为什么会提高回退比例？

独立练习　在有标签的独立样本上比较候选召回率与回退率。

### Token 预算

入口为 core/context.py 的 reserve、settle 和 service/worker.py。UTF-8 JSON 字节加固定开销和消息余量，计入工具定义。窗口、回合与任务余额取最小值。已知用量替换预留，缺失时保留估计。中断可能多扣预算，但可防止重启免费重试。

```mermaid
flowchart LR
  N0["估算"] --> N1["预留与检查点"] --> N2["供应商结算"]
```

面试题　为什么估算不能代替账单？

独立练习　模拟没有 usage 的请求后崩溃，验证第二次调用前的余额。

### Context Engineering

入口为 ContextManager.build、tests/test_context.py。保留系统与用户目标。对长结果先抽取总额、记录数等字段或按词匹配摘录，再优先移除相关性低的完整旧回合，最新一组保留。摘要留在 tool 角色，原始记录不变。词匹配对中文语义有限。

```mermaid
flowchart LR
  N0["原始消息"] --> N1["工具摘录与整组裁剪"] --> N2["请求视图"]
```

面试题　只截最后几条消息有什么风险？

独立练习　添加两个并行调用并检查压缩前后调用 ID。

### 权限策略

入口为 core/policy.py、Registry.policy、Journal._save。权限来自受信注册表。未授权直接拒绝，路径授权后仍要由文件系统核验。模型即使建议某个工具也不能新增授权。

```mermaid
flowchart LR
  N0["模型请求"] --> N1["权限和参数校验"] --> N2["审计与执行"]
```

面试题　为什么路径正则不能防止软链逃逸？

独立练习　写一个未授权工具并断言回调次数为零。

### 人工审批

入口为 service/approvals.py、service/tasks.py、0002_approval.py。任务行锁与 HMAC 绑定本地主体、任务、逻辑调用、规范参数和策略。批准后重新领取，消费和标记在同一事务完成。外部副作用不能借用本地事务获得相同保证。

```mermaid
flowchart LR
  N0["等待并释放租约"] --> N1["人工决定"] --> N2["重新校验与消费"]
```

面试题　批准后变更参数会怎样？

独立练习　加入取消与批准竞争，检查最终状态及 pinned_at。

### MCP 安全控制

入口为 core/mcp_client.py、core/catalog_server.py。固定模块、显式命名空间、最小环境、输入输出范围和超时。断开后下次重新连接，代价是子进程启动开销。

```mermaid
flowchart LR
  N0["信任目录"] --> N1["发现与结构校验"] --> N2["独立会话"]
```

面试题　服务宣称某工具只读是否足够？

独立练习　模拟多余输出字段和断开后恢复。

### Docker 隔离

入口为 core/isolation.py、tests/test_isolation.py、tests/test_boundaries.py。固定命令无宿主卷，非 root 与 cgroup 分别限制权限和资源。只读根外提供每次独立的临时目录。超时终止客户端后还要清理容器。

```mermaid
flowchart LR
  N0["整数输入"] --> N1["固定容器作业"] --> N2["检查结果与清理"]
```

面试题　为什么不能给 API 挂 Docker Socket？

独立练习　运行两次探针，验证前一次的标记文件不可见。
