# STATUS（唯一当前状态）

里程碑或会话结束时更新。用 `python -B scripts/status.py`。

## 目标

本地录像 → 时间线 → 检索 → 成片 → 发布包，做到你亲自试过、觉得能用。工具就绪不等于质量通过。

## 主指标：端到端流程（`docs/exec-plans/journeys.json`）

| 流程 | agent 离线跑通 | 你亲自试过 |
| --- | --- | --- |
| J1 玩法展示：录像 → 约 1 分钟成片 + 发布包 | 是（2026-11-20） | **通过**（第六次，用户确认样片可发；用户已确认平台包导出、下载正常） |
| J2 一句话找片段：前 10 名可用 ≥70% | 是（Studio 已实拍回看、入篮） | 未做（F006 仍 false） |
| J3 安装便携包并启动工作台 | 是（2026-11-22，开发机实拍导入） | 未做 |

## 当前交付与下一步（2026-12-29，北京时间）

[工作板](docs/progress/index.html#study-map)已同步 V03、S01、T02 对照，T01、S02、T03 共 18 条初版试片，另有 1 条换曲校准版和 4 条边缘小字对照。L01 已核 21 段定位、恢复和 4 个片尾事件，正式规模待素材。三稿回归已给逐句诊断，81 句有画面，5 句缺镜，另 1 句旧审片否决。暖暖 5 句在检索阶段已为空。动作筛查仅提示复看。暖暖固定裁区配对 4 次，全画面追踪另找到 1 次。修订诊断片保住两句的物品名和数量，仍缺 5 句画面。840 帧定位耗时 16.24 → 6.47 秒，六种抽帧方案暂不换默认。独立动作与读数待核，详见[台账](docs/exec-plans/shot-experiment-log.md)。

[首选片段实测](docs/archive/shot-study-2026-12-29.md)已跑完三轮同图、分组和审片。20 题里有 14 题三次都找回旧位置。47 对审片里 19 对改过判断。下一步两人独立看原片，首选和成片的 95% 目标均待验。

[七条录像的本机对照](docs/archive/observations-local-2026-12-28.md)已完成。工作台新分析按镜头收录单帧和多帧，兼容旧任务。30 秒整片 9 组入库，14 条单帧都可查回。实验排序和本机改选均保留在实验目录，正式选镜沿用原方案。后续模型测试只用 DeepSeek，暂停千问及百炼。本轮图片已发完。

Test 04 的 4 条录像已完成 1 条。另 3 条的画面记录有误，已保存 89 段，119 段未发送，3 段需另行补分析。三组在独立试验里已通过格式检查，未回填原项目，也未接续余下 119 段。工作台现在标出出错段，核对通过后跳过该段并继续。单条、批量和接续页可切换分析模型。关闭弹窗后，已启动的导入和分析继续运行。

《心动小镇》90 秒手工版剪辑、动效获认可，稿件和前三秒未过。暂不评自动写稿。[三份原稿选镜](docs/exec-plans/director-acceptance.md#continuous)共 86 句，15 句有直接依据，21 句用氛围画面，50 句用替代画面。三条片均已导出，逐句匹配程度待人评。锁稿四镜短片的鸭子出场时序仍待复查。

工作台「素材」已接入批量分析、按模型估费和跨项目复制。游戏知识支持直接导入文档、查中文维基百科和按稿检索。已核对真实录像的费用与复用记录，知识库对选镜准确度的影响还没测出。

按 [V3.1](docs/exec-plans/studio-roadmap-v3.1.md) 推进。工程 53/60，部分 7，[原稿复测](docs/exec-plans/director-acceptance.md#locked-review)；正式质量 0/60，真人、实机与实模另验。见[联通清单](docs/exec-plans/studio-feature-connection.md)。

1. B：P014 [E4](scripts/spikes/README.md#e4-retrieval) 未打包样本中位 534→349 ms，排序不变；真实工作台另验。P015 支持十槽、漏检和恢复，独立人评 0/8。P016–018 可回查旧观察和引文版本，实模引用待验。
2. C：P019 需求理解、P053 跨录像试剪、P054 按稿检索与复核、P055 锁定已接通。三份原稿限时、全篇选镜、字幕分页、配乐和动效实测完成。P059 [动图预览](docs/exec-plans/studio-feature-connection.md#gif-preview-clock)已与导出对齐。P060 [独立插入视频与外部特效](docs/exec-plans/studio-feature-connection.md#director-supplied-assets)已接通，实际导演按原稿取舍和成片待验。小镇和 Atom 仍有较多重复画面。
3. D：P028 尾音、进度和转场回收，P029 [跨录像词级字幕](docs/exec-plans/studio-feature-connection.md#multi-source-word-caption)、混排、SRT 重叠和超长旁白，P030 试音，P032 名条和章卡已定向验证。P033 三种时间线字幕按 SRT 对齐首个可见帧，匹配成片的[字幕字色与粗体](docs/exec-plans/studio-feature-connection.md#matched-itt-style)已写入交接包 FCPXML；实机剪辑软件导入、重链及真实多语字幕准确率待验。
4. E：P035 短版预览、P037 旧包重建、P038 抖音离线核对已测，未实发。F：P039 已补 3 份许可，待验干净 Win11；P040–042 已核快捷键、口语裁切及反馈。G：P043–049 的展示、活动画幅、攻略重排、对白、单帧高光和广告两版，工程证据见[联通清单](docs/exec-plans/studio-feature-connection.md#showcase-cross-game)，未验真实投放。
5. A/H：P008 [缺窗核价、未知不重发](docs/exec-plans/studio-feature-connection.md#window-reuse-delivery)、P052 [接续确证未发的缺窗](docs/exec-plans/studio-feature-connection.md#batch-mixed-resume)已定向验证，未发模型请求。P009 英文识字、P026 英文语音已核。P050 保留坏账、P051 冲突保留输入。真实补窗及《蓝色星原：旅谣》未获新增发送许可；优先[同稿核对关键句](docs/exec-plans/studio-roadmap-v3.1.md#native-review-correction)。

## 费用与授权

- 2026-12-29 用户已确认的 99 和 1,110 张次均已执行。DeepSeek 费用不再单独询问，保留账本、应用预算和新图片发送确认。

- 2026-11-08：用户要求尽量避免 PR/AE。成片和日常验证走 FFmpeg 与浏览器。专业格式为可选交接，剪辑软件实导待验。

- 2026-11-09：用户先后授权2次动态策划调用，均已耗用：①估算¥0.0094516（7abf86df…，failed:validate_proposal，原输出留存）②估算¥0.0174276（成功并采用）。不得重发；之后的调用按2026-11-11月度预算规则。
- 2026-11-05：用户要求语音暂用免费本机声音；不自动切换云端。
- 2026-11-11：创作环节AI文字调用每月¥30、单条视频¥1内自动调用，超出再逐次确认（application/ai_budget.py）。

- 每月预授权 ¥50，只用于你指定的素材；超出每次单独询问；硬发送门禁保留；未知费用不写成 0。
- P038、P046–P051 已于 2026-11-03 由你确认解冻（J1 第三次试看“初版过得去”）。真实平台发布、支付和上述授权范围外的付费调用各自需要明确许可。

## 开发与交接

仅跑定向与独立复核。全量与 Release 仅按用户明确指令运行。全量中止，见[排查记录](docs/references/harness-review-2026-12-16.md)。[开发总览](docs/progress/index.html)及 [HANDOFF](HANDOFF.md)。
