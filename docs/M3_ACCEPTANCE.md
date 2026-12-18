# M3 人工验收报告

日期 2026-12-18。分支 feat/m3-durable-runtime。结论为待所有者确认，尚未完成全部人工验收。

## 环境

本机 Docker Compose 项目 harness-m3，UI http://127.0.0.1:18503 ，API http://127.0.0.1:18083/docs 。PostgreSQL 15、API、UI、两个 Worker 运行，迁移容器退出码 0。保留原数据卷和 .env.m3，未改业务代码。

发现 API 与 Worker 曾出现模型配置不一致。首次打开页面显示 qwen4-max，随后 API 离线而 Worker 仍为在线配置。演练中出现在线模型事件，可能产生费用，未核实账单。已停止 Worker，分别以不启动方式重建 API 和 Worker，检查容器 MODEL 为空后启动，并核对健康接口为 offline。此前在线或配置变更期间的结果不计为离线通过证据。此问题应在再次验收前核查 Compose 的实际生效配置。

## 验收结果

| 项目 | 操作与预期 | 实际结果 | 结论 |
|---|---|---|---|
| A | Ego Lite 输入 19 + 23 并提交，预期成功、42、一次工具调用 | 任务 6175932e-a9cf-4fa2-b5e7-253f9c9a6620 页面显示 succeeded、42、2 回合、1 次工具调用；API 和数据库一致。事件模型为 offline | PASS |
| B | tool_saved 后停止持有任务的 Worker，预期另一 Worker 接管且工具不重复 | 已创建 dec13248-77ec-4686-bc66-de415d3b0244，未在检查点停止 Worker。Ego Lite 报用户已接管，停止浏览器操作 | BLOCKED |
| C | 多页面提交不同加法，核对双 Worker 领取及终态 | 未完成多页面并发及领取核对 | BLOCKED |
| D | 页面暂停、恢复，检查检查点和工具次数 | 浏览器接管后未执行 | BLOCKED |
| E | 页面分别取消排队与运行任务，验证终态保护 | 未执行 | BLOCKED |
| F | 同键同内容、同键异内容、新键同内容 | 离线 API 返回 202、202、409、202；前两次 ID 相同，新键 ID 不同。38f6101a-c3ec-45a2-915c-f0785554f4a2 与 86fcc7c2-d3d0-4668-8137-7af7b653a6b6 均成功。Swagger 页面未操作 | BLOCKED（接口通过，页面未验证） |
| G | 页面刷新及游标续读，预期序号连续无重复 | 对 A 使用 Last-Event-ID=3，得到 4 至 8 及 end；页面断线刷新未验证 | BLOCKED |
| H | 隔离库验证初始化、旧数据和回退 | 临时 PostgreSQL 15 内存库运行 tests/test_migrations.py，3 passed，包含空库、旧表保留、保护测试。未复核历史真实备份逐行摘要 | BLOCKED（专项测试通过，历史备份复核未完成） |

## 证据

本轮证据位于 [m3-acceptance](evidence/m3-acceptance/)。

- [A 完成截图](evidence/m3-acceptance/A-complete.png)
- [任务事件](evidence/m3-acceptance/offline-tasks.json)
- [幂等响应](evidence/m3-acceptance/F-responses.json)
- [SSE 续读](evidence/m3-acceptance/G-sse-resume.txt)
- [迁移专项测试](evidence/m3-acceptance/H-migrations.txt)

目录中已有的 A-running、B-recovery 属于此前记录，本轮未将其作为人工验收证据。已有自动化与历史演练见 PROGRESS.md 和 TESTING.md，本轮未复跑全套测试。

## 问题及限制

模型配置不一致可通过分别查看 API 和 Worker 的 MODEL 环境变量复现检查。API 健康状态不能证明 Worker 离线。实际调用费用未知。未在业务代码中修复。Ego Lite 接管后没有继续操作，故障恢复停止脚本已中止。部分人工场景仍需完成。

建议所有者确认模型配置并明确交回浏览器控制后，补做 B 至 E、F 页面、G 页面及 H 历史备份核对。当前不建议签收，不进入 M4。最终签收由项目所有者决定。

## 2026-12-18 所有者签收补记

项目所有者已明确确认完成人工核验，签收 M3，并授权提交和推送本阶段基线。上文为当时的验收记录。所有 BLOCKED、失败、配置异常和未执行项保留原结论。所有者未提供新的逐项结果或截图，本次不补录单项通过。模型配置曾不一致，历史费用仍未核实。

## Codex 提交前独立复测

本轮使用独立的 PostgreSQL 15 临时容器并开启 Docker 测试，Pytest 共 88 项通过，0 失败，0 跳过，1 条 Starlette TestClient 弃用警告。包含空库迁移、旧表兼容、数据保护、真实 Worker 强制终止恢复和双进程调度。Ruff、格式、uv 锁文件和依赖兼容性检查通过。模型使用离线实现和测试替身。本次未重演页面操作、在线模型调用或历史备份逐行核对，复测结果与所有者签收分别记录。
