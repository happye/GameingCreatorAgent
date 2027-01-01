"""Offline text-only intent probes. Keep batch membership independent of expected answers."""

import json
import random
import runpy
import subprocess
import sys
import time
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
PROMPT = """你为游戏解说查找镜头。每句独立判断是否需要复核“一个人亲手将可食用成品递到另一个人手里”的画面。叙述已发生或明确想展示这种行为才判1，意图不明判0。只有吃饭、多人同场、独自拿东西、没完成、否定、送其他物件都不能算。每句另摘录明确要交给对方的具体食品名，不具体或判0则填空字符串。不能自行改换物品。只返回 JSON 数组，按输入顺序每项为 [编号,0或1,"食品原字"]，编号从0开始。"""


def batches(folders):
    items = []
    for j, folder in enumerate(folders):
        if (folder / "controls.json").exists():
            values = [x["text"] for x in s["read"](folder / "controls.json")["results"]["town"]]
        else:
            values = s["read"](folder / "sentences.json")["texts"]
        items.extend((j, i, text) for i, text in enumerate(values))
    random.Random(73).shuffle(items)
    return [items[i : i + 6] for i in range(0, len(items), 6)]


def run(
    root,
    size,
    folders,
    template=PROMPT,
    binary=False,
    grouping="default",
    numbered=True,
    value_rule="[01]",
):
    exe = Path(".tools/llama-b13335-vulkan/llama-completion.exe")
    (model,) = Path(".cache/models").glob("qwen3-vl-" + size + "-*/Qwen*.gguf")
    identity = dict(exe=s["sha"](exe), model=s["sha"](model))
    args = list(
        map(
            str,
            [
                exe,
                "--offline",
                "--no-conversation",
                "--no-display-prompt",
                "--no-warmup",
                "-m",
                model,
                "-ngl",
                99,
                "-c",
                2048,
                "-n",
                230,
                "--temp",
                0,
                "--seed",
                42,
            ],
        )
    )
    groups = batches(folders)
    if grouping == "reverse":
        groups = [batch[::-1] for batch in groups]
    elif grouping == "single":
        groups = [[item] for batch in groups for item in batch]
    elif grouping != "default":
        raise ValueError(grouping)
    out = Path(mkdtemp(dir=root, prefix="intent-")) if root.name.startswith("relation-") else root
    print(out, flush=True)
    save = s["s"]["lib"]["save"]
    plan = dict(
        schemaVersion=1,
        identity=identity,
        args=args,
        template=template,
        groups=json.loads(json.dumps(groups)),
        inputs=[
            s["sha"](f / ("controls.json" if (f / "controls.json").exists() else "sentences.json"))
            for f in folders
        ],
    )
    if not numbered:
        plan["numbered"] = False
    if binary:
        plan["grammars"] = [
            'root ::= "[" ' + ' "," '.join([value_rule] * len(group)) + ' "]"' for group in groups
        ]
    if not (out / "plan.json").exists():
        save(out / "plan.json", plan)
    assert s["read"](out / "plan.json") == plan
    digest = s["sha"](out / "plan.json")
    for j, batch in enumerate(groups):
        path = out / f"batch-{j}.json"
        body = json.dumps(
            [[i, x[2]] if numbered else [x[2]] for i, x in enumerate(batch)], ensure_ascii=False
        )
        prompt = f"<|im_start|>user\n{template}\n{body}<|im_end|>\n<|im_start|>assistant\n"
        if path.exists():
            result = s["read"](path)
            assert result["prompt"] == prompt and result["parent"] == digest
            continue
        start = time.perf_counter()
        extra = ["--grammar", plan["grammars"][j]] if binary else []
        result = subprocess.run([*args, *extra, "-p", prompt], capture_output=True, timeout=150)
        text = result.stdout.decode("utf8", "replace").strip()
        if result.returncode or not text:
            raise RuntimeError(result.stderr.decode("utf8", "replace")[-650:])
        save(
            path,
            dict(
                schemaVersion=1,
                parent=digest,
                prompt=prompt,
                raw=text,
                seconds=time.perf_counter() - start,
            ),
        )
        print(j, len(text), text[:70], flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], list(map(Path, sys.argv[3:])))
