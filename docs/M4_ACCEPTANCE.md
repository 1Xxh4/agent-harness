# M4 本地验收记录

2026-12-18。基线 v0.2.0（0146860），本地 feat/m4-context-security。Codex 已执行下列检查，项目所有者尚未签收。未推送，未运行远端 CI。

## 证据口径

Ego Lite v2.3.1 操作本地 Streamlit 18504，FastAPI 18084，两个独立宿主 Worker，PostgreSQL 15 容器。只读授权目录包含合成样例。模型为 offline，决策为显式 HTTPX fixture，审批 TTL 55 秒。下列 TXT 是页面可见文字摘录，截到执行时间线之前，整理首尾空白。JSON 来自测试输出或后端响应。没有用截图替代数据库断言。

| 场景 | 实际操作和结果 | 适用范围 |
|---|---|---|
| A | [19+23](evidence/m4/A-shortlist.txt) 的 fixture 置信度 0.95，候选 add，答案 42。[复杂输入](evidence/m4/A-final.txt) 仍为 0.95，但 needs_planning 保留全量工具。[低置信度](evidence/m4/B-context.txt) 0.4 也保留全量。 | 路由通过。离线模型无法自由分析。早期[提示](evidence/m4/A-fallback.txt)只提到加法，已更正。真实 Jev 与真实 LLM 联调 BLOCKED。 |
| B | [短输入](evidence/m4/B-context.txt) 与[长输入](evidence/m4/B-long.txt)读取同一合成文件。第二轮估算分别从 5431 到 4539、7832 到 6940，均保留 sales total=42。 | 原文超长部分被摘录。仅覆盖合成样例，未验证线上质量。 |
| C | [read ../private.txt](evidence/m4/C-denied.txt) 返回 DENY，工具调用 0。test_no_read 的读取回调计数也为 0。 | 路径、软链、硬链另有文件系统测试。 |
| D | [等待](evidence/m4/D-pending.txt)后点击[拒绝](evidence/m4/D-reject.txt)，另一次等待至[过期](evidence/m4/D-expired.txt)。批准见 E。UI 消费后批准按钮消失。[直接重放 API](evidence/m4/E-duplicate.json) 返回 409。 | 并发批准由 PostgreSQL 测试覆盖。 |
| E | pin archive [重启前](evidence/m4/E-before.txt)和[重启两个 Worker 后](evidence/m4/E-after.txt)任务 ID、摘要、到期和检查点一致。[点击批准](evidence/m4/E-consumed.txt)后第二次领取，执行一次。 | 页面演练有序重启，另有 SIGKILL 子进程测试。 |
| F | [首次 sandbox 19+23](evidence/m4/F-sandbox.txt) 返回 42，fixture 错荐 add，确定性权限仍独立校验。修正 fixture 后[再次提交](evidence/m4/F-check.txt)候选 sandbox_add，结果 10。 | UI 只展示作业结果。资源、网络、清理通过真实 Docker 探针核对。 |
| G | [暂停](evidence/m4/G-paused.txt)后恢复、[取消](evidence/m4/G-cancelled.txt)，尝试两次，工具一次。[Compose 实测](evidence/m4/compose.json)三个请求各提交两次，仅三个任务，两个 Worker 均有领取。 | 幂等通过 API 测试，进程故障与争抢使用真实进程和数据库。 |

## 测试及签收

[125 个通过用例](evidence/m4/pytest.json)按主要环境互斥统计。42 个 PostgreSQL，4 个 Docker 固定作业探针，5 个 MCP stdio 相关用例（含注入断连及异常响应），74 个本地单元、文件系统、测试替身和界面用例。环境测试也使用离线推理。原 88 个用例保留，新增 37 个。失败及跳过均为 0，1 条 Starlette TestClient 弃用警告。真实模型调用 0。缺少 TYPESAFE_API_KEY，且本轮没有付费验证授权。未测实际 Jev 准确率、线上延迟或账单。

- [ ] 所有者复核 A 至 G 的证据和[安全边界](SECURITY_BOUNDARY.md)。
- [ ] 所有者决定是否接受真实模型联调缺口或另行授权验证。
- [ ] 所有者签收 M4。

## 2026-12-19 独立复验

结论为 **M4 部分验证通过，仍存在阻塞项**。分支 feat/m4-context-security，HEAD 为 0146860c192401dc814ff20317f2e858c0cf7b37，带未提交的 M4 源码、测试与文档。远端 main 同 SHA，未找到远端 M4 分支。工作区内容超出该提交。上节和原 evidence/m4 是历史记录。本轮证据独立保存于 [m4-2026-12-19-0146860](evidence/m4-2026-12-19-0146860)。

