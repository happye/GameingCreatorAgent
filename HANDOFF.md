# HANDOFF（覆盖快照）

## 最近一次会话（2027-01-02，北京时间）· main

[工作板](docs/progress/index.html#study-map) · [自动对照](docs/progress/shot-review.html) · [实验台账与脚本](docs/exec-plans/shot-experiment-log.md)

[批量换镜复核](docs/progress/vision-batch.html)用 .cache/scratch/batch05。基线 long02，版本 b00b0943ad2e479c8f6682a9b1cf3067，渲染 47a5060018cc49e2a51309aca6763efb。22 句自动换两处，23 镜，字幕不变，解码通过。两版都看得到目标，未证明画质或选镜提升。三稿绑定 2、2、0 条，保留锁镜。定向 9 项通过，追加核数后定向 1 项通过，pytest cache_dir 警告。未跑全量。

保留 eyes04c、eyes05、clocks03、events05、panels05、events06、cuts07。颜色变化只提示。观察 observe08/red 读对 47/58，自动定位两次掉血。voice09 对照实声配音和自动小窗，任务 3e1c167afe9c45c7ab31b331c8806b19，成片 19add16ebcbf4389974aa824a23392d4。绑定脚本加 --inset --studio。两版各 355 帧，成片复识别差约 23、13 毫秒。定向 10 项及补测 1 项通过。hud10 已全片扫连击栏，双值 21/22，补帧留三组。SAPI 时钟实声版 d4bca5ccd9dd488fa546203f9ebb0a92，12 项定向通过。下一步将离线准备接回工作台。不要用人工时间替代自动路径。

## 1 月 1 日历史对照

[工作板](docs/progress/index.html#study-map) · [逐镜对照](.cache/scratch/compare02/index.html) · [台账](docs/exec-plans/shot-experiment-log.md)。原版见 f83a6b54，素材与原件保留。本机入口为剪辑 → 自动剪整片。

## 上轮手动调整

暂停无稿生成优化。工作台「剪辑 → 自动剪整片 → 本机按稿粗剪 → 查看镜头 → 核对动作帧和口播」支持标记两处时间、镜内调序和撤销。连续动作不能用调序。对齐产品函数在原作品另存版本 cba903d8044842e897fb4b74f9d8e594。渲染 ae335bfccbd84c60b3ae2f36feb1631c 已解码，字幕哈希不变。词音来自 .cache/scratch/clocks03，人工选择动作帧，未自动识别。

[开发复核](docs/progress/shot-review.html)读取 .cache/scratch/align03/queue.js。82 段中 14 处描述缺项，抽查 42 帧。新选镜规则未重导全部旧片。5 项定向通过，pytest cache_dir 警告。无正式人评，禁止改 passes。

## 上轮可复看

每行是 .cache/scratch 子目录、版本和渲染任务，媒体位于 .cache/workspace/creations/jobs/任务/result/video.mp4。

- lock02　c34131f7a1964708807dfa818672b4cf　0f744a2122b340898d2d34060a7ec8da
- story02　70c76311f1ed4d3190a55b6eb96ff04b　50404aab069948bfb50a1a6809f244b1
- director02　2722dac527584443ba0f754699bd5ec5　facf0ff2da7f4bfcaaf3944883f5e5c4
- long02　6ddaee029ea540058f1b2bc105895b63　5b0ec647a1d5468f9ed26b3aa653932e

前两版沿用原稿与时钟。复核优先策略导致重复上升，默认关闭。导出后加了分词边界，已测跨词误选，未重导。后两版为 DeepSeek 预算内独立无稿创作和审片，未开自动动效。目标 180 秒版只有 117.93 秒，沿用旧回执，不自动重付。定向 6 项通过，追加分词后复测 1 项通过。均有 pytest cache_dir 警告。

## 上轮遗留

1. 先补短动作与数值各 20 个真实事件、各 3 个会话，按来源去重。现有“流星”校准已结束，不重跑。接自动词时钟与动作证据区间，验不可调序动作。正式盲测仍为 60 题预演和 250 题正式。
2. 锁稿第 7 镜缺跳跃获得材料的证据，仍需明确缺口。正式长片混合素材与 Q01 尚缺，人工待办保持。新任务不覆盖原作品。三稿 64+17 是候选数，暖暖 19、20、22、23、30 仍空。旧交接见 6a8acdc0。

## 验证断点

前轮交付 P029、P052、P008、P047、P019、P045、P048、P049、P044，各有真实工作台/本机入口定向证据，见[联通清单](docs/exec-plans/studio-feature-connection.md#multi-source-word-caption)至[活动成片重开](docs/exec-plans/studio-feature-connection.md#campaign-reopen-aspect)。P049 明确框选才用超过整帧的原观察，裁掉末帧则不写该卖点；实测两版及本机 ZIP，不是投放验收。Phase 0 F006 仍缺独立样本/人评，F009 和 F010 仍缺真实时序模型和原画面核对。

最近完整检查于 2026-11-17 中止，中止前观察到失败。已有定向结果单独有效。仅在用户明确要求时全量或 Release。失败节点可用 `./scripts/quiet.ps1 retry <清单路径>`。保留 verify 清单原名以沿用警告即错误。旧清单如已截断，按原失败条件选对应测试函数。费用范围见 STATUS 和根规则。
