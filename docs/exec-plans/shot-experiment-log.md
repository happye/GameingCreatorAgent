# 选镜与成片实验台账

[开发路线](shot-development-roadmap.md) · [验收协议](shot-acceptance-protocol.md) · [12 月 29 日原实验](../archive/shot-study-2026-12-29.md)

## 当前接续点

| 批次 | 已有证据 | 能做的下一步 | 仍缺什么 |
|---|---|---|---|
| R00 历史回执 | 223 份历史回执已核 | 基线已固定 | 两份独立判断，原片争议裁定 |
| R01 普通按稿 | 99 次完成，诊断开关与旧版一致 | 已作为 R02 对照 | 正确事件排名待人评 |
| R02 召回 | 七路回放、单片源对照和复盘页完成 | R03 查描述遗漏 | 旧位置不能代替真值 |
| V01 分组 | 180 张原图哈希、两路 OCR 及分歧页完成 | 先按事件核实两向差异 | 不凭记录条数更换组长 |

## R02 · 2026-12-29 · 离线开发完成，质量待核

[脚本](../../scripts/compare-shot-recall.py)提交 2453a179。沿用 R01 的 99 次输入和对应片源，原入口 A 全部止于首短语。另在七条时间线的 284 个事件上回放有对应片源的 12 题，再将 35 句暖暖稿限定到暖暖录像重跑。13 次短句里有重复题，与 12 题重合，不能相加。未联网调用模型，未改正式选镜、草稿或验收状态。

表中字母仅为脚本标识。前三列为稿件至少有一个候选的行数。短句和七时间线两列分别列首位 / 前十覆盖旧位置的题次，要求源哈希相同且历史时刻落在左闭右开区间。末列为暖暖稿混搜时首位来自 Atom 的行数。没有候选也不算跨游戏。

| 方法 | 小镇 /23 | Atom /28 | 暖暖混搜 /35 | 合计 /86 | 短句 /13 | 七时间线 /12 | 只搜暖暖 /35 | 跨游戏首位 /35 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| B 分句关键词 |19|24|28|71|6 / 8|5 / 8|20|20|
| C 整句关键词 |19|24|28|71|6 / 8|5 / 8|20|19|
| D 整句 E5 |22|27|33|82|8 / 10|8 / 9|29|17|
| E 整句混合 |19|25|28|72|7 / 10|7 / 10|20|16|
| F 分句混合 |19|25|28|72|7 / 10|7 / 10|20|16|
| G 语义拆分混合 |19|23|28|70|8 / 10|6 / 10|20|16|
| H 整句加语义拆分混合 |19|25|28|72|9 / 10|7 / 10|20|14|

B、F 按标点分句并去口播引导词。G 另按方位、并列、动作与结果规则切分，H 加回原句。规则命中否定或次序约束时保留原句。各子查询走现有检索，每路取前十，按事件去重，累加 1/(60+名次)，同分按首次出现顺序。E5 为本机 Xenova/multilingual-e5-small，完整向量身份、时间线 ID、逐句切分、事实与排名见 JSON。只测候选，未执行裁片、重叠排除或解码复核。

- 七时间线 E 对 C 前十多 2 题，首位多 2 题。D 比 E 首位多 1 题，前十少 1 题。粉色爱心角色 D 漏掉，E 排第三。冰晶平台、紫色房子七路都未覆盖旧位置。
- “钻进岩缝获得奇想星”在 E、G、H 分列第一、第四、第一。“码头上钓鱼收竿”则为第一、第三、第三。H 在原片源短句领先，扩大素材后与 E 持平。拆分只留作备选。
- R03 固定 E 为主对照、D 作平行对照。先限定游戏，再逐项加 OCR、对白、别名。先查漏题在原片与描述里各有什么，跨游戏命中不得填空。旧位置结果不能判定前十提高 5 个百分点、首位不降或 J2 通过。86 行尚无独立答案，按[协议](shot-acceptance-protocol.md)盲评后再判，开发继续。

本机先加载 `. ./scripts/env.ps1`，保留 `.cache/scratch/shot95/` 的 cases.json、三份 R01 JSON、项目数据库与模型，再运行 `python -B scripts/compare-shot-recall.py`。同目录 R02.html 供盲评后逐句复盘。r02.json 的 SHA-256 为 `eb02cadb4f16cad005523186a575cf2b0abbb212eb060164ae9d2751c67d8726`。C、D、E 共 36 组前十的来源、起止与顺序均与 workbench 历史文件相符。定向测试 2 passed，日志 pytest-20261229-231109.log，沿用 cache_dir 警告。未跑全量。

## R01 · 2026-12-29 · 开发节点完成