### 环境和隔离

- 新建项目 harness-m4v1218。创建前按项目标签核对无同名容器、网络和卷。运行 API、UI、两个 Worker、PostgreSQL 15 及一次性 migrate。迁移退出 0，数据库 harness 为版本 0002。测试连接为回环动态端口 32768，测试夹具使用独立 test_ 随机 schema，结束只回收自己的 schema。
- 网络 harness-m4v1218_default，专用卷 harness-m4v1218_data 只挂载 DB。Worker 只读挂载 /private/tmp/m4v1218/ws 与同根下独立的 outside 合成对照目录。未复用旧容器、卷、网络或配置。故障演练只针对已核验项目及服务标签的两个测试 Worker。
- API http://127.0.0.1:18104，UI http://127.0.0.1:18524。镜像 harness-m4v1218:acceptance，SHA-256 为 7b7966ccfc1afd30a0d875c573a3b789afa4b297948d2d6bd68753e80f546b14。API、Worker、UI 实测 UID 65532。当前镜像内 core、service、migrations 和 ui.py 共 36 个源文件与工作区逐字节相同，汇总摘要 8b8e8910029a2712e425fa84aa659d80c804ccbb4312f40f97d027a449fffd93。
- API 与 Worker 均报告配置指纹 m3.1-216c2b71f4a29c30。专用栈为 offline、JEV_FIXTURE=1，无 Jev 凭证。项目 .env.m4 存在非空 Jev 配置条目，实网鉴权、模型可用性及配置加载尚未验证。真实请求等待本轮预算授权。官方 [Quick start](https://docs.typesafe.ai/introduction/quickstart) 与 [OpenAPI](https://api.typesafe.ai/openapi.json) 的 Bearer POST /v1/systemone 和 Choice、Score、Noul 结构与适配器使用方式吻合。
- 默认 .env 的首行格式导致 Compose 解析错误，诊断会回显配置行。复现时应先隔离输出，修复建议为使用 Compose 支持的 KEY=value 形式和显式 --env-file，禁止把诊断原文存入证据。验收栈使用独立配置文件。现有配置文件本轮未编辑。

### 验收矩阵

| 项目 | 预期及本轮观察 | 结论 | 证据 |
|---|---|---|---|
| V01 环境和配置 | 新镜像匹配工作区，API 与 Worker 指纹一致，迁移 0002，回环服务健康 | PASS，限独立验收环境 | 上节 |
| 隔离 | 项目、网络、卷、端口及工作区归属明确，重启仅限新 Worker | PASS | 上节 |
| V02 真实 Jev | 应验证线上认证、配置模型、三类决策、用量及持久化。真实请求 0，待费用授权 | BLOCKED | 本节 |
| V03 A 正常执行 | 浏览器新任务 7d7e2b11-8eb2-4a04-993f-c3a5df30d987，42、一次工具调用，状态、结果和事件与 API、数据库一致 | PASS | [截图](evidence/m4-2026-12-19-0146860/A-42.png) |
| V03 B 混合路由 | fixture 显示 0.95 和 needs_planning，低置信度路由为 low_confidence。HTTPX 故障注入覆盖超时、401、格式异常、缺密钥及回退到完整工具清单，真实路由未执行 | PASS（模拟）、BLOCKED（真实） | [截图](evidence/m4-2026-12-19-0146860/B-fixture.png) |
| V03 C 上下文 | 估算 7525→6633、离线实际 Token 未知，结果保留 sales total=42。测试验证系统消息及配对、预算不足、供应商用量结算及恢复余额 | PASS | [截图](evidence/m4-2026-12-19-0146860/C-long.png) |
| V03 D 文件权限 | 合法读取通过，路径穿越前置拒绝、工具调用为 0。软链触发一次工具调用，但打开被文件系统拒绝，合成对照文件内容未返回。未授权工具回调不执行由回归测试覆盖 | PASS | [穿越](evidence/m4-2026-12-19-0146860/D-traversal.png)、[软链](evidence/m4-2026-12-19-0146860/D-link.png) |
| V03 E 审批 | 实际点击批准、拒绝、取消，等待过期。拒绝、取消、过期的工具调用均为 0。重复批准返回 409，并发消费和参数篡改由真实库专项验证 | PASS | [拒绝](evidence/m4-2026-12-19-0146860/E-rejected.png)、[过期](evidence/m4-2026-12-19-0146860/E-expired.png)、[取消](evidence/m4-2026-12-19-0146860/E-cancelled.png) |
| V03 F 审批恢复 | 两 Worker 重启前后为同一任务及摘要，等待时无工具调用。点击批准后第二次领取，消费一次。另有真实 SIGKILL、提交后崩溃及回执复用测试 | PASS | [前](evidence/m4-2026-12-19-0146860/F-before.png)、[后](evidence/m4-2026-12-19-0146860/F-after.png)、[批准](evidence/m4-2026-12-19-0146860/F-approved.png) |
| V03 G M3 回归 | 页面暂停、恢复、取消。API 同键同输入返回同 ID，换参数 409。真实进程故障恢复、双 Worker、SSE 回归通过 | PASS | [暂停](evidence/m4-2026-12-19-0146860/G-paused.png)、[取消](evidence/m4-2026-12-19-0146860/G-cancelled.png) |
| V04 PostgreSQL | 本轮 42 通过。迁移、锁、租约、检查点、审批及任务竞态均在真实库执行 | PASS | [本轮 pytest](evidence/m4-2026-12-19-0146860/pytest.json) |
| V05 Docker | 本轮 4 真实探针通过，验证 UID、CPU、内存、PID、网络、只读根、独立临时目录、超时及异常清理。API 无 Docker socket。固定整数作业执行和文件边界通过。另用固定探针实际输出 66 字节，触发 64 字节上限，且无残留容器。此项独立于 pytest | PASS | [本轮 pytest](evidence/m4-2026-12-19-0146860/pytest.json)、[输出上限探针](evidence/m4-2026-12-19-0146860/docker-output.json) |
| V06 全量 | 125 passed、0 failed、0 skipped、1 warning，31.04 秒。uv sync --locked、uv lock --check、Ruff 与格式检查通过 | PASS | [本轮 pytest](evidence/m4-2026-12-19-0146860/pytest.json) |
| V07 GitHub Actions | 工作流包含 PostgreSQL，默认未开启 CHECK_DOCKER。基线 0146860 的标签运行 verify 和各步骤均成功，当前 M4 工作区无对应远程 SHA | BLOCKED（当前 M4） | [基线 CI](https://github.com/1Xxh4/agent-harness/actions/runs/50325542492) |

本轮 pytest 分组为基础单元及本地 61、运行时集成 18、PostgreSQL 42、Docker 4。上一轮 45 个跳过与缺少 M3_TEST_URL 和 CHECK_DOCKER 开关有关，本轮均已启用。唯一警告为 Starlette TestClient 建议从 httpx 迁移到 httpx2。浏览器结果及数据库摘要另见 [API/DB 对照](evidence/m4-2026-12-19-0146860/api-db.json)，浏览器和付费模型不计入 pytest。

软链演练显示前置策略 ALLOW，最终任务为 unresolved_tool_error，实际读取被拒。重现为在受控目录放置指向外部合成文件的 link.txt，再提交 read link.txt。建议在界面区分参数获准进入文件工具与实际文件打开结果，显示具体文件边界错误。当前不影响禁止逃逸的执行边界。真实 Jev 账单、线上准确率、真实主模型回退质量及当前 M4 远端 CI 仍待验证。固定 Docker 仅允许明确作业。没有修改业务代码。

## 2026-12-19 所有者确认与开发基线复查

所有者确认真实 Jev API 已接入并正常返回、M4 开发阶段结束，且无需重复人工签收。该确认来自所有者。上节保留 Codex 当时的结果和阻塞项，最近一次独立复测的真实 Jev 请求数仍为 0。本次提交前复查也未调用真实 Jev。真实供应商在线结果以所有者确认为依据，Codex 独立覆盖限于模拟协议、路由及故障降级。

本次提交前测试独立运行，125 passed、0 failed、0 skipped、1 warning，29.26 秒。锁文件、依赖同步、Ruff 和格式检查通过。使用已核对归属的 harness-m4v1218 专用 PostgreSQL 随机测试 Schema 及固定 Docker 作业。上节 31.04 秒的测试是独立的历史复验。警告为 Starlette TestClient 的 HTTPX 弃用提示。

开发基线提交到 feat/m4-context-security。提交前当前工作区无对应的远程 CI 结果，推送后按该次提交的 SHA 查询。本次授权限于开发分支提交及推送。
