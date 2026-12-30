"""Sample source-clock contact sheets only for local inspection, without displaying detection times."""

import runpy
import sys
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read, sha = s["read"], s["sha"]


def write(out, image):
    frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(image), format="rgb24")
    enc = av.CodecContext.create("png", "w")
    enc.width = frame.width
    enc.height = frame.height
    enc.pix_fmt = "rgb24"
    enc.time_base = Fraction(1, 30)
    out.write_bytes(bytes(enc.encode(frame)[0]))


def frames(folder, key, indices, w, h, box):
    (p,) = folder.glob(key + "*.json")
    assert sha(p) == read(folder / "sources.json")["records"][p.stem]
    src = read(p)
    path = Path(src["path"])
    assert sha(path) == p.stem
    ts = src["times"]
    origin = Fraction(src["identity"]["origin"])
    wanted = {ts[i]: i for i in indices}
    with av.open(str(path)) as media:
        v = media.streams.video[0]
        media.seek(
            max(v.start_time or 0, int((origin + Fraction(min(wanted), 1000000)) / v.time_base)),
            stream=v,
        )
        for f in media.decode(v):
            t = int((f.pts * f.time_base - origin) * 1000000)
            if t not in wanted:
                continue
            if box:
                x, y, a, b = box
                ar = f.to_ndarray(width=960, height=540, format="rgb24")[y:b, x:a]
                if (w, h) != (a - x, b - y):
                    ar = av.VideoFrame.from_ndarray(
                        np.ascontiguousarray(ar), format="rgb24"
                    ).to_ndarray(width=w, height=h, format="rgb24")
            else:
                ar = f.to_ndarray(width=w, height=h, format="rgb24")
            yield wanted.pop(t), ar
            if not wanted:
                break
        assert not wanted


def sheet(folder, out, key, start, step, n, cols, w, h, *box):
    ids = list(range(start, start + step * n, step))
    img = np.zeros((((n + cols - 1) // cols) * (h + 2), cols * (w + 2), 3), dtype=np.uint8)
    for i, pixels in frames(folder, key, ids, w, h, box):
        row, col = divmod(ids.index(i), cols)
        x = col * (w + 2)
        y = row * (h + 2)
        img[y : y + h, x : x + w] = pixels
    write(out, img)


if __name__ == "__main__":
    sheet(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], *map(int, sys.argv[4:]))
