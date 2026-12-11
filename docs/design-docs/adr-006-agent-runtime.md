# ADR-006 统一创作 Agent 运行时

> [后续离线复验](../exec-plans/studio-review-v3.1.md)发现，E2 在授权缩小和两个恢复者竞争时仍可能发送，E5 遇到缺参请求会退出。[V3.1](../exec-plans/studio-roadmap-v3.1.md)建议先验证受限试点。以下保留原提议，尚未获准转为生产实现。

2026-12-11，提议，待用户审核。实施按 [Codex 计划 V3](../exec-plans/codex-plan-v3.md)；证据分级见 [证据台账 V3](../exec-plans/evidence-ledger-v3.md)。

## 问题

现有创作链是“本机规则 + 单轮 JSON 提案”：`creation_reasoning_provider.py:175-179` 每次只发一组 messages，要求 `json_object` 返回，没有工具调用、没有多步状态。组合动作上限 8 个（`creation_mixed_actions.py:25`），每加一种动作都要同步改 prompt、schema、校验和 UI。需要跨录像找片、核对证据、联动多个镜头的任务没有可恢复的执行记录，也说不清“这一步花了多少钱、崩溃后会不会再扣一次”。

V2 已决定试点“受限的多步骤导演”，但没有回答四件事：运行时长什么样、付费步骤崩溃后怎么办、模型提交动作还是提交结果、外部工具怎么接。本 ADR 用 4 个实测 spike 回答它们。

## 决策

采用一个小内核，不引入通用 Agent 框架。

1. **入口统一，快路径优先。** 所有一句话请求先过本机规则解析（现有 `apply_timeline_command`）。规则能确定的直接出预览，不调用模型；规则拒绝的才建 Agent 任务。E1：73 条留出指令，规则路径 0 次错编辑，33 条快路径指令识别 25 条，40 条非快路径全部拒绝，p50 0.15 ms。
2. **任务内核 = Task / Step / Effect / Attention 四张表。** 每个任务冻结一份 Mandate：项目、父版本、可用工具、媒体范围、付费上限、最大步数、模式（apply 或 observe）。Step 记录每一步的工具、输入摘要、输出摘要和状态，任务按已存步数续跑。E2：10 项崩溃与门禁检查全部通过。
3. **付费调用走 Effect 外发箱，状态含 `sending` 和 `unknown`。** Effect 的 id 由 (工具, 任务, 参数) 的 SHA-256 得出，重复调用命中同一行。发送前写 `sending`；进程在发送后、结算前崩溃，恢复时把它标成 `unknown`，保留预留金额，发一条 Attention 给用户，**不自动重发**。这比 superagent 的“至少一次”更严，因为本项目的外发是付费视觉调用。
4. **模型提交最终状态，不提交动作序列（State over Action）。** `proposal.submit` 传入完整的目标镜头列表，由现有 `build_revision` 校验来源、范围、时长、倍速和父版本。父版本已变则结果为 `unavailable` 并发 Attention。observe 模式只记录“would_apply”，不写项目。新素材插入仍需候选池，见下文“边界”。
5. **推理循环用 ReAct（思考 → 一次工具调用 → 观察），不用 CodeAct。** 工具是带 JSON Schema 的白名单函数，模型不能执行任意代码、Shell、SQL 或 FFmpeg 参数。CodeAct 只作为离线研究对照（H-07）。
6. **工具注册表按 MCP 的工具形状定义（name、description、inputSchema、annotations）。** 内部直接调用；对外先只开一个只读 MCP stdio 服务。E5：握手、两个只读工具、与进程内结果一致、拒绝作为工具错误返回、未知方法报 -32601，7 项全部通过。可写 MCP 和接入外部 MCP 服务不在首批。
7. **DeepSeek 留在模型端口后面。** 端口只要求“给 messages + tools，返回一次 tool call 或最终 JSON”。生产仍用 DeepSeek；它的 function calling 能否稳定驱动该循环属于待验证假设（H-02），在开发机用真实调用验证。本环境无法访问 DeepSeek，所有 spike 用脚本化假模型。

## 考虑过的方案

| 方案 | 结论 | 原因 |
| --- | --- | --- |
| 整体移植 dsh-superagent-prototype | 不采用 | 它是多方协作的编排运行时（Source/Trigger/Thread/Ticket/Subscription），面向 GitHub/飞书和 git 交付；本项目是单机单用户创作。可取的是其中的模式，见 [架构 V3](agent-architecture-v3.md) §2。 |
| 继续只用单轮 JSON | 不采用为唯一路径 | 保留为快路径之一；多镜头联动和找片核对没有执行记录、无法续跑。 |
| LangGraph 等通用框架 | 不采用 | 引入新依赖和状态模型，而项目已有 SQLite、预算锁、回执和修订校验；E2 的内核连同假 Provider 约 280 行。 |
| CodeAct | 暂不采用 | 需要沙箱，且会绕过 `build_revision` 和费用门；收益未在本项目验证。 |
| 模型输出动作序列 | 降级为兼容 | 现有 v2–v4 动作和历史回执保持可读；新提案改为最终状态。 |

## 边界

- 已付结果、账本、回执不可变；`unknown` 只能由用户确认处理，不自动重付。
- 最终状态目前覆盖子集、裁剪、倍速、转场；插入或替换为新来源的镜头必须来自本任务候选池（检索结果、篮子），否则拒绝。
- 内核不改 `passes` 和交付状态。新增模型或付费工具按现行授权。
- 本 ADR 选定单一路线；spike 代码是验证脚本，不进生产包。实现后删除重复的单轮编排入口时，历史回执仍可读取。

## 验收

见 [Codex 计划 V3](../exec-plans/codex-plan-v3.md) 的 A1–A6 工单。最低要求：E1/E2/E5 的检查迁成正式测试并保持全部通过；真实 DeepSeek 在开发机跑通 20 条固定 Agent 任务，工具调用 JSON 合法率 ≥ 95%，0 次越权工具、0 次未经确认的付费重发。
