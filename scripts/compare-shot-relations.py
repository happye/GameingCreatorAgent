"""S01 diagnostic only. Compare where evidence can be joined, without changing the editor."""

import re
import runpy
import sys
from collections import Counter
from pathlib import Path
from tempfile import mkdtemp

from gamingcreator.application.observation_assertions import clauses, denied


def script(name):
    return runpy.run_path(str(Path(__file__).with_name(name + ".py")))


verified = script("review-shot-drafts")["verified"]
lib = script("probe-shot-library")
flag = script("compare-shot-negation")["Scoped"]("local")
ACTOR = r"角色|玩家|少女|女孩|男孩|人物|女性|男性|主角"
JUMP = r"跳跃|跳起|起跳|跳上|跃起|跃上|跳至|腾空"
UP = r"更高|向上|上升|上方|跳上|跃上|高处|上跳"
SURFACE = r"平台|方块|台阶|阶梯|踏板"
WALL = r"墙壁|墙面|外墙|立面|垂直面|沿墙|墙上"
RUN = r"奔跑|疾跑|跑动|向上跑|跑酷|移动"
RESULT = r"获得|拾取|收集到|得到|入手|解锁|奖励到账"
TARGET = r"敌人|敌方|对手|怪物|目标"
ATTACK = r"射击|开火|开枪|发射|攻击|击中|投掷"
RULES = [
    ("沿墙奔跑", r"立面奔跑|墙上奔跑|沿墙跑|垂直跑", {"主体": ACTOR, "表面": WALL, "动作": RUN}),
    ("平台跳跃", r"平台跳跃|跳上平台|跃上平台", {"主体": ACTOR, "表面": SURFACE, "动作": JUMP}),
    ("跳跃获物", r"跳跃.{0,8}(?:获得|收集|拾取)", {"主体": ACTOR, "动作": JUMP, "结果": RESULT}),
    ("角色攻击", r"攻击敌人|击中敌人", {"主体": ACTOR, "动作": ATTACK, "对象": TARGET}),
    (
        "抵消子弹",
        r"消除.{0,6}子弹|抵消.{0,6}子弹",
        {"对象": r"子弹|弹丸|飞弹", "结果": r"抵消|消除|拦截|消散"},
    ),
    ("收集奇想星", r"奇想星.{0,24}收集|收集.{0,8}奇想星", {"对象": "奇想星", "结果": RESULT}),
    (
        "获得奖励",
        r"获得.{0,6}奖励|探索奖励",
        {"对象": r"奖励|道具|星形|奇想星|物品|宝箱", "结果": RESULT},
    ),
]


def requests(text):
    if flag.search(text):
        return []
    found = []
    for label, trigger, slots in RULES:
        if not re.search(trigger, text):
            continue
        needs = dict(slots)
        if label == "平台跳跃" and re.search("高低差|向上|更高|上方|跳上|跃上", text):
            needs["方向"] = UP
        if label == "角色攻击" and "净化球" in text:
            needs["手段"] = "净化球"
        found.append((label, needs))
    return found


def evidence(group, needs):
    result = {}
    for clause in group:
        for key, pattern in needs.items():
            for m in re.finditer(pattern, clause):
                if not denied(clause, m.start(), m.end()):
                    result.setdefault(key, clause)
                    break
    return result


def directed(label, clause):
    # Stronger bound only for cases with an explicit grammatical subject or passive form.
    if re.search("没有|未见|未能|无法|未发生|未观察|并未|未向|不是|不曾|疑似", clause):
        return False
    if label in ("平台跳跃", "跳跃获物", "沿墙奔跑") and re.search(
        "敌人|小怪|另一|镜头切换|场景切换|怪物|小动物|向下跳|跳下|落下", clause
    ):
        return False
    if label == "角色攻击":
        if re.search(f"(?:{TARGET}).{{0,10}}(?:{ATTACK}).{{0,5}}(?:{ACTOR})", clause):
            return False
        return bool(
            re.search(
                f"(?:{ACTOR})[^被]{{0,8}}(?:瞄准|向|对着).{{0,8}}(?:{TARGET}).{{0,3}}(?:{ATTACK})",
                clause,
            )
            or re.search(f"(?:{ACTOR})(?!被)[^被]{{0,10}}(?:{ATTACK}).{{0,6}}(?:{TARGET})", clause)
            or re.search(f"(?:{TARGET})被(?:{ACTOR}).{{0,6}}(?:{ATTACK})", clause)
        )
    if label == "沿墙奔跑":
        return bool(
            re.search(
                f"(?:{ACTOR}).{{0,6}}(?:沿|在|贴着|顺着|踏上).{{0,6}}(?:{WALL}).{{0,8}}(?:{RUN})",
                clause,
            )
        )
    if label == "平台跳跃":
        return bool(re.search(f"(?:{ACTOR}).{{0,26}}(?:{JUMP})", clause))
    if label == "跳跃获物":
        return bool(re.search(f"(?:{ACTOR}).{{0,8}}(?:{JUMP}).{{0,12}}(?:{RESULT})", clause))
    if label == "抵消子弹":
        return bool(
            re.search(
                r"(抵消|消除|拦截).{0,8}(子弹|弹丸|飞弹)|(子弹|弹丸|飞弹).{0,6}(消散|被抵消|被拦截)",
                clause,
            )
        )
    return True


