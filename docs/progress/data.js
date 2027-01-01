window.PROGRESS_DATA = {
 "schemaVersion": 1,
 "nodesUpdated": "2026-12-30",
 "groups": {
  "A": "基础架构与本地处理",
  "B": "视频理解与检索",
  "C": "创作规划",
  "D": "成片制作",
  "E": "多平台与发布",
  "F": "产品形态与交互",
  "G": "内容模式",
  "H": "商业化"
 },
 "summary": {
  "planned": 60,
  "delivery": {
   "delivered": 53,
   "partial": 7
  },
  "changes": {
   "retained": 32,
   "revised": 19,
   "added": 9
  },
  "first": 22,
  "firstDelivery": {
   "partial": 2,
   "delivered": 20
  },
  "qualityAccepted": 0,
  "released": 0,
  "phase0Pass": 8,
  "phase0Total": 11,
  "td": {
   "resolved": 23,
   "partial": 5,
   "open": 7
  },
  "tdTotal": 35,
  "humanPending": 19,
  "journeyAgentPass": 3,
  "journeyHumanUsable": 1,
  "journeyTotal": 3
 },
 "journeys": [
  {
   "id": "J1",
   "name": "玩法展示：本地录像 → 约1分钟可发布成片",
   "steps": "导入录像 → 已有分析/检索 → 选玩法展示模板 → 渲染MP4 → 封面文案与B站发布包",
   "agent_run": {
    "date": "2026-11-20",
    "result": "pass",
    "evidence": "既有真实漫画群星一句需求→AI方案→本地补足30秒→中文旁白→成片流程继续扩展为四平台持久队列。发布598a72a7f4164c3fba2ff8e234081681，e6e0f97ddd5a36c292318459a9895f54一次勾选四平台后关闭浏览器，服务端仍全部completed，重开4/4并下载四份七文件ZIP；逐包ffprobe均30秒H264/AAC且尺寸匹配冻结profile，B站复用旧包且ZIP SHA不变。另存多平台版标题的真实三平台队列75e124109c594dcc8c87c446339a0df6验证cancel只停后续、当前包收尾；resume后中断自有服务，重启不自动再提交，UI显式恢复同batch，前两项ID保持，第三旧中断attempt保留，新attempt2完成，页面3/3。产物.cache/scratch/package-batches-20261118/（bilibili/douyin/kuaishou/xiaohongshu.zip及delivery-evidence.json），详sprint-package-batches。本批另实测同一草稿混合 AI 插入、裁剪、删除和手动替换，刷新恢复后试听并导出 27.5 秒成片。发布 5462eed2c820468eb4beb5c1c5ac94d1 下的队列 f62b4943015cfab48822711116c2e921 重开恢复 2/2，B 站全长 ZIP 复用，抖音 15.000 秒、450 帧且音画同端点，均为七文件。证据与视频在 .cache/scratch/mixed-timeline-20261118/，详 sprint-mixed-timeline 和 sprint-platform-short-pack。随后在原发布下新增按平台的画面文案，队列 f1e517f6615987d13500c8f7874fb293 重开 2/2。抖音首尾各两秒文案烧录，450 帧／15 秒，工作台实际试听及七文件 ZIP 下载通过；详 sprint-platform-video-copy 与 .cache/scratch/platform-video-copy-20261119/。随后从同一成片按「蓝色火焰」选 7.50–22.50 秒，抖音 15 秒音画与原区间实测对应，关页重开可下载；又在本地一句话换镜并删末镜，保存新版本后试听 27 秒成片并下载 B 站七文件包。详 sprint-platform-content-cut、sprint-one-line-mixed-replacement。同一真实项目随后用一次 AI 文字提案按描述换镜并删末镜，重开从回执读回、应用并保存，27 秒成片 a23a5d2191734b178920af0c6a627bba 试听和 B 站七文件包 d49e0570d1d24bf9be6165259e13786d 下载通过。文字调用估算 ¥0.013006，详 sprint-ai-mixed-timeline。同一发布随后实测本机起草抖音画面开场并保留手写结尾；多关键词拼接按成片区间 4–5、7–8 秒输出 2 秒抖音短版，逐段音画对应，同队列恢复并复用全长 B 站。详 sprint-platform-copy-draft、sprint-platform-joined-cut。另以已插入版本实测一次 AI 提案删首镜、插「6880」技能镜头并裁短原第4镜，回读并恢复草稿、保存后试听 27 秒 MP4，下载 B 站七文件包 bb926109ad804720af2c73c53aa81bb4。文字调用一次，估算 ¥0.013668，详 sprint-ai-combined-actions。随后同一成片以「想看打出高额伤害的几招」通过本机 E5 推荐镜头，确认 2.50–3、10–11 秒两段，试听并生成 1.5 秒抖音包 c6085532b48445c28195ca36185a4585。重开队列复用全长 B 站包，无模型费用，详 sprint-platform-theme-ranking。再按一句 AI 指令删首镜、将原第4镜前移并 0.5× 慢放，回读恢复和保存，实际试听 26.5 秒成片与下载 B 站包 76e354d57c08489293861041b859bc73。一次文字调用估算 ¥0.01371，详 sprint-ai-combined-speed-order。再用一次文字提案在两处原镜后插入三段，浏览器应用前预览字幕，删除一段并撤销，刷新恢复保存后实测播放 29.5 秒 MP4 和下载 B 站包 fbbf0aee6ef441ca9d2e060cc80f22ab。估算 ¥0.013962，详 sprint-ai-multiple-insertions。随后用本地指令删首镜，按原镜迁移旁白与文字图层，第 30 帧移至第 0 帧，恢复后保存并播放 28.5 秒成片 e7aa502dfbe7485499413f2bda98c26a，下载 B 站七文件包 cba5bbf0e51d4581ac922fa16e26ca73。详 sprint-shot-companion-timing。继续实测 AI 删原第1、2镜后，默认旁白及图层分别越界，随原镜迁移并恢复保存后播放 27.5 秒成片 5ac93d7613884faab6d86f86974aa1a5，下载 B 站七文件包 6655f859c76c4106971a14a359a3b152。一次文字调用估算 ¥0.01302736，详 sprint-ai-companion-fit。另在独立漫画群星作品用显式结构偏好把倒序从备选升至首推并选中。刷新后应用，实测 30 秒成片 b0ed34e8925c44d6a83e3b002e38004a 有声播放和 B 站七文件包 918ebaca8e1e4069a7f42b2c61c21157，另一标签页清除后恢复默认。详 sprint-creator-structure-feedback。2026-11-20 在该 B 站包上追加两条测试成效，覆盖 CTR 零值、未知指标、两位小数、重开、幂等及版本隔离，详 sprint-publication-outcome-feedback。随后隔离库用两个漫画群星 B 站实拍素材包和模拟数据跑通同平台对比，显式选择倒序参考，下一次方案 1946675176534f6c91de7f83b7fd5496 冻结指标出处。详 sprint-outcome-structure-reference。2026-11-20 从同一漫画群星录像生成主题保留版 702be335f834438289915e23ac2acaf5，补入旧版遗漏的 1V1，保留 3V3 和技能释放，结算提示素材缺口。浏览器播放 30 秒成片 4af8a0a0166a43ba97a699e8ce4d3f4d，下载七文件 B 站包 fedc05d197f647d594d23b0c455ffe34。零模型调用，详 sprint-showcase-topic-coverage。随后同录像生成 60 秒玩法展示 acf92d1296a24efaa7519347ac0fc956，从保留主题起草并合成本机 Huihui 旁白，保存 200c0207a3a64eb1b474a38c4f3c3417，播放 1800 帧成片 a440b9b8995945029fbcbeb41a8c4bf4 并下载 B 站包 7c04b5bb0b534dfdbd6eea68d84663f1。源语音 SRT 无条目，零模型调用，详 sprint-showcase-narration。随后以相同 60 秒方案重合成本机语音 fd9686dbebe14b40b0f511cc66d9cdef，四句字幕随音轨后移 2.5 秒，保存修订 d4ed99deee984284b7178ee20b240085，播放 1800 帧烧录成片 fed21c0e8c9a48d4a770047fcc41dc21，读回独立 SRT/FCPXML 及 B 站包 49799e7b3c8148eeb8b5acfb7337a8ac 的烧入画面。详 sprint-narration-captions。无支付或真实平台上传，原成片/方案/失败证据保留，人评不变。 2026-11-20 第六次试用入口已备好：空白浏览器用工作台链接打开指定已保存剪辑与 B 站包，加载 60 秒预览、下载 ZIP 并比对 SHA-256，跨项目与不存在的任务均提示；纯 GET 复用已存成果。见 docs/exec-plans/sprint-j1-trial-reopen.md。 2026-11-20 真实样片对应作品已在剪辑区命名，改名保留未保存调速，空白浏览器原版本恢复并读到名称，作品与剪辑回执哈希一致。见 docs/exec-plans/sprint-studio-work-names.md。 2026-11-20 素材和发布按真实漫画群星作品找回九个任务，打开原 B 站包，剪辑到发布保持作品，取消切换保留未保存标题。见 docs/exec-plans/sprint-studio-work-names.md。 第六次反馈后，漫画群星玩法展示与代号 Atom 高光实拍 B 站包在 Studio 保存至项目 exports；本机 ZIP、浏览器下载与原回执 SHA-256 一致，ZIP 七个条目可读，重复保存复用。同一出包能力覆盖两款游戏，原用户浏览器下载失败未复现。"
   },
   "human_check": {
    "date": "2026-11-20",
    "verdict": "usable",
    "minutes": null,
    "interventions": null,
    "evidence": "第六次人评：用户查看漫画群星 60 秒样片，认为逻辑正确、可以直接发，明确同意 J1 通过。0–1秒开场突兀，低优先级；点击下载和重新生成后下载均失败，显示通用 Package.zip。要求显示本机路径、按视频名/平台/类型命名并解释两个成片版本。此次未从录像重跑，未量化耗时。后续轮换游戏；其他游戏的成片质量未获本次人评。见 docs/exec-plans/sprint-j1-trial-reopen.md。"
   },
   "unlocks": "冻结项 P038、P046–P051（2026-11-03 已由用户确认解冻）"
  },
  {
   "id": "J2",
   "name": "一句话找片段：Top-10 中可用 ≥70%",
   "steps": "选已完成录像 → 输入一句话查询 → 看前10名并逐个打分",
   "agent_run": {
    "date": "2026-12-13",
    "result": "pass",
    "evidence": "Studio 素材页用漫画群星真实录像（run f76f5d64…）一句话搜索“3V3积分争夺模式”，按本机混合检索顺序显示8个候选（artifacts/demo-phase0/project-searches/cb5706d5b95d4548a563fff624f50f69/result.json）。首位从原片18.500秒开始播放，入篮保留原事件和20.000秒证据时刻。无分析调用和费用预留。验证截图和明细在 .cache/scratch/j2-studio-20261122/。11月11日命令行结果 bc39275f… 保留。12月1日 Edge 跨录像一句话检索漫画群星与代号 Atom，从原片回看后选择两段并入篮，刷新保留。用片段篮直接剪辑，调速后保存版本，刷新再从该版本导出 4.5 秒成片和七项 B 站包。零模型调用，见 .cache/scratch/studio-search-to-package-de8eb9/。Studio 日常搜索回看固定十槽也已实测，保留两缺位及重复提示，可导出匹配原搜索身份的人工判断，见 .cache/scratch/studio-ten-slot-20261201/。12 月 13 日 Edge 在 test02 的三段已完成录像上做 20 次跨录像检索，五组排名各自稳定。另在隔离副本按对白和原片时间取两段，刷新后直接建双镜头方案。见 docs/exec-plans/studio-feature-connection.md#b-review。冻结评测集固定十槽可用率待人评，F006仍为false。"
   },
   "human_check": {
    "date": null,
    "verdict": "not_done",
    "minutes": null,
    "interventions": null,
    "evidence": "F006 仍为 false；progress-board §3 真实步骤 0/8"
   },
   "unlocks": "F006 / Phase 0 质量结论"
  },
  {
   "id": "J3",
   "name": "安装：便携包安装后启动工作台",
   "steps": "build-app → install-app → 启动 GamingCreator.exe → 工作台可用 → 卸载",
   "agent_run": {
    "date": "2026-11-22",
    "result": "pass",
    "evidence": "开发机：构建868 MB便携包，使用包内脚本全新安装和升级，自带EXE均就绪。升级和卸载后保留文件SHA-256一致。安装副本以受限PATH启动，在素材准备页导入漫画群星真实录像，批次 eb1d4f6db27645c5bc74b0cf2efcca7a 显示待分析，零模型调用和新预留。证据 .cache/scratch/j3-portable-20261122/。干净机器、签名、9项许可缺口和人评待做。"
   },
   "human_check": {
    "date": null,
    "verdict": "not_done",
    "minutes": null,
    "interventions": null,
    "evidence": null
   },
   "unlocks": "对外分发（另需许可证缺口处理）"
  }
 ],
 "features": [
  {
   "id": "P001",
   "group": "A",
   "name": "本地媒体处理（FFmpeg 抽帧／音频，含 MKV/WebM）",
   "change": "retained",
   "batches": [
    "1.2",
    "1.4"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [],
   "done": "可用FFmpeg从本地录像（含MKV/WebM）抽帧、取音频，作为分析与成片的基础，已工程交付",
   "todo": "未单独做质量评估，未发布",
   "updated": "2026-10-07",
   "sprints": []
  },
  {
   "id": "P002",
   "group": "A",
   "name": "开发用 CLI（analyze／search 等）",
   "change": "retained",
   "batches": [
    "1.4"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [],
   "done": "开发用CLI可运行analyze、search等命令完成分析与检索，已工程交付",
   "todo": "未单独做质量评估，未发布",
   "updated": "2026-11-05",
   "sprints": []
  },
  {
   "id": "P003",
   "group": "A",
   "name": "可替换模型 Provider",
   "change": "retained",
   "batches": [
    "1.3",
    "2"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [],
   "done": "新录像可选百炼 Qwen4-Max 或 DeepSeek 解析，续跑保持原模型。候选复核支持 Qwen4-Max。DeepSeek 负责理解需求和写稿。保留旧分析版本及独立本机核对入口。",
   "todo": "按模型核对用量及未知费用。真实样片不代表独立检索质量通过。",
   "updated": "2026-12-18",
   "sprints": [
    "sprint-paid-output-evidence"
   ]
  },
  {
   "id": "P004",
   "group": "A",
   "name": "Prompt 版本化",
   "change": "retained",
   "batches": [
    "1.3",
    "2"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [],
   "done": "Prompt按版本记录，分析结果可追溯到所用提示词版本，已工程交付",
   "todo": "未单独做质量评估，未发布",
   "updated": "2026-10-04",
   "sprints": []
  },
  {
   "id": "P005",
   "group": "A",
   "name": "模型成本可观测（未知不写零）",
   "change": "retained",
   "batches": [
    "1.2",
    "1.3",
    "2"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [],
   "done": "模型调用费用写入账本，未知费用不记为零，已工程交付",
   "todo": "未单独做质量评估，未发布",
   "updated": "2026-10-07",
   "sprints": []
  },
  {
   "id": "P006",
   "group": "A",
   "name": "单次分析的 SQLite 存储与窗口恢复",
   "change": "revised",
   "batches": [
    "1.2",
    "1.3"
   ],
   "criteria": "按原录像、运行和配置读取已保存窗口及账本。批量分析成员与接续选择单列在 P052。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [],
   "done": "分析窗口和原任务持久化，已保存的进度可查",
   "todo": "保留单条恢复回归；跨服务重启的批次恢复另见 P052。",
   "updated": "2026-12-11",
   "sprints": []
  },
  {
   "id": "P007",
   "group": "A",
   "name": "多素材导入与本机准备队列",
   "change": "revised",
   "batches": [
    "1.2"
   ],
   "criteria": "登记时显示文件名。排队、准备中可移除本次导入并在刷新后恢复，不影响同源的其他版本。停止后从导入记录继续同一批准备，重用录像编号并可预览。准备完成不代表已做内容分析。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-15: 新准备批次先拒绝显式 UNC、设备命名空间与 URL，不探测、计量或排队。docs/exec-plans/studio-feature-connection.md#local-source-path",
    "tests/test_media_preparation_jobs.py",
    "tests/test_studio_import_visibility.py",
    "tests/test_studio_media_preparation_browser.py",
    "docs/exec-plans/studio-feature-connection.md"
   ],
   "done": "登记即列出文件名。准备时可移除本次导入，刷新后仍可恢复。已验两段实拍准备和预览、同源版本隔离、停止后接续原批次。新批次拒绝显式网络和设备路径，先于时长探测与计量。",
   "todo": "验证更多格式和长片的中断续作。内容分析另见 P052。",
   "updated": "2026-12-15",
   "sprints": []
  },
  {
   "id": "P008",
   "group": "A",
   "name": "分析窗口缓存与复用",
   "change": "revised",
   "batches": [
    "1.2",
    "1.4",
    "4"
   ],
   "criteria": "按录像、配置与证据身份核对可复用窗口。混合命中只对缺口报价，未知费用不重发。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "真实外部模型的扣款、回执和画面效果须在明确授权后单独验收；封闭替身测试未外发、未产生费用。",
   "evidence": [
    "2026-12-17：原卡三项工程验收完成：按原片／配置／帧来源核复用，只对未发缺窗核价并执行，真实工作台刷新保留未知费用且原报价无法重发。见 docs/exec-plans/studio-feature-connection.md#window-reuse-delivery。",
    "2026-12-15: 批任务在受理和执行前复核窗口，不能将零个有效命中当作没有历史调用。docs/exec-plans/studio-feature-connection.md#batch-reuse-recheck",
    "2026-12-15: 工作台批次只读查同源窗口，完整、部分命中和未核清项转单条重核；缺窗仅列明细。docs/exec-plans/studio-feature-connection.md#batch-reuse-preflight",
    "2026-12-15: 混合命中只读列缺窗、采样点与含重叠帧次。仅本机价表匹配且无相关未知费用才给每缺窗一次的参考预留；无补发凭据。docs/exec-plans/studio-feature-connection.md#mixed-window-preflight",
    "2026-12-15: 无缓存指针按原视觉响应顺序回查 SQLite。三窗同起点多事件保持整组核对摘要，目标视觉调用为零。docs/exec-plans/studio-feature-connection.md#reuse-response-order",
    "src/gamingcreator/infrastructure/render_limits.py",
    "scripts/cache-maintenance.py",
    "docs/exec-plans/sprint-cache-reclamation.md",
    "src/gamingcreator/infrastructure/window_segment_cache.py",
    "src/gamingcreator/application/analysis.py",
    "docs/archive/sprints/sprint-t17-window-segment-cache.md",
    "tests/test_window_segment_cache.py"
   ],
   "done": "Studio 素材卡可本机复用全部已核对的视觉窗口。漫画群星实拍 24 窗，发送 0 次，刷新可见原分析，采样帧定位后可入篮直接剪辑。删除缓存指针后，按响应顺序恢复同起点事件和核对摘要。部分命中列出缺窗采样点与帧次；有未核清视觉费用时不估价。单条和批量都可只对已核可的缺窗报价，执行时复核原片、配置和帧。模拟回包未知费用后刷新并重提原报价，未二次发送。",
   "todo": "实际外部账单、回执和画面效果仍待授权验证。",
   "updated": "2026-12-17",
   "sprints": [
    "sprint-cache-reclamation"
   ]
  },
  {
   "id": "P009",
   "group": "A",
   "name": "OCR",
   "change": "retained",
   "batches": [
    "1.4",
    "4"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-15: Added a separate Windows Server check for the production Windows.Media.Ocr adapter and one synthetic English PNG. The check fails closed without en-US or exact HUD words. Wiring and refusal tests only; no Chinese or prepared-media workflow claim.",
    "2026-12-15: Studio can explicitly scan a prepared-only recording before visual analysis. Bound source clock, frame IDs, media and manifest hashes isolate verified reports from legacy caches. Chromium and FFmpeg exercised a synthetic HUD with an OCR fixture, search and seek, stale source and frame refusal; this is not Windows OCR quality evidence.",
    "2026-11-01: offline hard-case fixture catalog (tests/fixtures/ocr-hard-cases) synthesizes byte-capped PNGs for plain_control / low_contrast / stylized_title; regression smokes Windows OCR without claiming accuracy, human review, or F006; retrieval integration still open",
    "2026-11-22: Studio Assets scanned 48 source frames with local Chinese and English Windows OCR. The verified cache returned 17 literal JUMP/SHUEISHA matches in Comic Stars, sought to 6.000 seconds, and exported a run-bound JSON result without rerunning OCR."
   ],
   "done": "Studio 可本机 OCR、搜索、高亮、定位及导出 JSON。漫画群星实拍命中第 6 秒，入篮刷新后直接打开原片 5–8 秒的剪辑。仅已准备的录像也能手动识字、搜索定位；独立缓存核对原片时钟和取帧，未标作已分析",
   "todo": "新入口已用替身验证；Windows 英文引擎另有独立检查，中文、完整新路径及风格化文字质量待验；旧无校验报告需显式重扫",
   "updated": "2026-12-15",
   "sprints": [
    "sprint-ocr-frames"
   ]
  },
  {
   "id": "P010",
   "group": "A",
   "name": "场景切分（scene detection）＋黑屏检测",
   "change": "retained",
   "batches": [
    "1.4",
    "4"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-11-01: expanded synthetic black-frame/hard-cut fixture catalog (tests/fixtures/shot-hard-cases) with byte-capped MP4 regression; workbench/report copy notes 抽检未人评; humanReviewed remains false; accuracy still not human-reviewed; no F006 claim",
    "2026-11-22: Studio Assets scans the original recording locally, draws source-clock cut and black markers, and reopens the verified cache after refresh. Real Comic Stars footage returned seven cuts and the second marker sought to 29.600 seconds. The hard-cut-plus-black browser fixture verified black marker seek."
   ],
   "done": "Studio 源时间轴可本机检测镜头切换、黑屏并点击定位，刷新复用报告；漫画群星实拍 7 处切换，合成黑屏完成定位回归",
   "todo": "真实素材检测准确率待人评",
   "updated": "2026-11-22",
   "sprints": [
    "sprint-shot-boundaries"
   ]
  },
  {
   "id": "P011",
   "group": "A",
   "name": "代理文件（Proxy）",
   "change": "retained",
   "batches": [
    "1.2"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-11-01: make-proxy builds/reuses a 360p low-bitrate editing proxy per source SHA with a duration-scaled byte budget (<=1 GiB) enforced by -fs and MediaOutputLimit, duration check, temp-dir build and full cleanup on failure; /api/media?proxy=1 serves it only while its receipt matches; real 54.7s recording 25.3MB -> 4.2MB proxy; player auto-switch not done",
    "2026-11-01: batch make-proxy queues many prepared/analyzed runs via CLI (--run repeat / --all-eligible), scripts/make-proxy.ps1 -AllEligible, POST /api/make-proxy-batch, and workbench tasks dialog; each item still uses single make_proxy byte budget/duration/temp-dir cleanup; same-SHA shared in batch; cleanup entry still open",
    "2026-11-23: Studio links to source-scoped proxy inventory. Isolated Windows browser verified cancel, explicit reclaim of a verified proxy and return to original playback with source bytes preserved. HTTP and process tests cover stale selection, shared stream leases, missing receipts and swapped junctions."
   ],
   "done": "Studio 可查看当前录像的代理占用、核对回执后确认回收指定条目。隔离 Windows 浏览器已验证回收和回到原片；活动传输及生成期间保护代理",
   "todo": "外发与用户验收待后续批次",
   "updated": "2026-11-23",
   "sprints": [
    "sprint-editing-proxy"
   ]
  },
  {
   "id": "P012",
   "group": "B",
   "name": "本地语音识别 ASR",
   "change": "retained",
   "batches": [
    "1.4",
    "4"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14 · 已验证素材页对白原文及命令入口、校对后搜索、字幕采用与实拍副本导出 SRT。test02 共 43 段，查到“你很能打”，回看并按 4.380–5.380 秒入篮，刷新保留。",
    "2026-12-13 · 本机段级及逐词识别。已用《异人之下》的转录定位“你很能打”之后三秒，入篮重开并剪辑。",
    "src/gamingcreator/ui/static/video-retrieval-acceptance.html"
   ],
   "done": "素材页可逐句回听、校对、按原文或新文字搜索和入篮。剪辑可采用校对稿，已验保存重开及 SRT。支持本机段级及逐词识别。已用《异人之下》的转录定位“你很能打”之后三秒，入篮重开并剪辑。",
   "todo": "对白、专名、逐词同步及实况成片节奏待人评。",
   "updated": "2026-12-14",
   "sprints": []
  },
  {
   "id": "P013",
   "group": "B",
   "name": "视频语义时间线",
   "change": "retained",
   "batches": [
    "1.2",
    "4"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-13 · 分析时间线与原片分轨。已有实拍可按事件回看、定位采样帧和跨来源入篮。",
    "src/gamingcreator/ui/static/video-retrieval-acceptance.html"
   ],
   "done": "分析时间线与原片分轨。已有实拍可按事件回看、定位采样帧和跨来源入篮。",
   "todo": "请核对真实动作边界、空档和描述准确度。",
   "updated": "2026-12-13",
   "sprints": []
  },
  {
   "id": "P014",
   "group": "B",
   "name": "跨录像语义检索与时间定位",
   "change": "revised",
   "batches": [
    "1.4",
    "2",
    "4"
   ],
   "criteria": "原语义搜索保留交付证据。新增绝对时间、片头片尾与相对事件定位，结果按原片时钟回看，明确未覆盖范围。同库同查询记录冷热耗时及排序，2 万事件热查询中位目标 0.5 秒。顺序变化或未达标分别记录。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "docs/exec-plans/sprint-studio-workbench.md",
    "2026-11-22: Studio Assets sentence search preserves the local hybrid ranking. Real Comic Stars 3V3 query returned eight ranked hits; the first opened the exact source event and entered the clip basket. No analysis calls or new reservations.",
    "docs/exec-plans/evidence/e4-retrieval-20261214.json",
    "2026-12-14 · test02 两组对照各 40 次，连续检索复用向量时完整候选和得分不变。复用同次核验的候选视图，搜索期间原片或证据变动时保留不可用槽。",
    "2026-12-13 · 跨录像一句话搜索保留原排名，可记录漏检和耗时。已验绝对时间、片头片尾、事件及对白前后、覆盖提示和刷新后剪辑。",
    "src/gamingcreator/ui/static/video-retrieval-acceptance.html"
   ],
   "done": "跨录像一句话搜索保留原排名，可记录漏检和耗时。已验绝对时间、片头片尾、事件及对白前后、覆盖提示和刷新后剪辑。同源多版按所选版本定位，切换版本提示重查。首屏复用已核验命中，连续搜索可复用同版向量并查看耗时明细。",
   "todo": "模拟 2 万事件热查询中位 0.794 秒，未到 0.5 秒。待长库实测和独立时间标注。固定十槽人评见 P015。 保留未打包计时，补工作台长库实测。",
   "updated": "2026-12-18",
   "sprints": [
    "sprint-studio-workbench"
   ]
  },
  {
   "id": "P015",
   "group": "B",
   "name": "检索质量人工验收（Phase 0 门槛）",
   "change": "retained",
   "batches": [
    "4"
   ],
   "criteria": "事前冻结独立原片、查询和参考区间。逐条主玩法查询固定十槽，至少七条可用；单列稀疏与反例、漏检、错时码、耗时和费用。",
   "first": true,
   "delivery": "partial",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-15: 第八步分列空槽、重复、未判、漏检事件和时间误差，按已判主查询说明距 7/10 的差额。docs/exec-plans/studio-feature-connection.md#per-query-gaps",
    "2026-12-15 · /acceptance 按当前尝试版本提交，拒绝旧标签页误用新资料。评分须复核最近一次报告，缺失、篡改或重评失败不显示旧结论。独立人评 0/8。docs/exec-plans/studio-feature-connection.md#benchmark-current-attempt",
    "2026-12-15 · 单独更正同一动作的某段源时间，保留未登记输入；大记录可下载重开和交给后端，拒绝重复字段和填写人。独立人评 0/8。docs/exec-plans/studio-feature-connection.md#reference-interval-edit",
    "2026-12-14: Changes to registered intervals, authors or label version revoke reference declarations. Changes to candidate scores, linked events, reasons, date or reviewer revoke review. Protect unfinished work on import. No real assessment; formal acceptance is still 0/8. docs/exec-plans/studio-feature-connection.md#benchmark-record-confirmation",
    "2026-12-14: On source path replacement clear that recording's declarations and query bindings; preserve questions and other sources. Confirm registration overwrites. Synthetic browser checks only; formal human acceptance remains 0/8. docs/exec-plans/studio-feature-connection.md#benchmark-plan-path",
    "2026-12-14 · 第二步原片标注按查询保留未登记区间和备注，恢复草稿不带入确认或复核，下载仅含已登记区间。见 tests/test_benchmark_reference_browser.py。",
    "2026-12-14 · 第七步支持主动保存、恢复未填齐的本机草稿和待评项定位。下载沿用原记录校验，恢复不代签复核。见 tests/test_benchmark_review_aids_browser.py。",
    "2026-12-14 · 日常回看同序恢复、异版隔离、重复判定和漏检下载见 tests/test_studio_sentence_search_browser.py。tests/test_studio_time_location_browser.py 覆盖所选缺口版本、两页草稿冲突、批量时间参考对照、独立区间匹配、缺口排除及原片回看。开发样本未进入正式人评。",
    "2026-12-13 · 正式八步工具已联通，支持原片标注、冻结、版本绑定、原排名回看与评分。日常回看可下载含漏检的记录。",
    "src/gamingcreator/ui/static/video-retrieval-acceptance.html"
   ],
   "done": "正式八步和日常十槽已联通。八步提交核对版本；仅最新可核查的评分报告显示质量结论。更换录像须重选声明和查询归属，实质改动撤原确认或复核，三步覆盖异稿前需确认。原片标注换题保留输入，第二和第七步均可选本机草稿，判分可跳到下一待评项。日常回看可恢复同版同序判断与漏检，重复事件或相同原片区间只计一次。原片参考可自动保存、重开、清空，当前录像可批量对照、逐题回看并下载指标和漏检记录。第八步分列空槽、重复、未判、漏检事件和时间误差，按已判主查询说明距 7/10 的差额。",
   "todo": "正式独立验收 0/8。需先登记独立素材、事前查询及参考区间，再关联分析并人工评分。 完成独立检索评审，保留八步原始记录。",
   "updated": "2026-12-18",
   "sprints": []
  },
  {
   "id": "P016",
   "group": "B",
   "name": "多帧动作与事件先后核验",
   "change": "revised",
   "batches": [
    "1.4",
    "2",
    "4"
   ],
   "criteria": "用原片及相邻帧核对先后、成功和否定。缺少覆盖时不得断言“最后一次”。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-13 · 从事件或时间搜索进入多帧动作核对。实拍定位四个相邻帧并限段回放。离线已测否定、语音与画面文字冲突及缺帧。",
    "src/gamingcreator/ui/static/video-retrieval-acceptance.html"
   ],
   "done": "从事件或时间搜索进入多帧动作核对。实拍定位四个相邻帧并限段回放。离线已测否定、语音与画面文字冲突及缺帧。",
   "todo": "首末、成功与冲突由人核对。页面观察临时保留，动作质量待人评。 F009 用真实动作和静止反例核对先后与全部成本，单帧不得证明动作。",
   "updated": "2026-12-18",
   "sprints": []
  },
  {
   "id": "P017",
   "group": "B",
   "name": "人物、持有物与静态画面核对",
   "change": "revised",
   "batches": [
    "1.4",
    "2",
    "4"
   ],
   "criteria": "从素材页查看已有观察与来源，能定位原片。新增观察单独确认报价，失败能接续。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "tests/test_studio_static_observations.py",
    "tests/test_studio_assets_browser.py",
    "docs/exec-plans/studio-feature-connection.md",
    "2026-12-13 · 可导入观察、按同一主体跨集合分页检索、看证据图、定位原片。旧实发结果已重开并跳至 28.500 秒。新单帧实测报价，确认及恢复经离线验证。",
    "src/gamingcreator/ui/static/video-retrieval-acceptance.html"
   ],
   "done": "可导入观察、按同一主体跨集合分页检索、看证据图、定位原片。旧实发结果已重开并跳至 28.500 秒。新单帧实测报价，确认及恢复经离线验证。",
   "todo": "新一轮真实外发与失败恢复未实发复验，须另行确认。细节准确率待人评。 F010 原片人评须核对同人、同部位和共同证据；跨人物拼接及未知属性不得全匹配。",
   "updated": "2026-12-18",
   "sprints": []
  },
  {
   "id": "P018",
   "group": "B",
   "name": "游戏知识层（Wiki／补丁说明／用户资料）",
   "change": "retained",
   "batches": [
    "3",
    "4"
   ],
   "criteria": "本机知识条目可按游戏录入、查找、修订、对比并在策划和旁白核对版本。真实模型引用质量另验。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14 · 知识库工程交付见 docs/exec-plans/studio-feature-connection.md#knowledge-reopen。跨进程原件核对、5001 条窗口、目录导入及 Studio 方案重开已验；真实模型、人评、发行不计入。",
    "2026-11-01: local game knowledge entries with source kind/label, content-addressed immutable files and replaces-based version history; text or local file input via the activity-rule readers; game-scoped keyword search with citations and insert-into-narration; HTTP and unit tests; no automatic planner citation or web crawling",
    "2026-11-01: local directory batch import for txt/md (optional screenshots/PDF via existing read_rule_source OCR); CLI import-knowledge, POST /api/knowledge-import, creation-page folder path; source labels include 目录导入 + filename; no network scraping; duplicate game+text skipped; auto planner citation and web crawl still open",
    "docs/exec-plans/sprint-game-knowledge.md",
    "docs/exec-plans/sprint-studio-narration-revision.md",
    "2026-11-08: Studio manages local knowledge and imports real PNG/PDF with OCR source warnings. Matched current knowledge is frozen into v2 planning requests/quotes and adopted citations; empty context retains v1. Fake transport and baseline-v1 disk compatibility verified; real AI and human quality remain unassessed.",
    "2026-11-21: Studio reads public HTTPS pages on request and saves a selected continuous excerpt with the final URL, fetch time and hashes. Verified a developer announcement and publisher listing from the real Manga Allstar project, including redirect provenance, immutable prior version and current planning lookup.",
    "2026-12-14 · 策划资料、方案和旁白可核对对应版本全文。实存漫画群星资料高亮 118 字。模拟策划重开后分列旧稿与修订，见 docs/exec-plans/studio-feature-connection.md#b-review。",
    "2026-12-14 · 网页可直接转手动摘录，仅预填站点，失败不重发。已实测切换方式保留草稿、素材知识库带入剪辑草稿、按当前主题预览同版登记资料、刷新保留及跨项目过期结果隔离。见 docs/exec-plans/studio-feature-connection.md#b-review。",
    "2026-12-13 · 素材页直接管理本机知识，可导入文本、目录、截图、PDF 和公开网页，查历史、对比和复制出处。已核对漫画群星两版实存资料。",
    "src/gamingcreator/ui/static/video-retrieval-acceptance.html"
   ],
   "done": "素材页直接管理本机知识，可导入文本、目录、截图、PDF 和公开网页，查历史、对比和复制出处。网页失败可转手动摘录，保存后可见原文与来源。可带入剪辑需求，策划前、方案重开及旁白引用可查当时全文、高亮摘录并查看后续修订。旧稿可按编号回查超出检索范围的原件，修订资料不全时提示。已核对漫画群星两版资料。",
   "todo": "真实模型引用和人评待验。动态或登录网页须手动导入有权使用的摘录。",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-game-knowledge",
    "sprint-studio-narration-revision",
    "sprint-knowledge-version-compare"
   ]
  },
  {
   "id": "P019",
   "group": "C",
   "name": "Creative Brief：一句话需求→结构化需求",
   "change": "retained",
   "batches": [
    "1.1",
    "2",
    "3"
   ],
   "criteria": "",
   "first": true,
   "delivery": "delivered",
   "impl": "delivered",
   "quality": "template_draft_not_human_accepted",
   "release": "not_released",
   "remaining": "工程链路与旧版真实闭环已核；v3 新结果结构用封闭替身验，真实模型对更广范围需求的理解质量仍单独待验。",
   "evidence": [
    "2026-12-17：AI 需求结果区分肯定、排除、待决定的平台。真实工作台经明确确认填入两个有序平台，旧回执可回读；明确否定或二选一不静默沿用默认平台。见 docs/exec-plans/studio-feature-connection.md#brief-ai-platform-intent。",
    "2026-12-15: 局部镜头缩时不改全片时长，主题改口移出反向栏；同名冲突不登记新方案。docs/exec-plans/studio-feature-connection.md#brief-corrections",
    "2026-12-15 · 本机解析 1:30、1分30 与平台否定列表，区分原片时间、比分和画幅；Studio 先预览后填写，刷新保留。docs/exec-plans/studio-feature-connection.md#brief-clock",
    "2026-12-14 · 本机解析区分整片时长、片头片尾及平台否定。真实 Studio 表单预览、确认填入与刷新见 tests/test_studio_edit_browser.py::test_local_brief_distinguishes_shot_time_and_rejected_platform。",
    "docs/exec-plans/sprint-creation-planner.md",
    "tests/test_creation_planner.py",
    "scripts/plan-creation.ps1",
    "docs/exec-plans/sprint-creation-workspace.md",
    "docs/exec-plans/sprint-live-creation-loop.md",
    "tests/test_creation_jobs.py",
    "tests/test_creation_workspace_browser.py"
   ],
   "done": "总览定位一句话输入框，改句保留上次解析。一句话可指定多个平台；真实漫画群星按抖音、B站顺序生成两个包并排除快手。草稿和发布页可恢复默认，保存同一成片保留手选。旧 AI 回执可回读。本机规则区分总长与开头、结尾时长；可处理平台改口及否定，冲突时要求先核对。局部镜头缩时不改全片时长，主题改口移出反向栏；同名冲突不登记新方案。AI 结果也区分确定、排除与未决平台；明确确认后才更新，二选一不猜测。",
   "todo": "v3 的真实模型理解与更多复杂需求另验；旧模型与本机实证保留。",
   "updated": "2026-12-17",
   "sprints": [
    "sprint-creation-planner",
    "sprint-creation-workspace",
    "sprint-j1-creation-usability",
    "sprint-live-creation-loop"
   ]
  },
  {
   "id": "P020",
   "group": "C",
   "name": "活动投稿备忘与旧条款回读",
   "change": "revised",
   "batches": [
    "1.1",
    "5"
   ],
   "criteria": "新投稿只保存可选人工备忘，不要求网页、截图、PDF 或文本自动解析。旧作品仍可查看原条款。",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14 · 预览时固定人工备忘，发布页可重开；旧方案照常回读已保存条款。跨进程和平台包验证见 docs/exec-plans/studio-feature-connection.md#campaign-memo。",
    "docs/exec-plans/sprint-activity-rules.md",
    "tests/test_studio_activity_rules_browser.py",
    "2026-11-08: Studio local activity-rule panel reuses the existing extraction API; citations, explicit application to the current brief, source/project/unmount stale-result isolation, and text-input topic round-trip verified by 12 real HTTP browser cases. No cloud calls, remote URL fetching or large editor dependency; existing OCR/PDF evidence reused, creative quality unreviewed.",
    "2026-11-01: offline activity-rule extraction (name, period, platforms, min/max duration, orientation, required topics, forbidden items) with exact source-line citations from pasted text or local txt/md/html, screenshots via Windows OCR and PDFs via Windows.Data.Pdf page rendering + OCR; one-click brief filling; real Windows screenshot/PDF tests pass; no network fetching or model understanding",
    "2026-11-20: user-applied campaign requirements and line citations carry through saved plans and into the publishing checklist. See sprint-campaign-submission.",
    "tests/test_studio_activity_rules_browser.py"
   ],
   "done": "Studio 活动备忘随方案固定，发布页按成片版本重开，平台包不含备忘。旧记录保留条款和出处。",
   "todo": "实际投稿前仍须人工核对，未发送到平台。",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-campaign-submission",
    "sprint-activity-rules"
   ]
  },
  {
   "id": "P021",
   "group": "C",
   "name": "剪辑简案预览、按需对照与选用",
   "change": "revised",
   "batches": [
    "1.1",
    "2",
    "3"
   ],
   "criteria": "默认一张简案，按需再生成备选。预览片源、入出点、文案和音画安排，对照只列差异。仅选用后制作。",
   "first": true,
   "delivery": "delivered",
   "impl": "delivered",
   "quality": "template_draft_not_human_accepted",
   "release": "not_released",
   "remaining": "工程流程已核；模板创意效果与主题语义仍待人评，未验发行。",
   "evidence": [
    "2026-12-14 · 明示成片秒数、帧数和帧率；差异可按需展开，零差异不重复展示。见 docs/exec-plans/studio-feature-connection.md#compare-preview 与 tests/test_studio_edit_browser.py。",
    "docs/exec-plans/sprint-creation-planner.md",
    "tests/test_creation_planner.py",
    "scripts/plan-creation.ps1",
    "docs/exec-plans/sprint-creation-workspace.md",
    "docs/exec-plans/sprint-ai-plan-duration.md",
    "tests/test_creation_jobs.py",
    "tests/test_creation_workspace_browser.py",
    "tests/test_plan_reasoning_jobs.py",
    "tests/test_studio_planning_browser.py"
   ],
   "done": "七类作品均核对片源、时长和主题。按需对照可展开全部差异，未选不渲染，选用后导出 30 秒。既有 AI 三案与补时可重开",
   "todo": "创意效果与主题语义待人评，未验发行",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-creation-planner",
    "sprint-creation-workspace",
    "sprint-j1-creation-usability",
    "sprint-ai-theme-planning",
    "sprint-planning-observation-refs",
    "sprint-ai-plan-duration"
   ]
  },
  {
   "id": "P022",
   "group": "C",
   "name": "视频结构模板（攻略／功能展示／广告／实况）",
   "change": "retained",
   "batches": [
    "2",
    "3"
   ],
   "criteria": "",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14 · 七类本机推荐模板、显式高分开场、广告演示与实况原序已走通，详见 docs/exec-plans/studio-feature-connection.md#explicit-hook 与 tests/test_material_scoring.py。",
    "2026-11-01: offline structure templates for feature showcase / guide / campaign (roles, duration weights, ~1.5s per shot cap) recommended first; generic plans byte-identical; 200 related tests; gc-reviewer PASS; ad/live templates and model-based structure not done"
   ],
   "done": "七类本机模板已走通。显式高分开场先放所选片段中分数最高者，剩余按来源顺序，推荐高光仍按原结构",
   "todo": "模板创意、模型理解与成片质量待独立评估",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-content-modes"
   ]
  },
  {
   "id": "P023",
   "group": "C",
   "name": "素材评分（需求匹配等加权）",
   "change": "retained",
   "batches": [
    "1.4",
    "2",
    "4"
   ],
   "criteria": "",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14 · 高光的通用剪法按去重后的区间与候选池重新评分；待选和选中时明示已测占权重、分项及未知项。见 docs/exec-plans/studio-feature-connection.md#material-score。",
    "2026-11-01: explicit master-plan 8-dimension material score per candidate; only offline-measurable dimensions scored (topic match, fact/tag detail proxy, description novelty, usable length, uncertainty proxy) with coverage reported, visual/emotional/narrative unknown; modes pick by score; 164 related tests; real demo-phase0 plans scored 0.58-0.94",
    "2026-11-21: offline Studio and CLI plan ordering uses the luma spread of hash-verified saved frames inside each candidate interval. Real Atom highlight omitted the near-white frame interval and rendered a 30-second MP4. See docs/exec-plans/sprint-material-scoring.md."
   ],
   "done": "按去重后区间计分。方案预览和选中镜头均可展开八维依据、权重及未知项，替换不继承旧分；历史 Atom 已验证亮度对比选片",
   "todo": "亮度对比不能代表清晰度，情绪和叙事价值仍未知，排序效果待人评",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-material-scoring"
   ]
  },
  {
   "id": "P024",
   "group": "C",
   "name": "素材缺口发现",
   "change": "retained",
   "batches": [
    "1.4",
    "2",
    "3",
    "4"
   ],
   "criteria": "",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14 · 待选方案可见提醒，采用后按完整缺口主题打开关键词搜索并返回；含中文括号、已折叠素材箱与细节模式见 docs/exec-plans/studio-feature-connection.md#material-gaps。",
    "2026-11-01: non-blocking plan advisories (too few clips, insufficient total footage, short output, single source, single-clip topic, unknown dimensions) with suggestions alongside existing blocking gaps; real demo-phase0 single-source advisory correct"
   ],
   "done": "待选先看提醒，采用后按完整缺口主题打开素材箱并带回。已有漫画群星 1V1 和跨录像带回代号 Atom 实拍验证",
   "todo": "跨措辞匹配和补回素材的创作质量待人评",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-material-scoring"
   ]
  },
  {
   "id": "P025",
   "group": "C",
   "name": "按已有镜头起草、导入和修改解说稿",
   "change": "revised",
   "batches": [
    "3"
   ],
   "criteria": "已有方案可导稿、按镜头改稿并保留引用。尚无方案时从稿件找画面单列 P054。",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14 · 原稿签名绑定作品、方案、父版本和音轨。手改正文不被覆盖，模板重开核验，AI 只读既有结果。见 docs/exec-plans/studio-feature-connection.md#narration-origins。",
    "2026-10-31: offline template narration draft from saved revision clip descriptions sized to the output clock (3.5 chars/s budget, evenly sampled clips, honest omitted count), GET narration-script API and workspace button feeding local narration; 11 new tests plus 113 related (.cache/narration-script.xml); real 12s plan produced a 36-character draft spanning first and last clips; quality not human-reviewed",
    "docs/exec-plans/sprint-ai-narration.md",
    "2026-11-15: saved-revision text-only AI narration with frozen knowledge, source quotes, manual adoption and free local synthesis; revision-v4, work budgets, response-loss read-only recovery and stale UI guards verified with fake transport. Real-model naturalness and human acceptance remain unassessed.",
    "2026-11-20: Studio can draft local showcase narration from themes retained by the saved timeline, then use local Huihui synthesis and export. Real Comic Stars footage produced a 60-second H.264/AAC video and a seven-file Bilibili package. See sprint-showcase-narration."
   ],
   "done": "本机模板及 AI 草稿改写、刷新后可核对起草镜头及引文。允许导稿、按镜头编辑，来源变化不挂错引用",
   "todo": "语义、听感和自然度待人评；旧14秒39字超预算失败原件不重发",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-showcase-narration",
    "sprint-narration-script",
    "sprint-ai-narration",
    "sprint-attached-ai-narration"
   ]
  },
  {
   "id": "P026",
   "group": "C",
   "name": "本机旁白合成与试听",
   "change": "revised",
   "batches": [
    "3",
    "5"
   ],
   "criteria": "优先使用免费本机声音，缺失时提示安装，不自动切到云端。按实测时长核对字幕和镜头。限时模式下三份原稿各自完整配音并在 180 秒内导出。最高档仍超时须报实测时长，禁止删稿或截音。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "语速与人声听感待人评。保留本机默认和云端整篇配音入口。",
   "evidence": [
    "2026-12-19 导演可勾选评测限时三分钟。本机慧慧缩短句尾静音，按实测逐档试速，三份正文逐字保留。 见 docs/exec-plans/director-acceptance.md#locked-review",
    "2026-12-15: 增加独立 Windows en-US SAPI 检查，要求生产合成器逐句生成有声 PCM、时间连续且回执回读一致，缺语言时明确未验证。检查本身不代表已运行或中文效果达标。",
    "2026-12-14 · 仅默认选可用本机音色，缺失提示安装并可重查；恢复草稿不自动选择付费声音。关闭背景压低也可按镜头出片，见 docs/exec-plans/studio-feature-connection.md#narration-voices。",
    "2026-10-31 R2-I: local Windows SAPI narration asset jobs, preview, output-frame attachment with gain/ducking, inherit/remove/ancestor restore, three-way mix render; 165 targeted tests (.cache/narration-main.xml), real Huihui 5.688s voice located at 3.000s in a 360-frame MP4 (.cache/narration-real-render.json), Bilibili seven-file package from the narrated render; code-quality-guard PASS; voice license unknown",
    "docs/exec-plans/sprint-studio-narration-revision.md",
    "tests/test_studio_narration_revision_browser.py",
    "2026-11-08: Studio edits attached narration, restores per-asset local drafts and resynthesizes with free local voices into a new revision. Late results and asset-switch draft isolation verified; real WAV/MP4/7-file package chain uses explicit fake voice engine. Voice quality and human acceptance remain unassessed.",
    "2026-11-20: Windows synthesis captures sample offsets for each spoken sentence in an optional verified receipt field. Existing narration can be reopened and locally re-synthesized. See sprint-narration-captions."
   ],
   "done": "默认本机配音，音色缺失提示安装和重查，不从旧稿自动选付费。两段 SRT 与真实成片声音区间逐 10 毫秒核对一致。另有整篇配音模型和音色选择，按稿找片与分段重录仍用本机。 导演可勾选评测限时三分钟。本机慧慧缩短句尾静音，按实测逐档试速，三份正文逐字保留。",
   "todo": "语速与人声听感待人评。保留本机默认和云端整篇配音入口。",
   "updated": "2026-12-19",
   "sprints": [
    "sprint-narration-captions",
    "sprint-local-narration",
    "sprint-studio-narration-revision",
    "sprint-attached-ai-narration"
   ]
  },
  {
   "id": "P027",
   "group": "C",
   "name": "Edit Decision（结构化剪辑决策）",
   "change": "retained",
   "batches": [
    "1.3",
    "2",
    "3"
   ],
   "criteria": "",
   "first": true,
   "delivery": "delivered",
   "impl": "delivered",
   "quality": "template_draft_not_human_accepted",
   "release": "not_released",
   "remaining": "Complex edit instruction coverage and decision quality remain to be assessed.",
   "evidence": [
    "2026-12-14: Studio mixed-source same-time replacement and slow motion preview, undo and reopen, 420 frame verification; see docs/exec-plans/studio-feature-connection.md#edit-projections",
    "docs/exec-plans/studio-feature-connection.md",
    "docs/exec-plans/sprint-creation-planner.md",
    "tests/test_creation_planner.py",
    "scripts/plan-creation.ps1",
    "docs/exec-plans/sprint-creation-workspace.md",
    "tests/test_creation_jobs.py",
    "tests/test_creation_workspace_browser.py",
    "docs/exec-plans/sprint-creation-editing.md",
    "tests/test_creation_editing.py",
    "tests/test_creation_revision_jobs.py",
    "tests/test_creation_editing_browser.py",
    "docs/exec-plans/sprint-clip-replacements.md",
    "tests/test_clip_replacement_core.py",
    "tests/test_clip_replacement_jobs.py",
    "tests/test_clip_replacement_http.py",
    "tests/test_clip_replacement_browser.py",
    "docs/exec-plans/sprint-ai-companion-fit.md"
   ],
   "done": "替换或改速可预览、撤销、保存重开并导出；跨录像同时间替换也只标目标镜头。锁定内容和成片时序已核对",
   "todo": "复杂 AI 修改指令的覆盖与决策质量待验证",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-creation-planner",
    "sprint-creation-editing",
    "sprint-clip-replacements",
    "sprint-ai-companion-fit"
   ]
  },
  {
   "id": "P028",
   "group": "D",
   "name": "本地渲染与成片文件复核",
   "change": "revised",
   "batches": [
    "2",
    "3",
    "5"
   ],
   "criteria": "核对所选版本实际 MP4 的解码、时长、音画轨道、字幕与关键镜头，不以预览或计划文件替代。保持 4 GiB 临时预算，长稿含硬切与连续转场时核对导出帧数和末尾音轨。",
   "first": true,
   "delivery": "delivered",
   "impl": "delivered",
   "quality": "technical_render_tests_passed_creative_quality_unreviewed",
   "release": "not_released",
   "remaining": "已核跨录像、受保护字幕、混合帧率与变速淡化。更广泛的真实创作质量待人评。",
   "evidence": [
    "2026-12-19 长片分组处理相邻转场，释放已拼接分段，三个 720p 版本均完整解码。 见 docs/exec-plans/director-acceptance.md#locked-review",
    "2026-12-15: 转场链完成下一次合成后回收上一个中间文件。8 镜 246 帧夹具采样峰值约降 49%，各帧时钟和成片、PCM、字幕摘要未变；不代表纯直切提速，见 docs/exec-plans/studio-feature-connection.md#rolling-join",
    "2026-12-15: 方案或修订版导出时，原工作台可显示实际已处理镜头数、最终合成与编码、核验阶段；进度不作完成凭据。见 docs/exec-plans/studio-feature-connection.md#render-stage",
    "2026-12-15: 增加用户主动选择的左侧滑入名条，浏览器、MP4 与透明 MOV 按同一输出帧定位；不足 5 帧仅使用普通名条。见 docs/exec-plans/studio-feature-connection.md#native-slide",
    "2026-12-15: 工作台原生开场标题和选中镜头游戏名条，按输出帧淡化，复用可撤销图层、另存和本机导出，已核实字卡与烧录字幕像素；不自动识别游戏或跟踪镜头，见 docs/exec-plans/studio-feature-connection.md#native-cards",
    "2026-12-15: 按样本同步两路音频后再做旁白和音乐压低。复验 75 帧、120000 样本及末段声道、声量与三种频率，不补静音或放宽成片校验。见 docs/exec-plans/studio-feature-connection.md#paired-ducking",
    "2026-12-14: Verified mixed-source clips and locked captions; enforced MP4 audio clock, decoded AAC coverage and output format. See docs/exec-plans/studio-feature-connection.md#audio-receipt",
    "docs/exec-plans/sprint-creation-render.md",
    "tests/test_creation_render.py",
    "scripts/render-creation.ps1",
    "docs/exec-plans/sprint-creation-workspace.md",
    "tests/test_creation_jobs.py",
    "tests/test_creation_workspace_browser.py",
    "docs/exec-plans/sprint-clip-speed.md",
    "tests/test_clip_speed_core.py",
    "tests/test_clip_speed_render.py",
    "tests/test_clip_speed_browser.py",
    "docs/exec-plans/sprint-clip-transitions.md",
    "tests/test_clip_transition_core.py",
    "tests/test_clip_transition_render.py",
    "tests/test_clip_transition_browser.py",
    "docs/archive/sprints/sprint-t23-render-safe-area-badge.md",
    "tests/test_creation_presentation.py",
    "src/gamingcreator/domain/creation_presentation.py",
    "docs/exec-plans/sprint-timed-overlays.md",
    "tests/test_creation_overlays.py",
    "tests/test_overlay_assets.py",
    "tests/test_overlay_http.py",
    "tests/test_overlay_render.py",
    "tests/test_overlay_revisions.py",
    "tests/test_overlay_composition.py",
    "tests/test_studio_overlays_browser.py"
   ],
   "done": "实测 MP4 整片解码，核对跨源换镜、保护字幕、时序和六个声音采样点；拒绝空洞、偏移、长短音轨和错误编码。开场标题、游戏名和烧录字幕在导出 MP4 中的像素已核。左侧滑入名条与透明 MOV 实测位移一致。导出时原服务可显示已处理镜头数、合成编码或核验阶段。转场中间文件滚动回收，8 镜夹具峰值下降约 49%，成片摘要不变。 长片分组处理相邻转场，释放已拼接分段，三个 720p 版本均完整解码。",
   "todo": "更大范围真实作品和创作质量待人评",
   "updated": "2026-12-19",
   "sprints": [
    "sprint-creation-render",
    "sprint-clip-speed",
    "sprint-clip-transitions",
    "sprint-timed-overlays"
   ]
  },
  {
   "id": "P029",
   "group": "D",
   "name": "镜头字幕、逐词高亮与字幕导出",
   "change": "revised",
   "batches": [
    "3",
    "5"
   ],
   "criteria": "逐词模式需要真实词级时间。无词级结果保留整段字幕，核对 SRT、烧入画面和时间线。横竖画幅与大字各核长句，每页最多两行，预览与烧录按同一时间换页。不得将换行写回配音稿。",
   "first": true,
   "delivery": "delivered",
   "impl": "delivered",
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "工程已交付；真实语音的识别准确率与逐帧同步质量、不同电脑字体呈现、剪辑软件样式往返仍待人工验收。常用字体缺失时会回退，不承诺跨机器像素相同。",
   "evidence": [
    "2026-12-19 预览和烧录共用中文长句分行与分页，显示换页提示，保留原句时钟及 SRT。 见 docs/exec-plans/director-acceptance.md#locked-review",
    "2026-12-17：同一成片可按实际录像分别绑定已核对的词级结果。真实工作台预览与原生导出检验不同来源的中英文词时、独立整句 SRT；见 docs/exec-plans/studio-feature-connection.md#multi-source-word-caption。",
    "2026-12-15: 删镜后原旁白过长，预览仍可改镜头字幕，保存与出片仍拦截。撤销恢复原录音和两条 SRT。docs/exec-plans/studio-feature-connection.md#caption-overflow",
    "2026-12-15: SRT 轨道保持整条起止，重叠旁白与原声可分行定位，悬停精确到毫秒。docs/exec-plans/studio-feature-connection.md#srt-whole-cues",
    "2026-12-15: 逐词显示仅作用于烧入画面。工作台真导出两版 SRT 字节相同、逐词与整段切换不丢校对码。docs/exec-plans/studio-feature-connection.md#word-burn-only",
    "2026-12-15: 本机逐词可选中文、英文或自动，按请求语种隔离复用；旧版仍可读取。docs/exec-plans/studio-feature-connection.md#local-asr-language",
    "2026-12-15: 真实《42 中队》本机中文识别 18 词与 26 段整句回退；工作台复用校对码导出混排和纯回退两段。保留原 SRT，未验证识别准确率。docs/exec-plans/studio-feature-connection.md#mixed-asr",
    "2026-12-15: Linux 仅用项目隔离环境和已安装的固定模型；实测四段原片，缺词时不保存残缺结果，0 词不自动填码。合成中文正控实导 7 词与 180 帧，非质量验收。docs/exec-plans/studio-feature-connection.md#asr-linux",
    "2026-12-14: Mixed word and segment captions within the same clip retain unmeasured sentences; verified output pixels and unchanged segment SRT with a fixture word sidecar. See docs/exec-plans/studio-feature-connection.md#caption-coverage",
    "docs/exec-plans/sprint-creation-subtitles.md",
    "2026-11-22: Studio burn-in supports CJK font and RGB color. Verified real Manga Allstar MP4 and Bilibili package pixels, with legacy and independent SRT timing preserved.",
    "tests/test_creation_subtitles.py",
    "tests/test_creation_subtitle_render.py",
    "tests/test_creation_workspace_http.py",
    "docs/exec-plans/sprint-creation-caption-editing.md",
    "tests/test_creation_caption_editing.py",
    "docs/exec-plans/sprint-clip-speed.md",
    "tests/test_clip_speed_core.py",
    "tests/test_clip_speed_render.py",
    "tests/test_clip_speed_browser.py",
    "docs/exec-plans/sprint-clip-transitions.md",
    "tests/test_clip_transition_core.py",
    "tests/test_clip_transition_render.py",
    "tests/test_clip_transition_browser.py",
    "docs/archive/sprints/sprint-t24-subtitle-word-timing.md",
    "tests/test_asr_word_timing.py",
    "src/gamingcreator/application/asr_word_timing.py",
    "docs/exec-plans/sprint-studio-caption-editor.md",
    "tests/test_studio_caption_editor_browser.py",
    "docs/exec-plans/sprint-studio-caption-preview.md",
    "tests/test_studio_caption_preview.py",
    "tests/test_studio_caption_preview_browser.py",
    "2026-11-20: verified narration intervals follow draft and saved audio placement in Studio, SRT, FFmpeg burn-in and FCPXML. Four real narration captions exported on a 60-second Comic Stars video and carried into the local Bilibili package. See sprint-narration-captions.",
    "2026-11-21: Studio independently downloaded the saved Comic Stars revision's SRT and FFprobe read five cues beginning at 2.5 seconds. OTIO, FCPXML and Premiere XML retained the five corresponding frame intervals."
   ],
   "done": "同镜按时间区间切换逐词与整句，无逐词的后句不再消失；烧入像素和独立 SRT 已复核，旁白、手写与留空保留。本机逐词可选中文、英文或自动，按请求语种隔离复用；旧版仍可读取。仅烧入模式启用词级预览和导出，SRT 与轨道一条对应一块，旁白与原声重叠时可分行定位。删镜后原旁白过长仍可改镜头字幕，不截短录音、不允许带冲突出片。跨录像可同时逐词高亮，各源独立核对，SRT 仍保留整句；旧单录像兼容。 预览和烧录共用中文长句分行与分页，显示换页提示，保留原句时钟及 SRT。",
   "todo": "真人中英文识别及词级同步、不同电脑字体与剪辑软件样式往返待验",
   "updated": "2026-12-19",
   "sprints": [
    "sprint-narration-captions",
    "sprint-premiere-narration-track",
    "sprint-creation-subtitles",
    "sprint-creation-caption-editing",
    "sprint-studio-caption-editor",
    "sprint-studio-caption-preview"
   ]
  },
  {
   "id": "P030",
   "group": "D",
   "name": "BGM 选择、节奏匹配与定点音效",
   "change": "revised",
   "batches": [
    "3",
    "5"
   ],
   "criteria": "核对配乐切点、无配乐选项和一次性音效起点及音量。导出后解码核查音效不循环，越界有提示，测试音不得进入正式包。",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-19 导演可匹配已声明授权的配乐或选择本机试音。另选一个音效，按建议点播一次，可调整、移除、保存和重开。 见 docs/exec-plans/director-acceptance.md#locked-review",
    "2026-12-15: 两种本机合成试音，确认后以授权未知登记、手选混入，真实浏览器和双声道回读见 docs/exec-plans/studio-feature-connection.md#music-sketches",
    "2026-12-14: Local music matching respects the exclusive MP4 end across loops. Verified 12 measured HTTP boundaries and six seconds of looped audio. See docs/exec-plans/studio-feature-connection.md#audible-beats",
    "docs/exec-plans/sprint-creation-audio-mix.md",
    "docs/exec-plans/sprint-ad-rhythm-matching.md",
    "docs/exec-plans/sprint-mode-music-recommendations.md",
    "tests/test_music_library.py",
    "tests/test_creation_audio_render.py",
    "tests/test_creation_audio_jobs.py",
    "tests/test_creation_audio_browser.py"
   ],
   "done": "七种模式按节奏与切点推荐本机曲目，试听、重开和出包已验。仅命中成片内可听拍点，含循环末拍边界。本机可试听两首合成曲，登记后手选，不自动改片 导演可匹配已声明授权的配乐或选择本机试音。另选一个音效，按建议点播一次，可调整、移除、保存和重开。",
   "todo": "风格理解、响度与听感待人评；商用授权由创作者核实",
   "updated": "2026-12-19",
   "sprints": [
    "sprint-creation-audio-mix",
    "sprint-ad-rhythm-matching",
    "sprint-mode-music-recommendations"
   ]
  },
  {
   "id": "P031",
   "group": "D",
   "name": "封面／标题／简介／Tags",
   "change": "retained",
   "batches": [
    "5"
   ],
   "criteria": "",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14: Verified two editions on one render, delayed package lookup, duplicate tags, decoded cover and exact seven-file package from the older edition. See docs/exec-plans/studio-feature-connection.md#edition-cover",
    "docs/exec-plans/sprint-publication-assets.md",
    "2026-11-22: independent cover headline saved and reopened in Studio; real Atom Bilibili and Douyin packages render the same chosen frame with the title after fitting to each aspect ratio.",
    "tests/test_creation_publication.py",
    "tests/test_creation_publication_http.py",
    "tests/test_creation_publication_browser.py"
   ],
   "done": "同一成片多版封面标题、简介和标签独立保存。旧版回读与平台包选帧、文案已核；重复标签阻止出包，定位未完不改封面",
   "todo": "创作文案与封面设计质量待人评",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-publication-assets"
   ]
  },
  {
   "id": "P032",
   "group": "D",
   "name": "轻量编辑器（调入出点、换镜头、改字幕、换 BGM、重渲染）",
   "change": "retained",
   "batches": [
    "1.3",
    "2",
    "3",
    "5"
   ],
   "criteria": "",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-15: 已保存整片粗剪可预览并成组添加定稿游戏名条，只采文件名直命中，不采用排除法推测；另存重开与原生出片见 docs/exec-plans/studio-feature-connection.md#script-nameplates",
    "2026-12-15: 已完成的攻略/解说证据成片可按真实镜头核对、选择并一笔添加原主题章卡到草稿，支持撤销、重开和再导出，不自动确认步骤因果。见 docs/exec-plans/studio-feature-connection.md#chapter-cards",
    "2026-12-15: 增加用户主动选择的左侧滑入名条，浏览器、MP4 与透明 MOV 按同一输出帧定位；不足 5 帧仅使用普通名条。见 docs/exec-plans/studio-feature-connection.md#native-slide",
    "2026-12-15: 工作台原生开场标题和选中镜头游戏名条，按输出帧淡化，复用可撤销图层、另存和本机导出，已核实字卡与烧录字幕像素；不自动识别游戏或跟踪镜头，见 docs/exec-plans/studio-feature-connection.md#native-cards",
    "2026-12-14: Blocked keyboard deletion during active export and verified mixed-source clip swap, speed, caption, BGM, draft recovery, version save and 420-frame rerender. See docs/exec-plans/studio-feature-connection.md#edit-busy",
    "docs/exec-plans/sprint-creation-editing.md",
    "tests/test_creation_editing.py",
    "tests/test_creation_revision_jobs.py",
    "tests/test_creation_editing_browser.py",
    "docs/exec-plans/sprint-creation-caption-editing.md",
    "tests/test_creation_caption_editing.py",
    "docs/exec-plans/sprint-clip-speed.md",
    "tests/test_clip_speed_core.py",
    "tests/test_clip_speed_render.py",
    "tests/test_clip_speed_browser.py",
    "docs/exec-plans/sprint-clip-transitions.md",
    "tests/test_clip_transition_core.py",
    "tests/test_clip_transition_render.py",
    "tests/test_clip_transition_browser.py",
    "docs/exec-plans/sprint-clip-replacements.md",
    "tests/test_clip_replacement_core.py",
    "tests/test_clip_replacement_jobs.py",
    "tests/test_clip_replacement_http.py",
    "tests/test_clip_replacement_browser.py",
    "docs/exec-plans/sprint-studio-caption-editor.md",
    "tests/test_studio_caption_editor_browser.py",
    "docs/exec-plans/sprint-clip-draft-recovery.md",
    "tests/test_studio_clip_drafts_browser.py",
    "2026-11-15: per-work browser-local clip snapshots with parent receipt and whole-payload hash, explicit cross-refresh restore and real revision save; clip-only backup visibly freezes when unsupported edits occur. Full project operation replay and human usability remain unassessed."
   ],
   "done": "剪辑、裁剪、换镜、改字幕、换配乐、快照恢复和重渲染已核。保存或渲染期间禁止键盘误删；空闲后删除、撤销恢复正常。可手动套开场标题与本镜游戏名，按添加时的成片时间保存，后续移镜不会自动跟随。可选左侧滑入，短于 5 帧仅可用普通名条。可从已核成片勾选有完整画面证据的章卡，一次添加至草稿并撤销。已保存粗剪可预览及成组添加文件名直命中的定稿游戏名条，不充作证据章卡。",
   "todo": "完整工程操作回放和整体易用性待人评；本机恢复依赖原作品及资产仍可读",
   "updated": "2026-12-15",
   "sprints": [
    "sprint-studio-work-names",
    "sprint-creation-editing",
    "sprint-clip-replacements",
    "sprint-studio-caption-editor",
    "sprint-studio-workbench",
    "sprint-clip-draft-recovery",
    "sprint-full-edit-draft",
    "sprint-draft-replacements-overlays"
   ]
  },
  {
   "id": "P033",
   "group": "D",
   "name": "专业剪辑软件导出（FCPXML／OTIO／Premiere XML）",
   "change": "retained",
   "batches": [
    "5"
   ],
   "criteria": "同项目分别导入 FCPXML、OTIO、Premiere XML 对应目标软件，移动素材后重链并重开。核对剪点、原声、音量点、字幕和混音参照。记录软件版本和不支持项，不以 XML 解析代替实导。",
   "first": false,
   "delivery": "partial",
   "impl": "partial",
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "Native automation beyond verified straight-cut FCPXML source gain, ducking and caption styling other than matched-render iTT foreground color and bold; Final Cut/DaVinci/Premiere import, media relinking and round-trip verification.",
   "evidence": [
    "2026-12-19: 仅原声的整帧变速直切按成片帧写入分轨 FCPXML 音量点，保留原片裁切、速度与参考混音。工作台实导及 1.9 DTD 校验通过，未验商业剪辑软件导入。见 docs/exec-plans/studio-feature-connection.md#retimed-source-volume-handoff",
    "2026-12-19: 核对匹配实烧成片和 ASS 后，将实际自选字色与大字粗体写入混音交接 ZIP 的普通及混音 FCPXML iTT 字幕样式，原 SRT、时标及其他格式不改。真工作台实导验证，未验剪辑软件导入。见 docs/exec-plans/studio-feature-connection.md#matched-itt-style",
    "2026-12-15: Premiere XML 原速直切跳过无声原片音轨，后段保留绝对帧，独立旁白与配乐仍交接。 docs/exec-plans/studio-feature-connection.md#silent-premiere",
    "2026-12-15: OTIO 无声原片按原速直切的镜长写空位，整部无原声不建 A1。保留字幕、配音与配乐。 docs/exec-plans/studio-feature-connection.md#silent-otio",
    "2026-12-15: FCPXML 跳过已知无声原片的声道及音量效果；全无原声不再宣称已写原声自动化。 docs/exec-plans/studio-feature-connection.md#silent-fcp",
    "2026-12-15 · 原速直切等可核对条件下，分轨 FCPXML 按各镜本地时间写入原声音量曲线，混音包注明范围；八组下载与包核对，未验实际导入。docs/exec-plans/studio-feature-connection.md#fcpxml-envelope",
    "2026-12-15: Premiere XML 写入原声、旁白和配乐各段静态线性音量，兼容短尾循环，参考混音不重复调音。未验 Premiere 导入。docs/exec-plans/studio-feature-connection.md#premiere-levels",
    "2026-12-14: Mix handoff now carries exact output-frame source envelope offsets and identified sidechain recipes in a versioned companion, linked to the verified WAV. No synthetic ducking intervals or native automation claims. See docs/exec-plans/studio-feature-connection.md#timeline-mix-automation",
    "2026-12-14: New burns archive the exact subtitle-only ASS consumed by FFmpeg. The matching reference-mix ZIP checks and delivers those bytes with the original canvas and cue count. No reconstruction from SRT, no bundled fonts or claim of native NLE styling. See docs/exec-plans/studio-feature-connection.md#timeline-ass",
    "2026-12-14: Saved static gain carried into FCPXML 1.9 per-clip adjust-volume and OTIO per-track handoff metadata. No extra gain on the reference mix. docs/exec-plans/studio-feature-connection.md#timeline-static-gains",
    "2026-12-14: OTIO A1 original sound now retains source trims and speed with V1; verified standalone download, 57-frame two-source cut and nine-file handoff. See docs/exec-plans/studio-feature-connection.md#source-retime",
    "2026-11-01: FCPXML 1.9 and OTIO JSON export of saved revisions with source file URIs, frame-aligned rational times, speed time maps and crossfades as centred transitions with whole-frame trims so exported length equals the render; real 34-clip revision exported (299/30s); not import-verified in Final Cut/DaVinci/Premiere; no Premiere XML or audio/subtitle tracks",
    "docs/archive/sprints/sprint-t25-timeline-export-av-tracks.md",
    "tests/test_timeline_export_av_tracks.py",
    "2026-11-01 T25: best-effort FCPXML title lane + stereo audio-channel-source, OTIO A1/Captions tracks, xmeml audio track + caption markers; NLE import still unverified",
    "docs/exec-plans/sprint-premiere-narration-track.md",
    "tests/test_premiere_narration_export.py",
    "tests/test_studio_timeline_download_browser.py",
    "2026-11-21: Studio downloaded Premiere XML from saved Atom revision 3ce724c412be4aec846078f1fa0bbe4a. OpenTimelineIO FCP XML adapter reopened two audio tracks with dry BGM clips of 90, 90 and 60 frames, all referencing the registered source.",
    "2026-11-21: Studio downloaded FCPXML 1.9 and OTIO from manga gameplay revision 1b8115afc7c14f58bfe5f941de9b59a1 with local Chinese narration starting at frame 75 and seven dry BGM cuts spanning 600 frames. OpenTimelineIO read back the audio tracks, FCPXML passed the versioned DTD, and downloads with music omitted preserved the original audio and narration.",
    "2026-11-21: Five captions from the same Comic Stars revision retained their sequence positions in native OTIO readback, FCPXML 1.9 caption elements and Premiere XML markers. The independent Studio SRT was decoded by FFprobe.",
    "2026-11-21: Studio downloaded a layer handoff ZIP twice for saved Atom revision ba4d582aaca7457786567cd0d3c3c501. Three 720x1280 ProRes 4444 clips were linked independently in all three timelines, with verified stacking, frame intervals, alpha and fades. Native OTIO readback and the FCPXML 1.9 DTD passed.",
    "2026-11-21: Studio exported a mixed reference ZIP from the matching Comic Stars render 3f7250d116b04c1f9cbdd5be5af884da. Its 960000 stereo 24-bit sample frames matched the decoded render; three alternate timelines use only that WAV. A stale render receipt was rejected and a separate Atom bundle combined reference audio with three transparent layers."
   ],
   "done": "分轨静态音量和原声变速；可核对的原速直切 FCPXML 另写原声关键帧；匹配成片交接原烧录 ASS、混音 WAV、实际音量点及两阶段压低设置。仅有原声、剪口对齐整帧的变速直切，FCPXML 也按成片帧写音量点；定向实导与 DTD 已验。直切、变速和叠化中，OTIO 为已核无原声的镜头留空位，Premiere XML 不引用不存在的原声；后续原声位置不变。混音编码保留声音样本并修正时钟，工作台已下载变速叠化参考混音包。匹配实烧成片的自选字色与大字粗体写入混音交接包的两份 FCPXML 可编辑字幕，SRT、字幕时标及其他格式不变。",
   "todo": "其他动态音量、压低和字色与粗体之外的字幕样式仍待做；第三方实导、重链与往返待验。",
   "updated": "2026-12-19",
   "sprints": [
    "sprint-timeline-export",
    "sprint-premiere-narration-track"
   ]
  },
  {
   "id": "P034",
   "group": "E",
   "name": "平台规格配置（抖音／快手／B站／小红书，不硬编码）",
   "change": "retained",
   "batches": [
    "5"
   ],
   "criteria": "",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14: Studio per-publication local export overrides for all four platform presets; verified 13 fields per platform, draft restore, distinct edited versions and immutable ZIP downloads. See docs/exec-plans/studio-feature-connection.md#local-export-specs",
    "docs/exec-plans/sprint-platform-packages.md",
    "tests/test_platform_package.py",
    "tests/test_platform_package_browser.py",
    "2026-11-01: versioned platform-presets-v1 manifest + platform_preset_loader loads bilibili/douyin/kuaishou/xiaohongshu JSON locally; Source remains local_preset (非官方规则); page edits still create RuleVersion-edited overrides; limits stay null/not_configured — not claimed as official verification"
   ],
   "done": "四平台各 13 项本机导出规格可在 Studio 按发布版本分别调整，留空与 0 区分。实测两个独立规格的 B 站包可原样重取",
   "todo": "仅为本机输出配置，不代表当前官方规则；未配置项仍未知，真实投稿资格待核",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-platform-packages"
   ]
  },
  {
   "id": "P035",
   "group": "E",
   "name": "主项目多版本（一稿多平台）",
   "change": "retained",
   "batches": [
    "5"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14: Exact decimal caps with rational FPS; joined variants explicitly encode parent CFR and preserve the final frame. Studio exported a shared publication to 277-frame and 123-frame ZIPs with different copy; timed frames and audio validated. See docs/exec-plans/studio-feature-connection.md#joined-frame-clock",
    "docs/exec-plans/sprint-platform-packages.md",
    "tests/test_platform_package.py",
    "tests/test_platform_package_browser.py",
    "docs/exec-plans/sprint-studio-multi-platform-packages.md",
    "2026-11-22: per-platform title, description and tags are frozen with the package profile and used for local checks, ZIP and download filename. Real Atom Bilibili and Douyin packages verified after closing and reopening Studio.",
    "tests/test_studio_multi_platform.py"
   ],
   "done": "同版可分别出全长和拼接短版，时长上限按精确帧率判断。重开实导 B 站 277 帧与抖音 123 帧；从成片中段出短版已核起末帧和原帧率，原件不变。",
   "todo": "主题排序召回、创意质量和真实平台资格待验",
   "updated": "2026-12-16",
   "sprints": [
    "sprint-platform-theme-ranking",
    "sprint-platform-joined-cut",
    "sprint-platform-copy-draft",
    "sprint-platform-content-cut",
    "sprint-platform-video-copy",
    "sprint-platform-short-pack",
    "sprint-package-batches",
    "sprint-studio-multi-platform-packages",
    "sprint-platform-packages"
   ]
  },
  {
   "id": "P036",
   "group": "E",
   "name": "平台包生成、下载与失败重取",
   "change": "revised",
   "batches": [
    "5"
   ],
   "criteria": "核对实际下载的 ZIP、版本与包内文件，浏览器失败可重取或保存本机。",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14: Reject partial ZIP responses, check measured size through stream completion, verify smaller downloads in-browser; read-only catalog recovery. Independent 52,400 and 33,639,031 byte archive checks: docs/exec-plans/studio-feature-connection.md#zip-recovery",
    "docs/exec-plans/sprint-platform-packages.md",
    "tests/test_platform_package.py",
    "tests/test_platform_package_browser.py"
   ],
   "done": "七件 ZIP 下载、另存及本机导出可重试；异常响应不覆盖旧文件，可只读重取包列表。52,400 与 33,639,031 字节实包重取后哈希一致",
   "todo": "Chromium 已测，未验 Windows Edge 原生对话框。大包流式计数和服务端 SHA，未在前端整包计算哈希",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-platform-packages",
    "sprint-publication-assets"
   ]
  },
  {
   "id": "P037",
   "group": "E",
   "name": "投稿前检查（Preflight）",
   "change": "retained",
   "batches": [
    "5"
   ],
   "criteria": "",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14: V2 preflight checks the actual AAC track list; legacy V1 archives stay readable but the absent check remains unknown, not a pass. Independent mixed-catalog and sandbox refusal evidence: docs/exec-plans/studio-feature-connection.md#package-audio",
    "docs/exec-plans/sprint-platform-packages.md",
    "tests/test_platform_package.py",
    "tests/test_platform_package_browser.py"
   ],
   "done": "包内校验加入音轨。混音成片缺轨、非 AAC 或多轨均不通过，旧版未检项未知。实测问题包可下载但拒绝本机模拟发布",
   "todo": "本机预检不代表平台资格、官方限值、权属或内容质量；早期包需要重新生成才能获得音轨检查",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-platform-packages"
   ]
  },
  {
   "id": "P038",
   "group": "E",
   "name": "平台账号连接、模拟与授权发布",
   "change": "revised",
   "batches": [
    "5"
   ],
   "criteria": "未连接、模拟和真实记录分开。经单独授权用审核通过的包核对真实平台作品 ID，断网后先查状态，重开无重复投稿。未接平台不得显示成功。",
   "first": false,
   "delivery": "partial",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-15: 抖音整文件两阶段离线契约已绑定实测的派生视频、审核、文案和模拟身份摘要；不能查询公开状态，没有账号、发送器或真实回执。docs/exec-plans/studio-feature-connection.md#douyin-offline",
    "2026-12-15: 审核绑定项目、包及归档摘要。旧审核仅作历史，重审与过期页保护已验。docs/exec-plans/studio-feature-connection.md#review-binding",
    "2026-12-15: 本机模拟拒绝重复字段、无效摘要与超限记录，保留原件；刷新失败不再沿用旧的完成状态。未连接实际平台。docs/exec-plans/studio-feature-connection.md#sandbox-integrity",
    "2026-12-15: 沙箱状态和历史只读，显式单步复验套餐、审核和归档，同一预期的重试不重复推进。未接真实账户。docs/exec-plans/studio-feature-connection.md#sandbox-step",
    "2026-12-14: One local simulation per immutable package, read-only recovery on lost acknowledgement, restart and concurrent replay checked; real accounts not connected. See docs/exec-plans/studio-feature-connection.md#sandbox-replay",
    "2026-11-01: publishing adapter boundary with a local sandbox target only: package re-verification, local-check and blocked-eligibility gates, persisted submitted->processing->published simulation with status and history APIs; real platform targets refused pending official API access, account authorization and user approval; real guide package sandbox-published"
   ],
   "done": "本机模拟每包只登记一次。丢响应先只读核对，并发、重开和完成后重放均沿用原记录；重试仍校验审核与可用性；坏记录拒绝重写，刷新不沿用旧成功。审核绑定项目、包及归档摘要。旧审核仅作历史，重审与过期页保护已验。抖音包可做内部离线协议核对，发布页按包内视频实测显示整文件离线核对，不上传、不连接平台，不能查询公开状态。",
   "todo": "未接真实平台；官方接口、账号授权和你的单独同意均不可省略 先联调已定义的抖音授权、上传和回执，其他平台逐一取证。",
   "updated": "2026-12-18",
   "sprints": [
    "sprint-sandbox-publish"
   ]
  },
  {
   "id": "P039",
   "group": "F",
   "name": "正式 Windows 桌面 EXE",
   "change": "retained",
   "batches": [
    "5"
   ],
   "criteria": "干净 Windows 11 无开发环境安装启动，导入实片、剪辑导出、升级失败回滚并重开原作，再卸载。分别记录签名、依赖许可、Release 和 J3 试用结果。",
   "first": true,
   "delivery": "partial",
   "impl": "partial",
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "License/gap visibility after build/install/smoke is present; clean-machine test, code signing, and resolving gaps.json redistribution questions remain.",
   "evidence": [
    "2026-12-19: 离线打包从仓库补入三个锁定 Python 依赖的官方许可正文，原包有正文时优先用原件；CTranslate2 随包原生 DLL 独立待审。未做干净 Windows 或签名。见 docs/exec-plans/studio-feature-connection.md#pinned-python-license-texts",
    "2026-12-15: Windows Server 2025 CI 已验包内固定解释器迁移、宿主编译与有时限的 Studio HTTP 自检，非干净机桌面验收。docs/exec-plans/studio-feature-connection.md#desktop-host-smoke",
    "2026-12-15: 便携预检补齐工具链清单、包内解释器、虚拟环境和 Studio 入口；文本比对迁移风险，不访问旧路径，不代表真实启动。docs/exec-plans/studio-feature-connection.md#portable-evidence",
    "2026-12-15: 便携版独立只读检查构建和安装回执、自检记录、启动器与工具、模型文件大小和 SHA、许可缺口；离线输出中文或 JSON。签名、许可审阅、干净 Windows J3 未验。docs/exec-plans/studio-feature-connection.md#portable-evidence",
    "2026-12-14: Defer the installable marker and upgrade receipt until requested smoke succeeds. Preserve user data, restore prior program and receipt on launch failure. PowerShell 7.6.9 Linux transaction fixtures only, not a Windows/WebView2 release check. docs/exec-plans/studio-feature-connection.md#portable-smoke",
    "2026-11-01: thin Windows desktop host EXE built with the Windows-bundled C# compiler; single instance, random 127.0.0.1 port, kill-on-close Job Object stops the service tree, Edge app-mode window with a dedicated profile; smoke and real window-close tests leave no service processes; WebView2 embedding awaits SDK download approval; installer/clean-machine/signing not done",
    "2026-11-01: embedded WebView2 window using the user-approved pinned SDK 1.0.4314.35 (NuGet SHA512 verified, per-file SHA256 checked each build), dedicated profile, external links to the system browser, Edge app-mode fallback; real run: 6 WebView2 processes, page 200, no leftovers after close",
    "2026-11-01: build-app assembles a self-contained, movable portable app folder (bundled CPython, runtime packages without dev tools, package install instead of editable link, FFmpeg, EXE+WebView2; 660 MB under a 1.5 GB cap); packaged interpreter imports its own code; smoke passes and still passes after moving the folder; no installer, clean-machine test or signing yet",
    "2026-11-01: install-app installs/upgrades/uninstalls the built app per user without registry or shortcuts; upgrades swap only program parts (user data kept) with rollback on failure; uninstall keeps data; real 660 MB install+smoke ~10 s, upgrade and uninstall verified then removed; 5 installer tests including locked-file rollback; no clean-machine test or signing yet",
    "docs/archive/sprints/sprint-t27-license-gaps-visibility.md",
    "scripts/license_visibility.py",
    "tests/test_license_visibility.py",
    "2026-11-01 T27: build-app/install-app (+Smoke) print reminder to read licenses/THIRD-PARTY-NOTICES.md and licenses/gaps.json; no download to fill gaps",
    "2026-11-22: unpacked portable installer works without a source argument and preserves data on upgrade/uninstall. An installed copy with bundled preparation profiles prepared real Comic Stars footage on the development host without a model call or reservation."
   ],
   "done": "便携版开发机已实测安装、启动、导入。要求启动自检时，构建失败不出可安装标记，升级自检失败恢复程序和票据并保留数据。只读检查随包解释器和 Studio 入口，提示旧路径风险。Windows Server 2025 CI 已验包内固定解释器迁移、宿主编译与有时限的 Studio HTTP 自检，非干净机桌面验收。三个固定版本的 Python 发行包缺正文时离线附上官方许可；未替代随包 DLL 的分发审阅。",
   "todo": "独立干净 Windows 上验证导入、剪辑、导出、升级回滚和卸载；签名与其他分发条款仍待确认。",
   "updated": "2026-12-19",
   "sprints": [
    "sprint-desktop-host"
   ]
  },
  {
   "id": "P040",
   "group": "F",
   "name": "Studio 总览、命令面板和跨页续作",
   "change": "revised",
   "batches": [
    "1.1",
    "1.2",
    "1.4",
    "5"
   ],
   "criteria": "按项目、作品、版本打开正确控件。收起面板可恢复，未绑定的指令可取消。手动选段和素材管理不依赖付费分析。从总览与命令面板核对目标控件，操作后重开原版本。缺前提能返回补齐，取消不改当前作品。逐条记录，历史点查不能算本轮完成。Windows 创建并再次保存项目，列表显示本地创建时间，不能以最后编辑时间充当创建时间。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-19 打开已有项目显示本机项目库的创建日期与时间。 见 docs/exec-plans/director-acceptance.md#locked-review",
    "2026-12-15: 方案时间轴按实际刻度位置定位，四档缩放、横向滚动及拖动已验。docs/exec-plans/studio-feature-connection.md#ruler-source",
    "2026-12-15: 进入版本链接先核对目标再显示剪辑或发布页，可主动恢复上次页面，迟到响应不改选择。docs/exec-plans/studio-feature-connection.md#verified-link",
    "2026-12-14: Studio inbox links the six most recent failed, interrupted or cancelled tasks to the verified original version, not the newest one. Confirmed old publication and original plan reload, dirty cancellation and no automatic retries. docs/exec-plans/studio-feature-connection.md#hub-recovery",
    "docs/exec-plans/sprint-creation-workspace.md",
    "tests/test_creation_jobs.py",
    "tests/test_creation_workspace_browser.py",
    "2026-11-22: Studio Assets prepared actual Comic Stars footage in a new local project, then reopened the persisted batch after refresh without replaying the submission. Browser regression verifies explicit same-batch resume and nested project navigation.",
    "2026-11-22: Studio verified a prepared Comic Stars run against live task metadata and copied its original CLI resume command with the app environment bootstrap. Browser handoff remained read-only and the command was not executed.",
    "docs/exec-plans/studio-feature-connection.md"
   ],
   "done": "总览、Ctrl+K、素材移除恢复、时间轴和跨页草稿已有入口。失败任务回原版，刷新保留目标且不重发。46 张卡已点查，16 项遇到前提。进入版本链接先核对目标再显示剪辑或发布页，可主动恢复上次页面，迟到响应不改选择。剪辑刻度原点与轨道对齐；90 秒合成片四档缩放共 12 次定位到预期帧。空格不再抢当前按钮或展开项；无控件焦点仍可预览。 打开已有项目显示本机项目库的创建日期与时间。",
   "todo": "补齐前提后复验，补素材盘点及共用画面入口。两段实拍时间轴已验。 逐条补齐原 16 个缺前提入口的素材、作品或版本。",
   "updated": "2026-12-19",
   "sprints": [
    "sprint-studio-workbench",
    "sprint-creation-workspace",
    "sprint-j1-creation-usability"
   ]
  },
  {
   "id": "P041",
   "group": "F",
   "name": "自然语言修改当前时间线",
   "change": "revised",
   "batches": [
    "1.1",
    "1.3",
    "2",
    "3"
   ],
   "criteria": "本机规则先预览，拒绝不转付费。单轮建议需核对目标和父版本，确认后可撤销、保存与重开。",
   "first": true,
   "delivery": "delivered",
   "impl": "delivered",
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "复杂指令覆盖和真实模型质量待验。多步试剪、锁定局改分别跟踪 P053、P055。",
   "evidence": [
    "2026-12-14: Verified local trim-to vs trim-by, single and combined candidate changes with preview, undo, save and reload. Fixed E1 engineering corpus: 32/33 correct, 40/40 non-fast refused; remaining item has no transitions to remove. Single-turn target/parent checked with fake transport only. docs/exec-plans/studio-feature-connection.md#local-edits",
    "docs/exec-plans/studio-feature-connection.md",
    "2026-11-01: rule-based Chinese timeline commands (speed/delete/move/swap/trim/transitions) previewed via stateless API, applied in the editor and persisted through normal revision validation with ancestor undo; whole-command refusal for unknown/impossible clauses; 20 parser/HTTP tests + browser preview/apply/save test; real 35-clip revision -> 34 clips saved as d7d7a4d5 with narration inherited; no model understanding",
    "docs/archive/sprints/sprint-t26-timeline-command-corpus.md",
    "tests/test_timeline_commands.py",
    "2026-11-01 T26: expanded accept/reject Chinese corpus (rule-v4-corpus); refuses cloud-model / merge / reverse / illegal speed talk; no unapproved cloud models",
    "docs/exec-plans/sprint-ai-overlay-timing.md",
    "tests/test_creation_overlay_reasoning.py",
    "tests/test_overlay_reasoning_e2e_browser.py",
    "tests/test_studio_overlay_reasoning_browser.py",
    "tests/test_studio_hub_browser.py",
    "tests/test_studio_reasoning_browser.py"
   ],
   "done": "本机指令可区分减去和剪到，支持单次或连续换镜后跟其他操作，先预览再确认，可撤销、另存、重开；单轮建议的目标和父版本有核对。",
   "todo": "E1 自编语料 32/33，另 1 句因无转场可删明确拒绝；真实复杂模型质量、开放多步试剪待验。",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-ai-companion-fit",
    "sprint-shot-companion-timing",
    "sprint-ai-multiple-insertions",
    "sprint-ai-combined-speed-order",
    "sprint-ai-combined-actions",
    "sprint-ai-mixed-timeline",
    "sprint-one-line-mixed-replacement",
    "sprint-timeline-commands",
    "sprint-ai-overlay-timing",
    "sprint-ai-clip-replacement",
    "sprint-ai-clip-insertion",
    "sprint-ai-multi-replacement",
    "sprint-mixed-timeline"
   ]
  },
  {
   "id": "P042",
   "group": "F",
   "name": "用户修改记录与数据反馈闭环",
   "change": "retained",
   "batches": [
    "5"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-14: Single recommended preview now considers the verified, usable creator choice before selecting one plan. Same-work comparison shows package copy, not a shared parent title. Distinguish saved publication metadata from a real post. docs/exec-plans/studio-feature-connection.md#feedback-recommendation",
    "2026-11-01: read-only local feedback statistics from saved creation jobs (plans, recommendation offered/adopted, revisions, edit kinds by actual difference including inherited settings, render->publication->package funnel); real demo-phase0 22 plans/18 chains in 0.6s; adoption so far from agent test runs, not human choices; not yet fed back into ranking",
    "2026-11-01: plan jobs capture per-structure finished-video counts from this project's saved records at registration; the planner moves frequently finished generic structures forward (mode template stays first/recommended), marks localRenders on cards and records ordering basis in the plan report; statistics failures fall back to template order",
    "2026-11-01 T9: when local editKinds show 裁剪 ≥3 and ≥50% of edit events, new plans cap each segment to 1.0s output, prepend advisory 「你常裁短，已建议更短片段」, and record thresholds/rule/observed counts under ordering.editHabits (frozen at registration in input/edit-habits.json); no silent duration change without that record; other edit kinds unchanged",
    "2026-11-19: Studio records a browser-local structure preference for a work and content type. New local plans validate the source receipt and prioritize the chosen ready structure before deduplication. Real footage browser verification moves reverse above the mode template and creates a render; explicit recommendation requests and human acceptance remain separate. See sprint-creator-structure-feedback.",
    "2026-11-20: Studio records dated CTR, 3-second retention and completion observations against a verified package and publication. Browser tests on a real Bilibili package used labeled test data and verified zero versus unknown, reopening and cross-package isolation. See sprint-publication-outcome-feedback.",
    "2026-11-20: Studio compares like-platform packages per work and content type. Creator observations can explicitly prioritize their original plan template with frozen metric provenance. Two real footage packages and isolated illustrative metrics passed the browser-to-next-plan flow. Real platform impact still lacks creator data. See sprint-outcome-structure-reference."
   ],
   "done": "对比包内实际标题与手录成效，按作品、平台和内容类型引用已核对的原结构。单案推荐优先可用偏好，手选结构不被覆盖，可清除。",
   "todo": "仅本机记录，真实平台数据、实际效果及成片质量待验。",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-outcome-structure-reference",
    "sprint-publication-outcome-feedback",
    "sprint-creator-structure-feedback",
    "sprint-creation-feedback",
    "sprint-j1-feedback-iteration"
   ]
  },
  {
   "id": "P043",
   "group": "G",
   "name": "玩法展示",
   "change": "retained",
   "batches": [
    "5"
   ],
   "criteria": "",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-17: 同镜反证不进入新发布草稿或本机旁白。实片跨游戏、同作双源原生导出 270 帧及七文件包，缺证不写进文案。输入为既有画面事实，不算自动识别或人评。docs/exec-plans/studio-feature-connection.md#showcase-cross-game",
    "2026-12-15: 否定、预告或未来描述不再由同名标签恢复为玩法证据，保留原始引文。 docs/exec-plans/studio-feature-connection.md#mode-assertions",
    "2026-12-14: Showcase publication drafts use current edit order and only retained topic evidence for source-matched plans. Verified 420→300 frames and title, description and tags in actual ZIP. Cross-game human assessment remains pending. docs/exec-plans/studio-feature-connection.md#showcase-current",
    "2026-11-01: feature showcase mode (richest-description opening hook, ordered showcase, closing) real instance demo-phase0 -> 10-shot MP4 373 frames -> cover/text -> Bilibili package, all configured checks pass (.cache/content-modes-e2e.json); hook chosen by description detail, not visual understanding",
    "2026-11-01 T28: unified honesty copy on plan cards/help — 描述代理评分、非画面理解／未做人评／投放未验证; cross-linked docs/references/creation-guide.md; tests/test_mode_honesty.py + browser copy contracts; docs/archive/sprints/sprint-t28-content-mode-honesty.md",
    "2026-11-20: local showcase reserves matching required topics, prioritizes observed gameplay feedback at the opening and reports source gaps. Real Comic Stars footage produced a 900-frame video and seven-file Bilibili package. See sprint-showcase-topic-coverage.",
    "2026-11-20: retained 1V1, 3V3 and skill topics were used in the local narration of a 60-second real footage showcase and exported with its Bilibili package. See sprint-showcase-narration."
   ],
   "done": "玩法展示据操作和反馈安排开场，保留主题，按剪辑现序讲解。带主题依据的方案删镜重导后，发布稿与压缩包不再引用已删除的主题。",
   "todo": "J1 漫画群星第六次样片获用户认可；多游戏、跨素材的创作质量待人评。",
   "updated": "2026-12-14",
   "sprints": [
    "sprint-showcase-narration",
    "sprint-showcase-topic-coverage",
    "sprint-content-modes",
    "sprint-j1-creation-usability"
   ]
  },
  {
   "id": "P044",
   "group": "G",
   "name": "活动投稿",
   "change": "retained",
   "batches": [
    "5"
   ],
   "criteria": "",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-17: 新活动人工备忘从工作台保存，重开实际竖版成片仍保留画幅。两次本机直出和抖音七件 ZIP 同为 720×1280/180 帧；旧规则仍是提示，真实账号资格另验。docs/exec-plans/studio-feature-connection.md#campaign-reopen-aspect",
    "2026-12-15: 历史条款只提示差异，不再悄悄改选平台。合成素材 B站本机 180 帧 ZIP、重新勾选及清空重开均通过。docs/exec-plans/studio-feature-connection.md#explicit-package-platform",
    "2026-12-15: 活动优先选择肯定主题；新草稿复查旧章节、标题和标签，不替用户改投稿要求。 docs/exec-plans/studio-feature-connection.md#mode-assertions",
    "2026-12-14: Per-platform campaign checks use the actual export geometry, trimmed frame count and platform tag overrides. Separate predicted vs measured results and unavailable inputs. docs/exec-plans/studio-feature-connection.md#campaign-variant-checks",
    "2026-11-01: campaign mode (opening, mandatory-topic clips in topic order, highlights, closing; missing topic stays a gap) real instance with topic 贝多芬 -> MP4 390 frames -> Bilibili package passing configured checks; activity rule parsing (P020) not done",
    "2026-11-01 T28: unified honesty copy on plan cards/help — 描述代理评分、非画面理解／未做人评／投放未验证; cross-linked docs/references/creation-guide.md; tests/test_mode_honesty.py + browser copy contracts; docs/archive/sprints/sprint-t28-content-mode-honesty.md",
    "2026-11-20: sample campaign rules and original Comic Stars footage reached a checked 720x1280 Douyin package with its required hashtag. See sprint-campaign-submission."
   ],
   "done": "有已存活动规则的作品，按各平台导出画幅、实际选段帧数和独立标签预估，出包后显示实测；无效设置不误判。明确选择及手动清空优先于历史平台条款，冲突有提示；备忘仍需人工核对。",
   "todo": "当前活动规则、创意质量、投稿资格和正式投稿待核验。",
   "updated": "2026-12-15",
   "sprints": [
    "sprint-campaign-submission",
    "sprint-content-modes",
    "sprint-activity-rules"
   ]
  },
  {
   "id": "P045",
   "group": "G",
   "name": "攻略",
   "change": "retained",
   "batches": [
    "3",
    "5"
   ],
   "criteria": "",
   "first": true,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "工程流程已验；真实游戏操作的因果、适用条件、知识正确性和攻略节奏仍待独立人评。",
   "evidence": [
    "2026-12-17：已保存攻略裁掉一步的原画面后，重开时检查器与时间轴不再沿用旧步号；其余步骤与旁白、发布章节点一致，原观察可核对。见 docs/exec-plans/studio-feature-connection.md#retained-guide-steps-studio。",
    "2026-12-15: 已完成的攻略/解说证据成片可按真实镜头核对、选择并一笔添加原主题章卡到草稿，支持撤销、重开和再导出，不自动确认步骤因果。见 docs/exec-plans/studio-feature-connection.md#chapter-cards",
    "2026-12-15: 按肯定观察生成步骤，草稿重新核对旧版映射。 docs/exec-plans/studio-feature-connection.md#mode-assertions",
    "2026-12-14: 顺序攻略删镜、调序后现场重编步骤，按成片起帧生成章节；原始证据与手稿保留。docs/exec-plans/studio-feature-connection.md#guide-order",
    "2026-11-01: guide mode (evenly spaced numbered steps, spoken step numbers follow current order) real instance -> MP4 372 frames -> Bilibili package passing configured checks; real guide correctness not human-reviewed",
    "2026-11-01 T28: unified honesty copy on plan cards/help — 描述代理评分、非画面理解／未做人评／投放未验证; cross-linked docs/references/creation-guide.md; tests/test_mode_honesty.py + browser copy contracts; docs/archive/sprints/sprint-t28-content-mode-honesty.md",
    "2026-11-20: requested guide steps reference saved visual observations and follow current edit order in draft narration and chapters. Verified on a real narrated Comic Stars video and Bilibili package. See sprint-guide-evidence."
   ],
   "done": "顺序攻略在预览、检查器、重开和打包同步显示当前步骤，章节跟随转场后的起帧；实导 292/472 帧通过。可从已核成片勾选有完整画面证据的章卡，一次添加至草稿并撤销。新发布稿和本机旁白不写已裁去画面依据或同一观察中互相矛盾的主题，同镜其他证据保留，不改剪辑、旧稿或配音。裁掉某步画面依据时，时间轴和检查器将该条标为原观察，保留步骤顺序在保存重开后与发布章节点一致。",
   "todo": "操作因果、知识正确性和正式攻略质量待人评。",
   "updated": "2026-12-17",
   "sprints": [
    "sprint-guide-evidence",
    "sprint-content-modes"
   ]
  },
  {
   "id": "P046",
   "group": "G",
   "name": "游戏解说",
   "change": "retained",
   "batches": [
    "3",
    "5"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-15: 已完成的攻略/解说证据成片可按真实镜头核对、选择并一笔添加原主题章卡到草稿，支持撤销、重开和再导出，不自动确认步骤因果。见 docs/exec-plans/studio-feature-connection.md#chapter-cards",
    "2026-12-15: 口播取肯定分句，证据仍保留完整原文。 docs/exec-plans/studio-feature-connection.md#mode-assertions",
    "2026-12-14: 解说稿驱动成片与分段修改的本机路径已交付；继 11/20 实拍和 P025、026、054 复核，补齐顺序解说调序、变速和章节回读。docs/exec-plans/studio-feature-connection.md#commentary-order",
    "2026-11-01: commentary mode template (ordered ~3s segments, opening/commentary/ending roles, closing line) real demo-phase0 instance -> 315-frame MP4 -> Bilibili package passing configured checks (.cache/content-modes-e2e-r3.json)",
    "2026-11-01 T28: unified honesty copy on plan cards/help — 描述代理评分、非画面理解／未做人评／投放未验证; cross-linked docs/references/creation-guide.md; tests/test_mode_honesty.py + browser copy contracts; docs/archive/sprints/sprint-t28-content-mode-honesty.md",
    "2026-11-20: commentary topics link to saved visual observations, including two topics in one shot. Current edit supplies local narration and publication chapters. Real Comic Stars footage -> 27s narrated video -> Bilibili package. See sprint-commentary-evidence."
   ],
   "done": "按稿件组织素材，分段修改并重开；顺序解说按当前镜序标开场、解说段与结尾。27 秒实拍记录及 412/532 帧重剪导出已核。可从已核成片勾选有完整画面证据的章卡，一次添加至草稿并撤销。",
   "todo": "创作者观点、逐句声画配合和成片质量待人评；本机路径不代替 Windows 发行测试。",
   "updated": "2026-12-15",
   "sprints": [
    "sprint-commentary-evidence",
    "sprint-content-modes"
   ]
  },
  {
   "id": "P047",
   "group": "G",
   "name": "实况精剪",
   "change": "retained",
   "batches": [
    "5"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "工程流程已验；代表性真人实况的选段、对白内容和节奏仍待独立人评。",
   "evidence": [
    "2026-12-17：真实工作台短预算内缩去单镜的多余首尾，保留完整存在时标的原声对白；可容纳的原跨镜对白仍优先。已实际出片和重开。见 docs/exec-plans/studio-feature-connection.md#live-cut-short-utterance。",
    "2026-12-15: 按同一条转写串联跨镜对白，不与无声邻镜捆绑；4 秒实导保留完整话音。docs/exec-plans/studio-feature-connection.md#dialogue-groups",
    "2026-12-15: 相邻同源移动在肯定分句内才可判重复；否定、不确定、跨句或已切场的反例得到保留。docs/exec-plans/studio-feature-connection.md#live-travel",
    "2026-12-15: 否定并列项和零次数不再把等待片段误判为主题命中。 docs/exec-plans/studio-feature-connection.md#mode-assertions",
    "2026-12-14: 区分明确否定、肯定事实和独立转写，恢复实况镜号及逐镜章节。docs/exec-plans/studio-feature-connection.md#live-denials",
    "2026-11-01: live-cut mode template (ordered ~1.5s segments, best-scored clip near each slot) real instance -> 445-frame MP4 -> Bilibili package passing configured checks",
    "2026-11-01 T28: unified honesty copy on plan cards/help — 描述代理评分、非画面理解／未做人评／投放未验证; cross-linked docs/references/creation-guide.md; tests/test_mode_honesty.py + browser copy contracts; docs/archive/sprints/sprint-t28-content-mode-honesty.md",
    "2026-11-20: live-cut keeps chronological event runs, skips evidenced idle, and prioritizes saved utterances. Verified real Atom footage, original audio and a local Bilibili package. See sprint-live-cut-continuity."
   ],
   "done": "原序保留连续事件和有转写的语音。局部否定不再因标签误判为重点，逐镜编号与转场章节通过混合源实导。重复移动须有相邻两镜肯定依据，不跨句拼接，区分已切场与未切场。按同一条转写串联跨镜对白，不与无声邻镜捆绑；4 秒实导保留完整话音。 长镜内完整转写能装进短片时，缩掉多余首尾而保留原声；先保原本能放下的完整跨镜对白，无时标不猜。独立验过保存重开和实际出片。",
   "todo": "真人多种实况的选段、音画连贯与节奏仍待独立人评。",
   "updated": "2026-12-17",
   "sprints": [
    "sprint-live-cut-continuity",
    "sprint-content-modes"
   ]
  },
  {
   "id": "P048",
   "group": "G",
   "name": "高光",
   "change": "retained",
   "batches": [
    "5"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "不同真实游戏高光的选择、铺垫与节奏待独立人评；本地平台包不是实际投稿。",
   "evidence": [
    "2026-12-17：关键高光帧必须实际落在出片区间。丢见证降为普通候选不写高光标签；已明确框选并保全证据的瞬时或尾帧高光可输出。实际渲染与平台包复验见 docs/exec-plans/studio-feature-connection.md#highlight-witness-in-render。",
    "2026-12-15: 优先完整指定主题与高光，再分普通邻镜；无后景可回收铺垫时长。docs/exec-plans/studio-feature-connection.md#protected-highlights",
    "2026-12-15: 旧高光成片新建发布稿时按原始证据和边界复核标签、标题、章节，不改历史正文。docs/exec-plans/studio-feature-connection.md#mode-assertions",
    "2026-12-15: 预告不算高光，保留随后发生的同名事件。 docs/exec-plans/studio-feature-connection.md#mode-assertions",
    "2026-12-14: 明确否定、零次和失败不作高光依据，保持正例与原始引文；F06 实导复验。docs/exec-plans/studio-feature-connection.md#highlight-denials",
    "2026-11-01: highlight mode template (top-scored clips in recording order, best last as climax) real instance -> 445-frame MP4 -> Bilibili package; scores are description proxies, not visual understanding",
    "2026-11-01 T28: unified honesty copy on plan cards/help — 描述代理评分、非画面理解／未做人评／投放未验证; cross-linked docs/references/creation-guide.md; tests/test_mode_honesty.py + browser copy contracts; docs/archive/sprints/sprint-t28-content-mode-honesty.md",
    "2026-11-20: explicit event evidence selects full highlight spans and same-run context. Current untrimmed anchors drive publication labels. Real Atom Boss attack and subsequent dodge -> MP4 -> Bilibili package. See sprint-highlight-evidence."
   ],
   "done": "基于完整可核对区间提取高光，标签不覆盖否定，保留异句正例。实导核对三组各 360 帧、F06 转场和音量包络。优先完整指定主题与高光，再分普通邻镜；无后景可回收铺垫时长。出片没保住已核帧的镜头不能挂高光标签，显式选段保全后可恢复瞬时和尾帧高光。",
   "todo": "多类真实游戏的高光选择、铺垫和节奏仍待人评。",
   "updated": "2026-12-17",
   "sprints": [
    "sprint-highlight-evidence",
    "sprint-content-modes"
   ]
  },
  {
   "id": "P049",
   "group": "G",
   "name": "广告／买量",
   "change": "retained",
   "batches": [
    "5"
   ],
   "criteria": "",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-17: 工作台明确框选涵盖原观察和图证后，现代时标可生成卖点与演示两版及各自的原生 MP4 和七文件包。缺证据留缺口，不宣称投放已验。docs/exec-plans/studio-feature-connection.md#framed-ad-proof",
    "2026-12-15: 广告批量下载保留服务器中文名，缺少附名时使用 package.zip，文件摘要相同。docs/exec-plans/studio-feature-connection.md#ad-package-name",
    "2026-12-15: 同一来源先否定后实测，可保留肯定卖点；不接受预告与未来时。 docs/exec-plans/studio-feature-connection.md#mode-assertions",
    "2026-12-14: 广告卖点按原句分句核实，重新生成旁白、自动字幕和发布稿时重新检查旧映射。docs/exec-plans/studio-feature-connection.md#ad-denials",
    "2026-11-01: ad/UA mode template (hook, up to three selling points preferring mandatory topics, call to action) real instance -> 270-frame MP4 -> Bilibili package; ad performance unknown",
    "2026-11-01 T28: unified honesty copy on plan cards/help — 描述代理评分、非画面理解／未做人评／投放未验证; cross-linked docs/references/creation-guide.md; tests/test_mode_honesty.py + browser copy contracts; docs/archive/sprints/sprint-t28-content-mode-honesty.md",
    "2026-11-20: evidence-bound ad editions have distinct openings and calls to action, with stale voice feedback after evidence edits. Two Comic Stars vertical renders, local narration, two subtitle styles and Douyin packages verified. See sprint-ad-evidence.",
    "2026-11-20: Studio suggests declared local music by actual ad edit duration. An Atom footage edit was previewed, saved and reopened, rendered and packaged for Douyin with the selected track confirmed in both audio streams. Music character and ad effectiveness are unassessed. See sprint-ad-evidence.",
    "2026-11-21: Studio durably queues ad structures and subtitle styles into separate renders, local publication drafts and platform packages. Four Comic Stars combinations completed after tab close, reopened and downloaded with verified first frames, ending subtitle differences and seven-file ZIPs. See sprint-ad-variant-batches.",
    "2026-11-21: A single Studio batch can select different saved edits per advertising plan. Two Comic Stars packages retained their own narration, a music bed for the 20-second edit and a half-speed opening for the 21-second edit. Stale revision selection blocked submission. See sprint-ad-variant-batches.",
    "2026-11-21: Ad music suggestions rank declared local tracks by measured beat proximity to output cuts and selected pace. An Atom edit previewed and reopened the chosen 150 BPM verification track, then produced a Douyin package with the same measured audio. See sprint-ad-rhythm-matching.",
    "2026-11-21: Studio persists creator mood, energy and drop markers with each local track. Mood and drop preferences moved the 80 BPM verification track to the top for the Atom edit, with a 50 ms drop gap. The chosen audio was verified in the reopened revision's render and seven-file Douyin package. See sprint-ad-rhythm-matching."
   ],
   "done": "卖点版、演示版按完整来源核实卖点，新旧版重出不把明确否定作为卖点。双版包装、节奏配乐及水印通过本地核验。广告批量 ZIP 失去响应文件名时仍有可用名称。",
   "todo": "实际投放资格、效果、曲目权利与成片质量待核验；旧包及历史映射不会改写。",
   "updated": "2026-12-15",
   "sprints": [
    "sprint-ad-rhythm-matching",
    "sprint-ad-variant-batches",
    "sprint-ad-evidence",
    "sprint-content-modes"
   ]
  },
  {
   "id": "P050",
   "group": "H",
   "name": "创作者版（Free／Creator／Pro）",
   "change": "revised",
   "batches": [
    "5"
   ],
   "criteria": "恢复排期并获支付授权后，核对订单与权益，重复通知只生效一次，失败不升级，重开可查。当前只保留本机套餐与用量。",
   "first": false,
   "delivery": "partial",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "暂缓支付与订阅。将来仅按微信、支付宝渠道分别联调。",
   "evidence": [
    "2026-12-15: 只在未选择套餐时默认 founder；已有本机选择损坏则拒绝读写，不覆盖原配置和用量，不接支付。docs/exec-plans/studio-feature-connection.md#plan-selection-integrity",
    "tests/test_entitlement_selection.py",
    "2026-12-15: 本地评估用量坏账拒绝覆盖，异常时清除旧摘要，切换失败保留原套餐。未接支付。docs/exec-plans/studio-feature-connection.md#usage-integrity",
    "2026-11-01: local creator-plan entitlement model (founder default unlimited, Free/Creator/Pro) enforced at real entry points: monthly render quota metered from saved jobs, one platform package per publication on Free, activity-rule parsing, timeline export and sandbox publish gates; plan selection marked local evaluation; no payment, subscription, signed license or watermark",
    "2026-11-01: Free renders burn a top-right semi-transparent 'GamingCreator Free' mark via ASS; decided at registration and stored on the job, recorded in the render receipt and checked on verify; founder/creator/pro unmarked; real FFmpeg pixel test and job-level test; analysis-minute metering and payments still absent",
    "2026-11-20: Studio exposes local evaluation plan switching, render and preparation usage, and current-project completed source minutes. Preparation quota check and reservation share one lock at acceptance. Verified real Studio and isolated plan changes; analysis quota and billing remain pending.",
    "2026-11-21: Free local evaluation enforces 60 source minutes per UTC month at base analysis admission. Real Atom footage was prepared locally, then both a new analysis and a resume were blocked at capacity with zero provider invocations. Studio displays admitted usage separately from project completion and preparation."
   ],
   "done": "本机套餐显示成片、准备和分析用量；Free 的分析额度已用代号 Atom 新分析及续跑验证，单项目完成统计可单独查看。本机选择或账本损坏时停止读写，不默认为无限套餐。",
   "todo": "暂缓支付与订阅。将来仅按微信、支付宝渠道分别联调。",
   "updated": "2026-12-18",
   "sprints": [
    "sprint-creator-plans"
   ]
  },
  {
   "id": "P051",
   "group": "H",
   "name": "企业版",
   "change": "revised",
   "batches": [
    "5"
   ],
   "criteria": "沿用普通创作者流程，无需选角色即可完成创作和导出。跨设备与外部 API 将来分别以同一作品异机重开、授权接口读取对应版本验收，本轮不开发。",
   "first": false,
   "delivery": "partial",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "遵照用户决定，跳过角色分级，席位计费暂缓。保留已有团队工具，跨设备协作和外部 API 单列待定。",
   "evidence": [
    "2026-12-15: 逐行核对本地审计项目和可查发布包，日志与审核记录冲突时 JSON/CSV 都停止导出，保留自报姓名。docs/exec-plans/studio-feature-connection.md#audit-project",
    "tests/test_enterprise_audit.py",
    "2026-12-15: 审核按项目和归档核对身份与版本，旧批准不沿用；不是外部身份认证。docs/exec-plans/studio-feature-connection.md#review-binding",
    "2026-11-01: local team model with owner/editor/reviewer/viewer roles, brand glossary checks on package title/description/tags, package review with separation of duties, mandatory rejection reasons and append-only history, review-gated sandbox publishing; real package submit->approve->publish test; no accounts/login, shared storage, enterprise assets, external API or seat billing; no page entry yet",
    "2026-11-01 T10: per-project teams (sha256 path under enterprise/teams) with read-only fallback to legacy global enterprise-team.json; append-only audit jsonl plus GET /api/enterprise/audit JSON/CSV marked actorSelfReported; creation page expandable review history, audit export links, and honest self-reported operator copy; review/publish use the package project's team",
    "2026-11-20: Studio team settings, live brand checks, review history, simulation and project audit downloads. Verified a real Douyin package in an isolated workspace, including reject/resubmit, approval, cross-project denial and local completion.",
    "2026-11-21: Project owners can save optional title, description and tags as a reusable Studio draft template. Real Comic Stars footage produced a new Douyin package with the selected text. Concurrent stale edits were refused, and the previous package reopened and downloaded byte-identically.",
    "2026-11-21: Project owners can reuse selected PNG and text layers as a visual brand template. A 20-second Comic Stars edit supplied a template for an 8-second Atom ad. Saved edits, exact output-frame timing, template removal and logo pixels were verified in a real render and seven-file Douyin package.",
    "2026-11-21: Project owners curated a receipt-bound local music library of user-declared tracks in Studio. Concurrent additions merged on refresh. An Atom edit previewed and saved a curated track, then rendered and packaged the same audio after the track was removed from the project library."
   ],
   "done": "Studio 支持团队审核、审计、品牌模板和项目配乐库；实测品牌图层及团队配乐进入代号 Atom 成片和抖音包。审核按项目和归档核对身份与版本，旧批准不沿用；不是外部身份认证。审计导出拒绝错项目、错包与同一事件意见冲突。",
   "todo": "遵照用户决定，跳过角色分级，席位计费暂缓。保留已有团队工具，跨设备协作和外部 API 单列待定。",
   "updated": "2026-12-18",
   "sprints": [
    "sprint-enterprise-basics"
   ]
  },
  {
   "id": "P052",
   "group": "A",
   "name": "批量分析、失败处理与重启接续",
   "change": "added",
   "batches": [
    "1.2",
    "1.3"
   ],
   "criteria": "素材页发起批量分析，总览重开原批次。一条失败不阻塞其他已确认项。重启逐条找回成功、拒绝和未发窗口，未知不重发。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "工程流程已验。按真实服务与账号核对账单须另行明确授权；测试使用隔离传输，不代表已向供应商发片或真实扣款。无批次回执的早期版本不能恢复原顺序。",
   "evidence": [
    "2026-12-17：真实工作台与 SQLite 上，混合批次只补已核价的缺窗，一条失败不阻塞后续；进程中断后从记录按原序接续确证未发项，上代已被接走项目和未结任务不重发。见 docs/exec-plans/studio-feature-connection.md#batch-mixed-resume。",
    "2026-12-15: 未付费目标在接单和轮到本条时重新核对同源同配置历史。完整或部分命中、已付、未结或损坏均不发，目标报价摘要相同也不例外。docs/exec-plans/studio-feature-connection.md#batch-reuse-recheck",
    "2026-12-15: 核价先读无远端调用的可用项，明确零命中才进入原批确认；跳去单条不继承勾选。docs/exec-plans/studio-feature-connection.md#batch-reuse-preflight",
    "2026-12-15: 单任务只读摘要绑定项目、来源、配置、窗口、上限与任务快照。批量确认逐项预检，排队期间变更不发送；旧批次只读照常。见 docs/exec-plans/studio-feature-connection.md#batch-confirmed-snapshot",
    "2026-12-15: v1 历史批次按串行顺序、身份和费用约束只读核对，未确认费用不清零；坏记录拒绝展示，不重发。docs/exec-plans/studio-feature-connection.md#analysis-batch-history",
    "tests/test_analysis_batch_validation.py",
    "2026-12-15: 批量确认摘要和勾选框按十进制精确合计，排除无效上限，保留逐条原文。未实际调用。docs/exec-plans/studio-feature-connection.md#analysis-batch-caps",
    "tests/test_analysis_batch_jobs.py",
    "tests/test_analysis_batch_restart.py",
    "tests/test_studio_batch_recovery_browser.py",
    "tests/test_studio_media_preparation_browser.py",
    "src/gamingcreator/infrastructure/analysis_batch_files.py",
    "src/gamingcreator/ui/static/studio/batch-analysis.js",
    "docs/exec-plans/studio-review-v3.1.md"
   ],
   "done": "逐条确认后顺序分析，失败继续下一条。新批次可翻查历史和费用。未知项先核对。可暂不补窗并继续用已核验画面。批次历史核对状态、费用和原任务；损坏记录只读拒绝，不自动重发。确认逐条绑定项目、来源、配置、上限和任务快照；排队后变更也不发送。未调用任务核价前读本机命中，不把缺窗预留当整段报价。接单、分派前再核。有可核对报价的部分命中录像在批内只补缺窗；重开按原序给确证未发项重新核价，未知或已被后续批次接走的项不会从旧批重发。",
   "todo": "供应商账单实证待另行授权；测试不外发、不扣费。",
   "updated": "2026-12-17",
   "sprints": []
  },
  {
   "id": "P053",
   "group": "C",
   "name": "跨录像多步导演试剪",
   "change": "added",
   "batches": [
    "1.3",
    "2",
    "4"
   ],
   "criteria": "从一条复杂需求找候选、复看证据、交叉试剪并给出可核对提案。缺证据或超限即停，用户选用前不写入工程。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "已交付有界本机两轮试剪，保留手动和单轮原路径。看图仅中镜单帧，长时间、任意旧版、开放式跨版本修正和新增证据补采不属该试点。真实跨游戏质量及是否换默认需另行盲评。",
   "evidence": [
    "2026-12-17: 工作台接入可选本机两轮导演，保留旧路径。实际 4B 文字选中末次、单帧蓝绿正反对照；确认后另存重开和 210 帧成片。独立重启并发不重复，真人游戏与默认替换未验。docs/exec-plans/studio-feature-connection.md#saved-local-director",
    "2026-12-16: 已保存的全分析手选 A/B/A 版可按明确镜号与画面词等长换一处中镜，保留开头旁白。见 docs/exec-plans/studio-feature-connection.md#manual-match",
    "2026-12-15: 已分析非手选版支持“保留整段旁白”并等长换一处或两处中镜，重读本机旁白逐句采样时钟，换入换出含原片对白均停止。见 docs/exec-plans/studio-feature-connection.md#whole-voice",
    "2026-12-15: 已分析长版可按镜号一起等长替换两处不相邻的 A/B/A 中镜，核对两组原帧、共享邻镜和取材时钟，见 docs/exec-plans/studio-feature-connection.md#long-pair",
    "2026-12-15: 单镜换词预览绑定三镜原帧和替代帧摘要、观察、候选和时钟；旧记录需重新预览。见 docs/exec-plans/studio-feature-connection.md#single-witnesses",
    "2026-12-15: 五镜双替时第 4 镜首选与第 2 镜重复或重叠，可核对一次备选，连同跳过的候选重核，见 docs/exec-plans/studio-feature-connection.md#pair-avoidance",
    "2026-12-15: 已存全分析非手选 A/B/A/B/A 的第 2、4 镜可按两个不同原词同时等长替换，七帧重核，同一预览和草稿，见 docs/exec-plans/studio-feature-connection.md#paired-swap",
    "2026-12-15: 已保存双源中的原画面词命中 2–6 镜时，按成片时钟和实际观察明确点选，未选不投影；重查整组、原帧字节和候选，见 docs/exec-plans/studio-feature-connection.md#saved-visual-choice",
    "2026-12-15: 双源已保存五镜中按原画面唯一肯定描述定位中镜，预览前和采用前复核原镜及新候选；支持等长或缩时，见 docs/exec-plans/studio-feature-connection.md#saved-visual-target",
    "2026-12-15: 已存全分析非手选 A/B/A 可按成片镜号和画面词换中镜并缩短 1 或 2 秒；已选候选在预览请求前可停、重开后显式复核原帧，不继承确认。docs/exec-plans/studio-feature-connection.md#saved-match-picked",
    "2026-12-15: 按词换镜在同一浏览器同源保留待核对记录。重开只提示，明确复核、重新确认后才应用。不是跨设备或服务端持久运行。docs/exec-plans/studio-feature-connection.md#saved-match-resume",
    "2026-12-15: 无需先建试剪草稿，非手选全分析 A/B/A 可按成片镜号、单个画面词等长换中镜并保留开头旁白。仅本机预览与手动确认，非开放式导演。docs/exec-plans/studio-feature-connection.md#saved-match",
    "2026-12-15 · 已保存多组 A/B/A 可按成片绝对镜号缩短指定中镜，保持开头录音。未指定时仍拒绝猜选。docs/exec-plans/studio-feature-connection.md#numbered-trim",
    "2026-12-15: 已保存唯一 A/B/A 可在原事件内缩短中镜并保留开头旁白，五镜实测缩短 1、2 秒各 420、390 帧，手选三镜无旁白也能确认、另存和重开。见 docs/exec-plans/studio-feature-connection.md#saved-trim",
    "2026-12-15: 已分析手选父版可在唯一 A/B/A 窗口等时换中镜并另存。三镜及五镜正反向换镜，四次实导共 1380 帧。docs/exec-plans/studio-feature-connection.md#manual-crosscut",
    "2026-12-15: 非手选长版唯一 A/B/A 窗口内换中镜。实测五镜父版第 3 镜预览、撤销、保存重开与 450 帧导出。docs/exec-plans/studio-feature-connection.md#crosscut-window",
    "2026-12-14: 新试剪仅在同事件和同镜头区间内自动复核另一已存采样帧；不同事件仍由人选择，明确首末时序不换事件。独立三次 210 帧实导。docs/exec-plans/studio-feature-connection.md#crosscut-witness",
    "2026-12-14: 已保存的非手动三镜版可显式预览并应用等时中镜替换，保留原声轨、旁白、首尾锁和图层时钟。docs/exec-plans/studio-feature-connection.md#crosscut-bridge",
    "2026-12-14: 二轮添加本浏览器按项目及游戏保存候选和失败次数，显式重核后恢复，不自动提交。docs/exec-plans/studio-feature-connection.md#crosscut-resume",
    "2026-12-14: A failed preview frame now pauses with explicit next-candidate review (up to three attempts for that shot), strict ordered requests stop, and consent is required before plan creation. See docs/exec-plans/studio-feature-connection.md#crosscut-recovery",
    "2026-12-12: Studio P053 opens a local A-B-A trial on two analysed recordings. Verified three decoded evidence frames, bounded review, cancellation, missing evidence and confirmation before plan registration. Edge exported a seven-second two-source cut. See docs/exec-plans/studio-feature-connection.md.",
    "2026-12-13: Reviewed real 29/30 coverage gap in Edge and verified a second export with only the middle source interval changed. Earliest/latest applies to known matches only. Edge also verified middle-shot replacement, undo and redo without writes."
   ],
   "done": "双源三镜可中止、重开；坏图限原事件原区间换帧。可套用唯一试剪、保留开头旁白并缩短中镜。已存全分析手选 A/B/A 可按镜号与画面词等长换一处中镜，保留开头旁白。已存全分析非手选 A/B/A 可按成片镜号和画面词换中镜并缩短 1 或 2 秒；已选候选在预览请求前可停、重开后显式复核原帧，不继承确认。单替绑定原三帧和新帧字节，旧记录须重做预览。双源可用原画面词代替镜号，命中 2–6 镜须明确点选，重核完整命中、候选及原帧字节。长版可按镜号与两个词等长替换两处不相邻的 A/B/A 中镜，后者遇重叠可核对一次备选，整组复核与应用。旧五镜断点仍可复核。等长换一镜或两镜也可明确保留整段本机旁白，重核逐句时间。",
   "todo": "本机两轮试点限三镜中镜单帧。多组候选先定位，缺覆盖不能断言最后一次。开放式编排见 P056、P060。",
   "updated": "2026-12-18",
   "sprints": []
  },
  {
   "id": "P054",
   "group": "C",
   "name": "先导稿再按段找画面",
   "change": "added",
   "batches": [
    "3"
   ],
   "criteria": "还没有方案时导入定稿，按实测旁白时长跨录像匹配每段。缺画面时保留待补位置，可回看、换片并生成首版。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "当前限同一浏览器站点、一万字、100 镜。更长稿件需拆分；真实创作质量和配音听感待人评。现有按镜头导稿归 P025。",
   "evidence": [
    "2026-12-15: 整片粗剪可选择只读原片本机分片报告，避让一处已标黑场；只移同源同长的粗排镜，原旁白和时钟不变。docs/exec-plans/studio-feature-connection.md#rough-black-avoid",
    "2026-12-15: 按稿自动取景不把长句中的名词片段或独立标签当成动作证据；无肯定观察时留空。真实审片与定向复现见 docs/exec-plans/studio-feature-connection.md#script-phrase-evidence",
    "2026-12-15: 整片粗剪可选只读已准备录像的识字报告。锁稿中原样命中且只有一个采样时点时可据此取景，在原方案中保存报告及采样帧摘要。不是动作理解；替身和边界测试见 docs/exec-plans/studio-feature-connection.md#script-text-clues",
    "2026-12-15: 工作台申报逐镜方法，服务端按已核本机旁白逐句重算帧数并复核原片区间，查看原始方案可回查；不证明无人参与，见 docs/exec-plans/studio-feature-connection.md#script-origin",
    "2026-12-15: 选整部原片与目标秒数，按已核命中、章节文件名线索与空余时间自动粗剪，支持确认整版后加入本机合成配乐；不代表理解画面，见 docs/exec-plans/studio-feature-connection.md#script-assembly",
    "2026-12-15: 按稿首版可明确追加一镜无旁白原片补至指定整数秒，保留逐句时钟、已有画面和字幕，见 docs/exec-plans/studio-feature-connection.md#script-ending",
    "2026-12-15: 未分析录像可按勾选顺序和原片范围补齐实测旁白空镜，不改已有选择；显式采用前核对时钟、源和草稿，见 docs/exec-plans/studio-feature-connection.md#script-ordered-fill",
    "2026-12-15: 隔离 Linux 试点已验 Piper 整篇合成、句级测时和混音；音色授权未知，只作内部试听。docs/exec-plans/studio-feature-connection.md#internal-piper",
    "2026-12-15 · 同站同作品另一标签修改草稿时，锁定、恢复与保存前复核；已发任务保留，停止下一步且不清新版。docs/exec-plans/studio-feature-connection.md#script-draft-fences",
    "2026-12-15: 同一作品已保存版本的本机旁白可按原稿复用，预览、恢复和建版前复核归属、回执、音色、逐句采样。实际工作台保存 39+36 帧独立首版，不重合成。见 docs/exec-plans/studio-feature-connection.md#reuse-narration",
    "2026-12-15: 按稿找画面区分工作台缺 Windows SAPI、无可用免费音色、素材无分析结果。四段原片重试与重开保留正文，无提交。docs/exec-plans/studio-feature-connection.md#script-preflight",
    "2026-12-14: Reopened 100 shots across a service restart; verified two-work isolation, failed-frame gaps without substitution and a 45-frame two-shot export with two SRT cues. See docs/exec-plans/studio-feature-connection.md#script-recovery",
    "2026-12-13: Studio P054 matched a two-line script to two recordings using one measured local voice. Verified preview, missing shots, re-selection, named work, lost revision response and a 104-frame MP4. See docs/exec-plans/studio-feature-connection.md.",
    "2026-12-13: Unanalysed recordings can fill every measured slot manually. Verified exact start, duration, overlap refusal, no analysis request and a two-source export of 111 frames from prepared-only footage."
   ],
   "done": "按实测录音逐句找片；自动匹配完整短语和肯定画面观察，弱子串和标签不计证据；手选或重找后可跨会话恢复。可复用同作品原录音；跨标签提交前核对草稿，已提交后遇冲突则停止下一步。隔离 Linux 试点已验 Piper 整篇合成、句级测时和混音；音色授权未知，只作内部试听。可按勾选顺序和范围补空镜，跳过已用区间；只对齐时长，不推断画面语义。首版可选一镜无旁白原片补至指定整数秒。整片自动粗剪保留已核画面，按章节线索与时长补空，可加本机试音配乐，也可仅读已存报告避让一处黑场。新首版可回查取景方式申报，服务端核原片区间和逐句录音帧。可选已保存的画面文字整行线索；只读已准备报告，保留采样帧和报告凭据，多源或多时点不采。待补和已匹配句均可查片，能选本机或确认后用 Qwen4-Max 复核。心动小镇四处核对通过，终剪为手动选镜。",
   "todo": "上限 100 镜、定稿一万字；更长稿件需拆分。本机 2B 在原片反例误判，不默认采用；真实语义与配音听感待人评。 全片按语义自动编排见 P056。",
   "updated": "2026-12-18",
   "sprints": []
  },
  {
   "id": "P055",
   "group": "D",
   "name": "锁定内容与局部重排",
   "change": "added",
   "batches": [
    "3"
   ],
   "criteria": "在已有作品锁住文字、镜头、顺序或音轨，只改指定一段。冲突需说明，撤销、另存、重开和成片都保留未改部分。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "限定本机规则、用户指定区间并确认；自主 AI 重排及实拍成片质量未经验证。",
   "evidence": [
    "2026-12-14: Confirmed local range ordering, protection conflicts, undo and reload; all 330 output frames checked and both locked captions unchanged. Deterministic editing only. See docs/exec-plans/studio-feature-connection.md#shot-guard",
    "2026-12-14: Per-shot protection by stable clip ID and ordinal on both Studio and revision endpoints. Verified five conflicts, undo, inheritance, independent unlock and exact 45+60+54 frames. See docs/exec-plans/studio-feature-connection.md#shot-guard",
    "2026-12-13: Studio P055 checks first shot, order, saved narration, caption settings and layers against the open parent. Browser verified conflict, undo, second-shot revision, reload and MP4 tracks in tests/test_studio_version_protection_browser.py.",
    "2026-12-13: Saved protection survives child revisions and restart. Explicit unlock leaves parent unchanged. See tests/test_version_protection.py and studio-feature-connection.md for the two-source 166-frame export."
   ],
   "done": "逐镜保护、锁顺序、旁白、字幕及图层已接通。本机按指定区间倒序或按成片时长稳定排序，确认后可撤销。六镜重开后 330 帧及两条锁定字幕已核对",
   "todo": "保护内容及顺序，不锁绝对时间。P056、P060 应验证锁镜、旁白和已有图层在局改后保持原样。",
   "updated": "2026-12-18",
   "sprints": []
  },
  {
   "id": "P056",
   "group": "C",
   "name": "按稿件或画面选择剪辑方向",
   "change": "added",
   "batches": [
    "2.1"
   ],
   "criteria": "同两段原片分别给攻略稿、反转故事稿和无稿高光需求。攻略保留步骤顺序，故事保留铺垫和揭晓，高光能回指精彩动作及上下文。逐段显示选镜理由、片源区间和时长。删掉关键证据要标待补。确认前不改工程，选用后重开可逐镜核对。同稿同旁白时钟对照仅首选与多候选。优先取有证据且未用的区间，素材不足标出实际复用，缺证据留空。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "同源区间避让已验。暖暖仍大量复用，跨文件相似镜头识别与语义质量待验证。",
   "evidence": [
    "2026-12-19 每镜可给首选和至多三个备选。全篇优先分配可选画面少的句子，按原片指纹及区间避让，显示重复时长。 见 docs/exec-plans/director-acceptance.md#locked-review",
    "2026-12-19 剪辑 → 需求 → 策划 · 剪辑方向。参考稿、锁定稿或无稿生成一个导演提案，核对来源、理由、实测旁白时长和证据缺口后另存。已验五版逐镜重开、锁稿及抽掉证据。 见 docs/exec-plans/director-acceptance.md"
   ],
   "done": "参考稿、锁定稿或无稿生成一个导演提案，核对来源、理由、实测旁白时长和证据缺口后另存。已验五版逐镜重开、锁稿及抽掉证据。 每镜可给首选和至多三个备选。全篇优先分配可选画面少的句子，按原片指纹及区间避让，显示重复时长。",
   "todo": "同源区间避让已验。暖暖仍大量复用，跨文件相似镜头识别与语义质量待验证。",
   "updated": "2026-12-19",
   "sprints": []
  },
  {
   "id": "P057",
   "group": "D",
   "name": "常用视频转场",
   "change": "added",
   "batches": [
    "3.1"
   ],
   "criteria": "每种用两段各 60 帧的真视频，重叠 12 帧应得 108 帧。与同长叠化逐帧比，差异只在第 48 至 59 帧（从零计），交界有实际变化。核对声音、字幕和保存重开的 MP4。移除恢复 120 帧；过短镜头指出可用上限，不偷偷改成直切。有余量时应用转场，拒绝时还原入点，无余量不挤占旁白。核对字幕、音频和总帧数。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "浏览器即时预览是示意，精确效果看渲染成片。",
   "evidence": [
    "2026-12-19 导演可从入镜原片前方取九帧做转场，保持配音和后续切点。 见 docs/exec-plans/director-acceptance.md#locked-review",
    "2026-12-19 剪辑 → 镜头 → 进入方式。十种新转场可调帧、预览、保存与移除。实片逐项核过 108 帧，取消后恢复 120 帧。 见 docs/exec-plans/director-acceptance.md"
   ],
   "done": "十种新转场可调帧、预览、保存与移除。实片逐项核过 108 帧，取消后恢复 120 帧。 导演可从入镜原片前方取九帧做转场，保持配音和后续切点。",
   "todo": "浏览器即时预览是示意，精确效果看渲染成片。",
   "updated": "2026-12-19",
   "sprints": []
  },
  {
   "id": "P058",
   "group": "D",
   "name": "镜头推拉与局部强调",
   "change": "added",
   "batches": [
    "3.2"
   ],
   "criteria": "用实机 HUD 和动作段，逐项对照起、中、末帧。焦点可见，虚化不盖目标，不露黑边。预览与成片位置和时间一致，镜头帧数、原声及相邻镜不变。可撤销，重开可修改。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "只支持固定区域或两端位置。",
   "evidence": [
    "2026-12-19 剪辑 → 镜头 → 单镜画面。缓推、缓拉、平移、放大、区域外虚化按镜内帧和区域保存。实片核对画面、原声与相邻镜。 见 docs/exec-plans/director-acceptance.md"
   ],
   "done": "缓推、缓拉、平移、放大、区域外虚化按镜内帧和区域保存。实片核对画面、原声与相邻镜。",
   "todo": "只支持固定区域或两端位置。",
   "updated": "2026-12-19",
   "sprints": []
  },
  {
   "id": "P059",
   "group": "D",
   "name": "动态说明与画面标注",
   "change": "added",
   "batches": [
    "3.3"
   ],
   "criteria": "用中文攻略在横竖版各导出一段。三种文字动画和三种标注逐项可见，指向指定位置，避开样片字幕及关键数值，首末可见帧与预览相差不超过一帧。重开仍可编辑，删除后无残影，SRT 无动画指令。按入点开始循环 GIF，到出点消失。暂停或拖动后预览需与导出显示同一动画帧。",
   "first": false,
   "delivery": "delivered",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": null,
   "evidence": [
    "2026-12-19 Chromium 工作台与原生 MP4 核对三色不等时 GIF 的入点、循环、出点、暂停、双向拖动及保存重开，二次独立复验检查实际合成画面。见 docs/exec-plans/studio-feature-connection.md#gif-preview-clock",
    "2026-12-19 可登记 PNG 表情和 GIF，按说明选用，导出按区间循环动图。 见 docs/exec-plans/director-acceptance.md#locked-review",
    "2026-12-19 剪辑 → 叠加 → 定时文字 / PNG 叠加。标题和名条可滑入、弹出、逐字显现，可增删箭头、描框和指示线。中文横竖版已验。 见 docs/exec-plans/director-acceptance.md"
   ],
   "done": "中文字卡和标注可编辑、重开与导出。PNG 与循环 GIF 可登记使用，Chromium 工作台暂停和拖动后的实际画面与 MP4 对齐。",
   "todo": "",
   "updated": "2026-12-19",
   "sprints": []
  },
  {
   "id": "P060",
   "group": "C",
   "name": "Agent 按内容编排动效",
   "change": "added",
   "batches": [
    "3.4"
   ],
   "criteria": "同一实片测试步骤说明、章节切换、连续操作和明确禁用。分别核对指示目标、切点、连续动作可读性及零新增效果。无定位证据不得猜位置。拒绝一项、锁定一镜后只应用其余选项，重开和导出与所选一致，全程无需手填时间码。创作者可提供配乐、音效、表情、动图、插入视频及特效素材。按说明选择或留白。用指定素材验入出点、拒绝、重开和成片，不得以其他素材替代。",
   "first": false,
   "delivery": "partial",
   "impl": null,
   "quality": "not_separately_assessed",
   "release": "not_released",
   "remaining": "用指定原稿、原片和外加素材经真实导演做端到端复评，核对是否选择合适位置；现有验证是本机机制，不代替正式验收。",
   "evidence": [
    "2026-12-19 导演新增独立准备视频和匹配画幅的 PNG/GIF 外部特效入口。无模型本机复验选用/拒绝后的镜头、旁白、透明图层、重开与原生导出，未验真实导演选用。见 docs/exec-plans/studio-feature-connection.md#director-supplied-assets",
    "2026-12-19 导演试剪可同时编排配乐、转场、说明卡、PNG 或 GIF 和一次性音效，逐项可拒绝。 见 docs/exec-plans/director-acceptance.md#locked-review",
    "2026-12-19 剪辑 → 叠加 → 助手提案。按稿句、证据、边界和保护项逐镜选动效，逐项预览、接受或拒绝。已验禁用、连续操作、章节切换、计数定位和锁镜重开。 见 docs/exec-plans/director-acceptance.md"
   ],
   "done": "按稿句、证据、边界和保护项逐镜选动效，逐项预览、接受或拒绝。已验禁用、连续操作、章节切换、计数定位和锁镜重开。 导演入口新增独立插入视频和全画幅透明特效，与既有表情、配乐、音效分开；本机核对选用、拒绝、重开和导出。",
   "todo": "待指定原稿、原片和真实导演联调，核对模型取舍与成片。",
   "updated": "2026-12-19",
   "sprints": []
  }
 ],
 "phase0": [
  {
   "id": "F000",
   "name": "Technical reverse review",
   "description": "Review the source plan for feasibility, architecture, model capability, video processing, cost, and one-person maintenance; refine the smallest Phase 0 loop.",
   "passes": true,
   "criteria": "A dated review in docs/exec-plans identifies key risks, evidence, decisions, and any changes to the Phase 0 scope."
  },
  {
   "id": "F001",
   "name": "CLI input and project skeleton",
   "description": "Prepare isolated, pinned CPython 3.13/uv/venv tools and a four-layer Python CLI package with typed domain/provider contracts and local input validation.",
   "passes": true,
   "criteria": "Reproducible package build, pytest/Ruff/mypy and import-direction checks pass using project-local tools/caches, with no Windows Python registration or global links; missing/unreadable video returns the specified input error without output."
  },
  {
   "id": "F002",
   "name": "Local media preprocessing",
   "description": "Use FFmpeg locally to probe media and extract timestamped audio and visual evidence.",
   "passes": true,
   "criteria": "Representative and synthetic VFR/nonzero-PTS clips produce traceable source timecodes; no-audio, malformed input and cancellation are handled cleanly."
  },
  {
   "id": "F003",
   "name": "Replaceable model analysis",
   "description": "Implement local ASR and replaceable vision analysis, produce validated semantic events, and record per-attempt model, usage and cost metadata.",
   "passes": true,
   "criteria": "Provider replacement is verified; ASR distinguishes no_audio/no_speech/failure; schema, usage, budget and retry checks pass with per-attempt model/prompt/cost/time records and unknown costs preserved."
  },
  {
   "id": "F004",
   "name": "Persistent semantic timeline",
   "description": "Store media references, timestamped semantic events, and analysis metadata in SQLite.",
   "passes": true,
   "criteria": "A second process reloads the timeline; migrations/FKs and interrupted-stage/file-integrity recovery pass; unknown request costs survive recovery; full source video bytes are absent from SQLite."
  },
  {
   "id": "F005",
   "name": "Natural-language clip retrieval",
   "description": "Rank timeline segments against a text query and return useful clip ranges with evidence.",
   "passes": true,
   "criteria": "A query returns stable, deduplicated source intervals with evidence from a Completed run; empty results are valid; lexical and semantic retrieval are compared on fixed fixtures."
  },
  {
   "id": "F006",
   "name": "Retrieval benchmark and gate",
   "description": "Evaluate ranked results against human judgments and report quality, runtime, and model cost.",
   "passes": false,
   "criteria": "A frozen independent human-labeled benchmark reports every query, fixed-denominator U10, misses/timecode errors, runtime and cold/hot cost; each main mechanic query reaches U10 >= 0.70; sparse/negative groups are separate and unverified cost gates remain null."
  },
  {
   "id": "F007",
   "name": "Local inspection workspace",
   "description": "User-authorized local project/run inspection, source playback, evidence, filtered timeline and selected-interval manifests; does not replace the F006 human gate or implement video rendering.",
   "passes": true,
   "criteria": "Registered source/evidence HTTP boundaries and Range/HEAD/errors pass; real existing footage supports search, seek/end pause, evidence preview, isolated basket restoration and identity-preserving JSON/CSV export; browser behavior checks cover stale responses and text safety using project-isolated tools."
  },
  {
   "id": "F008",
   "name": "Workspace layout and chronological clip basket",
   "description": "Apply user UI acceptance feedback: professional workstation layout with visible preview/timeline/basket, independent list scrolling and chronological selections without changing retrieval ranks.",
   "passes": true,
   "criteria": "Real browser checks show preview, timeline and basket together at 1440x900 and 1366x768 without page scrolling, keep a deep timeline position through selection, preserve all existing playback/evidence behavior, sort basket/storage/JSON/CSV by source start/end/identity and avoid mobile horizontal overflow."
  },
  {
   "id": "F009",
   "name": "Temporal gameplay analysis correction",
   "description": "Address rejected gameplay retrieval with ordered multi-frame action analysis, conservative action evidence and bounded real-video comparisons; this technical change does not pass F006.",
   "passes": false,
   "criteria": "A separately fingerprinted temporal prompt preserves legacy runs, rejects unordered or single-frame action claims, supports a denser source-clock-preserving profile and resumable windows, and records bounded real-video comparisons including static controls and all attempt costs. Independent action retrieval quality remains F006."
  },
  {
   "id": "F010",
   "name": "Actor-bound visual detail retrieval and clean descriptions",
   "description": "Address user feedback with visible appearance, clothing, held items, environment and action effects bound to their actors; remove internal frame aliases from human-facing descriptions while preserving frozen source facts.",
   "passes": false,
   "criteria": "Versioned V5/V6 detailed analysis and higher-resolution evidence preserve legacy contracts and resumable runs; uncertainty stays outside positive indexing and facts require review. Actor/part-bound observed attributes with shared supporting evidence must satisfy all strict compound constraints; unknown or cross-actor facts cannot be full matches. Original facts/basket validation remain intact; bounded real-video comparisons record every cost/control and independent human judgments confirm useful detail queries. F006 remains separate."
  }
 ],
 "execution": {
  "title": "游戏内容创作与商业化产品规划 V3.1",
  "file": "studio-roadmap-v3.1.md",
  "rows": [
   {
    "id": "1",
    "name": "工作台联通与可靠性",
    "status": "active",
    "note": "先处理能否找到入口、保留操作和从中断处继续。用真实项目走到重开版本和 ZIP。"
   },
   {
    "id": "1.1",
    "name": "总览与一句话操作",
    "status": "active",
    "note": "已修搜索模式、命令预填和跨作品确认。原 46 张卡已点查，16 项需补齐前提后再验。新增 P053–P055 已从命令面板定位。P040 打开已有项目显示本机创建时间，改稿保存后核对日期不变。"
   },
   {
    "id": "1.2",
    "name": "素材和分析恢复",
    "status": "active",
    "note": "已验准备时移除与恢复、同源版本隔离、批次重开、三种中断、保留 29/30、模拟补窗及实拍时间轴。 已验同一批次仅补已核定的缺窗，重启后按原序接续确证未发项，旧批不能重发已接走的录像。Edge 已验导入、手动标记、检索入篮、慢放保存、刷新重开及下载 ZIP。中断费用另用隔离批次复验。真实补窗未验。"
   },
   {
    "id": "1.3",
    "name": "离线安全与回归",
    "status": "partial",
    "note": "离线已验撤权、并发和未知费用。单轮剪辑助手可停止等待、保留草稿与取回结果。已验同方案并发保存、差异查看、冲突草稿刷新恢复与另存重试。离线多步演练可逐步查看进度、模拟费用与阻塞，取消后保留草稿，重开可查历史。已单独复验进程中断后核对费用。"
   },
   {
    "id": "1.4",
    "name": "本机找片与长素材",
    "status": "active",
    "note": "素材箱可盘点并回看共用画面，检查器可从选段核对已存静态观察。策划报价可分录像查看入选数和遗漏示例，回到素材继续找。已接入观察包导入、同一分析版本跨集合检索和原片定位。单帧本机报价、独立授权发送与恢复已离线联通。三段实拍已测耗时和排名一致性，长素材规模与人评待验，真实单帧另需新授权。"
   },
   {
    "id": "2",
    "name": "受限导演试剪",
    "status": "active",
    "note": "选两段已分析录像，按关键词查找并回看三镜，确认后建方案。已验 7 秒实拍导出。可回看未核验窗口，按已存证据定位首次或末次候选。第二镜支持手动替换与撤销。已接已有手选（须全部分析完成）及非手选版本的唯一 A/B/A 窗口，核验锁定与等时换中镜。可在原事件内缩短中镜并保留开头旁白；多组 A/B/A 须按成片镜号指定。全分析非手选版可直接按画面词等长换中镜，无需先建素材试剪草稿，同源重开可复核待选提案。开放式多步自动修正未验。"
   },
   {
    "id": "2.1",
    "name": "按稿件或画面选择剪辑方向",
    "status": "done",
    "note": "P056。有稿按段意与实测旁白排镜，无稿按可回看的事件组织结构。遵守指定类型和锁定内容。复用现有模式、检索和简案，只提一案，按需对照。验收时，同素材换稿或只给画面，结构和取景随依据变化，缺证据留空。按整篇分配首选与备选，核对同一原片上重复取用的秒数。"
   },
   {
    "id": "3",
    "name": "稿件与素材双向创作",
    "status": "active",
    "note": "P026、028–030 已用原稿验证三分钟限时、长片渲染、长字幕分页及配乐。单独核对音效定点播放与重开。已验当前版本首镜、顺序、旁白、已有字幕设置与图层保护。可只改第二镜、另存和重开。选方案前可锁稿、按本机录音分镜、换片、生成带旁白首版。已验两源实拍。手动补片可用未分析录像。保护已跨版本继承，可另存解除。已验 100 镜长稿恢复；可锁定指定镜头，另选直接切换区间手动预览并确认规则重排。待补及已匹配句可查候选，支持本机或确认后用 Qwen4-Max 看图，仍需手动选用。自主导演见 2.1 和 3.4，成片质量待人评。"
   },
   {
    "id": "3.1",
    "name": "常用视频转场",
    "status": "done",
    "note": "P057。沿用直切和线性叠化，新增淡黑、淡白、左右擦除、左右推移、圆形展开、颗粒溶解、横向模糊、推近共十种。可改持续帧数、预览和移除。验收时，逐项核对交界、帧数和音画同步。有旁白的导演方案可用入镜前九帧，拒绝后保留稿句起止。"
   },
   {
    "id": "3.2",
    "name": "镜头推拉与局部强调",
    "status": "done",
    "note": "P058。在一镜内选起止、焦点或区域，提供缓推、缓拉、平移、局部放大、区域外虚化。仅固定区域或两端位置，不做目标追踪。验收时，逐镜核对焦点、画幅及相邻镜不变。"
   },
   {
    "id": "3.3",
    "name": "动态说明与画面标注",
    "status": "done",
    "note": "P059。支持三种文字入场、箭头、描框和指示线，可改文案、位置及起止。中文横竖版和重开已核对；循环 GIF 在支持逐帧解码的浏览器中暂停、拖动后与导出对齐。见[工作台对照](studio-feature-connection.md#gif-preview-clock)。"
   },
   {
    "id": "3.4",
    "name": "Agent 按内容编排动效",
    "status": "partial",
    "note": "P060。读取稿句、镜头边界、已核验画面与保护项，从 P057–059 已接通效果中选用或留白。逐处列明依据、时间、位置和参数，可预览、逐项接受或拒绝。验收时，对照无动效版，锁镜和拒绝项不得改变。可传入表情、动图、音效并另选配乐。已接独立已准备视频及匹配画幅的 PNG/GIF 外部特效，暂限等长整镜和单处选用。原件、撤销、重开、帧边界已验本机机制；[真实导演取舍和原稿复评仍待验](studio-feature-connection.md#director-supplied-assets)。"
   },
   {
    "id": "4",
    "name": "检索质量与速度",
    "status": "active",
    "note": "工作板 B 组优先。已验时间和语音定位、多帧核对、静态观察回看、检索计时与漏检记录，拒绝过期提交与失效评分。待独立标注、质量计分、真实模型引文与长素材规模验证。"
   },
   {
    "id": "5",
    "name": "分发与商业验证",
    "status": "partial",
    "note": "七种模式已有工程路径，分别验收代表性样片。P033 核对第三方重链，P038 核对授权回执，P039 验干净机，P050 微信与支付宝暂缓，P051 跳过角色分级。"
   }
  ],
  "experiments": [
   {
    "id": "R00",
    "name": "冻结基线",
    "status": "done",
    "note": "已复算 223 份历史回执和开发清单。独立人评另验。"
   },
   {
    "id": "R01",
    "name": "普通按稿诊断",
    "status": "done",
    "note": "99 次均止于短语匹配。诊断开关结果一致，4 项浏览器测试通过。"
   },
   {
    "id": "V01",
    "name": "图片分组",
    "status": "partial",
    "note": "180 帧已核对，54 处分歧。两种组长各有独有数字线索，独立事件标注待补。"
   },
   {
    "id": "R02",
    "name": "语义拆分与候选召回",
    "status": "done",
    "note": "七路离线对照完成。12 题混合前十覆盖 10 个旧位置，E5 首位覆盖 8 个。正确率待人评，正式选镜未改。"
   },
   {
    "id": "R03",
    "name": "描述遗漏",
    "status": "done",
    "note": "原两路各覆盖 10/12 旧位置。三稿局部否定试验改变 7/172 组候选，暖暖 5 句在检索阶段为空。三稿整句查找 64/86 句有候选，空段按意思再查后 81/86，新增仅手选。长稿可跳段、续查、手动取用后排候选。按稿累计值默认选对 73→90/240，错选 17→0，缺证据误配 20→0。已增加按完整读数重找，实验批量模式仍关闭。"
   },
   {
    "id": "V02",
    "name": "短事件采样",
    "status": "partial",
    "note": "更正四片旧统计，8 个新增命中均为黑场。另 17 片非黑场短镜头固定 8/10，原补漏 7/10，定向加 2 帧 10/10。21 段特效同预算 6→9，另 21 段固定 11、运动 14、色差 12，默认不变。拾取从两端向内选帧，严格命中常规 71→84/135、修订 11→28/30。优先补读图标可见时间长的窗后常规 104/135，修订持平。"
   },
   {
    "id": "V03",
    "name": "小字与对象",
    "status": "partial",
    "note": "原 180 帧读对 14/26 个位置。暖暖另测七种输入，直接裁字配对 61→70/135，修订片 4→13/30。整帧定位累计伤害，固定读对 6/54 个值，局部加密 30/54，等量替换无增益。本机放大裁图在 OCR 难例读对累计值 55/56，双字段同时读对 52/53。自动定位补查累计值 132/134，两个冲突留空。60 张箭头与名称图按缺项只送本机 17 张，完整读数 42/42，6 张单边图只读对 1 张。拾取整行补读后，直接裁字严格命中 65→71/135，修订仍 11/30。"
   },
   {
    "id": "V04",
    "name": "定向复查",
    "status": "partial",
    "note": "本机 94 批，逐行隔离后结构可用 557/560，同图先抄后比 69/72，直接判断 56/72。V7 新图要先确认。另核对 404 份本机请求体、358 条历史事件映射，无外发。"
   },
   {
    "id": "S01",
    "name": "选镜与审片",
    "status": "partial",
    "note": "历史 47 题中 10 题适用动作细查。三路排序均混淆射靶和消弹。另查 7 句数量，100 次对照中数字相同 13 次，量词也相同 2 次，对象也相同 0 次。另测四位累计值，统一千分位后首选 1→21/21。自动裁区按稿选对 52/54 个值，其中 43 个只对应一帧。小镇原句第 6 项回查到递盘起点，仅末镜自动。另写 36 句测递食物意图，4B、8B 分别误收 2、3 句。“获得”同批倒序后 29/67 条改变，逐条去编号后 48/67 条改变，保留人工复核。"
   },
   {
    "id": "S02",
    "name": "自动返工",
    "status": "partial",
    "note": "旧四镜末镜仍回跳。暖暖修订 2 句后逐帧可读到名称与计数，固定半秒采样 15 个起点只有 2 个读齐。重复总时长未降。另测五次拾取的一秒剪点，4 次改善、1 次持平。62 句口播跑过七种方法、四种候选条件，五次拾取导出五版对照。"
   },
   {
    "id": "T01",
    "name": "词音与动作",
    "status": "partial",
    "note": "已导出 10 条，复核原配音、原帧与三档数字读取。收竿保护版晚 235 毫秒，按帧分段晚 2 毫秒且无跨镜，三镜校准版园艺晚 12、烹饪早 4、递盘早 6 毫秒。动作正反均对 1/8。另测数字慢放 78/78 帧，跟随慢放最多重复 15 帧。移窗回放遮住原数字栏，消除同屏读数冲突，待盲看。拾取另测四版配音，原速报总数 4/5、报变化 3/5 达到连续读数时长。"
   },
   {
    "id": "T02",
    "name": "全片分配",
    "status": "partial",
    "note": "收回 6 处剪点后整片重复 233.15→224.15 秒。81 句即使自由拆片仍至少重放 187.04 秒。以上按文件计算。Atom 两文件有 1642 帧近似，按画面对齐后该稿重放 103.77→102.48 秒，可双画面复看。七文件已对照，前三重排逐镜筛选后仅 3/172 组改变。无意重放待核。"
   },
   {
    "id": "T03",
    "name": "节奏与声音",
    "status": "partial",
    "note": "暖暖保留 3/5 组放大。另两稿字幕换位 14→4 次，新增 204 帧识别框重叠 52→3 帧，高位救回片尾宣传字，却盖住换装菜单。累计伤害小窗 75→83/134 帧，另丢 4 个值。拾取计数连读 0.6 秒，半速 3 次、原速两秒 3 次，各漏两处。"
   },
   {
    "id": "L01–02",
    "name": "多素材双版",
    "status": "partial",
    "note": "L01 已测 21 段共 54.8 分钟，恢复 6/6，片尾 4 个事件可回原片。正式长片和混合素材缺，L02 待做。"
   },
   {
    "id": "Q01",
    "name": "独立验收",
    "status": "todo",
    "note": "首盲 60 题，另取 200 正例与 50 负例，J2 单验。"
   }
  ]
 },
 "roadmap": [
  {
   "id": "R1",
   "name": "创作主链",
   "goal": "需求+素材→可选方案→真实可解码MP4",
   "status": "partial",
   "done": "结构化需求、三种离线模板方案、素材缺口与EDL已通；EDL真实渲染MP4、工作台持久任务与/studio创作页可用",
   "todo": "J1第六次人评确认漫画群星样片可发；更广的自然语言需求覆盖与其他游戏的创作质量仍待验证",
   "features": [
    "P019",
    "P021",
    "P022",
    "P024",
    "P027",
    "P028",
    "P043",
    "P044",
    "P045"
   ],
   "slices": [
    {
     "id": "R1-1",
     "name": "首切片：素材→方案→剪辑决策",
     "status": "done",
     "sprint": "sprint-creation-planner"
    },
    {
     "id": "R1-2",
     "name": "第二切片：EDL真实渲染MP4",
     "status": "done",
     "sprint": "sprint-creation-render"
    },
    {
     "id": "R1-3",
     "name": "工作台创作与持久任务历史",
     "status": "done",
     "sprint": "sprint-creation-workspace"
    },
    {
     "id": "R1-4",
     "name": "三种内容模式离线模板",
     "status": "done",
     "sprint": "sprint-content-modes"
    },
    {
     "id": "R1-5",
     "name": "J1可用：创作页重做",
     "status": "partial",
     "sprint": "sprint-j1-creation-usability"
    },
    {
     "id": "R1-j1-trial-reopen",
     "name": "按链接打开指定剪辑版本和平台包",
     "status": "done",
     "sprint": "sprint-j1-trial-reopen"
    },
    {
     "id": "R1-studio-work-names",
     "name": "作品命名并在素材和发布区找回产物",
     "status": "done",
     "sprint": "sprint-studio-work-names"
    },
    {
     "id": "R1-6",
     "name": "创作工作台 /studio",
     "status": "partial",
     "sprint": "sprint-studio-workbench"
    },
    {
     "id": "R1-7",
     "name": "J1第四次反馈迭代",
     "status": "partial",
     "sprint": "sprint-j1-feedback-iteration"
    },
    {
     "id": "P043-topic-coverage",
     "name": "玩法展示按素材保留必讲主题",
     "status": "done",
     "sprint": "sprint-showcase-topic-coverage"
    }
   ]
  },
  {
   "id": "R2",
   "name": "完整制作",
   "goal": "改镜头/字幕/配乐/比例→重渲染→发布包",
   "status": "partial",
   "done": "镜头裁剪换序替换、变速、交叉淡化、逐镜字幕编辑与预览、本地配乐混音、本机旁白、定时图层、封面文案、四平台七文件包与时间线导出均有真实产物",
   "todo": "创意、文案、配乐适配和响度待人评，另需核验商用曲目和声音权利以及 NLE 真机导入",
   "features": [
    "P008",
    "P025",
    "P026",
    "P029",
    "P030",
    "P031",
    "P032",
    "P033",
    "P034",
    "P035",
    "P036",
    "P037"
   ],
   "slices": [
    {
     "id": "R2-A",
     "name": "镜头编辑、版本与重渲染",
     "status": "done",
     "sprint": "sprint-creation-editing"
    },
    {
     "id": "R2-package-batches",
     "name": "多平台持久队列、停止后续与重启恢复",
     "status": "done",
     "sprint": "sprint-package-batches"
    },
    {
     "id": "R2-platform-short-pack",
     "name": "同一发布版本按平台选时长并打包",
     "status": "done",
     "sprint": "sprint-platform-short-pack"
    },
    {
     "id": "R2-platform-video-copy",
     "name": "平台版烧录开场和结尾文案，生成后可试听",
     "status": "done",
     "sprint": "sprint-platform-video-copy"
    },
    {
     "id": "R2-B",
     "name": "手写字幕、版本继承与烧录",
     "status": "done",
     "sprint": "sprint-creation-caption-editing"
    },
    {
     "id": "R2-C",
     "name": "本地音乐登记与真实混音",
     "status": "done",
     "sprint": "sprint-creation-audio-mix"
    },
    {
     "id": "R2-D",
     "name": "真实封面与可编辑文案",
     "status": "done",
     "sprint": "sprint-publication-assets"
    },
    {
     "id": "P031-cover-title",
     "name": "独立封面标题与横竖版重排",
     "status": "done",
     "sprint": "sprint-publication-assets"
    },
    {
     "id": "R2-E",
     "name": "四平台变体与七文件包",
     "status": "done",
     "sprint": "sprint-platform-packages"
    },
    {
     "id": "R2-F",
     "name": "逐镜头变速与字幕/原声同步",
     "status": "done",
     "sprint": "sprint-clip-speed"
    },
    {
     "id": "R2-G",
     "name": "交叉淡化转场",
     "status": "done",
     "sprint": "sprint-clip-transitions"
    },
    {
     "id": "R2-H",
     "name": "从已选录像替换镜头",
     "status": "done",
     "sprint": "sprint-clip-replacements"
    },
    {
     "id": "R2-I",
     "name": "本地单段旁白",
     "status": "done",
     "sprint": "sprint-local-narration"
    },
    {
     "id": "R2-multitrack-grok",
     "name": "多轨编辑与集中交互修复（Grok工单）",
     "status": "partial",
     "sprint": "grok-studio-execution-20261115"
    },
    {
     "id": "R2-clip-drafts",
     "name": "跨刷新手动恢复最近镜头快照",
     "status": "done",
     "sprint": "sprint-clip-draft-recovery"
    },
    {
     "id": "R2-full-edit-draft",
     "name": "字幕与声音草稿跨刷新恢复",
     "status": "done",
     "sprint": "sprint-full-edit-draft"
    },
    {
     "id": "R2-draft-replacements-overlays",
     "name": "替换镜头与文字/PNG图层跨刷新恢复",
     "status": "done",
     "sprint": "sprint-draft-replacements-overlays"
    },
    {
     "id": "R2-live-creation-loop",
     "name": "真实录像一句需求至试听、成片和发布包",
     "status": "done",
     "sprint": "sprint-live-creation-loop"
    },
    {
     "id": "R2-字幕",
     "name": "源语音映射成片字幕",
     "status": "done",
     "sprint": "sprint-creation-subtitles"
    },
    {
     "id": "P029-narration-captions",
     "name": "本机旁白句级字幕随音轨移动",
     "status": "done",
     "sprint": "sprint-narration-captions"
    },
    {
     "id": "P025",
     "name": "解说模板草稿",
     "status": "done",
     "sprint": "sprint-narration-script"
    },
    {
     "id": "P025-showcase-narration",
     "name": "玩法展示按保留主题起草本机旁白",
     "status": "done",
     "sprint": "sprint-showcase-narration"
    },
    {
     "id": "P028",
     "name": "定时文字与PNG图层",
     "status": "done",
     "sprint": "sprint-timed-overlays"
    },
    {
     "id": "P033",
     "name": "专业时间线导出",
     "status": "done",
     "sprint": "sprint-timeline-export"
    },
    {
     "id": "P033-b",
     "name": "Studio时间线入口+Premiere旁白轨",
     "status": "done",
     "sprint": "sprint-premiere-narration-track"
    },
    {
     "id": "P033-c",
     "name": "Premiere 独立配乐轨",
     "status": "done",
     "sprint": "sprint-premiere-narration-track"
    },
    {
     "id": "P033-d",
     "name": "OTIO 与 FCPXML 独立旁白和配乐",
     "status": "done",
     "sprint": "sprint-premiere-narration-track"
    },
    {
     "id": "P033-e",
     "name": "专业时间线字幕定位与独立 SRT",
     "status": "done",
     "sprint": "sprint-premiere-narration-track"
    },
    {
     "id": "P033-f",
     "name": "透明文字和 PNG 图层交接包",
     "status": "done",
     "sprint": "sprint-premiere-narration-track"
    },
    {
     "id": "P033-g",
     "name": "成片参考混音与分轨时间线交接",
     "status": "done",
     "sprint": "sprint-premiere-narration-track"
    },
    {
     "id": "P029-a",
     "name": "Studio逐镜字幕编辑",
     "status": "done",
     "sprint": "sprint-studio-caption-editor"
    },
    {
     "id": "P029-b",
     "name": "Studio草稿字幕即时预览",
     "status": "done",
     "sprint": "sprint-studio-caption-preview"
    },
    {
     "id": "P029-typography",
     "name": "烧入字幕自定义字体和颜色",
     "status": "done",
     "sprint": "sprint-creation-subtitles"
    },
    {
     "id": "P035",
     "name": "Studio同版本多平台包",
     "status": "done",
     "sprint": "sprint-studio-multi-platform-packages"
    },
    {
     "id": "P035-platform-copy",
     "name": "同一成片的各平台独立发布文案",
     "status": "done",
     "sprint": "sprint-studio-multi-platform-packages"
    },
    {
     "id": "P035-content",
     "name": "按成片内容选平台短版",
     "status": "done",
     "sprint": "sprint-platform-content-cut"
    },
    {
     "id": "P035-copy-draft",
     "name": "本机起草并试听平台画面文案",
     "status": "done",
     "sprint": "sprint-platform-copy-draft"
    },
    {
     "id": "P035-joined-cut",
     "name": "多关键词拼接平台短版",
     "status": "done",
     "sprint": "sprint-platform-joined-cut"
    },
    {
     "id": "P035-theme-ranking",
     "name": "发布页按主题推荐成片镜头",
     "status": "done",
     "sprint": "sprint-platform-theme-ranking"
    }
   ]
  },
  {
   "id": "R3",
   "name": "智能与七模式",
   "goal": "自然语言改片、规则/知识引用、七种视频模式",
   "status": "active",
   "done": "规则版一句话改镜头；活动规则离线提取并填需求；知识出处进入策划与旁白，支持版本对比和公开网页摘录；七模式均有真实出片和包",
   "todo": "开放语义理解、画面清晰度及情绪叙事评分、脚本渲染网页与实际引用质量待验证",
   "features": [
    "P018",
    "P020",
    "P023",
    "P041",
    "P042",
    "P046",
    "P047",
    "P048",
    "P049"
   ],
   "slices": [
    {
     "id": "R3-theme-planning",
     "name": "AI 按主题选片与编排说明",
     "status": "done",
     "sprint": "sprint-ai-theme-planning"
    },
    {
     "id": "R3-planning-observation-refs",
     "name": "AI选片按候选内素材编号引用来源",
     "status": "done",
     "sprint": "sprint-planning-observation-refs"
    },
    {
     "id": "R3-ai-plan-duration",
     "name": "AI方案采用、本地补足时长及真实出片",
     "status": "done",
     "sprint": "sprint-ai-plan-duration"
    },
    {
     "id": "R3-work-budget",
     "name": "作品身份与需求/策划预算归属",
     "status": "done",
     "sprint": "sprint-work-budget-identity"
    },
    {
     "id": "R3-ai-narration",
     "name": "AI旁白预览与免费本机合成",
     "status": "done",
     "sprint": "sprint-ai-narration"
    },
    {
     "id": "R3-attached-ai-narration",
     "name": "已有音轨AI重起草、免费重合成与导出",
     "status": "done",
     "sprint": "sprint-attached-ai-narration"
    },
    {
     "id": "R3-ai-clip-replacement",
     "name": "一句话AI换镜头并保存、导出及发布包",
     "status": "done",
     "sprint": "sprint-ai-clip-replacement"
    },
    {
     "id": "R3-ai-clip-insertion",
     "name": "一句话AI插入镜头、恢复草稿与导出发布包",
     "status": "done",
     "sprint": "sprint-ai-clip-insertion"
    },
    {
     "id": "R3-ai-multi-replacement",
     "name": "一句话多镜头替换、整组草稿及发布包",
     "status": "done",
     "sprint": "sprint-ai-multi-replacement"
    },
    {
     "id": "R3-mixed-timeline",
     "name": "同一草稿混合插入、换源与删裁并出片",
     "status": "done",
     "sprint": "sprint-mixed-timeline"
    },
    {
     "id": "R3-grok-heavy-development",
     "name": "代理、屏幕文字检索、方案对照与逐词字幕（Grok100项）",
     "status": "partial",
     "sprint": "grok-heavy-development-20261115"
    },
    {
     "id": "R3-grok-repair-integration",
     "name": "Grok交付异常/完整性修复与集成",
     "status": "done",
     "sprint": "sprint-grok-repair-integration"
    },
    {
     "id": "P020",
     "name": "活动规则解析（离线）",
     "status": "done",
     "sprint": "sprint-activity-rules"
    },
    {
     "id": "P044-campaign-submission",
     "name": "活动要求从剪辑方案进入发布核对",
     "status": "done",
     "sprint": "sprint-campaign-submission"
    },
    {
     "id": "P045-guide-evidence",
     "name": "攻略步骤引用与剪辑后编号",
     "status": "done",
     "sprint": "sprint-guide-evidence"
    },
    {
     "id": "P046-commentary-evidence",
     "name": "游戏解说画面引用与发布章节",
     "status": "done",
     "sprint": "sprint-commentary-evidence"
    },
    {
     "id": "P047-live-continuity",
     "name": "实况精剪保留连续事件与原声",
     "status": "done",
     "sprint": "sprint-live-cut-continuity"
    },
    {
     "id": "P048-highlight-evidence",
     "name": "高光事件引用与前后画面",
     "status": "done",
     "sprint": "sprint-highlight-evidence"
    },
    {
     "id": "P049-ad-evidence",
     "name": "广告双版本、卖点和行动号召",
     "status": "done",
     "sprint": "sprint-ad-evidence"
    },
    {
     "id": "P049-ad-variant-batches",
     "name": "广告画面与字幕组合批量导出",
     "status": "done",
     "sprint": "sprint-ad-variant-batches"
    },
    {
     "id": "P049-ad-rhythm-matching",
     "name": "广告配乐节拍、情绪与高潮匹配",
     "status": "done",
     "sprint": "sprint-ad-rhythm-matching"
    },
    {
     "id": "P018",
     "name": "游戏知识层（本机）",
     "status": "done",
     "sprint": "sprint-game-knowledge"
    },
    {
     "id": "P018-cmp",
     "name": "补丁说明版本对比（当前）",
     "status": "done",
     "sprint": "sprint-knowledge-version-compare"
    },
    {
     "id": "P018-web",
     "name": "公开网页摘录与出处",
     "status": "done",
     "sprint": "sprint-game-knowledge"
    },
    {
     "id": "P041",
     "name": "一句话改镜头（规则版）",
     "status": "done",
     "sprint": "sprint-timeline-commands"
    },
    {
     "id": "P041-mixed-local",
     "name": "一句话换镜并执行后续指令",
     "status": "done",
     "sprint": "sprint-one-line-mixed-replacement"
    },
    {
     "id": "P041-mixed-ai",
     "name": "AI 一次提案换镜并删裁另一镜",
     "status": "done",
     "sprint": "sprint-ai-mixed-timeline"
    },
    {
     "id": "P041-combined-actions",
     "name": "AI 组合插入、换镜和删裁",
     "status": "done",
     "sprint": "sprint-ai-combined-actions"
    },
    {
     "id": "P041-speed-order",
     "name": "AI 组合变速和换序",
     "status": "done",
     "sprint": "sprint-ai-combined-speed-order"
    },
    {
     "id": "P041-multi-insertion",
     "name": "一次 AI 提案插入多段镜头",
     "status": "done",
     "sprint": "sprint-ai-multiple-insertions"
    },
    {
     "id": "P041-b",
     "name": "AI编辑独立图层时间",
     "status": "done",
     "sprint": "sprint-ai-overlay-timing"
    },
    {
     "id": "P041-companion-timing",
     "name": "本地指令可选旁白和图层随原镜移动",
     "status": "done",
     "sprint": "sprint-shot-companion-timing"
    },
    {
     "id": "P041-ai-companion-fit",
     "name": "AI 缩短成片时迁移旁白和图层",
     "status": "done",
     "sprint": "sprint-ai-companion-fit"
    },
    {
     "id": "P042",
     "name": "用户修改反馈闭环",
     "status": "done",
     "sprint": "sprint-creation-feedback"
    },
    {
     "id": "P042-structure-choice",
     "name": "显式方案结构偏好用于下次推荐",
     "status": "done",
     "sprint": "sprint-creator-structure-feedback"
    },
    {
     "id": "P042-publication-outcomes",
     "name": "工作台按平台包归档发布成效",
     "status": "done",
     "sprint": "sprint-publication-outcome-feedback"
    },
    {
     "id": "P042-outcome-recommendation",
     "name": "同平台成效对比回到方案推荐",
     "status": "done",
     "sprint": "sprint-outcome-structure-reference"
    },
    {
     "id": "P023/P024",
     "name": "素材评分与缺口",
     "status": "done",
     "sprint": "sprint-material-scoring"
    },
    {
     "id": "P023-visual",
     "name": "按已存取帧亮度对比选片",
     "status": "done",
     "sprint": "sprint-material-scoring"
    },
    {
     "id": "R3-收口",
     "name": "Studio知识与本机旁白修订",
     "status": "done",
     "sprint": "sprint-studio-narration-revision"
    },
    {
     "id": "Grok-1",
     "name": "Grok工单一：Studio旁白工具与知识面板（T01–T32）",
     "status": "done",
     "sprint": ""
    },
    {
     "id": "Grok-2",
     "name": "Grok工单二：核心接入、旁白可编辑（R01–R48）",
     "status": "done",
     "sprint": ""
    },
    {
     "id": "P030-beats",
     "name": "配乐节拍估计与剪辑点对齐",
     "status": "done",
     "sprint": ""
    },
    {
     "id": "P030-mode-music",
     "name": "七模式按节奏推荐本机配乐",
     "status": "done",
     "sprint": "sprint-mode-music-recommendations"
    }
   ]
  },
  {
   "id": "R4",
   "name": "桌面产品",
   "goal": "安装Windows EXE在桌面完成全流程",
   "status": "partial",
   "done": "EXE薄宿主、便携包可独立安装，内置本地准备配置；开发机验证真实录像导入和卸载保留数据；已有360p编辑代理",
   "todo": "干净机器安装实测、签名、许可证缺口确认、J3人评未做",
   "features": [
    "P011",
    "P039",
    "P040"
   ],
   "slices": [
    {
     "id": "P039",
     "name": "桌面EXE薄宿主",
     "status": "done",
     "sprint": "sprint-desktop-host"
    },
    {
     "id": "P011",
     "name": "编辑代理文件",
     "status": "done",
     "sprint": "sprint-editing-proxy"
    },
    {
     "id": "R4-rt",
     "name": "启动器拒绝旧运行时",
     "status": "done",
     "sprint": "sprint-workspace-runtime-identity"
    },
    {
     "id": "P040-studio-preparation",
     "name": "Studio 页内创建和打开项目、多选视频并恢复导入",
     "status": "done",
     "sprint": "sprint-studio-workbench"
    },
    {
     "id": "P040-analysis-handoff",
     "name": "从当前素材单条或批量启动分析、查看进度费用并回到录像",
     "status": "done",
     "sprint": "sprint-studio-workbench"
    },
    {
     "id": "P040-manual-selection",
     "name": "直接从新导入的本机录像手动选段、剪辑出片并保存平台包",
     "status": "done",
     "sprint": "sprint-studio-workbench"
    }
   ]
  },
  {
   "id": "R5",
   "name": "发布与商业化",
   "goal": "真实平台发布、创作者套餐、企业协作",
   "status": "partial",
   "done": "本机沙箱发布与状态查询；Free/Creator/Pro本地授权与额度生效；企业本机角色/审核门禁",
   "todo": "真实平台发布、支付订阅、账号登录与企业API均未接入，需单独授权",
   "features": [
    "P038",
    "P050",
    "P051"
   ],
   "slices": [
    {
     "id": "P038",
     "name": "自动发布（本机沙箱）",
     "status": "done",
     "sprint": "sprint-sandbox-publish"
    },
    {
     "id": "P050",
     "name": "创作者套餐（本地授权）",
     "status": "done",
     "sprint": "sprint-creator-plans"
    },
    {
     "id": "P050-studio-usage",
     "name": "Studio 套餐与用量及受理月额度",
     "status": "done",
     "sprint": "sprint-creator-plans"
    },
    {
     "id": "P050-analysis-quota",
     "name": "本机分析分钟计量与准入",
     "status": "done",
     "sprint": "sprint-creator-plans"
    },
    {
     "id": "P051",
     "name": "企业版基础（本机团队）",
     "status": "done",
     "sprint": "sprint-enterprise-basics"
    },
    {
     "id": "P051-studio-review",
     "name": "Studio 团队、审核和本机模拟发布",
     "status": "done",
     "sprint": "sprint-enterprise-basics"
    },
    {
     "id": "P051-brand-copy-template",
     "name": "项目品牌文案模板",
     "status": "done",
     "sprint": "sprint-enterprise-basics"
    },
    {
     "id": "P051-brand-visual-template",
     "name": "项目品牌视觉模板",
     "status": "done",
     "sprint": "sprint-enterprise-basics"
    },
    {
     "id": "P051-brand-music-library",
     "name": "项目配乐库",
     "status": "done",
     "sprint": "sprint-enterprise-basics"
    }
   ]
  },
  {
   "id": "Q",
   "name": "持续质量与上线",
   "goal": "证明找得准、剪得对、可商业交付",
   "status": "partial",
   "done": "Phase0基础10项已交付；验收工具8/8就绪；OCR/镜头切分本地可用；缓存事故止血与限额；TD026付费输出留痕已实现",
   "todo": "历史质量批次。现行质量验收与 J2 人评见开发总览，发行检查仍待执行。",
   "features": [
    "P001",
    "P002",
    "P003",
    "P004",
    "P005",
    "P006",
    "P007",
    "P009",
    "P010",
    "P012",
    "P013",
    "P014",
    "P015",
    "P016",
    "P017"
   ],
   "slices": [
    {
     "id": "Q-ocr",
     "name": "Studio 画面文字识别、定位与导出",
     "status": "done",
     "sprint": "sprint-ocr-frames"
    },
    {
     "id": "Q-shot",
     "name": "Studio 镜头切分与黑屏定位",
     "status": "done",
     "sprint": "sprint-shot-boundaries"
    },
    {
     "id": "Q-cache",
     "name": "58GiB缓存事故回收",
     "status": "done",
     "sprint": "sprint-cache-reclamation"
    },
    {
     "id": "Q-sync",
     "name": "Phase0版本推送与文档同步",
     "status": "done",
     "sprint": "sprint-phase0-publication-sync"
    },
    {
     "id": "TD026",
     "name": "付费返回结果本机留痕",
     "status": "done",
     "sprint": "sprint-paid-output-evidence"
    },
    {
     "id": "Q-U10",
     "name": "检索各主查询前十可用≥70%（J2/F006）",
     "status": "todo",
     "sprint": ""
    },
    {
     "id": "Q-review",
     "name": "事实/结构/字幕/配音真人评审",
     "status": "todo",
     "sprint": ""
    },
    {
     "id": "Q-time",
     "name": "创作主动时间节省>60%",
     "status": "todo",
     "sprint": ""
    },
    {
     "id": "Q-commercial",
     "name": "安装/凭据/权利/费用/恢复证据",
     "status": "todo",
     "sprint": ""
    }
   ]
  }
 ],
 "stages": [
  {
   "id": "S1",
   "name": "Phase 0 技术验证",
   "output": "录像→语义时间线→自然语言找片段",
   "status": "partial",
   "note": "工程完成；检索质量验收0/8步，F006/F009/F010仍false",
   "entry": "—"
  },
  {
   "id": "S2",
   "name": "Creative Planner",
   "output": "一句话需求→3套视频方案",
   "status": "partial",
   "note": "结构化输入/模板/EDL及知识规则引用可用；自然语言理解与人评未过",
   "entry": "实现立即开展；质量/发布另验"
  },
  {
   "id": "S3",
   "name": "Edit Decision + FFmpeg",
   "output": "自动输出MP4",
   "status": "partial",
   "note": "真实渲染含变速、转场、字幕、图层和旁白；J1 第六次试用确认漫画群星样片可发",
   "entry": "EDL合同可执行；审片独立"
  },
  {
   "id": "S4",
   "name": "正式 Windows EXE",
   "output": "桌面工作区（预览/Agent/时间线）",
   "status": "partial",
   "note": "EXE薄宿主与安装脚本已有；干净机器、签名、许可缺口与J3人评未做",
   "entry": "阶段 3"
  },
  {
   "id": "S5",
   "name": "活动规则/多平台/发布包",
   "output": "多平台版本+投稿前检查+发布包",
   "status": "partial",
   "note": "规则离线提取、四平台七文件包、本地Preflight已交；官方规则与商用资格待补",
   "entry": "按ADR-003并行实现；正式发布另验"
  },
  {
   "id": "S6",
   "name": "真实账号发布",
   "output": "创始人账号实测",
   "status": "todo",
   "note": "仅本机沙箱发布；真实平台发布需单独授权",
   "entry": "阶段 5"
  }
 ],
 "qualitySteps": [
  {
   "id": "Q1",
   "name": "素材录制分组/开发·测试划分",
   "toolReady": true,
   "executed": false,
   "owner": "用户",
   "note": "待你决定分组及是否补原始录像；不阻断开发"
  },
  {
   "id": "Q2",
   "name": "事前查询与原片参考（每主查询≥10事件）",
   "toolReady": true,
   "executed": false,
   "owner": "用户",
   "note": "依赖第1步；登记工具含计数与重叠提醒"
  },
  {
   "id": "Q3",
   "name": "冻结评测计划",
   "toolReady": true,
   "executed": false,
   "owner": "Agent",
   "note": "默认自动盘点，待前两步完成"
  },
  {
   "id": "Q4",
   "name": "分析素材（付费）",
   "toolReady": true,
   "executed": false,
   "owner": "用户批准费用提案→Agent",
   "note": "需你批准具体费用提案后执行"
  },
  {
   "id": "Q5",
   "name": "关联已完成分析版本",
   "toolReady": true,
   "executed": false,
   "owner": "用户选版本/Agent",
   "note": "依赖第4步"
  },
  {
   "id": "Q6",
   "name": "生成固定排名",
   "toolReady": true,
   "executed": false,
   "owner": "Agent",
   "note": "依赖第5步"
  },
  {
   "id": "Q7",
   "name": "前十名人工评分",
   "toolReady": true,
   "executed": false,
   "owner": "用户",
   "note": "排名生成后触发；J2人评仍未做"
  },
  {
   "id": "Q8",
   "name": "门槛报告（逐主查询≥7/10）",
   "toolReady": true,
   "executed": false,
   "owner": "Agent",
   "note": "F006仍false，验收0/8"
  }
 ],
 "journeyFixes": {
  "J1": [
   {
    "id": "J1-1",
    "name": "素材去重、搜索范围、短事件取景区间",
    "status": "done",
    "note": "11-05 合同1–3落地并浏览器验证；未经真人复测"
   },
   {
    "id": "J1-2",
    "name": "四个方案价值不足 / 动态策划",
    "status": "done",
    "note": "第2次授权调用成功：3套动态方案（20/20/19镜头）已采用进Studio；创作价值待你评价"
   },
   {
    "id": "J1-3",
    "name": "创作助手开放式对话",
    "status": "partial",
    "note": "规则版改镜头可用；开放式对话未做"
   },
   {
    "id": "J1-4",
    "name": "切镜卡顿 / BGM 重复",
    "status": "partial",
    "note": "缓冲暂停音轨已修；双槽预加载与转场一致性在工作分支（TD025）"
   },
   {
    "id": "J1-5",
    "name": "云端音色配置",
    "status": "done",
    "note": "默认免费本机声音，云端需显式选择并过费用门"
   },
   {
    "id": "J1-6",
    "name": "保存版本按钮灰色",
    "status": "done",
    "note": "禁用原因可见，修改可保存并重开"
   },
   {
    "id": "J1-7",
    "name": "平台包本机交付和浏览器下载",
    "status": "partial",
    "note": "本机导出显示路径并按标题、平台、类型命名；2026-11-29 Edge 保存到项目导出目录成功，Chromium 下载 ZIP 并校验 7 项；Edge 浏览器下载被取消"
   },
   {
    "id": "J1-8",
    "name": "J1 第六次试用",
    "status": "done",
    "note": "第六次用户确认 60 秒样片可发布并通过 J1；浏览器下载故障另列，后续换游戏实测",
    "ref": "docs/exec-plans/sprint-j1-trial-reopen.md"
   }
  ]
 },
 "releaseGates": [
  {
   "id": "RG1",
   "name": "第三方许可证缺口（6项）",
   "status": "todo",
   "source": "human-inputs T2 / licenses/gaps.json"
  },
  {
   "id": "RG2",
   "name": "TD003 固定 FFmpeg 来源与 GPL 义务",
   "status": "todo",
   "source": "tech-debt TD003"
  },
  {
   "id": "RG3",
   "name": "verify.ps1 -Release 门禁",
   "status": "todo",
   "source": "STATUS 第4条：本批未跑"
  },
  {
   "id": "RG4",
   "name": "干净机器安装/启动/卸载实测",
   "status": "todo",
   "source": "P039 / R4"
  },
  {
   "id": "RG5",
   "name": "代码签名",
   "status": "todo",
   "source": "P039"
  },
  {
   "id": "RG6",
   "name": "J3 你亲自试安装",
   "status": "todo",
   "source": "journeys.json J3"
  },
  {
   "id": "RG7",
   "name": "商用上线材料：发布账号/平台、授权音乐与品牌、支付与套餐",
   "status": "todo",
   "source": "user-actions.md；到 R5 执行前申请"
  }
 ],
 "gate": {
  "date": "2026-11-17",
  "scope": "主树4139a26完整verify，用户明确取消后转真实素材交付",
  "result": "interrupted",
  "counts": "约九成时中断，无终态统计；曾出现失败标记",
  "branch": "codex/knowledge-version-compare-20261108",
  "merged": false,
  "note": "verify-20261117-002506保留；静态622文件/mypy233源通过，行为检查非通过。不主动重跑全量。真实UI已完成29秒MP4与B站包下载；历史Grok完整5486过101跳43失败1error不改绿，J1人评不提升。"
 },
 "fees": [
  "2026-12-29 用户已确认的 99 和 1,110 张次均已执行。DeepSeek 费用不再单独询问，保留账本、应用预算和新图片发送确认。",
  "2026-11-08：用户要求尽量避免 PR/AE。成片和日常验证走 FFmpeg 与浏览器。专业格式为可选交接，剪辑软件实导待验。",
  "2026-11-09：用户先后授权2次动态策划调用，均已耗用：①估算¥0.0094516（7abf86df…，failed:validate_proposal，原输出留存）②估算¥0.0174276（成功并采用）。不得重发；之后的调用按2026-11-11月度预算规则。",
  "2026-11-05：用户要求语音暂用免费本机声音；不自动切换云端。",
  "2026-11-11：创作环节AI文字调用每月¥30、单条视频¥1内自动调用，超出再逐次确认（application/ai_budget.py）。",
  "每月预授权 ¥50，只用于你指定的素材；超出每次单独询问；硬发送门禁保留；未知费用不写成 0。",
  "P038、P046–P051 已于 2026-11-03 由你确认解冻（J1 第三次试看“初版过得去”）。真实平台发布、支付和上述授权范围外的付费调用各自需要明确许可。"
 ],
 "now": [
  "[工作板](docs/progress/index.html#study-map)已同步 V03、S01、T02 对照，T01、S02、T03 共 18 条初版试片，另有 1 条换曲校准版和 4 条边缘小字对照。L01 已核 21 段定位、恢复和 4 个片尾事件，正式规模待素材。三稿回归已给逐句诊断，81 句有画面，5 句缺镜，另 1 句旧审片否决。暖暖 5 句在检索阶段已为空。动作筛查仅提示复看。暖暖固定裁区配对 4 次，全画面追踪另找到 1 次。修订诊断片保住两句的物品名和数量，仍缺 5 句画面。840 帧定位耗时 16.24 → 6.47 秒，六种抽帧方案暂不换默认。V03 七种输入中，修订片直接裁字配对 4→13/30，叠帧未再提升。暖暖宣传片 127/131 窗可核，三种文字排序均混淆射靶与消弹、站姿与回血。三稿 7 句具体数量缺少对象依据。T02 收回 6 处剪点并重导两稿，整片重复合降 3.9%。81 句可用片源决定总重复至少 187.04 秒。T03 暖暖自动保护后可保留 3/5 组放大。另两稿逐句避让字幕与文字框重叠 25→1/102 帧，同等遮挡时调位可将换位从 14 降到 4 次。小镇字幕上移会挡换装菜单。更正 V02，四片新增覆盖全是黑场，另 17 片旧补漏丢 1 个非黑场短镜头。另测 21 段特效，窗内色差 6→9，丢 3 段旧命中，后段固定 11、运动 14、色差 12。V03 整帧搜索累计伤害，固定 6/54 个值，局部加密 30/54。同预算替换无增益，分批 OCR 未提速。T03 小窗 83/134 帧，普通版 75/134。T01 小镇动作正倒都对仅 1/8，首尾独立换标签稳定 5/8。园艺、烹饪、交接餐盘已出三镜。另做原句自动检索尾镜，原混合第 6 经双方与食物筛选到首位，回到切镜点命中递盘。另写 36 句，4B 识别 10/12、误收 2/24，8B 识别 11/12、误收 3/24。三稿同文件重合至少一秒 105 对。Atom 两原片相差 306 帧，调整后另有 34 对跨文件重合，换镜未缩短最长重放。逐项检查后，从前五重排前三只改动 172 组中的 3 组，仍有得分混为拾物的问题。相同批次倒序后 29/67 条改变，43 条原片记录可逐条定位。五次拾取各剪一秒，逐帧回读后 4 次调整、1 次保留，较少的一项最少可读帧数 2→6。62 句口播换序、删片后复查，第二组逐条模型误配 12/16 条反例。五次拾取半速后 3 次计数连续识别达到 0.6 秒。同画面四版配音已核时钟。整行补读后旧窗直接裁字严格命中 65→71/135，修订仍 11/30。等次数从两端向内选帧，严格命中分别为 84/135、28/30。按可见帧数排补读先后，额外 45、15 次后为 104/135、28/30。收竿按帧分段晚 2 毫秒，多尺寸读全 26/27，无跨镜。数字八版已出，移窗回放覆盖原数字栏，流畅与遮挡待评，本机放大裁图在难例读对连击 53/53、累计值 55/56，自动定位加边缘补查、双尺寸一致和逐行隔离，累计值读对 132/134，冲突 2 帧，未验跨片。V04 本机先读后比 69/72，直接判断 56/72。按稿整数边界受控 73→240/240，接真实裁区 52/54，其中 43 个数只有一帧参考，未改默认，详见[台账](docs/exec-plans/shot-experiment-log.md)。\n\n[首选片段实测](docs/archive/shot-study-2026-12-29.md)已跑完三轮同图、分组和审片。20 题里有 14 题三次都找回旧位置。47 对审片里 19 对改过判断。下一步两人独立看原片，首选和成片的 95% 目标均待验。\n\n[七条录像的本机对照](docs/archive/observations-local-2026-12-28.md)已完成。工作台新分析按镜头收录单帧和多帧，兼容旧任务。30 秒整片 9 组入库，14 条单帧都可查回。实验排序和本机改选均保留在实验目录，正式选镜沿用原方案。后续模型测试只用 DeepSeek，暂停千问及百炼。本轮图片已发完。\n\nTest 04 的 4 条录像已完成 1 条。另 3 条的画面记录有误，已保存 89 段，119 段未发送，3 段需另行补分析。三组在独立试验里已通过格式检查，未回填原项目，也未接续余下 119 段。工作台现在标出出错段，核对通过后跳过该段并继续。单条、批量和接续页可切换分析模型。关闭弹窗后，已启动的导入和分析继续运行。\n\n《心动小镇》90 秒手工版剪辑、动效获认可，稿件和前三秒未过。暂不评自动写稿。[三份原稿选镜](docs/exec-plans/director-acceptance.md#continuous)共 86 句，15 句有直接依据，21 句用氛围画面，50 句用替代画面。三条片均已导出，逐句匹配程度待人评。锁稿四镜短片的鸭子出场时序仍待复查。\n\n工作台「素材」已接入批量分析、按模型估费和跨项目复制。游戏知识支持直接导入文档、查中文维基百科和按稿检索。已核对真实录像的费用与复用记录，知识库对选镜准确度的影响还没测出。\n\n按 [V3.1](docs/exec-plans/studio-roadmap-v3.1.md) 推进。工程 53/60，部分 7，[原稿复测](docs/exec-plans/director-acceptance.md#locked-review)；正式质量 0/60，真人、实机与实模另验。见[联通清单](docs/exec-plans/studio-feature-connection.md)。",
  "B：P014 [E4](scripts/spikes/README.md#e4-retrieval) 未打包样本中位 534→349 ms，排序不变；真实工作台另验。P015 支持十槽、漏检和恢复，独立人评 0/8。P016–018 可回查旧观察和引文版本，实模引用待验。",
  "C：P019 需求理解、P053 跨录像试剪、P054 按稿检索与复核、P055 锁定已接通。三份原稿限时、全篇选镜、字幕分页、配乐和动效实测完成。P059 [动图预览](docs/exec-plans/studio-feature-connection.md#gif-preview-clock)已与导出对齐。P060 [独立插入视频与外部特效](docs/exec-plans/studio-feature-connection.md#director-supplied-assets)已接通，实际导演按原稿取舍和成片待验。小镇和 Atom 仍有较多重复画面。",
  "D：P028 尾音、进度和转场回收，P029 [跨录像词级字幕](docs/exec-plans/studio-feature-connection.md#multi-source-word-caption)、混排、SRT 重叠和超长旁白，P030 试音，P032 名条和章卡已定向验证。P033 三种时间线字幕按 SRT 对齐首个可见帧，匹配成片的[字幕字色与粗体](docs/exec-plans/studio-feature-connection.md#matched-itt-style)已写入交接包 FCPXML；实机剪辑软件导入、重链及真实多语字幕准确率待验。",
  "E：P035 短版预览、P037 旧包重建、P038 抖音离线核对已测，未实发。F：P039 已补 3 份许可，待验干净 Win11；P040–042 已核快捷键、口语裁切及反馈。G：P043–049 的展示、活动画幅、攻略重排、对白、单帧高光和广告两版，工程证据见[联通清单](docs/exec-plans/studio-feature-connection.md#showcase-cross-game)，未验真实投放。",
  "A/H：P008 [缺窗核价、未知不重发](docs/exec-plans/studio-feature-connection.md#window-reuse-delivery)、P052 [接续确证未发的缺窗](docs/exec-plans/studio-feature-connection.md#batch-mixed-resume)已定向验证，未发模型请求。P009 英文识字、P026 英文语音已核。P050 保留坏账、P051 冲突保留输入。真实补窗及《蓝色星原：旅谣》未获新增发送许可；优先[同稿核对关键句](docs/exec-plans/studio-roadmap-v3.1.md#native-review-correction)。"
 ],
 "sprints": [
  {
   "file": "grok-heavy-development-20261115",
   "title": "给 Grok 的下一轮重开发清单：100项",
   "ids": [
    "P009",
    "P011",
    "P022",
    "P029",
    "P032",
    "P040",
    "R2",
    "R3"
   ],
   "date": "2026-11-15",
   "bytes": 20690
  },
  {
   "file": "grok-studio-execution-20261115",
   "title": "给 Grok 的开发与集中修复清单",
   "ids": [
    "P029",
    "P030",
    "P032",
    "P040",
    "R2"
   ],
   "date": "2026-11-15",
   "bytes": 12104
  },
  {
   "file": "sprint-activity-rules",
   "title": "P020：活动规则解析（离线）",
   "ids": [
    "P020"
   ],
   "date": "2026-11-01",
   "bytes": 6874
  },
  {
   "file": "sprint-ad-evidence",
   "title": "广告双版本、卖点和行动号召",
   "ids": [
    "P049"
   ],
   "date": "2026-11-21",
   "bytes": 3567
  },
  {
   "file": "sprint-ad-rhythm-matching",
   "title": "广告配乐节拍匹配",
   "ids": [
    "P030",
    "P049",
    "R3"
   ],
   "date": "2026-11-21",
   "bytes": 3736
  },
  {
   "file": "sprint-ad-variant-batches",
   "title": "广告方案批量导出",
   "ids": [
    "P049",
    "R3"
   ],
   "date": "2026-11-21",
   "bytes": 4363
  },
  {
   "file": "sprint-ai-clip-insertion",
   "title": "AI单镜头插入合同",
   "ids": [
    "P032",
    "P041",
    "R3"
   ],
   "date": "2026-11-18",
   "bytes": 3374
  },
  {
   "file": "sprint-ai-clip-replacement",
   "title": "AI替换既有镜头",
   "ids": [
    "P032",
    "P041",
    "R3"
   ],
   "date": "2026-11-17",
   "bytes": 2639
  },
  {
   "file": "sprint-ai-combined-actions",
   "title": "AI 一次提案组合插入、换镜和删裁",
   "ids": [
    "P041",
    "R3"
   ],
   "date": "2026-11-19",
   "bytes": 1734
  },
  {
   "file": "sprint-ai-combined-speed-order",
   "title": "AI 组合变速和换序",
   "ids": [
    "P041",
    "R3"
   ],
   "date": "2026-11-19",
   "bytes": 1411
  },
  {
   "file": "sprint-ai-companion-fit",
   "title": "AI 缩短成片时的随镜时长校验",
   "ids": [
    "P041",
    "R3"
   ],
   "date": "2026-11-19",
   "bytes": 1382
  },
  {
   "file": "sprint-ai-mixed-timeline",
   "title": "AI 一次提案换镜并删裁另一镜",
   "ids": [
    "P041",
    "R3"
   ],
   "date": "2026-11-19",
   "bytes": 1594
  },
  {
   "file": "sprint-ai-multi-replacement",
   "title": "AI 一次多镜头替换（2026-11-17）",
   "ids": [
    "P032",
    "P041",
    "R3"
   ],
   "date": "2026-11-18",
   "bytes": 3996
  },
  {
   "file": "sprint-ai-multiple-insertions",
   "title": "一次 AI 提案插入多段镜头",
   "ids": [
    "P041",
    "R3"
   ],
   "date": "2026-11-19",
   "bytes": 1722
  },
  {
   "file": "sprint-ai-narration",
   "title": "AI 按已保存镜头写旁白",
   "ids": [
    "P025",
    "R3"
   ],
   "date": "2026-11-15",
   "bytes": 5337
  },
  {
   "file": "sprint-ai-overlay-timing",
   "title": "AI 编辑独立图层时间（工作树实现中）",
   "ids": [
    "J1",
    "R3"
   ],
   "date": "2026-11-07",
   "bytes": 3296
  },
  {
   "file": "sprint-ai-plan-duration",
   "title": "AI 方案本地补足目标时长",
   "ids": [
    "P021",
    "P040",
    "R3"
   ],
   "date": "2026-11-23",
   "bytes": 3844
  },
  {
   "file": "sprint-ai-theme-planning",
   "title": "AI 主题选片与编排说明",
   "ids": [
    "P019",
    "P021",
    "R3"
   ],
   "date": "2026-11-13",
   "bytes": 2878
  },
  {
   "file": "sprint-attached-ai-narration",
   "title": "已挂接旁白 AI 重起草",
   "ids": [
    "P025",
    "P026",
    "P040",
    "R3"
   ],
   "date": "2026-11-17",
   "bytes": 3377
  },
  {
   "file": "sprint-cache-reclamation",
   "title": "严重缓存事故：58.29 GiB测试中间文件（2026-10-31）",
   "ids": [],
   "date": "2026-10-31",
   "bytes": 7590
  },
  {
   "file": "sprint-campaign-submission",
   "title": "活动投稿要求随方案进入发布",
   "ids": [
    "P020",
    "P044",
    "R3"
   ],
   "date": "2026-11-23",
   "bytes": 2294
  },
  {
   "file": "sprint-clip-draft-recovery",
   "title": "阶段 C：最近镜头快照手动恢复",
   "ids": [
    "P032",
    "P040",
    "R2"
   ],
   "date": "2026-12-07",
   "bytes": 3760
  },
  {
   "file": "sprint-clip-replacements",
   "title": "R2-H：从已选录像中替换镜头",
   "ids": [
    "R2-H"
   ],
   "date": "2026-10-31",
   "bytes": 9830
  },
  {
   "file": "sprint-clip-speed",
   "title": "R2-F：逐镜头变速与字幕/原声同步",
   "ids": [
    "P028",
    "R2-F"
   ],
   "date": "2026-10-31",
   "bytes": 4192
  },
  {
   "file": "sprint-clip-transitions",
   "title": "R2-G：交叉淡化转场与变速共存",
   "ids": [
    "R2-G"
   ],
   "date": "2026-10-31",
   "bytes": 9362
  },
  {
   "file": "sprint-commentary-evidence",
   "title": "游戏解说画面引用与发布章节",
   "ids": [
    "P046"
   ],
   "date": "2026-11-20",
   "bytes": 1768
  },
  {
   "file": "sprint-content-modes",
   "title": "P022 + P043/P044/P045：首产品三种内容模式（离线模板）",
   "ids": [
    "P022",
    "P043",
    "P044",
    "P045"
   ],
   "date": "2026-11-01",
   "bytes": 3927
  },
  {
   "file": "sprint-creation-audio-mix",
   "title": "R2-C：本地音乐登记、版本化配乐与真实混音",
   "ids": [
    "R2-C"
   ],
   "date": "2026-10-30",
   "bytes": 5840
  },
  {
   "file": "sprint-creation-caption-editing",
   "title": "R2-B：手写镜头字幕、版本继承与真实烧录",
   "ids": [
    "R2-B"
   ],
   "date": "2026-10-30",
   "bytes": 3360
  },
  {
   "file": "sprint-creation-editing",
   "title": "R2-A：镜头编辑、版本与真实重渲染",
   "ids": [
    "R2-A"
   ],
   "date": "2026-10-30",
   "bytes": 4722
  },
  {
   "file": "sprint-creation-feedback",
   "title": "P042：用户修改反馈闭环（本机统计）",
   "ids": [
    "P042"
   ],
   "date": "2026-11-19",
   "bytes": 3049
  },
  {
   "file": "sprint-creation-planner",
   "title": "R1 首切片：真实保存素材→创作方案→剪辑决策",
   "ids": [
    "R1"
   ],
   "date": "2026-10-30",
   "bytes": 3248
  },
  {
   "file": "sprint-creation-render",
   "title": "R1第二切片：EDL真实渲染MP4",
   "ids": [],
   "date": "2026-10-30",
   "bytes": 2775
  },
  {
   "file": "sprint-creation-subtitles",
   "title": "R2字幕：源语音映射到成片字幕",
   "ids": [],
   "date": "2026-11-22",
   "bytes": 6011
  },
  {
   "file": "sprint-creation-workspace",
   "title": "R1工作台创作与持久任务历史",
   "ids": [],
   "date": "2026-10-30",
   "bytes": 7497
  },
  {
   "file": "sprint-creator-plans",
   "title": "P050：创作者套餐（本地授权模型）",
   "ids": [
    "P050"
   ],
   "date": "2026-11-21",
   "bytes": 5213
  },
  {
   "file": "sprint-creator-structure-feedback",
   "title": "方案结构偏好回到下一次推荐",
   "ids": [
    "P042",
    "R3"
   ],
   "date": "2026-11-20",
   "bytes": 1685
  },
  {
   "file": "sprint-desktop-host",
   "title": "P039（R4第一步）：桌面EXE薄宿主",
   "ids": [
    "P039"
   ],
   "date": "2026-11-22",
   "bytes": 8996
  },
  {
   "file": "sprint-draft-replacements-overlays",
   "title": "阶段 C：替换镜头与图层本机草稿 v3",
   "ids": [
    "P032",
    "P040",
    "R2"
   ],
   "date": "2026-11-17",
   "bytes": 5327
  },
  {
   "file": "sprint-editing-proxy",
   "title": "P011：编辑代理文件",
   "ids": [
    "P011"
   ],
   "date": "2026-11-23",
   "bytes": 3319
  },
  {
   "file": "sprint-enterprise-basics",
   "title": "P051：企业版基础（本机团队模型）",
   "ids": [
    "P051"
   ],
   "date": "2026-11-21",
   "bytes": 6976
  },
  {
   "file": "sprint-full-edit-draft",
   "title": "阶段 C：完整受支持编辑草稿恢复",
   "ids": [
    "P032",
    "P040",
    "R2"
   ],
   "date": "2026-11-15",
   "bytes": 3010
  },
  {
   "file": "sprint-game-knowledge",
   "title": "P018：游戏知识层（本机）",
   "ids": [
    "P018"
   ],
   "date": "2026-11-21",
   "bytes": 8036
  },
  {
   "file": "sprint-grok-repair-integration",
   "title": "Grok交付修复与集成",
   "ids": [
    "P009",
    "P011",
    "P022",
    "P029",
    "P032",
    "R2",
    "R3"
   ],
   "date": "2026-11-16",
   "bytes": 2864
  },
  {
   "file": "sprint-guide-evidence",
   "title": "攻略步骤引用与剪辑后编号",
   "ids": [
    "P045"
   ],
   "date": "2026-11-20",
   "bytes": 1613
  },
  {
   "file": "sprint-highlight-evidence",
   "title": "高光事件引用与前后画面",
   "ids": [
    "P048"
   ],
   "date": "2026-11-20",
   "bytes": 1618
  },
  {
   "file": "sprint-j1-creation-usability",
   "title": "Sprint：J1 可用（创作页重做）",
   "ids": [
    "J1",
    "P038",
    "P046",
    "P051"
   ],
   "date": "2026-11-02",
   "bytes": 6748
  },
  {
   "file": "sprint-j1-feedback-iteration",
   "title": "J1 反馈迭代合同（2026-11-04）",
   "ids": [
    "J1"
   ],
   "date": "2026-11-07",
   "bytes": 14457
  },
  {
   "file": "sprint-j1-trial-reopen",
   "title": "J1 第六次试用入口",
   "ids": [
    "J1"
   ],
   "date": "2026-11-20",
   "bytes": 4652
  },
  {
   "file": "sprint-knowledge-version-compare",
   "title": "P018 本机补丁说明版本对比",
   "ids": [
    "P018"
   ],
   "date": "2026-11-09",
   "bytes": 4202
  },
  {
   "file": "sprint-live-creation-loop",
   "title": "真实素材创作闭环（2026-11-17）",
   "ids": [
    "P019",
    "P021",
    "P026",
    "P040",
    "R2"
   ],
   "date": "2026-11-23",
   "bytes": 5149
  },
  {
   "file": "sprint-live-cut-continuity",
   "title": "实况精剪保留连续事件与原声",
   "ids": [
    "P047"
   ],
   "date": "2026-11-21",
   "bytes": 2414
  },
  {
   "file": "sprint-local-narration",
   "title": "R2-I：本地单段旁白",
   "ids": [
    "R2",
    "R2-I"
   ],
   "date": "2026-10-31",
   "bytes": 5312
  },
  {
   "file": "sprint-material-scoring",
   "title": "P023/P024：素材评分与缺口（离线）",
   "ids": [
    "P023",
    "P024"
   ],
   "date": "2026-11-24",
   "bytes": 5533
  },
  {
   "file": "sprint-mixed-timeline",
   "title": "同一草稿混合修改镜头",
   "ids": [
    "P032",
    "P041",
    "R3"
   ],
   "date": "2026-11-18",
   "bytes": 2085
  },
  {
   "file": "sprint-mode-music-recommendations",
   "title": "七种内容模式的本机配乐建议",
   "ids": [
    "P030"
   ],
   "date": "2026-11-21",
   "bytes": 1828
  },
  {
   "file": "sprint-narration-captions",
   "title": "本机旁白字幕随音轨移动",
   "ids": [
    "P026",
    "P029",
    "R2"
   ],
   "date": "2026-11-20",
   "bytes": 1562
  },
  {
   "file": "sprint-narration-script",
   "title": "P025：解说模板草稿（单Agent）",
   "ids": [
    "P025"
   ],
   "date": "2026-10-31",
   "bytes": 1998
  },
  {
   "file": "sprint-ocr-frames",
   "title": "本地画面文字识别（ocr-frames-v1，2026-10-26第四会话）",
   "ids": [
    "P009"
   ],
   "date": "2026-11-22",
   "bytes": 6125
  },
  {
   "file": "sprint-one-line-mixed-replacement",
   "title": "一句话换镜并完成后续剪辑",
   "ids": [
    "P041",
    "R3"
   ],
   "date": "2026-11-19",
   "bytes": 1505
  },
  {
   "file": "sprint-outcome-structure-reference",
   "title": "用发布成效参考下一次方案结构",
   "ids": [
    "P042",
    "R3"
   ],
   "date": "2026-11-20",
   "bytes": 1620
  },
  {
   "file": "sprint-package-batches",
   "title": "持久平台包队列",
   "ids": [
    "P035",
    "P036",
    "R2"
   ],
   "date": "2026-11-18",
   "bytes": 3352
  },
  {
   "file": "sprint-paid-output-evidence",
   "title": "TD026 付费返回结果的本机留痕",
   "ids": [
    "TD026"
   ],
   "date": "2026-11-09",
   "bytes": 2849
  },
  {
   "file": "sprint-phase0-publication-sync",
   "title": "Phase 0已验证版本推送与文档同步（2026-10-29）",
   "ids": [],
   "date": "2026-11-01",
   "bytes": 5166
  },
  {
   "file": "sprint-planning-observation-refs",
   "title": "Sprint: planning observation references",
   "ids": [
    "P021",
    "P040",
    "R3"
   ],
   "date": "2026-11-18",
   "bytes": 3466
  },
  {
   "file": "sprint-platform-content-cut",
   "title": "按成片内容选平台短版",
   "ids": [
    "P035",
    "R2"
   ],
   "date": "2026-11-19",
   "bytes": 1436
  },
  {
   "file": "sprint-platform-copy-draft",
   "title": "本机起草并试听平台画面文案",
   "ids": [
    "P035",
    "R2"
   ],
   "date": "2026-11-19",
   "bytes": 1033
  },
  {
   "file": "sprint-platform-joined-cut",
   "title": "多关键词拼接平台短版",
   "ids": [
    "P035",
    "R2"
   ],
   "date": "2026-11-19",
   "bytes": 1482
  },
  {
   "file": "sprint-platform-packages",
   "title": "R2-E：配置驱动四平台变体与七文件预览包",
   "ids": [
    "P034",
    "R2-E"
   ],
   "date": "2026-11-22",
   "bytes": 6138
  },
  {
   "file": "sprint-platform-short-pack",
   "title": "发布页各平台独立时长",
   "ids": [
    "P035",
    "P036",
    "P037",
    "R2"
   ],
   "date": "2026-11-19",
   "bytes": 1927
  },
  {
   "file": "sprint-platform-theme-ranking",
   "title": "发布页按主题推荐成片镜头",
   "ids": [
    "P035",
    "R2"
   ],
   "date": "2026-11-19",
   "bytes": 1512
  },
  {
   "file": "sprint-platform-video-copy",
   "title": "各平台成片的开场文案和结尾提示",
   "ids": [
    "P035",
    "R2"
   ],
   "date": "2026-11-19",
   "bytes": 1828
  },
  {
   "file": "sprint-premiere-narration-track",
   "title": "P033：Studio专业时间线入口与Premiere独立旁白轨",
   "ids": [
    "P033"
   ],
   "date": "2026-11-21",
   "bytes": 15942
  },
  {
   "file": "sprint-publication-assets",
   "title": "R2-D：真实封面与可编辑文案",
   "ids": [
    "R2-D"
   ],
   "date": "2026-11-22",
   "bytes": 4962
  },
  {
   "file": "sprint-publication-outcome-feedback",
   "title": "记录平台包的发布成效",
   "ids": [
    "P042",
    "R3"
   ],
   "date": "2026-11-20",
   "bytes": 1430
  },
  {
   "file": "sprint-sandbox-publish",
   "title": "P038：自动发布（本机沙箱）",
   "ids": [
    "P038"
   ],
   "date": "2026-11-01",
   "bytes": 1639
  },
  {
   "file": "sprint-shot-boundaries",
   "title": "本地镜头切分与黑屏检测（shot-boundaries-v1，2026-10-26第四会话）",
   "ids": [
    "P010"
   ],
   "date": "2026-11-22",
   "bytes": 10420
  },
  {
   "file": "sprint-shot-companion-timing",
   "title": "旁白和图层随原镜移动",
   "ids": [
    "P041",
    "R3"
   ],
   "date": "2026-11-19",
   "bytes": 1369
  },
  {
   "file": "sprint-showcase-narration",
   "title": "玩法展示从主题片段起草本机旁白",
   "ids": [
    "P025",
    "P043",
    "R2"
   ],
   "date": "2026-11-20",
   "bytes": 1684
  },
  {
   "file": "sprint-showcase-topic-coverage",
   "title": "玩法展示优先保留必讲主题",
   "ids": [
    "P043",
    "R1"
   ],
   "date": "2026-11-20",
   "bytes": 1528
  },
  {
   "file": "sprint-studio-caption-editor",
   "title": "Studio 逐镜字幕编辑",
   "ids": [
    "P029"
   ],
   "date": "2026-11-07",
   "bytes": 3650
  },
  {
   "file": "sprint-studio-caption-preview",
   "title": "Studio 草稿字幕即时预览",
   "ids": [
    "P029"
   ],
   "date": "2026-11-07",
   "bytes": 4190
  },
  {
   "file": "sprint-studio-multi-platform-packages",
   "title": "Studio 同一发布版本的多平台包",
   "ids": [],
   "date": "2026-11-22",
   "bytes": 6685
  },
  {
   "file": "sprint-studio-narration-revision",
   "title": "Studio 知识与本机旁白修订收口",
   "ids": [
    "P018"
   ],
   "date": "2026-11-08",
   "bytes": 7479
  },
  {
   "file": "sprint-studio-work-names",
   "title": "Studio 作品命名",
   "ids": [
    "J1",
    "P032",
    "P039"
   ],
   "date": "2026-11-20",
   "bytes": 2396
  },
  {
   "file": "sprint-studio-workbench",
   "title": "Sprint：创作工作台（/studio）",
   "ids": [],
   "date": "2026-11-29",
   "bytes": 22246
  },
  {
   "file": "sprint-timed-overlays",
   "title": "P028 定时文字与 PNG 图层",
   "ids": [
    "P028"
   ],
   "date": "2026-11-07",
   "bytes": 4345
  },
  {
   "file": "sprint-timeline-commands",
   "title": "P041：一句话改镜头（规则版）",
   "ids": [
    "P041"
   ],
   "date": "2026-11-01",
   "bytes": 2381
  },
  {
   "file": "sprint-timeline-export",
   "title": "P033：专业时间线导出",
   "ids": [
    "P033"
   ],
   "date": "2026-12-14",
   "bytes": 3955
  },
  {
   "file": "sprint-work-budget-identity",
   "title": "作品身份与创作预算归属",
   "ids": [
    "P019",
    "P021",
    "P039",
    "TD029"
   ],
   "date": "2026-11-14",
   "bytes": 4724
  },
  {
   "file": "sprint-workspace-runtime-identity",
   "title": "启动器拒绝旧运行时",
   "ids": [],
   "date": "2026-11-07",
   "bytes": 3386
  }
 ],
 "techDebt": [
  {
   "id": "TD001",
   "found": "2026-10-03/F002",
   "severity": "medium",
   "impact": "已识别showinfo／双ashowinfo记录已改流式消费，不再按完整日志16MiB拒绝长素材；未知诊断行与单行继续受限",
   "fix": "一小时合成带音轨、63.2MB时间记录／3600图／168752音频分段通过真实FFmpeg、保存及第二进程回读；取消／超时／错误回收和完整1912／1权限skip通过。真实游戏小时性能与全进程峰值由TD005继续跟踪，见sprint-long-footage-media",
   "status": "resolved; synthetic-hour capacity verified",
   "state": "resolved"
  },
  {
   "id": "TD002",
   "found": "2026-10-03/F002",
   "severity": "medium",
   "impact": "缺精确 stream start/duration/timebase 的容器被明确拒绝；2026-10-25 Matroska／WebM缺`duration_ts`已改为逐包`max(pts+duration)`补探测（MP4不变），真实6分钟钟馗MP4无损转MKV经CLI准备成功（406.762秒对MP4 406.7627秒）",
   "fix": "见media-processing.md；仍缺start_pts或timebase的容器继续拒绝；工作台内置Chromium已实测播放零起点MKV，非零PTS MKV的验收页自动映射未验证（TD006）；2026-10-25起目录扫描（`inventory-sources`及`validate-media／storage／asr -AllLocal`）共用`domain.media.LOCAL_VIDEO_SUFFIXES`（.mp4／.mkv／.webm），真实目录含MKV／WebM实测全部发现并精确探测",
   "status": "partial: Matroska/WebM supported and previewable in Chromium; acceptance-page mapping exact for zero-start MKV/WebM and audio-late WebM, other Matroska clocks fall back to manual (tested); other clockless containers open",
   "state": "partial"
  },
  {
   "id": "TD003",
   "found": "2026-10-03/F000",
   "severity": "release prerequisite",
   "impact": "当前 FFmpeg 是复制副本，固定 hash 不等于分发来源/许可证完整。2026-10-25本机识别：`ffmpeg version N-123317-gc1be2107c9-20260310`，gcc 15.2.0 crosstool-NG交叉编译、`--prefix=/ffbuild/prefix --enable-shared`，形态与BtbN FFmpeg-Builds的win64 GPL shared自动构建一致；含`--enable-gpl --enable-version3`及libx264／libx265等，分发须按GPLv3",
   "fix": "2026-10-25联网只读核对（GitHub公开tags页，未下载任何文件）：BtbN对较早日期只保留每月末构建（如`autobuild-2026-02-28-12-59`、`autobuild-2026-03-31-13-11`），本机2026-03-10当日构建已不再发布，**无法从原来源重新取得同一份**。因此发布前须改为固定一个仍可取得的构建（月末autobuild或发布系列），经用户许可下载后在toolchain.json写入地址与SHA256，并以新构建重跑媒体／存储／源时钟检查；现有副本继续仅供本机开发。原计划：发布前在toolchain.json固定该构建的可取得下载地址与SHA256（未联网核对，不推定具体发布资产）、审查 GPL 与第三方 notices；保持项目内安装",
   "status": "open",
   "state": "open"
  },
  {
   "id": "TD004",
   "found": "2026-10-04/F005",
   "severity": "high before F006",
   "impact": "v4有限否定规则已排除Atom jump的明确否定候选；Boss/射击/汽车维修hybrid为空，但pure semantic仍误召回，阈值未用人评校准，不能证明U10",
   "fix": "冻结独立人评/主稀疏负例查询，测否定/混合语义覆盖、pure semantic负例和片段边界",
   "status": "open",
   "state": "open"
  },
  {
   "id": "TD005",
   "found": "2026-10-04/F005",
   "severity": "medium",
   "impact": "1024整次请求限制已解除，固定batch=1；真实小时游戏全链路、总进程峰值及source hash I/O待测。一小时合成准备续跑的文件核对／映射重建仍25秒；素材任务清单metadata读取已独立，一小时完整详情首次5秒等待超时，实际打开耗时尚未验证，不循环优化",
   "fix": "已有2051文本／1280事件及真实E5 1281文本18.6s／2.6s证据；一小时合成实际本地准备／保存33秒、续准备25秒未重新抽帧、独立进程读回，见sprint-media-preparation与sprint-long-footage-media。2026-10-25真实长素材实测见下方TD005段；另择阶段优化重复核对。2026-10-25跨改动审查（code-quality-guard PASS）记一P2已知限制：第A步后带查询打开只在`inspect_run`哈希一次，`record_search`保存检索记录前不再重哈希，若检索（本地向量可能数秒）期间证据或原片被替换，该检索记录仍标`timeline_verified=True`；下一次打开会完整重核对、基准路径仍完整重哈希，不会带出错误身份。同日已修：`cli/main.py:execute_search`在时间线核对后（复用或新载两分支）记录原片与全部证据的(inode, size, mtime_ns)，保存前再取一次，有任何变化或文件消失即改为完整重哈希（被替换则`storage.integrity`拒绝保存）；只会多哈希、不会少哈希。新增`test_a_file_replaced_during_the_search_is_hashed_again_before_saving`（旧代码保存成功即失败、新代码拒绝），检索／工作台相关20个测试文件全部通过；单Agent改动（只收紧），未另派独立审查",
   "status": "partial: real 15-min resources measured; real hour-long footage unavailable locally",
   "state": "partial"
  },
  {
   "id": "TD006",
   "found": "2026-10-04/F007",
   "severity": "medium",
   "impact": "2026-10-24两验收页已交付实证Chromium／MP4非零PTS及异步A/V自动映射，条码画面oracle、动态有效态和旧包复用通过",
   "fix": "已测切片交付；无画面／未知仍手动，其他浏览器与更广编码兼容未验，见report-2026-10-24-source-clock-mapping.md；2026-10-25容器扩展：零起点MKV／WebM及音频晚起WebM自动映射逐帧通过，非零起点MKV／WebM与音频晚起MKV确定性退回手动（新增3个回退测试，同文件39项全过）",
   "status": "open（已测自动映射切片交付，广泛兼容待验）",
   "state": "open"
  },
  {
   "id": "TD007",
   "found": "2026-10-04/F009",
   "severity": "high before F006",
   "impact": "v4有效多帧JSON仍可能跨镜头关联、下落/jump歧义、标签/不确定性矛盾；静帧幻觉被拒绝使窗口失败，4秒跨度不能覆盖长动作/Boss遭遇",
   "fix": "冻结真实动作/切镜/静帧样本，比较更合适视觉Provider与事件表示、候选精分析/长窗口；保留失败与全部费用，独立人工验收；2026-10-26本地`detect-shots`（shot-boundaries-v1）可量化跨镜头：长钟馗272窗中41窗（约15%）的输入帧来自不同镜头，469事件中7个跨切换；只报告不改窗口，阈值未经人评，见sprint-shot-boundaries.md；2026-10-26离线归因（只读、仅汇总、未据此生成查询或标签）：41个跨镜头窗中39个在过场段（0–130秒、715秒后），玩法段仅2个；过场段内跨镜头与单镜头窗拒绝率2.6%对3.0%、每事件玩法标签0.70对0.71，跨镜头窗只是切成更多更短事件（每窗2.05对1.21）；uncertainty字段97–100%都填、不能区分。结论：本素材跨镜头不是玩法理解差的主因，按镜头切窗口的付费提案暂无依据，TD007改进应转向长动作／跳落歧义等",
   "status": "open",
   "state": "open"
  },
  {
   "id": "TD008",
   "found": "2026-10-04/F007",
   "severity": "low",
   "impact": "源/证据hash缓存依赖文件大小/mtime等身份变化，不能发现元数据完全不变的同大小外部改写。2026-10-25本机实测（项目CPython 3.13.16／Windows）：`st_ctime_ns`等于创建时间（`st_birthtime_ns`），写入后不变；因此`ui/media.py`的签名`(dev, ino, size, mtime, ctime)`识别不了“同大小原地改写并恢复修改时间”。工作台详情／检索的完整性检查不依赖此签名（每次逐字节核对，TD005第A步后仍如此），受影响的只是视频预览的已核对缓存",
   "fix": "2026-10-25已修普通情形：新增`infrastructure/file_identity.py:change_time_ns`，Windows上经已打开句柄读NTFS ChangeTime（文件系统对任何数据／元数据改动都会推进，包括恢复修改时间那一步本身），签名前后各取一次；非Windows沿用`st_ctime_ns`（本就是变更时间）。新增回归测试`test_verified_media_detects_rewrite_with_restored_times`（同大小原地改写＋精确恢复访问／修改时间，旧代码不报错、新代码拒绝）；每次调用约2.6微秒。剩余：刻意经原生接口连ChangeTime一起伪造仍防不住，FAT类卷ChangeTime可能恒为0时退化为原签名；需对抗此类时仍应强制重验",
   "status": "resolved for ordinary rewrites (restored mtime); deliberate ChangeTime forgery out of scope",
   "state": "resolved"
  },
  {
   "id": "TD009",
   "found": "2026-10-05/F010",
   "severity": "high before detail acceptance",
   "impact": "V5/V6紧凑事实可描述细节，但自由文本RRF不保证条件全部满足/同一主体/同一部件；恶魔领主复合例V6仍hybrid8局部候选，uncertainty不能抵消facts误分类，E5截断512token；2026-10-24独立静态声明导入／检索已交付，自动生成与真实外观质量未验证",
   "fix": "按actor-detail-matching-spec实现候选sidecar精分析与同actor/part AND、共同支持帧和uncertain保护；合同先冻结，再Provider/预算与Store/UI；独立复合人评，静态索引另立事件类型，不删除动作保护",
   "status": "open",
   "state": "open"
  },
  {
   "id": "TD010",
   "found": "2026-10-06/F005",
   "severity": "medium; resolved by later retrieval work",
   "impact": "正文明确否认某动作时裸mechanicTag曾可盖过否认保护（人工夹具17/18复现）",
   "fix": "2026-10-24复跑原复现`artifacts/action-tag-support/tag-denial-repro.py`（复制到.cache/td010作为pytest运行）：lexical／hybrid／semantic×6例18/18通过；由2026-10-22检索否认／标签噪声过滤改动覆盖，另有test_retrieval_local_completed_td010真实demo回归",
   "status": "resolved (verified 2026-10-24)",
   "state": "resolved"
  },
  {
   "id": "TD011",
   "found": "2026-10-07/F002",
   "severity": "low; local shell compatibility",
   "impact": "从当前Codex PowerShell 7环境拉起Windows PowerShell 5时，媒体校验包装脚本遇Get-FileHash不可用；移除继承模块路径也未解决，不继续反复定位",
   "fix": "当前使用已有PowerShell 7执行同一脚本和真实入口验证，不改全局环境／安装组件；后续需验证独立Windows PowerShell 5环境，不能称其通过；2026-10-25本机独立Windows PowerShell 5.1.26100（无PowerShell 7）从bash直接调用`test-media.ps1 -SourcePath artifacts/td002-probe/zhongkui-6min.mkv`退出0（407图、音频0间断），`Get-FileHash`来自Microsoft.PowerShell.Utility正常；完整`verify.ps1`同环境通过。原失败只在PowerShell 7父进程传入模块路径时出现",
   "status": "resolved (verified 2026-10-25 in standalone Windows PowerShell 5.1)",
   "state": "resolved"
  },
  {
   "id": "TD012",
   "found": "2026-10-07/F006",
   "severity": "low; intermittent verification environment",
   "impact": "2026-10-29跨进程状态占用最后两入口已修：验收status.json与批次state.json复用约1秒有限等待，短暂占用后正常保存，持续占用有界报错、原状态与准备输出保持；旧同进程锁／路径与10053修复保留。",
   "fix": "见[sprint](../archive/sprints/sprint-workflow-status-retry.md)：真实独立进程占用、身份/原字节保持及路径变链测试，新增21项；55项工作树定向与主树FFmpeg相关回归通过；Sol/high分两段审查PASS。",
   "status": "resolved 2026-10-29: bounded cross-process status/state file waits; original locks, identities, atomic writes and failure propagation preserved",
   "state": "resolved"
  },
  {
   "id": "TD013",
   "found": "2026-10-07/F002",
   "severity": "low; before first task only",
   "impact": "批次plan已冻结但SQLite尚未创建就中断时，resume的原项目存在性检查拒绝；尚无已创建任务，不影响已有任务恢复",
   "fix": "保留批次冻结资料，恢复环境后重新提交清单；后续明确仅对未创建任务的批次放开初始化，不能重建已丢失DB中的分析或未知费用。由本轮代码路径检查发现，未宣称真实硬杀在此窗口验证；2026-10-25已按此规则实现：`cli/main.py:require_resumable_project`——数据库缺失时，仅当项目顶层只有`media-batches`（及`.analysis-writer.lock`）、其下只有本批次、本批次目录只有四个冻结文件（及锁）时放行，取批次锁后再复核一次；工作台续跑走同一规则。新增5个测试（冻结后中断可续跑、store打开中断只留锁可续跑、runs／state／其他批次／WAL任一痕迹拒绝、持锁前出现痕迹被复核拒绝、工作台续跑及拒绝提示），code-quality-guard（opus）PASS，三项P2（测试覆盖、文档与工作台一致、错误码）已处理",
   "status": "resolved 2026-10-25: unstarted frozen batch resumable (CLI and workspace); any other trace still refuses",
   "state": "resolved"
  },
  {
   "id": "TD014",
   "found": "2026-10-07/F006",
   "severity": "medium; workflow status display",
   "impact": "读旧running后worker落终态释放锁导致误报interrupted的竞态已修复",
   "fix": "2026-10-23取得空闲OS锁后持锁重读；29项完成／失败交错、真实中断／错误释放及HTTP／版本选择通过，86原资料不变；见[报告](../archive/reports-2026-10/report-2026-10-23-acceptance-state.md)。未重跑整仓或将其他存储／HTTP问题视为解决",
   "status": "resolved stale-snapshot race; targeted verification only",
   "state": "resolved"
  },
  {
   "id": "TD015",
   "found": "2026-10-24/F000",
   "severity": "medium; verification gate",
   "impact": "2026-10-24已恢复：静态门禁（ruff 43项、format 30文件、mypy 50项，均2026-10-22引入）修复；全量从“20%处无限挂起＋大量失败”恢复为3440 passed／4 failed／3 skipped，其中3项为高负载下TD012既有偶发、单独连跑通过，第4项（前序测试泄漏sqlite连接）已修",
   "fix": "见sprint-verify-gate-restore.md；剩余偶发归TD012",
   "status": "resolved; 2026-10-25 full verify green (3538 passed, 0 failed)",
   "state": "resolved"
  },
  {
   "id": "TD016",
   "found": "2026-10-24/F005",
   "severity": "high; delivered feature regression (fixed)",
   "impact": "2026-10-22合同提交7aad0df后，多录像联合检索hybrid／semantic（含“已有细节”）在保存时被“单任务检索投影缺少embedding”拒绝：`cli/main.py`为渲染候选行临时构造的单任务结果未带联合检索的embedding身份。真实demo复现后已修并实跑成功",
   "fix": "修复见sprint-verify-gate-restore.md",
   "status": "resolved",
   "state": "resolved"
  },
  {
   "id": "TD017",
   "found": "2026-10-25/F006",
   "severity": "low; display only, gate unaffected",
   "impact": "验收就绪摘要（`application/acceptance_readiness.py`）两处只影响显示：①只读最新100个任务、忽略`hasMore`／`total`（第138行附近），项目超过100个任务且唯一已完成任务较旧时会误报“没有可检索的已完成运行”；②`userDecisionsPending`固定写`A_or_B_or_D_coverage_gap`（第192行附近），没有覆盖缺口的项目也显示“长钟馗3个拒绝窗口待决定”，且`test_empty_project_blocked_no_runs`当前断言该行为。关联选项与冻结／关联检查另行构建，验收结论不受影响",
   "fix": "修法：分页读完全部任务或给出“部分快照”提示并显示总数；仅在确有覆盖缺口任务时给出A/B/D待决定并写出具体任务ID（需同步改该测试）。来源：2026-10-25第二轮验收流程审查工作流（P2）",
   "status": "resolved 2026-10-26: readiness reads every task page by default (explicit page → partialSnapshot/unknown_partial_task_snapshot, never \"no searchable run\"); A/B/D decision only when a coverage-gap run exists; UI labels generic; targeted tests pass",
   "state": "resolved"
  },
  {
   "id": "TD018",
   "found": "2026-10-31/P008",
   "severity": "high; disk exhaustion",
   "impact": "变速前置音轨测试在26秒内生成58.29GiB NUT；无落盘限额，失败目录和已集成工作树长期保留。用户未手动删除但活动narration-integration消失，来源未证实",
   "fix": "已释放58.29GiB，FFmpeg -fs/文件动态预算(8MiB–2GiB)/目录4GiB/余量2GiB、退出复核、失败NUT与测试fixture回收通过相关回归及独立限定PASS；两棵已入库工作树已退役。历史未知改动副本逐项核清后退役，活动目录消失继续只读归因，不影响主树与用户素材；见[sprint](sprint-cache-reclamation.md)",
   "status": "resolved: protection delivered; 2026-10-31 all 60 legacy worktrees retired (uncommitted edits kept as snapshot commits on their own branches, duplicate toolchain copies byte-verified before removal); narration-integration was created nested inside narration-mix; 8 small .worktrees stubs remain locked by Codex sandbox ACL for the cache-cleanup owner",
   "state": "resolved"
  },
  {
   "id": "TD019",
   "found": "2026-10-31/P026",
   "severity": "low; narration edge cases",
   "impact": "关键评估P2：①取消请求只在内存，接受取消后、写终态前进程硬退出，新进程可能把已取消旁白提升为completed（毫秒窗口）；②sapi_narration每次读取整读WAV并重复哈希，长旁白使历史列表/版本链变慢；③祖先挂过后又移除的旁白资产被篡改时，后代版本链仍校验失败（与配乐语义一致）",
   "fix": "①取消先原子写cancel-requested标记，get/verify遇标记判interrupted；②改流式hash_file与分块PCM检查；③保持链完整性语义并在创作指南说明",
   "status": "resolved: 2026-11-01 persisted cancel marker honoured on restart promotion, chunked hashing/PCM checks; ancestor chain integrity kept by design",
   "state": "resolved"
  },
  {
   "id": "TD020",
   "found": "2026-11-01/P020",
   "severity": "low; extraction coverage",
   "impact": "活动规则提取为离线句式匹配：未覆盖的写法一律返回“未识别”，必带/可选话题与禁止事项只按关键词判断",
   "fix": "积累真实活动规则样本做回归集；复合时长按分+秒合并；扩展自…起/截止标签/OCR杪→秒/≧；必要时获批后用模型二次核对",
   "status": "resolved: 2026-11-01 corpus ≥60 lines + 自…起/OCR/全角/禁止类句式；未识别不猜；模型二次核对仍需许可故不纳入本债",
   "state": "resolved"
  },
  {
   "id": "TD021",
   "found": "2026-11-01/复审",
   "severity": "low; robustness",
   "impact": "复审剩余：.building-*清理、make-proxy错误分类、知识库 local_files 复用与消失文件容错、xmeml 变速",
   "fix": "清理/CLI/知识库 helper/xmeml timeremap 结构；Premiere 真机导入需有软件时人工",
   "status": "resolved: 2026-11-01 local_files bounded/exclusive + mtime race skip; xmeml timeremap XML (Apple/Premiere dialect) + structure tests; live Premiere import still non-claim",
   "state": "resolved"
  },
  {
   "id": "TD022",
   "found": "2026-11-01/复盘",
   "severity": "medium; red tests on main",
   "impact": "2026-11-01 T23 给渲染器加了 `presentation` 参数，5 个测试文件里的假渲染器没有跟进，导致约 37 个创作/旁白/发布包测试在 main 上失败（产品代码本身无误）",
   "fix": "假渲染器补上 `presentation=None` 并透传",
   "status": "resolved 2026-11-01: fakes updated; test_render_checks_effective_audio_receipt passes without xfail",
   "state": "resolved"
  },
  {
   "id": "TD023",
   "found": "2026-11-01/复盘",
   "severity": "medium; architecture",
   "impact": "T17 窗口级片段缓存让 `application/analysis.py` 直接导入并实例化 `infrastructure.window_segment_cache.WindowSegmentCache`，违反分层（应用层做 I/O）",
   "fix": "纯函数（cache_key/fingerprint/remint_events/digest）移到 application，缓存读写经端口注入；分析靠近付费调用边界，改前要有定向测试",
   "status": "resolved 2026-11-03：纯函数（键、指纹、重铸事件）移到 `application/window_segments.py`，文件缓存经 `AnalysisPorts.segment_cache` 端口注入（CLI 构造，根目录不可用时只关闭复用）；架构测试放行名单清空；新增 `test_window_cache_port_reuses_identical_windows_without_vision_calls`（第二个项目相同窗口零次视觉调用）。",
   "state": "resolved"
  },
  {
   "id": "TD024",
   "found": "2026-11-01/复盘",
   "severity": "high before F006; retrieval regression",
   "impact": "11-01 TD004 离线别名与闸门提交后，`test_retrieval_negation.py` 4 条用例失败：泛描述被整体过滤、仅标签事件不可搜、否认动作挡住其他动作命中、TD010 混合语义金样",
   "fix": "对照 455ea7a..1fcd941 的 retrieval 改动逐条判定是代码回归还是测试过时；修复前不再追加别名闸门",
   "status": "resolved 2026-11-03：逐条判定。① 已否认跳跃、但带 attack 标签的片段搜“攻击”被语义闸门挡掉，属于代码回归，已修：语义闸门对不在“标签滥标名单”里的动作（attack）认可标签证据。② 泛描述（如“打开背包”）搜“跳跃”不再返回，③ 只有 jump 标签的片段不再返回：两条都是 TD004 为精度有意改的（真实素材里 jump/move 等标签标得太宽），测试过时，已按现行设计改写，并补了“只有 attack 标签仍可搜到”的用例。xfail 已移除。",
   "state": "resolved"
  },
  {
   "id": "TD025",
   "found": "2026-11-05/J1",
   "severity": "medium; preview usability",
   "impact": "原单video切镜及转场预览与导出不一致",
   "fix": "2026-11-06工作分支已实现双槽预加载、整数输出帧布局、dissolve/三角源音增益；三速真实媒体与18张导出对照、FFT方向、缓冲/退出及非法布局回归通过；root组合58通过；manifest占用修复后完整verify4874通过/7跳过，已合main。真人设备卡顿和全音轨ducking一致性仍待验",
   "status": "partial: dual-slot dissolve locally verified; full gate passed; local sidechain preview verified 4899/7; broad device/user quality pending",
   "state": "partial"
  },
  {
   "id": "TD026",
   "found": "2026-11-09/真实动态策划",
   "severity": "high; paid-result evidence",
   "impact": "Provider完成后应用验证/编译失败，只留reasoning.failed，未保存parsed output/具体异常，无法离线诊断已付费结果",
   "fix": "指定单次许可已耗用；原失败回执/账本不可改或重发。下一切片在应用验证前用既有不可覆盖文件/receipt保存Provider parsed output并保留受控校验错误，以fake验证旧记录兼容，不能伪造丢失原文；实证见.cache/scratch/j1-dynamic-plan-authorization/outcome.md",
   "status": "resolved: retention shipped (e15e39e) and used 2026-11-09: the authorized send's retained output diagnosed the fingerprint mis-copy offline (fix 1838938); the original 11-09 lost output stays unrecoverable, no retry",
   "state": "resolved"
  },
  {
   "id": "TD027",
   "found": "2026-11-10/P029",
   "severity": "low; receipt verification",
   "impact": "渲染回执校验（creation_jobs verify）不把 receipt.presentation（安全区/角标/字幕样式）与请求重算的 PresentationOptions.receipt() 比对；篡改该字段不会被发现（2026-11-10 字幕样式审查发现，既有缺口）",
   "fix": "verify 时由请求重算 presentation 回执并逐字段比对，旧回执无该键时按无 presentation 处理",
   "status": "resolved: 2026-11-10 verify 由请求重算 presentation 回执比对（字幕样式仅在实际烧入时计入）；注入回执的样式/角标被识别为interrupted",
   "state": "resolved"
  },
  {
   "id": "TD028",
   "found": "2026-11-10/测试",
   "severity": "low; browser test flake",
   "impact": "浏览器测试用 create_server(127.0.0.1, 0) 取随机端口，偶尔拿到 Chromium 禁用端口（如1720）导致 ERR_UNSAFE_PORT 假错误（2026-11-10 单项复跑即过）",
   "fix": "测试服务器取端口时跳过 Chromium 受限端口列表，或固定从安全端口段分配",
   "status": "resolved: 2026-11-10 create_server(port 0) 与桌面宿主 FreePort 均跳过 Chromium 受限端口；本机动态端口段为1024起，真实用户同样可能遇到；回归测试+桌面构建Smoke通过",
   "state": "resolved"
  },
  {
   "id": "TD029",
   "found": "2026-11-12/P019",
   "severity": "medium; conservative budget scope",
   "impact": "AI需求理解尚无视频job：固定brief-unassigned消费计入所有视频，新brief按全部历史创作消费检查¥1上限，累计到限后规则兜底；安全但过度收紧",
   "fix": "引入真实工程/草稿身份，将需求调用与后续策划/导出关联到同一预算键；旧账本保持只读兼容",
   "status": "resolved: 2026-11-14 显式作品身份贯通需求/策划/采用/修订/导出；跨月单作品及共享月度并发预算已验，旧记录不改、坏链保守计费；full 5294过10跳，旧草稿保持保守兼容",
   "state": "resolved"
  },
  {
   "id": "TD030",
   "found": "2026-11-15/试听",
   "severity": "low; intermittent browser audio sync assertion",
   "impact": "18e9e2d完整检查5363过10跳1失败，配乐相位误差0.130665秒超0.12秒",
   "fix": "播放中按输出时钟纠正循环相位，保留原容差与暂停/转场/旁白/配乐断言",
   "status": "resolved: 2026-11-16已集成Grok同步修复；主树原图测试与循环回绕/受控0.45秒偏移共3 passed（pytest-20261116-201436），非重试或放宽容差；原全量失败记录保持",
   "state": "resolved"
  },
  {
   "id": "TD031",
   "found": "2026-12-06/Studio 分层",
   "severity": "medium; UI 调用 CLI",
   "impact": "素材准备、检索和验收基准曾依赖 CLI 接线",
   "fix": "迁移到共用基础设施服务，通过原 CLI、HTTP 与浏览器用例复核",
   "status": "resolved: `tests/test_architecture.py` 禁止 UI 导入 CLI，无例外",
   "state": "resolved"
  },
  {
   "id": "TD032",
   "found": "2026-12-11/检索规模",
   "severity": "high at scale",
   "impact": "E4 的 20k 项 JSON 热缓存读取和余弦计算中位 33.957 秒，完整检索待测",
   "fix": "同库对照排名和速度，旧缓存只读保留",
   "status": "open",
   "state": "open"
  },
  {
   "id": "TD033",
   "found": "2026-12-11/文档与门禁",
   "severity": "low; misleading docs",
   "impact": "架构文档曾写 `LlmProvider` 做查询扩展/重排（未实现）；`prompts/` 为空；domain I/O 禁令比文档窄（D-06、D-09）",
   "fix": "架构文档已改正；prompt 文件化（A7）；盘点后再定是否扩大禁令（DOC-1）",
   "status": "partial: architecture.md 已改",
   "state": "partial"
  },
  {
   "id": "TD034",
   "found": "2026-12-11/任务恢复",
   "severity": "high",
   "impact": "重建分析服务后批次和运行句柄丢失，原任务仍可读",
   "fix": "保存批次成员与进度，重启对账，禁止自动重发。见[复验](studio-review-v3.1.md)",
   "status": "open",
   "state": "open"
  },
  {
   "id": "TD035",
   "found": "2026-12-11/工作台入口",
   "severity": "medium",
   "impact": "四项旧版功能已接线，活动仅保留备忘。总览 P017 未切模式，Ctrl+K 分流和后端有分歧",
   "fix": "[第一批](studio-roadmap-v3.1.md)要求真实操作与失败反馈",
   "status": "partial",
   "state": "partial"
  }
 ],
 "human": [
  {
   "item": "V01 分组事实",
   "how": "两人先独立看 Test 04 四段开头各 45 张覆盖的原片，标出时间、主体、动作、数字和结果，再看本机 `.cache/scratch/shot95/V01.html`",
   "when": "判断独立事件遗漏与拆分，不能只看 54 处分歧",
   "state": "[分组对照](shot-experiment-log.md)，不阻塞 V03"
  },
  {
   "item": "L01 长录像与素材包",
   "how": "补充授权目录，含连续 30～60 分钟录像。整组需 15 段累计至少 120 分钟、15 首可用配乐、至少 100 张图含 30 个表情",
   "when": "只影响正式规模验证",
   "state": "[路线](shot-development-roadmap.md)"
  },
  {
   "item": "V03 与 S01 独立核实",
   "how": "先独立看原片并记录物品、数字、单位和动作结果。原片核对页可复用旧 47 题。复盘页在判断封存后再看",
   "when": "暂不据此启用缩图或自动换镜，不阻塞 T01",
   "state": "[本机实验](shot-experiment-log.md)，新图仍需确认范围"
  },
  {
   "item": "V02 短事件",
   "how": "两人分别看 Test 04 原四条录像，按原片时间标出闪避、暴击、震屏与静止界面的起止、可见结果和不确定项。先独立标注再看机器取样，缺失类别记无样本",
   "when": "决定是否替换默认采样。不阻塞 V03 或 S01 离线工作",
   "state": "[采样对照](shot-experiment-log.md)，30 段切点区间不能替代动作真值"
  },
  {
   "item": "找镜头原片核对",
   "how": "打开本机 `.cache/scratch/shot95/原片核对.html`，两人分别选评审甲、乙，先看原片再看选段，各点「导出我的判断」",
   "when": "用于校准找片与审片，评审不选镜",
   "state": "[操作步骤](../archive/shot-study-2026-12-29.md#先独立看片)。20 道原片题、28 处导演选择、47 处实际选段，待独立判断"
  },
  {
   "item": "工作板 B 组试用",
   "how": "[七项验收单](../../src/gamingcreator/ui/static/video-retrieval-acceptance.html)可按实拍样本检查并下载反馈",
   "when": "开发版体验与操作验收，独立检索质量另走八步",
   "state": "待用户试用。仅复用已有分析，不要求新增发送或付费"
  },
  {
   "item": "新导演真实对照",
   "how": "在离线风险关闭后冻结跨录像任务、盲评、模型调用范围与费用，真实表达优先使用已有明确反馈",
   "when": "仅影响真实 A/B/C 对照",
   "state": "尚未进入真实试验"
  },
  {
   "item": "代表性素材与原录制分组",
   "how": "用户已补3游戏／6文件，可用路径已保存；正式准备时复用`/acceptance`登记来源／同源关系和开发／测试用途",
   "when": "仅在正式冻结／代表集确认时需要；当前不催更多文件，不立即付费",
   "state": "新素材可用已完成，分组／独立性未核；原登记3源仍2保守组，不由文件数自动扩组。见material-availability-2026-10-24.md"
  },
  {
   "item": "新来源的事前查询与原片参考",
   "how": "在模型分析／看结果前，在原片步骤记真实区间、reviewer／标签版本，下载记录再提交；只补新增来源／缺例",
   "when": "正式主查询须至少10个不同可用参考事件；旧10样例合计不满足各主查询要求",
   "state": "已有原答案继续复用，不重标。武器菜单展示无已确认样例、另两片空白仍未知；完成以保存／提交记录和冻结计划为证。2026-10-27起新生成的标注页有“x/10还差y个”、已登记区间条、重叠提醒和键盘标记（I／O、逗号／句号、[ ]），见原片标注指南“省力的辅助”"
  },
  {
   "item": "长钟馗3拒绝缺口",
   "how": "A保留缺口、B另立定向补窗新费用提案、D暂缓；C离线改进已完成。只读查看“覆盖缺口 ↗”／`coverage-gap-report`",
   "when": "仅在要改变本片完整资格或新增调用时决策；当前不能作为Completed检索／绑定",
   "state": "A/B/D未代选，B未授权。原v2续跑已经结束；任何补窗不得夹带269成功窗。草稿不是批准"
  },
  {
   "item": "任何新录像分析／补窗费用与图片发送许可",
   "how": "Codex先给明确来源／图片／参数／最高新增费用的具体提案，再由真人批准",
   "when": "真实模型调用前；仅提供路径、继续开发或已有pending预算都不授权",
   "state": "当前无新的具体录像发送批准。Studio 实测用《蓝色星原：旅谣》实机片已在本机准备（run 77fab1dbb84a411ca09f5e7d970ba72a，计划 16 窗、142 张上传帧，上限 ¥5）。界面内发送入口交付后，真实发送前仍需核对授权。"
  },
  {
   "item": "《蓝色星原：旅谣》安全接续发送许可",
   "how": "Studio 素材 → 选中实机片 → 分析素材。原运行 `27187c34d32e4e299cc9276dd4283aa6`，保留两完成窗并跳过第三窗，只执行余下 13 窗，共 115 计划上传帧次，含随新窗再次上传的共用画面",
   "when": "仅影响这条录像的真实接续；累计上限 ¥5，已知 ¥0.01916784，最多新增 ¥4.98083216",
   "state": "待明确许可；Edge 本地验证确认请求在发送前拦截，没有新增费用。见[长录像接续指南](../references/long-analysis-reliability-guide.md)"
  },
  {
   "item": "P047 含真实对白的端到端验证",
   "how": "可提供同一录像中已完成的画面分析和本机转写结果。若选用本机既有的 Atom 录音，需要先核定并授权画面分析提案",
   "when": "仅影响 P047 带原声对白的成片质量验收",
   "state": "Atom 录音已有本机段级转写，尚无视觉事件。三段已用于创作的录像本机复测均未识别到语音。见[实况精剪验证](sprint-live-cut-continuity.md)"
  },
  {
   "item": "固定候选评分",
   "how": "排名生成后立即提供原片回看及固定前十页，填0–3分／理由／真实事件，再下载提交",
   "when": "正式F006；每个主查询至少7个不同事件可用，缺位／重复计零",
   "state": "尚未触发；不让用户提前评分或补造判断。完成以原排名绑定的实际人评／评分报告为证。2026-10-27起新生成的评分页有中性计数、重复说明、时间重叠提示、回看参考和J/K/P键盘，见候选评审指南“省力的辅助”"
  },
  {
   "item": "v5的28–29秒画面核对",
   "how": "[原画面对照](../../artifacts/detail-json-review-20261011-final/comparison.html)／[可留空记录页](../../artifacts/detail-json-review-20261011-final/review-editor.html)，看蓝发、近景物体和连续判断",
   "when": "用户已答“稍后核对，继续开发”，只影响F009/F010判断，不阻断其他开发",
   "state": "1份真实发布、35–36秒拒绝不开放判断；真人判断仍null，不重复催促，不拿旧反馈确认新结果"
  },
  {
   "item": "分发前第三方许可证确认",
   "how": "看本文顶部 T2 六项及 `licenses/gaps.json`：逐项确认能否随安装包分发，或要求补齐官方 LICENSE",
   "when": "只在对外分发安装包前需要；不阻断开发和本机使用",
   "state": "未确认。TD005 并行哈希提速改由开发方自行决定（暂不做，热缓存已 1.14→0.67 秒），不再占用你的待办"
  },
  {
   "item": "正式业务指标口径",
   "how": "正式评测前确认时间误差、负例告警、等待时间和费用核对口径",
   "when": "相应验收指标冻结前",
   "state": "未确定项保持null；已确认零扣费不重复要求，也不把其他unknown代填0"
  },
  {
   "item": "J3 独立 Windows 验收环境",
   "how": "测试阶段用未装开发环境的 Windows 机器或已有虚拟机，走安装、导入、剪辑、导出、升级与卸载",
   "when": "只阻断干净机器验收；本机功能继续开发",
   "state": "开发机已通过安装和真实录像准备。本机无 Windows Sandbox，独立环境待提供。见[桌面交付记录](sprint-desktop-host.md)"
  },
  {
   "item": "各平台登录后的上传限值（可选）",
   "how": "在你登录的B站/抖音/快手/小红书网页投稿页，看文件大小、时长、标题/简介字数、标签数的提示，告诉agent或在Studio发布页“平台规格”里填写",
   "when": "想让投稿前检查覆盖更多项时；不阻断开发或出包",
   "state": "2026-11-10 公开官方页仅查到快手15分钟/4G、B站10小时，其余为未配置，见 docs/references/platform-limits-sources.md"
  }
 ]
};
