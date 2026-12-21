import "../source-clock.js";
import {checkFrames,refine,compareCuts} from "./shot-review.js";
import {h} from "../vendor/preact.module.js";
import {useEffect,useLayoutEffect,useRef,useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {prepareSketch,scoreForSpeech} from "./music_sketches.js";
import {measure, freeVoices, createVersion, assemblyMusic} from "./script-first.js";
import {fileBody,OverlayPreview} from "./overlays.js";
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
    const result=shots.map((shot,i)=>({...shot,...rows[i],gap:shot.need||"没找到对应画面"}));
    const used=new Map();
    // A unique match gets first pick. Flexible lines can then move to other verified events.
    const beats=result.map(shot=>{
        const duration=Math.ceil(shot.frames*1e6/30);
        const options=[];
        if (shot.event) shot.gap="这句配音需要 "+(duration/1e6).toFixed(1)+" 秒，相关镜头不够长。";
        for (const id of [shot.event,...(shot.alternatives||[])]) {
            const item=candidates[id-1];
            if (!item) continue;
            const {run,event}=item;
            const overlapMin=Math.min(duration,event.endUs-event.startUs,333333);
            const min=Math.max(run.sourceClock.videoStartUs,event.startUs+overlapMin-duration);
            const max=Math.min(Math.min(run.durationUs,run.sourceClock.videoEndUs)-duration,event.endUs-overlapMin);
            // Keep a cited image timestamp in the half-open cut, not just overlap with the event.
            const ranges=item.imageUs.map(us=>[Math.max(min,us-duration+1),Math.min(max,us)])
                .filter(([a,b])=>a<=b);
            if (ranges.length) options.push({id,item,ranges,center:Math.floor((event.startUs+event.endUs-duration)/2)});
        }
        return {shot,options,duration};
    });
    beats.sort((a,b)=>a.options.length-b.options.length || b.duration-a.duration);
    for (const {shot,options,duration} of beats) {
        let best;
        for (const {id,item,ranges,center} of options) {
            const {run}=item;
            // Overlap changes slope only at a used boundary or one duration before it.
            const edges=(used.get(run.sourceSha256)||[]).flatMap(([a,b])=>[a-duration,a,b-duration,b]);
            const starts=new Set(ranges.flatMap(([min,max])=>
                [center,min,max,...edges].map(x=>Math.max(min,Math.min(max,x)))));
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
            const reason=options.some(option=>option.id===shot.event)?"避开已占用画面":"首选无法保留画面证据";
            shot.why="改用第 "+id+" 号备选，"+reason+"。依据："+item.fact;
        }
        delete shot.gap;
        Object.assign(shot,{event:id,choice:{clip},eventId:item.event.eventId,name:item.run.sourceName,fact:item.fact,
            url:item.url,sourceClock:item.run.sourceClock});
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
        const imageTimes=new Map(view.evidence.filter(e=>e.kind==="image").map(e=>[e.id,e.startUs]));
        for (const event of view.timeline) {
            const fact=factsOf(event).join(" ").slice(0,200);
            if (fact && event.evidenceIds?.length && event.endUs>event.startUs && event.modality!=="audio") {
                const imageUs=event.evidenceIds.map(id=>imageTimes.get(id))
                    .filter(us=>us>=event.startUs && us<event.endUs);
                if (imageUs.length) candidates.push({run,event,fact,imageUs,url:view.media.videoUrl});
            }
        }
    }
    if (!candidates.length) throw Error("所选录像还没有可核对的画面。请到「素材」查看分析记录。");
    return candidates;
}

function eventList(candidates,runs) {
    // Share the text budget across sources. Keep both the setup and the outcome.
    const limit=Math.max(40,Math.floor(50000/candidates.length)-10);
    return candidates.map(({run,event,fact},i)=>[i+1,runs.indexOf(run)+1,
        Math.round(event.startUs/1000),Math.round(event.endUs/1000),
        fact.length<=limit?fact:fact.slice(0,Math.floor(limit/2))+"…"+fact.slice(-Math.floor(limit/2))]);
}

