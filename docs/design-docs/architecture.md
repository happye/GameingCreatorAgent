# Phase 0 架构基线 v2

当前扩展：按[ADR-003](adr-003-full-product-delivery.md)增加Brief→Plan→EDL→Render→发布包主线，四层及旧分析证据保持；待人评不阻断实现。

V3 提议（2026-12-11，待审核）：创作 Agent 运行时见[ADR-006](adr-006-agent-runtime.md)与[架构 V3](agent-architecture-v3.md)，检索升级见[检索架构 V3](retrieval-architecture-v3.md)。审核通过前，本文件描述的仍是现行实现。

作品身份由 `CreationWorkStore` 在 `.cache/workspace/creations/works` 保存不可变记录及整体hash，与素材项目及job分开。显式创建的requestId同时作为workId，跨重试幂等；根plan可引用同项目work，派生任务沿完整性已核的父链继承。新prepared冻结work或legacy根预算键；历史消费不随后续链变化改归属，旧无冻结记录坏链计入全局未知项。月额度仍共享，旧账本不回写。

Studio通过 `POST /api/creation/works`（严格projectId/requestId）创建，`GET /api/creation/works?projectId=...`发现，`GET /api/creation/works/<workId>?projectId=...`核对记录，`GET /api/creation/work-scope?projectId=...&jobId=...`恢复真实任务所属作品。查询不隐式创建。浏览器按作品隔离草稿/最近任务/待恢复brief；打开任务的导航意图消费一次，切换后的旧回调不能覆盖新作品。详情见[作品预算合同](../exec-plans/sprint-work-budget-identity.md)。

剪辑本机快照v3沿用项目/作品/父job/方案存储键和整体hash，记录镜头、字幕、混音、旁白选择、候选清单与替换操作及图层选择，不保存播放URL/文件路径。显式恢复沿现有draft-restore-preview只读重验父链、候选清单及资产回执，再原子应用；无效输入保留上次快照。v1/v2读取不迁写，下一次有效编辑才升级。此快照不是完整工程操作日志；详见[v3合同](../exec-plans/sprint-draft-replacements-overlays.md)。

独立静态声明新增Domain静态类型→Application身份／纯AND与Store port→Infrastructure严格codec／独立SQLite→CLI装配。原TimelineStore只读且保留Completed／完整性门，新库不承担旧费用／动作事件；原导入／检索真实新进程闭环已验证。新增单注册帧自动生成层采用独立Provider、显式局部parts、专属授权账本与attempt持久化，发送前planned、恢复仅补本地发布；当前验证见[生成sprint](../archive/sprints/sprint-static-observation-generation.md)。见[静态设计](static-observation-index-spec.md)与[生成设计](static-observation-generation-spec.md)。四层方向、ADR-001／002与原数据资产不变。

长录像新增显式`analyze --resume --window-failure-policy isolate-schema-v1`操作策略，只改变窗口失败后的调度；原run/config/pipeline/模型/提示词/媒体及账本保持。`policy-isolate-schema-v1`检查点将策略版本与run/source/config/pipeline SHA关联，恢复必须显式选择相同策略。Application从持久调用核对图片、请求／模型／提示词和已知费用，仅白名单内容拒绝可跳过，整窗仍失败；成功与已拒绝付费窗口不重发。预算／认证／存储／身份／费用不确定问题继续停止，使用原writer锁。`analysis_coverage.json`记录预期全部窗口的完成、拒绝及未执行源范围；有缺口仍非Completed，不进入正式检索／验收绑定。Provider结构错误新增有界白名单边界投影及响应SHA／大小，不保存原始响应／任意正文。合同及离线证据见[长录像可靠性sprint](../archive/sprints/sprint-long-analysis-reliability.md)，真实理解／人工U10仍未验证。

明确JSON的新v5独立Provider复用v4 payload构造、temporal settings及解码器，注入预期身份后严格解析；只有提示词／请求身份变化，原v4 PROMPT／SHA／canonical保持。公开精确读取与CLI支持v5，默认v2；detail-temporal-json-v1仅开启页面新版本选项。旧数据不能借用／重标为v5，缺结果仍unverified；冻结工具--profile v5只生成具体新提案，不发送或预留预算。2026-10-11两次已授权真实尝试已结束，一份发布、一份结构拒绝，真人判断仍未完成；见[真实试验报告](../archive/reports-2026-10/report-2026-10-11-detail-json-pilot.md)。