def bound_fact(label, fact):
    # Allow appearance clauses before a movement when no competing actor is mentioned.
    parts = clauses(fact)
    for i, c in enumerate(parts):
        if directed(label, c):
            yield [c]
        if label not in ("平台跳跃", "沿墙奔跑", "跳跃获物") or i == 0:
            continue
        prefix = "，".join(parts[:i])
        actors = list(re.finditer(ACTOR, prefix))
        if (
            len(actors) != 1
            or re.search(f"{TARGET}|另一|小怪|动物|两名|多人|两人|镜头切换|场景切换|{ACTOR}", c)
            or re.search("敌人|怪物|两名|多人|两人|镜头切换|场景切换|另一", prefix)
        ):
            continue
        subject = actors[0].group()
        if directed(label, subject + c):
            yield [parts[next(j for j, p in enumerate(parts[:i]) if re.search(ACTOR, p))], c]


def compare(label, needs, events):
    groups = [[c for f in e["facts"] for c in clauses(f)] for e in events if e["witness"]]
    flat = [c for g in groups for c in g]

    def best(pools):
        return max((evidence(g, needs) for g in pools), key=len, default={})

    slots = {
        "clip": evidence(flat, needs),
        "event": best(groups),
        "clause": best([[c] for c in flat]),
        "relation": best([[c] for c in flat if directed(label, c)]),
        "fact": best(
            [
                group
                for e in events
                if e["witness"]
                for f in e["facts"]
                for group in bound_fact(label, f)
            ]
        ),
    }
    return dict(
        label=label,
        needs=list(needs),
        proof=slots,
        missing={k: sorted(set(needs) - v.keys()) for k, v in slots.items()},
    )


def assess(text, events):
    return [compare(label, needs, events) for label, needs in requests(text)]


def main(scope, drafts):
    out = Path(mkdtemp(dir=scope, prefix="relations-"))
    print(out)
    data = verified(scope / "actions.json")
    d = verified(drafts / "drafts.json")
    assert data["drafts"] == lib["sha"](drafts / "drafts.json")
    legacy = []
    for x in data["legacy"]:
        checks = assess(x["text"], x["events"])
        if checks:
            legacy.append(dict(id=x["id"], text=x["text"], vote=x["vote"], checks=checks))
    for arm in ["clip", "event", "clause", "relation", "fact"]:
        print(
            arm,
            Counter((x["vote"], all(not c["missing"][arm] for c in x["checks"])) for x in legacy),
        )
    for x in legacy:
        print(
            x["id"],
            [(c["label"], [k for k, v in c["missing"].items() if not v]) for c in x["checks"]],
        )
    pools = script("replay-shot-choice")["verified"]("s01-pool")
    st = script("replay-shot-choice")["verified"]("s01-guard")
    assert d["pool"] == lib["sha"](scope.parent / "s01-pool.json")
    assert pools["input"] == lib["sha"](scope.parent / "s01-guard.json")
    rows = []
    for game, plan in d["games"].items():
        for i, line in enumerate(plan["lines"]):
            q = line["text"]
            if not requests(q):
                continue
            seen = set()
            options = []
            for mode in ("hybrid", "semantic"):
                (row,) = [
                    r
                    for r in st["rows"]
                    if r["kind"] == "draft"
                    and r["game"] == game
                    and r["mode"] == mode
                    and r["query"] == q
                ]
                for h in pools["results"][game + "-" + mode]["pool"][i]:
                    if h["event"] in seen:
                        continue
                    seen.add(h["event"])
                    c = row["checks"][h["rank"] - 1]
                    assert (
                        c["start"] <= h["frame"] < c["end"]
                        and c["source"] == h["clip"]["sourceSha256"]
                    )
                    options.append(
                        dict(
                            event=h["event"],
                            clip=h["clip"],
                            frame=h["frame"],
                            mode=mode,
                            rank=h["rank"],
                            checks=assess(q, [dict(witness=True, facts=c["facts"])]),
                        )
                    )
            chosen = line["B"]["pick"]
            rows.append(
                dict(
                    game=game,
                    line=i + 1,
                    text=q,
                    chosen=chosen and chosen["event"],
                    options=options,
                )
            )
            print(
                game,
                i + 1,
                len(options),
                [
                    sum(all(not c["missing"][arm] for c in opt["checks"]) for opt in options)
                    for arm in ("event", "clause", "relation", "fact")
                ],
            )
    lib["save"](
        out / "relations.json",
        dict(schemaVersion=1, source=lib["sha"](scope / "actions.json"), rows=rows, legacy=legacy),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
