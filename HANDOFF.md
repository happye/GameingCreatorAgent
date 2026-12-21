# HANDOFF（覆盖快照）

## 最近一次会话（2026-12-21，北京时间）· main

用户已确认平台包导出下载、90 秒手工版剪辑及动效。用用户定稿验选镜，暂不评自动写稿。[三片对照](docs/exec-plans/director-acceptance.md#gaps)已拦下《无限暖暖》2 分 09 秒的误配。三份方案在 `.cache/scratch/auto1218/verified21-*-plan.json`。本轮未手选镜头，50 句缺画面或没核实，三条均暂停出片。宣传片 4 段、实机 1 段分析失败，不能重发已有付费请求。后续留意多动作长句整句被拦和氛围镜头误用。

工程 53/60，部分 7，正式分项质量 0/60。J1–J3 不变。12 月 20 日的旧版在 `.cache/scratch/auto1218/自动审片终版/`，仅供本轮同屏对照。P059 [GIF 暂停、跳转与成片](docs/exec-plans/studio-feature-connection.md#gif-preview-clock)已复验交付。P060 [独立插入与外部特效](docs/exec-plans/studio-feature-connection.md#director-supplied-assets)两条入口和本机机制已验，真实导演按原稿取舍待验。已跑定向，未发布、未跑全量。

「素材」集中显示批量分析、费用、未分析片段和文档导入。跨项目复用只在本机 artifacts 下的工作台项目间查找。游戏资料存在 `.cache/workspace/knowledge/`，自动剪片按游戏和稿件检索。界面与口播按[给创作者写中文](docs/references/creator-language.md)核对。

## 下次接手

- 产品按 [V3.1 执行总表](docs/exec-plans/studio-roadmap-v3.1.md) 的 B 至 G 组继续。当前结论见 [STATUS](STATUS.md)，按功能编号查[联通清单](docs/exec-plans/studio-feature-connection.md#b-review)与[离线看板](docs/progress/index.html)。默认脚本启动开发版。
- 审片优先看[关键句取景、节奏与字卡](docs/exec-plans/studio-roadmap-v3.1.md#native-review-correction)。P054 [按句找片与本机复看](docs/exec-plans/studio-feature-connection.md#script-visual-review)待补、自动匹配两种入口均已接通。下载 JSON 留存全部采样帧时标、摘要和引用标记。本机 2B 有误判。百炼 Qwen4-Max 已接解析与候选复核，DeepSeek 理解需求及写稿。《心动小镇》90 秒为人工排镜参照。整片粗剪不代表语义选镜，首版须核对区间和旁白时钟。
- P014 [未打包向量基准](scripts/spikes/README.md#e4-retrieval)已有改善，已打包热缓存与真实长库端到端另测。保持原精度，float32 曾改变近同分顺序。P015 [验收单](src/gamingcreator/ui/static/video-retrieval-acceptance.html) 可恢复半填记录，独立人工参考仍 0/8，开发样本不计入。
- P016–018 旧观察、引用版本和原件回查已有本地证据，未验真实模型带引文稿。P033 已核混音包、音轨时钟及[匹配成片字幕字色与粗体](docs/exec-plans/studio-feature-connection.md#matched-itt-style)；商业剪辑器往返、P053 跨版本多步恢复待验。P039 已补[三个依赖的许可正文](docs/exec-plans/studio-feature-connection.md#pinned-python-license-texts)，干净机、签名和分发审阅待验。已保存三镜交叉剪断点只在同版重验；[E2](scripts/spikes/README.md#e2-read-only-saved-crosscut) 模拟规划器能按真实证据分支，不代表真实模型会自主选工具。P054 Linux Piper 仅内部试听。未获新增发送许可的补窗和《蓝色星原：旅谣》不自动续发。

## 验证断点

前轮交付 P029、P052、P008、P047、P019、P045、P048、P049、P044，各有真实工作台/本机入口定向证据，见[联通清单](docs/exec-plans/studio-feature-connection.md#multi-source-word-caption)至[活动成片重开](docs/exec-plans/studio-feature-connection.md#campaign-reopen-aspect)。P049 明确框选才用超过整帧的原观察，裁掉末帧则不写该卖点；实测两版及本机 ZIP，不是投放验收。Phase 0 F006 仍缺独立样本/人评，F009 和 F010 仍缺真实时序模型和原画面核对。

最近完整检查于 2026-11-17 中止，中止前观察到失败。已有定向结果单独有效。仅在用户明确要求时全量或 Release。失败节点可用 `./scripts/quiet.ps1 retry <清单路径>`。保留 verify 清单原名以沿用警告即错误。旧清单如已截断，按原失败条件选对应测试函数。费用范围见 STATUS 和根规则。
