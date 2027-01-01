import json

import pytest
from test_analysis_jobs_http import post
from test_inspection_http import workspace

from gamingcreator.application.direction import Direction
from gamingcreator.infrastructure.creation_reasoning_provider import (
    DeepSeekCreationReasoningProvider,
)


def test_multisource_direction_preserves_candidates_over_64_kib(tmp_path):
    project = "artifacts/project"
    (tmp_path / project).mkdir(parents=True)
    (tmp_path / project / "timeline.sqlite3").touch()
    with workspace(tmp_path) as base:
        status, _, body = post(
            base, "/api/creation/works", dict(projectId=project, requestId="a" * 32)
        )
        assert status == 200
        events = [
            [i + 1, i % 2 + 1, i * 1000, i * 1000 + 1000, "玩家走上台阶" * 15] for i in range(220)
        ]
        value = dict(
            action="prepare_direction",
            projectId=project,
            workId=json.loads(body)["work"]["workId"],
            payload=dict(
                mode="自动", instruction="", script="", lockedLines=["走上台阶。"], events=events
            ),
        )
        assert len(json.dumps(value)) > 65536
        status, _, body = post(base, "/api/creation/reasoning", value)
        assert status == 200
        assert json.loads(json.loads(body)["payloadPreview"]["user"])["events"] == events
        value["payload"]["script"] = "a" * 262_144
        assert post(base, "/api/creation/reasoning", value)[0] == 400


def test_review_only_admits_quotes_from_the_referenced_picture():
    request = dict(
        mode="攻略",
        script="",
        instruction="",
        lockedLines=["趁首领停手时攻击弱点。"],
        events=[[1, 1, 0, 2000, "女孩收集星星"], [2, 2, 1000, 3000, "首领停手，玩家击中弱点"]],
        review=[[1, 1, 0, "", 0, 2000]],
    )
    snapshot = Direction.create(request)
    proof = "首领停手，玩家击中弱点"
    shot = dict(role="实证", need="攻击首领弱点", why="画面可见", matches=[[1, proof]])

    def check(**change):
        return snapshot.validate(
            dict(title="试剪", direction="攻略", shots={"1": dict(shot, **change)})
        )["shots"][0]

    assert check()["event"] is None
    assert check(matches=[[0, proof], [True, proof], [3, proof]])["event"] is None
    assert check(need="")["event"] is None
    assert check(matches=[])["need"] == "攻击首领弱点"
    assert check(matches=[[2, proof]], why="可见攻击，未见命中弱点")["event"] is None
    assert check(matches=[[2, proof]], why="非直接实证")["event"] is None
    assert check(matches=[[2, proof]], need="首领五个形态")["event"] is None
    second = check(matches=[[1, proof], [2, proof]])
    assert second["event"] == 2 and second["proof"] == {"2": proof}
    assert second["alternatives"] == [] and second["line"] == request["lockedLines"][0]
    with pytest.raises(ValueError, match="句数"):
        Direction.create(dict(request, review=[]))


def test_studio_direction_prompts_reach_the_provider():
    provider = DeepSeekCreationReasoningProvider(
        approval=None,
        ledger=None,
        recorder=None,
        reservation_cny=None,
    )
    data = dict(
        mode="自动",
        script="",
        instruction="",
        lockedLines=["山谷里有条小溪。"],
        events=[[1, 1, 1000, 2000, "山谷里溪水流过"]],
    )
    for extra in (
        dict(lockedLines=[]),
        dict(lockedLines=[], targetSeconds=180),
        dict(knowledge=[{"text": "游戏简介"}]),
        dict(review=[[1, 1, 0, "", 1000, 1000]]),
    ):
        request = Direction.create(dict(data, **extra)).request()
        assert provider._payload(request)["messages"][1]["content"] == request.user