已有细节当前采用saved-detail-text-v3：基础原文档与准确shot／actor／环境组分别参与BM25及E5，按原事件每分量最大分数、RRF一次；不追加合并的跨人物属性到原文档。保存lexicalDetailFacetId及semanticDetailFacetId，两组可能不同，不形成同actor／同part AND结论。纯Application v3投影、scope身份及侧车来源复核保持；旧v1／v2按原version重建并精确比对，原facts／证据／时钟与未选细节默认行为不变。当前证据见[分组任务](../archive/sprints/sprint-saved-detail-grouped-ranking.md)。下方文字v2机制为兼容历史。

准确已有细节检索由纯Application `detail_retrieval`调用注入reader，复核原RefinementRequest／payload／投影并产生固定双语observed文字、带镜头／主体／部件／帧的依据及全语料SHA。新saved-detail-text-v2还按shot／actor分组、环境独立形成SemanticFacet，绑定原属性索引及候选身份；`retrieval.search_timelines`可选`RetrievalSupplement`增排名文字和scope版本，基础及各组相似度按原事件取最大，RRF每事件每分量一次，原facts／时钟／证据不变。margin按原facts＋补充文字区分。Infrastructure准确只读sidecar供CLI组合，原SQLite／旧默认检索保持。保存文件附detailRetrieval／逐候选detailSearchEvidence／实际semanticDetailFacetId；核对按原version和profile重建语料并精确对照，v1仍按原投影，变化或外来组拒绝。v4／v5消费通过结构与证据校验的actor／ownership，uncertain／同部件互斥冲突不索引；20,000组及有界文字先于模型拒绝，不称同actor AND或质量通过。见[指南](../references/saved-detail-retrieval-guide.md)。

已有细节联合排名的文档入口合同还核对retrievalVersion与detailRetrieval配对、支持profile、完整来源、计数、属性／facet身份及规范摘要；v1/v2/v3及无细节结果均须保存读回兼容。Infrastructure读取先核result／receipt原字节绑定，再走Application文档合同；回放继续按准确已保存语料复核，不重新调用模型。普通SHA摘要只证自洽，不认证恶意重算。见[兼容交付报告](../archive/reports-2026-10/report-2026-10-22-dsh-project-detail-manifest.md)。

保存排名的条件依据由纯Application `search_detail_query`复用TimelineStore、retrieval纯来源投影`candidate_sources`与准确已保存结果回调；读取原`project-search-v1`内容并核对来源／区间／事实／证据后，对全部原候选补状态，不重排、筛掉未知或重新检索。CLI只读原文件SHA回执和SQLite，POST再绑定规范内容摘要；语音候选不进入视觉matcher，最多100来源／100候选／8MiB。原搜索响应只增摘要，原文件保持。页面独立保留依据及原排名，换条件／profile／查询清除、跨源回看保持。见[候选指南](../references/search-detail-evidence-guide.md)。

工作台检索诊断由纯Application `retrieval_diagnostics`投影已有InspectionView；UI/service附加十个固定位置，静态页面负责显示、当前查询身份核对、下载和原区间预览。投影不重排、不调用模型、不评分，检索保存仍走已有execute_search。没有人工标签时质量字段为空；正式计分继续由benchmark处理。使用步骤见[检索诊断指南](../references/retrieval-diagnostics-guide.md)。

静态页面提供临时“前后各1秒回看”：根据当前有效行与已校验media.durationUs计算源时钟范围，复用源视频seek／结束暂停，不生成新Candidate或修改行对象。原区间播放、选片篮／导出与证据引用保持；拖动时间条释放临时停止点，切项目／run或丢失选择时禁用。回看显示实际范围，仅本地媒体读取，无新API／Provider／检索记录。

