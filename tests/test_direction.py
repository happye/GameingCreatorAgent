import pytest
from test_inspection_http import workspace

from gamingcreator.application.direction import Direction


def test_writing_guidance_applies_only_to_unlocked_scripts_and_checks_source_numbers():
    payload = dict(
        mode="自动",
        script="跳过平台",
        instruction="",
        lockedLines=[],
        events=[[1, 1, 0, 2500, "跳到另一侧"]],
    )
    draft = Direction.create(payload).request()
    assert "开头三秒" in draft.system and "不替作者编造" in draft.system
    locked = Direction.create(
        dict(payload, lockedLines=["跳过平台"], knowledge=[{"text": "平台攻略"}])
    )
    assert "开头三秒" not in locked.request().system
    shot = dict(event=1, role="演示", why="演示落点", knowledgeIndex=1)
    plan = dict(title="跳跃", direction="看落点", shots={"1": shot})
    assert locked.validate(plan)["shots"][0]["line"] == "跳过平台"
    with pytest.raises(ValueError, match="未知参考资料"):
        locked.validate(dict(plan, shots={"1": dict(shot, knowledgeIndex=2)}))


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
            const candidates = [1,1,7].map((second,i)=>({run,imageUs:[(second+0.5)*1e6],
                event:{eventId:String(i),startUs:second*1e6,endUs:(second+1)*1e6}}));
            const shots = [{event:1,alternatives:[3]}, {event:2}, {event:null}, {event:1}];
            return placeShots(shots,candidates,[90,90,90,60].map(frames=>({frames})));
        }""")
        browser.close()
    assert rows[0]["event"] == 3 and rows[0]["primary"] == 1
    assert rows[0]["repeatUs"] == rows[1]["repeatUs"] == 0
    assert rows[2]["gap"] and "choice" not in rows[2]
    assert rows[3]["repeatUs"] > 0


@pytest.mark.browser
def test_director_source_ranges_keep_a_cited_image(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        rows = page.evaluate("""async () => {
            const {placeShots} = await import('/assets/studio/direction.js');
            const run = {id:'a',sourceSha256:'file',durationUs:12000000,
                sourceClock:{videoStartUs:0,videoEndUs:12000000}};
            const candidates = [
                [4000000,10000001,[4000000,10000000]],
                [0,6000000,[4000000]],
                [0,6000000,[]],
                [10000000,11000001,[11000000]],
            ].map(([startUs,endUs,imageUs],i)=>({run,imageUs,
                event:{eventId:String(i),startUs,endUs}}));
            return [{event:1},{event:2},{event:3,alternatives:[4]},{event:3}].map(shot =>
                placeShots([shot],candidates,[{frames:60}])[0]);
        }""")
        browser.close()
    first, edge = [row["choice"]["clip"] for row in rows[:2]]
    assert (first["startUs"], first["endUs"]) == (4_000_000, 6_000_000)
    # An image at endUs is outside a half-open source range.
    assert (edge["startUs"], edge["endUs"]) == (2_000_001, 4_000_001)
    assert (rows[2]["event"], rows[2]["primary"]) == (4, 3)
    assert rows[3]["gap"] and "choice" not in rows[3]


@pytest.mark.browser
def test_director_transition_uses_source_lead_and_preserves_recorded_clock(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        result = page.evaluate("""async () => {
            const {chooseEffects} = await import('/assets/studio/direction.js');
            const {shotOptions} = await import('/assets/studio/effects.js');
            const {editTimeline} = await import('/assets/studio/preview.js');
            const clips = [0,3,6].map((s,i)=>({clipId:String(i),runId:"a",sourceSha256:"file",
                startUs:s*1e6,endUs:(s+2)*1e6,availableLeadUs:i===1?300000:0,
                speed:{numerator:1,denominator:1},transitionIn:{type:"cut",frames:0}}));
            const facts = [{run:{id:"a",sourceSha256:"file"},fact:"转到城镇",
                event:{startUs:0,endUs:8000000}}];
            const state = {clips,audio:{narration:{},mix:{}},overlays:[],subtitleOverrides:[]};
            const options = locks=>shotOptions(state,locks,facts,[],30,1280,720)
                .map(s=>s.options.includes("fadeblack"));
            const plan = {rows:clips.map(clip=>({choice:{clip}}))};
            const effect = {shot:2,transitionIn:{type:"fadeblack",frames:9}};
            const project = effects=>{
                const version=chooseEffects(plan,effects);
                const edited=version.rows.map(({choice},i)=>({...choice.clip,
                    transitionIn:effects.find(e=>e.shot===i+1)?.transitionIn}));
                return editTimeline(edited,30).map(c=>[c.startUs,c.outStartFrame+c.transitionFrames,
                    c.outStartFrame+c.outFrames]);
            };
            return [options({}),options({"clip:0":true}),project([effect]),project([])];
        }""")
        browser.close()
    assert result[0] == [False, True, False]
    assert result[1] == [False, False, False]
    assert result[2] == [[0, 0, 60], [2700000, 60, 120], [6000000, 120, 180]]
    assert result[3] == [[0, 0, 60], [3000000, 60, 120], [6000000, 120, 180]]


@pytest.mark.browser
def test_director_insert_needs_prepared_duration_and_keeps_narration_clock(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        result = page.evaluate("""async () => {
            const {chooseEffects} = await import('/assets/studio/direction.js');
            const {shotOptions} = await import('/assets/studio/effects.js');
            const clips = [60,90,60].map((frames,i) => ({
                clipId:String(i),runId:'game',sourceSha256:'game-source',startUs:i*4e6,
                endUs:i*4e6+frames*1e6/30,speed:{numerator:1,denominator:1},
                transitionIn:{type:'cut',frames:0},scriptDraft:'演示技能和结果',
            }));
            const facts = [{run:{id:'game',sourceSha256:'game-source'},fact:'确实有技能',
                event:{startUs:0,endUs:12e6}}];
            const run = {id:'insert',sourceSha256:'cutaway-source',durationUs:2500000,
                sourceClock:{videoStartUs:500000,videoEndUs:2500000}};
            const state = {clips,insert:{run,description:'解释技能'},
                audio:{narration:{},mix:{}},overlays:[],subtitleOverrides:[]};
            const options = locks => shotOptions(state,locks,facts,[],30,1280,720)
                .map(shot => shot.options.includes('insert'));
            const asset = {receiptSha256:'unchanged-wav'};
            const plan = {asset,rows:clips.map((clip,i)=>({choice:{clip},startFrame:[0,60,150][i]}))};
            const insert = {shot:3,why:'介绍技能',insert:{choice:{clip:{runId:'insert',
                sourceSha256:'cutaway-source',startUs:500000,endUs:2500000}},name:'独立短片'}};
            const used = chooseEffects(plan,[insert]), rejected = chooseEffects(plan,[]);
            return [options({}),options({first:true,'clip:2':true}),
                used.rows.map(row=>[row.choice.clip.runId,row.startFrame]),
                rejected.rows.map(row=>row.choice.clip.runId),
                used.asset.receiptSha256,used.rows[2].name];
        }""")
        browser.close()
    assert result == [
        [True, False, True],
        [False, False, False],
        [["game", 0], ["game", 60], ["insert", 150]],
        ["game", "game", "game"],
        "unchanged-wav",
        "独立短片",
    ]


@pytest.mark.browser
def test_director_external_fx_binds_its_own_plate_and_respects_layer_locks(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        result = page.evaluate("""async () => {
            const {bindSuppliedVisual, shotOptions}=await import('/assets/studio/effects.js');
            const {chooseEffects}=await import('/assets/studio/direction.js');
            const fx = {name:"silhouette.gif",description:"显示外部光效",
                asset:{kind:"image",assetId:"f".repeat(32),assetReceiptSha256:"a".repeat(64),
                    width:128,height:72,animated:true}};
            const clip = {clipId:"original",runId:"game",sourceSha256:"original-sha",
                startUs:500000,endUs:2500000,scriptDraft:"护盾生效",
                speed:{numerator:1,denominator:1},transitionIn:{type:"cut",frames:0}};
            const state = {fx,clips:[clip,clip],audio:{narration:{},mix:{}},
                overlays:[],subtitleOverrides:[]};
            const facts = [{run:{id:"game",sourceSha256:"original-sha"},fact:"护盾生效",
                event:{startUs:500000,endUs:2500000}}];
            const options = locks=>shotOptions(state,locks,facts,[],30,1280,720);
            const shot = options({})[1];
            const effect = {...bindSuppliedVisual("fx",fx,shot,30,1280,720),kind:"fx",shot:2};
            const plan = {asset:{receiptSha256:"original-wav"},rows:state.clips.map((clip,i)=>({
                choice:{clip},startFrame:i*60,frames:60,
            }))};
            const chosen = chooseEffects(plan,[effect]), rejected = chooseEffects(plan,[]);
            return [shot.options.includes("fx"),shot.options.includes("sticker"),
                options({layers:true})[1].options.includes("fx"),effect.name,effect.layer.assetId,
                effect.layer.assetReceiptSha256,[effect.layer.x,effect.layer.y,effect.layer.width],
                [effect.layer.startFrame,effect.layer.endFrame],chosen.effects.length,
                rejected.effects.length,chosen.rows[1].choice.clip.runId,chosen.asset.receiptSha256];
        }""")
        browser.close()
    assert result == [
        True,
        False,
        False,
        "外部画面特效 · silhouette.gif",
        "f" * 32,
        "a" * 64,
        [0, 0, 10000],
        [60, 120],
        1,
        0,
        "game",
        "original-wav",
    ]
