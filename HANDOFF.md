# HANDOFF（覆盖快照）

## 最近一次会话（2026-12-16）· main

已合并 Studio 功能更新和本地开发 Harness 调整。合并未改验收结论、发行包、素材或费用记录。规则变更、复现和后续评估见[排查记录](docs/references/harness-review-2026-12-16.md)。

## 下次接手

- 产品按 [V3.1 执行总表](docs/exec-plans/studio-roadmap-v3.1.md) 的 B 至 G 组继续。当前结论见 [STATUS](STATUS.md)，按功能编号查[联通清单](docs/exec-plans/studio-feature-connection.md#b-review)与[离线看板](docs/progress/index.html)。默认脚本启动开发版。
- 审片优先看[关键句取景、节奏与字卡](docs/exec-plans/studio-roadmap-v3.1.md#native-review-correction)。P054 [按句找片与本机复看](docs/exec-plans/studio-feature-connection.md#script-visual-review)已接通，2B 实拍出现误判，默认仍手选。整片粗剪不代表语义选镜，首版须核对区间和旁白时钟。
- P014 长库热查询仍未到 0.5 秒目标，后续定位文本处理与向量加载。保持原精度，float32 曾改变近同分顺序。P015 [验收单](src/gamingcreator/ui/static/video-retrieval-acceptance.html) 可恢复半填记录，独立人工参考仍 0/8，开发样本不计入。
- P016–018 旧观察、引用版本和原件回查已有本地证据，未验真实模型带引文稿。P033 已核混音包与音轨时钟，商业剪辑器往返、P039 干净机、P053 跨版本多步恢复待验。P054 Linux Piper 仅内部试听。未获新增发送许可的补窗和《蓝色星原：旅谣》不自动续发。

## 验证断点

远端已记录时间查询、动作核对、已存静态观察、游戏知识及检索验收流程的定向浏览器验证。实际模型引用、真实补窗、平台实发和人工质量仍按各自证据判定。

最近完整检查于 2026-11-17 中止，中止前观察到失败。已有定向结果单独有效。仅在用户明确要求时全量或 Release。失败节点可用 `./scripts/quiet.ps1 retry <清单路径>`。保留 verify 清单原名以沿用警告即错误。旧清单如已截断，按原失败条件选对应测试函数。费用范围见 STATUS 和根规则。
