# Technical debt

> **技术债台账**：日常**勿把进度汇报追加进本文件**。当前态见根目录 [`STATUS.md`](../../STATUS.md)。仅在新债、状态变化或关闭证据时更新对应条目。


2026-10-31缓存事故已止血：精确删除58.29GiB失控测试NUT，实测释放62,589,505,536字节；根因是空音轨变速测试失控写盘、无文件容量门及失败媒体/工作树长期保留。运行期文件/目录/余量限额、原生FFmpeg -fs与退出复核、失败NUT回收、pytest完成回收已落地；58项扩展通过，3个旧mock签名修正后连同新边界12项通过，5源码mypy/Ruff及Astra/low限定静态评估通过。两棵已入库工作副本已释放，其他历史副本待逐项核清；用户明确未手动删除，narration-integration消失仍未归因。51项10/19/22约38%、首产品27%不变，人工现在0/未来8；新增TD018部分，债务18项10已解决/3部分/5未解决。Goal active，随后恢复本地旁白，未提前计P026。

以下交付过程为历史，当前状态以上方摘要为准。

2026-10-30 Goal active；字幕SRT/中文烧录/工作台下载已交，64联合测试+中文单项及Sol/high PASS。技术债17项10/2/5状态不变，无新债；字幕文字/样式编辑和镜头修订属于原功能主线，不另记为债。当前人工必做0项、未来8项，无新费用。

2026-10-30工作台创作闭环已验证：真实页面生成/下载MP4，持久历史和服务重启回读0重跑；57pass/1权限skip、独立评估PASS。无新人工要求、费用或债务状态变更；当前必做0项，继续字幕/编辑主线。

2026-10-30实际交付：模板方案/EDL已推8c192b9，18测试/真实脚本读回及Sol/high PASS；真实MP4已集成，33测试/真实入口/回读及独立评估通过；下一批工作台创作流程。无新人工要求、费用或债务状态变更，当前强制人工0项。

更新：2026-10-30。按用户新指令继续全51项产品开发，架构师路线已落盘；旧Goal受阻不再作为全局开发限制。技术债17项10已解决/2部分/5未解决不变。TD003影响相应二进制分发，不阻断用现有固定工具的本地渲染开发；新费用/原证据保护保持。

**2026-11-01 TD009 离线进展（sharedEvidence／payload attribute 覆盖，见提交）：** sharedEvidenceIds⊆satisfied.evidenceIds；payload attributes 覆盖 satisfied (partId,kind,value)；见 sprint-td009-match-report-shared-attr-coverage.md。复合人评／静态索引仍 open；**不宣称 TD009／F010 关单**。

**2026-11-01 TD009 离线进展（match-report 状态不变量／sidecar actor 覆盖，见提交）：** full／partial／no_match ↔ matches；payload shot/actor 对覆盖；见 sprint-td009-match-report-status-actor-coverage.md。复合人评／静态索引仍 open；**不宣称 TD009／F010 关单**。

**2026-11-01 TD004 离线进展（过场／cutscene 裸标签标题卡，见提交）：** 过场画面／过场动画 tags ≠ 正文过场；见 sprint-td004-cutscene-tag-only-noise.md。人评仍 open；**不宣称 TD004／F006 关单**。

**2026-11-01 TD004 离线进展（铠甲色特效／冲击波释放／大乱斗模式标题，见提交）：** 红色铠甲≠红色特效；释放冲击波≠裸释放技能；大乱斗(单人/双人) 模式选单中性化；见 sprint-td004-armor-shockwave-brawl-noise.md。人评仍 open；**不宣称 TD004／F006 关单**。

**2026-11-01 TD004 离线进展（Boss 地名假友元／多条件偏匹配，见提交）：** 死亡森林≠死亡铠甲；Boss／领主复合查询须≥2 facet；见 sprint-td004-boss-partial-place-noise.md。人评仍 open；**不宣称 TD004／F006 关单**。

**2026-11-01 TD004 离线进展（射击代理 chrome／汽修域错配／语义动作门闩，见提交）：** 持枪／爆炸非射击；汽车维修不命中飞船维修；semantic 动作须正文证据；见 sprint-td004-shoot-auto-semantic-noise.md。Boss／人评仍 open；**不宣称 TD004／F006 关单**。

**2026-11-01 TD004 离线进展（UI 对战场景／战斗界面 chrome，见提交）：** 中性化布局描述中的对战／战斗搭配；交锋别名保留真观察；demo-phase0 只读对照；见 sprint-td004-ui-scene-fight-chrome.md。Boss／射击假语料与人评仍 open；**不宣称 TD004／F006 关单**。

**2026-11-01 TD004 离线进展（title-brand／jump·shoot tag-only／不存在↔存在弱重叠，见提交）：** 扩展 JUMP FORCE／Weekly 等标题品牌；jump／shoot 裸标签噪声排除；「不存在…」查询仅共享「存在」时排除；见 sprint-td004-title-tag-negative-noise.md。Boss／射击假语料与人评仍 open；**不宣称 TD004／TD010／F006 关单**。

**2026-10-22 检索离线进展（场景／HUD 跨语言，已推送 73e75d1）：** demo-phase0 真实血条／场地／草地／建筑／掩体；见 sprint-retrieval-scene-healthbar-arena-grass.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（UI 肖像／图标／特效跨语言，已推送 da231a0）：** demo-phase0 真实头像／图标／特效／光效；avatar 出停用词；见 sprint-retrieval-ui-avatar-icon-vfx-glow.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 TD009 离线进展（match-report 身份／sidecar 绑定加深，已推送 52b7e7e）：** 身份／range／status／matcher；旧报告侧车绑定；见 sprint-td009-match-report-identity-sidecar-binding.md。复合人评／静态索引仍 open；不宣称 TD009／F010 关单。

**2026-10-22 TD009 离线进展（sidecar 规范载荷／pair 时间与 prompt 加深，已推送 3889b45）：** canonical／interval／basePrompt；见 sprint-td009-sidecar-canonical-interval-prompt.md。复合人评／静态索引仍 open；不宣称 TD009／F010 关单。

