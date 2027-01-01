"""Local decision probe over spoken quantity paraphrases with two available pickup transitions."""

import random
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

p = runpy.run_path(str(Path(__file__).with_name("probe-shot-handoff-intent.py")))
s = p["s"]
CASES = """any|又捡到一颗奇想星。
any|好，这颗奇想星到手了。
any|看，奇想星加一。
any|这回拿到了一颗奇想星。
any|咱们又多了一颗奇想星。
65|这颗奇想星一拿，正好六十五颗。
65|刚才还是64颗奇想星，捡完这颗就65了。
65|第六十五颗奇想星，到手！
65|又捡了一颗，奇想星总数到65了。
65|算上刚拿的这颗，咱们有六十五颗奇想星了。
66|第66颗奇想星，拿到了。
66|奇想星从六十五颗涨到六十六颗了。
66|捡完这颗奇想星，一共就有66颗了。
66|刚才数到六十五，这颗奇想星就是第六十六颗。
66|又一颗奇想星入手，凑齐六十六颗了。
no|这一下就拿了65颗奇想星。
no|我一次捡了六十六颗奇想星。
no|这回捡了两颗奇想星，一共66颗。
no|奇想星从65颗掉回64颗了。
no|用掉一颗奇想星，还剩六十五颗。
no|这颗奇想星我没捡到。
no|奇想星一颗都没加，还是66颗。
no|先别拿这颗奇想星。
no|等捡到第六十五颗奇想星再说。
no|差一颗奇想星就到66了，咱们接着找。
no|刚捡到一颗钻石，总共65颗了。
no|第六十六枚金币到手了。
no|这颗奇想星拿完，一共64颗。
no|又捡了一颗奇想星，现在有六十七颗了。
no|这已经是我拿到的第六百六十颗奇想星了。"""
PROMPT = """你在为游戏口播选画面。素材只包含两种拾取奇想星的情况：这次拿到一颗，计数64变65；这次拿到一颗，计数65变66。判断每条口播需要的结果，数字可为中文。0表示两种都不合适或证据不足，1表示明确拿到一颗奇想星但不限定总数，65表示总数到了65或第65颗，66表示总数到了66或第66颗。请区分这次增量与累计数。带其他条件、物品不同、假设、否定、没发生、倒扣或总数不对均为0。只输出依次对应的JSON数字数组。"""


EXTRA = """any|好，又拿到一颗奇想星。
any|这颗奇想星到手了。
any|瞧，奇想星又多了一颗。
any|奇想星加一，收下了。
any|这下咱们就多了颗奇想星。
any|刚才那一下，拿了1颗奇想星。
any|这一颗奇想星，算是拿到了。
any|看计数，奇想星往上跳了一格。
65|算上这颗，奇想星一共六十五颗了。
65|第65颗奇想星，到手！
65|刚才还是六十四，拿完这颗奇想星就六十五了。
65|这颗一收，奇想星总数到了65。
66|这就是咱们拿到的第六十六颗奇想星。
66|奇想星从65颗涨到66颗了。
66|加上刚拿的这颗，手里就有六十六颗奇想星了。
66|瞧，奇想星这回凑到66颗了。
no|这一下就拿了65颗奇想星。
no|奇想星一口气加了六十六颗。
no|这颗奇想星值65分。
no|拿完奇想星，分数跳到六十六了。
no|这颗奇想星没拿到，白跑了。
no|奇想星还是65颗，压根儿没涨。
no|差一颗就能拿到这关的全部奇想星了。
no|这关的第六十五颗奇想星也到手了。
no|这是今天拿到的第66颗奇想星。
no|这颗奇想星咱们拿了两次才拿到。
no|捡完这颗奇想星，隐藏关就开了。
no|咱们用了六十五秒才拿到这颗奇想星。
no|第66关的奇想星，拿下！
no|这颗拿完，奇想星收集进度就到65%了。
no|还得再拿六十六颗奇想星才能换套装。
no|刚才那颗到底算没算进去？"""


def prepare(source, extra=False):
    data = s["read"](source / "study.json")
    assert set(t["observableFacts"][0] for t in data["source"]["view"]["timeline"]) == {
        "获得奇想星，计数从64变成65",
        "获得奇想星，计数从65变成66",
    }
    rows = [x.split("|", 1) for x in (EXTRA if extra else CASES).splitlines()]
    random.Random(713).shuffle(rows)
    out = Path(mkdtemp(dir=source, prefix="relation-spoken-"))
    print(out, flush=True)
    save = s["s"]["lib"]["save"]
    save(
        out / "sentences.json",
        dict(schemaVersion=1, source=s["sha"](source / "study.json"), texts=[x[1] for x in rows]),
    )
    save(
        out / "labels.json",
        dict(schemaVersion=1, input=s["sha"](out / "sentences.json"), labels=[x[0] for x in rows]),
    )
    return out


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    if folder.name.startswith("studio-"):
        folder = prepare(folder, "--extra" in sys.argv)
    p["run"](
        Path(sys.argv[3]) if len(sys.argv) > 3 and not sys.argv[3].startswith("--") else folder,
        "4b",
        [folder],
        template=PROMPT,
        binary=True,
        grouping=sys.argv[2],
        numbered=False,
        value_rule='("0" | "1" | "65" | "66")',
    )