状态：2026-10-03 实施基线，按用户解除语言限制的补充采用 Python；性能和检索质量仍待实测。依据原方案 §15–20、49–56、69–71；详见 [语言决策](./adr-001-phase-0-language.md)、[审查报告](../archive/history/reverse-review-2026-10-03.md) 与 [工程合同](./phase-0-engineering-spec.md)。

## 包结构与依赖

多素材条件核对由纯Application `project_detail_query`消费TimelineStore及已保存结果回调，加载不同Completed源后扫描全部事件，再筛选分页。CLI只读组合SQLite与`match_refinement(save=False)`，UI同源有界POST复用；scope绑定条件／profile／源配置，全结果snapshot防止跨更新分页。100任务／20,000事件与8MiB页上限明确拒绝，不粗检索截断、合并跨源实体、调用Provider或写SQL／侧车。页面原来源加载后按timeline事件身份回看。见[条件指南](../references/project-detail-query-guide.md)。

分析前参考标注由纯Application `benchmark_reference_review`绑定实际媒体身份／源时钟与事前plan，固定来源与查询，仅允许人工参考和人工元数据变化；导入复核实际源后转回既有benchmark-plan-v1。UI生成独立file页面，hash限定脚本CSP／禁止外部连接，只播放原录像和编辑参考，不读模型输出；特殊源时钟禁自动取时。公开脚本组合本地FFmpeg探测、既有有界读取／独占新目录／最后SHA回执，导出仍待原freeze，不增加HTTP／SQL／Provider。保存声明不认证人评或独立性；使用见[原片标注指南](../references/benchmark-reference-review-guide.md)。

其前置登记通过Application `benchmark_plan_draft`保存允许未知值的benchmark-plan-draft-v1，完成后用原loads_plan复核并转旧plan，人工参考空／确认false。已有人评元数据或事件的旧计划拒绝转登记草稿，不静默清判断。UI独立file表单只编辑来源／查询，hash限定脚本、禁止外部连接；脚本有界读取／规范输入相对路径／独占发布，不probe或读媒体／项目，也不增加HTTP／SQL／模型。登记仅格式有效，实际来源由后续原片入口核验。见[登记指南](../references/benchmark-plan-editor-guide.md)。

跨素材检索通过Application `search_timelines`把明确选择的Completed来源合为联合语料，复用原BM25／E5／RRF内核。内部文档按runId区分、候选仍用原run／原文档身份；去重先核对media，来源SHA重复拒绝。CLI `search-project`只读核验SQLite，再组合本地embedding；新Infrastructure `project_search_files`发布独立版本结果及最后SHA回执，不扩展SQL、不改旧单run检索或benchmark。UI有界同源POST复用同一组合，保持联合结果独立；原来源空查询inspect核对media／SHA／duration／config，再提供注册原片／证据与按run独立篮，不使用结果本地路径服务字节。公开脚本及页面边界见[联合检索指南](../references/project-retrieval-guide.md)。

多素材离线准备由纯Application `media_batch`顺序复用`prepare_media`、原MediaProcessor／TimelineStore；CLI只组合FFmpeg与SQLite。Infrastructure `media_batch_files`在项目内冻结原输入／配置、预先分配的runId和SHA回执，批次状态原子替换、进程锁排除并发写；没有新SQL／HTTP／Provider合同。续跑先查固定任务，Pending且media完成则读回核验不改任务，media-only中断才续准备，任何非media阶段或调用只报告现状。单项输入失败继续，存储／环境问题或取消停止；不构造模型／账本。详见[批次指南](../references/media-batch-preparation-guide.md)。

```mermaid
flowchart TD
    CLI[Cli 组合入口] --> APP[Application 用例与 Provider 合同]
    CLI --> INFRA[Infrastructure 媒体、模型和 SQLite 适配]
    UI[UI 本地检查入口] --> APP
    UI --> INFRA
    APP --> DOMAIN[Domain 领域记录与时间约束]
    INFRA --> APP
    INFRA --> DOMAIN
```

包为 `src/gamingcreator/{cli,application,domain,infrastructure}/`，测试在 `tests/test_*.py`。F001 固定 CPython 3.13.16/build 20261001、uv 0.12.22 与开发依赖，建立 pytest/Ruff/严格 mypy/导入检查。F002 实现媒体 port、整数 PTS/有理数源时钟、图片与分段 WAV 映射及 Windows Job 进程树管理。F004 实现 TimelineStore、sqlite3 单线程/进程锁、迁移/组合 FK、checkpoint/账本与完整性恢复。F003/F005 已接本地 ASR、视觉 Provider、账本和本地混合检索，不拆服务或多语言核心。

