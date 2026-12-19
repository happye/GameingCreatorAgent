import {h} from "../vendor/preact.module.js";
import {useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {measure, freeVoices, createVersion} from "./script-first.js";
import {factsOf} from "./basket.js";

const html = htm.bind(h);
const reason = (body,signal) => client.api("/api/creation/reasoning", {}, {body,signal});

// Measure repeat exposure on the original source clock, including different event IDs.
function reserve(used, clip) {
    const intervals=used.get(clip.sourceSha256) || [];
    const merged=[];
    for (const [start,end] of [...intervals,[clip.startUs,clip.endUs]].sort((a,b)=>a[0]-b[0])) {
        const last=merged.at(-1);
        if (last && start<=last[1]) last[1]=Math.max(last[1],end);
        else merged.push([start,end]);
    }
    used.set(clip.sourceSha256,merged);
}

function repeated(used,{sourceSha256,startUs,endUs}) {
    return (used.get(sourceSha256)||[]).reduce((n,[a,b])=>n+Math.max(0,Math.min(b,endUs)-Math.max(a,startUs)),0);
}

export function markRepeats(rows) {
    const seen=new Map();
    for (const row of rows) {
        if (!row.choice) continue;
        row.repeatUs=repeated(seen,row.choice.clip);
        reserve(seen,row.choice.clip);
    }
}

export function placeShots(shots, candidates, rows) {
    const result=shots.map((shot,i)=>({...shot,...rows[i],gap:"缺少对应事件"}));
    const used=new Map();
    // A unique match gets first pick. Flexible lines can then move to other verified events.
    const beats=result.map(shot=>{
        const duration=Math.ceil(shot.frames*1e6/30);
        const options=[];
        if (shot.event) shot.gap="原片不足以容纳实测旁白";
        for (const id of [shot.event,...(shot.alternatives||[])]) {
            const item=candidates[id-1];
            if (!item) continue;
            const {run,event}=item;
            const witness=Math.min(duration,event.endUs-event.startUs,333333);
            const min=Math.max(run.sourceClock.videoStartUs,event.startUs+witness-duration);
            const max=Math.min(Math.min(run.durationUs,run.sourceClock.videoEndUs)-duration,event.endUs-witness);
            if (min<=max) options.push({id,item,min,max,center:Math.floor((event.startUs+event.endUs-duration)/2)});
        }
        return {shot,options,duration};
    });
    beats.sort((a,b)=>a.options.length-b.options.length || b.duration-a.duration);
    for (const {shot,options,duration} of beats) {
        let best;
        for (const {id,item,min,max,center} of options) {
            const {run}=item;
            // Overlap changes slope only at a used boundary or one duration before it.
            const edges=(used.get(run.sourceSha256)||[]).flatMap(([a,b])=>[a-duration,a,b-duration,b]);
            const starts=new Set([center,min,max,...edges].map(x=>Math.max(min,Math.min(max,x))));
            for (const startUs of [...starts].sort((a,b)=>Math.abs(a-center)-Math.abs(b-center))) {
                const clip={runId:run.id,sourceSha256:run.sourceSha256,startUs,endUs:startUs+duration};
                const overlap=repeated(used,clip);
                if (best && overlap>=best.overlap) continue;
                if (result.some(s=>s.choice?.clip.sourceSha256===clip.sourceSha256 &&
                    s.choice.clip.startUs===startUs && s.choice.clip.endUs===clip.endUs)) continue;
                best={id,item,clip,overlap};
                if (!overlap) break;
            }
            if (best?.overlap===0) break;
        }
        if (!best) continue;
        const {id,item,clip}=best;
        if (id!==shot.event) {
            shot.primary=shot.event;
            shot.why="改用第 "+id+" 号备选，避开已占用画面。依据："+item.fact;
        }
        delete shot.gap;
        Object.assign(shot,{event:id,choice:{clip},eventId:item.event.eventId,name:item.run.sourceName,fact:item.fact,url:item.url});
        reserve(used,clip);
    }
    markRepeats(result);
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
        <p>同源重复 ${(plan.rows.reduce((n,r)=>n+(r.repeatUs||0),0)/1e6).toFixed(1)} 秒 · ${plan.rows.filter(r=>r.primary).length} 镜选用备选画面</p>
        ${plan.rows.map(r=>html`<details><summary>${r.repeatUs?"回放 "+(r.repeatUs/1e6).toFixed(1)+" 秒 · ":""}${r.role} · ${r.line}</summary><p>${r.why}</p>
          ${r.gap?html`<strong>待补 · ${r.gap}</strong>`:html`<p>${r.name} · ${(r.choice.clip.startUs/1e6).toFixed(2)}–${(r.choice.clip.endUs/1e6).toFixed(2)} 秒 · ${r.frames} 帧</p>
          <p class="hint">${r.fact}</p><video controls preload="none" style="width:100%" src=${r.url+"#t="+r.choice.clip.startUs/1e6+","+r.choice.clip.endUs/1e6}></video>`}</details>`)}
        <button class="btn" disabled=${blocked||busy||plan.rows.some(r=>r.gap)} onClick=${()=>run(async signal=>{
            setStatus("正在保存导演版本…");
            const done=await createVersion(project,workId,game||plan.title,plan,signal,()=>signal.throwIfAborted());
            setStatus("已保存 "+done.jobId);onOpen(done);
        })}>选用导演提案</button></section>`}
    </details>`;
}
