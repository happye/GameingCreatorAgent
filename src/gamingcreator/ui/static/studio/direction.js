import {h} from "../vendor/preact.module.js";
import {useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {measure, freeVoices, createVersion} from "./script-first.js";
import {factsOf} from "./basket.js";

const html = htm.bind(h);
const reason = (body,signal) => client.api("/api/creation/reasoning", {}, {body,signal});

// The model can cite a candidate, never issue a source seek or a render command.
export function placeShots(shots, candidates, rows) {
    const result=shots.map((shot,i)=>({...shot,...rows[i],gap:"缺少对应事件"}));
    // Pack on each source clock. Reserve room for later beats before centring
    // the earlier ones, especially when the reveal is at the end of a file.
    const groups=new Map();
    for (const shot of result) {
        const item=candidates[shot.event-1];
        if (!item) continue;
        const {run,event}=item;
        if (!groups.has(run.sourceSha256)) groups.set(run.sourceSha256,[]);
        groups.get(run.sourceSha256).push({shot,item,center:(event.startUs+event.endUs)/2,duration:Math.ceil(shot.frames*1e6/30)});
    }
    for (const group of groups.values()) {
        group.sort((a,b)=>a.center-b.center);
        const run=group[0].item.run;
        let end=Math.min(run.durationUs,run.sourceClock.videoEndUs);
        const chosen=new Set();
        for (const beat of [...group].reverse()) {
            const {event}=beat.item;
            const witness=Math.min(beat.duration,event.endUs-event.startUs,333333);
            beat.min=Math.max(run.sourceClock.videoStartUs,event.startUs+witness-beat.duration);
            beat.max=Math.min(end-beat.duration,event.endUs-witness);
            if (beat.min>beat.max || chosen.has(event.eventId)) {
                beat.shot.gap="证据重复或原片不足以容纳实测旁白";
                continue;
            }
            chosen.add(event.eventId);
            end=beat.max;
            beat.ok=true;
        }
        let first=run.sourceClock.videoStartUs;
        for (const {shot,item,center,duration,min,max,ok} of group) {
            if (!ok) continue;
            const startUs=Math.max(min,first,Math.min(max,Math.floor(center-duration/2)));
            const clip={runId:run.id,sourceSha256:run.sourceSha256,startUs,endUs:startUs+duration};
            first=clip.endUs;
            delete shot.gap;
            Object.assign(shot,{choice:{clip},eventId:item.event.eventId,name:run.sourceName,fact:item.fact,url:item.url});
        }
    }
    // Closely spaced actions can use a distinct replay of the cited instant.
    for (const shot of result.filter(s=>s.gap && candidates[s.event-1])) {
        const item=candidates[shot.event-1];
        const {run,event}=item;
        const duration=Math.ceil(shot.frames*1e6/30);
        const latest=Math.min(run.durationUs,run.sourceClock.videoEndUs)-duration;
        const startUs=Math.max(run.sourceClock.videoStartUs,Math.min(latest,Math.floor((event.startUs+event.endUs-duration)/2)));
        if (startUs>latest || result.some(s=>s.choice?.clip.runId===run.id && s.choice.clip.startUs===startUs && s.frames===shot.frames)) continue;
        delete shot.gap;
        Object.assign(shot,{role:"回放 · "+shot.role,why:"动作集中，回放对应区间。"+shot.why,
            choice:{clip:{runId:run.id,sourceSha256:run.sourceSha256,startUs,endUs:startUs+duration}},
            eventId:event.eventId,name:run.sourceName,fact:item.fact,url:item.url});
    }
    return result;
}

export async function directionCandidates(project,runs,signal) {
    const candidates=[];
    for (const run of runs) {
        const view=await client.inspect(project,run.id,signal,!run.completedEligible);
        if (!client.matchesInspection(view,project,run)) throw Error("素材版本已变化，请重新读取。");
        for (const event of view.timeline) {
            const fact=factsOf(event).join(" ").slice(0,200);
            if (fact && event.evidenceIds?.length && event.endUs>event.startUs && event.modality!=="audio")
                candidates.push({run,event,fact,url:view.media.videoUrl});
        }
    }
    if (!candidates.length) throw Error("待补画面。未找到有证据的事件。");
    return candidates;
}

export async function direct({project,workId,runs,mode,script,instruction,locked,maxSeconds},signal,progress) {
    if (!workId || !runs.length) throw Error("请新建或选择作品，并勾选已分析的原片。");
    if (locked && !script.trim()) throw Error("请先输入要锁定的稿件。");
    if (new Set(runs.map(r=>r.sourceSha256)).size!==runs.length) throw Error("同一录像只选一个分析版本。");
    const candidates=await directionCandidates(project,runs,signal);
    const {id,problem}=await freeVoices(signal);
    if (problem) throw Error(problem);
    const record=text=>measure(project,text,id,signal,()=>signal.throwIfAborted(),maxSeconds);
    const measured=locked && script.trim() ? await record(script.trim()) : null;
    const payload={mode,script,instruction,lockedLines:measured?measured.rows.map(r=>r.text.trim()):[],
        events:candidates.map(({run,event,fact},i)=>[i+1,runs.indexOf(run)+1,Math.round(event.startUs/1000),Math.round(event.endUs/1000),fact])};
    progress("正在按稿件和画面选择剪辑方向…");
    const q=await reason({action:"prepare_direction",projectId:project,workId,payload},signal);
    if (!q.budget.eligible) throw Error("本次超出自动预算，未发送。");
    const result=await reason({action:"execute_budget",preparedHash:q.preparedHash,snapshotFingerprint:q.snapshotFingerprint},signal);
    if (!result.direction) throw Error("导演提案未通过校验，未采用。"+(result.failureStage||result.errorCode||""));
    const {shots,title,direction}=result.direction;
    progress("正在用本机旁白测时…");
    const voice=measured || await record(shots.map(s=>s.line.trim()).join("\n"));
    // One beat may contain several punctuation-delimited speech spans.
    let cursor=0;
    const rows=shots.map(shot=>{
        const startFrame=cursor;
        let spoken="";
        while (voice.rows.length && spoken.trim()!==shot.line.trim()) {
            const row=voice.rows.shift();
            spoken+=row.text;
            cursor=row.startFrame+row.frames;
        }
        if (spoken.trim()!==shot.line.trim()) throw Error("分镜与实测旁白断句不一致。");
        return {text:spoken,startFrame,frames:cursor-startFrame};
    });
    return {title,direction,audioMix:{sourceGainDb:-30,ducking:"off",bgm:null},preparedHash:q.preparedHash,asset:voice.asset,rows:placeShots(shots,candidates,rows)};
}

export function DirectionPanel({project,workId,runs,blocked,onOpen,game}) {
    const [mode,setMode]=useState("自动"),[script,setScript]=useState(""),[instruction,setInstruction]=useState("");
    const [limit,setLimit]=useState(false);
    const [ids,setIds]=useState([]),[locked,setLocked]=useState(false),[plan,setPlan]=useState(null);
    const [busy,setBusy]=useState(false),[status,setStatus]=useState("");
    const eligible=runs.filter(r=>!r.removed && r.sourceClock);
    const run=async fn=>{
        const signal=new AbortController().signal;
        setBusy(true);setStatus("");
        try {await fn(signal);} catch(e){setStatus(e.message);} finally{setBusy(false);}
    };
    const selected=eligible.filter(r=>ids.includes(r.id));
    return html`<details id="direction-panel"><summary>策划 · 剪辑方向</summary>
        <fieldset disabled=${blocked||busy} onInput=${()=>{setPlan(null);setStatus("");}}>
        <label>创作类型<select class="select" value=${mode} onChange=${e=>setMode(e.target.value)}>${["自动","攻略","故事","高光"].map(m=>html`<option>${m}</option>`)}</select></label>
        ${eligible.map(r=>html`<label class="check"><input type="checkbox" data-source=${r.id} checked=${ids.includes(r.id)}
          onChange=${e=>setIds(e.target.checked?[...ids,r.id]:ids.filter(i=>i!==r.id))}/>${r.sourceName} · ${r.id.slice(0,6)}</label>`)}
        <label>参考稿或定稿<textarea class="input" rows="4" value=${script} onInput=${e=>setScript(e.target.value)}></textarea></label>
        <label class="check"><input type="checkbox" checked=${locked} onChange=${e=>setLocked(e.target.checked)}/>锁定稿件和顺序</label>
        <label class="check"><input type="checkbox" checked=${limit} onChange=${e=>setLimit(e.target.checked)}/>评测限时 3 分钟 · Windows 本机配音缩短句尾静音，逐档提速，保留全文</label>
        <label>创作要求<textarea class="input" value=${instruction} onInput=${e=>setInstruction(e.target.value)}></textarea></label>
        </fieldset>
        <p class="hint">在新方案中试剪，保留已有版本。将稿件、要求和事件文字发给 DeepSeek，按作品预算计费。使用本机配音。</p>
        <button class="btn" disabled=${blocked||busy} onClick=${()=>run(async signal=>{
            setPlan(null);
            const result=await direct({project,workId,runs:selected,mode,script,instruction,locked,maxSeconds:limit?180:undefined},signal,setStatus);
            setPlan(result); setStatus("");
        })}>生成导演提案</button>
        <p role="status">${status}</p>
        ${plan && html`<section data-direction=${plan.preparedHash}><h3>${plan.title}</h3><p>${plan.direction} · 实测旁白 ${plan.asset.durationSeconds.toFixed(1)} 秒</p>
        ${plan.rows.map(r=>html`<details><summary>${r.role} · ${r.line}</summary><p>${r.why}</p>
          ${r.gap?html`<strong>待补 · ${r.gap}</strong>`:html`<p>${r.name} · ${(r.choice.clip.startUs/1e6).toFixed(2)}–${(r.choice.clip.endUs/1e6).toFixed(2)} 秒 · ${r.frames} 帧</p>
          <p class="hint">${r.fact}</p><video controls preload="none" style="width:100%" src=${r.url+"#t="+r.choice.clip.startUs/1e6+","+r.choice.clip.endUs/1e6}></video>`}</details>`)}
        <button class="btn" disabled=${blocked||busy||plan.rows.some(r=>r.gap)} onClick=${()=>run(async signal=>{
            setStatus("正在保存导演版本…");
            const done=await createVersion(project,workId,game||plan.title,plan,signal,()=>signal.throwIfAborted());
            setStatus("已保存 "+done.jobId);onOpen(done);
        })}>选用导演提案</button></section>`}
    </details>`;
}
