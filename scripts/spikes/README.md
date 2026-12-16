# Agent-architecture validation spikes (2026-12-11)

These offline experiments exercise the production rule parser, revision validator,
embedding cache and brief parser. Model calls use scripted fakes. The results cover only
the scenarios measured. See [the follow-up review](../../docs/exec-plans/studio-review-v3.1.md)
for counterexamples and the limits of these measurements.

Run from the repo root after `. ./scripts/env.ps1`:

| Spike | Command | Question | Evidence file |
|---|---|---|---|
| E1 | `python -B scripts/spikes/e1_fast_path.py` | Can the existing rule parser be the deterministic fast path without ever making a wrong edit? | `docs/exec-plans/evidence/spike-e1-fast-path.json` |
| E2 | `python -B scripts/spikes/e2_agent_runtime.py` | Does a small task/step/effect kernel with mandate, outbox and state-over-action survive crashes without double paid calls? | `.../spike-e2-recovery-v31.json` |
| E4 | `python -B scripts/spikes/e4_vector_scale.py` | Where does today's per-document JSON embedding cache stop scaling, and is a float32 matrix enough before an ANN/vector DB? | `.../spike-e4-vector-scale.json` |
| E5 | `python -B scripts/spikes/e5_mcp_bridge.py` | Can read-only project tools be exposed over MCP stdio with the same results as in-process calls? | `.../spike-e5-mcp-bridge.json` |

E3 (state-over-action final-state validation) is folded into E2: `proposal.submit` sends the
whole final clip list and the real `build_revision` validates it.

Limits: the E1 corpus and its labels were written by the agent, so E1 is engineering evidence,
not user acceptance. E2 uses a fixture EDL and a fake vision provider. E4 uses random unit
vectors (ranking quality is not measured, only cost). None of these flips `passes` or any
delivery status.

## E2 monitor

在仓库根目录加载 `. ./scripts/env.ps1` 后运行 `python -B scripts/spikes/e2_monitor.py`，打开 [本机演练页](http://127.0.0.1:8802/)。如端口已占用，传 `--port` 并使用启动时显示的地址。

选择场景后点「重新演练」，每次点击「执行下一步」推进一项。正常演练只读五个模拟镜头，跳过观察发送，沿用真实剪辑校验器核对草稿。第四步可看到第 5 段的 41–42 秒在第 2 镜以 0.5 倍速播放。取消并刷新后可查看草稿。父版本冲突与额度不足都应停在 2/4。费用未知场景仅调用一次本机假服务，模拟发送后中断，保留模拟预留 ¥0.0084。

每次重新演练创建独立模拟项目。历史记录只读，切回「当前」可继续操作。关闭进程后重开可恢复，数据存于 `.cache/spikes/e2-monitor/`，清除这份演练缓存会失去演练历史。此入口独立于 Studio 的正式任务与账本。

## E2: read-only saved crosscut

在已有 FFmpeg 和 Chromium 的开发环境运行
`python -B -m pytest -q tests/test_e2_saved_director_browser.py`。
测试页单独加载 `e2_saved_director.js`，不会在 Studio 注册路由。用真实 SQLite 和既有剪辑服务对同一句「保留开头旁白，把失败和最后一次成功交叉剪在一起，第二段短两秒」试两次：

- 首尾均有图：本机脚本规划器读取检查结果，选择复核，再根据核对摘要请求只读预览。第 2 镜换到 13.500–14.500 秒。
- 只裁掉尾镜 6 秒处的证据图，事件和文字不变：规划器看到尾镜区间内图片数为 0 后选停止，不请求预览。

每轮规划器只返回工具名，至多三轮。这里只验证按真实工具返回值分支，不会应用、保存提案或外发；测试中的画面描述与规划器均为夹具，不证明真实模型理解能力、节省工时或生产导演已上线。

<a id="e4-retrieval"></a>

## E4 retrieval checks

From the repository root with the isolated environment loaded, run
`python -B scripts/spikes/e4_timeline_scale.py --sizes 1000,20000 --repeats 5`
and `python -B scripts/spikes/e4_rank_equivalence.py`. Both accept `--output FILE`.
Compare document and candidate hashes using the same script and Python environment
on each revision. The first probe uses loaded synthetic timelines and frozen vectors.
The second isolates scoring, filtering and sorting. A rank mismatch disqualifies
that precision even when the score delta is small. [Measurements](../../docs/exec-plans/evidence/e4-retrieval-20261214.json).

Against 43e839a on Linux, interleaving the same 20k-event / 5k-transcript fixture
(ABBA × 3) reduced median hybrid search from 533.904 to 348.762 ms with identical
candidate hashes for tuple vectors, as returned on a Studio passage-cache miss;
this does not measure a speedup for cached packed vectors or end-to-end Studio searches.
