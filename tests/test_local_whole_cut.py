import pytest
from test_inspection_http import workspace


@pytest.mark.browser
def test_local_cut_binds_events_and_preserves_voice_clock(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        result = page.evaluate("""async ()=>{
          const m=await import('/assets/studio/direction.js');
          if (m.lostCue("坐上红屋顶。","五个人坐在红屋顶","骑车")!=="红屋顶" ||
              m.lostCue("坐上红屋顶。","五个人坐在红屋顶","红屋顶")!=="") throw Error("lost clue");
          const ids=new Map([[JSON.stringify(['a','e']),1],[JSON.stringify(['b','e']),2]]);
          const pick=m.localPicks({text:'跳跃获得材料'},['b','a','b','c'].map(id=>({run:{id},candidate:{eventId:'e'}})),ids);
          const rows=['a','b','a'].map((id,i)=>({startFrame:i*330,frames:330,availableLeadUs:500000,witnessUs:1000000,
             localMatch:true,line:i===0?'跳跃获得材料':'走进小镇',fact:i===0?'角色在钓鱼':i===2?'获得 64 个道具':'小镇街道',
             choice:{clip:{sourceSha256:id,startUs:500000,endUs:11500000}}}));
          const shot={line:"屋顶看流星。",event:1,alternatives:[2,3],supporting:true};
          const [review]=m.reviewLocalShots([shot],[{event:1}],
            [{fact:"骑车"},{fact:"屋顶划过流星"},{fact:"屋顶有猫"}]);
          if (review.event!==2 || review.alternatives.length || !review.supporting ||
              review.reviewFrom!==1 || shot.event!==1) throw Error("review");
          const weak={...shot,line:"翻肚皮的小猫"};
          if (m.reviewLocalShots([weak],[{event:1}],[{fact:"草地"},{fact:"旁边的小河"}])[0]!==weak)
            throw Error("cross-word false positive");
          const empty={...shot,line:"尚无依据"};
          if (m.reviewLocalShots([empty],[{event:1}],[{fact:"骑车"}])[0]!==empty)
            throw Error("unsupported change");
          const effects=m.localEffects(rows);
          const plan=m.chooseEffects({rows},effects);
          return [pick.event,pick.alternatives,effects.map(e=>e.shot),plan.rows[1].choice.clip.startUs,
              rows[1].choice.clip.startUs,m.localReview(plan.rows)[0].reasons,m.localReview(plan.rows)[1].start];
        }""")
        assert result == [2, [1], [2], 200000, 500000, ["描述未见跳跃", "描述未见取得物品"], 11]
        browser.close()


@pytest.mark.browser
def test_local_mode_rejects_incomplete_sources_without_cloud(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        page.evaluate("""async ()=>{
          const {DirectionPanel}=await import('/assets/studio/direction.js');
          const {render,h}=await import('/assets/vendor/preact.module.js');
          const host=document.createElement('div');
          host.id='local-test';document.body.prepend(host);
          render(h(DirectionPanel,{workId:'a',project:'p',game:'测试',runs:[
            {id:'b',sourceName:'测试.mp4',sourceClock:{},status:'failed',completedEligible:false}
          ]}),host);
        }""")
        root = page.locator("#local-test")
        root.locator("summary").first.click()
        root.get_by_text("本机按稿粗剪", exact=True).click()
        root.locator("textarea").first.fill("走进小镇")
        assert root.get_by_text("生成本机粗剪", exact=True).is_disabled()
        assert "分析完整" in root.inner_text()
        assert "DeepSeek" not in root.inner_text()
        browser.close()


@pytest.mark.browser
def test_align_keeps_audio_and_flags_incomplete_evidence(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        result = page.evaluate("""async ()=>{
          const {alignShot}=await import('/assets/studio/align-shot.js');
          const {missingCues,reviewLocalShots}=await import('/assets/studio/direction.js');
          const clip={startUs:20100001,endUs:29866668};
          const row={startFrame:3456,frames:293,witnessUs:27900001,choice:{clip}};
          const plan={rows:[row],local:true,effects:[]};
          const next=alignShot(plan,0,27.900001,118.86);
          const [a,b]=next.rows;
          const rejected=[];
          for(const args of [[27,20],[22,116.99],[33,119]]) {
            try {alignShot(plan,0,...args)} catch(e) {rejected.push(true)}
          }
          const shot={line:"跳跃获得材料",event:1,alternatives:[2]};
          const reviewed=reviewLocalShots([shot],[{event:1}],
            [{fact:"钓鱼获得材料"},{fact:"跳跃，拾取材料"}]);
          return [a.frames+b.frames,b.startFrame+b.frames,
              a.choice.clip.startUs===b.choice.clip.endUs,
              Math.floor((a.choice.clip.endUs-a.choice.clip.startUs)*30/1e6)===a.frames,
              Math.floor((b.choice.clip.endUs-b.choice.clip.startUs)*30/1e6)===b.frames,
              !!a.witnessUs,!!b.witnessUs,plan.rows.length,rejected.length,
              missingCues("伤害 1,024","伤害 10240"),missingCues("屋顶看流星","屋顶夜空"),
              missingCues("伤害1024","伤害1,024"), reviewed[0].event];
        }""")
        assert result == [293, 3749, True, True, True, True, False, 1, 3,
                          ["数字 1024"], ["流星"], [], 2]
        browser.close()


@pytest.mark.browser
def test_local_review_binds_numbers_to_damage_and_combo(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        result = page.evaluate("""async ()=>{
            const {missingCues,reviewLocalShots}=await import('/assets/studio/direction.js');
            const line="12连击，累计伤害8425";
            const facts=["连击12，累计伤害9999，生命8425","累计伤害12，连击8425",
                "连击 12，累计伤害 DAMAGE：８，４２５点","连击12，没有累计伤害8425"];
            const reviewed=reviewLocalShots([{line,event:1,alternatives:[2,3,4]}],
                [{event:1}],facts.map(fact=>({fact})));
            const incomplete=reviewLocalShots([{line,event:1,alternatives:[2]}],[{event:1}],
                [{fact:facts[0]},{fact:"连击12，累计伤害不清楚"}]);
            return [incomplete[0].event,incomplete[0].alternatives,reviewed[0].event,reviewed[0].alternatives,
                facts.map(f=>missingCues(line,f)),missingCues("伤害1024","伤害1024万"),
                missingCues("伤害10%","伤害10 %")];
        }""")
        assert result == [1, [], 3, [], [["累计伤害 8425"], ["连击 12", "累计伤害 8425"], [],
                                  ["数字 8425"]], ["数字 1024"], []]
        browser.close()