export function defaultSources(runs,game) {
    const byFile=new Map();
    const name=game?.trim().toLowerCase();
    for (const run of runs) {
        if (run.removed || !run.sourceClock || !(run.completedEligible || run.status==="failed")) continue;
        if (name && !run.sourceName.toLowerCase().includes(name)) continue;
        const old=byFile.get(run.sourceSha256);
        if (!old || (!old.completedEligible && run.completedEligible)) byFile.set(run.sourceSha256,run);
    }
    return [...byFile.values()];
}

export async function direct({project,workId,runs,mode,script,instruction,locked,game,maxSeconds},signal,progress) {
    if (!workId || !runs.length) throw Error("请新建或选择作品，并勾选已分析的原片。");
    if (locked && !script.trim()) throw Error("请先输入要锁定的稿件。");
    if (new Set(runs.map(r=>r.sourceSha256)).size!==runs.length) throw Error("同一录像只选一个分析版本。");
    const candidates=await directionCandidates(project,runs,signal);
    const {id,problem}=await freeVoices(signal);
    if (problem) throw Error(problem);
    const record=text=>measure(project,text,id,signal,()=>signal.throwIfAborted(),maxSeconds);
    const measured=locked && script.trim() ? await record(script.trim()) : null;
    const payload={mode,game,script,instruction,lockedLines:measured?measured.rows.map(r=>r.text.trim()):[],
        events:eventList(candidates,runs)};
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
    const draft={title,direction,audioMix:{sourceGainDb:-30,ducking:"off",bgm:null},preparedHash:q.preparedHash,asset:voice.asset,rows:placeShots(shots,candidates,rows),knowledge:q.knowledge};
    return reviewDraft(draft,candidates,{project,workId,mode,instruction,runs,game},signal,progress);
}

export async function reviewDraft(draft,candidates,{project,workId,mode,instruction,runs,game},signal,progress) {
    progress("正在检查初剪的黑场和重复画面…");
    const first=await checkFrames(draft.rows,signal);
    const timeline=draft.rows.map((r,i)=>[i+1,r.event,Math.round((r.repeatUs||0)/1000),
        first[i]||r.gap||"",r.choice?Math.round(r.choice.clip.startUs/1000):null,Math.round(r.frames*1000/30)]);
    const payload={mode,game,script:"",lockedLines:draft.rows.map(r=>r.text.trim()),
        instruction,review:timeline,events:eventList(candidates,runs)};
    progress("正在对照口播检查每个镜头…");
    const q=await reason({action:"prepare_direction",projectId:project,workId,payload},signal);
    if (!q.budget.eligible) throw Error("审片费用超出本次预算，已暂停。");
    const answer=await reason({action:"execute_budget",preparedHash:q.preparedHash,snapshotFingerprint:q.snapshotFingerprint},signal);
    if (!answer.direction) throw Error("审片结果不完整。"+(answer.failureStage||answer.errorCode||""));
    progress("正在重新安排镜头，复查改动…");
    const timings=draft.rows.map(({text,startFrame,frames})=>({text,startFrame,frames}));
    const sources=runs.map(run=>({name:run.sourceName,partial:!run.completedEligible,
        count:candidates.filter(c=>c.run.id===run.id).length}));
    return recut({...draft,sources,knowledge:q.knowledge||[]},candidates,answer.direction.shots,timings,first,signal,q.preparedHash);
}

export async function recut(draft,candidates,shots,timings,first,signal,preparedHash) {
    const next=placeShots(shots,candidates,timings);
    let rows=refine(next,candidates,first.map((issue,i)=>draft.rows[i].event===next[i].event?issue:""),repeated,reserve);
    markRepeats(rows);
    const cache=new Map();
    let last=await checkFrames(rows,signal,cache);
    const problems=last.filter(Boolean).length;
    const attempted=[rows];
    for (let round=0;round<3 && last.some((problem,i)=>problem && rows[i].choice);round++) {
        const retry=refine(rows,candidates,last,repeated,reserve,true,attempted);
        attempted.push(retry);
        markRepeats(retry);
        const checked=await checkFrames(retry,signal,cache);
        if (checked.filter(Boolean).length<last.filter(Boolean).length) {
            rows=retry;
            last=checked;
        }
    }
    for (const [i,row] of rows.entries()) {
        if (!row.choice) continue;
        const clip=row.choice.clip;
        const candidate=candidates[row.event-1];
        const quote=row.proof?.[row.event];
        row.witnessUs=candidate.imageUs.find(us=>clip.startUs<=us && us<clip.endUs);
        if (last[i] || row.witnessUs==null || !quote || !candidate.fact.includes(quote)
            || candidate.run.id!==clip.runId || candidate.event.eventId!==row.eventId) {
            row.gap=row.need || row.line;
            row.why=last[i] || "剪入的画面缺少可核对的记录。";
            delete row.choice;
            delete row.repeatUs;
            delete row.witnessUs;
            row.unverified=true;
        } else {
            row.why=quote;
        }
    }
    markRepeats(rows);
    const review=compareCuts(draft.rows,rows,first,last);
    return {...draft,rows,review:{...review,preparedHash,problems}};
}

