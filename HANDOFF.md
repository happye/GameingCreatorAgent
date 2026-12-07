# HANDOFF（覆盖快照）

## 最近一次会话（2026-12-07）

在当前 `main` 开发。[STATUS](STATUS.md) 与 [Dashboard](docs/progress/index.html) 记录进度。

Studio 跨页保留草稿，刷新可恢复发布草稿和原有方案镜头快照。主预览最多四窗并可拖动换位，左右栏可拖宽。旁白可用 AI 或导入 TXT、Markdown、DOCX、PDF。Edge 实拍证据在 `.cache/scratch/studio-workspace-draft-preview-a94628/`。 [复盘](docs/exec-plans/studio-feature-connection.md#切页草稿预览与声音)

Edge 实测两段原片生成代理，以及模拟选址拒绝后的直接下载 ZIP 与本机导出。`test03` 仍有 29 窗，模拟补齐 30/30，真实发送待验。[整改证据](docs/exec-plans/studio-feature-connection.md#12-月用户验收整改)

P024 实拍从 1V1 缺口找素材、带回原镜头、保存重开。漫画群星旧方案也可带回同项目已分析的《代号 Atom》，先另存保留剪辑的来源扩充版本，再确认换镜并重开。零模型调用。证据 `.cache/scratch/studio-gap-external-20261203/`。

第 3 批按镜头旁白已从 Edge 实拍验证相邻两段合成、改一段、保存重开、MP4 与 SRT。产物在 `.cache/scratch/studio-targeted-dodge-20261201/8f6c03/`，声音和创作质量留待人评。

按第 2 批继续。Edge 实拍验证语音、画面文字可回看、入篮并在刷新后直接剪辑。漫画群星从素材卡本机复用 24 窗，零视觉发送，刷新后仍可查看原分析、定位 88 秒并直接剪辑。证据见[联通清单](docs/exec-plans/studio-feature-connection.md)。分析接续真发与正式人评待做。

添加素材默认使用 Windows 原生选片，实测缩略图、Alt+P 预览、取消重开、双选导入并播放，在 `.cache/scratch/studio-windows-picker-20261129/`。Edge 在 test02 从已分析《异人之下》切到《饥困荒野》两个来源，延迟媒体及刷新响应时选择仍正常。批量分析一次确认最多 20 段及合计上限，逐条经已有确认门禁串行执行。真实 UI 用模拟任务核对确认、逐项状态和跳回；未发送付费批次。素材、预览和时间轴布局调整，证据 `.cache/scratch/studio-switch-user/`。

从素材时间轴直接点「分析素材」，可核对抽帧及费用、明确确认、追踪进度并看账本。Edge 对《蓝色星原：旅谣》实机片发起一次真实分析。模型第 3 窗的事件边界只差 1 微秒，未通过校验。已保存前两窗，账本为 3 次／27 帧，估算 ¥0.01916784，无未知尝试。原失败和账本留存，未重发。实测 `.cache/scratch/studio-approved-analysis-20261129/`。已有漫画群星剪辑版实际导出 MP4、生成 B 站 ZIP 并用「保存到本机导出目录」写入项目，Edge 的浏览器下载被取消。证据 `.cache/scratch/studio-project-video-ui-20261129/`。两段实测分别使用新导入与已分析素材，未调用模型。

架构检查禁止 UI 导入 CLI。Edge 隔离复验补窗 30/30、跨录像检索入篮直接剪辑、按需预览及只渲染所选方案。已有 B 站 ZIP 下载通过 CRC。[验收记录](docs/exec-plans/studio-feature-connection.md#12-月用户验收整改)

## 下一优先级与约束

按用户要求优先打通功能。手动剪辑已接通。默认 8765 的 Edge 新建项目后导入实机和宣传片，标非零入出点并调换顺序，刷新保留选段；拖动方案预览及输出时间轴，修改速度后保存版本、刷新并用该版本导出 MP4 与 B 站包。ZIP 7 项，无模型调用。证据 `.cache/scratch/studio-manual-e2e-20261129/`。首批用漫画群星与代号 Atom 已有分析从 Studio 跨录像检索、入篮、刷新、直接剪辑并调速保存，再刷新后导出 4.5 秒 MP4 和七项 B 站包。零模型调用，证据 `.cache/scratch/studio-search-to-package-de8eb9/`。Studio「回看前 10 名」已用同一真实查询实测两缺位、原片 20 秒回看、人工判断导出，证据 `.cache/scratch/studio-ten-slot-20261201/`。Studio 已接通单条失败分析的安全接续，Edge 只读显示《蓝色星原：旅谣》两窗完成、一窗拒绝、13 窗／115 张待发送。已知 ¥0.01916784，累计上限 ¥5。写锁内重验确认，显式接续每窗仅尝试一次。测试拦截发送，证据 `.cache/scratch/studio-recovery-quote-20261201/`。真实续跑需新的具体授权，并继续验证分析成功到剪辑。第三批已新增「AI 只换选中镜头」，Atom 实拍隔离试验只换第 2 段，保留 135 帧总长，撤销、重做、保存、重开和 MP4 实测。零远端请求，证据 `.cache/scratch/studio-targeted-dodge-20261201/8f6c03/`。详见 [联通清单](docs/exec-plans/studio-feature-connection.md)。J2 十槽、J3 干净机留到验收。

文字月 ¥30、单条 ¥1。指定视觉月 ¥50，具体素材须经过发送确认。本机语音。真实发布和支付另需授权。最近完整验证仍是用户中止的 2026-11-17 批次。
