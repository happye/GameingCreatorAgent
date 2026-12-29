# 选镜与成片实验台账

[开发路线](shot-development-roadmap.md) · [验收协议](shot-acceptance-protocol.md) · [12 月 29 日原实验](shot-study-2026-12-29.md)

## 当前接续点

| 批次 | 已有证据 | 能做的下一步 | 仍缺什么 |
|---|---|---|---|
| R00 历史回执 | 本页离线复核完成 | 先固定开发版 A 的输入，再做 R01 | 两份独立判断，原片争议裁定 |
| R01 普通按稿 | 有旧入口返回记录，未复跑、未改排序 | 比对 13 次短句和三稿 86 行，输出首个失败步骤及候选 | 自动选段正确率未知 |
| V01 分组 | 已定位 54 个差异位置 | 用原图和已有描述检查遗漏与拆分 | 未核对语义，不改 9 张默认值 |
| 后续 | 尚未执行 | 按路线图依赖开展 | 无真实盲测、无新版三稿或双版验收结论 |

## R00 和 V01 · 2026-12-29 离线复核

起点 `6c8e96ba`，当前 main。同一份本机开发清单 `.cache/scratch/observations/retrieval95-dev-1.json` 的 SHA-256 与[原计划](shot-retrieval-95.md)一致。用下列只读命令核对已有输出，没有启动任何发图程序。历史 223 份请求、1,209 张次、估算 ¥0.77890280，未核账。固定 47 对中 28 对三轮一致。普通按稿三个 plain 文件分别有 28、35、23 个结果位，非空均为 0。片源范围见原实验，不能当作自动导演准确率。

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
