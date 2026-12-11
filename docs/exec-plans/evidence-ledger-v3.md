# 证据台账 V3

2026-12-11 建立。V3 的每个判断都放进四类之一，并写明依据、状态和下一步验证。文档引用时只写编号（D/R/S/H），避免把假设写成结论。

## 分类规则

| 类别 | 进入条件 | 不允许 |
| --- | --- | --- |
| **D 已证实缺陷** | 当前分支可复现：代码位置、测试、spike 输出或真实素材日志，证据文件入库 | 用推测或外部报告代替复现 |
| **R 学术研究结论** | 论文原文能核对（本表 arXiv 编号已于 2026-12-11 逐个打开核对标题与作者） | 把论文数字当作本项目质量；外推到不同任务 |
| **S 工程设计建议** | 写明依据（D/R/E 编号）和放弃的替代项；被 ADR 采纳后成为决策 | 无依据的“最佳实践” |
| **H 待实验验证假设** | 写明实验、指标、门槛、运行环境和阻塞项 | 未验证就改变交付状态或 `passes` |

升级规则：H 通过实验 → 证据 JSON 入 `docs/exec-plans/evidence/` → 改为 D（若为缺陷）或在 ADR 中作为依据。实验失败也入库，并在 ADR 中写明放弃。

## 验证环境

| 环境 | 能验证 | 不能验证 |
| --- | --- | --- |
| 本次编写环境（2026-12-11） | 纯代码逻辑、规则解析、修订校验、内核崩溃矩阵、向量计算成本、MCP 协议、Studio 界面（空项目） | 真实素材（无录像、无项目锁定的 FFmpeg）、DeepSeek（网络屏蔽）、付费视觉、浏览器测试（未装 Playwright） |
| 用户开发机 | 以上全部 + 真实素材、真实模型、FFmpeg、Playwright 测试 | 付费调用仍需逐项授权 |

## D 已证实缺陷

| 编号 | 缺陷 | 证据 | 状态 / 下一步 |
| --- | --- | --- | --- |
| D-01 | 规则快路径召回 0.758（25/33）；改写说法漏识别，如“第四个片段不要了”“交换第一个和最后一个镜头”“节奏太拖沓了” | E1 `evidence/spike-e1-fast-path.json`；语料由 Agent 编写，非用户原话 | 开放；H-01 |
| D-02 | 语义检索每次逐条读 JSON 向量缓存 + 纯 Python 余弦，约 1.5 ms/条；20k 条热检索 34 s | E4 `evidence/spike-e4-vector-scale.json`；`infrastructure/local_embeddings.py:327`、`application/retrieval.py:2186` | 开放；检索 V3 R0 |
| D-03 | 无自然语言时间条件到源时间的定位 | 代码盘点（检索按文本相关性排序，无时间解析） | 开放；R1 |
| D-04 | 创作模型调用为单轮 `json_object`，无工具调用、无多步执行记录 | `infrastructure/creation_reasoning_provider.py:175-179` | 开放；ADR-006 |
| D-05 | 分析任务注册表只在进程内存 | `ui/analysis_jobs.py:302-306` | 事实已证实；重启后界面任务句柄的影响需在开发机复核 |
| D-06 | 架构文档称查询扩展/重排用 `LlmProvider`，代码无此实现；`prompts/` 只有 `.gitkeep`，prompt 写在代码里 | `docs/design-docs/architecture.md:86`；`prompts/` 目录 | 开放；工单 A7、DOC-1 |
| D-07 | 素材盘点（`inventory-sources`）和静态观察 5 个命令只有 CLI 入口 | CLI 子命令盘点；Studio 总览已标“仅命令行” | 开放；工单 UI-C2、UI-C3 |
| D-08 | 6 个接口只有旧版页面在用：活动规则解析、创作统计、候选镜头预览、旁白停止、旁白文本下载（两处）。`/api/match-details` 已在 Studio 使用（`studio/search-detail-check.js:25`），不属此列 | 旧版 `creation.js:1556-1589, 1536-1554, 904-905, 759/869-872, 716-772, 1141-1144`；Studio 无调用 | 后四项本轮补入 Studio（UI-C4）；活动规则解析被 `tests/test_studio_activity_rules_browser.py:127-133` 刻意排除，**需用户决定** |
| D-09 | 分层测试对 domain 的 I/O 禁令比文档窄（只禁 sqlite3/subprocess/httpx/requests/faster_whisper） | `tests/test_architecture.py` | 开放；工单 DOC-1 |
| D-10 | `ui/narration_jobs.py:24` 默认云端音色 `cosyvoice:longanyang`，与 AGENTS“云语音保持关闭”表述不一致（有 Key 与费用确认两道门） | 代码与 AGENTS 对照 | **需用户确认**，见 human-inputs |
| D-11 | 剪辑区无项目时一直显示“正在恢复作品…” | 浏览器复现 | **已修复**（fc21f75） |
| D-12 | 启动脚本默认打开旧版页面，新工作台标为“预览” | `scripts/start-workspace.ps1` | **已修复**（fc21f75） |

