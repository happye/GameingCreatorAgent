# Codex 实施计划 V3

> 后续复验发现授权变化与双恢复者反例。实施前请对照 [V3.1 审核稿](studio-roadmap-v3.1.md)和[实测](studio-review-v3.1.md)。下文保留原工单编号和顺序，便于追溯。

2026-12-11 · 供用户转交 Codex。依据 [ADR-006](../design-docs/adr-006-agent-runtime.md)、[架构 V3](../design-docs/agent-architecture-v3.md)、[检索架构 V3](../design-docs/retrieval-architecture-v3.md)、[证据台账 V3](evidence-ledger-v3.md)。ADR-006 审核通过前，A 系列只做 A1（不改现有行为）。

## 分工

- **Codex**：后端、领域、检索、模型端口、MCP、HTTP API 与契约测试、文档修正。
- **Claude**：Studio 界面（工作台、总览、命令面板、各面板交互）。Codex 交付 API 时附接口说明与契约测试；界面由 Claude 接。若 Codex 必须改前端，只做最小接线并在工单里说明。

## 通用约束（摘自 AGENTS.md，必须遵守）

- 停在当前分支 main；不建分支；一项能力或修复一个提交，提交说明写行为与验证。
- domain 无 I/O；新函数 ≤ 80 行；Ruff + mypy；本地 JSON 只校验 schema 版本与整文件哈希；复用 `infrastructure/local_files.py`。
- 测试：只跑受影响测试（`./scripts/test-affected.ps1` 或指定文件，经 `./scripts/quiet.ps1`）。不主动跑完整 `verify.ps1`。
- 付费调用、真实发布、支付各自授权；账本、回执、证据不可变；不翻转 `passes` 或交付状态。DeepSeek 文本调用在 ¥1/视频、¥30/月内可自动，超出逐次询问。
- 涉及费用、持久化恢复、并发锁、身份、源时钟的工单（A1、A4、A5、R0）提交前由 code-quality-guard 审查；其他用 reviewer。

## 工单

### A1 Agent 内核骨架（P0，本机可做）

- 新增 `domain/agent.py`：Mandate（project、parent_version、tools、media_scope、paid_cap_cny、max_steps、mode）、Task/Step/Effect/Attention、`effect_id(tool, task_id, args)`（SHA-256 规范 JSON）、`stage(state)` 纯函数（顺序：person/answer > person/failed|blocked > person/review > done > working）。
- 新增 `infrastructure/agent_store.py`：四表 + schema 版本；WAL；写用 `BEGIN IMMEDIATE`；存放位置与项目写锁的关系在工单内说明（建议项目库内新表，经现有迁移机制）。
- 新增 `application/agent_kernel.py`：`submit()` 先调 `apply_timeline_command`，命中则返回规则预览且不建任务；否则建任务（内容哈希 id，重复提交幂等）；ReAct 循环按已存步数续跑；`recover()` 把 `sending` 改为 `unknown` 并建 Attention，保留预留，不重发。
- 模型端口 `infrastructure/model_port.py`：`complete(messages, tools) -> ToolCall | Final`；本单只实现脚本化 Fake。
- 测试 `tests/test_agent_kernel.py`：把 `scripts/spikes/e2_agent_runtime.py` 的 10 项检查迁成用例（快路径不调模型、一次付费、发送前/后/结算后崩溃、Mandate 拒绝、超上限先问、父版本过期、observe 不写、重复幂等）。
- 验收：10/10 通过；1,000 步任务 `recover()` ≤ 1 s；Ruff/mypy 通过；`tests/test_architecture.py` 通过。完成后删除 spike 中已被替代的内核代码，spike 的证据 JSON 保留。

### A2 只读工具与 observe（P0，依赖 A1）

