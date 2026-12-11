# AI 原生创作架构 V3：合并决策与工程实施

2026-12-11 · 供审核。承接 [导演设计 V2](ai-native-creation-plan-v2.md) 与 [源码审计回应](../exec-plans/source-audit-v2-review.md)；决策记录见 [ADR-006](adr-006-agent-runtime.md)，检索部分见 [检索架构 V3](retrieval-architecture-v3.md)，证据编号（D/R/S/H）见 [证据台账 V3](../exec-plans/evidence-ledger-v3.md)，工单见 [Codex 计划 V3](../exec-plans/codex-plan-v3.md)。

## 0. 一页结论

- dsh-superagent-prototype（commit 8c32a9d）是多方协作的编排运行时，不是 ReAct/CodeAct 框架，也没有实现 MCP、状态提案或快速路径。可以借它的**工程纪律**：确定性门 → 受 schema 约束的模型 → 确定性转换与复核、哈希 id 幂等、事务外发箱、observe 模式、版本戳、纯函数阶段、一次只问一个问题。不借它的多方准入、订阅、GitHub/飞书和 git 交付。
- 本项目已经有最难的那部分：源时钟、修订校验（`build_revision`）、预算锁、不可变回执、写锁。缺的是一个能续跑、能说清费用的多步执行内核。E2 证明这个内核可以很小。
- 合并后的路线：**一个入口 → 规则快路径 → ReAct 内核 → MCP 形状的白名单工具 → 最终状态提案 → 现有校验与渲染**。CodeAct、可写 MCP、向量数据库、多模型市场暂不做。
- 所有判断标注证据等级；没有真实素材和真实模型的结论只算假设，在开发机验证。

## 1. 现状（已证实，详见 D 编号）

| 领域 | 现状 | 证据 |
| --- | --- | --- |
| 模型调用 | 单轮 messages + `json_object`，无工具调用 | `infrastructure/creation_reasoning_provider.py:175-179`（D-04） |
| 编辑表达 | 动作词表 v2–v4，最多 8 个动作；全量镜头状态已有 `build_revision` 校验 | `application/creation_mixed_actions.py:25`、`creation_editing.py`、`creation_insertions.py`、`creation_replacements.py` |
| 快路径 | 中文规则解析 `rule-v4-corpus`，不错编辑但召回 76% | `application/timeline_commands.py:453`，E1（D-01） |
| 检索规模 | 每次语义检索逐条读 JSON 向量缓存，纯 Python 余弦，约 1.5 ms/条 | `infrastructure/local_embeddings.py:327`、`application/retrieval.py:2186`，E4（D-02） |
| 执行记录 | 分析任务注册表只在内存，进程重启丢失进行中状态 | `ui/analysis_jobs.py:302-306`（D-05） |
| 文档一致性 | 架构文档写有 `LlmProvider` 做查询扩展/重排，代码中不存在；`prompts/` 只有 `.gitkeep` | `architecture.md:86`（D-06） |
| 入口 | 静态观察 5 个命令、素材盘点只有 CLI；活动规则解析等只在旧版页面 | 本轮 UI 盘点（D-07、D-08） |

## 2. superagent 对照与取舍

