# HANDOFF（覆盖快照）

## 最近一次会话（2027-01-01，北京时间）· main

[工作板](docs/progress/index.html#study-map) · [逐镜对照](.cache/scratch/compare02/index.html) · [台账](docs/exec-plans/shot-experiment-log.md)。原版见 f83a6b54，素材与原件保留。本机入口为剪辑 → 自动剪整片。

## 本轮可复看

每行是 .cache/scratch 子目录、版本和渲染任务，媒体位于 .cache/workspace/creations/jobs/任务/result/video.mp4。

- lock02　c34131f7a1964708807dfa818672b4cf　0f744a2122b340898d2d34060a7ec8da
- story02　70c76311f1ed4d3190a55b6eb96ff04b　50404aab069948bfb50a1a6809f244b1
- director02　2722dac527584443ba0f754699bd5ec5　facf0ff2da7f4bfcaaf3944883f5e5c4
- long02　6ddaee029ea540058f1b2bc105895b63　5b0ec647a1d5468f9ed26b3aa653932e

前两版沿用原稿与时钟。复核优先策略导致重复上升，默认关闭。导出后加了分词边界，已测跨词误选，未重导。后两版为 DeepSeek 预算内独立无稿创作和审片，未开自动动效。目标 180 秒版只有 117.93 秒，沿用旧回执，不自动重付。定向 6 项通过，追加分词后复测 1 项通过。均有 pytest cache_dir 警告。

## 下一步

1. 转 T01，按实际说到“流星”的时刻对比 story02 第 18 镜和 long02 末镜。先把已有动作时间定位接到整片，保留受保护帧，记录新错配和重复，不反复改排序。
2. 锁稿第 7 镜缺跳跃获得材料的证据，仍需明确缺口。正式长片混合素材与 Q01 尚缺，人工待办保持。新任务不覆盖原作品。三稿 64+17 是候选数，暖暖 19、20、22、23、30 仍空。旧交接见 6a8acdc0。

## 验证断点

前轮交付 P029、P052、P008、P047、P019、P045、P048、P049、P044，各有真实工作台/本机入口定向证据，见[联通清单](docs/exec-plans/studio-feature-connection.md#multi-source-word-caption)至[活动成片重开](docs/exec-plans/studio-feature-connection.md#campaign-reopen-aspect)。P049 明确框选才用超过整帧的原观察，裁掉末帧则不写该卖点；实测两版及本机 ZIP，不是投放验收。Phase 0 F006 仍缺独立样本/人评，F009 和 F010 仍缺真实时序模型和原画面核对。

最近完整检查于 2026-11-17 中止，中止前观察到失败。已有定向结果单独有效。仅在用户明确要求时全量或 Release。失败节点可用 `./scripts/quiet.ps1 retry <清单路径>`。保留 verify 清单原名以沿用警告即错误。旧清单如已截断，按原失败条件选对应测试函数。费用范围见 STATUS 和根规则。