- `application/agent_tools.py`：工具注册表，每个工具有 name、description、JSON Schema inputSchema、`read_only` 标记。首批：`timeline.read`、`search.clips`（复用现有检索服务）、`evidence.read`（语义时间线/ASR/OCR/已存观察，带源时间）、`person.ask`、`proposal.submit`（observe 模式只记 would_apply）。
- 参数先过 Schema，再过 Mandate（工具白名单、媒体范围），结果再过领域校验。
- HTTP：`POST /api/agent/tasks`（projectId、workId、parentVersion、text、mode）、`GET /api/agent/tasks/{id}`（步骤、Effect、Attention、stage）、`POST /api/agent/attention/{id}`（选项 id）。严格参数，未知字段拒绝。附 `docs/design-docs/agent-api.md` 接口说明。
- 验收：每个工具的契约测试（合法、越权、Schema 错误、越界媒体）；observe 任务不改项目文件（哈希前后一致）。

### A3 DeepSeek tools 评测（P1，开发机，依赖 A2）

- DeepSeek 适配实现 `complete(messages, tools)`，绑定模型、价格版本、参数、回执；沿用 BudgetLedger 与发送门。
- `scripts/eval-agent-tasks.py`：20 条固定任务（从证据台账 H-02 与 V2 A/C 对照取材），Fake 与真实各跑；输出 JSON 到 `docs/exec-plans/evidence/`。
- 验收（H-02）：合法工具调用 ≥ 95%；越权 0；单任务文本费用中位 ≤ ¥0.2；全部在 ¥1/视频内。未达标则写入 ADR-006 结论，不进入 A4。
- 阻塞：本编写环境屏蔽 DeepSeek，只能在开发机执行。

### A4 提案应用与 Attention（P1，依赖 A3 达标）

- `proposal.submit` 接收完整最终镜头列表，调用 `build_revision`；新来源镜头只能来自本任务候选池（检索结果或片段篮），走 `creation_insertions.py` / `creation_replacements.py` 已有校验；父版本已变 → `unavailable` + Attention。
- apply 模式通过现有修订保存路径落盘，保留写锁与回执。
- 现有单轮编辑请求作为内核的一条路线接入，历史 v2–v4 回执保持可读（回放测试）。
- 验收：提案 100% 经过修订校验；过期父版本 100% 拒绝；历史回执回放全部可读。

### A5 付费视觉工具经 Effect 外发（P2，依赖 A4）

- `vision.observe` 作为付费工具：发送前 `BudgetLedger.reserve`，Effect `pending → sending`，返回后 `settled` 并 `settle`；崩溃后 `unknown`，保留预留，Attention 让用户选“确认已付并重新读取 / 放弃”；不自动重发。
- 超过 Mandate 上限或月额度 → Attention，发送前停下。
- 验收：崩溃矩阵（发送前、发送后结算前、结算后）各 3 次重复，重复付费 0；账本与回执不可变测试。需 code-quality-guard 审查。

### A6 MCP 只读服务（P2，依赖 A2）

- `cli/mcp_server.py` + 子命令 `gamingcreator mcp-serve --project <path>`：stdio JSON-RPC，协议 2025-06-18；只暴露 `read_only` 工具，annotations.readOnlyHint=true；未知方法 -32601；工具错误以 `isError` 返回。
- 参考 `scripts/spikes/e5_mcp_bridge.py`（stdlib 实现，无新依赖）。
- 验收：50 条录制用例与进程内调用结果一致；可写工具数 0；Claude Code 或 Codex 作为客户端手动连通一次（记录在证据目录）。

### A7 prompt 文件化与收口（P2）

- 把代码内 prompt 迁到 `prompts/<name>/<version>.md`，运行时记录版本与哈希到回执；旧回执里的 prompt 身份保持可读。
- 内核接管后，删除 `ui/creation_reasoning_service.py` 中重复的单轮编排，只保留历史读取。
- 验收：prompt 回执可追溯；受影响 HTTP 测试通过。

### R0 矩阵向量库（P0，本机可做，与 A 系列并行）