CLI 负责解析输入、选择用例和输出结果。Application 编排 stages 并定义 Protocol ports。Domain 保存领域记录与时间约束。Infrastructure 实现 ports，提供 UI 和 CLI 共用的本地运行服务。单素材及跨素材检索和已保存细节匹配通过 `infrastructure.retrieval_runtime` 接入 SQLite、本机嵌入和结果回执。

`ui/` 是第二个组合入口，提供本地标准库 HTTP 服务和打包的静态页面，共用 Application 检索与 SQLite ports。`/api/projects`、`runs`、`inspect` 读取已有运行；`media`、`evidence` 仅按注册身份提供经 hash 校验的文件和单段 Range/HEAD。单条证据读取不重扫源视频；文件身份变化使校验缓存失效。空查询不执行搜索，非空查询仍保存既有检索记录。页面选片只在浏览器按项目/run 保存，导出前重验当前区间，不写人工标签。详见 [ADR-002](./adr-002-local-inspection-ui.md) 与 [API 合同](./inspection-workspace-api.md)。

本地页面不代表纯云服务，桌面EXE也不代表全离线推理；当前视频/ASR/SQLite/E5在本机，视觉证据必要图片发DeepSeek。未来Windows桌面封装遵循原本地优先方向，完整云端托管则需另作存储、任务与账号边界设计。详见[部署路线](../references/deployment-roadmap.md)。

主体细节是独立精分析 sidecar，不重写基础事件。`/api/inspect` 显式选择 v1/v2/v3/v4/v5 并返回条件词表与已保存结果身份；`POST /api/match-details` 只读匹配用户确认的同主体/同部件 AND 条件，页面按当前 request/payload 身份接收结果。`POST /api/draft-detail-query` 使用纯Application有限语法把描述变成可编辑清单，保留全部原文与未处理要求；不读项目或调用模型，未完整理解时须明确确认子集，不能替代自由查询的整句语义。`GET /api/detail-cost-history` 只读独立精分析的 planned/result/预算记录，显示本 run 与全项目已知估价及未知预留，不执行恢复、结算或模型调用。v3 将一个实际部件的属性嵌套后验证，再投影到冻结领域结构；v4保存连续实体、遮挡和持有关系证据，两者尚无真实模型验证。自由查询仍走原检索，不能据候选局部条件宣称整句满足。细节合同与版本边界见 [主体细节规格](./actor-detail-matching-spec.md) 和 [API 合同](./inspection-workspace-api.md)。

已登记人工反馈由纯Application解码、原报告候选来源验证和精确结果投影组成；Infrastructure只读项目内独立 `detail-description-feedback` 文件，UI在描述及条件结果旁显示原话。报告原始SHA、case/run/event/request/payload及shot/actor须一致，更换模型结果不继承确认。反馈仅针对描述，不重写事实、属性、匹配结果或U10；不存在记录为未核对，损坏记录明确报错。

## 数据流与状态

F006候选评审使用纯Application benchmark_review把绑定manifest、报告与保存检索组成固定十位依据；默认核对人工记录后转换candidateLabels及reviewed，不计分或改原声明。显式Score由benchmark_review_scoring注入原保存hits／原失败，复用原run_benchmark算法，不重新检索；benchmark_analysis_costs纯汇总原attempt，与CLI同用。费用unknown保持，原检索时间与评分时间分开，记录原SHA／retrievalId。UI renderer打包离线HTML／静态JS，file原片回看、下载／载入记录；hash限定脚本、connect-src none，无新增HTTP路由。scripts/prepare-benchmark-review.py组合只读TimelineStore，Infrastructure新目录独占发布并最后写SHA回执；不操作模型或账本，失败／未验证评分退出6保留报告。原benchmark命令仍显式再检索，旧无身份报告拒绝评审准备。见[候选评审指南](../references/benchmark-candidate-review-guide.md)。

