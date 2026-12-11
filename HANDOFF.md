# HANDOFF（覆盖快照）

## 最近一次会话（2026-12-11）

在当前 `main` 开发。[STATUS](STATUS.md) 与 [Dashboard](docs/progress/index.html) 记录进度；主指标未变。

研究 dsh-superagent-prototype（commit 8c32a9d，只读副本）并用 4 个 spike 实测是否能借它的架构：结论是借工程模式，不移植框架。[ADR-006](docs/design-docs/adr-006-agent-runtime.md) · [架构 V3](docs/design-docs/agent-architecture-v3.md) · [检索 V3](docs/design-docs/retrieval-architecture-v3.md) · [证据台账](docs/exec-plans/evidence-ledger-v3.md) · [总方案 V3.0](游戏内容创作与商业化产品总方案%20V3.0.txt)

- E1 规则快路径：73 条留出指令，错编辑 0，召回 25/33，非快路径 40/40 拒绝。
- E2 Agent 内核：Task/Step/Effect/Attention，付费外发 `sending → unknown` 不重发，最终状态经 `build_revision`；10/10。
- E4 向量：现缓存 ~1.5 ms/条（20k 条 34 s）；float32 矩阵 100k 条 p95 41 ms。
- E5 MCP 只读 stdio：7/7。
- 命令与证据：`scripts/spikes/README.md`、`docs/exec-plans/evidence/`。

Studio 改版（24420ef）：总览（46 项能力、真实状态、打开位置、仅命令行的给出命令与工单）、“需要你处理”收件箱与顶栏计数、Ctrl+K 命令面板（查功能，或把一句话交给本机规则/本机检索/AI 助手并带入文字）、新视觉系统、剪辑区无项目引导；启动脚本默认打开 `/studio`。`tests/test_studio_shell.py` + `tests/test_workspace_launcher.py` 15 passed；浏览器 1440/1100 px 手动检查（空项目）。

旧版独有的旁白停止（只对本机免费音色显示）、旁白文本下载、候选镜头预览、创作漏斗已迁入 Studio（UI-C4）；39 项定向测试通过，交互未在真实素材上点测（无 Playwright、无录像）。活动规则解析被 Studio 测试刻意排除，等用户决定。

## 环境限制

编写环境没有录像、没有项目锁定的 FFmpeg、未装 Playwright，DeepSeek 被网络屏蔽。spike 用脚本化假模型；真实模型（A3）、时序定位基线（R1）、A/C 对照需在开发机做。`.tools/`、`.venv` 已按项目锁定版本在本机建好（含 retrieval extra），E5 模型文件未下载。

## 下一优先级

1. 用户审核总方案 V3.0 第 8 节（human-inputs 已登记）。
2. Codex 按 [计划 V3](docs/exec-plans/codex-plan-v3.md) 并行 A1 内核、R0 矩阵向量库、UI-C2/C3 API；界面由 Claude 接。
3. 开发机：A3 DeepSeek 工具调用评测、D-05 任务恢复核对、F1 用户真实说法语料。

延续事项（见 STATUS）：J2 十槽正式人评、J3 干净机、《蓝色星原：旅谣》真实接续需具体授权。

## 费用与授权

文字月 ¥30、单条视频 ¥1 内自动；指定视觉月 ¥50，须发送确认；本机语音；真实发布和支付另需授权。本会话零付费调用、零模型发送。最近完整验证仍是用户中止的 2026-11-17 批次。

## 测试与提交

只跑受影响测试；完整或 Release 检查需用户明确要求。一项能力一个提交。本会话提交：047140e（spikes）、24420ef（Studio）、bb537af（V3 文档）及旧版功能迁入，均未推送。
