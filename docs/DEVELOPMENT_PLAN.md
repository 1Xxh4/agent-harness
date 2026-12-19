# 开发任务与验收清单

本文件为提案。编号表示依赖顺序，文件名包含计划新增的文件，不代表当前已存在。默认上一阶段人工验收通过才能进入下一阶段。每行独立提交证据，测试列给出拟增或复跑的具体案例，完成标准列是可观察的退出条件。所有阶段均执行[通用验收规则](TESTING.md)，负责人为实现者，签收人为项目所有者。未签收状态见[路线图](ROADMAP.md)。

## M1 基线核验

| 编号与目标 | 依赖 | 文件 | 方案 | 测试用例 | 完成标准 |
|---|---|---|---|---|---|
| 1.1 固定审计范围 | 本地仓库 | pyproject.toml、uv.lock、.gitignore、Dockerfile、compose.yaml、.github/workflows/test.yml | 对照文件树、Git、解释器和配置，记录摘要 | lock --check、pip check、config -q、环境文件忽略检查 | 版本、未跟踪状态、风险与复现命令可查 |
| 1.2 复跑核心 | 1.1 | core/*.py、main.py、tests/test_{model,runtime,tools,mcp,team,isolation}.py | 区分模拟模型、真实进程和容器 | 19+23、空注册表、末轮、双调用、超时清理 | 离线与 MCP 均为 42，拒绝结果有记录，容器无残留 |
| 1.3 核验平台 | 1.2 | service/*.py、ui.py、tests/test_{api,store,ui}.py、docs/*.md | 隔离测试库与现有服务，记录真实验收缺口 | 终态回退、失败任务、模拟表单、临时 PostgreSQL、只读健康检查 | 两套回归结果与差距可复现，所有者人工核对并签收 |

## M2 初始计划（历史）

已获准实施。后续任务说明将订单用例替换为销售分析、文档检索及 MCP 核算。实际范围、差异和人工验收分别以 ROADMAP、PROGRESS 和 TESTING 为准。下方保留原计划供追溯。

### 业务用例与边界

以合成订单核算为首个真实任务。用户输入“请查订单 DEMO-42 的明细，用核算工具汇总实付金额，给出订单号、币种及金额”。测试数据固定为两件单价 1200 分的商品和一件 850 分的商品，优惠 250 分。期望值由测试独立计算，2400 + 850 − 250 = 3000 分，即 CNY 30.00。模型事先看不到明细。只接受先查后算，核算参数须对应查到的明细，最终文字金额要匹配。答对数字但没有工具证据仍不通过。

通用循环不硬编码订单规则。使用任务配置声明可用工具和验收器，普通聊天无需强制调用。保留原离线加法命令及无新增字段的旧 API。新增工具仅访问只读合成数据和整数运算，不读宿主文件、不执行命令、不访问真实订单。M2 不开放任意 MCP 服务，外部受控接入放在 4.4。

| 编号与目标 | 依赖 | 文件 | 方案 | 测试用例 | 完成标准 |
|---|---|---|---|---|---|
| 2.1 选模型并保护配置 | 1.3、Model 协议 | core/model.py、service/config.py、service/api.py、tests/test_config.py | 服务端声明模型别名、协议能力和环境变量名，默认沿用 MODEL。请求仅传已知别名，移除响应及日志中的私密值 | 两个别名用不同 MockTransport，拒绝未知别名、用户 URL、缺密钥、非回环明文 HTTP | 并发请求不串配置，旧调用与离线模式不变，错误不含凭证 |
| 2.2 验证真实非流式接入 | 2.1、ModelClient | core/model.py、tests/test_model.py、tests/live/test_provider.py | 显式开关与受控模型，先跑普通文本再跑已有 add，固定请求次数、输出预算和截止时间，禁自动重试 | 真实纯文本、工具回填，模拟 401、429、超时、错误 JSON、截断与超大响应 | 至少一个获准模型实际完成调用和回填，仅保存脱敏证据。无凭证时标待验证 |
| 2.3 流式模型协议 | 2.1、Reply | core/model.py、core/stream.py、tests/test_stream.py | HTTPX 流式读取，按 SSE 帧和调用索引拼接，完整校验后产出 Reply。保留 complete 非流式路径 | UTF-8 拆分、空心跳、跨帧 JSON、双调用交错、重复 ID、超限、断流 | 正常聚合与非流式语义一致，终止标识缺失或非法帧时工具调用次数为零 |
| 2.4 业务工具 | 2.1、Registry | core/tools.py、examples/orders.py、tests/test_orders.py、Dockerfile、.dockerignore | 新增 lookup_order 和 calculate_total，严格字段、行数及整数范围，固定币种与金额格式，注册仅限示例配置 | 正常订单、未知订单、负数量、布尔值、超额优惠、超长明细、越权工具、镜像导入 | 结果为 3000 分，坏输入不执行回调，镜像含示例且不含私密配置 |
| 2.5 多步闭环与结果校验 | 2.3、2.4、Agent.run | core/runtime.py、core/events.py、examples/orders.py、tests/test_runtime.py、tests/test_events.py | 注入事件回调与业务校验器。匹配 call_id 和步骤，记录工具错误，保留通用循环上限 | 脚本模型三轮查、算、答。另测猜对金额、参数被改、工具拒绝后声称成功、无穷循环 | 正常脚本恰有三轮两次成功调用，错误未解决不算业务成功，末轮无副作用 |
| 2.6 传输事件 | 2.5、Store | service/api.py、service/events.py、service/store.py、tests/test_api.py、tests/test_sse.py | 新增按任务订阅的 SSE，顺序号、心跳、短期缓冲和状态快照，旧详情接口保留 | 启动后才订阅、断线续接、过期游标、慢客户端、任务不存在、两个任务并发 | 浏览器接收首个增量早于终态，顺序号不倒退，不串任务，断线不启动新推理 |
| 2.7 Streamlit 运行页 | 2.6 | ui.py、tests/test_ui.py、tests/test_ui_stream.py | 选择许可别名与示例，提交一次，按任务保存游标，标注临时输出、工具状态和最终结果。断开可查详情 | AppTest 模拟分片、刷新、失败、断流、切换任务。人工核对浏览器 | 刷新不重复 POST，不把临时内容当最终答案，工具失败可见，旧任务仍可读 |
| 2.8 真机验收与回归 | 2.2、2.7 | tests/live/test_orders.py、tests/test_runtime.py、README.md、docs/TESTING.md、docs/PROGRESS.md、docs/CORE_LEARNING.md | 使用本机 Compose 和真实模型执行合成订单，记录版本、顺序、用量来源和脱敏证据 | 真实查算答、模拟未知订单与断流、原 27 项、临时 PostgreSQL、UI 人工复核 | 自动化全绿且真实任务满足业务断言，人工签收，失败和跳过逐项说明 |

### M2 接口与实现约束

1. **兼容性**。POST /tasks 仍返回 202 与任务 ID，建议增设可选 `model_alias`、`profile` 和 `stream`。未指定走旧路径，`profile=orders_demo` 使用受控工具。复核与该示例先互斥，冲突返回 422。GET /tasks/{id} 继续支持历史记录，新增可选业务校验结论。配置仅发布别名和能力。
2. **两层流**。供应商流由适配器解析，UI 只读平台事件。建议 GET /tasks/{id}/events，事件包含 `task_id`、`seq`、`step`、`kind`、`at` 和可选 `call_id`、`status`。类型覆盖开始、文本增量、工具开始与结束、完成和失败。临时文本只用于当前会话展示，禁止推送模型内部推理、原始工具参数、请求头或完整供应商错误。结构化事件复用现有存储，避免按 token 重写 JSON。
3. **有界与恢复**。M2 限单 API 进程。按任务限制帧字节、累计字节、队列长度、保留时间和总任务期限。客户端以 Last-Event-ID 续读，过期则返回重同步信号并查详情。异常终止丢弃未完成调用。慢订阅者不得阻塞工具执行，终态以数据库为准。M3 改用持久顺序事件与 worker。
4. **成功语义**。任务执行状态与业务验收分别记录。示例验收器检查调用先后、输入对应关系和金额，失败给出可诊断原因。通用任务没有验收器时显示“未判定”，不根据自然语言猜测业务是否成功。
5. **模型与成本**。建议先取一个已授权、支持工具和流式的兼容模型。第二个模型别名先用替身验证配置隔离，只有两个真实模型分别验证后才能宣称多模型实测。真机测试默认关闭，不进普通 PR。配置必须给出允许的模型、请求上限、时间上限和费用边界，无法确认成本时停止付费测试。不要求把密钥发到对话中。
6. **合并和回退**。2.1 后可分开验证 2.2、2.3、2.4。先验证合成协议，再组合为 2.5—2.8。服务端通过配置关闭示例与流式能力，恢复旧非流式接口。避免在 M2 引入不可逆数据库结构变化。出现泄密、重复调用或错误成功立即停止验收并保留脱敏失败样例。

### M2 人工签收单

- [ ] 复核 M1 证据和 M2 用例，批准开发范围。另行确认真实模型别名和费用上限后才运行付费测试。
- [ ] 从页面发起一次合成订单任务，看到增量、两个工具及最终 30.00 元，在 API 详情对上同一任务 ID。
- [ ] 用故障夹具演示流中断、工具拒绝和错误金额，确认没有半截调用、错误成功或重复扣费请求。
- [ ] 查看脱敏的真实模型记录与回归结果，签收人记录日期、版本、结论和遗留风险。

## M3 可靠调度与恢复

| 编号与目标 | 依赖 | 文件 | 技术方案 | 测试用例 | 完成标准 |
|---|---|---|---|---|---|
| 3.1 持久化与迁移 | 2.8、Store | service/store.py、migrations/、pyproject.toml、uv.lock、tests/test_migrations.py | 评估 Alembic。新任务保存受保护输入引用、配置版本和尝试记录，事件按任务与序号唯一。密钥独立注入，约定清理周期 | 空库建表、旧库升级、回退演练、缺密钥、过期清除 | 旧结果可查，旧任务不重放，敏感输入不可明文检索，备份可恢复 |
| 3.2 安全领取与接管 | 3.1 | service/worker.py、service/tasks.py、service/api.py、compose.yaml、tests/test_worker.py | PostgreSQL 短事务行锁跳过已锁行，租约续期、代次校验和并发上限，替换 BackgroundTasks | 双 worker 同抢、领取后宕机、旧 worker 迟写 | 同时只有一个有效持有者，过期可接管，过时代次无法写回 |
| 3.3 检查点和幂等 | 3.2、Agent.run | core/runtime.py、service/checkpoints.py、service/store.py、tests/test_recovery.py | 固定逻辑调用键，提交幂等键绑定请求摘要。持久化轮次、调用游标、结果与预算，未知外部副作用挂起对账 | 重复提交、同键异参、工具执行前后崩溃、重启 | 同键同参返回原任务，异参冲突，已确认调用只复用，未知结果不盲重试 |
| 3.4 暂停取消恢复 | 3.3 | service/api.py、service/tasks.py、service/worker.py、ui.py、tests/test_control.py | 在安全点检查控制意图，区别请求中与实际暂停，终态条件更新 | 排队取消、执行中暂停、重复恢复、取消与完成竞争 | 终态唯一，暂停后无新动作，恢复不重复已完成步骤，明确不可中断调用的等待语义 |
| 3.5 重试和截止时间 | 3.3、3.4 | service/retry.py、core/model.py、service/worker.py、tests/test_deadlines.py | 仅重试可判定安全的暂时错误，退避加抖动，持久化次数、费用与整体期限 | 可控时钟模拟 429、认证失败、网络超时、重启后预算耗尽 | 永久错误不重试，累计预算不重置，到期终止并释放租约 |

## M4 上下文与安全治理

| 编号与目标 | 依赖 | 文件 | 技术方案 | 测试用例 | 完成标准 |
|---|---|---|---|---|---|
| 4.1 Token 预算 | 3.5、模型配置 | core/context.py、core/runtime.py、tests/test_budget.py | 按模型计数，计入工具定义和保留输出，未知编码保守估计并标注 | 中英文、超长工具、临界值、未知模型 | 预算不足时不发请求，估算与供应商实测分开 |
| 4.2 裁剪与压缩 | 4.1、检查点 | core/context.py、service/checkpoints.py、tests/test_compaction.py | 按完整消息组裁剪，保留系统约束和待处理调用，摘要带来源且不提升权限 | 长对话、交错调用、摘要失败与注入文本 | 无孤立工具消息，摘要失败可回退或明确终止 |
| 4.3 权限与人工审批 | 3.4、Registry | core/policy.py、core/tools.py、service/approvals.py、service/api.py、tests/test_approval.py | 受信本机主体先行，默认拒绝，执行前二次校验，一次性决定绑定参数摘要、任务与策略版本 | 拒绝、过期、替换参数、并发批准、等待中取消 | 未授权回调次数为零，批准只消费一次，操作可审计。多用户开放依赖 6.1 |
| 4.4 外部 MCP 接入 | 4.3、MCP 客户端 | core/mcp_client.py、service/mcp_catalog.py、tests/test_mcp_external.py | 仅管理员预设服务，过滤发现结果、校验 schema 与响应、限制环境和超时。引入独立受控只读服务 | 真实独立服务调用、陌生工具、schema 变化、断连与超时 | 受信外部工具通过统一注册表执行，未经许可的能力不可见且不可调 |
| 4.5 文件、网络、进程边界 | 4.3、Docker | core/isolation.py、service/runner.py、compose.yaml、tests/test_isolation.py | 隔离端仅接受固定作业，输入复制到专用目录，拒绝路径逃逸，断网、只读、限制输出和资源，追踪残留 | 路径穿越、符号链接、禁网、权限、资源探针、超时清理失败 | 越界访问全部拒绝，API 无宿主套接字，清理失败有告警，记录可信前提 |

## M5 多 Agent 与可观测性

| 编号与目标 | 依赖 | 文件 | 技术方案 | 测试用例 | 完成标准 |
|---|---|---|---|---|---|
| 5.1 Trace | 4.5、事件表 | core/events.py、service/tracing.py、tests/test_trace.py | 父子 span 绑定任务、尝试、角色、模型和调用 ID，记录耗时及错误码，内容默认脱敏 | 同名多次调用、重试、失败、重启 | 从根任务能定位失败调用，无跨任务错连及敏感原文 |
| 5.2 委派与顺序协作 | 5.1、collaborate | core/team.py、service/tasks.py、tests/test_team.py | 显式子任务输入输出、权限交集、深度和共享预算，复用现有复核 | 顺序执行、子任务拒绝、递归、父任务取消 | 复核无越权，子任务有来源，深度和总预算可控 |
| 5.3 有界并行 | 5.2、worker | core/team.py、service/worker.py、tests/test_parallel.py | 独立上下文，按分支编号合并，预留预算，定义失败即停与部分结果 | 反序完成、单支失败、取消传播、并发预算争抢 | 合并顺序稳定，未启动分支可取消，总开销不越界 |
| 5.4 用量与成本 | 5.1、5.3 | core/model.py、service/metrics.py、ui.py、tests/test_metrics.py | 按尝试去重，分模型输入输出 token、版本化单价、币种、耗时和错误率 | 已知用量手算、缺 usage、重试与重复事件 | 已知样本逐项对账，未知用量不填零，估算有标签 |

## M6 管理平台与租户边界

| 编号与目标 | 依赖 | 文件 | 技术方案 | 测试用例 | 完成标准 |
|---|---|---|---|---|---|
| 6.1 认证与租户 | 5.4、策略、仓储 | service/auth.py、service/store.py、service/api.py、migrations/、tests/test_tenants.py | 选择受信身份源，服务端校验会话与成员资格，所有查询、worker、缓存、事件、审批按租户约束，旧记录隔离 | 未登录、伪造租户、跨租户任务 ID、SSE、导出、失效会话 | 两租户越权矩阵全拒绝，合法用户只见本租户数据 |
| 6.2 Agent 管理 | 6.1、模型别名 | service/agents.py、ui.py、views/agents.py、tests/test_agents.py | 维护模型、工具集、角色、预算与版本，运行时冻结快照 | 创建、停用、越权工具、修改运行中配置 | 新版本只影响后续任务，旧任务可追溯 |
| 6.3 任务中心与监控 | 6.1、3.4、5.4 | service/api.py、views/tasks.py、views/monitor.py、ui.py、tests/test_console.py | 游标分页、筛选、状态操作、Trace 展开、统计与脱敏错误 | 翻页、重连、任务切换、只读账号、失败分支 | 页面和 API 状态一致，能从异常指标定位单次调用 |
| 6.4 工具与 MCP 中心 | 6.1、4.4 | service/mcp_catalog.py、views/tools.py、tests/test_catalog.py | 管理许可目录、能力差异、健康与停用。仅显示凭证引用 | 服务不可达、重名、权限变化、非管理员修改 | 停用即时阻断新调用，不展示凭证或任意命令输入 |
| 6.5 审批中心 | 6.1、4.3 | service/approvals.py、views/approvals.py、tests/test_approval_ui.py | 待办、参数摘要、风险说明、拒绝理由、审计记录，提交与审批分权 | 自批、跨租户、过期、重复点击、审批后恢复 | 页面与 API 同步拒绝非法操作，授权任务只继续一次 |

## M7 发布验收

| 编号与目标 | 依赖 | 文件 | 技术方案 | 测试用例 | 完成标准 |
|---|---|---|---|---|---|
| 7.1 全量回归与 CI | 6.5、测试基线 | .github/workflows/test.yml、tests/、docs/TESTING.md | 固定依赖，分离普通、PostgreSQL、Docker 和授权真机作业，外部 PR 不注入凭证 | 干净安装、迁移、容器、租户矩阵、旧 CLI | 关键用例无跳过，保留远端运行链接和真机记录，无远端权限标待验 |
| 7.2 端到端演示 | 7.1 | tests/e2e/、examples/orders.py、docs/DEMO.md | 固定合成数据，离线可复现与真实模型分轨 | 查询核算、审批拒绝、worker 恢复、并行复核、跨租户拒绝 | 人工从 UI 到数据库核对同一 Trace，失败路径可重复 |
| 7.3 性能基准 | 7.1 | benchmarks/、docs/BENCHMARKS.md | 固定硬件记录、版本、种子、预热、并发与重复次数，分开本地替身和供应商耗时 | 空载、并发、慢工具、失败、重试 | 发布命令、原始脱敏样本、样本数、吞吐、P50/P95、错误率，按事先确认阈值判定 |
| 7.4 部署与恢复 | 7.1、3.1、6.1 | Dockerfile、compose.yaml、.dockerignore、docs/OPERATIONS.md | 最小权限数据库账号、版本化镜像、密钥注入、健康检查、备份恢复与升级回退 | 空卷启动、旧卷升级、凭证轮换、恢复演习 | 新环境可运行，恢复后数据校验一致，无密钥进入镜像或仓库 |
| 7.5 开源与安全说明 | 7.2—7.4 | README.md、AGENTS.md、SECURITY.md、CONTRIBUTING.md、docs/PROGRESS.md | 汇总代码入口、威胁边界、支持范围、已知问题与复现证据，许可由所有者决定 | 新用户按文档启动、链接检查、敏感信息扫描、发布清单复核 | 所有者签收可发布范围及许可，独立授权后才推送和发布 |

## M3 执行对照与交付差异

本轮沿用 3.1 至 3.5 的依赖关系，拆为七项。验收方法见 [TESTING](TESTING.md)。M3 不引入外部调度框架或 Redis。

| 原任务 | 本轮入口 | 验收证据 |
|---|---|---|
| 3.1 / M3-01 | service/schema.py、protection.py、migrations/versions/0001_durable_runtime.py | 历史副本升级与回退、密钥拒绝、过期清理 |
| 3.2 / M3-02 | service/tasks.py、worker.py、compose.yaml | 双进程执行、过期接管、心跳和代次校验 |
| 3.3 / M3-03 | core/runtime.py、service/checkpoints.py | 保存模型回复后崩溃、批次中间恢复、最终回答复用 |
| 3.3 / M3-04 | Queue.submit、core/tools.py、ToolExecution | 重复 POST 唯一 ID、冲突 409、受控写去重和未知结果停机 |
| 3.4 / M3-05 | Queue.control、service/api.py | 安全点暂停、恢复和取消竞争 |
| 3.5 / M3-06 | tasks.schedule、Journal.fail、core/model.py | 无双层重试、退避、耗尽、超时风险标记 |
| 3.4 / M3-07 | ui.py、service/api.py | 浏览器控制实测、API 重启和基于事件序号重连 |

最新检查点原位更新，事件与执行尝试另表追加。没有历史任意版本回放。费用无单价来源，保留模型请求次数、已报告用量和潜在重复成本标记，不推算金额。目标端去重通过测试工具验证，未接真实外部写接口。M3 待人工签收。

## M4 执行核对表

本表使用本轮编号，早期 4.1 至 4.5 仅作历史规划。全部以 [M4 验收](M4_ACCEPTANCE.md)为准。

| 任务 | 依赖及入口 | 验证 |
|---|---|---|
| 00 决策 | HTTPX、core/decision、Agent.run | test_decision，test_no_second_jev_request，待实网 |
| 01 预算 | ContextManager、Journal、Worker | 预留、结算、崩溃后额度不重置 |
| 02 上下文 | core/context.py | test_context 和 B 长文本，合成数值保持 |
| 03 策略 | Registry.policy、core/policy.py | test_boundaries、test_workspace |
| 04 审批 | Alembic 0002、service/approvals.py | test_approval，D 和 E 并发及恢复 |
| 05 MCP | core/catalog_server.py、mcp_client.py | test_catalog 断开、重连、停用 |
| 06 隔离 | core/isolation.py | test_isolation、test_boundaries 和 F |
| 07 界面 | service/api.py、ui.py | Ego Lite 页面摘录和 API 交叉检查 |