F006验收准备由纯Application benchmark_preparation验证计划／分区／同源与查询族、参考和旧benchmark转换；Infrastructure benchmark_preparation_files有界读取、SHA回执和新目录独占发布；CLI组合本地MediaProcessor.probe与只读TimelineStore。先冻结原输入／录像SHA与时长／UTC时间，再绑定Completed run并保留原config／pipeline来源。冻结与绑定无Provider／预算／检索，候选标签空；benchmark --binding先核对只增候选评分／复核，不允许更换查询／参考／身份。缺独立性与人评继续null，资料准备不代替F006。

离线对照生成器从冻结proposal、原报告/人工反馈和当前精确版本侧车读取同候选资料，复核注册帧、原结果和旧匹配逐项一致；输出新目录内的HTML、来源JSON及默认空值的人工记录模板。画面与下载JSON内嵌静态页面，无脚本/外部连接；不存在v4结果就保留no_saved_result，不调用Provider、预留预算或写源数据库。详情见[使用指南](../references/detail-pilot-comparison-guide.md)。

人工记录由Application纯解码和来源绑定，UI生成独立本地表单（hash限定脚本CSP、无外部连接），Infrastructure有界读取并独占写新记录目录。script先重跑原对照的来源核对，再验证四维bool/null、元数据、原帧和当前scene实体；缺结果不可判断。归档保留原输入字节、规范记录、完整comparison、汇总和摘要，不写模型侧车或U10标签。见[记录指南](../references/detail-pilot-review-guide.md)。

v4精分析新增独立实体连续性证据：注册帧及源时钟→角色/物品/未知分类、逐帧可见性、相邻边界及持有关系→temporal-scene-v1→确定性actor投影→原词表的AND匹配。actor-details-v2将scene与投影共同保存；Application每次序列化、恢复、读取和匹配比较重新计算的投影，合法scene不能配合伪造的actor属性。unknown边界不连接身份，不确定实体/持有关系阻止全局no_match。新schema-v2/matcher-v2及v4请求哈希隔离旧数据，旧payload不新增null字段；v4沿用原单次HTTP、费用和取消路径，仍需真实模型验证。

本地源文件 → hash/probe → 带 PTS 的视觉证据＋音频 → 本地 ASR＋视觉 Provider → 校验后的 SemanticEvent → SQLite → 检索/重排/去重 → CandidateClip。

阶段：`Probe → Evidence → ASR → Vision → Persist → Index`；状态 `Pending/Running/Completed/Failed/Cancelled/Interrupted`。无音轨/无语音是 ASR 的显式结果，不是异常终止。只从完整可用 run 搜索；每项目同时只允许一个分析写入者。

证据与校验后的语义结果保存在本地项目工作目录；不保存视觉模型原响应。SQLite存路径、hash、版本、checkpoint和调用账本，失败仅保留白名单结构诊断。源视频保持原位。先完成临时文件写入并校验，再短事务登记；恢复时核对文件与数据库。任何模型或FFmpeg调用均不持有数据库写事务。

## 模型与检索边界

首个视觉实验使用 DeepSeek `deepseek-flash` 图像序列；本地 ASR 实现与替换对照属于 F003。`VisionProvider`、`AsrProvider`、`EmbeddingProvider` 对应原方案接口职责；原计划的查询扩展/重排 `LlmProvider` 未实现，检索目前不调用文本模型（证据台账 V3 D-06）。Provider 声明输入能力和实际模型修订，不能只声明“OpenAI 兼容”。网络异步；原生 ASR 在可终止 worker 执行，不阻塞事件循环。

先建立可解释词法检索基线，再比较语义扩展/embedding 与重排方案；embedding 用量、维数和版本独立记录。检索只输出有源证据的片段，不把叙述模型的自由文本直接当确定机制。强模型升级率是实验参数，不固定为 10%。

## 架构检查

### 文本创作对话