**2026-10-22 检索离线进展（信封／单任务投影 media／why／timecode 加深，已推送 1b885d1）：** assert_run_search／assert_persisted；见 sprint-retrieval-envelope-media-why-timecode.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（UI 观察跨语言 + 交战别名，已推送 3058c8a）：** demo-phase0 真实倒计时／计时／比分／光束／交战；见 sprint-retrieval-ui-countdown-score-beam-jiaozhan.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（cast／skill 别名 + explode 跨语言，已推送 5cbfb4f）：** demo-phase0 真实 技能／释放／爆炸；cast tag-only 噪声排除；见 sprint-retrieval-cast-skill-explode-aliases.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（heal／damage 跨语言 + interacted + 信封 evidence／range，已推送 df20305）：** heal／damage→治疗／伤害；interacted；断言 evidence／range；见 sprint-retrieval-heal-damage-interacted-envelope.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（SQLite retrieval_runs 本机只读信封合同，已推送 6e9daa1）：** `assert_persisted_retrieval_contract；Store 读回门闩；见 sprint-retrieval-sqlite-local-readonly.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（单任务检索落盘本机只读归属合同，已推送 54303a2）：** `assert_run_search_document_contract；见 sprint-retrieval-run-search-local-readonly.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（move 步态别名 walk／行走／走动／位移，已推送 8d47ba7）：** walk 系列纳入 move；跨语言边界含 _；见 sprint-retrieval-move-walk-gait-aliases.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（attack 施事别名 attacker／attackers，已推送 56171d3）：** attacker 纳入 attack 动作，补齐 lexicalEvidence；attackers 可召回；TD010 tag-only 仍保留；见 sprint-retrieval-attack-attacker-aliases.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（fight 英文别名 fighter／duel／brawl，已推送 8416b0d）：** fighter 等纳入 fight 动作，避免仅跨语言扩展漏进裸战斗标签；见 sprint-retrieval-fight-fighter-duel-brawl-en.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（fight 别名打架／对战／团战，已推送 1e87a86）：** _ACTION_TERMS fight 扩中文别名；见 sprint-retrieval-fight-duel-brawl-aliases.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 TD009 离线扩展（sidecar request／result 本机只读对照，已推送 198ea93）：** `assert_refinement_request_document_contract／result／pair；见 sprint-td009-sidecar-request-result-local-readonly.md；静态度量／人评仍 open；不宣称 TD009／F010 关单。

**2026-10-22 检索离线进展（项目联合检索落盘只读对照，已推送 `a62690e`）：** `assert_project_search_document_contract`；见 sprint-retrieval-project-search-local-readonly.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（JSON 投影／candidate_sources 清单合同，已推送 `6af5dd6`）：** `assert_search_document_contract`／`assert_candidate_sources_contract`；见 sprint-retrieval-search-document-sources-contract.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（项目联合检索打分 inert 合同，已推送 `549adfc`）：** `assert_project_search_result_contract`；见 sprint-retrieval-project-ranking-inert-contract.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 TD009 离线进展（本机 match-report-v1 只读对照，已推送 `4aa5571`）：** `match_report_contract_gaps`；见 sprint-td009-match-report-local-readonly.md。复合人评／静态索引仍 open；不宣称 TD009／F010 关单。

**2026-10-22 检索离线进展（打分 inert 合同，已推送 `7bbf773`）：** `assert_search_result_contract`；见 sprint-retrieval-ranking-inert-contract.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（动作空召回／空查询 abstention，已推送 `b85b5ef`）：** `empty_query`／`no_positive_action_evidence`；见 sprint-retrieval-action-abstention.md。Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（动作证据通道 lexicalEvidence，已推送 `17bd9a2`）：** `_action_lexical_evidence`；见 sprint-retrieval-lexical-evidence-channel.md。攻击 tag-only 仍保留并透明标注；Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（move／interact 裸标签噪声 + candidate_sources，已推送 `862dee4`）：** `_TAG_ONLY_NOISE_ACTIONS` 扩至 move／interact；candidate_sources 无分／对齐合同；见 sprint-retrieval-move-interact-candidate-sources.md。攻击 tag-only 仍保留；Boss／射击假语料与人评仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 检索离线进展（战斗／combat 裸标签噪声排除，已推送 0896740）：** _tag_only_action_noise_documents；见 sprint-retrieval-fight-tag-only-noise.md。攻击 tag-only 召回仍保留（TD010）；Boss／射击假语料与人评校准仍 open；不宣称 TD004／TD010 关单。

**2026-10-22 TD009 离线进展（匹配报告 inert／禁静态索引 v1.1，已推送 `d428825`）：** match-report-v1.1＋assert_match_report_contract；见 sprint-detail-match-report-inert-v1_1.md。复合人评仍 open；独立静态衣着索引仍明确不做；不宣称 TD009／F010 关单。

**2026-10-22 TD009 离线进展（sidecar 只读匹配／指纹拒收，已推送 `af939bd`）：** match_refinement coverage-gap＋matcherVersion 自检；见 sprint-detail-query-sidecar-contracts.md。复合人评／静态索引仍 open；不宣称 TD009／F010 关单。

**2026-10-22 TD009 离线进展（正向 AND 边界／v1.2，已推送 `6bfab3b`）：** matcher v1.2 收紧 FULL；见 sprint-actor-detail-matcher-and-boundaries.md。sidecar 精分析／复合人评／静态索引仍 open；不宣称 TD009／F010 关单。

**2026-10-22 TD009 离线进展（同居 UNCERTAIN 阻断 FULL，已推送 `8aac1d2`）：** matcher v1.1：同值 OBSERVED+UNCERTAIN 不得 FULL；见 sprint-actor-detail-matcher-coexisting-uncertainty.md。复合人评／sidecar 精分析／静态索引仍 open；不宣称 TD009／F010 关单。

**2026-10-22 TD004 离线进展（JUMP hybrid／semantic 排除，已推送 `fb984ea`）：** title-brand-only action 噪声并入检索排除集；见 sprint-retrieval-jump-title-hybrid-noise.md。Boss／射击等其余误召回与人评校准仍 open；不宣称 TD004 关单。

**2026-10-22 TD004 离线进展（JUMP 标题品牌噪声，已推送 `0497ebf`）：** lexical／否定扫描前中性化冻结 JUMP 标题品牌；见 sprint-retrieval-jump-title-brand-noise.md。不宣称 TD004／人评关单；Boss／射击等其余 hybrid 空召回问题仍 open。

**2026-10-22 TD010 本机 Completed 只读对照（已推送 58b3f73）：** `artifacts/demo-phase0` Completed + `independent-footage-20261011` coverage-gap 只读冒烟见 sprint-retrieval-td010-local-completed-readonly.md。不宣称全库／四 run／人评关单。

**2026-10-22 TD010 混合语义边界（已推送 51b0f56）：** 否定扫描禁止回退到含 mechanicTags 的 text；transcript 写入 positive_text；离线 golden 	ests/fixtures/td010_mixed_semantics_shapes.json 钉住混合通道。见 sprint-retrieval-td010-mixed-semantics.md。真实 DB run 对照仍未关单；不宣称 F006／人评通过。

**2026-10-22 TD010 离线进展（已推送 `1d0f70d`）：** 否定护栏改为只扫描 facts／transcripts（`positive_text`），裸 mechanicTags 不再击穿显式动作否定；见 sprint-retrieval-mechanic-tag-denial.md。真实 DB run 对照仍未关单（离线混合语义边界见上条）。

**2026-10-22 传输层非200正文**：历史「非200丢弃错误正文」离线合同缺口已在 sprint-http-error-body-retention 修补（有界保留＋失败投影）；不宣称 TD009／F010 质量通过。

**2026-10-12 TD007/P1调度修复已真实验证**：只续同片250未执行，新增两个第三事件f8→f8被拒的窗口都隔离后继续到尾；269成功／3拒绝／0未执行，469观察，总估算¥1.49022124／0unknown。唯一guard实际边界PASS，原记录／标注保持。调度中断已修复，动作理解与3拒绝覆盖缺口仍未验收，不放松多帧合同或自动重发；TD007剩余质量问题继续open。

**2026-10-12 TD007中的P1调度阻断已修复并独立PASS**：isolate-schema-v1、成功／旧成功费用守门、原子策略标记与覆盖通过295相关／32新边界及唯一guard评估。真实原进度／费用／标注不变，v2具体续跑等待费用发送确认，0新模型；TD007剩余动作／跨镜头／时间跨度理解问题仍open，不把调度修复称内容质量验收。

**2026-10-11本轮TD007/P1实现／离线验证已完成，唯一guard复核中**：版本化isolate-schema-v1保留内容拒绝、费用与窗口缺口并继续后窗；成功／旧成功费用身份守门、policy单事务和启动器优化门禁已补齐。相关295／32新边界与格式／lint／类型通过，45启动拒绝验证零调用；真实原run只读核对21成功／1拒绝／250未执行及3160旧文件不变。尚未真实续跑，仍待v2具体费用发送授权，缺口非Completed／F006false。仅修复长素材调度中断，不宣称静帧／跨镜头理解问题解决；下面“只交接、尚未实现”为原历史。

**当前优先项：TD007/P1主线阻断。** 2026-10-11用户要求解释整片停止并确保新对话接手。解析拒绝同帧动作是正确保护，analysis.py将窗口provider.schema转成整任务failed为长录像可靠性缺陷，必须优先修复，不能按普通小bug延期。下一按sprint-long-analysis-reliability离线实现失败隔离／覆盖／资格，修好后继续同一原片；[接手清单](resume-long-zhongkui-20261011.md)。本轮只交接，功能未修复，无新请求。

2026-10-11长素材真实复现TD007：新授权v2長钟馗run5c7894aa10e94b8aa82533bd77f9871e在第22／272窗口停止，schemaError=event_frame_boundaries，第三事件起止映射同一源帧77533500–77533501，当前V6提示词与解析明确要求动作跨不同时间的画面，非简单算秒偏差。已保存21窗口／19观察，22实际请求／198帧次／全部attempt1；估算¥0.10848724含失败¥0.00612692，0新unknown，独立边界PASS，未重试或续跑。原始第22响应未存，不能断言其余事件可用；更改解析不得靠接纳单帧动作、删字段或伪造Completed。证据artifacts/human-reference-pilot-20261011/execution-outcome-v1.json／evaluation-execution-final.json及boundary-check-after.xml（四项通过；首检查父缓存目录缺失，原XML保留）。主线下一按[sprint-long-analysis-reliability](../archive/sprints/sprint-long-analysis-reliability.md)先定义窗口拒绝／覆盖／资格和失败处理版本，再离线实现；新付费策略另立提案授权，原¥5许可不覆盖手工重跑。

2026-10-11人工费用确认缺口已交付：独立验收PASS后仅为原两个HTTP400的attempt1追加不可变零扣费确认。真实新进程／wheel／工作台读回释放报告预留¥4.065536、核对后占用¥0.04673416；原API未知、ledger／send gate及更早基础unknown未改。下述“尚无人工合同”属于历史，报告层确认缺口已解决，不宣称Provider结算或发送预算已改变。TD009识别问题及TD012／TD014仍延期。

2026-10-11费用确认完整检查：2484项／2477passed／2failed／3error／2 Windows权限skip，JUnit602.524秒、终端602.73秒。五旧版本选择项在既有prepare中读interrupted而非finished，归TD014；原workflow源码未改、根因未解，不窄复查或重跑完整。新58项57passed／1新增symlink权限skip，费用／公开入口／v5对照相关检查通过。日志.cache/detail-billing-full-verify.log、JUnit.cache/detail-billing-full.xml及ignored full-report.json保存。TD012本轮未复现不表示解决，主交付继续包／实际页面和唯一独立评估。

2026-10-11真实v5试验补充TD009：指定两次各一次均HTTP200；35–36秒原始JSON严格解码失败（Unexpected temporal scene fields），保留完整响应与schema-rejection.json，不删字段、不放松合同、不付费重试。28–29秒保存成功，模型区分人物与两近景物体，但owners为空、仅第一帧人物属性可见；旧严格复合仍unverified，真人尚未核对，不能称F009/F010通过。两次估算¥0.02822804，旧unknown保持；此节点解决“没有真实v5结果”的证据缺口，未解决全部主体／衣物理解。

2026-10-08新v5完整检查：2426项／2419passed／4failed／2error／1权限skip／447.652秒JUnit；17新增全通过。TD014本轮五项：test_benchmark_run_selection两个setup（stale_freeze、http_choices）、test_benchmark_run_selection_browser两个（explicit_choices[1366]、late_choices）、test_benchmark_workflow的registered_source_range，均准备读interrupted而非finished；TD012本轮test_bad_draft_requests_cannot_access_a_project[content_type]读取ConnectionAbortedError／WinError10053。原相关workflow／draft路径未改、根因未解，.cache/detail-json-full.xml／full-verify.log及artifacts/detail-json-validation/full-report.json保留准确节点。按用户交付优先不窄复查、不重复完整、不加生产重试，后续相关阶段再处理。

2026-10-08真实v4试验补充TD009：两个冻结请求各一次均HTTP400，原传输层对非200只保留状态、丢弃错误正文，不能确定拒绝原因。离线发现JSON模式提示词缺少明确JSON输出指示，已作为兼容性缺陷用独立v5修正并完成程序／包／现用验证；v5无真实结果，不能将此缺陷认定为此前400的确切原因。旧冻结请求不改、不循环付费尝试。复现与回执见sprint-detail-temporal-execution及ignored执行目录，902旧文件／28外部保护保持。

费用记录能力缺口（历史发现，2026-10-11报告层已解决）：此前仅接受Provider用量，用户核实零扣费无法反映到费用汇总。现已交付指定attempt的追加人工确认和独立投影，原API用量null、ledger保守占用继续保存；更早基础分析另一笔¥4.065536不受影响。实现、严格材料、真实导入与读回见sprint-detail-billing-confirmation；没有变更自动发送授权或Provider费用。

2026-10-08分组排名完整检查：2409项／2402passed／3failed／3error／1权限skip／570.449s JUnit，.cache/detail-grouped-full.xml及full-verify.log。五个旧版本选择检查在prepare阶段读interrupted而非finished（含三setup error），归TD014；旧test_corrupt_batch_records_refuse_before_media_work[state.json]在初始状态保存时storage.batch_checkpoint，归TD012，底层原因被包装隐藏，不称已定位WinError5。新18全通过，原工作流／batch源码未改，不重复窄复查／完整或加生产重试，继续主交付。

复合已有细节对照：旧真实v2白发角色的浅色观察与coat形状为不同part ID，same-part matcher正确保持partial；红外套跨人及棕色来自短裤的组合也不能full。新文字v3不改变模型parts，不把关键词同现当同衣物证据。更严格模型parts／temporal结构已有程序合同，真实验证仍未完成：随后获授权的两个v4请求均HTTP400，没有新模型结果；不追修旧冻结结果或自动补发，TD009及F010质量仍未通过。复现ignored artifacts/saved-detail-grouped-validation/*conditionReport。

2026-10-08人物独立语义交付补充：英文white hair纯语义空→第1、中文混合4→1，固定0.80／0.02；仍仅1/227细节覆盖、同人物白发＋持杖partial，不能称TD009或质量整体解决。一次完整2391项／2389passed／1旧TD014失败／1权限skip／449.131s；失败仍test_http_registered_source_range_csp_and_reference_import读取interrupted而非finished，日志.cache/detail-actor-full.xml／full-final-verify.log保留，不循环窄复查或完整。原主体／归属未知及TD004负面泛词边界保持，继续主线。

上一真实模式对照补充TD009／TD004：准确已有细节仍只覆盖1/227事件，固定0.80时中文hybrid已知事件由遗漏到第4、英文lexical／hybrid空到第1，但英文纯semantic仍空。精目标138token未截断／cached cosine0.7745725，基础目标cache不可用只记unknown；一次五文本正向投影实验主体五属性英文0.8236567、单白发0.8330784、全镜头属性0.7968096支持人物独立表示，不能用降阈值或此开发样本冒称质量通过。中文staff只命中另一来源28–29s长杆武器基础描述且unknown，negative-zh仍仅共享“存在”；保持TD004未解决、原14新排名及首次缓存日志，不循环微修或自动重发；本段为上一源码未改实验的历史。

2026-10-08已有细节检索补充：首页面定向旧scope fixture在准备原文件／manifest时WinError5（.cache/detail-index-browser.xml）归TD012，未改保存／重试，原因未解决。桌面checkbox继承25px输入样式导致候选区85px，已按明确CSS直接收为12px，相关49passed。一次完整2371项／2367passed／3旧failed／1权限skip／512.738s JUnit，.cache/detail-index-full.xml／full-verify.log；三个旧版本选择／原片参考均读interrupted而非finished，归TD014，不窄复查／循环修复／重跑完整，不称全绿。26新增全部通过；按用户主线优先继续包／实际部署及真实检索对照。

2026-10-07多素材条件核对补充：一次完整2310passed／2旧failed／1Windows文件symlink权限skip，393.051s JUnit（终端393.29s）。TD014的test_http_registered_source_range_csp_and_reference_import再次读到interrupted而预期finished；TD012的test_browser_saved_batch_is_explicit_and_bad_video_does_not_stop_the_rest显示“本次准备停止”而预期“部分素材尚未准备好”，本轮未查明该失败根因，不能称已修复或直接认定与旧文件锁同因。.cache/project-detail-query-full.xml／final-verify.log及原临时目录留证，新26均通过；两项不循环复查、不改生产重试，按用户要求延期，不称全量全绿。

TD012补充（2026-10-07原片参考交付）：一次完整2225passed／3旧准备失败／1权限skip441.531s JUnit，.cache/benchmark-reference-final-tests.xml／final-verify.log及原目录保留。test_corrupt_batch_records_refuse_before_media_work[state.json]明确storage.batch_checkpoint；test_coverage_is_reported_without_analysis_command_or_new_budget期望输入2实际存储5；test_browser_page_reload_recovers_live_job_then_explicit_stop_and_same_batch_resume停止按钮已disabled超时，第三原因未证实，不把它直接归作同一存储根因。首窄命令漏父目录3setup error／无测试执行保留recheck.xml，正确准备后仅一次3passed6.121s（recheck-final.xml）。22原片新检查全部通过；不改保存或加生产重试、不重新跑无变化整套，原因继续未解。

TD012补充（2026-10-07准备页面交付）：一次完整2204passed／1新test_prepare_browser_three_materials_download_and_open_waiting_tasks[viewport0]失败／1权限skip444.233s，失败项目state明确第三项storage.batch_checkpoint／停止，两项prepared保留。.cache/media-preparation-workspace-tests.xml／verify.log及原pytest目录保存；唯一失败仅一次窄复查1passed3.021s（workspace-recheck.xml）。原因未定位、旧save未改、未加重试；最终另修明确UI读批次取消后按钮状态，并相关28项通过，未重新跑完整。继续延期，不把新测试遇旧问题说成旧测试或整套全绿。

TD012补充（2026-10-07准备页面检查点）：20新后台／HTTP全部通过，合跑原23批次测试有4项状态保存／恢复失败（.cache/media-preparation-jobs-first.xml）。test_bad_middle_item_continues_and_repaired_item_reuses_frozen_batch、test_cancel_stops_remaining_items_and_explicit_resume_keeps_ids、test_started_analysis_is_reported_without_touching_stage_or_unknown_invocation、test_per_item_deadline_includes_probe_and_can_be_explicitly_extended仅一次窄复查4passed1.854s（.cache/media-preparation-old-failure-recheck.xml）。未定位原因、未更改旧保存或加入生产重试；按用户主线优先延期。本轮尚未运行整体验证，不能把此复查称整套通过。

TD004补充（2026-10-07跨素材检索）：真实三开发片的长负面词法查询“**不存在**的星际交易飞船维修机制”仍得到一候选，唯一共享bigram为“**存在**”，原facts含“仍存在”。证明有限检索不保证负面／整句意图，不代表录像包含该机制。证据ignored artifacts/project-retrieval-validation/report.json；程序与原单run排名未改，首次校验误假设应空已纠正，三原查询记录保留后再做最终验证，共七新项目查询。按用户优先级只记录、不在本轮循环修复；F006仍false。

TD012补充（同轮）：一次完整回归的旧test_coverage_is_reported_without_analysis_command_or_new_budget遇storage.batch_checkpoint，.cache/project-retrieval-tests.xml／verify.log留证；唯一失败仅一次窄复查1passed0.648s（old-failure.xml）。40新增联合检索全部通过，无生产重试／状态持久化修改，不重跑无变化整套。

TD012补充（2026-10-24全量恢复后）：一次全量3440 passed中4失败，其中`test_benchmark_source_clock_browser`非零PTS区间末停（30秒等待超时、currentTime 2.73未到3.178）、`test_saved_detail_actor_browser`[390]、`test_media_preparation_jobs`“准备项目须位于artifacts内”／另一次“取消范围400而非404”均只在18分钟高负载全量中出现，单独连跑3次／单独重跑均通过；原因未定位、未加重试。

TD012补充（2026-10-24 freeze-v2后完整verify）：3517 passed中唯一失败`test_detail_query_http::test_bad_match_requests_are_rejected_before_source_mutation[content_type]`为WinError10053本机连接中止，与2026-10-07记录同型；未定位、未加重试。

TD012假设（2026-10-25，未复现、未改代码）：`ui/media_preparation.py:preparation_project`以`(project / "timeline.sqlite3").resolve().is_relative_to(project)`防止数据库链接越界。Windows上`resolve()`需打开目标文件取最终路径；高负载下上一任务若尚未完全释放该SQLite文件，`ntpath.realpath`可能走非严格回退，并在两次错误码不同时保留`\\?\`前缀，使比较失败，表现为“准备项目须位于当前仓库的artifacts目录内”（续跑时数据库已存在，首次准备时不存在，符合只在resume等场景偶发）。候选修法：改为检查`timeline.sqlite3`本身`is_symlink()／is_junction()`（不需打开文件，且更严格），先写能稳定复现的测试（如在另一线程持有该文件句柄时调用）再改；未复现前不改生产代码、不称已修复。

TD012“取消范围400而非404”根因已定位并修复（2026-10-25 Claude Code）：修完10053后跑全部工作台POST测试，`test_http_submit_is_nonblocking_poll_and_explicit_cancel_scope`单独连跑3次失败1次，诊断显示对**不存在**的`artifacts/other`做`Path.resolve()`返回了`\\?\`前缀路径。原因：Windows非严格`resolve()`会两次查询系统，两次之间若父目录被正在运行的准备任务创建（或删除），两次错误码不同，前缀被保留，路径被判为越界。新增`infrastructure/local_paths.py`：`resolve_existing`对已存在部分只做一次严格最终路径查询，仅剥离标准盘符／UNC长路径前缀，缺失尾部按`abspath`去掉`..`后字面拼接；`is_link`以`lstat`判断链接／重解析点（失败即拒）。`preparation_project`改用二者。新增`test_local_paths.py`：并发创建父目录时旧`resolve()`每轮都出现错误路径（否则测试自动跳过），新函数0次；链接跟随与`..`字面化。修复后该测试连跑10次0失败，全部工作台POST相关11个文件254项通过。删除进行中的目录可能解析到`$Extend\$Deleted`，包含检查会拒绝，属失败即拒。同类`resolve()`调用的全仓扫查：2026-10-25工作流（4个扫查Agent覆盖`src`内约180处`resolve()`，每个候选3票对抗核实；另2个独立审查本次改动）。确认4处同类低危、失败即拒问题并已修：`detail_refinement_sidecar._confined`（首次精分析建目录时同项目检索／详情可误报“逃出项目”）、`local_embeddings._cache_path`及`embedding-requests`目录（并发写缓存的`os.replace`或首次建目录时可误判越界，进而丢弃已验证向量）、`static_observation_generation.generation_paths`（两进程首次建账本目录时冻结提案可永久带上`\\?\`路径而无法授权，改为字面路径——各组件已逐一核对非链接）、`project_search_files._directory`（并发首次联合检索）。另4个候选被否决（sqlite_store初始化、CLI批次、budget锁、resolve_project）。审查同时发现`resolve_existing`缺失尾部用`joinpath`拼接时`G:foo`类盘符／流名会被改写（P1），已改为遇含`:`或点名的缺失组件即报错拒绝并加测试；HTTP改动审查PASS（两P2：概率性回归测试、分块／非法长度仍不排空，均可接受）。第二轮两视角审查（opus／sonnet）再发现P1：悬空junction被`resolve_existing`当作缺失名，`preparation_project`接受后任务写到仓库外（审查者实证）；已改为缺失分支遇`is_link`即拒，并加悬空junction测试。第三轮两名对抗复核均PASS：各深度悬空链接、盘符／卷GUID／设备路径、拒绝访问目标全部失败即拒，约4500次并发创建下0误拒0外指。复核另报两项既有P2：①数据库硬链接到仓库外文件可通过——已按静态观察同规则拒绝`st_nlink>1`（删除中报告0，不视为硬链接）并加测试；②检查与使用之间若被刻意换入junction仍可改写目标（`cli/main.py:1284`与`MediaBatchFiles`再次`resolve()`未复核包含关系），完全关闭需句柄式目录打开，记为本条剩余项。修后受影响20个测试文件首轮出现1次Playwright`TargetClosedError`（Response.json时页面已关闭，具体测试未从截断输出中定位），重跑294 passed／0 failed／1权限skip（JUnit .cache/sweep-tests.xml）；视为既有浏览器测试偶发，未归因于本次路径改动。

TD012验证脚本report.json改写WinError5已复现并修复（2026-10-25 Claude Code）：单独连续改写2655次0错误；另一线程持续读取同一report.json时2474次中1250次`os.replace`报WinError5——根因是另一句柄（视觉细节试验里为外部进程，如杀毒／索引扫描刚写出的报告）打开着目标文件，而非固定临时文件名（工作流排名曾建议改唯一临时名，实测不解决，未采用）。`scripts/validate-temporal-gameplay.py:write_json`（视觉细节试验经它写报告）仅对WinError5／32有界等待重试（最多40次×50ms），其他错误照常抛出；新增确定性测试（另一句柄持有报告0.3秒时改写须成功，旧代码失败），持续读压测改写0错误。`validate-asr*.py`同类写法未见失败记录，未改。

TD012 WinError10053已复现并修复（2026-10-25 Claude Code单Agent）：`ui/server.py:do_POST`对错误Content-Type（及超出上限的请求）在读取请求体之前就抛错回400；Windows关闭仍有未读数据的套接字会发RST，客户端偶发拿不到400而报10053（同403路径早已因此先读完再拒）。8线程×50次压测：旧代码错误Content-Type 400次中2次10053；修复后先校验单一Content-Length、读完有界请求体再检查Content-Type／来源，超限请求体最多丢弃读取1MiB（`DISCARD_LIMIT`）再拒绝，两轮共1600次全部收到400。新增并发回归测试（每类200次须全为400）。跨进程状态文件占用仍开放。

TD005真实长素材资源实测（2026-10-25 Claude Code单Agent，零模型调用）：钟馗15分52秒1080p H.264（426MB）新项目`prepare-media`墙钟25.1秒，整个进程树（Python＋FFmpeg／ffprobe子进程，每250ms采样）峰值227MiB，952图／238计划窗、`modelInvocations`0；`inventory-sources`两段钟馗（共约22分钟）35.8秒、峰值226MiB，无共用画面。工作台任务清单7ms；该任务`/api/inspect`（时间线＋证据，400KB）新进程1.7秒、再次2.3秒，按线性估计一小时约7–9秒，与此前一小时合成5秒等待超时一致。cProfile显示主要耗时为加载时逐证据`_stored_artifact`两次`resolve()`（每次又重算run目录，约2.3秒）及完整性重算证据哈希（约1.8秒，属保护不删）。候选优化：每次加载只解析一次run目录、完整性与证据元组复用同一路径；触及存储路径边界，须code-quality-guard评估后再做，本轮不改。补充拆分（同日，完整verify并行负载下）：每次打开都会重算源视频哈希（426MB约0.32秒）、953个帧文件哈希（43MB约0.79秒，主要是逐文件打开开销）及路径解析（约0.48秒）；临时补丁实测“每store只解析一次run目录”可从约1.8秒降到1.35秒，余下主要是完整性哈希这一保护本身。若要明显改善一小时素材，需要的是“按文件身份缓存哈希”的设计决定（与TD008的大小／时间戳身份局限相关），不是路径微调；15分钟真实素材1.7秒可用，暂不改。后续（同日）：设计工作流（3方案＋2评审）选定“不放宽保证、只去重”方案并实施第A步，见[sprint](../archive/sprints/sprint-inspect-integrity-single-pass.md)：带查询的打开每文件哈希3次→1次，真实15分钟打开约1.7→1.0秒，词法检索约4倍提速；保证不变（每次打开仍逐字节核对）。本机没有真实一小时游戏录像，小时级真实数据仍待素材。测量回执在ignored `artifacts/td005-real-long-20261025/measure/`。

TD012媒体准备路径误拒已复现并修复（2026-10-25 Claude Code单Agent）：单纯持有句柄（独占共享或删除挂起）在本机NTFS上不复现；另一线程反复创建／删除`timeline.sqlite3`时，8秒9073次`resolve()`中约9%返回`\\?\`前缀路径或`G:\$Extend\$Deleted\…`回收区路径，均被判为越界——机制与假设一致（文件处于删除挂起时`_getfinalpathname`失败，非严格回退的两次错误码不同而保留前缀）。修法：`preparation_project`改用`os.lstat`只读目录项判断数据库是否为符号链接或任意重解析点（含junction），不再打开文件；`lstat`其他错误按链接处理（失败即拒）。新增两测试：1秒并发建删下检查必须一直通过（旧代码以原中文报错失败、新代码通过），以及数据库为链接时拒绝（无符号链接权限时用junction，旧／新代码都拒绝，边界未放宽）。`test_media_preparation_jobs.py`22项全通过、Ruff／格式／mypy通过。`ui/benchmark_workflow.py:_project`有同形`resolve()`检查，但只针对已存在且使用中不会被删除的数据库，本轮不改；跨进程状态文件占用与WinError10053仍开放。

TD012补充（2026-10-25跨改动审查P2）：工作台`preparation_project`已用`resolve_existing`，但`cli/main.py:execute_prepare_media_batch`仍对项目调用`Path.resolve()`；并发建目录时冻结计划可能存下`\\?\`前缀路径，之后续跑永远对不上项目而失败即拒（不写错位置、不花钱，但该批次无法续跑）。已改为`resolve_existing`，解析失败报`input.media_batch`；`test_media_batch`／`test_media_preparation_jobs`／`test_local_paths`共63项通过。同轮发现下层`infrastructure/media_batch_files.py:MediaBatchFiles.__init__`对项目与批次目录又各做一次`Path.resolve()`（同一竞态，失败即拒为“批次项目身份不同”或“批次目录超出项目”），一并改为`resolve_existing`，解析失败按越界拒绝；含浏览器准备页共69项通过。

Record debt when it is discovered; do not hide it in a passing feature. Review related entries during each sprint and close them with a tested change.

| ID | Found | Severity | Impact | Proposed fix | Status |
| --- | --- | --- | --- | --- | --- |

| TD001 | 2026-10-03/F002 | medium | 已识别showinfo／双ashowinfo记录已改流式消费，不再按完整日志16MiB拒绝长素材；未知诊断行与单行继续受限 | 一小时合成带音轨、63.2MB时间记录／3600图／168752音频分段通过真实FFmpeg、保存及第二进程回读；取消／超时／错误回收和完整1912／1权限skip通过。真实游戏小时性能与全进程峰值由TD005继续跟踪，见sprint-long-footage-media | resolved; synthetic-hour capacity verified |
| TD002 | 2026-10-03/F002 | medium | 缺精确 stream start/duration/timebase 的容器被明确拒绝；2026-10-25 Matroska／WebM缺`duration_ts`已改为逐包`max(pts+duration)`补探测（MP4不变），真实6分钟钟馗MP4无损转MKV经CLI准备成功（406.762秒对MP4 406.7627秒） | 见media-processing.md；仍缺start_pts或timebase的容器继续拒绝；工作台内置Chromium已实测播放零起点MKV，非零PTS MKV的验收页自动映射未验证（TD006）；2026-10-25起目录扫描（`inventory-sources`及`validate-media／storage／asr -AllLocal`）共用`domain.media.LOCAL_VIDEO_SUFFIXES`（.mp4／.mkv／.webm），真实目录含MKV／WebM实测全部发现并精确探测 | partial: Matroska/WebM supported and previewable in Chromium; acceptance-page mapping exact for zero-start MKV/WebM and audio-late WebM, other Matroska clocks fall back to manual (tested); other clockless containers open |
| TD003 | 2026-10-03/F000 | release prerequisite | 当前 FFmpeg 是复制副本，固定 hash 不等于分发来源/许可证完整。2026-10-25本机识别：`ffmpeg version N-123317-gc1be2107c9-20260310`，gcc 15.2.0 crosstool-NG交叉编译、`--prefix=/ffbuild/prefix --enable-shared`，形态与BtbN FFmpeg-Builds的win64 GPL shared自动构建一致；含`--enable-gpl --enable-version3`及libx264／libx265等，分发须按GPLv3 | 2026-10-25联网只读核对（GitHub公开tags页，未下载任何文件）：BtbN对较早日期只保留每月末构建（如`autobuild-2026-02-28-12-59`、`autobuild-2026-03-31-13-11`），本机2026-03-10当日构建已不再发布，**无法从原来源重新取得同一份**。因此发布前须改为固定一个仍可取得的构建（月末autobuild或发布系列），经用户许可下载后在toolchain.json写入地址与SHA256，并以新构建重跑媒体／存储／源时钟检查；现有副本继续仅供本机开发。原计划：发布前在toolchain.json固定该构建的可取得下载地址与SHA256（未联网核对，不推定具体发布资产）、审查 GPL 与第三方 notices；保持项目内安装 | open |
| TD004 | 2026-10-04/F005 | high before F006 | v4有限否定规则已排除Atom jump的明确否定候选；Boss/射击/汽车维修hybrid为空，但pure semantic仍误召回，阈值未用人评校准，不能证明U10 | 冻结独立人评/主稀疏负例查询，测否定/混合语义覆盖、pure semantic负例和片段边界 | open |
| TD005 | 2026-10-04/F005 | medium | 1024整次请求限制已解除，固定batch=1；真实小时游戏全链路、总进程峰值及source hash I/O待测。一小时合成准备续跑的文件核对／映射重建仍25秒；素材任务清单metadata读取已独立，一小时完整详情首次5秒等待超时，实际打开耗时尚未验证，不循环优化 | 已有2051文本／1280事件及真实E5 1281文本18.6s／2.6s证据；一小时合成实际本地准备／保存33秒、续准备25秒未重新抽帧、独立进程读回，见sprint-media-preparation与sprint-long-footage-media。2026-10-25真实长素材实测见下方TD005段；另择阶段优化重复核对。2026-10-25跨改动审查（code-quality-guard PASS）记一P2已知限制：第A步后带查询打开只在`inspect_run`哈希一次，`record_search`保存检索记录前不再重哈希，若检索（本地向量可能数秒）期间证据或原片被替换，该检索记录仍标`timeline_verified=True`；下一次打开会完整重核对、基准路径仍完整重哈希，不会带出错误身份。同日已修：`cli/main.py:execute_search`在时间线核对后（复用或新载两分支）记录原片与全部证据的(inode, size, mtime_ns)，保存前再取一次，有任何变化或文件消失即改为完整重哈希（被替换则`storage.integrity`拒绝保存）；只会多哈希、不会少哈希。新增`test_a_file_replaced_during_the_search_is_hashed_again_before_saving`（旧代码保存成功即失败、新代码拒绝），检索／工作台相关20个测试文件全部通过；单Agent改动（只收紧），未另派独立审查 | partial: real 15-min resources measured; real hour-long footage unavailable locally |
| TD006 | 2026-10-04/F007 | medium | 2026-10-24两验收页已交付实证Chromium／MP4非零PTS及异步A/V自动映射，条码画面oracle、动态有效态和旧包复用通过 | 已测切片交付；无画面／未知仍手动，其他浏览器与更广编码兼容未验，见report-2026-10-24-source-clock-mapping.md；2026-10-25容器扩展：零起点MKV／WebM及音频晚起WebM自动映射逐帧通过，非零起点MKV／WebM与音频晚起MKV确定性退回手动（新增3个回退测试，同文件39项全过） | open（已测自动映射切片交付，广泛兼容待验） |
| TD007 | 2026-10-04/F009 | high before F006 | v4有效多帧JSON仍可能跨镜头关联、下落/jump歧义、标签/不确定性矛盾；静帧幻觉被拒绝使窗口失败，4秒跨度不能覆盖长动作/Boss遭遇 | 冻结真实动作/切镜/静帧样本，比较更合适视觉Provider与事件表示、候选精分析/长窗口；保留失败与全部费用，独立人工验收；2026-10-26本地`detect-shots`（shot-boundaries-v1）可量化跨镜头：长钟馗272窗中41窗（约15%）的输入帧来自不同镜头，469事件中7个跨切换；只报告不改窗口，阈值未经人评，见sprint-shot-boundaries.md；2026-10-26离线归因（只读、仅汇总、未据此生成查询或标签）：41个跨镜头窗中39个在过场段（0–130秒、715秒后），玩法段仅2个；过场段内跨镜头与单镜头窗拒绝率2.6%对3.0%、每事件玩法标签0.70对0.71，跨镜头窗只是切成更多更短事件（每窗2.05对1.21）；uncertainty字段97–100%都填、不能区分。结论：本素材跨镜头不是玩法理解差的主因，按镜头切窗口的付费提案暂无依据，TD007改进应转向长动作／跳落歧义等 | open |
| TD008 | 2026-10-04/F007 | low | 源/证据hash缓存依赖文件大小/mtime等身份变化，不能发现元数据完全不变的同大小外部改写。2026-10-25本机实测（项目CPython 3.13.16／Windows）：`st_ctime_ns`等于创建时间（`st_birthtime_ns`），写入后不变；因此`ui/media.py`的签名`(dev, ino, size, mtime, ctime)`识别不了“同大小原地改写并恢复修改时间”。工作台详情／检索的完整性检查不依赖此签名（每次逐字节核对，TD005第A步后仍如此），受影响的只是视频预览的已核对缓存 | 2026-10-25已修普通情形：新增`infrastructure/file_identity.py:change_time_ns`，Windows上经已打开句柄读NTFS ChangeTime（文件系统对任何数据／元数据改动都会推进，包括恢复修改时间那一步本身），签名前后各取一次；非Windows沿用`st_ctime_ns`（本就是变更时间）。新增回归测试`test_verified_media_detects_rewrite_with_restored_times`（同大小原地改写＋精确恢复访问／修改时间，旧代码不报错、新代码拒绝）；每次调用约2.6微秒。剩余：刻意经原生接口连ChangeTime一起伪造仍防不住，FAT类卷ChangeTime可能恒为0时退化为原签名；需对抗此类时仍应强制重验 | resolved for ordinary rewrites (restored mtime); deliberate ChangeTime forgery out of scope |
| TD009 | 2026-10-05/F010 | high before detail acceptance | V5/V6紧凑事实可描述细节，但自由文本RRF不保证条件全部满足/同一主体/同一部件；恶魔领主复合例V6仍hybrid8局部候选，uncertainty不能抵消facts误分类，E5截断512token；2026-10-24独立静态声明导入／检索已交付，自动生成与真实外观质量未验证 | 按actor-detail-matching-spec实现候选sidecar精分析与同actor/part AND、共同支持帧和uncertain保护；合同先冻结，再Provider/预算与Store/UI；独立复合人评，静态索引另立事件类型，不删除动作保护 | open |
| TD010 | 2026-10-06/F005 | medium; resolved by later retrieval work | 正文明确否认某动作时裸mechanicTag曾可盖过否认保护（人工夹具17/18复现） | 2026-10-24复跑原复现`artifacts/action-tag-support/tag-denial-repro.py`（复制到.cache/td010作为pytest运行）：lexical／hybrid／semantic×6例18/18通过；由2026-10-22检索否认／标签噪声过滤改动覆盖，另有test_retrieval_local_completed_td010真实demo回归 | resolved (verified 2026-10-24) |
| TD011 | 2026-10-07/F002 | low; local shell compatibility | 从当前Codex PowerShell 7环境拉起Windows PowerShell 5时，媒体校验包装脚本遇Get-FileHash不可用；移除继承模块路径也未解决，不继续反复定位 | 当前使用已有PowerShell 7执行同一脚本和真实入口验证，不改全局环境／安装组件；后续需验证独立Windows PowerShell 5环境，不能称其通过；2026-10-25本机独立Windows PowerShell 5.1.26100（无PowerShell 7）从bash直接调用`test-media.ps1 -SourcePath artifacts/td002-probe/zhongkui-6min.mkv`退出0（407图、音频0间断），`Get-FileHash`来自Microsoft.PowerShell.Utility正常；完整`verify.ps1`同环境通过。原失败只在PowerShell 7父进程传入模块路径时出现 | resolved (verified 2026-10-25 in standalone Windows PowerShell 5.1) |
| TD012 | 2026-10-07/F006 | low; intermittent verification environment | 2026-10-29跨进程状态占用最后两入口已修：验收status.json与批次state.json复用约1秒有限等待，短暂占用后正常保存，持续占用有界报错、原状态与准备输出保持；旧同进程锁／路径与10053修复保留。 | 见[sprint](../archive/sprints/sprint-workflow-status-retry.md)：真实独立进程占用、身份/原字节保持及路径变链测试，新增21项；55项工作树定向与主树FFmpeg相关回归通过；Sol/high分两段审查PASS。 | resolved 2026-10-29: bounded cross-process status/state file waits; original locks, identities, atomic writes and failure propagation preserved |
| TD013 | 2026-10-07/F002 | low; before first task only | 批次plan已冻结但SQLite尚未创建就中断时，resume的原项目存在性检查拒绝；尚无已创建任务，不影响已有任务恢复 | 保留批次冻结资料，恢复环境后重新提交清单；后续明确仅对未创建任务的批次放开初始化，不能重建已丢失DB中的分析或未知费用。由本轮代码路径检查发现，未宣称真实硬杀在此窗口验证；2026-10-25已按此规则实现：`cli/main.py:require_resumable_project`——数据库缺失时，仅当项目顶层只有`media-batches`（及`.analysis-writer.lock`）、其下只有本批次、本批次目录只有四个冻结文件（及锁）时放行，取批次锁后再复核一次；工作台续跑走同一规则。新增5个测试（冻结后中断可续跑、store打开中断只留锁可续跑、runs／state／其他批次／WAL任一痕迹拒绝、持锁前出现痕迹被复核拒绝、工作台续跑及拒绝提示），code-quality-guard（opus）PASS，三项P2（测试覆盖、文档与工作台一致、错误码）已处理 | resolved 2026-10-25: unstarted frozen batch resumable (CLI and workspace); any other trace still refuses |
| TD015 | 2026-10-24/F000 | medium; verification gate | 2026-10-24已恢复：静态门禁（ruff 43项、format 30文件、mypy 50项，均2026-10-22引入）修复；全量从“20%处无限挂起＋大量失败”恢复为3440 passed／4 failed／3 skipped，其中3项为高负载下TD012既有偶发、单独连跑通过，第4项（前序测试泄漏sqlite连接）已修 | 见sprint-verify-gate-restore.md；剩余偶发归TD012 | resolved; 2026-10-25 full verify green (3538 passed, 0 failed) |
| TD016 | 2026-10-24/F005 | high; delivered feature regression (fixed) | 2026-10-22合同提交7aad0df后，多录像联合检索hybrid／semantic（含“已有细节”）在保存时被“单任务检索投影缺少embedding”拒绝：`cli/main.py`为渲染候选行临时构造的单任务结果未带联合检索的embedding身份。真实demo复现后已修并实跑成功 | 修复见sprint-verify-gate-restore.md | resolved |
| TD017 | 2026-10-25/F006 | low; display only, gate unaffected | 验收就绪摘要（`application/acceptance_readiness.py`）两处只影响显示：①只读最新100个任务、忽略`hasMore`／`total`（第138行附近），项目超过100个任务且唯一已完成任务较旧时会误报“没有可检索的已完成运行”；②`userDecisionsPending`固定写`A_or_B_or_D_coverage_gap`（第192行附近），没有覆盖缺口的项目也显示“长钟馗3个拒绝窗口待决定”，且`test_empty_project_blocked_no_runs`当前断言该行为。关联选项与冻结／关联检查另行构建，验收结论不受影响 | 修法：分页读完全部任务或给出“部分快照”提示并显示总数；仅在确有覆盖缺口任务时给出A/B/D待决定并写出具体任务ID（需同步改该测试）。来源：2026-10-25第二轮验收流程审查工作流（P2） | resolved 2026-10-26: readiness reads every task page by default (explicit page → partialSnapshot/unknown_partial_task_snapshot, never "no searchable run"); A/B/D decision only when a coverage-gap run exists; UI labels generic; targeted tests pass |
| TD014 | 2026-10-07/F006 | medium; workflow status display | 读旧running后worker落终态释放锁导致误报interrupted的竞态已修复 | 2026-10-23取得空闲OS锁后持锁重读；29项完成／失败交错、真实中断／错误释放及HTTP／版本选择通过，86原资料不变；见[报告](../archive/reports-2026-10/report-2026-10-23-acceptance-state.md)。未重跑整仓或将其他存储／HTTP问题视为解决 | resolved stale-snapshot race; targeted verification only |

TD012补充（2026-10-07多素材准备）：定向批次state替换也偶发storage.batch_checkpoint，保留.cache/media-batch-behavior.xml／complete-targeted.xml；最终23新增在一次完整回归均通过。该次旧HTTP oversized请求WinError10053失败，.cache/media-batch-tests.xml／verify.log保留，唯一失败一次窄复查1passed0.981s（old-failure-recheck.xml）。没有定位环境原因、加生产重试或重跑无变化全套，继续按用户优先级延期。

TD012补充（2026-10-07统一验收入口）：完整回归两旧media-preparation-jobs检查分别出现项目路径资格拒绝和取消范围400而非404，原代码未改，原因未确定；.cache/benchmark-workflow-verify.log保留。一轮窄复查连同新增能力声明同步检查3passed2.22s（recheck.xml），不称两旧问题已修复、不重跑整套、不放松路径边界。旧health预期未包含新能力属于本次合同检查同步，已改测试，不归入环境债务。

TD012补充（2026-10-07冻结来源选择）：相关定向检查中的旧test_actual_os_lock_blocks_duplicate_and_released_ownership_is_interrupted在读取status.json时PermissionError，原输出.cache/benchmark-run-picker-focused.xml；生产执行锁／保存路径未改，原因未定位。保留影响与复现入口，做一次窄复查后继续主交付，不通过生产重试掩盖，不把复查通过称为原因解决。

2026-10-08检索候选依据完整回归补充：2345项，2339passed／4failed／1error／1权限skip，533.585s JUnit，.cache/search-detail-full.xml及full-verify.log保留。四个旧版本选择检查（含一个fixture setup error）在既有步骤返回interrupted而非finished，归入TD014同一完成时序；旧批量准备页面仍返回“本次准备停止”而非部分准备，归入TD012。本轮32新增全部通过，源码没有改这些工作流／批次模块，原因未解决。按用户主线优先，本轮不再次窄复查或重复完整、不自动重试或宣称整体全绿；继续包／实际现用及下一检索覆盖交付。

TD012补充（2026-10-24 TD006扩展组）：275项273通过／2失败。test_registration_saves_exact_inputs_reload_and_no_overwrite的登记输出成功，但ui/benchmark_workflow.py:584写终态status.json的os.replace遇WinError5，步骤随后显示interrupted；test_http_registered_source_range_csp_and_reference_import的生产导入成功，但HTTP返回缺busy，根因未证明，不直接归为前项或TD014旧快照竞态。原源码未改，原JUnit artifacts/dsh-source-clock-mapping-20261024/tests-r2.xml及run-3e6f6592日志保留。单一Sol/high确认独立页面映射不依赖这两失败；工作台整流程不能称通过，继续用该工作台步骤前优先处理。核心定向回执另存；唯一两项窄复查只作probe，即使通过也不称原因解决。

| TD018 | 2026-10-31/P008 | high; disk exhaustion | 变速前置音轨测试在26秒内生成58.29GiB NUT；无落盘限额，失败目录和已集成工作树长期保留。用户未手动删除但活动narration-integration消失，来源未证实 | 已释放58.29GiB，FFmpeg -fs/文件动态预算(8MiB–2GiB)/目录4GiB/余量2GiB、退出复核、失败NUT与测试fixture回收通过相关回归及独立限定PASS；两棵已入库工作树已退役。历史未知改动副本逐项核清后退役，活动目录消失继续只读归因，不影响主树与用户素材；见[sprint](sprint-cache-reclamation.md) | resolved: protection delivered; 2026-10-31 all 60 legacy worktrees retired (uncommitted edits kept as snapshot commits on their own branches, duplicate toolchain copies byte-verified before removal); narration-integration was created nested inside narration-mix; 8 small .worktrees stubs remain locked by Codex sandbox ACL for the cache-cleanup owner |
| TD019 | 2026-10-31/P026 | low; narration edge cases | 关键评估P2：①取消请求只在内存，接受取消后、写终态前进程硬退出，新进程可能把已取消旁白提升为completed（毫秒窗口）；②sapi_narration每次读取整读WAV并重复哈希，长旁白使历史列表/版本链变慢；③祖先挂过后又移除的旁白资产被篡改时，后代版本链仍校验失败（与配乐语义一致） | ①取消先原子写cancel-requested标记，get/verify遇标记判interrupted；②改流式hash_file与分块PCM检查；③保持链完整性语义并在创作指南说明 | resolved: 2026-11-01 persisted cancel marker honoured on restart promotion, chunked hashing/PCM checks; ancestor chain integrity kept by design |
| TD020 | 2026-11-01/P020 | low; extraction coverage | 活动规则提取为离线句式匹配：未覆盖的写法一律返回“未识别”，必带/可选话题与禁止事项只按关键词判断 | 积累真实活动规则样本做回归集；复合时长按分+秒合并；扩展自…起/截止标签/OCR杪→秒/≧；必要时获批后用模型二次核对 | resolved: 2026-11-01 corpus ≥60 lines + 自…起/OCR/全角/禁止类句式；未识别不猜；模型二次核对仍需许可故不纳入本债 |
| TD021 | 2026-11-01/复审 | low; robustness | 复审剩余：.building-*清理、make-proxy错误分类、知识库 local_files 复用与消失文件容错、xmeml 变速 | 清理/CLI/知识库 helper/xmeml timeremap 结构；Premiere 真机导入需有软件时人工 | resolved: 2026-11-01 local_files bounded/exclusive + mtime race skip; xmeml timeremap XML (Apple/Premiere dialect) + structure tests; live Premiere import still non-claim |
| TD022 | 2026-11-01/复盘 | medium; red tests on main | 2026-11-01 T23 给渲染器加了 `presentation` 参数，5 个测试文件里的假渲染器没有跟进，导致约 37 个创作/旁白/发布包测试在 main 上失败（产品代码本身无误） | 假渲染器补上 `presentation=None` 并透传 | resolved 2026-11-01: fakes updated; test_render_checks_effective_audio_receipt passes without xfail |
| TD023 | 2026-11-01/复盘 | medium; architecture | T17 窗口级片段缓存让 `application/analysis.py` 直接导入并实例化 `infrastructure.window_segment_cache.WindowSegmentCache`，违反分层（应用层做 I/O） | 纯函数（cache_key/fingerprint/remint_events/digest）移到 application，缓存读写经端口注入；分析靠近付费调用边界，改前要有定向测试 | resolved 2026-11-03：纯函数（键、指纹、重铸事件）移到 `application/window_segments.py`，文件缓存经 `AnalysisPorts.segment_cache` 端口注入（CLI 构造，根目录不可用时只关闭复用）；架构测试放行名单清空；新增 `test_window_cache_port_reuses_identical_windows_without_vision_calls`（第二个项目相同窗口零次视觉调用）。 |
| TD024 | 2026-11-01/复盘 | high before F006; retrieval regression | 11-01 TD004 离线别名与闸门提交后，`test_retrieval_negation.py` 4 条用例失败：泛描述被整体过滤、仅标签事件不可搜、否认动作挡住其他动作命中、TD010 混合语义金样 | 对照 455ea7a..1fcd941 的 retrieval 改动逐条判定是代码回归还是测试过时；修复前不再追加别名闸门 | resolved 2026-11-03：逐条判定。① 已否认跳跃、但带 attack 标签的片段搜“攻击”被语义闸门挡掉，属于代码回归，已修：语义闸门对不在“标签滥标名单”里的动作（attack）认可标签证据。② 泛描述（如“打开背包”）搜“跳跃”不再返回，③ 只有 jump 标签的片段不再返回：两条都是 TD004 为精度有意改的（真实素材里 jump/move 等标签标得太宽），测试过时，已按现行设计改写，并补了“只有 attack 标签仍可搜到”的用例。xfail 已移除。 |

| TD025 | 2026-11-05/J1 | medium; preview usability | 原单video切镜及转场预览与导出不一致 | 2026-11-06工作分支已实现双槽预加载、整数输出帧布局、dissolve/三角源音增益；三速真实媒体与18张导出对照、FFT方向、缓冲/退出及非法布局回归通过；root组合58通过；manifest占用修复后完整verify4874通过/7跳过，已合main。真人设备卡顿和全音轨ducking一致性仍待验 | partial: dual-slot dissolve locally verified; full gate passed; local sidechain preview verified 4899/7; broad device/user quality pending |

| TD026 | 2026-11-09/真实动态策划 | high; paid-result evidence | Provider完成后应用验证/编译失败，只留reasoning.failed，未保存parsed output/具体异常，无法离线诊断已付费结果 | 指定单次许可已耗用；原失败回执/账本不可改或重发。下一切片在应用验证前用既有不可覆盖文件/receipt保存Provider parsed output并保留受控校验错误，以fake验证旧记录兼容，不能伪造丢失原文；实证见.cache/scratch/j1-dynamic-plan-authorization/outcome.md | resolved: retention shipped (e15e39e) and used 2026-11-09: the authorized send's retained output diagnosed the fingerprint mis-copy offline (fix 1838938); the original 11-09 lost output stays unrecoverable, no retry |
| TD027 | 2026-11-10/P029 | low; receipt verification | 渲染回执校验（creation_jobs verify）不把 receipt.presentation（安全区/角标/字幕样式）与请求重算的 PresentationOptions.receipt() 比对；篡改该字段不会被发现（2026-11-10 字幕样式审查发现，既有缺口） | verify 时由请求重算 presentation 回执并逐字段比对，旧回执无该键时按无 presentation 处理 | resolved: 2026-11-10 verify 由请求重算 presentation 回执比对（字幕样式仅在实际烧入时计入）；注入回执的样式/角标被识别为interrupted |
| TD028 | 2026-11-10/测试 | low; browser test flake | 浏览器测试用 create_server(127.0.0.1, 0) 取随机端口，偶尔拿到 Chromium 禁用端口（如1720）导致 ERR_UNSAFE_PORT 假错误（2026-11-10 单项复跑即过） | 测试服务器取端口时跳过 Chromium 受限端口列表，或固定从安全端口段分配 | resolved: 2026-11-10 create_server(port 0) 与桌面宿主 FreePort 均跳过 Chromium 受限端口；本机动态端口段为1024起，真实用户同样可能遇到；回归测试+桌面构建Smoke通过 |
| TD029 | 2026-11-12/P019 | medium; conservative budget scope | AI需求理解尚无视频job：固定brief-unassigned消费计入所有视频，新brief按全部历史创作消费检查¥1上限，累计到限后规则兜底；安全但过度收紧 | 引入真实工程/草稿身份，将需求调用与后续策划/导出关联到同一预算键；旧账本保持只读兼容 | resolved: 2026-11-14 显式作品身份贯通需求/策划/采用/修订/导出；跨月单作品及共享月度并发预算已验，旧记录不改、坏链保守计费；full 5294过10跳，旧草稿保持保守兼容 |
| TD030 | 2026-11-15/试听 | low; intermittent browser audio sync assertion | 18e9e2d完整检查5363过10跳1失败，配乐相位误差0.130665秒超0.12秒 | 播放中按输出时钟纠正循环相位，保留原容差与暂停/转场/旁白/配乐断言 | resolved: 2026-11-16已集成Grok同步修复；主树原图测试与循环回绕/受控0.45秒偏移共3 passed（pytest-20261116-201436），非重试或放宽容差；原全量失败记录保持 |
| TD031 | 2026-12-06/Studio 分层 | medium; UI 调用 CLI | 素材准备、检索和验收基准曾依赖 CLI 接线 | 迁移到共用基础设施服务，通过原 CLI、HTTP 与浏览器用例复核 | resolved: `tests/test_architecture.py` 禁止 UI 导入 CLI，无例外 |
| TD032 | 2026-12-11/检索规模 | high at scale; slow semantic search | 每次语义检索逐条读 JSON 向量缓存并用纯 Python 余弦，约 1.5 ms/条，20k 条热检索 34 s（E4，证据台账 D-02） | float32 矩阵向量库，旧缓存只读迁移（Codex 计划 R0） | open |
| TD033 | 2026-12-11/文档与门禁 | low; misleading docs | 架构文档曾写 `LlmProvider` 做查询扩展/重排（未实现）；`prompts/` 为空；domain I/O 禁令比文档窄（D-06、D-09） | 架构文档已改正；prompt 文件化（A7）；盘点后再定是否扩大禁令（DOC-1） | partial: architecture.md 已改 |
| TD034 | 2026-12-11/任务恢复 | medium; unverified | 分析任务注册表只在进程内存（`ui/analysis_jobs.py:302-306`），重启后界面任务句柄能否恢复未核对（D-05） | 开发机核对；不能恢复则持久化（DOC-1） | open: needs dev-machine check |
| TD035 | 2026-12-11/旧版独有功能 | medium; features hidden in legacy pages | 活动规则解析、创作统计、候选镜头预览、旁白停止、旁白文本下载只在旧版页面（D-08） | 后四项迁入 Studio（UI-C4）；活动规则解析等用户决定 | partial: 2026-12-11 四项已迁入，真实素材点测待开发机；活动规则解析待决定 |
