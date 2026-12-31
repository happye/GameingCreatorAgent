"""Local T01 direction controls. Source timestamps stay in the private manifest."""

import runpy
import subprocess
import sys
import time
from pathlib import Path
from tempfile import mkdtemp

import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
CASES = (
    ((2520, 2550, 2580), "画面出现手持白边照片", "店外角色仍在完整街景里", "BA"),
    ((2820, 2910, 3000), "前景粉发角色的鱼竿较直", "鱼竿明显弯曲，角色向后仰", "AB"),
    ((3030, 3060, 3120), "鱼被拉向码头近处", "鱼还在离码头较远的水面", "BA"),
    ((3180, 3240, 3300), "能看到岸边玩家全身", "画面进入湖面取景框，看不到玩家", "AB"),
    ((3360, 3420, 3480), "鸟的拍摄结果带白色边框和星标", "鸟还在相机取景框中", "BA"),
    ((3540, 3600, 3720), "左边可见成片黄色麦穗", "左边近处是成排红色作物", "AB"),
    ((4080, 4140, 4200), "画面切入带黑白格地毯的浴室", "画面是带木色台面的厨房", "BA"),
    ((4440, 4500, 4560), "户外长桌旁有地面网格，桌面大部分空着", "桌上摆满多盘食物", "AB"),
)
ORDERS = ("forward", "reverse", "still")
PREFIX = "这三幅画面按展示顺序排列，可能是倒放或静止。只依据第一幅和最后一幅，核对两个可见状态的先后，不按常识猜测。若先出现A最后为B答AB，先出现B最后为A答BA。静止、两端相同、任一状态无法确认都答U。只能输出AB、BA或U。"


def prepare(folder, model_example):
    (source,) = folder.glob("0132d0*.json")
    key = source.stem
    src = s["read"](source)
    settings = s["read"](model_example)["settings"]
    args = settings["args"].copy()
    args[args.index("-n") + 1] = "12"
    root = Path(mkdtemp(dir=folder, prefix="direction-"))
    print(root, flush=True)
    wanted = {i for ids, *_ in CASES for i in ids}
    imgs = dict(s["frames"](folder, key, wanted, 640, 360, None))
    assert set(imgs) == wanted
    records = {}
    for i, img in imgs.items():
        path = root / f"frame-{i}.png"
        s["write"](path, img)
        records[i] = dict(us=src["times"][i], sha=s["sha"](path))
    jobs = {}
    for idx, (ids, a, b, answer) in enumerate(CASES):
        for order in ORDERS:
            seq = list(
                ids if order == "forward" else ids[::-1] if order == "reverse" else [ids[1]] * 3
            )
            expected = answer if order == "forward" else answer[::-1] if order == "reverse" else "U"
            for mode in ("separate", "strip"):
                cmd = args.copy()
                prompt = PREFIX + f"\nA：{a}。\nB：{b}。\n"
                if mode == "strip":
                    image = root / f"{idx}-{order}.png"
                    s["write"](image, np.hstack([imgs[i] for i in seq]))
                    cmd[cmd.index("--image-max-tokens") + 1] = "768"
                    prompt += "横向拼图，按从左向右的顺序。<__media__>"
                    images = {image.name: s["sha"](image)}
                    names = [image.name]
                else:
                    prompt += "第一幅<__media__>第二幅<__media__>第三幅<__media__>"
                    names = [f"frame-{i}.png" for i in seq]
                    images = {name: records[i]["sha"] for name, i in zip(names, seq, strict=True)}
                jobs[f"{idx}-{order}-{mode}"] = dict(
                    case=idx,
                    order=order,
                    mode=mode,
                    ids=seq,
                    expected=expected,
                    prompt=prompt,
                    images=images,
                    names=names,
                    args=cmd,
                )
    s["s"]["lib"]["save"](
        root / "plan.json",
        dict(
            schemaVersion=1,
            source=key,
            parent=s["sha"](source),
            records=records,
            jobs=jobs,
            identity={k: settings[k] for k in ("model", "mmproj", "exe", "folder")},
        ),
    )