@pytest.mark.browser
def test_automatic_source_selection_and_missing_footage(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        files, missing = page.evaluate("""async () => {
            const {defaultSources,recut,MissingShots}=await import('/assets/studio/direction.js');
            const {h,render}=await import('/assets/vendor/preact.module.js');
            const runs = ["failed","pending","completed","completed","completed","failed"].map((status,i)=>({
                status,completedEligible:status==="completed",sourceClock:{},id:i,
                sourceName:(i===4?"别的游戏":"同一游戏")+i,sourceSha256:["a","b","b","a","c","d"][i]
            }));
            const shots=[{event:null,line:"攻击弱点",need:"攻击首领弱点",why:"未看到首领"}];
            const plan=await recut({rows:[{event:1}]},[],shots,[{text:"攻击弱点",startFrame:0,frames:60}],
                [""],new AbortController().signal,"audit");
            const host=document.createElement("div");
            document.body.append(host);
            render(h(MissingShots,{plan,pending:true}),host);
            return [defaultSources(runs,"同一游戏").map(r=>r.id),plan];
        }""")
        msg = page.get_by_role("alert", name="缺少的画面")
        msg.get_by_text("0分0秒 · 攻击首领弱点").click(timeout=3000)
        assert "未看到首领" in msg.inner_text() and "哪些画面还没分析完" in msg.inner_text()
        browser.close()
    assert files == [3, 2, 5]
    assert missing["review"]["after"]["gaps"] == 1
    assert missing["rows"][0]["gap"] == "攻击首领弱点"
    assert "choice" not in missing["rows"][0]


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
            const cuts=[{event:1},{event:2},{event:3,alternatives:[4]},{event:3}].map(shot =>
                placeShots([shot],candidates,[{frames:60}])[0]);
            candidates[0].blackIntervals=[{startUs:3900000,endUs:4500000}];
            cuts.push(placeShots([{event:1}],candidates,[{frames:60}])[0]);
            candidates[0].blackIntervals.push({startUs:9700000,endUs:10100000});
            cuts.push(placeShots([{event:1,alternatives:[4]}],candidates,[{frames:60}])[0]);
            return cuts;
        }""")
        browser.close()
    assert rows[4]["choice"]["clip"]["startUs"] >= 4500000
    assert rows[5]["event"] == 4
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


def test_long_recording_keeps_review_ids_and_separates_context_from_proof(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        result = page.evaluate("""async () => {
            const {directionInput,supportingShots}=await import('/assets/studio/direction.js');
            const {availableVersions}=await import('/assets/studio/recordings.js');
            const runs=[{id:"a"},{id:"b"}];
            const candidates=Array.from({length:3600},(_,i)=>({run:runs[i%2],
                event:{eventId:i,startUs:i*1e6,endUs:(i+1)*1e6},fact:"走过广场。".repeat(30)}));
            candidates[3511].fact="敌人发动攻击";
            const base={lockedLines:["战斗方面"],mode:"自动",script:"",instruction:"",
                review:[[1,3520,0,"",0,1500]]};
            const {payload,restore}=directionInput(candidates,runs,base);
            const selected=payload.events.find(e=>e[4]==="敌人发动攻击")[0];
            const shot=restore({event:selected,alternatives:[payload.review[0][1]],
                proof:{[selected]:"发动攻击"}});
            const [support]=supportingShots([{event:null,need:"战斗章节标题",line:"战斗方面"}],
                {rows:[{event:1}]},candidates);
            const pending={status:"pending",preparedPreview:true,sourceSha256:"s",analysisKey:"a"};
            const versions=availableVersions([{...pending,id:1},{...pending,id:2},
                {...pending,id:3,analysisKey:"b"},{id:4,sourceSha256:"s",analysisKey:"a",
                completedEligible:true}]);
            return {payload,shot,support,versions:versions.map(x=>x.id)};
        }""")
        browser.close()
    payload = result["payload"]
    assert len(Direction.create(payload).request().user.encode()) <= 165000
    assert {e[1] for e in payload["events"]} == {1, 2}
    assert result["shot"] == dict(event=3512, alternatives=[3520], proof={"3512": "发动攻击"})
    assert result["support"]["event"] == 3512
    assert result["support"]["supporting"] and not result["support"]["proof"]
    assert result["versions"] == [3, 4]


def test_target_duration_is_opt_in_and_does_not_change_locked_scripts():
    payload = dict(mode="自动", script="", instruction="", lockedLines=[],
                   events=[[i, 1, 100, 200, "看流星"] for i in range(1, 24)])
    ordinary = Direction.create(payload).request()
    full = Direction.create(dict(payload, targetSeconds=180)).request()
    assert ordinary.prompt_version == "direction-prompt-v7"
    assert full.prompt_version == "direction-prompt-v8"
    assert "规划20镜" in full.system and "6至9镜" not in full.system
    for extra in (dict(targetSeconds=181), dict(targetSeconds=90, lockedLines=["定稿。"])):
        with pytest.raises(ValueError):
            Direction.create(dict(payload, **extra))
