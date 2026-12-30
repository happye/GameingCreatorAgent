"""V02. Development-only visible cores, zero-based inclusive decoded frame indices."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
CORES = {
    "0c684c8bf0f591e1df81258e8251c2066d4e882e26a7de1e7ba70cb0d64360fa": [
        [22, 26, "绿色光柱底部白绿圆形爆闪"],
        [62, 65, "红光柱首次展开亮白冲击"],
        [94, 113, "蓝色光迹穿过红柱"],
        [145, 156, "红柱右侧再次出现多道蓝光"],
        [196, 206, "地面卷起橙色火环"],
        [365, 371, "中央蓝色能量团爆开"],
        [518, 524, "贴地横贯画面的蓝白冲击波"],
    ],
    "b23d2bd3369f735bd7db076da14a980da58d2897f03f7baba4849fe489fed8bb": [
        [120, 136, "地面同时铺开多个紫色环"],
        [137, 150, "俯视画面中尖晶向外散开"],
        [193, 198, "草地右侧爆出金白色闪光"],
        [199, 201, "暗背景上出现蓝白圆环"],
        [233, 241, "手套前出现发光爪形轮廓"],
        [262, 269, "紫色背景上角色挥出金色光团"],
        [276, 281, "金色竖线落地形成亮点"],
    ],
    "04a3f635a1e7a351f9e2bde88bcd7f4b437b4b4ba473aec8b6bb4e96a02794be": [
        [33, 35, "盾牌下缘闪出白色火花"],
        [101, 102, "隧道画面骤亮成橙白色"],
        [126, 132, "近处目标身上出现蓝白电光"],
        [170, 180, "通道地面冒出白烟"],
        [258, 259, "通道左侧出现强烈金色爆光"],
        [304, 306, "前方近地面出现橙色爆炸"],
        [361, 364, "栏杆附近横向铺开金色火花"],
    ],
}


def freeze(folder):
    out = Path(mkdtemp(dir=folder, prefix="cores-"))
    rows = []
    data = {}
    for key, labels in CORES.items():
        src = s["read"](folder / (key + ".json"))
        ts = src["times"]

        def points(a, b):
            return (a - 1, a, (a + b) // 2, b, b + 1)

        ids = {i for a, b, _ in labels for i in points(a, b)}
        images = dict(s["frames"](folder, key, ids, 224, 126, None))
        data[key] = []
        for a, b, label in labels:
            assert 0 < a <= b < len(ts) - 1
            name = f"{key[:6]}-{a}.png"
            s["write"](out / name, np.hstack([images[i] for i in points(a, b)]))
            data[key].append(
                dict(
                    first=a,
                    last=b,
                    start=ts[a],
                    end=ts[b + 1],
                    label=label,
                    image=name,
                    sha256=s["sha"](out / name),
                )
            )
            rows.append(
                f'<p>{key[:6]} · {label}　#{a}–{b}　{ts[a] / 1e6:.3f} 至 {ts[b + 1] / 1e6:.3f} 秒　{(ts[b + 1] - ts[a]) / 1000:.1f} 毫秒</p><img src="{name}" width="100%">'
            )
    s["s"]["lib"]["save"](out / "cores.json", dict(schemaVersion=1, records=data))
    (out / "index.html").write_text(
        '<meta charset="utf-8"><title>短特效逐帧核对</title><style>body{background:#141a24;color:#fff;max-width:1120px;margin:auto;font:17px system-ui}header{position:sticky;top:0;background:#203450;padding:15px}</style><h1>三款游戏中的短特效</h1><header>前一帧　｜　核心起点　｜　区间中帧　｜　核心末帧　｜　后一帧　　开发校准，仅标明显阶段，余光可能延续。</header>'
        + "".join(rows),
        encoding="utf8",
    )
    print(out)


if __name__ == "__main__":
    freeze(Path(sys.argv[1]))