提交 **f54df604**。以 [普通按稿的 findAll](../../src/gamingcreator/ui/static/studio/script-first.js) 为入口，在本机 Edge 用同一批已完成分析分别不传和传入第五参数空数组。两次返回完整对象一致，选段与原 plain 文件一致。每行保存原文和首短语、总事件数、实际遍历和未检查数、冲突、正向命中、可回放、证据、重叠、读帧、耗时、首选及结果。首次可用即停，未检查不算失败。诊断只存在调用方数组，不写回草稿。

| 原输入 | 短句 + 稿件行 | 每行实际检查事件 | 总检查 | 通过短语 |
|---|---:|---:|---:|---:|
| 心动小镇 | 4 + 23 | 44 | 1,188 | 0 |
| Atom | 5 + 28 | 116 | 3,828 | 0 |
| Test 04 暖暖稿 | 4 + 35 | 67 | 2,613 | 0 |

本机复现用 `python -B .cache/scratch/shot95/r01.py`，输出同目录 r01-town、r01-atom、r01-test04 三份 JSON。保留原实验的片源差异，Test 04 含 Atom。99 次都属于 noPhrase，无否定冲突，未进入区间、重叠或解码判断。7,629 是事件检查次数，不能当独立样本数。例句“你可以学习园艺、培养自己的烹饪技术”只查“你可以学习园艺”。当前证据只能定位入口损失，尚不知道每句话是否有正确画面。下一步 R02 保留首动作和否定检查，分开召回园艺与烹饪的候选。开发旁路先报候选覆盖，再看独立真值，不把返回非空算正确。

定向浏览器验证覆盖诊断一致、成功、未检查、重叠、否定、仅名词和完整动作，4 passed。日志 `.cache/test-logs/pytest-20261229-225429.log`，pytest 提示 cache_dir 配置警告。未跑全量。

## V01 · 2026-12-29 · 图片与数字离线复核

在项目环境执行 `python -B scripts/review-shot-groups.py`，使用原任务清单校验每张图片的 SHA-256 及编号，读取 5/9 两组的观察，生成本机 `.cache/scratch/shot95/V01.html`。可看全 180 张或筛出 54 个分歧。Windows OCR 使用 en-US 和 zh-Hans-CN，360 份读取完成，失败 0。没有外发、新模型费或账本变更。

按每帧任一 OCR 行出现的至少两位整数或小数与对应描述取交集，5 张组有 7 帧重合，9 张组 6 帧。差异如下。OCR 本身会误读，多帧文字可能属于相邻时刻，不能当准确率或冷启动费用。

- 8fe5041 在 5.000 秒、5.500 秒分别有 11.59 和 11.34 只被 5 张组与 OCR 共同提及。aa2e576 在 7.046 秒有 65 和 64 只被 9 张组与 OCR 共同提及。
- 文字对照中 005ca06 第 8 帧宠物跃起只在 5 张组明确提及。78cb4df 第 7 帧两组对猫探出还是退回有差异。aa2e576 第 30 帧都提到奇想星 ×1。要按原片动作判断，不能用单列数量给分。
- 决定保留现行组长。先用四段原片独立标完整事件，核实动作方向、归属和文字，再对照分组。该页含机器意见，不能拿来预先建立盲测答案。Edge 已实测加载全部 180 张图、筛出 54 项，原始证据文件保持只读。旧素材窗口只覆盖开头，不能外推整场战斗。

## R00 和 V01 · 2026-12-29 离线复核

起点 `6c8e96ba`，当前 main。同一份本机开发清单 `.cache/scratch/observations/retrieval95-dev-1.json` 的 SHA-256 与[原计划](../archive/shot-retrieval-95.md)一致。用下列只读命令核对已有输出，没有启动任何发图程序。历史 223 份请求、1,209 张次、估算 ¥0.77890280，未核账。固定 47 对中 28 对三轮一致。普通按稿三个 plain 文件分别有 28、35、23 个结果位，非空均为 0。片源范围见原实验，不能当作自动导演准确率。

~~~powershell
. ./scripts/env.ps1
python -B scripts/score-shot-study.py .cache/scratch/shot95
Get-FileHash .cache/scratch/observations/retrieval95-dev-1.json
Get-ChildItem .cache/scratch/shot95/plain-*.json | ForEach-Object {
    $row = Get-Content $_ -Raw | ConvertFrom-Json
    "$($_.Name) $($row.singles.Count) $($row.selected.Count) $(@($row.selected | Where-Object {$_}).Count)"
}
~~~

两人各自导出后，在上面的计分命令末尾加 `--reviews 甲文件路径 乙文件路径`。先查漏评、分歧和两人同判直接匹配，再裁定。脚本不会自动生成真值。不要运行实验目录里的网络脚本。

### 新发现 1　语句变化与证据变化可以分开量

三轮 99 张图，忽略描述和排序，对每条记录只比较引用帧的完整集合，每轮内部去重。共 69 种集合，53 种三轮都出现、3 种出现两轮、13 种只出现一轮。单帧有 42 个不同位置，33 个三轮都被单列。此前整批没有一次完全相同。两者可以同时成立。相同引用也可能写错动作，不能换算成识图准确率。