// Build the parent ranges from the original cut each time a proposed join is toggled.
export function chooseEffects(plan, effects) {
    const rows=plan.rows.map((row,i)=>{
        const effect=effects.find(e=>e.shot===i+1);
        if (effect?.insert) return {...row,...effect.insert,why:effect.why};
        const lead=effect?.transitionIn?.frames || 0;
        const clip=row.choice.clip;
        return {...row,choice:{clip:{...clip,startUs:clip.startUs-lead*1e6/30}}};
    });
    markRepeats(rows);
    const audioMix={...plan.audioMix};
    const cue=effects.find(e=>e.sound);
    if (cue) audioMix.effect=cue.sound;
    else delete audioMix.effect;
    return {...plan,rows,effects,audioMix};
}

async function matchScore(rows, tracks, signal) {
    const durationUs=Math.round((rows.at(-1).startFrame+rows.at(-1).frames)*1e6/30);
    const cutUs=rows.slice(1).flatMap((r,i)=>{
        const a=rows[i].choice.clip,b=r.choice.clip;
        return a.runId===b.runId && a.endUs===b.startUs?[]:[Math.round(r.startFrame*1e6/30)];
    });
    const choices=tracks.filter(t=>t.licenseStatus==="user_declared")
        .sort((a,b)=>Math.abs(a.durationUs-durationUs)-Math.abs(b.durationUs-durationUs)).slice(0,6);
    if (!choices.length) throw Error("请先在声音面板加入已确认有权使用的配乐。");
    const body={durationUs,cutUs,pace:"cuts",tracks:choices.map(({trackId,trackReceiptSha256})=>({trackId,trackReceiptSha256}))};
    const {suggestions}=await client.api("/api/creation/ad-music-matches",{},{body,signal});
    const match=suggestions.find(s=>Number.isFinite(s.bpm) && s.checkedCuts>0);
    if (!match) throw Error("没有可核对切点的节拍结果，请指定曲目。");
    const track=choices.find(t=>t.trackId===match.trackId && t.trackReceiptSha256===match.trackReceiptSha256);
    if (!track) throw Error("配乐回执和当前曲库不一致，请重新选曲。");
    return track;
}

export async function finishDirection(plan, {project,workId,runs,instruction,width,height,motion,track,tracks,sticker,sound,insert,fx}, signal) {
    if (plan.rows.some(row=>row.gap)) throw Error("请先补齐画面再编排后期。");
    const output={...plan};
    if (motion) {
        const {proposeEffects}=await import("./effects.js");
        const clips=plan.rows.map(({choice:{clip}})=>{
            const run=runs.find(r=>r.id===clip.runId && r.sourceSha256===clip.sourceSha256);
            if (!run) throw Error("素材已变化，请重新生成导演提案。");
            return {...clip,availableLeadUs:clip.startUs-run.sourceClock.videoStartUs,
                speed:{numerator:1,denominator:1},transitionIn:{type:"cut",frames:0}};
        });
        const state={project,clips,sticker,sound,insert,fx,editor:{fps:30},overlays:[],subtitleOverrides:[],
            audio:{asset:plan.asset,narration:{startFrame:0},mix:plan.audioMix}};
        const proposal=await proposeEffects(state,workId,{},instruction,width,height,signal);
        output.effects=proposal.effects;
        output.effectsHash=proposal.preparedHash;
        output.insertEligible=proposal.shots.some(s=>s.options.includes("insert"));
        output.blockedEffects=proposal.blockedEffects;
    }
    if (track==="match") track=await matchScore(plan.rows,tracks.filter(t=>t.trackId!==sound?.track.trackId),signal);
    if (track==="sketch") {
        const song=scoreForSpeech(plan.asset);
        output.song=song;
        output.sketch=await prepareSketch(song,()=>!signal.aborted);
        signal.throwIfAborted();
        output.musicTitle=song.title;
    } else if (track) {
        output.musicTitle=track.title;
        output.audioMix={...plan.audioMix,bgm:{trackId:track.trackId,trackReceiptSha256:track.trackReceiptSha256,gainDb:-12}};
    }
    return output.effects ? chooseEffects(output,output.effects) : output;
}

