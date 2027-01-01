import runpy
from pathlib import Path

import pytest

audit = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "audit-shot-award-order.py"))
decode = audit["s"]["decode"]


def test_unwrapped_rows_are_only_counted_separately():
    raw = '[0,0,""],[1,1,"领取"] [end of text]'
    assert decode(raw, 2, "strict") == [None, None]
    assert decode(raw, 2, "wrap") == [0, 1]
    assert decode(raw[:-20], 2, "wrap") == [None, None]


def test_binary_contract_rejects_missing_rows_and_boolean():
    assert decode("[1,0] [end of text]", 2, "binary") == [1, 0]
    assert decode("[true,0]", 2, "binary") == [None, 0]
    assert decode("[0]", 2, "binary") == [None, None]


def test_no_correction_using_expected_answers():
    assert decode('[1,0,""],[0,1,"领取"]', 2, "wrap") == [None, None]
    assert not audit["s"]["screen"](dict(key="A", obs="物品栏显示获得奇想星，计数升至六十六。"))


def test_changing_model_or_inputs_rejects_order_comparison():
    shared = dict(
        template="text", identity="model", inputs=["receipt"], args=["args"], grammars=["grammar"]
    )
    first = dict(**shared, groups=[[1, 2], [3]])
    rev = dict(**shared, groups=[[2, 1], [3]])
    alone = dict(**shared, groups=[[1], [2], [3]])
    audit["verify"]([first, rev, alone])
    with pytest.raises(AssertionError):
        audit["verify"]([first, rev, dict(alone, identity="other")])
    with pytest.raises(AssertionError):
        audit["verify"]([first, first, alone])
