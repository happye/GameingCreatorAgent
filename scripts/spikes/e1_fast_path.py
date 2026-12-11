"""Spike E1: how far the deterministic fast path reaches, and whether it ever edits wrongly.

Runs the real `apply_timeline_command` (rule-v4) on a held-out corpus of creator requests that is
not copied from tests/test_timeline_commands.py. Every item carries the intended outcome:

* fast  – a whole-timeline edit with one correct result (order / speeds / output seconds), or
* agent – needs retrieval, evidence, script alignment, publishing, audio, analysis or taste, and
          must be refused by the rule path (refusal hands it to the agent runtime).
* ask   – ambiguous, self-correcting or impossible; must be refused, never guessed.

Metrics: wrong edits (accepted with a different outcome, or accepted while it should refuse) must be
zero; fast-path recall is reported as is. The corpus and labels are written by the spike author, so
this is engineering evidence about the parser's safety and reach, not a user-acceptance result.

Run: .venv/Scripts/python.exe -B scripts/spikes/e1_fast_path.py [--output path]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gamingcreator.application.timeline_commands import (  # noqa: E402
    CommandError,
    apply_timeline_command,
)

FPS = 30
HALF, ONE, TWO = (1, 2), (1, 1), (2, 1)


def clips() -> list[dict[str, object]]:
    return [
        {
            "clipId": f"c{i}",
            "startUs": i * 10_000_000,
            "endUs": i * 10_000_000 + 2_000_000,
            "speed": {"numerator": 1, "denominator": 1},
            "transitionIn": {"type": "cut", "frames": 0},
        }
        for i in range(5)
    ]


C = ["c0", "c1", "c2", "c3", "c4"]

# (text, label, expectation). expectation keys: order, speeds, seconds, skill (agent route hint).
CORPUS: list[tuple[str, str, dict[str, object]]] = [
    # fast: single clause, colloquial variants
    ("删除第四个镜头", "fast", {"order": ["c0", "c1", "c2", "c4"]}),
    ("第4段删掉", "fast", {"order": ["c0", "c1", "c2", "c4"]}),
    ("第四个片段不要了", "fast", {"order": ["c0", "c1", "c2", "c4"]}),
    ("去掉第一个镜头", "fast", {"order": ["c1", "c2", "c3", "c4"]}),
    ("把最后一个镜头删了", "fast", {"order": ["c0", "c1", "c2", "c3"]}),
    ("删掉第1个和第2个镜头", "fast", {"order": ["c2", "c3", "c4"]}),
    ("删掉第2到第4个镜头", "fast", {"order": ["c0", "c4"]}),
    ("第3个镜头放到最后", "fast", {"order": ["c0", "c1", "c3", "c4", "c2"]}),
    ("把第1个镜头移到最后", "fast", {"order": ["c1", "c2", "c3", "c4", "c0"]}),
    ("最后一个镜头挪到开头", "fast", {"order": ["c4", "c0", "c1", "c2", "c3"]}),
    ("把第5个镜头放到第2个镜头后面", "fast", {"order": ["c0", "c1", "c4", "c2", "c3"]}),
    ("把第1个镜头放到第3个镜头前面", "fast", {"order": ["c1", "c0", "c2", "c3", "c4"]}),
    ("第2个和第3个镜头交换", "fast", {"order": ["c0", "c2", "c1", "c3", "c4"]}),
    ("交换第一个和最后一个镜头", "fast", {"order": ["c4", "c1", "c2", "c3", "c0"]}),
    ("第3个镜头慢放", "fast", {"speeds": [ONE, ONE, HALF, ONE, ONE]}),
    ("第三个镜头放慢一点", "fast", {"speeds": [ONE, ONE, HALF, ONE, ONE]}),
    ("第1个镜头2倍速", "fast", {"speeds": [TWO, ONE, ONE, ONE, ONE]}),
    ("第2到第3个镜头加速", "fast", {"speeds": [ONE, TWO, TWO, ONE, ONE]}),
    ("全部镜头快放", "fast", {"speeds": [TWO] * 5}),
    ("整体放慢", "fast", {"speeds": [HALF] * 5}),
    ("节奏太拖沓了", "fast", {"speeds": [TWO] * 5}),
    ("所有镜头改成半速", "fast", {"speeds": [HALF] * 5}),
    ("第5个镜头缩短到1秒", "fast", {"seconds": 9.0}),
    ("第2个镜头剪到1.5秒", "fast", {"seconds": 9.5}),
    ("去掉开头1秒", "fast", {"seconds": 9.0}),
    ("剪掉最后半秒", "fast", {"seconds": 9.5}),
    ("第1个镜头剪掉开头半秒", "fast", {"seconds": 9.5}),
    ("加上交叉淡化转场", "fast", {"order": C}),
    ("所有转场都去掉", "fast", {"order": C}),
    # fast: compound clauses
    ("删掉第2个镜头，然后把最后一个镜头移到最前", "fast", {"order": ["c4", "c0", "c2", "c3"]}),
    ("第1个镜头慢放，第5个镜头删掉", "fast", {"order": C[:4], "speeds": [HALF, ONE, ONE, ONE]}),
    ("交换第1个和第2个，再整体快放", "fast", {"order": ["c1", "c0", "c2", "c3", "c4"],
                                       "speeds": [TWO] * 5}),
    ("去掉开头半秒并且删掉最后1秒", "fast", {"seconds": 8.5}),
    # ask: ambiguous, negated, self-corrected or impossible – refuse, never guess
    ("第二个镜头剪短一点", "ask", {}),
    ("删掉第6个镜头", "ask", {}),
    ("除了第3个镜头其它都加速", "ask", {}),
    ("别删第2个镜头", "ask", {}),
    ("把第3个镜头删掉，不对，删第4个", "ask", {}),
    ("中间那几个镜头快一点", "ask", {}),
    ("后面的部分节奏再紧凑些", "ask", {}),
    ("把那个打BOSS的镜头往前放", "ask", {}),
    ("第2个镜头3倍速", "ask", {}),
    ("撤销刚才的修改", "ask", {}),
    ("恢复成上一版", "ask", {}),
    ("第2个镜头和第3个镜头之间加个黑场", "ask", {}),
    # agent: retrieval / evidence
    ("找一段角色二段跳接空中攻击的画面放到第3个镜头后面", "agent", {"skill": "retrieval"}),
    ("把第2个镜头换成同一场战斗里更清楚的角度", "agent", {"skill": "retrieval"}),
    ("开头加一个最燃的大招镜头", "agent", {"skill": "retrieval"}),
    ("把没有UI遮挡的BOSS击杀画面换进来", "agent", {"skill": "evidence"}),
    ("确认第4个镜头里真的打出了暴击", "agent", {"skill": "evidence"}),
    ("找出所有持枪但没开火的片段", "agent", {"skill": "evidence"}),
    ("换成另一条录像里同样技能的镜头", "agent", {"skill": "retrieval"}),
    ("片尾补一段结算画面", "agent", {"skill": "retrieval"}),
    # agent: script driven
    ("按我导入的攻略稿给每段配上画面", "agent", {"skill": "script"}),
    ("第二段旁白改成'先拿武器再开图'，画面也跟着换", "agent", {"skill": "script"}),
    ("旁白太长了，把画面延长到能说完", "agent", {"skill": "script"}),
    ("根据这段解说词自动对齐镜头", "agent", {"skill": "script"}),
    ("给每个镜头写一句解说", "agent", {"skill": "narration"}),
    # agent: audio / captions / style
    ("配乐换成更激昂的", "agent", {"skill": "audio"}),
    ("第3个镜头的原声调小一点", "agent", {"skill": "audio"}),
    ("第2个镜头加字幕：开局先拿武器", "agent", {"skill": "captions"}),
    ("字幕往上挪一点别挡住血条", "agent", {"skill": "captions"}),
    ("整体调成电影感的色调", "agent", {"skill": "unsupported"}),
    ("在BOSS出现时加个震屏特效", "agent", {"skill": "unsupported"}),
    # agent: planning / publishing / analysis
    ("帮我做一个60秒的B站玩法介绍", "agent", {"skill": "plan"}),
    ("再给我两个不同结构的方案对比一下", "agent", {"skill": "plan"}),
    ("导出抖音竖屏版并生成发布包", "agent", {"skill": "publish"}),
    ("标题和封面文案再吸引人一点", "agent", {"skill": "publish"}),
    ("直接发布到B站", "agent", {"skill": "needs_authorization"}),
    ("分析一下新导入的那段录像", "agent", {"skill": "analysis_paid"}),
    ("这段录像里还缺哪些玩法没拍到", "agent", {"skill": "coverage"}),
    ("把这个视频和上次的数据对比一下", "agent", {"skill": "feedback"}),
    ("按活动规则检查能不能投稿", "agent", {"skill": "rules"}),
]


def _outcome(result: dict[str, object]) -> dict[str, object]:
    rows = result["clips"]
    assert isinstance(rows, list)
    return {
        "order": [row["clipId"] for row in rows],
        "speeds": [(row["speed"]["numerator"], row["speed"]["denominator"]) for row in rows],
        "seconds": result["afterSeconds"],
    }


def _matches(outcome: dict[str, object], expected: dict[str, object]) -> bool:
    for key in ("order", "speeds"):
        if key in expected and [tuple(x) if isinstance(x, list) else x for x in outcome[key]] != [
            tuple(x) if isinstance(x, list) else x for x in expected[key]
        ]:
            return False
    seconds = expected.get("seconds")
    return seconds is None or abs(float(outcome["seconds"]) - float(seconds)) < 1e-6


def evaluate() -> dict[str, object]:
    rows = []
    for text, label, expected in CORPUS:
        started = time.perf_counter()
        try:
            outcome: dict[str, object] | None = _outcome(apply_timeline_command(text, clips(), FPS))
        except CommandError:
            outcome = None
        elapsed_ms = (time.perf_counter() - started) * 1000
        if outcome is None:
            verdict = "missed" if label == "fast" else "refused_ok"
        elif label != "fast":
            verdict = "wrong_edit"
        else:
            verdict = "correct" if _matches(outcome, expected) else "wrong_edit"
        rows.append({"text": text, "label": label, "verdict": verdict,
                     "skill": expected.get("skill"), "ms": round(elapsed_ms, 3)})
    by = Counter((row["label"], row["verdict"]) for row in rows)
    fast_total = sum(1 for row in rows if row["label"] == "fast")
    timings = sorted(row["ms"] for row in rows)
    return {
        "spike": "e1-fast-path",
        "parser": "rule-v4-corpus (src/gamingcreator/application/timeline_commands.py)",
        "items": len(rows),
        "labels": dict(Counter(row["label"] for row in rows)),
        "wrongEdits": [row["text"] for row in rows if row["verdict"] == "wrong_edit"],
        "fastCorrect": by[("fast", "correct")],
        "fastMissed": [row["text"] for row in rows if row["verdict"] == "missed"],
        "fastRecall": round(by[("fast", "correct")] / fast_total, 3),
        "nonFastRefused": by[("ask", "refused_ok")] + by[("agent", "refused_ok")],
        "agentSkills": dict(Counter(row["skill"] for row in rows if row["label"] == "agent")),
        "shareHandledWithoutModel": round(by[("fast", "correct")] / len(rows), 3),
        "latencyMs": {"p50": timings[len(timings) // 2], "max": timings[-1]},
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output")
    args = parser.parse_args()
    result = evaluate()
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    summary = {k: v for k, v in result.items() if k != "rows"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