### 新发现 2　5 张与 9 张组有 54 个单帧分歧位置

四个来源各连续 45 张，均无重叠。两方案引用的是同一批 180 张图。5 张组单列 83 个位置，9 张组 65 个，共同单列 47 个。只在前者单列的 36 个中，16 个在后者的多帧记录里横跨了 5 张分界。反过来 18 个中有 11 个横跨 9 张分界。**净增 18 条掩盖了双向变化。** 27/54 涉及另一方案跨界，不能据此断定由切组造成。两方案都漏掉的内容不在这 54 个位置里。

下表用 run 前七位定位原任务，数字是证据图从 0 开始的序号，不是秒数。星号表示上述跨界。正式核对按完整证据 ID 与源时钟回查。

| 来源 | 只在 5 张组单列 | 只在 9 张组单列 |
|---|---|---|
| 005ca06 | `3* 4* 8* 22 23 28 29 39* 40* 43 44` | `33 35*` |
| 78cb4df | `10 11 12 13 14 27 28 29 34* 42 43` | `6 7 8* 9* 36*` |
| 8fe5041 | `4* 5* 9* 10* 11* 13 14 34* 39*` | `16* 17* 26` |
| aa2e576 | `24* 25* 30* 32 39` | `7 8* 9* 11 12 16* 17* 26*` |

先独立标四段原片所有目标事件，再看两种匿名描述。逐位置记录独立事实新增、原事实拆分、描述相反、同义改写或不足裁定。按事件合并相邻位置，用全段真值做召回分母。首个经济决策是用完已付证据后再决定是否值得验证重叠和按镜头分组。

<details>
<summary>复算代码，仅适用于这批旧数据的目录和帧编号</summary>

~~~powershell
. ./scripts/env.ps1
@'
from pathlib import Path
from collections import Counter
import json
root = Path(".cache/scratch/shot95")
def sets(pattern):
    rows = [e for p in sorted(root.glob(pattern + "*.events.json"))
            for e in json.loads(p.read_bytes())]
    refs = [frozenset(e["evidence_ids"]) for e in rows]
    assert refs and all(refs)
    return set(refs), {next(iter(x)) for x in refs if len(x) == 1}, set.union(*(set(x) for x in refs))
for patterns in (("deepseek11/", "deepseek-groups/rep2-", "deepseek-groups/rep3-"),
                 ("deepseek-groups/g3-", "deepseek-groups/g5-", "deepseek-groups/g9-")):
    groups, singles, frames = zip(*(sets(p) for p in patterns))
    print("frames", list(map(len, frames)), "single", list(map(len, singles)))
    for values in (groups, singles):
        print("unique",list(map(len, values)), "frequency",dict(Counter(Counter(x for v in values for x in v).values())))

five, nine = [sets("deepseek-groups/g" + n + "-") for n in ("5", "9")]
assert five[2] == nine[2] and len(five[2]) == 180
for small, other, size in ((five, nine, 5), (nine, five, 9)):
    extra = small[1] - other[1]
    cross = [x for x in other[0] if len({int(i.split(":")[-1])//size for i in x}) > 1]
    assert all(0 <= int(i.split(":")[-1]) < 45 for i in small[2])
    print(size, len(extra), "cross", sum(any(i in x for x in cross) for i in extra))
    for run in sorted({i.split(":")[0] for i in small[2]}):
        print(run[:7], " ".join(str(int(i.split(":")[-1])) + ("*" if any(i in x for x in cross) else "")
              for i in sorted(extra) if i.split(":")[0] == run))
'@ | python -B -
~~~

</details>

## 后续每轮复制下表，追加结果

| 项目 | 开跑前填左半，完成后补结果 |
|---|---|
| 实验号、负责人、日期、提交、协议版本 | 待填 |
| 要改变的一个因素、对照、假设、停止条件 | 待填 |
| 样本划分、清单哈希、覆盖缺口、答案版本、游戏和原录制会话 | 待填 |
| 模型与配置身份、缓存状态、发送范围、最多请求和封顶费用、取消与恢复 | 待填 |
| 入口、复现命令、基线和候选产物位置及摘要 | 待填 |
| 主指标分子/分母、配对得失、分组区间、最差组、缺失及原因 | 待填 |
| 每分钟费用、失败开销、冷热时间、主动时间、首预览、峰值资源 | 待填 |
| 逐题反例、两份判断、仲裁、误换和未解风险 | 待填 |
| 采用／限场景／保留对照／证据不足，开关与回退，下一步 | 待填 |

只提交脱敏摘要、版本与复现方法。逐题导出、录音录像、模型回复、费用回执按项目原位置和权限保存，引用既有凭据，不覆写。缓存目录内的材料须按活跃实验保留。