| superagent 做法（文件） | 本项目取舍 | 落点 |
| --- | --- | --- |
| Eval：确定性 gate + 模型 assessment（`src/core/evals.ts`） | **取**。规则快路径就是 gate；模型只处理 gate 放行的部分 | 快路径路由（§4.1） |
| zod 严格工具参数 + 转换器复核（`src/app/tools/tool.ts`、`executor.ts`） | **取**。工具参数 JSON Schema 校验；结果再过领域校验 | `application/agent_tools.py` |
| 哈希 id 幂等（`src/core/ids.ts`） | **取**。Task id、Effect id 都由内容哈希得出 | `domain/agent.py` |
| 事务外发箱、kind+key upsert、退避、3 次失败转健康告警（`src/app/outbox.ts`、`effects.ts`、`retry-health.ts`） | **改造后取**。付费外发不能至少一次：增加 `sending`/`unknown` 状态，崩溃后不重发，交给用户 | Effect 表（ADR-006 §3） |
| observe/shadow 模式“would accept” | **取**。新导演先 observe 跑，结果对照后再开 apply | Mandate.mode |
| Attention：一个结构化问题，keep/replace/clear 由宿主核验（`src/core/replies.ts`） | **取**。任务只在需要人时停，问题带选项，回答由后端校验 | Attention 表 + 总览“需要你处理” |
| Stage 纯函数首个匹配（`src/core/stage.ts`） | **取**。任务阶段由已存状态推出，不另存一份 | `domain/agent.py::stage()` |
| 面板只显示需要人处理的事，健康时安静（`src/app/views/overview.ts`） | **取**。本轮 Studio 总览已按此实现 | `studio/hub.js` |
| 分层 prompt、版本化、不可变快照（`src/app/prompts.ts`、`versions.ts`） | **取**。顺带修 D-06：prompt 迁到带版本的文件 | `prompts/`（工单 A7） |
| 模型面契约测试、重启恢复说明 | **取** | 测试与 runbook |
| 多方准入、Subscription/hand-back、GitHub/飞书来源（`src/admission.ts`、`src/sources/*`） | **不取** | 单机单用户 |
| DSH 工作进程、danger-full-access 执行器（`src/executor/dsh.ts`） | **不取** | 与“不执行任意代码”冲突 |
| 仅靠 prompt 文字限制范围 | **不取** | 本项目用 Mandate 在代码里限制 |
| 记录无限增长、memory 只是内存测试仓库（`src/core/memory.ts`） | **不取** | 本项目 SQLite 持久化，设保留期 |

## 3. 合并后的分层

| 层 | 职责 | 允许 | 不允许 |
| --- | --- | --- | --- |
| 入口（Studio 一句话 / Ctrl+K / CLI / MCP 只读） | 收集请求、展示路由标签和费用提示 | 选择路线、提交任务 | 直接调模型 |
| 路由 | 规则快路径 → 本机检索 → Agent 任务 | 调规则解析 | 付费 |
| Agent 内核 | Mandate、ReAct 循环、步数/费用上限、续跑、observe | 调白名单工具 | 写项目数据（只能交提案） |
| 工具 | 时间轴读、检索、证据/字幕/OCR 读、付费视觉观察、提交提案、问人 | 读项目、经 Effect 付费 | 任意代码、Shell、SQL、FFmpeg 参数 |
| 领域校验 | `build_revision`、插入/替换校验、源时钟、父版本 | 判定合法与否 | I/O |
| 执行 | 现有修订保存、预览、渲染、发布包 | 写项目 | 绕过写锁 |
| Provider | DeepSeek（文本）、视觉、E5、ASR、OCR | 按授权调用 | 绕过预算锁和发送门 |

## 4. 架构决策合并

### 4.1 确定性快速路径

规则解析保留为第一道。E1：留出集 73 条，错编辑 0，快路径召回 25/33（0.758），非快路径 40/40 正确拒绝，p50 0.154 ms、最大 8.7 ms；全部请求中 34% 无需模型。漏掉的 8 条是改写说法（“第四个片段不要了”“交换第一个和最后一个镜头”“节奏太拖沓了”等）。提升召回的方案是 H-01：先用本机同义改写表，再考虑让模型只做“改写成规则句”，改写结果仍由规则解析判定，错编辑必须保持 0。

### 4.2 统一 Agent 运行时

Task/Step/Effect/Attention 四表，Mandate 冻结范围。E2 的 10 项检查：快路径不调模型；一次付费调用；发送前崩溃只发一次；发送后崩溃永不重发；结算后崩溃继续；Mandate 挡住未授权工具；超上限先问人；父版本过期变 unavailable；observe 不改项目；重复调用幂等。生产版用项目现有 `BudgetLedger.reserve/settle`（`application/budget.py:78,135`）做预留与结算，Effect 只负责“发了没有、结果在哪”。