export function DirectionShotPreview({row,effect,width,height,plain=false}) {
    const stage = useRef(null), video = useRef(null);
    const [size,setSize] = useState(0), [offset,setOffset] = useState(0), [settled,setSettled] = useState(null);
    const {startUs,endUs} = row.choice.clip;
    const clock = row.sourceClock, positiveOrigin = clock.originUs > 0;
    const start = SourceClock.sourceUsToPlayerSeconds(clock,startUs), end = SourceClock.sourceUsToPlayerSeconds(clock,endUs);
    const fragment = row.url+"#t="+start+","+end;
    const source = positiveOrigin ? row.url : fragment;
    const ready = !positiveOrigin || settled?.fragment === fragment && settled.ok;
    const visible = size > 0;
    const update = () => {
        const player = video.current;
        const currentUs = SourceClock.playerToSourceUs(clock,player.currentTime);
        if (currentUs === null) return;
        if (positiveOrigin && currentUs >= endUs && !player.paused) {
            player.pause();
            player.currentTime = end;
        }
        setOffset(Math.max(0,currentUs-startUs));
    };
    const replay = () => {
        const player = video.current;
        if (positiveOrigin && (player.currentTime < start || player.currentTime >= end))
            player.currentTime = start;
    };
    useLayoutEffect(() => {
        const observer = new ResizeObserver(([entry]) => setSize(Math.round(entry.contentRect.width)));
        observer.observe(stage.current);
        return () => observer.disconnect();
    }, []);
    useEffect(() => {
        if (!positiveOrigin || !visible) return;
        const player = video.current, url = new URL(source,location.href).href;
        let stopped = false;
        const isCurrent = () => !stopped && video.current === player && player.currentSrc === url;
        setSettled(null);
        const prepare = async () => {
            await SourceClock.prepare(player,url);
            if (!isCurrent()) return;
            // Chromium can initially clamp the in-point to the duration in the MP4 header.
            // The first seek exposes the real axis; don't show it until the exact in-point settles.
            const first = await SourceClock.settle(player,start);
            if (!isCurrent()) return;
            const toleranceSeconds = clock.axisToleranceUs / 1e6;
            const actual = first !== null && Math.abs(first-start) <= toleranceSeconds
                ? first : await SourceClock.settleExact(player,start,{toleranceSeconds,isCurrent});
            if (!isCurrent()) return;
            setSettled({fragment,ok:actual !== null});
        };
        void prepare().catch(() => { if (!stopped) setSettled({fragment,ok:false}); });
        return () => { stopped = true; };
    }, [fragment,visible]);
    useEffect(() => {
        const player=video.current;
        let next;
        const watch=() => {
            update();
            next=player.requestVideoFrameCallback(watch);
        };
        if (player.requestVideoFrameCallback) next=player.requestVideoFrameCallback(watch);
        return () => { if (next !== undefined) player.cancelVideoFrameCallback(next); };
    }, [fragment]);
    return html`<div ref=${stage} style=${plain?null:{position:"relative",aspectRatio:width+"/"+height}}>
        <video ref=${video} controls=${ready} preload="none" src=${source} onPlay=${replay}
            onTimeUpdate=${update} onSeeked=${update} aria-label=${effect?"本镜原片与所选特效":"本镜原片"}
            style=${{width:"100%",...(!plain?{height:"100%",objectFit:"contain"}:{}),visibility:ready?"visible":"hidden"}}></video>
        ${positiveOrigin && !ready && html`<p role="status">${settled?.fragment === fragment
            ? "浏览器无法精确定位本镜原片。" : "正在定位本镜原片…"}</p>`}
        ${effect && size > 0 && ready && html`<${OverlayPreview} items=${[effect.layer]} assets=${[effect.asset]}
            outUs=${row.startFrame*1e6/30+offset} fps=${30} width=${size} height=${Math.round(size*height/width)} />`}
    </div>`;
}