Studio本地命令与显式AI对话分开。UI经CreationReasoningService从已保存EDL及父回执构建可信快照；Application定义纯文字请求及编辑/澄清协议，Infrastructure文本适配器执行明确的一次费用确认。prepare不发送，execute重检快照、价目及确认，OS锁与不可覆盖attempt保护重复发送；未知费用保留占用，失败/中断不自动重试。结果先预览，应用前再次核父身份及既有修订约束，随后由用户保存普通修订。UI切版本/项目/需求或产生未保存改动时作废旧提案；已发送请求可只读恢复。合同见[工作台API](inspection-workspace-api.md)。

动态新方案与双槽预加载/dissolve已合入main：新策划快照绑定原始brief和候选篮子，不能复用EDL快照替代；Studio组合及2026-11-07完整验证4874通过/7跳过；manifest替换共享占用采用有界重试，持续失败保留原异常。此状态不表示真人创作质量通过。

统一验收入口由 UI 的 `BenchmarkWorkflows` 复用登记、标注和候选评审脚本。冻结、绑定和排名通过 UI 与 CLI 共用的 `infrastructure.benchmark_runtime` 执行。后台线程逐步在 `artifacts/benchmark-workflows` 写入独占新输出和 SHA 回执。锁持有期间表示执行所有权，中断后由用户明确重试，后续成果存在时保留前置步骤。原片经 `VerifiedMediaCache` 和 Range 服务核验，动态页面保持同源媒体与哈希 CSP。只有显式生成排名会追加检索记录。见[工作台 API](inspection-workspace-api.md)与[验收入口指南](../references/benchmark-workspace-guide.md)。

冻结来源版本选择由纯Application的benchmark_run_selection投影来源分区／查询资格、同原片SHA／保存时长与StoredRun状态，不把metadata资格当实际媒体核验。UI只读列出所有匹配版本，要求明确选择；已成功绑定的选择由原binding.json恢复。选择携带freeze身份，实际提交仍复用原Completed时间线绑定与完整证据检查，不创建新的模型分析或排名。

Studio 的后台任务和 CLI 共用 `infrastructure.media_preparation_runtime` 批量准备服务。服务复用 Application 媒体处理、冻结清单、项目写锁与批次锁，先保存检查点再通知进度。Studio 显示逐项状态，CLI 输出原进度 JSON。取消后用原批次和录像 ID 接续，核验已准备的素材并处理剩余项。准备全程使用本地媒体工具，内容分析由用户另行发起。[工作台合同](./inspection-workspace-api.md)与[准备页面指南](../references/media-preparation-workspace-guide.md)记录接口和使用步骤。

F001 建立包导入方向、类型和格式检查；F004 检查 SQLite 与文件原子边界、断点恢复；F003 检查 Provider 替换和未知 usage；F005 检查时间码、稳定排序和重复事件；F006 执行独立 benchmark。架构基线可据失败证据修订，修订保留原因、影响与版本。

### Studio试听音频及源时钟

每挂载编辑器一个AudioContext，四路MediaElementSource进入本地AudioWorklet，成片video不接图。源视频双槽三角增益先合成原始key；用户源gain之后才进入听觉分支，原声先压配乐，旁白key再压整个bed。两开关真正影响试听，暂停/seek/缓冲先关闭输出门并重置包络，卸载释放节点/context；失败明确提示导出试听。每级限幅约5ms前视，释放曲线未声明与FFmpeg逐样本等价。2026-11-07完整4899/7通过，PCM/真实页面证据见反馈迭代合同。

素材页复用共享SourceClock建立canonical与媒体时钟映射；未知时钟仍可整片观看，不声称精确定位。已建立时钟的合法取景保持终点约束，video_late头部从首图起播并说明，原取景/事实区间不改。输出预览和素材预览分别使用各自输出/源时钟，不混用。

### Studio逐镜字幕

Studio逐镜字幕入口复用既有revision.subtitleOverrides，不新增字幕协议或改写转录。本地ClipEditor持有覆盖数组并参与dirty/撤销/重开、建议generation；删除过滤，替换清除旧覆盖，未保存替换时禁编，保存取得新clipId后恢复。原空串/删除覆盖语义分别为隐藏生成字幕/恢复自动，实际SRT/烧录仍由原后端负责。合同见[Studio字幕](../exec-plans/sprint-studio-caption-editor.md)。

