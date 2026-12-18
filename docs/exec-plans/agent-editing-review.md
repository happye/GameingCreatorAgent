# Agent 能剪到哪一步，下一步补什么

2026-12-18 · 对照版本 725122ec，含后续 0a0d8714、2c7c021a · [离线开发板](../progress/index.html#features) · [执行总表](studio-roadmap-v3.1.md) · [逐项入口](studio-feature-connection.md)

## 结论

给同一段钓鱼录像，攻略需要看清鱼漂和操作，故事可能要先埋下“两条鱼就收工”，再让鸭子打断计划。目前能找出这些片段，能按指定模式打分排镜，也能根据指令修改已选镜头。还不能稳定地从稿子或画面自行决定这两种讲法、找齐证据，再把强调框和转场放到合适的位置。

《心动小镇》90 秒样片用 Qwen4-Max 解析两段原片并复核四处画面，DeepSeek 生成需求和故事初稿，随后人工扩稿、确定 34 个镜头和四张字卡。这个工程可作手工参照，不能用来验收自动导演。前一轮工作台原生直出的问题和复测条件见[审片记录](studio-roadmap-v3.1.md#native-review-correction)。

## 按总方案逐项对照

[总方案 V3.0](../../游戏内容创作与商业化产品总方案%20V3.0.txt) 将现行功能范围交给 [feature_list.json](../../feature_list.json)。按用户能独立验收的结果归组。原清单交付 49 项、部分 6 项，原首产品交付 20/22。旧交接的 47/55 和 19/22 已纠正。新增五项单独排期，未改动历史交付和人评。

| 总方案要求 | 已经可用 | 仍需交付或取证 |
| --- | --- | --- |
| 输入 1，准备、分析与恢复 | P001–011、P052 可本机准备、移除恢复、记录来源、按窗复用与接续。新导入可选百炼 Qwen4-Max 或 DeepSeek，续跑保留原模型 | P008、P052 要用授权批次核对补窗、重开和供应商账单。单次成功分析不证明中断后未重复付费 |
| 输入 1，按内容找片 | P012–018 已连语音、画面文字、跨录像检索、时序及静态复核、知识来源 | P014 真实工作台长库未达成计时结论；P015 独立评审 0/8。P016–018 核对动作、同一人物属性和带版本的真实引用。F006、F009、F010 仍未通过 |
| 输入 2，先稿或先片 | P019–026、P053–055 支持需求、结构模板、候选评分、缺口、导稿、本机测时和局部保护 | P019 新版平台字段需真实模型复验。完整短语匹配、按章节时长补空和三镜试剪各有适用范围。跨整篇按意图排镜列 P056 |
| 输入 3，预览提案再选用 | P027–032、P040–042 能看简案、选片、改剪、调音、编辑和反馈 | P040 补原点查缺前提的 16 项。P041 单轮编辑不覆盖自主编排。新效果列 P057–059，选择时机列 P060 |
| 输入 4，重开与交付 | P033–039 已有 MP4、字幕、封面、多平台包、预检、模拟发布和 Windows 开发机路径 | P033 用真实剪辑软件重链，P038 先核抖音授权和真实回执，P039 做干净机安装、回滚和卸载。P036 的 J1 下载问题按原项目实取并重取核对 |
| 产品目标，七种模式 | P043–049 玩法展示、活动、攻略、解说、实况、高光和广告已有工程路径 | 各用代表样片核对卖点、条款、步骤、事实、对白、铺垫或投放画面。J1 仅代表已通过的样片。J2 检索、J3 安装仍缺用户试用 |
| 商业边界 | P050–051 已有本机额度、审核、品牌和项目配乐 | 微信与支付宝暂缓，跳过角色分级。保留历史团队功能，跨设备协作和外部接口未交付，不由这次动效任务带入 |

正式分项质量签收仍为零。六个部分交付项为 P015、P033、P038、P039、P050、P051。其余待证项保留在原卡，避免同一件事因为“能用”和“验过”被重复计数。

## 谁在做决定

| 环节 | 现在由谁处理 | 代码依据 |
| --- | --- | --- |
| 需求和稿件 | DeepSeek 提取需求、按素材或方案写稿。可导入定稿，本机测时。多模式的模板与评分由本地规则执行 | [需求](../../src/gamingcreator/application/brief_reasoning.py)、[创作服务](../../src/gamingcreator/ui/creation_reasoning_service.py)、[选镜](../../src/gamingcreator/application/creative_planner.py) |
| 画面 | Qwen4-Max 对采样帧做事件解析，按句复核候选并返回所引帧。用户确认发图并决定是否选用。保留独立本机入口 | [解析](../../src/gamingcreator/infrastructure/qwen_vision.py)、[复核](../../src/gamingcreator/infrastructure/qwen_review.py)、[候选界面](../../src/gamingcreator/ui/static/studio/script_visual.js) |
| 单轮改剪 | 可建议修剪、删除、重排、换镜、插入、半速/原速/双速、直切或线性叠化。现有图层提案限结束时间与淡出。用户检查再应用 | [提案约束](../../src/gamingcreator/application/creation_reasoning.py)、[图层](../../src/gamingcreator/application/creation_overlay_proposals.py)、[应用](../../src/gamingcreator/ui/static/studio/reasoning.js) |
| 本机导演 | 两路来源、三镜交叉试剪，围绕中镜候选复核并给预览或停止。已有时间线的指定窗口修改另有规则路径 | [试剪](../../src/gamingcreator/ui/local_director.py)、[时间线桥接](../../src/gamingcreator/ui/static/studio/crosscut_bridge.js) |
| 制作与后续 | 工作台支持旁白、BGM、压低原声、字幕高亮、标题、章卡、名条、淡入淡出、版本和导出。当前没有让模型任意调度这些控件、实际投稿或付款的通用入口 | [时间线渲染](../../src/gamingcreator/infrastructure/ffmpeg_render.py)、[图层](../../src/gamingcreator/domain/creation_overlays.py)、[联通清单](studio-feature-connection.md) |

**配音补充**　默认使用本机声音。新合入的[声音页](../../src/gamingcreator/ui/static/studio/audio.js)支持整篇选择千问或 CosyVoice，再选配套音色。按稿找片、分段重录仍限本机。云端语音只核对了入口与[验收说明](manual-acceptance-checklist.md)，本轮未发送语音请求。

## 动效选型

建议先让 Agent 挑选现有渲染器可执行的预设。效果名、目标镜头、起止帧、焦点或文字和理由足以让创作者检查一次提案。模型只提交可编辑参数，宿主按现有剪辑决策生成预览与最终文件。转场重叠会缩短时间线，须先核对锁定的旁白和字幕。明确要求保留原时长却无法满足时，指出该切点的冲突，交给用户决定。

| 方案 | 适用范围 | 本次取舍 |
| --- | --- | --- |
| [FFmpeg 滤镜](https://ffmpeg.org/ffmpeg-filters.html#xfade) 与 [zoompan](https://ffmpeg.org/ffmpeg-filters.html#zoompan) | 转场、推拉、裁切、模糊、叠加 | 首选。现有 [crossfade_render.py](../../src/gamingcreator/infrastructure/crossfade_render.py) 已处理两边帧率、时基、像素格式及音频重叠，当前固定使用 fade。扩展预设，不重写转场算法 |
| [ASS 动画标签](https://aegisub.org/docs/latest/ass_tags/) 经本机 libass 渲染 | 中文字卡移动、缩放、淡入淡出、绘制形状和按时间显字 | 首选。说明层独立于旁白字幕，复用现有字体与画幅。逐字显现需按文本和时长排布，素材坐标需转换到输出画幅 |
| [Lottie Web](https://github.com/airbnb/lottie-web) | 设计师提供的可复用矢量标注、贴纸 | 以后有成套模板再评估。浏览器可用 SVG、Canvas 或 HTML 播放，仍要解决离线逐帧导出、字体与素材授权。本期不装 |
| [Remotion Transitions](https://www.remotion.dev/docs/transitions/) | React 驱动的整套品牌包装、复杂版式 | 可用于独立模板验证。引入另一套渲染流程，另需按[官方许可](https://www.remotion.dev/pricing)核对商用条件。当前十种转场无此依赖 |

### 本机实测与限度

2026-12-18，项目自带 FFmpeg N-123317-gc1be2107c9。取《心动小镇》实机 54 秒起和宣传片 4 秒起各 60 帧，统一为 640×360、30 fps、yuv444p，重叠 12 帧。输出原始帧摘要，与相同参数的线性叠化对照，帧号从零开始。

| 滤镜 | 输出帧数 | 与叠化有差异的帧范围 |
| --- | --- | --- |
| fadeblack、fadewhite、wipeleft、slideright、circleopen、dissolve、hblur、zoomin | 各 108 | 49–59 |
| wiperight、slideleft | 各 108 | 48–59 |
| ASS 中文“等它回头”，移动、淡入和缩放 | 108 | 7–35，设定区间为 0.2 至 1.2 秒 |
| zoompan、drawbox、gblur | 各 108 | 推近为 1–107，描框和全画面模糊为 0–107 |

本次验证滤镜能否在真片上产生预期时段的帧变化。尚未验证工作台新增控件、音频接缝、局部遮罩、竖屏布局或观感。不要用有损 MP4 的字节差异判定转场越界，先比编码前帧，再解码成片核对播放结果。

### 五项交付的停止条件

具体清单和逐项标准见[入口及验收表](studio-feature-connection.md)。先做 P056 的方向，再让 P057–059 分别支持手动预览、修改、撤销与重开，最后让 P060 选择已经验过的效果。新动效不得覆盖已锁定内容。

用相同实机对照三种结果。攻略段指出目标并给读字时间，故事段保留铺垫与揭晓，连续操作段保持动作连贯。保留无效果基线，检查关键信息有无遮挡、证据能否回看、被拒动作是否消失、人工改了几处和花了多久。用户可以认为直切版更好。效果数量不作为审美分。

达到卡片条件即停。本轮不做通用插件市场、任意脚本执行、目标跟踪、全功能关键帧编辑器或第二套渲染服务。仅把已观察到的缺口分派到对应卡片。