export function MissingShots({plan,pending}) {
    const missing=plan.rows.flatMap((r,i)=>r.gap?[{...r,number:i+1}]:[]);
    if (!missing.length) return null;
    return html`<section role="alert" aria-label="缺少的画面">
        <h4>有 ${missing.length} 句还没配上画面</h4>
        <p>${pending || plan.sources?.some(s=>s.partial)
            ? "还有录像没分析完。先去「素材」看「哪些画面还没分析完」，再决定要补拍什么。"
            : "在「素材」添加拍到这些内容的录像，分析后再生成方案。"}</p>
        ${missing.map(r=>html`<details>
            <summary>${Math.floor(r.startFrame/1800)}分${Math.floor(r.startFrame/30)%60}秒 · ${r.unverified?"没能核实 · ":""}${r.gap}</summary>
            <p>第 ${r.number} 句「${r.line}」</p><p>${r.why}</p>
        </details>`)}
    </section>`;
}

export function DirectionPanel({directionOpen,project,workId,runs,blocked,onOpen,game,width,height,tracks=[]}) {
    const [mode,setMode]=useState("自动"),[script,setScript]=useState(""),[instruction,setInstruction]=useState("");
    const [cueId,setCueId]=useState(""),[cueText,setCueText]=useState("");
    const [insertId,setInsertId]=useState(""),[insertText,setInsertText]=useState("");
    const [fxFile,setFxFile]=useState(null),[fxText,setFxText]=useState("");
    const [image,setImage]=useState(null),[description,setDescription]=useState("");
    const [proposal,setProposal]=useState(null);
    const [motion,setMotion]=useState(false),[music,setMusic]=useState("");
    const [limit,setLimit]=useState(false);
    const [selection,setSelection]=useState(null),[locked,setLocked]=useState(false),[plan,setPlan]=useState(null);
    const [busy,setBusy]=useState(false),[status,setStatus]=useState("");
    const eligible=runs.filter(r=>!r.removed && r.sourceClock && (r.completedEligible || r.status==="failed"));
    const ids=selection && selection.game===game ? selection.ids : defaultSources(eligible,game).map(r=>r.id);
    const pending=runs.filter(r=>!r.removed && r.preparedPreview && r.status==="pending" &&
        !eligible.some(e=>e.sourceSha256===r.sourceSha256));
    const run=async fn=>{
        const signal=new AbortController().signal;
        setBusy(true);setStatus("");
        try {await fn(signal);} catch(e){setStatus(e.message);} finally{setBusy(false);}
    };
    const selected=eligible.filter(r=>ids.includes(r.id));
    const sourceKey=JSON.stringify([game,selected.map(r=>[r.id,r.status])]);
    useEffect(()=>{setPlan(null);setProposal(null);},[sourceKey]);
    const inserts=runs.filter(r=>!r.removed && r.sourceClock && (r.preparedPreview || r.completedEligible));
    const sharesSource=run=>selected.some(r=>r.sourceSha256===run.sourceSha256);
    const next = blocked ? "请先完成当前操作，保存或撤销修改。" : !workId ? "先点上方「新建作品」，或选择已有作品。"
        : !eligible.length ? "请到「素材」添加录像并分析画面。"
        : !selected.length ? "勾选要用的录像。自动选镜需要先分析画面。"
        : locked && !script.trim() ? "把定稿粘贴到稿件框里。"
        : new Set(selected.map(r=>r.sourceSha256)).size !== selected.length ? "同一段录像只选一个版本。" : "";
    return html`<details id="direction-panel" open=${directionOpen?.current} onToggle=${e=>{if(directionOpen) directionOpen.current=e.currentTarget.open;}}><summary>自动剪整片</summary>
        <p class="next-step" role="status">${busy ? "正在处理，请稍等…" : next || (plan ? plan.rows.some(r=>r.gap) ? "还有 "+plan.rows.filter(r=>r.gap).length+" 句缺画面，已暂停剪片。" : "下方可以直接用整套方案，进时间线后再改。" : "有定稿就勾选「锁定稿件和顺序」。只想给个方向，写在「创作要求」里。")}</p>
        ${pending.length>0 && html`<p role="status">还没分析，暂不参与选镜 · ${pending.map(r=>r.sourceName).join("、")}。请到「素材」点「分析全部待处理素材」。</p>`}
        <fieldset disabled=${blocked||busy} onInput=${()=>{setPlan(null);setStatus("");}}>
        ${game && html`<p class="hint">按「${game}」查资料，匹配的摘录会随稿件一起交给 DeepSeek。初剪后自动审片、调整镜头。</p>`}
        <label>创作类型<select class="select" value=${mode} onChange=${e=>setMode(e.target.value)}>${["自动","攻略","故事","高光"].map(m=>html`<option>${m}</option>`)}</select></label>
        ${eligible.map(r=>html`<label class="check"><input type="checkbox" data-source=${r.id} checked=${ids.includes(r.id)}
          onChange=${e=>setSelection({game,ids:e.target.checked?[...ids,r.id]:ids.filter(i=>i!==r.id)})}/>${r.sourceName}${!r.completedEligible?" · 只查已分析的部分":""}${eligible.some(other=>other!==r && other.sourceSha256===r.sourceSha256) ? " · 版本 "+r.id.slice(0,6) : ""}</label>`)}
        <label>参考稿或定稿<textarea class="input" rows="4" value=${script} onInput=${e=>setScript(e.target.value)}></textarea></label>
        <label class="check"><input type="checkbox" checked=${locked} onChange=${e=>setLocked(e.target.checked)}/>锁定稿件和顺序</label>
        <label class="check"><input type="checkbox" checked=${limit} onChange=${e=>setLimit(e.target.checked)}/>配音控制在 3 分钟内（会缩短停顿、加快语速，保留全文）</label>
        <label class="check"><input type="checkbox" checked=${motion} onChange=${e=>{setMotion(e.target.checked);setImage(null);}}/>自动加转场、运镜和字卡（多一次文字调用）</label>
        ${motion && html`<label>可选表情包（PNG 或 GIF，最多 8 MiB，仅在本机使用）<input type="file" accept="image/png,.png,image/gif,.gif"
            onChange=${e=>setImage(e.target.files[0]||null)}/></label>
            ${image && html`<label>表情含义和使用场景（只发送这段说明）<input class="input" value=${description}
                onInput=${e=>setDescription(e.target.value)} /></label>`}`}
        ${motion && html`<label>可选音效<select class="select" value=${cueId} onChange=${e=>setCueId(e.target.value)}>
            <option value="">不加音效</option>
            ${tracks.map(t=>html`<option value=${t.trackId}>${t.title}</option>`)}</select></label>
            ${cueId && html`<label>音效和使用时机（只发送说明）<input class="input" value=${cueText}
                onInput=${e=>setCueText(e.target.value)} /></label>`}`}
        ${motion && html`<label>可选独立插入视频<select class="select" aria-label="可选独立插入视频" value=${insertId} onChange=${e=>setInsertId(e.target.value)}>
            <option value="">不指定插入视频</option>
            ${inserts.map(r=>html`<option value=${r.id} disabled=${sharesSource(r)}>${r.sourceName} · ${r.id.slice(0,6)}</option>`)}</select></label>
            ${insertId && html`<label>插入视频的使用时机（只发送说明）<input class="input" aria-label="插入视频的使用时机（只发送说明）" value=${insertText}
                onInput=${e=>setInsertText(e.target.value)} /></label><p class="hint">用指定视频替换一镜画面，沿用原稿和镜长。不会把它混入普通找片候选。</p>`}`}
        ${motion && html`<label>可选外部画面特效<input type="file" aria-label="可选外部画面特效" accept="image/png,.png,image/gif,.gif"
            onChange=${e=>setFxFile(e.target.files[0]||null)}/></label>
            ${fxFile && html`<label>特效的使用时机（只发送说明）<input class="input" aria-label="特效的使用时机（只发送说明）"
                value=${fxText} onInput=${e=>setFxText(e.target.value)} /></label>
                <p class="hint">选用透明 PNG 或 GIF，画幅须与成片一致。特效覆盖整镜，区别于角落里的表情包。</p>`}`}
        <label>配乐<select class="select" value=${music} onChange=${e=>setMusic(e.target.value)}>
          <option value="">不加配乐</option><option value="sketch">按语速匹配本机试音曲（未确认使用权）</option>
          ${tracks.some(t=>t.licenseStatus==="user_declared") && html`<option value="match">按切点匹配已授权曲库</option>`}
          ${tracks.filter(t=>t.licenseStatus==="user_declared").map(t=>html`<option value=${t.trackId}>${t.title}</option>`)}
        </select></label>
        <label>创作要求<textarea class="input" value=${instruction} onInput=${e=>setInstruction(e.target.value)}></textarea></label>
        </fieldset>
        <p class="hint">DeepSeek 会收到稿件、要求和画面描述，按作品预算计费。配音在本机完成。</p>
        <button class="btn" disabled=${!!next||busy} onClick=${()=>run(async signal=>{
            setPlan(null);setProposal(null);
            let sticker,sound,insert,fx;
            if (motion && fxFile) {
                if (!fxText.trim()) throw Error("请填写画面特效的使用时机。");
                const asset=await client.api("/api/creation/overlay-assets",{},{body:await fileBody(fxFile),signal});
                if (asset.width*height!==asset.height*width) throw Error("外部特效画幅必须与成片一致。");
                fx={asset,name:fxFile.name,description:fxText.trim()};
            }
            if (motion && insertId) {
                const run=inserts.find(r=>r.id===insertId);
                if (!run || sharesSource(run)) throw Error("插入视频须为没有勾作普通片源的已准备录像。");
                if (!insertText.trim()) throw Error("请填写插入视频的使用时机。");
                insert={run,description:insertText.trim()};
            }
            if (motion && cueId) {
                const track=tracks.find(t=>t.trackId===cueId);
                if (!track || !cueText.trim()) throw Error("请选好音效并填写使用时机。");
                sound={track,description:cueText.trim()};
            }
            if (motion && image) {
                if (!description.trim()) throw Error("请填写表情含义和使用场景。");
                const asset=await client.api("/api/creation/overlay-assets",{},{body:await fileBody(image),signal});
                sticker={asset,description:description.trim()};
            }
            const result=await direct({project,workId,runs:selected,mode,script,instruction,locked,game,maxSeconds:limit?180:undefined},signal,setStatus);
            if (result.rows.some(r=>r.gap)) {
                setProposal(null);setPlan(result);setStatus("");return;
            }
            setStatus("正在编排后期…");
            const track=["sketch","match"].includes(music)?music:tracks.find(t=>t.trackId===music && t.licenseStatus==="user_declared");
            if (music && !track) throw Error("曲库已变化，请重选配乐。");
            const finished=await finishDirection(result,{project,workId,runs:selected,instruction,width,height,motion,track,tracks,sticker,sound,insert,fx},signal);
            setProposal({rows:result.rows,effects:finished.effects});
            setPlan(finished);
            setStatus([sticker && !finished.effects?.some(e=>e.kind==="sticker")?"本次未选用表情包。":"",
                sound && !finished.audioMix.effect?"本次未选用音效。":"",
                fx && !finished.effects?.some(e=>e.kind==="fx")?"本次未选用指定的外部画面特效。":"",
                insert && !finished.effects?.some(e=>e.kind==="insert")
                    ? (finished.insertEligible?"导演未选用指定的插入视频，保留原镜。":"本方案没有可用的插镜位置，保留原镜。"):""].join(""));
        })}>生成剪辑方案</button>
        <p role="status">${status}</p>
        ${plan && html`<section data-direction=${plan.preparedHash}><h3>${plan.title}</h3><p>${plan.direction} · 实测旁白 ${plan.asset.durationSeconds.toFixed(1)} 秒</p>
        ${plan.sources?.map(s=>html`<p class="hint">${s.name} · ${s.count} 个候选画面${s.partial?"，只查了已分析的部分":""}</p>`)}
        <${MissingShots} plan=${plan} pending=${pending.length} />
        ${plan.knowledge?.length>0 && html`<details><summary>找到 ${plan.knowledge.length} 段资料 · ${plan.rows.filter(r=>r.knowledgeIndex).length} 镜标注了参考资料</summary>
           ${plan.knowledge.map((k,i)=>html`<p><strong>${k.title}</strong> · ${k.source}</p><p>${k.text}</p>
              <p>${plan.rows.flatMap((r,n)=>r.knowledgeIndex===i+1?["第 "+(n+1)+" 镜"]:[]).join("、")||"未引用"}</p>`)}
        </details>`}
        ${plan.review && html`<details><summary>${plan.review.after.gaps ? "查看审片记录" : "审片后调整了 "+plan.review.changes.length+" 镜 · 重复画面 "+plan.review.before.repeated.toFixed(1)+" → "+plan.review.after.repeated.toFixed(1)+" 秒"}</summary>
          ${plan.review.problems>0 && html`<p>重新排镜后发现 ${plan.review.problems} 处问题，再换镜复查后还剩 ${plan.review.after.bad} 处。</p>`}
          <p>本机每镜抽查三帧，检查黑场和相似画面。DeepSeek 对照口播与画面记录复查选镜。统计不含转场。</p>
          ${plan.review.changes.map(c=>html`<p>第 ${c.shot} 镜 · ${c.problem} ${c.reason}</p>`)}
        </details>`}
        ${!plan.rows.some(r=>r.gap) && html`<p>配乐 · ${plan.musicTitle||"无"} · ${plan.effects?`导演选用 ${plan.effects.length} 项动效`:"未启用动效"}</p>`}
        ${plan.effects && proposal.effects.length > 0 && html`<details><summary>调整动效（${plan.effects.length} 项已选）</summary>${proposal.effects.map(e=>html`<label class="check">
          <input type="checkbox" disabled=${busy||blocked} checked=${plan.effects.includes(e)}
            onChange=${ev=>{
                const effects=proposal.effects.filter(item=>item===e?ev.target.checked:plan.effects.includes(item));
                setPlan(chooseEffects({...plan,rows:proposal.rows},effects));
            }}/>第 ${e.shot} 镜 · ${e.name} ${e.text} · ${e.why}</label>`)}</details>`}
        ${plan.blockedEffects?.map(reason=>html`<p role="alert">${reason}</p>`)}
        <p>重复画面共 ${(plan.rows.reduce((n,r)=>n+(r.repeatUs||0),0)/1e6).toFixed(1)} 秒 · ${plan.rows.filter(r=>r.primary).length} 镜选用备选画面</p>
        <details><summary>查看 ${plan.rows.length} 个镜头</summary>
        ${plan.rows.map((r,i)=>{
            const fx=proposal?.effects?.find(e=>e.shot===i+1 && e.kind==="fx");
            return html`<details open=${!!r.gap}><summary>${r.repeatUs?"回放 "+(r.repeatUs/1e6).toFixed(1)+" 秒 · ":""}${r.role} · ${r.line}</summary><p>${r.why}</p>
                ${r.gap?html`<strong>待补 · ${r.gap}</strong>`:html`<p>${r.name} · ${(r.choice.clip.startUs/1e6).toFixed(2)}–${(r.choice.clip.endUs/1e6).toFixed(2)} 秒 · ${r.frames} 帧</p>
                <p class="hint">${r.fact}</p>
                <${DirectionShotPreview} row=${r} effect=${plan.effects?.includes(fx)?fx:null} width=${width} height=${height} plain=${!fx} />`}</details>`;
        })}</details>
        <button class="btn" disabled=${blocked||busy||plan.rows.some(r=>r.gap)} onClick=${()=>run(async signal=>{
            setStatus("正在保存导演版本…");
            const check=()=>signal.throwIfAborted();
            const audioMix=plan.song?{...plan.audioMix,...await assemblyMusic(plan,signal,check)}:plan.audioMix;
            const done=await createVersion(project,workId,game||plan.title,{...plan,audioMix},signal,check);
            setStatus("已保存 "+done.jobId);onOpen(done);
        })}>用这套方案剪片</button></section>`}
    </details>`;
}