VISIBLE = (
    ("白色相纸边框和举照片的手指同时入画", "角色从商店门口走出，没有白色照片边框"),
    ("前景粉发角色站直，鱼竿朝左上斜伸", "前景粉发角色身体后仰，双手附近鱼竿朝右横伸"),
    ("角色手里举着能辨出鱼鳍的大鱼", "水面有黑色鱼影，白色钓线连接鱼影"),
    ("岸边有背对镜头的粉发角色", "水面中央有白色取景框，岸边没有角色"),
    ("拍摄成果框左下角有黄色星标", "白色四角取景框对着鸟，没有黄色星标"),
    ("左边近处的田里有金黄色麦穗", "左边近处的田里有红色果实"),
    ("圆镜下方有黑白格地毯", "墙上是木架，右侧是厨房台面"),
    ("粉色茶具在桌外的红色选框里，地上有网格", "粉色茶具放在桌面上，地上没有网格"),
)


def endpoints(root, visible=False):
    plan = s["read"](root / "plan.json")
    result = {}
    for idx, (ids, a, b, answer) in enumerate(CASES):
        base = plan["jobs"][f"{idx}-forward-separate"]
        assert base["ids"] == list(ids) and base["expected"] == answer
        if visible:
            a, b = VISIBLE[idx]
        for swap in (False, True):
            left, right = (b, a) if swap else (a, b)
            prompt = f"观察这一张游戏画面，判断画面更符合哪个状态。A：{left}。B：{right}。只输出一个字母A或B。都不符合、同时符合或无法判断时输出U。<__media__>"
            for j, index in enumerate((0, 2)):
                filename = base["names"][index]
                name = f"single-{idx}-{int(swap)}-{j}"
                if visible:
                    name = "visible-" + name
                result[name] = dict(
                    case=idx,
                    swap=swap,
                    endpoint=j,
                    names=[filename],
                    images={filename: base["images"][filename]},
                    prompt=prompt,
                    args=base["args"],
                    expected=answer[::-1][j] if swap else answer[j],
                )
    spec = dict(
        schemaVersion=1,
        source=plan["source"],
        parent=plan["parent"],
        base=s["sha"](root / "plan.json"),
        identity=plan["identity"],
        jobs=result,
    )
    path = root / ("visible.json" if visible else "endpoints.json")
    if not path.exists():
        s["s"]["lib"]["save"](path, spec)
    assert spec == s["read"](path)
    run(root, path.name)


def run(root, manifest="plan.json"):
    plan = s["read"](root / manifest)
    digest = s["sha"](root / manifest)
    assert s["sha"](root.parent / (plan["source"] + ".json")) == plan["parent"]
    args = next(iter(plan["jobs"].values()))["args"]
    for idx, k in [(0, "exe"), (3, "model"), (5, "mmproj")]:
        assert s["sha"](Path(args[idx])) == plan["identity"][k]
    for name, job in plan["jobs"].items():
        cmd = job["args"].copy()
        assert cmd[1] == "--offline" and [cmd[i] for i in (0, 3, 5)] == [args[i] for i in (0, 3, 5)]
        for f in job["names"]:
            assert s["sha"](root / f) == job["images"][f]
            cmd.extend(["--image", root / f])
        dest = root / (name + ".json")
        if dest.exists():
            r = s["read"](dest)
            assert r["plan"] == digest and r["job"] == name
            continue
        start = time.perf_counter()
        r = subprocess.run([*cmd, "-p", job["prompt"]], capture_output=True, timeout=150)
        raw = r.stdout.decode("utf8", "replace").strip()
        if r.returncode or not raw:
            raise RuntimeError(r.stderr.decode("utf8", "replace")[-650:])
        s["s"]["lib"]["save"](
            dest,
            dict(
                schemaVersion=1,
                plan=digest,
                job=name,
                raw=raw,
                seconds=time.perf_counter() - start,
                perf=r.stderr.decode("utf8", "replace")[-1600:],
            ),
        )
        print(name, raw[:20], flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[2] in ("--endpoints", "--visible"):
        endpoints(Path(sys.argv[1]), sys.argv[2] == "--visible")
    elif len(sys.argv) == 3:
        prepare(*map(Path, sys.argv[1:]))
    else:
        run(Path(sys.argv[1]))