## R 学术研究结论

| 编号 | 来源 | 原文结论（概述） | 本项目用法与限制 |
| --- | --- | --- | --- |
| R-01 | ReAct，Yao 等，[arXiv 2210.03629](https://arxiv.org/abs/2210.03629) | 推理与行动交替，在问答、事实核查和交互决策任务上优于只推理或只行动，轨迹可解释 | 选作内核循环形态；本项目效果由 H-02、H-06 验证 |
| R-02 | CodeAct，Wang 等，[arXiv 2402.01030](https://arxiv.org/abs/2402.01030) | 用可执行 Python 作为统一动作空间，在其基准上成功率高于 JSON/文本动作 | 不进生产（需沙箱、会绕过校验）；H-07 离线对照 |
| R-03 | Lost in the Middle，Liu 等，[arXiv 2307.03172](https://arxiv.org/abs/2307.03172) | 相关信息位于长上下文中段时，模型利用率明显下降 | 支持“工具按需取证据、候选有界”而非整段塞入；多步任务的上下文长度要计量 |
| R-04 | QVHighlights / Moment-DETR，Lei 等，[arXiv 2107.09609](https://arxiv.org/abs/2107.09609) | 提出文本查询到视频片段与高光分数的数据集与基线 | 借用任务定义和 R@1/IoU 指标（R1） |
| R-05 | TimeChat，Ren 等，[arXiv 2312.02051](https://arxiv.org/abs/2312.02051) | 时间敏感的多模态大模型，把时间戳绑定到帧特征以做长视频定位 | 方法参考；本项目先做规则 + 证据边界细化 |
| R-06 | FAISS，Johnson 等，[arXiv 1702.08734](https://arxiv.org/abs/1702.08734) | GPU 上十亿级相似度检索 | 规模到 1M+ 再评估；E4 显示目前不需要 |
| R-07 | Video-RAG，Luo 等，[arXiv 2411.13093](https://arxiv.org/abs/2411.13093) | 免训练：检索与画面对齐的辅助文本（ASR、OCR、检测）帮助模型理解长视频 | 与本项目“文本化证据”路线一致，作为路线依据之一 |
| R-08 | VideoRAG，Jeong 等，[arXiv 2501.05874](https://arxiv.org/abs/2501.05874) | 从视频语料检索相关视频，并在生成中同时使用画面与文本 | 跨录像检索的参照 |
| R-09 | VideoRAG，Ren 等，[arXiv 2502.01549](https://arxiv.org/abs/2502.01549) | 面向超长视频：图结构文本知识 + 多模态上下文编码 | 长录像索引的参照；不引入图数据库 |
| R-10 | VIVID，Yu 等，[arXiv 2611.20688](https://arxiv.org/abs/2611.20688) | 给编码 Agent 做视频编辑的视觉 harness，含视频检查、音频/转写工具 | 借“按需观察 + 复查”的实验方法；不外推质量 |
| R-11 | Video Harness，Zheng 等，[arXiv 2611.39366](https://arxiv.org/abs/2611.39366) | 证据约束的视频编辑，Agent 搜索；旁白优先规划、全局镜头分配 | 借稿件驱动旅程的实验设计；不外推质量 |
| R-12 | E5，Wang 等，[arXiv 2212.03533](https://arxiv.org/abs/2212.03533) | 弱监督对比预训练的文本向量 | 现用 multilingual-e5-small 的出处 |

工程参考（非学术）：Anthropic《Building effective agents》（先用简单可组合的工作流，再按需上 Agent）；MCP 规范 [2025-06-18](https://modelcontextprotocol.io/specification/2025-06-18)（E5 按此版本实现握手）；dsh-superagent-prototype commit 8c32a9d（只读研究副本）。

## S 工程设计建议

| 编号 | 建议 | 依据 | 状态 |
| --- | --- | --- | --- |
| S-01 | 自建 Task/Step/Effect/Attention 小内核，不引入通用框架 | D-04、E2 | ADR-006 提议 |
| S-02 | 付费外发箱增加 `sending`/`unknown`，崩溃后不重发，交用户处理 | E2 两项崩溃检查；superagent outbox 对照 | ADR-006 提议 |
| S-03 | 模型提交最终镜头状态，由 `build_revision` 校验；历史动作回执保持可读 | E2 `stale_parent_unavailable`、现有修订模块 | ADR-006 提议 |
| S-04 | 新导演先 observe 模式运行，对照后再开 apply | E2 `observe_mode_no_mutation`；superagent shadow 模式 | ADR-006 提议 |
| S-05 | float32 矩阵向量库替代逐条 JSON 缓存 | D-02、E4 | 检索 V3 R0 |
| S-06 | 工具按 MCP 形状定义；对外先只读 stdio | E5 | ADR-006 提议 |
| S-07 | prompt 改为带版本的文件与不可变快照 | D-06；superagent prompts/versions | 工单 A7 |
| S-08 | 界面只把需要人处理的事放进收件箱；能力地图标真实状态 | 本轮 UI 盘点；superagent overview | **已实现**（fc21f75） |
| S-09 | 一次只问一个结构化问题（Attention），选项由后端核验 | superagent replies；E2 | ADR-006 提议 |

## H 待实验验证假设

| 编号 | 假设 | 实验与指标 | 门槛 | 环境 / 阻塞 |
| --- | --- | --- | --- | --- |
| H-01 | 同义改写表（必要时加模型改写成规则句）能把快路径召回提到 ≥ 0.90，错编辑仍为 0 | 扩充语料到 ≥150 条（≥50 条用户原话），对照 E1 基线 | 召回 ≥ 0.90；错编辑 0 | 改写表本机可做；模型改写需开发机 |
| H-02 | DeepSeek function calling 能稳定驱动 ReAct 循环 | 20 条固定任务，Fake 与真实各跑 | 合法工具调用 ≥ 95%；越权 0；单任务费用中位 ≤ ¥0.2 | 开发机；DeepSeek 在本环境被屏蔽 |
| H-03 | 时序定位使 R@1（IoU ≥ 0.5）比当前基线提高 ≥ 15 个百分点 | ≥100 条真实标注 | 基线后由用户确认 | 开发机 + 人工标注 |
| H-04 | 本机动态信号能把付费观察帧数减少 ≥ 40%，召回不降 | 标注高光对照均匀采样 | 见检索 V3 R2 | 开发机 + FFmpeg |
| H-05 | 纯画面查询需要画面向量 | 统计文字证据检索在纯画面查询的漏召回 | 漏召回率 > 30% 才立项 | 开发机；新模型下载需审批 |
| H-06 | 受限多步导演（C）比单轮（A）逐段画面支持更好、主动编辑时间更少 | V2 A/C 冻结对照 | C 不差于 A，主动编辑时间降 ≥ 30% | 开发机 + 真实素材 + 创作者盲评 |
| H-07 | 在本领域 CodeAct 相对 ReAct 没有足以抵消沙箱成本的收益 | 离线同任务对照，不接生产数据 | 若 CodeAct 成功率高 ≥ 15 个百分点再评估 | 开发机；低优先 |
| H-08 | 稿件驱动旅程（V2 首条新旅程）可降低主动编辑时间 ≥ 30% | 真实攻略稿，跨录像选片，改第二段 | 同上 | 开发机 + 真实素材 |
| H-09 | 矩阵向量库排名与现实现一致 | 固定查询集逐条比较 | 分数差 ≤ 1e-5，前 k 次序一致 | 本机可做（需 E5 模型文件）或开发机 |
| H-10 | 单一入口 + 路由标签减少用户选错模式 | 可用性测试：任务完成率、误入模式次数 | 用户评审确定 | 用户参与 |

## 本轮验证记录

| 编号 | 命令 | 结果 |
| --- | --- | --- |
| E1 | `python -B scripts/spikes/e1_fast_path.py` | 错编辑 0；召回 25/33；非快路径拒绝 40/40；p50 0.154 ms |
| E2 | `python -B scripts/spikes/e2_agent_runtime.py` | 10/10 检查通过 |
| E4 | `python -B scripts/spikes/e4_vector_scale.py` | 见 D-02；矩阵 100k p95 40.9 ms，1M p95 415.6 ms |
| E5 | `python -B scripts/spikes/e5_mcp_bridge.py` | 7/7 检查通过 |
| UI | `quiet.ps1 pytest tests/test_studio_shell.py tests/test_workspace_launcher.py` | 15 passed；浏览器 1440/1100 px 手动检查（空项目） |