即时字幕预览通过只读草稿POST复用修订验证、逐镜run转录选择及build_subtitles；导出与预览共享SRT毫秒量化、ASS百分秒分段/重叠层位。load_chain显式只读模式贯穿旁白依赖，非completed依赖拒绝，不触发任务恢复写入；正常保存/渲染仍保留原恢复行为，时间线GET另以只读方式核验。前端请求绑定项目/父回执/方案/模式/有效草稿，防抖后取内存cue，换键同步隐旧字幕并丢弃迟到响应；播放与定位只按输出时钟查cue。见[草稿字幕预览合同](../exec-plans/sprint-studio-caption-preview.md)。

### 输出时间线文字与PNG图层

domain creation_overlays定义输出整数帧范围、淡化与规范化几何；infrastructure overlay_assets把原PNG或本机FFmpeg文字sprite存为永久资产，回执绑定源/sprite哈希。修订metadata在whole-file hash下保存图层完整快照，省略继承、空数组清除，读回和渲染核对资产receipt。overlay_render在safe-area后用RGB合成保留奇数坐标，再叠字幕/静态角标/水印；源速/转场不改变图层的输出时钟。

Studio叠加面板登记资产后更新本地版本状态，输出画布按导出比例适配，透明sprite与导出共用；加载/撤销epoch在异步返回和state更新两处核验，防止迟到登记改写新版本。图层越界显式阻止保存/导出，不能反向修改已烘焙在原录像里的logo。API与操作见[工作台API](inspection-workspace-api.md)，验收合同见[定时叠加](../exec-plans/sprint-timed-overlays.md)。

AI图层编辑使用独立prompt/schema配对及显式图层snapshot；Chain.edl不携带图层，故必须单独把overlays和已核资产公开上下文纳入fingerprint。恢复旧请求按原版本构建逐字节兼容的快照/消息。模型提案仅给已有overlayId及结束/淡出整数帧，Application从可信selection重建完整层，UI临时预览后再次验证再原子应用clips+overlays；保存/导出不另开持久化路径。真实HTTP和FFmpeg以fake文本transport验证，真实模型理解质量尚未验收。合同见[AI图层时间](../exec-plans/sprint-ai-overlay-timing.md)。

### Studio多平台包任务

持久批量由UI层PackageBatches串行协调既有package任务，不新增Provider/转码器/账本。不可变request与原子state各以schema和整体SHA256核对；非公开临时目录完整落盘后rename，单个坏批次隔离报告。注册锁、owner及短状态锁独立于creation根锁；同publication的复用查询与submit串行化。childRequestId先落盘，注册成功而jobId未写回时仍找回同job。GET只识别无owner的interrupted，不自动启动；显式resume保留成功/运行子任务，对中断子任务留下history并分配新attempt，普通failed不自动重试。cancel与submit共用短状态锁，返回后不再提交后续，当前FFmpeg自然收尾。见[持久队列合同](../exec-plans/sprint-package-batches.md)。

同一已保存publication通过项目限定的packages投影列出全部匹配尝试，复用原status/request/receipt身份且不在列表hash完成视频。Studio固定发布版本及profile快照后逐项等待终结，刷新恢复已接受任务，不自动补交尚未提交的平台。项目/open/works归属及每次await后的代次核验隔离旧回调；scoped会话意图在POST前保留未知requestId，显式重试仅在对应任务终结后更新。原包任务、OS锁、Free跨publication同render的平台限制及下载完整校验保持。见[多平台批量合同](../exec-plans/sprint-studio-multi-platform-packages.md)。

### 专业时间线旁白交接

Studio专业下载复用原时间线路由，XMEML以纯ExportNarration数据声明独立WAV轨，读取层复用旁白回执/PCM校验，帧级放置不改变视频源时钟。timeline GET显式只读，因此不属于保存/渲染路径的任务恢复行为；非completed依赖拒绝。干声轨不冒充最终混音，编辑器实导另验。见[专业时间线旁白合同](../exec-plans/sprint-premiere-narration-track.md)。

### Studio 知识策划与本机旁白修订

