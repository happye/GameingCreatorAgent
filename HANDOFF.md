# HANDOFF（覆盖快照）

## 最近一次会话（2027-01-01，北京时间）· main

工作板已分开 L01 / L02。打开 [实验图与本机样片](docs/progress/index.html#study-map) 或 [实验记录](docs/exec-plans/shot-experiment-log.md)。本机数据不提交，勿重录覆盖。

- 工作台剪辑 → 自动剪整片 → 本机按稿粗剪。两段心动小镇旧片，锁稿作品 da382004f57b412ea6340c22a67f5f81，版本 792815a5b03f4e1dacdd978d39d062e1，渲染 e5d321105e634d2189575cc06f71c2ef。草稿与逐镜页在 .cache/scratch/whole0101。
- 故事对照《屋顶之约》由 Codex 看已有描述写稿，产品按稿剪。作品 4a58c0835f414becaeed2928415ffc42，版本 1c60bfed70e64ab6869c646a0a691fca，渲染 f22a34497832480ea94a9093e0b66219，材料在 .cache/scratch/free0101。两版生成后新增换镜丢词提示，未改变旧片。
- 优先走现有无稿入口，遵守预算与发送边界。对照锁稿第 7 镜和故事结尾，保留关键动作与对象后再避让重复，找不到就明确提示缺口。不要再扫旧 OCR 变体。正式 L01 缺长片与混合素材，Q01 另验。三稿 64+17 仅候选，暖暖 19、20、22、23、30 仍空。旧检索记录与其他交接见 6a8acdc0:HANDOFF.md。
- 定向 4 项通过，换镜丢词提示追加后仅重跑受影响文件 2 项通过。未跑全量。工作板生成与检查用 scripts/progress_ui.py 及 --check。

## 验证断点

前轮交付 P029、P052、P008、P047、P019、P045、P048、P049、P044，各有真实工作台/本机入口定向证据，见[联通清单](docs/exec-plans/studio-feature-connection.md#multi-source-word-caption)至[活动成片重开](docs/exec-plans/studio-feature-connection.md#campaign-reopen-aspect)。P049 明确框选才用超过整帧的原观察，裁掉末帧则不写该卖点；实测两版及本机 ZIP，不是投放验收。Phase 0 F006 仍缺独立样本/人评，F009 和 F010 仍缺真实时序模型和原画面核对。

最近完整检查于 2026-11-17 中止，中止前观察到失败。已有定向结果单独有效。仅在用户明确要求时全量或 Release。失败节点可用 `./scripts/quiet.ps1 retry <清单路径>`。保留 verify 清单原名以沿用警告即错误。旧清单如已截断，按原失败条件选对应测试函数。费用范围见 STATUS 和根规则。
