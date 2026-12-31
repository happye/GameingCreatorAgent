"""Local-only V04 development contrast. Never issue a provider request."""

import runpy
import subprocess
import sys
import time
from pathlib import Path
from tempfile import mkdtemp

m = runpy.run_path(str(Path(__file__).with_name("compare-shot-local-fields.py")))
s = m["s"]
# Claims locked before the first probe. Absence of a readable field means unknown.
GROUPS = (
    ((375, 1324), (389, 3213), (750, 4021), (445, 4914), (454, 3510), (548, 784)),
    ((885, 1404), (391, 3489), (378, 1404), (551, 942), (451, 8426), (599, 9782)),
    ((390, 3377), (385, 2751), (600, 2751), (573, 970), (1020, 942), (393, 3519)),
    ((596, 9782), (1470, 2808), (379, 1401), (387, 2808), (398, 3516), (414, 3510)),
)
COMMON = "按顺序独立查看每张游戏截图，引用对应的 f 编号。只读 DAMAGE 行右侧的伤害整数，不能拿 COMBO 或相邻帧补数。没有这一行或读不清时 value 写 null。只输出 JSON 数组，每图一个对象。"
PROMPTS = {
    "read": COMMON + "每项只含 id 字符串和 value 整数或 null。按原图抄写。",
    "verify": COMMON
    + "逐图核对给出的待核数值，可能有误，先抄原图再判断。每项只含 id 字符串、value 整数或 null 和 verdict 字符串。读数一致填可见，读数不同填相反，原图不清或缺行填看不清。",
}
ROUNDS = ((42, False), (43, False), (44, False), (42, True))


def plan(hard, edge):
    inputs = [s["read"](root / "inputs.json") for root in (hard, edge)]
    assert (
        s["sha"](hard / "inputs.json")
        == "4a012bbd618e58708dd8e3317ee40ba2159abc4995854dc8cfae9fbc7b180c6c"
    )
    assert (
        s["sha"](edge / "inputs.json")
        == "a3acf49158e903857965d7a738bff5963803e90ae15e64f6a0bc78e10feebd37"
    )
    jobs = {}
    for n, (seed, reverse) in enumerate(ROUNDS):
        for group_id, group in enumerate(GROUPS):
            items = group[::-1] if reverse else group
            for arm, prompt in PROMPTS.items():
                images = []
                for j, (frame, claim) in enumerate(items):
                    k = str(frame)
                    idx = 0 if k in inputs[0]["frames"] else 1
                    path = (hard, edge)[idx] / f"large-{frame}.png"
                    digest = inputs[idx]["frames"][k]["images"]["large"]
                    assert s["sha"](path) == digest
                    images.append(
                        dict(
                            frame=frame,
                            path=str(path),
                            sha=digest,
                            claim=claim,
                            truth=inputs[idx]["frames"][k]["damage"],
                        )
                    )
                    prompt += (
                        f"\nf{j}"
                        + (f" 待核数值 {claim}" if arm == "verify" else "")
                        + "<__media__>"
                    )
                jobs[f"{n}-{group_id}-{arm}"] = dict(
                    arm=arm, seed=seed, reverse=reverse, images=images, prompt=prompt
                )
    return jobs


def run(hard, edge, out=None):
    data = s["read"](hard / "4b-large-6-0.json")["settings"]
    args = data["args"].copy()
    for index, key in [(0, "exe"), (3, "model"), (5, "mmproj")]:
        assert s["sha"](Path(args[index])) == data[key]
    assert args[1] == "--offline"
    args[args.index("--temp") + 1] = "0.2"
    jobs = plan(hard, edge)
    spec = dict(
        schemaVersion=1,
        identity={k: data[k] for k in ("model", "mmproj", "exe", "folder")},
        args=args,
        jobs=jobs,
    )
    save = s["s"]["lib"]["save"]
    if out is None:
        out = Path(mkdtemp(dir=hard.parent, prefix="v04-"))
        save(out / "plan.json", spec)
    assert s["read"](out / "plan.json") == spec
    print(out, flush=True)
    digest = s["sha"](out / "plan.json")
    for name, job in jobs.items():
        path = out / (name + ".json")
        if path.exists():
            prior = s["read"](path)
            assert prior["plan"] == digest and prior["job"] == name
            continue
        cmd = args.copy()
        cmd[cmd.index("--seed") + 1] = str(job["seed"])
        for image in job["images"]:
            cmd.extend(["--image", image["path"]])
        t = time.perf_counter()
        result = subprocess.run([*cmd, "-p", job["prompt"]], capture_output=True, timeout=150)
        raw = result.stdout.decode("utf8", "replace").strip()
        if result.returncode or not raw:
            raise RuntimeError(result.stderr.decode("utf8", "replace")[-600:])
        save(
            path,
            dict(
                schemaVersion=1,
                job=name,
                plan=digest,
                seconds=time.perf_counter() - t,
                raw=raw,
                perf=result.stderr.decode("utf8", "replace")[-1300:],
            ),
        )
        print(name, len(raw), flush=True)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
