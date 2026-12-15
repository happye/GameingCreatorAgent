# Gaming Creator Agent

本地优先的游戏内容创作工具：把本机游戏录像分析成语义时间线，用一句话找片段，再按模板生成成片、字幕、封面文案和各平台发布包。视频留在本机；旁白使用本机语音，视觉分析和文字创作对话各自经过授权后才调用云端服务，文字对话不发送媒体文件。

**当前进度见 [开发总览](docs/progress/index.html)。** J1 玩法展示已由用户试看通过。J2 检索和 J3 便携安装已在开发机跑通，仍待用户验收。

## 快速开始

在仓库根目录打开 Windows PowerShell：

```powershell
./scripts/setup-demo.ps1 -Offline   # 准备项目内的运行时、依赖和模型（要求缓存已在本机）
./Start-Workspace.cmd               # 打开本地工作台；启动不触发任何付费分析
```

工作台里可以：
- 在 [Studio](http://127.0.0.1:8765/studio) 点「新建剪辑项目」，输入名称并创建。打开已有项目时可对照保存位置。进入项目后点「添加素材」→「选择视频…」，在 Windows 窗口预览并多选本机视频；
- 预览原片并拖动定位。点「手动选段」标记入点、出点，加入列表并排序，点「用选段开始剪辑」可直接进入剪辑和导出；
- 点「分析素材」或「批量分析」，核对抽帧和费用后启动；
- 多录像检索（一句话找片段）；
- 在“创作视频”里选模板生成方案，渲染 MP4，编辑字幕、旁白和配乐；
- 在 Studio 剪辑页使用本地规则或AI建议；AI文字调用按作品/月度预算执行，超额逐次确认，建议先预览再手动采用；旁白使用免费本机声音；
- 新建作品后，镜头、字幕、声音、替换镜头与文字/PNG图层草稿可跨刷新手动恢复；无效输入保留上一份可恢复快照；
- 生成封面文案和 B 站等平台的本地发布包。

打包和安装（只装到当前用户目录，不写注册表）：

```powershell
./scripts/build-app.ps1             # 组装便携版到 dist/GamingCreator
./scripts/install-app.ps1           # 安装或升级到 %LOCALAPPDATA%\Programs\GamingCreator；-Uninstall 卸载
```

发布前只读检查（从可信源码目录运行，不启动待查的 EXE、不安装、不联网）：

```powershell
.\.venv\Scripts\python.exe -I -B .\scripts\portable-readiness.py --root .\dist\GamingCreator
# 加 --json 可保存机器可读报告。安装后也可将 --root 指向实际安装目录。
```

退出码 1 表示存在待处理项，例如未执行 `-Smoke`、文件缺失或许可缺口；不阻止个人安装。0 只表示未检出阻断项。仍需核对迁移提示：若旧目录的解释器还在，启动器可能沿用旧路径。检查结果不证明签名、再分发资格或 J3 验收通过。详见[便携包验收步骤](docs/exec-plans/studio-feature-connection.md#portable-evidence)。

## 文档地图

**日常只打开 [开发总览](docs/progress/index.html)**。下载仓库后可以离线查看。它汇总 [V3.1 执行路线](docs/exec-plans/studio-roadmap-v3.1.md)、本批任务、真实流程、功能与发布条件。

| 你想… | 看这里 |
| --- | --- |
| 进入工作台 | 启动后访问 [Studio](http://127.0.0.1:8765/studio) |
| 用工具做视频 | [10 分钟上手](docs/references/quickstart-10min.md)，更多功能见[创作全流程手册](docs/references/creation-guide.md) |
| 分析、检索、验收的命令行用法 | [使用手册](docs/references/user-manual.md)、[Demo 快速开始](docs/references/demo-quickstart.md) |
| 了解你需要做什么 | [人工待办](docs/exec-plans/human-inputs.md) |
| 核对产品范围 | [V3 产品边界](游戏内容创作与商业化产品总方案%20V3.0.txt) · [合并与实测依据](docs/exec-plans/studio-review-v3.1.md) |
| 架构和设计决定 | [`docs/design-docs/`](docs/design-docs/) |
| 开发规则（Agent 和人通用） | [`AGENTS.md`](AGENTS.md)、[测试指南](docs/references/testing-guide.md) |
| 历史记录 | [`docs/archive/`](docs/archive/)、`progress.md`、git 记录 |

## 边界

- 录像、密钥、数据库、生成的媒体都不进 Git。
- 付费视觉分析每月有 ¥50 预授权，只能用于你指定的素材；超出部分每次单独询问。
- 已有的标注和付费结果都会保留，不会自动重跑。长钟馗的分析已经结束，不要重跑它的 launcher。
- “沙箱发布”只在本机模拟，不会上传；“套餐与用量”只是本地开关，不涉及支付。

仓库：[happye/GameingCreatorAgent](https://github.com/happye/GameingCreatorAgent)
