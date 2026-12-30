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

LATE = {
    "0c684c8bf0f591e1df81258e8251c2066d4e882e26a7de1e7ba70cb0d64360fa": [
        [1698, 1718, "粉色光柱从画面上方落下"],
        [1730, 1738, "地面粉色火花铺开"],
        [1776, 1785, "红色弧斩右侧出现红白星光"],
        [1798, 1807, "红色巨口露出白牙"],
        [1860, 1864, "横向黑红突刺亮起金光"],
        [1974, 1986, "红色突刺移过升降台"],
        [2006, 2018, "斜坡上的红色巨口露出白牙"],
    ],
    "b23d2bd3369f735bd7db076da14a980da58d2897f03f7baba4849fe489fed8bb": [
        [978, 986, "地图与角色同时可见"],
        [1009, 1011, "虚化草地露出角色"],
        [1052, 1055, "奖励栏首批图标出现"],
        [1060, 1067, "新增奖励图标仍排成一行"],
        [1109, 1110, "左侧第一张任务卡消散"],
        [1130, 1138, "左侧角色闭眼扬起手臂"],
        [1141, 1148, "多枚金币从画面中飞过"],
    ],
    "04a3f635a1e7a351f9e2bde88bcd7f4b437b4b4ba473aec8b6bb4e96a02794be": [
        [758, 763, "门洞前大面积橙白闪光"],
        [780, 780, "右边亮起横向红线"],
        [786, 786, "准星右边斜向红线"],
        [794, 798, "庭院对侧拱门变亮"],
        [809, 813, "庭院右半边金色闪光"],
        [814, 821, "右侧火球伴随火星"],
        [839, 847, "雪地通道蒙上白雾"],
    ],
}


def freeze(folder, cores=CORES):
    out = Path(mkdtemp(dir=folder, prefix="cores-"))
    rows = []
    data = {}
    for key, labels in cores.items():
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
        '<meta charset="utf-8"><title>短事件逐帧核对</title><style>body{background:#141a24;color:#fff;max-width:1120px;margin:auto;font:17px system-ui}header{position:sticky;top:0;background:#203450;padding:15px}</style><h1>三款游戏中的短事件</h1><header>前一帧　｜　核心起点　｜　区间中帧　｜　核心末帧　｜　后一帧　　开发校准，仅标明显阶段，余光可能延续。</header>'
        + "".join(rows),
        encoding="utf8",
    )
    print(out)


if __name__ == "__main__":
    freeze(Path(sys.argv[1]), LATE if sys.argv[2:] == ["late"] else CORES)
