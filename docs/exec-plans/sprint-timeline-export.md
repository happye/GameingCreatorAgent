# P033：专业时间线导出

2026-11-01，Claude Code单Agent。

## 合同

- application/timeline_export.py：layout按整帧修剪交叉淡化（左N//2、右其余），转场起点=剪切点-左侧帧数，总长=Σ帧-Σ重叠；源起点按自身速度平移。
- to_fcpxml：resources format/asset+media-rep文件URI，spine asset-clip/transition，变速timeMap；to_otio：Timeline/Stack/Track/Clip/Transition/ExternalReference，变速LinearTimeWarp，importVerified=false。
- GET /api/creation/jobs/<id>/timeline?planId=&format=fcpxml|otio 作为附件下载。

## 结果

2026-11-01专业时间线导出P033已交付（部分）：编辑器“导出已保存版本的时间线”提供FCPXML 1.9与OTIO JSON下载（GET /api/creation/jobs/<id>/timeline?planId=&format=fcpxml|otio）。按原片文件URI与源时间写入，时间为输出帧对齐的有理数；变速写timeMap/LinearTimeWarp；我们渲染时交叉淡化是两段重叠N帧，而两种格式要求片段首尾相接、转场居中借用余量，因此在剪切点按整帧修剪（左N//2、右其余），导出总长与真实成片完全一致。真实34镜头版本导出FCPXML 34段、时长299/30秒=成片9.97秒，OTIO 34段。4项测试（整帧布局与总长、FCPXML结构/转场/timeMap/文件URI、OTIO总长与转场、HTTP下载）通过、Ruff/mypy通过；单Agent。仍未做：在Final Cut/DaVinci/Premiere里实测导入（本机无这些软件，故只记部分），Premiere XML（xmeml）、字幕/配乐/旁白轨道导出。51项10/38/3≈57%，首产品0/22/0≈50%；人工0/未来9、债务20项11/2/7不变。

## 追加

2026-11-01 P033推进：时间线导出新增Premiere XML（FCP7 xmeml v4，format=xmeml），与FCPXML/OTIO共用整帧布局：片段起止帧、源入点、文件路径、居中交叉淡化transitionitem；xmeml没有固定倍速属性，变速片段保持准确时间线长度并在名称里注明“导入后请在软件内设置速度”。编辑器导出链接增至FCPXML/OTIO/Premiere XML。5项导出测试通过、Ruff/mypy通过。三种格式仍未在剪辑软件中实测导入。计数不变：51项10/41/0≈60%。

## 2026-12-14：混音交接包的动态音量说明

在剪辑页打开对应的已保存版本和成片，选择「导出 → 下载成片混音交接包」。如果仅有固定音量，包内不另添自动化文件。存在原声关键帧或自动压低设置时：

1. 对照 manifest.json 的 audioAutomation.sha256 核查 mix-automation.json。其 schemaVersion 是 gamingcreator-mix-automation-v1；renderReceiptSha256 与 referenceMix.sha256 分别指向这次渲染回执和参考 WAV。参考 WAV 已含所有效果，不能重复叠加。
2. clock 采用成片的零起始帧，不是录像源时间。sourceEnvelope.points 的 gainDb 是相对 staticGainsDb.source 的分贝偏移，点间按分贝线性变化，两端保持最近点的值。例如原声 −3 dB，关键帧分别为第 30 帧 −6 dB、第 60 帧 0 dB，则第 45 帧在混音前为 −6 dB。已带固定增益的独立音轨只应再加偏移。空包络为 null。
3. 按 sidechains 的顺序查看已保存的动态压低设置。source-v1 由未衰减的原声检测并压低音乐；narration-v1 由未衰减的旁白检测并压低整条底声（原声及存在的配乐）。narrationStartFrame 是旁白起始帧。compressor 的 threshold 是 FFmpeg 使用的线性幅度阈值，ratio 为压缩比，attackMs、releaseMs 以毫秒计。没有已知版本的回执参数或没有音乐目标时，在 omissions 说明缺项，不按默认值重建。
4. dryMusicIncluded 只说明是否交接了独立配乐轨；它不改变成片原有的混音。文件记录的是用户输入和压缩器设置，不是逐采样的实际衰减量，更不是剪辑软件会自动读取的关键帧。须以混音 WAV 核听。字幕样式另见[烧录交接](studio-feature-connection.md#timeline-ass)。
