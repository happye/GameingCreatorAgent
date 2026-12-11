# 创作导演技术备选与来源

[ADR-006](adr-006-agent-runtime.md) 约束离线试点。[V3.1](../exec-plans/studio-roadmap-v3.1.md) 统一实施顺序。以下保存原型的参考设计，具体表、模块、工具与协议均未定为生产接口。原方案见 `bb537af`。

## superagent 对照与取舍

| superagent 做法（文件） | 本项目取舍 | 落点 |
| --- | --- | --- |
| Eval：确定性 gate + 模型 assessment（`src/core/evals.ts`） | **取**。规则快路径就是 gate；模型只处理 gate 放行的部分 | 本机预览 |
| zod 严格工具参数 + 转换器复核（`src/app/tools/tool.ts`、`executor.ts`） | **取**。工具参数 JSON Schema 校验；结果再过领域校验 | `application/agent_tools.py` |
| 哈希 id 幂等（`src/core/ids.ts`） | **取**。同一操作重试需幂等，授权变化或新操作不得沿用旧许可 | `domain/agent.py` |
| 事务外发箱、kind+key upsert、退避、3 次失败转健康告警（`src/app/outbox.ts`、`effects.ts`、`retry-health.ts`） | **改造后取**。付费外发不能至少一次：增加 `sending`/`unknown` 状态，崩溃后不重发，交给用户 | Effect 表（仅设计） |
| observe/shadow 模式“would accept” | **取**。新导演先 observe 跑，结果对照后再开 apply | Mandate.mode |
| Attention：一个结构化问题，keep/replace/clear 由宿主核验（`src/core/replies.ts`） | **取**。任务只在需要人时停，问题带选项，回答由后端校验 | Attention 表 + 总览“需要你处理” |
| Stage 纯函数首个匹配（`src/core/stage.ts`） | **取**。任务阶段由已存状态推出，不另存一份 | `domain/agent.py::stage()` |
| 面板只显示需要人处理的事，健康时安静（`src/app/views/overview.ts`） | **取**。总览已接入，需验证准确性 | `studio/hub.js` |
| 分层 prompt、版本化、不可变快照（`src/app/prompts.ts`、`versions.ts`） | **取**。顺带修 D-06：prompt 迁到带版本的文件 | `prompts/`（工单 A7） |
| 模型面契约测试、重启恢复说明 | **取** | 测试与 runbook |
| 多方准入、Subscription/hand-back、GitHub/飞书来源（`src/admission.ts`、`src/sources/*`） | **不取** | 单机单用户 |
| DSH 工作进程、danger-full-access 执行器（`src/executor/dsh.ts`） | **不取** | 与“不执行任意代码”冲突 |
| 仅靠 prompt 文字限制范围 | **不取** | 本项目用 Mandate 在代码里限制 |
| 记录无限增长、memory 只是内存测试仓库（`src/core/memory.ts`） | **不取** | 按现有保护规则保存，账本与证据不可清理 |

## 可选分层

| 层 | 职责 | 允许 | 不允许 |
| --- | --- | --- | --- |
| 入口（Studio 一句话 / Ctrl+K / CLI） | 收集请求、展示路由标签和费用提示 | 选择路线、提交任务 | 直接调模型 |
| 路由 | 按意图区分本机规则、检索、澄清和复杂提案 | 调规则解析 | 付费 |
| Agent 内核 | Mandate、ReAct 循环、步数/费用上限、续跑、observe | 调白名单工具 | 写项目数据（只能交提案） |
| 工具 | 时间轴读、检索、证据/字幕/OCR 读、付费视觉观察、提交提案、问人 | 读项目、经 Effect 付费 | 任意代码、Shell、SQL、FFmpeg 参数 |
| 领域校验 | `build_revision`、插入/替换校验、源时钟、父版本 | 判定合法与否 | I/O |
| 执行 | 现有修订保存、预览、渲染、发布包 | 写项目 | 绕过写锁 |
| Provider | DeepSeek（文本）、视觉、E5、ASR、OCR | 按授权调用 | 绕过预算锁和发送门 |