AI旁白复用创作reasoning的prepare/execute_budget/result与作品预算，以已保存镜头、父/根回执及冻结知识形成纯文字请求；逐句引用与硬字数校验后仅供手动填入，本机语音继续走原资产任务。prompt-v2加入保守总字数指导，保留v1冻结请求及已付费结果读取，失败不自动重发。真实首稿超字数的原输出和费用保留，语义/自然度不由链路测试认证，见[AI旁白合同](../exec-plans/sprint-ai-narration.md)。

本机剪辑快照按项目/作品/父任务/方案隔离，以payload schema和整体SHA256核对；v1仅镜头，v2含字幕/混音/旁白，v3加入候选替换与图层，v4加入单条插入证明。旧格式继续读取，不在读取时迁写。显式恢复通过`POST /api/creation/draft-restore-preview`只读核验父链、素材manifest及音频/图层回执，返回可信公开资产，前端一次落地；不信任存储URL，不新建任务或改费用/证据。编辑、丢弃、切作用域及异步任务代数使旧恢复失效。见[草稿恢复合同](../exec-plans/sprint-full-edit-draft.md)及[插入合同](../exec-plans/sprint-ai-clip-insertion.md)。

AI插入使用独立insertion purpose，模型仅返回冻结S/C别名和整毫秒时长。新prompt-v2列出后继为cut的允许锚点，旧v1请求保持原消息/hash；验证阶段拒绝会改变后继转场的提案。可信manifest解析来源，EDL v5保存稳定新clipId与插入证明，重开沿父链重建；v5后继普通编辑仍须带insertions空数组以保留版本标记。待保存插入先保存再改镜头，旁白/包络/图层保留绝对输出时刻。费用门禁、一次发送及已付结果恢复沿原reasoning流程。

AI换镜头沿同一replacement purpose，v2 schema以selections一次表达多目标，统一manifest投影和一次编辑快照承载整组；未改行、音轨和图层继承。新prompt-v3以目标时长下的冲突S别名提示已用区间，模型可同时换离冲突目标实现合法交换；不发送私有源身份或时刻。验证最终全片区间唯一，拒绝重复目标、无变化及冲突。旧v1/v2请求和插入依赖按原版本重建，不改已付失败记录。见[多镜头合同](../exec-plans/sprint-ai-multi-replacement.md)。

AI方案本地补时复用已验证proposal及原候选快照，纯Application保留原段、按同源邻近锚点加入不相交候选，再重算输出位置和coverage；补段topicUses为空。普通plan任务以完整父request及receipt绑定派生身份，保存/重开均重建报告；保留reasoningProvenance并单列localCompletion，不把本地选材冒称AI输出。不改变模型、发送和账本路径，素材不足如实保留gap。UI复用方案登记，读取状态和generation隔离迟到返回。见[补时合同](../exec-plans/sprint-ai-plan-duration.md)。

动态准备复用本机 KnowledgeStore 的同游戏当前版本及字面检索，最多三条、每条400字连续原文。命中时以 v2 snapshot/prompt/proposal 将 entryId、出处和原文冻结到实际请求、hash与报价；无命中沿用 v1。确认、采用与恢复从 prepared request 重建冻结资料，不查询新库替换旧请求。模型仅声明已冻结 entryId 与策划原句，编译层核对应关系并从冻结记录补出处；不证明语义真实性。见[知识合同](../exec-plans/sprint-game-knowledge.md)。

本机草稿按项目/job/plan/asset保存在 localStorage，与不可覆盖的知识和任务回执分离。重合成复用既有 narration/revision 流程，只新增免费本机入口；clip/audio 编辑代次隔离迟到返回，资产变化关闭编辑会话并重新按资产键恢复。保存新修订保留旧音轨证据，FFmpeg与发布包继续使用原回执链。操作见[创作指南](../references/creation-guide.md)，证据见[旁白修订合同](../exec-plans/sprint-studio-narration-revision.md)。

本机补丁说明对照复用同一KnowledgeStore只读快照，Application以标准库SequenceMatcher产生逐行增删/未变记录，返回两侧原始身份与出处；不把文本差异解释成玩法变化。UI显式选定before/after，改选使请求代次失效，project/game父组件key隔离作用域，结果不回写知识或策划。GET合同见[工作台API](inspection-workspace-api.md)。