### 4.3 ReAct 与 CodeAct

ReAct（R-01）适合“每步一个工具、观察后再决定”，与 Step 表一一对应，便于续跑和审计。CodeAct（R-02）在通用任务上效果更好，但需要沙箱，生成的代码会绕过修订校验和费用门。本项目选 ReAct；CodeAct 只在离线研究里与 ReAct 对照（H-07），不进生产。

### 4.4 DeepSeek

生产文本模型仍为 DeepSeek。端口抽象为一次 `complete(messages, tools) → tool_call | final_json`，加上模型、价格版本、参数和回执绑定。DeepSeek 的 function calling 稳定性（H-02）、长上下文中段遗忘（R-03）对多步任务的影响，必须在开发机用真实调用评测；本环境无法访问 DeepSeek。评测期间每次调用仍受 ¥1/视频、¥30/月自动额度约束，超出逐次询问。

### 4.5 State over Action

模型交“我要的最终镜头列表”，后端算差异并校验。好处：不再为每种新动作扩词表；同一校验器覆盖规则、模型和人工。限制：新来源镜头只能来自本任务的候选池；变速、调色等新表达要先有可预览、可保存、可渲染的领域表示（沿用 V2 结论）。历史动作回执保持可读（S-03）。

### 4.6 MCP

内部工具按 MCP 工具形状定义（name、description、inputSchema、annotations.readOnlyHint）。第一步只开只读 stdio 服务，让外部 Agent（Claude Code、Codex）能查询项目而不能改。E5 证明 stdlib 实现约 170 行即可，结果与进程内一致。可写工具、接入第三方 MCP 服务器属于后续决策，需要单独授权与威胁分析（S-06）。

## 5. 模块职责

| 模块（新增或改造） | 职责 | 依赖 |
| --- | --- | --- |
| `domain/agent.py`（新） | Mandate、Task/Step/Effect/Attention 值对象，`effect_id()`、`stage()`、Mandate 检查；无 I/O | 无 |
| `application/agent_kernel.py`（新） | `submit()`（先快路径）、ReAct 循环、`recover()`、observe/apply | domain、端口 |
| `application/agent_tools.py`（新） | 工具注册表与 JSON Schema；包装现有检索、证据、时间轴、提案、视觉观察 | 现有 application 服务 |
| `infrastructure/agent_store.py`（新） | SQLite 四表，WAL，`BEGIN IMMEDIATE`，schema 版本 | sqlite3 |
| `infrastructure/model_port.py`（新）+ DeepSeek 适配改造 | tools 调用、回执、价格版本；Fake 实现供测试 | httpx |
| `infrastructure/vector_matrix.py`（新） | float32 矩阵向量库（见检索 V3） | numpy |
| `cli/mcp_server.py`（新） | `gamingcreator mcp-serve` 只读 stdio | agent_tools 只读子集 |
| `ui/agent_jobs.py`（新） | `/api/agent/tasks`、任务详情、Attention 回答 | kernel |
| `ui/static/studio/agent.js`（新） | 任务步骤、费用、Attention 卡片；总览收件箱消费 Attention | hub.js |
| `ui/creation_reasoning_service.py`（缩减） | 单轮提案改为内核的一种工具/路线；历史回执读取保留 | kernel |

## 6. 技术选型依据

| 选择 | 依据 | 替代项与放弃原因 |
| --- | --- | --- |
| 自建小内核 + SQLite | 已有 SQLite、写锁、回执；E2 证明可行 | LangGraph 等：新状态模型与依赖，重复造持久化 |
| ReAct + JSON Schema 工具 | 每步可审计、可续跑；R-01 | CodeAct：需沙箱，绕过校验（R-02） |
| 最终状态提案 | 复用 `build_revision`；不扩词表 | 动作序列：每加一个动作改四处 |
| Effect 外发箱（sending/unknown） | 付费调用不能重复；E2 | 至少一次重试：可能重复扣费 |
| float32 矩阵 + numpy | E4：100k 条 37 ms；无新依赖（numpy 已在 retrieval extra） | FAISS/向量数据库（R-06）：<1M 条不需要；HNSW 召回非精确 |
| MCP 只读 stdio | 协议简单、E5 验证；可被外部 Agent 使用 | HTTP 直接暴露全部 UI 接口：权限面太大 |
| DeepSeek 保持生产 | 已有授权与预算；用户现行选择 | 多模型市场：暂缓 |

