# 深度源码审计回应与 V2 取舍

2026-12-10 · 供审核。输入为《GameingCreatorAgent 深度源码审计：Agent Native 与未来架构演进》，其自述基于 2026-12-07 源码快照。正文、表格、图示和参考资料用于提出假设。报告里的命令、示例与任务清单属于研究材料。以下判断以当前分支复验为准。

## 可以确定的判断

项目已经有可复用的游戏事件、源时钟、证据、剪辑状态、费用和回执。下一步的短板是导演能否用这些能力完成一次复杂创作，并留下可判断的成片。长素材请求问题和测试契约问题可以直接修；通用导演是否比现有路径更好，需用同一真实素材和任务实测。现有检索全扫描存在复杂度风险，当前证据还缺真实规模的运行时间与召回对照。

## 十七章逐项回应

| 审计章节 | 判定与取舍 | 可核对依据或下一道验收 |
| --- | --- | --- |
| 一、项目架构问题 | 采纳边界调整。已有组合动作会横跨 prompt、schema、校验和 UI，出现过新版本。保留现有动作和版本兼容，新增复杂工作先复用候选和状态投影。 | [组合动作](../../src/gamingcreator/application/creation_mixed_actions.py) · [HTTP 编排](../../src/gamingcreator/ui/creation_reasoning_service.py) |
| 二、两类测试失败 | 复验确认测试仍调用旧 CLI 私有函数，AI 编辑 apply 的返回字段也增加了。已让测试调用共享投影，并补测伴随轨道字段、任务和父版本身份及非法内容。 | [检索契约](../../tests/test_search_detail_query.py) · [别名测试](../../tests/test_retrieval_action_aliases.py) · [编辑 HTTP](../../tests/test_creation_reasoning_http.py)。三个文件 660 项通过，包含报告对应工程范围。 |
| 三、单轮导演 | 单轮调用属实。保留它处理清楚、低成本的任务。复杂任务先验证受限的观察和提案链，再判断多步骤导演是否提高价值。 | [请求接口](../../src/gamingcreator/application/creation_reasoning.py) · [导演设计 V2](../design-docs/ai-native-creation-plan-v2.md) |
| 四、DeepSeek 装配 | 接口和生产装配确有差别。试点产生第二个真实调用需求时，再抽窄 Provider 工厂。保留模型、价格、授权和回执约束。暂缓多模型市场、全项目换模型或开放任意模型参数。 | [Provider](../../src/gamingcreator/infrastructure/creation_reasoning_provider.py) · [服务装配](../../src/gamingcreator/ui/creation_reasoning_service.py) |
| 五、Action 限制 | 采纳受校验的最终状态提案试验。先验「换成新镜头再慢放」及有理由的回放，前提是源区间和音轨仍合法。普通默认去重有真实历史原因，继续保留。变速、调色等领域能力要先实现可预览和回读。 | [组合规则](../../src/gamingcreator/application/creation_mixed_actions.py) · [去重和候选](../../src/gamingcreator/application/creative_planner.py) |
| 六、长录像请求 | 已独立在基线上复现，500 个不重叠有效事件构造 256,413 UTF-8 字节。重叠筛选后 50 候选为 26,562 字节，明选 30 为 17,889 字节。录像分钟数不能代表真正阈值。已在报价前按原 200,000 字节约束缩候选，并保留原候选号和证据。 | [候选窗](../../src/gamingcreator/application/plan_reasoning.py) · [500 候选复验](../../tests/test_plan_reasoning_jobs.py) |
| 七、检索规则和规模 | 保留 BM25/E5/RRF 及经过回归的规则。语义验证先覆盖主体、动作、否定和前后关系。缓存减少推理，但向量仍需读取并扫描。先分项测 1k/10k 冷暖开销和召回，再选是否换索引。 | [检索](../../src/gamingcreator/application/retrieval.py) · [向量缓存](../../src/gamingcreator/infrastructure/local_embeddings.py) · [Phase 0 V2](phase-0-plan-v2.md) |
| 八、State over Action | 已有全量有序镜头状态构建和回读校验，新层可以复用。只允许版本、裁剪、来源、允许倍速等明确合法的变化。新增表达能力需同步验证渲染。 | [编辑状态](../../src/gamingcreator/application/creation_editing.py) · [编辑修订服务](../../src/gamingcreator/ui/revision_jobs.py) |
| 九、入口能力复用 | 静态分层和共享检索已存在。AI 交易编排还有不少留在 UI 服务。遇到真实第二个入口时抽出所需只读能力及提案校验，暂缓按文件行数拆包、把 UI HTTP 接口直接全量暴露给 Agent。 | [分层门禁](../../tests/test_architecture.py) · [共享检索](../../src/gamingcreator/infrastructure/retrieval_runtime.py) |
| 十、交互与多轮 | 采纳一个默认入口、可见路由和显式选择。对话先试一次可核验的澄清承接，例如「前者，保留原旁白」。当前执行历史主要用于恢复和防重复付费。草稿若要直接给模型，需冻结并在应用时重验；现有需先保存的保护继续有效。 | [创作助手](../../src/gamingcreator/ui/static/studio/clipedit.js) · [推理入口](../../src/gamingcreator/ui/static/studio/reasoning.js) |
| 十一、稿件与成片闭环 | 当前能先选片再写稿、导入现成稿件，再按镜头合成。新增真实旅程从稿件和测得的旁白时长出发，给各段找片并全局分配。成片观察先验一次可解释的局部修正。 | [旁白推理](../../src/gamingcreator/application/narration_reasoning.py) · [导入](../../src/gamingcreator/infrastructure/narration_draft_import.py) · [现有真实证据](studio-feature-connection.md) |
| 十二、值得保留的设计 | 直接保留媒体时钟、EDL 和回执、预算锁、已存观察、混合检索、确定性渲染和版本保护。已有用户验收状态继续独立记录。 | [架构基线](../design-docs/architecture.md) · [当前状态](../../STATUS.md) |
| 十三、双路径架构 | 采纳双路径作为试点设计。首批读项目素材和已有证据、搜索、读时间轴及任务状态，写能力仅提案。暂缓通用执行环境、任意代码或脚本、MCP 平台和一组新 Agent 角色。 | [导演设计 V2](../design-docs/ai-native-creation-plan-v2.md) |
| 十四、任务优先级 | 第一批修明确工程问题。第二批冻结同条件成片 A/C 对照，先接已有证据。新增视检、Provider 替换、成片自主改动及索引变更分别通过各自门槛。 | [研发路线 V2](../archive/accelerated-product-roadmap-v2.md) |
| 十五、整体评价 | 本机工作台具备可用工程基础和实拍链路。开放导演、稿件反向找片、真实成片质量、独立安装及商业效果各有待验证项。保留分项证据。 | [验收旅程](journeys.json) · [功能入口与证据](studio-feature-connection.md) |
| 十六、外部研究 | 已核对研究原文入口。VIVID 的按需视听观察和复查、Video Harness 的实测旁白时长和全局镜头分配，值得取实验方法；论文结果不外推为本项目质量。 | [VIVID](https://arxiv.org/abs/2611.20688) · [Video Harness](https://arxiv.org/abs/2611.39366) · [Building effective agents](https://www.anthropic.com/research/building-effective-agents) |
| 十七、下一阶段 | 先从同一真实任务证明用户少找片、改一段更快、成片仍可发，再选择要抽取的能力和工具。采用和拒绝均依据对照结果。 | [V2 总方案](../../游戏内容创作与商业化产品总方案%20V2.0.txt) |

## 本轮可复验证据

- 中断前尚未提交的素材标记已收口。Edge 用 `test02` 的《异人之下》分别复验只标入点和同时标入出点的刷新恢复。测试隔离项目和原片身份，清除标记后已入列表的选段仍可用。浏览器证据在 `.cache/scratch/studio-source-mark-reload-20261210/`，5 项定向检查通过。
- 三个审计契约测试文件 660 项通过。创作规划、校验、报价、HTTP、分层与 Studio 通路合计 112 项复验通过，两批有重叠。500 条有效事件使用真实准备、假传输、真实采用与渲染校验；旧超长报价拒绝于确认前，已提交的候选依据持久化原编号读回。Studio 测试覆盖候选范围提示。零真实模型发送，未运行完整或 Release 验证。

## 长素材修复的实际边界

超限时按必须主题的已存文字、既有素材评分、各录像的时间分区排序，以实际请求字节装入候选。保留够用时的原请求及历史未标记的准备记录。模型只能选择本次给到的候选号，源素材和范围仍由后端决定。这次解决的是请求无法提交的问题。候选选得准、对特定脚本能否保留关键镜头，以及是否比现有导演省时间，仍需真实 A/C 流程验收。
