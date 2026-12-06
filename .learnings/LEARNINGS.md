# Live pitfalls (≤15 entries, ≤3 lines each)

Rules for this file:
- Add an entry only when a problem recurs, and only if no script, test or lint rule can prevent it. When it happens a second time, turn it into a mechanism and delete the entry here.
- The full October log (28 errors, 7 learnings) is archived in `docs/archive/history/learnings-2026-10/`.

## Windows and tools

1. **PowerShell double-quoted strings eat backticks.** `` `a `` `` `f `` `` `t `` become control characters; this broke `agent-workflow.md` and 11 other files. Write files with the editor tool, a single-quoted here-string, or Python. CI rejects control characters in docs.
2. **Native stderr under `$ErrorActionPreference='Stop'`.** In Windows PowerShell 5.1, redirecting a native tool's stderr (`2>$null`, `*>`) turns normal output into a terminating error. Redirect inside `cmd /c "... 2>nul"`, or run scripts as `powershell -File script.ps1 > log 2>&1`.
3. **Folders owned by the Codex sandbox account cannot be deleted** by the main user (WinError 5). Do not reuse them; skip them silently. Only the owner, with admin rights, may take ownership of those exact folders. Never reset ACLs on all of `.cache`.
4. **Junctions.** Before deleting a worktree, remove its `.tools` junction. Delete trees with `cmd /c rmdir /s /q`, which does not follow junctions.
5. **Environment.** Dot-source `./scripts/env.ps1` and run from the repo root; otherwise browser tests fail on missing Chromium and static-file tests fail on relative paths. Push through Clash `127.0.0.1:7890` with HTTP/1.1.

## Editing discipline

6. **Read before patching.** 18 October incidents came from guessed paths, anchors or file names. Open the file, or `rg` for the exact text, before editing; never patch from memory.
7. **Run the format, lint and type gates before committing.** On 2026-11-01, minute-by-minute commits left 27 unformatted files, 6 mypy errors and one red test on `main`. `test-affected.ps1` plus `ruff`/`mypy` take about 2 minutes.

## Product truths (verified the hard way)

8. A keyword hit is not an action; read the whole observation text before counting a candidate.
9. Several frames in one window are not multi-frame evidence for a candidate action; temporal claims need ordered evidence.
10. An object held in close-up is not a character; check actor/part bindings.
11. When real-footage retrieval misses, check what the database actually contains before tuning ranking.
12. Strict rejection of identical start/end clocks is correct. Do not relax the parser or pay again for the same frozen prompt.
13. The long Zhongkui run is finished (269 succeeded, 3 rejected). Do not rerun its launchers.

14. **角色重复先核客户端导入记录。** 2026-11-04确认gc-*来自Codex external_agent_config_imports的Claude SUBAGENTS迁移，不凭文件出现就归因模型/提示词；不转换角色，gitignore不能阻止再次导入。

15. **共享venv不改变editable install目标。** 子工作树跑测试必须显式设置PYTHONPATH为自己的src；否则共享.venv会导入主树源码，不能把误跑结果当该树验证。
    `env.ps1`/`test-affected.ps1`也会重设路径；在加载env后再设工作树src，并核对实际导入位置。受影响脚本无法保留该路径时，按其选出的同一清单直接运行pytest，明确记录此差异。

16. **生产 CSP 保持开启。** 2026-11-07真实工作台诊断中，Playwright的字符串 `wait_for_function` 触发unsafe-eval拒绝；改用locator断言等待和CDP函数体读取，不能关闭应用CSP来让诊断通过。测试端口需独占绑定，同一工作树pytest严格串行。

17. **Playwright同步fixture仍运行事件循环。** 测试内不要直接调用内部使用asyncio.run的CreationJobs.edit；通过实际HTTP读取。不能用threading.Event.wait等待依赖route回调的事件，会阻断Playwright分发；用页面/locator的异步等待让事件循环前进。重载测试的localStorage种子仅在key不存在时写入，否则每次reload会覆盖用户刚保存的版本，制造假回归。

18. **交付优先，不主动全量。** 2026-11-17用户明确取消完整检查，要求计划内功能落地并串联真实创作流程；后续只针对实际阻碍做必要的小范围核对，完整/Release检查须用户明确要求。保留失败及中断记录，不以收口或必须全绿为由重跑，不把定向通过冒充完整通过。此决定取代2026-11-09的低频批次全量安排。

19. **完成态子任务用followup_task续派。** send_message只传递消息，不唤醒已完成的子代理。需要其继续修改时先看状态，直接followup_task；不要连续发消息后等待并未启动的工作。2026-11-17的提示函数拆分与合同口径收口用此方式完成。

20. **实况去重复需要路径延续依据。** 《代号 Atom》的「继续向前跑动」同时出现新角色。可以把「继续沿同一路径移动」作为候选依据，保留仅凭动作词无法判断的片段。验证原声时把成片采样点映射回原片，比较波形而非只检查有音轨。

21. **月度额度按受理时间核对。** 本机准备可能在时长探测中跨 UTC 月末。先探测，再在同一账本锁内按受理月核对额度、去重和写入。项目统计出错时仍保留可用的本机套餐状态。

22. **工作台入口的验收走实际窗口。** 项目、素材选择要从默认启动端口用真实浏览器跑到下一页，覆盖已有项目和新项目。区分本地文件落盘与浏览器下载结果，浏览器端取消单独记录。拖动进度核对画面的实际时间，原片源时间以整数微秒传入。

## 2026-12-05 Studio 用户验收

- 原片预览轨覆盖完整录制区间。分析轨表示有分析证据的局部区间，分别按源时钟验到首尾和重叠。
- 需求解析回填的每个字段应有可见入口。改写待解析文字时保留上次结果，等待显式重解析。
- 策划和成片的验证分别核对任务标识、用户选用操作和实际渲染。替代保存目标的浏览器自动化覆盖 ZIP 读取和写盘，不覆盖原生选址弹窗。

## 2026-12-06 原片与账本隔离复验

复制 SQLite 项目和证据只能隔离项目文件。模拟分析发送或实拍导入也要把工作区级用量写入隔离路径。补窗复验应在服务实际使用的 `analysis_runtime` 安装模拟 Provider，验证共享用量账本和父版收费记录的校验值。
