import pytest
from test_inspection_http import workspace

from gamingcreator.application.direction import Direction


def test_director_keeps_locks_and_does_not_guess_missing_sources() -> None:
    snapshot = Direction.create(
        dict(
            mode="攻略",
            script="等它回头。",
            lockedLines=["等它回头。"],
            instruction="",
            events=[[1, 1, 1000, 2000, "鸭子游过"]],
        )
    )
    shot = dict(event=None, role="步骤", line="等它回头。", why="未见回头动作")
    plan = dict(title="拍鸭子", direction="等待", shots=[shot])
    assert snapshot.validate(plan)["shots"][0]["event"] is None
    indexed = dict(plan, shots={"1": dict(event=1, role="铺垫", why="鸭子游过")})
    assert snapshot.validate(indexed)["shots"][0]["line"] == "等它回头。"
    for bad in ([1], [2], [True], "1"):
        with pytest.raises(ValueError, match="备选"):
            snapshot.validate(dict(plan, shots=[dict(shot, event=1, alternatives=bad)]))
    with pytest.raises(ValueError):
        snapshot.validate(dict(indexed, shots={"2": indexed["shots"]["1"]}))
    for change in (dict(event=2), dict(event=True), dict(line="它回头了。")):
        with pytest.raises(ValueError):
            snapshot.validate(dict(plan, shots=[dict(shot, **change)]))


@pytest.mark.browser
def test_shots_reserve_scarce_source_before_flexible_lines(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        rows = page.evaluate("""async () => {
            const {placeShots} = await import('/assets/studio/direction.js');
            const run = {id:'a',sourceSha256:'file',durationUs:10000000,
                sourceClock:{videoStartUs:0,videoEndUs:10000000}};
            const candidates = [1,1,7].map((second,i)=>({run,
                event:{eventId:String(i),startUs:second*1e6,endUs:(second+1)*1e6}}));
            const shots = [{event:1,alternatives:[3]}, {event:2}, {event:null}, {event:1}];
            return placeShots(shots,candidates,[90,90,90,60].map(frames=>({frames})));
        }""")
        browser.close()
    assert rows[0]["event"] == 3 and rows[0]["primary"] == 1
    assert rows[0]["repeatUs"] == rows[1]["repeatUs"] == 0
    assert rows[2]["gap"] and "choice" not in rows[2]
    assert rows[3]["repeatUs"] > 0
