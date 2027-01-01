"""Test whether one observed event supports the requested condition and outcome together."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

p = runpy.run_path(str(Path(__file__).with_name("probe-shot-handoff-intent.py")))
s = p["s"]
read, sha, save = s["read"], s["sha"], s["s"]["lib"]["save"]
PROMPT = """审核游戏镜头。每条给出口播要求和单个镜头文字记录。只用该条文字，必须同时看见口播所需条件、正确对象、已发生的结果，而且前后属于同一件事，才可判1。要求更高分时，超过对手或刷新自己的分数均可。只显示可领取、不同对象、顺序相反、条件没达成、没看清、猜测均判0。输出JSON数组，每条是[编号,0或1,"原文证据"]，按输入顺序编号从0开始，1时摘录镜头记录中的一段连续文字，0时填空字符串。不要解释。"""
CLAIMS = {
    "A": ("nikki", 28, "装扮比拼拿到更高分"),
    "B": ("nikki", 27, "按评级领取奖励"),
    "C": ("town", 7, "跳跃拿到材料或装扮"),
    "D": ("town", 12, "养成达到阶段后领到奖励"),
}
CASES = """A|1|装扮比拼结算亮出双方得分，我方九十二分，对手八十五分。
A|1|穿搭对决换上新裙再战，结算字幕显示「刷新纪录，最高分升至980」。
A|0|装扮比拼开始前，试衣间提示换上这双鞋预计能多拿八分。
A|0|换装后角色战力从三百升到四百，穿搭赛入口仍未打开。
A|0|装扮比拼结算显示对手九十分，我方八十分，字幕写着「惜败」。
A|0|穿搭对决结束，我方排名上升两位，画面没有显示双方分数。
B|1|结算评为三星，点开三星奖励箱，弹窗显示「已获得金币×50」。
B|1|本局获评甲等，点下对应档位的领奖按钮，甲等奖品丝带到账。
B|0|关卡拿到五星评级，五星宝箱下方显示「可领取」，随后切回大厅。
B|0|结算画面显示评级为甲，玩家打开签到页领取了当天的金币。
B|0|活动按排行榜名次发奖，玩家收下第三名奖品，旁边显示角色等级。
B|0|本局评为两星，点击三星奖励时弹出「尚未达到领取条件」。
C|1|角色跳起碰到悬空的棉花团，材料栏随即显示「棉花＋1」。
C|1|小人纵身跃上高台拾起发饰，屏幕弹出「新装扮，蝴蝶结」。
C|0|角色跳过断桥捡到一枚金币，远处平台上还能看到布料。
C|0|小人起跳去够空中的丝线，擦边落下，丝线仍悬在原处。
C|0|玩家在商店买下兔耳头饰，穿戴后角色原地跳了两下。
C|0|角色一路平跑拾取染料，随后跳过障碍，落地时没有拾取物。
D|1|宠物培养进度升到第三阶段，点击阶段宝箱后弹出「获得饲料×5」。
D|1|幼苗培育至开花期，点收成长礼，字幕显示「花期奖励已到账」。
D|0|伙伴养成升到第二阶段，成长奖励旁亮起「领取」，画面到此结束。
D|0|角色培养还差十点经验才满级，玩家领走了每日登录礼包。
D|0|玩家打完第三阶段的首领战，领到通关宝箱，宠物经验条没有变化。
D|0|宠物进阶成功后点击成长礼，弹窗提示「背包已满，领取失败」。"""


def prepare(root):
    out = Path(mkdtemp(dir=root, prefix="relation-award-"))
    guard = s["s"]["alloc"]["verified"]("s01-guard")
    plans = read(root / "drafts.json")["games"]
    rows = []
    for line in CASES.splitlines():
        key, label, obs = line.split("|")
        rows.append(dict(key=key, positive=bool(int(label)), obs=obs))
    for key, (game, index, _claim) in CLAIMS.items():
        query = plans[game]["lines"][index - 1]["text"]
        assert "获得" in query
        group = {}
        for r in guard["rows"]:
            if (r["game"], r["kind"], r["query"]) != (game, "draft", query):
                continue
            for rank, t in enumerate(r["checks"], 1):
                ref = (t["source"], t["start"], t["end"], tuple(t["facts"]))
                row = group.setdefault(
                    ref,
                    dict(key=key, query=query, obs=" ".join(t["facts"]), event=ref[:3], hits=[]),
                )
                row["hits"].append(
                    dict(mode=r["mode"], rank=rank, clear=not t["hold"] and not t["missing"])
                )
        rows.extend(group.values())
    texts = ["要求 " + CLAIMS[x["key"]][2] + "。镜头记录 " + x["obs"] for x in rows]
    save(
        out / "sentences.json",
        dict(
            schemaVersion=1,
            guard=sha(root.parent / "s01-guard.json"),
            draft=sha(root / "drafts.json"),
            rows=rows,
            texts=texts,
        ),
    )
    print(out, len(rows), flush=True)
    return out


if __name__ == "__main__":
    root = Path(sys.argv[1])
    if root.name.startswith("drafts-"):
        root = prepare(root)
    binary = "--binary" in sys.argv
    args = [a for a in sys.argv[3:] if not a.startswith("--")]
    template = (
        PROMPT.split("输出JSON")[0] + "输出JSON数组，每条只写0或1，按输入顺序。不要解释。"
        if binary
        else PROMPT
    )
    grouping = (
        "single" if "--single" in sys.argv else "reverse" if "--reverse" in sys.argv else "default"
    )
    p["run"](
        Path(args[0]) if args else root,
        sys.argv[2],
        [root],
        template,
        binary,
        grouping,
        numbered="--no-index" not in sys.argv,
    )
