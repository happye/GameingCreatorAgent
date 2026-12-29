import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "scripts"
ocr = runpy.run_path(str(ROOT / "score-shot-ocr.py"))
choice = runpy.run_path(str(ROOT / "compare-shot-choice.py"))


def test_scaled_crop_uses_original_coordinates_and_object():
    line = dict(text="噗 灵 × 100", words=[dict(text="100", x=220, y=336, width=64, height=44)])
    row = {"x": 0, "y": 360, "en-US": dict(width=1280, lines=[line]), "zh-Hans-CN": dict(lines=[])}
    assert ocr["check"](row, (0, 126, 539, "100", "噗灵"))["attributed"]
    assert not ocr["check"](row, (0, 126, 539, "100", "其他"))["attributed"]
    assert not ocr["check"](row, (0, 126, 415, "100", "噗灵"))["value"]
    assert not ocr["check"](row, (0, 126, 539, "1", "噗灵"))["value"]


def test_no_implicit_confirmation_for_absent_or_denied_action():
    assert "收竿" in choice["assess"]("钓鱼收竿", ["角色握着钓竿，未见收竿"])["missing"]
    assert choice["choose"]([]) is None
    assert choice["assess"]("不要拍照", ["角色拍照"])["hold"]


def test_reel_requires_result_and_location_for_experimental_switch():
    q = "码头上钓鱼收竿"
    checks = [
        dict(facts=[s], **choice["assess"](q, [s]))
        for s in ["码头上握钓竿收线", "木栈桥上手握钓竿收竿持鱼"]
    ]
    assert choice["grounded"](q, checks) == 2
    assert choice["grounded"]("不要收竿", checks) == 1


def test_generic_acquisition_cannot_prove_named_object():
    q = "获得套装"
    checks = [dict(facts=[s], **choice["assess"](q, [s])) for s in ["人物站在水边", "获得奇想星"]]
    assert choice["grounded"](q, checks) == 1