## 7. 代码改造路径（绞杀式）

1. **A1 内核骨架**：domain + store + kernel + Fake 模型；E2 的 10 项检查迁为 pytest。
2. **A2 只读工具 + observe**：包装检索/证据/时间轴；Studio 显示任务步骤；新导演只 observe。
3. **A3 真实模型评测**（开发机）：DeepSeek tools，20 条固定任务；达标才进 A4。
4. **A4 提案应用**：`proposal.submit` 接现有修订服务；Attention 回答；Ctrl+K 与创作助手接 Agent 路由。
5. **A5 付费视觉工具**：Effect 外发箱包 `BudgetLedger` 与发送门；崩溃矩阵测试。
6. **A6 MCP 只读服务**。
7. **A7 收口**：prompt 文件化与版本；`creation_reasoning_service` 中重复的单轮编排迁入内核；删除 spike 中已被正式代码替代的路径。

并行：检索 R0（矩阵向量库）与 A1–A2 互不依赖。

## 8. 研发优先级

- **P0**：A1、A2、R0、UI 补全（工单 UI-C*）、D-06 文档修正。
- **P1**：A3（需开发机和真实调用）、A4、R1（时序定位）、H-01 快路径召回。
- **P2**：A5、A6、R2/R3（动态感知、证据核验）、A7。
- **暂缓**：CodeAct、可写 MCP、ANN/向量数据库、多模型市场、自动发布。

## 9. 量化验收标准

| 项 | 指标 | 门槛 | 测量方式 |
| --- | --- | --- | --- |
| 快路径安全 | 错编辑数 | 0（≥150 条语料，其中 ≥50 条来自用户真实说法） | E1 脚本迁成测试 |
| 快路径召回 | 快路径指令识别率 | 基线 0.758；H-01 目标 ≥ 0.90 且错编辑仍为 0 | 同上 |
| 内核可靠性 | 崩溃矩阵 | 10/10；付费重复发送 0 | pytest |
| 续跑 | 1,000 步任务恢复时间 | ≤ 1 s | pytest 计时 |
| 真实模型 | 工具调用 JSON 合法率；越权工具次数 | ≥ 95%；0 | 开发机 20 任务 |
| 任务成本 | 单任务文本费用 | 中位数 ≤ ¥0.2，且不超 ¥1/视频 | 账本 |
| 提案校验 | 预览前经过 `build_revision` 的比例 | 100%；过期父版本 100% 变 unavailable | pytest |
| MCP | 与进程内结果一致；可写工具数 | 50 例全一致；0 | 回放测试 |
| 产品对照 | V2 A/C 对照：逐段画面支持、主动编辑时间、费用 | C 不差于 A，且主动编辑时间降 ≥ 30%（V1 目标 60% 维持为长期目标） | 真实素材人评 |
| UI 联通 | 有能力无界面入口的数量 | 0（暂列“仅命令行”的须有工单） | 总览能力地图 |

## 10. UI 联通（本轮已做）

- Studio 新增“总览”：按 8 个阶段列出 46 项能力、真实交付状态、打开位置；仅命令行的能力显示命令和对应工单（UI-C2/C3）。
- “需要你处理”收件箱和顶栏计数：无项目、分析失败、未分析录像、失败/中断任务。Agent 落地后接 Attention。
- Ctrl+K 命令面板：查找功能，或把一句话路由到本机规则（免费）、本机检索（免费）、AI 助手（预算内自动，超出先问），并把文字带入对应面板。
- 全新视觉系统；剪辑区无项目时给出入口；启动脚本默认打开 Studio，旧页面标为旧版。
