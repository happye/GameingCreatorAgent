"""A separate calibration arm that requires the same counting scope as the pickup receipt."""

import re
import runpy
from pathlib import Path

base = runpy.run_path(str(Path(__file__).with_name("shot-spoken-count.py")))
# A cumulative counter alone cannot establish a session, time period, unlock or score.
UNSUPPORTED = re.compile(
    "本关|这关|关卡|隐藏关|副本|本局|这局|全服|本次挑战|这一轮|今天|今日|昨日|昨天|本周|这周|本月|赛季|本场|首次|第一次|最后|全部|所有|分数|评分|得分|积分|进度|评级|伤害|触发|解锁|任务|成就|通关|通行证|换来|换了|翻倍|至少|最多|大约|差不多|还要|需要|能否|要是|应该|肯定能|之后才|才可以|并且|同时|不足|不到|将会"
)


def scoped(text, item="奇想星"):
    line = base["q"]["normalize"](text)
    if UNSUPPORTED.search(line):
        return None
    line = re.sub("刚才那一下|这一下|这一回|一下子", "", line)
    line = (
        line.replace("多了颗", "多了一颗").replace("往上跳了一格", "加一").replace("凑到", "凑齐")
    )
    line = line.replace("一共", "总共")
    line = re.sub(r"(?:计数|总数|数量)(?=从|由)", "", line)
    return base["target"](line, item)