- 新增 `infrastructure/vector_matrix.py`：每个嵌入空间 `vectors.f32`（N×384，行归一化）、`ids.json`、`manifest.json`（空间身份、schema 版本、N、整文件 SHA-256）；追加写；查询 `matrix @ q` + `argpartition`。
- `local_embeddings.py` 检索路径改为读矩阵；旧 JSON 缓存一次性只读迁移，原文件不删。
- 验收（H-09、D-02）：固定查询集排名与旧实现一致（分数差 ≤ 1e-5）；100k 条 p95 ≤ 100 ms；20k 条热检索 ≤ 0.5 s；`scripts/spikes/e4_vector_scale.py` 改为调用正式实现并重跑，结果入证据目录。需 code-quality-guard 审查（缓存持久化）。

### R1 时序定位（P1）

- 查询中的时间条件解析为结构化条件（绝对时间、开局/结尾、相对事件前后 N 秒）；规则优先，模型只做补充且输出结构化条件。
- 召回后按镜头切换、ASR 句界、事件边界细化起止。
- 标注模板 `docs/references/temporal-grounding-labels.md`；人工标注作为 human-inputs 项。
- 验收（H-03）：先出基线 R@1(IoU≥0.5) 与 IoU 均值；目标提升 ≥ 15 个百分点，由用户确认最终门槛。

### R2 动态感知（P2，开发机）

- FFmpeg 场景分数、音频能量峰、OCR 变化合成活跃度曲线，存为本机分析结果（带工具链版本）。
- 验收（H-04）：前 N 窗口覆盖 ≥ 90% 标注时刻且总时长 ≤ 30%；同召回付费帧数减少 ≥ 40%。

### R3 证据核验（P2）

- 方案镜头说法拆为条件，逐条链接证据；确定性检查优先；模型只看已检索证据。
- 验收：Phase 0 V2 对抗集误收率 ≤ 5%；方案镜头 100% 有证据链接或“手动选段”标记。

### F1 快路径召回（P1，本机可做）

- 扩充 `scripts/spikes/e1_fast_path.py` 语料为正式测试 `tests/test_fast_path_corpus.py`（≥150 条；≥50 条来自用户真实说法，需用户提供或从已有反馈中摘取）。
- 先加同义改写表（“不要了/删了”“交换…和…”“放慢一点”“剪到 X 秒”等）；模型改写成规则句作为可选第二步，规则解析仍做最终判定。
- 验收（H-01）：错编辑 0；召回 ≥ 0.90。

### UI-C2 / UI-C3 仅命令行能力的 API（P0）

- UI-C2：静态观察 import/search/prepare/dispatch/resume 五个命令的 HTTP 接口（复用 CLI 背后的服务，不让 UI 导入 CLI；`tests/test_architecture.py` 已禁止）。付费的 dispatch/resume 走现有授权与发送门。
- UI-C3：`inventory-sources` 的 HTTP 接口（只读）。
- 交付接口说明与契约测试；Studio 界面由 Claude 接入总览与素材箱。

### DOC-1 文档与门禁一致性（P0）

- D-06：已在 `architecture.md` 修正 `LlmProvider` 表述；`prompts/` 说明由 A7 落实。
- D-09：先盘点 domain 现有导入，再决定是否扩大 `tests/test_architecture.py` 的 I/O 禁令（如 `pathlib` 写操作、`os`、`shutil`、`urllib`），不能一次扩大导致大量改动；结论写进 tech-debt。
- D-05：在开发机确认进程重启后分析任务界面句柄是否可恢复；不能恢复则开工单（持久化到 stage_checkpoints 或 Agent 任务表）。

## 顺序与并行

1. 并行（≤ 3 个写入者，各自文件不重叠）：A1、R0、UI-C2/C3 API。
2. A2（依赖 A1），F1 可并行。
3. 开发机：A3、R1 基线、D-05 核对。
4. A4（依赖 A3 达标）→ A5；A6 可在 A2 后任意时点。
5. R2、R3、A7。

每批 2–4 项后跑 `test-affected -Base <批次起点>`；里程碑处更新 STATUS/HANDOFF 与证据台账（H 项通过或失败都要写）。
