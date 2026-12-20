# Gaming Creator Agent

本地录像与创作需求 → 检索 → 剪辑 → 成片与发布包。先读 [STATUS.md](STATUS.md)，再读 [HANDOFF.md](HANDOFF.md)，用 `git status` 辨别已有改动。按本次需求定位代码，按需查下列资料。

## Delivery discipline

- 写按钮、提示、操作说明、交付汇报或生成口播前，读[给创作者写中文](docs/references/creator-language.md)。在实际页面核对按钮名和下一步，写口播先读前三秒。定稿逐字保留。提交时说明核对过的场景。

- 用用户能观察到的结果确定范围和验收。目标和权限清楚就直接做，普通实现细节选可逆方案。只有缺少会改变结果的决定、授权或不可替代的输入时才问。继续其余已授权工作。
- 先接通一条可用路径，复用现有实现。新增校验、重试、兼容层或抽象应能对应具体需求、可达的失败场景或受保护边界。内部已验证的同一份数据沿用结果。来源、版本、内容或信任边界改变时重新核对。
- 达到本次目标且已有相称证据就交付。只有出现新失败、相关改动或证据缺口才扩大检查。审查意见先核实影响，顺手优化和假设性的坏输入不延长本轮。实际遗留风险按需记技术债。
- [ADR-003](docs/design-docs/adr-003-full-product-delivery.md) 允许全部规划项开发。人评、外部联调和发行条件只限制相应结论与操作。实现、质量、发行分开记录，桩、模拟和工具就绪不能冒充交付。只有集成负责人凭对应验收证据将 `passes` 置为 true，未验收保持 false。Harness 工作不改产品状态或 `passes`。

## Testing

1. 选能判断结果的最小检查。文档查链接和受影响的约束。修复复现原问题，功能沿真实入口看结果。优先指定 pytest 节点或文件。小功能可合批，以 `./scripts/test-affected.ps1 -Base <起点> -ListOnly` 看选集，有必要再跑，已覆盖的行为不重跑。
2. 长检查用 `./scripts/quiet.ps1 pytest <节点>` 或 `./scripts/quiet.ps1 test-affected -Base <同一起点>`。一棵树只跑一个 pytest。只看摘要和相关失败，保留通过证据。用 `./scripts/quiet.ps1 retry <失败清单>` 按原失败条件复测，另测确实受影响处。空选集不算验证。用 `--lf` 须指定原失败缓存并带 `--last-failed-no-failures=none`，细节见[测试指南](docs/references/testing-guide.md)。
3. 仅用户明确要求才跑全量 `./scripts/verify.ps1` 或 `-Release`。分发前必须通过 Release。里程碑、合入、修复、恢复会话均不触发全量。同批再跑须另有明确指令，才可用 `-AllowRerun`。保留脚本门禁，不用新提交绕过。
4. 定向复验通过即可结束对应修复。分别报告定向、全量失败或中断，沿用原记录。既有失败隔离和验收口径见测试指南。

## 受保护的操作

- 仅用户指定素材可用视觉分析月预授权 ¥50，保留硬发送确认，见[接续示例](docs/references/long-analysis-reliability-guide.md)。创作文字 DeepSeek 同时在每月 ¥30、单视频 ¥1 内已授权自动调用，按 `application/ai_budget.py` 执行。任一超额逐次询问。语音仅本机。
- P038、P046–P051 已解冻。真实平台发布、支付、其他未获授权的付费调用各需明确许可。账本和证据不可改，不自动重付、重标。保留原片字节、源时钟、模型提供方、提示词与向量身份，未知费用保持未知。
- 密钥、录像、生成媒体、数据库不提交。遵守[缓存与媒体预算](docs/references/cache-maintenance-guide.md)，FFmpeg 命中 `-fs` 按失败处理。禁止回收模型、创作、原片、证据、账单、标签和活跃工作。
- 留在当前分支，不新建、切换或借工作树绕过。清理须用户点名保留和删除的引用。保留他人改动和未合并提交，不强推 main。

## 工程与分工

- Windows PowerShell，Python 前 `. ./scripts/env.ps1`，用 `python -B`。仅项目 `.tools/`、`.venv/`、`.cache/`，不全局安装，不移除工具链检查。临时脚本放 `.cache/scratch/`。写文件用编辑工具、单引号 here-string 或 Python。
- `src/gamingcreator/` 与 `tests/test_*.py`。遵循[架构](docs/design-docs/architecture.md)、[编码约定](docs/references/coding-standards.md)和[证据规则](docs/references/golden-principles.md)。领域层无 I/O。项目自产 JSON 默认版本和整文件哈希，优先复用 `infrastructure/local_files.py`。
- Codex 主动分派能节省上下文的独立工作或必要核验。简单或串行步骤直接做。仅内置 default/worker、`fork_turns="none"`、显式 `gpt-6.3-astra` 和档位，按[分工指南](docs/references/codex-agent-routing-guide.md)核实实际 turn_context 后再分派。不可用或不符即停派并报告，不换模型。
- 项目及个人 `.codex/agents/` 只读，报告额外文件。禁止加载、自建、复制、改动、恢复或移除角色，排除 `muyun-`。工具各用自己的入口。并行只读，当前树单写者。

## 记录与交付

- 范围查总方案 V3.0、[Phase 0](docs/product-specs/phase-0.md)、[功能清单](feature_list.json)。顺序查 [V3.1](docs/exec-plans/studio-roadmap-v3.1.md)。协作和交接查[工作流](docs/references/agent-workflow.md)。历史 progress、assignments 和归档默认不读、不追加。
- 一个能力或修复一次提交，附行为与验证。里程碑、会话结束或长任务前推送。状态和交接在里程碑或会话结束统一更新一次，只写变化。节点有变才按[看板指南](docs/references/progress-dashboard.md)更新源和生成物并同提交。
- 主指标取 [journeys](docs/exec-plans/journeys.json) 与 `python -B scripts/status.py`。仅指标变化时发产品进度，中文 ≤150 字附可打开产物。决定、授权、阻塞及时说明影响。需人工操作立即告知并更新[人工待办](docs/exec-plans/human-inputs.md)，同一事项不重复催。
