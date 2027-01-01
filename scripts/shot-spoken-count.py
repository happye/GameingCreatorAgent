"""Development screen for an acquired item count versus a displayed running total."""

import re
import runpy
from pathlib import Path

from gamingcreator.application.observation_assertions import denied

q = runpy.run_path(str(Path(__file__).with_name("audit-shot-quantities.py")))
NUMBER = re.compile(q["TOKEN"])
OUTCOME = re.compile(
    "获得|捡到|拾取|拿到|捡完|拿完|捡了|拿了|入手|到手|加一|多了|凑齐|涨到|一拿|刚拿|这颗"
)
EXCLUDE = re.compile(
    "掉回|用掉|花了|扣|失去|还差|差一|先别|别捡|假如|如果|等.{0,6}(?:拿|捡)|才会|打算|准备|就能|再说|还剩|没有|没|尚未|不要|还要|还得|奖励|领取|解锁|[?？]|百|千|万|[0-9]{3,}|[0-9][.点][0-9]"
)
START = re.compile("从|由|刚才(?:还是|数到)?|原先|之前|本来")
END = re.compile(
    "第|总数|数量|计数|一共|合计|总共|正好|凑齐|涨到|增至|变成|现在|有|一拿|捡完|拿完|算上|累计|到达"
)
GAIN = re.compile("(?:捡|拾取|拿|多|获得|收集)(?:到|了|到了)?$")


def target(text, item="奇想星"):
    line = q["normalize"](text)
    pos = line.find(item)
    if (
        pos < 0
        or denied(line, pos, pos + len(item))
        or EXCLUDE.search(line)
        or not OUTCOME.search(line)
    ):
        return None
    before = None
    total = None
    gain = None
    last = 0
    for m in NUMBER.finditer(line):
        value = q["number"](m.group())
        prefix = line[last : m.start()]
        last = m.end()
        if line[m.end() :].startswith(("秒", "次", "级", "分", "天", "关", "元", "倍", "%")):
            return None
        if START.search(prefix) and not END.search(prefix):
            if before is not None:
                return None
            before = value
        elif GAIN.search(prefix) or prefix.endswith("加"):
            if gain is not None or value != 1:
                return None
            gain = value
        elif END.search(prefix) or before is not None:
            if total is not None:
                return None
            total = value
        elif value == 1 and gain is None:
            gain = 1
        else:
            return None
    if before is not None and (total is None or total - before != 1):
        return None
    if total is None and gain is None and not re.search("这颗|到手|入手", line):
        return None
    return "any" if total is None else str(total)
