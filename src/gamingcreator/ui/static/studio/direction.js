import "../source-clock.js";
import {alignShot,batchEvidence} from "./align-shot.js";
import {checkFrames,refine,compareCuts,cleanRanges} from "./shot-review.js";
import {checkedReport} from "./shot-boundaries.js";
import {h} from "../vendor/preact.module.js";
import {useEffect,useLayoutEffect,useRef,useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {prepareSketch,scoreForSpeech} from "./music_sketches.js";
import {measure, freeVoices, createVersion, assemblyMusic} from "./script-first.js";
import {fileBody,OverlayPreview,newItem} from "./overlays.js";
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
            const ranges=cleanRanges(item,min,max,duration);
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
            const detail=factsOf(event).join(" ").slice(0,200);
            const fact=detail && event.endUs-event.startUs===1 ? "【单帧】"+detail : detail;
            if (fact && event.evidenceIds?.length && event.endUs>event.startUs && event.modality!=="audio") {
                const imageUs=event.evidenceIds.map(id=>imageTimes.get(id))
                    .filter(us=>us>=event.startUs && us<event.endUs);
                if (imageUs.length) candidates.push({project,run,event,fact,imageUs,url:view.media.videoUrl});
            }
        }
    }
    if (!candidates.length) throw Error("所选录像还没有可核对的画面。请到「素材」查看分析记录。");
    return candidates;
}

// Leave room for the system prompt, the work identity and retrieved knowledge.
// The model receives dense local IDs. Editing always uses the original event IDs.
export function directionInput(candidates,runs,base) {
    const encoder=new TextEncoder();
    const size=x=>encoder.encode(JSON.stringify(x)).length;
    let budget=165000-size({...base,events:[]});
    const events=candidates.map(({run,event,fact},i)=>[i+1,runs.indexOf(run)+1,
        Math.round(event.startUs/1000),Math.round(event.endUs/1000),fact]);
    const selected=new Set();
    function take(id,required=false) {
        if (!id || selected.has(id)) return;
        const cost=size(events[id-1])+1;
        if (budget>=cost) {budget-=cost;selected.add(id);}
        else if (required) throw Error("稿件和必查镜头太长。请把稿件分成两段再剪。");
    }
    if (base.lockedLines.length>100) throw Error("这篇稿子超过 100 句，请分段剪辑。");
    if (size(events)<=budget) for (const [id] of events) selected.add(id);
    else {
        for (const row of base.review||[]) take(row[1],true);
        // Give each source, then each spoken line, a turn before filling spare space.
        const sources=runs.map((_,i)=>events.filter(e=>e[1]===i+1)).filter(a=>a.length);
        for (const source of sources) take(source[Math.floor(source.length/2)][0],true);
        const index=events.map(e=>terms(e[4]));
        const queries=base.lockedLines.length ? base.lockedLines : [base.script,base.instruction];
        const ranked=queries.map(line=>{
            const wanted=terms(line);
            return index.map((words,i)=>{
                let score=0;
                for (const word of words) if (wanted.has(word)) score++;
                return [i+1,score];
            }).filter(x=>x[1]).sort((a,b)=>b[1]-a[1]);
        });
        for (let rank=0;rank<5;rank++) for (const list of ranked) take(list[rank]?.[0]);
        // Interleave dyadic time slices so even the last minute remains represented.
        for (let step=2;step<4*events.length && budget>0;step*=2)
            for (const source of sources) if (step<4*source.length)
                for (let k=1;k<step;k+=2) take(source[Math.floor(k*source.length/step)][0]);
    }
    const ids=[...selected].sort((a,b)=>a-b);
    const local=new Map(ids.map((id,i)=>[id,i+1]));
    const payload={...base,events:ids.map((id,i)=>[i+1,...events[id-1].slice(1)])};
    if (base.review) payload.review=base.review.map(([n,id,...rest])=>[n,local.get(id)??null,...rest]);
    const restore=shot=>({...shot,event:ids[shot.event-1]??null,
        alternatives:(shot.alternatives||[]).map(id=>ids[id-1]),
        proof:Object.fromEntries(Object.entries(shot.proof||{}).map(([id,quote])=>[ids[Number(id)-1],quote]))});
    return {payload,restore};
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

// Offline rough cut. Search citations are review leads, never confirmation of an action.
export function localPicks(row, hits, eventIds) {
    const ids = [...new Set(hits.map(({run,candidate}) =>
        eventIds.get(JSON.stringify([run.id,candidate.eventId]))).filter(Boolean))];
    return {line:row.text,need:row.text.trim(),event:ids[0] || null,alternatives:ids.slice(1),
        role:"待核粗剪",supporting:true,missing:row.text.trim(),proof:{},
        why:ids.length ? "本机检索候选，待核对。" : "检索没有可用的画面，需另找素材。"};
}

// Report a literal clue lost during reallocation. This is not a semantic verdict.
export function lostCue(line, original, selected) {
    let best="";
    for (const match of line.matchAll(/[一-龥A-Za-z0-9]+/g)) {
        const word=match[0];
        for (let i=0;i<word.length;i++) {
            for (let j=i+Math.max(2,best.length+1);j<=Math.min(i+12,word.length);j++) {
                const part=word.slice(i,j);
                if (!original.includes(part)) break;
                if (!selected.includes(part)) best=part;
            }
        }
    }
    return best;
}

// A missing cue is a request for inspection, never evidence that footage is absent.
const cues=[
    ["跳跃",/跳跃|跳上|跃上/,/跳跃|跳上|起跳|跃起|跳起|跃上|腾空/],
    ["沿墙奔跑",/立面奔跑|沿墙跑/,/沿墙|墙面|墙上|立面/],
    ["取得物品",/获得|收集|拾取/,/获得|拾取|收集到|入手|奖励到账/],
    ["钓鱼",/钓鱼|鱼竿|鱼线/,/钓鱼|钓竿|鱼竿|鱼线|拉杆/],
    ["拍照",/拍照|自拍|快门/,/拍照|自拍|快门|相机|拍摄/],
    ["弹奏",/弹奏|弹吉他|弹上了/,/弹奏|弹琴|拨弦|演奏/],
    ["流星",/流星/,/流星/],
    ["屋顶",/屋顶/,/屋顶|房顶/],
    ["猫",/小猫|橘猫|猫咪(?!床)/,/猫(?!咪床|床|耳|头鹰)/],
    ["伤害",/伤害/,/伤害|扣血|受击/],
    ["击败",/击败|击杀|消灭/,/击败|击杀|消灭|战败|倒地死亡/],
    ["闪避",/闪避|躲过/,/闪避|躲避|躲过/],
];
// Keep counts attached to their own field. A second number on the HUD
// cannot establish the requested damage or combo.
function readings(text) {
    const line=text.normalize("NFKC").replace(/(?<=\d),(?=\d{3}(?:\D|$))/g,"");
    const result=[];
    for (const m of line.matchAll(/\d+(?:\.\d+)?(?:\s*[%万亿])?/g)) {
        const before=line.slice(0,m.index), after=line.slice(m.index+m[0].length);
        const left=before.match(/(累计伤害(?:\s*DAMAGE)?|总伤害|DAMAGE栏|连击(?:数)?|COMBO|伤害)\s*(?:达到|为|是|显示|达)?\s*[:=]?\s*$/i);
        const right=after.match(/^\s*(?:点|次)?\s*(连击|COMBO|累计伤害|总伤害|伤害)/i);
        const name=left?.[1]||right?.[1]||"";
        const field=/连击|COMBO/i.test(name)?"连击":name==="伤害"?"伤害":name?"累计伤害":"";
        const denied=/(?:没有|并非|不是|未见|未达到|不到|不足|未达|未显示|无)\s*$/.test(before.slice(0,left?.index??m.index));
        result.push({value:m[0].replace(/\s/g,""),field,denied});
    }
    return result;
}

export function missingCues(line,fact) {
    const missing=cues.flatMap(([name,want,visible])=>want.test(line) && !visible.test(fact)?[name]:[]);
    const seen=readings(fact);
    for (const {value,field} of readings(line)) {
        const equal=seen.filter(r=>r.value===value && !r.denied);
        if (!equal.length) missing.push("数字 "+value);
        else if (field && !equal.some(r=>r.field===field || (field==="伤害" && r.field==="累计伤害"))) {
            missing.push(field+" "+value);
        }
    }
    return [...new Set(missing)];
}

function fillWarning(row) {
    const clip=row.choice?.clip, note=row.fillReview;
    return clip && note && note.sha===clip.sourceSha256 && note.start===clip.startUs && note.end===clip.endUs;
}

export function localReview(rows) {
    return rows.map((r,i)=>{
        const reasons=[];
        if (r.gap) reasons.push("缺画面");
        else {
            if (!r.localMatch) reasons.push("仅有相关画面");
            if (r.lostCue) reasons.push("换镜后描述未提到「"+r.lostCue+"」，请与首选对照");
            for (const cue of missingCues(r.line,r.fact||"")) reasons.push("描述未见"+cue);
            if (/\d/.test(r.line)) reasons.push("核对口播数字");
            if (fillWarning(r)) reasons.push("疑似转场遮罩，已保留画面");
            if (r.repeatUs) reasons.push("重复 "+(r.repeatUs/1e6).toFixed(1)+" 秒");
        }
        const clip=r.choice?.clip;
        return {number:i+1,line:r.line,start:r.startFrame/30,end:(r.startFrame+r.frames)/30,
            source:r.name,clip,witness:r.witnessUs,fact:r.fact,repair:r.repair,reasons};
    });
}

function LocalReview({rows,reviewCues}) {
    const report=localReview(rows);
    const flagged=report.filter(r=>r.reasons.length);
    const gaps=report.filter(r=>r.reasons.some(reason=>reason.startsWith("描述未见")));
    const text=report.map(r=>[
        "第 "+r.number+" 镜　"+r.start.toFixed(3)+"–"+r.end.toFixed(3)+" 秒",
        r.line, r.reasons.join("、") || "待人工核对",
        r.clip ? r.source+"　"+(r.clip.startUs/1e6).toFixed(3)+"–"+(r.clip.endUs/1e6).toFixed(3)+" 秒" : "未取景",
        r.repair || "", r.fact || ""
    ].join("\n")).join("\n\n");
    return html`<section>
        ${gaps.length>0 && html`<p role="alert">第 ${gaps.map(r=>r.number).join("、")} 镜的描述缺少动作、对象或数字。请先看原片，确认后再用。下载的清单列出了缺项。</p>`}
        <details><summary>优先复看 ${flagged.length} 镜 · 下载逐镜清单</summary>
        <p class="hint">按画面描述和重复区间提示，未标出的镜头也需核对。下方时间是口播所在位置。</p>
        ${reviewCues && html`<p>按口播线索换镜 ${report.filter(r=>r.repair).length} 次。描述相符的镜头仍需检查实际剪点。</p>`}
        <a download="本机粗剪逐镜清单.txt" href=${"data:text/plain;charset=utf-8,"+encodeURIComponent(text)}>下载逐镜清单</a>
        ${flagged.map(r=>html`<p>第 ${r.number} 镜 · ${r.start.toFixed(1)} 秒 · ${r.reasons.join("、")}<br/>${r.line}</p>`)}
    </details></section>`;
}

export function localEffects(rows) {
    const effects=[];
    let last=-Infinity;
    for (const [i,r] of rows.entries()) {
        if (!i || r.frames<60 || r.startFrame-last<300 || rows[i-1].frames<60) continue;
        const a=rows[i-1], text=r.line+" "+r.fact;
        // Keep brief results and screen text away from reframing and dissolves.
        if (/\d|提示|字幕|数值|获得|奖励|计数|文字|界面|菜单|面板|角落|血量|得分|按钮|图标|伤害/.test(text)) continue;
        const shot=i+1;
        if (r.availableLeadUs>=300000 && a.choice.clip.sourceSha256!==r.choice.clip.sourceSha256 &&
            a.witnessUs < a.choice.clip.endUs-300000) {
            effects.push({shot,kind:"crossfade",name:"交叉淡化",text:"0.3 秒",why:"换原片，保留上镜的参考帧。",transitionIn:{type:"crossfade",frames:9}});
        } else if (/风景|远景|全景|天空|山谷|花海|街道|草地|小镇/.test(r.fact) && r.frames>=90) {
            effects.push({shot,kind:"push",name:"缓推",text:"",why:"环境镜头，缓慢靠近画面中心。",
                camera:{kind:"push",start:0,end:r.frames,x:50,y:50,size:32}});
        } else continue;
        last=r.startFrame;
    }
    return effects;
}

// One editorial pass over the first cut. Restrict BOTH placement and refinement
// to comparable evidence. Never promote a local description to verified proof.
export function reviewLocalShots(shots,initial,candidates) {
    // A pair spanning two words (e.g. 的小 in 的小猫) cannot justify a replacement.
    const segmenter=new Intl.Segmenter("zh",{granularity:"word"});
    const facts=candidates.map(c=>terms(c.fact));
    const freq=new Map();
    for (const words of facts) for (const w of words) freq.set(w,(freq.get(w)||0)+1);
    return shots.map((shot,i)=>{
        const original=[shot.event,...shot.alternatives].filter(Boolean);
        const cues=new Set();
        for (const {segment,isWordLike} of segmenter.segment(shot.line)) {
            if (!isWordLike) continue;
            for (const w of terms(segment)) if (!w.startsWith("@") && freq.has(w)) cues.add(w);
        }
        if (!cues.size) return shot;
        const ranked=facts.map((words,j)=>{
            const matched=[...cues].filter(w=>words.has(w));
            const score=matched.reduce((sum,w)=>sum+1/Math.sqrt(freq.get(w)),0);
            return {id:j+1,score,matched,rank:original.indexOf(j+1)};
        }).filter(x=>x.score && (x.rank>=0 || x.matched.length>=2 || x.score>=.7));
        ranked.sort((a,b)=>b.score-a.score || (a.rank<0?Infinity:a.rank)-(b.rank<0?Infinity:b.rank));
        const best=ranked[0];
        if (!best) return shot;
        // Prefer candidates covering the requested actions and values before repeat minimisation.
        const checked=ranked.flatMap(x=>{
            const gaps=missingCues(shot.line,candidates[x.id-1].fact);
            if (gaps.some(g=>/^(?:数字|伤害|累计伤害|连击) /.test(g))) return [];
            return [{...x,gaps:gaps.length}];
        });
        // No complete numeric evidence: keep the current cut for review.
        if (!checked.length) return {...shot,event:initial[i].event,alternatives:[]};
        const fewest=Math.min(...checked.map(x=>x.gaps));
        const plausible=checked.filter(x=>x.gaps===fewest);
        const pool=plausible.filter(x=>x.score>=plausible[0].score*.8);
        const ids=pool.map(x=>x.id);
        const previous=initial[i].event;
        return {...shot,event:ids[0],alternatives:ids.slice(1),reviewFrom:previous,
            reviewCues:pool[0].matched};
    });
}

export async function localCut({project,workId,runs,script,maxSeconds,reviewCues=false},signal,progress) {
    if (!workId || !script.trim() || !runs.length || runs.some(r=>!r.completedEligible || r.removed || !r.sourceClock)
        || new Set(runs.map(r=>r.sourceSha256)).size!==runs.length)
        throw Error("请选择作品、填写定稿，并只勾选已完成分析的原片。");
    const {sentenceOptions}=await import("./script_visual.js");
    const candidates=await directionCandidates(project,runs,signal);
    const eventIds=new Map(candidates.map(({run,event},i)=>[JSON.stringify([run.id,event.eventId]),i+1]));
    const {id,problem}=await freeVoices(signal);
    if (problem) throw Error(problem);
    progress("正在本机录制旁白并核对时长…");
    const voice=await measure(project,script.trim(),id,signal,()=>signal.throwIfAborted(),maxSeconds);
    const shots=[],sources=runs.map(run=>({run}));
    for (const row of voice.rows) {
        signal.throwIfAborted();
        progress("正在本机找画面 · 第 "+(shots.length+1)+" / "+voice.rows.length+" 句");
        const result=await sentenceOptions(project,sources,row,signal);
        const shot=localPicks(row,[...result.hits,...result.more],eventIds);
        shot.searchId=result.search.searchId;
        shots.push(shot);
    }
    const timings=voice.rows.map(({text,startFrame,frames})=>({text,startFrame,frames}));
    const initial=placeShots(shots,candidates,timings);
    progress("正在本机检查黑场、重复画面和剪点…");
    const first=await checkFrames(initial,signal);
    const draft={title:"本机粗剪",direction:"已按配音时长排片。候选及邻近镜头均需复看，尤其是动作、物品和数字。",
        local:true,asset:voice.asset,rows:initial,audioMix:{sourceGainDb:-30,ducking:"off",bgm:null},
        sources:runs.map(run=>({name:run.sourceName,count:candidates.filter(c=>c.run.id===run.id).length}))};
    if (reviewCues) progress("正在复核口播线索，再安排重复画面…");
    const reviewed=reviewCues?reviewLocalShots(shots,initial,candidates):shots;
    const plan=await recut(draft,candidates,reviewed,timings,first,signal);
    plan.reviewCues=reviewCues;
    for (const [i,row] of plan.rows.entries()) if (row.choice) {
        const shot=shots[i];
        row.localMatch=[shot.event,...shot.alternatives].includes(row.event);
        if (shot.event && row.event!==shot.event)
            row.lostCue=lostCue(row.line,candidates[shot.event-1].fact,row.fact);
        const review=reviewed[i];
        if (review.reviewFrom && review.reviewFrom!==row.event && review.reviewCues) {
            const words=terms(row.fact);
            const kept=review.reviewCues.filter(w=>words.has(w));
            if (kept.length) row.repair="复查换镜 · "+kept.join("、");
        }
        row.role=row.localMatch?"检索候选":"邻近画面";
        row.why=(row.repair?row.repair+"。":"")+row.role+"，请核对是否适合这句口播。"+row.fact;
    }
    return plan;
}

export async function direct({project,workId,runs,mode,script,instruction,locked,game,maxSeconds,targetSeconds},signal,progress) {
    if (!workId || !runs.length) throw Error("请新建或选择作品，并勾选已分析的原片。");
    if (locked && !script.trim()) throw Error("请先输入要锁定的稿件。");
    if (new Set(runs.map(r=>r.sourceSha256)).size!==runs.length) throw Error("同一录像只选一个分析版本。");
    const candidates=await directionCandidates(project,runs,signal);
    const {id,problem}=await freeVoices(signal);
    if (problem) throw Error(problem);
    if (maxSeconds && id.startsWith("piper:")) throw Error("当前本机音色不能限时。请清空秒数，或换用 Windows 中文音色。");
    if (maxSeconds) instruction += "\n配音最长 "+maxSeconds+" 秒。"+(locked ?
        "保留每句原稿，按实测句长安排节奏。" :
        "按每秒约四个汉字规划口播。优先讲清核心内容，给关键动作留时间，减少次要镜头。");
    const record=text=>measure(project,text,id,signal,()=>signal.throwIfAborted(),maxSeconds);
    const measured=locked && script.trim() ? await record(script.trim()) : null;
    if (measured && maxSeconds) instruction+="每句实测秒数按顺序为 "+measured.rows.map(r=>(r.frames/30).toFixed(2)).join("、")+"。";
    const {payload,restore}=directionInput(candidates,runs,{mode,game,script,instruction,
        ...(targetSeconds && !script.trim()?{targetSeconds}:{}),
        lockedLines:measured?measured.rows.map(r=>r.text.trim()):[]});
    progress("正在按稿件和画面选择剪辑方向…");
    const q=await reason({action:"prepare_direction",projectId:project,workId,payload},signal);
    if (!q.budget.eligible) throw Error("本次超出自动预算，未发送。");
    const result=await reason({action:"execute_budget",preparedHash:q.preparedHash,snapshotFingerprint:q.snapshotFingerprint},signal);
    if (!result.direction) throw Error("导演提案未通过校验，未采用。"+(result.failureStage||result.errorCode||""));
    const {title,direction}=result.direction;
    const shots=result.direction.shots.map(restore);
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
    const draft={title,direction,initialCount:payload.events.length,audioMix:{sourceGainDb:-30,ducking:"off",bgm:null},preparedHash:q.preparedHash,asset:voice.asset,rows:placeShots(shots,candidates,rows),knowledge:q.knowledge};
    return reviewDraft(draft,candidates,{project,workId,mode,instruction,runs,game},signal,progress);
}

export async function reviewDraft(draft,candidates,{project,workId,mode,instruction,runs,game},signal,progress) {
    progress("正在检查初剪的黑场和重复画面…");
    const first=await checkFrames(draft.rows,signal);
    const timeline=draft.rows.map((r,i)=>[i+1,r.event,Math.round((r.repeatUs||0)/1000),
        first[i]||r.gap||"",r.choice?Math.round(r.choice.clip.startUs/1000):null,Math.round(r.frames*1000/30)]);
    const {payload,restore}=directionInput(candidates,runs,{mode,game,script:"",lockedLines:draft.rows.map(r=>r.text.trim()),
        instruction,review:timeline});
    progress("正在对照口播检查每个镜头…");
    const q=await reason({action:"prepare_direction",projectId:project,workId,payload},signal);
    if (!q.budget.eligible) throw Error("审片费用超出本次预算，已暂停。");
    const answer=await reason({action:"execute_budget",preparedHash:q.preparedHash,snapshotFingerprint:q.snapshotFingerprint},signal);
    if (!answer.direction) throw Error("审片结果不完整。"+(answer.failureStage||answer.errorCode||""));
    progress("正在本机扫描原片，避开黑场并复查换过的镜头…");
    const timings=draft.rows.map(({text,startFrame,frames})=>({text,startFrame,frames}));
    const sources=runs.map(run=>({name:run.sourceName,partial:!run.completedEligible,
        count:candidates.filter(c=>c.run.id===run.id).length}));
    return recut({...draft,sources,reviewCount:payload.events.length,knowledge:q.knowledge||[]},candidates,answer.direction.shots.map(restore),timings,first,signal,q.preparedHash);
}

// A supporting cut illustrates the topic. It never becomes proof of the narrated action.
function terms(text) {
    const words=new Set();
    for (const token of (text||"").toLowerCase().match(/[一-鿿]+|[a-z0-9]+/g)||[]) {
        if (/^[a-z0-9]/.test(token)) words.add(token);
        else for (let i=0;i+1<token.length;i++) {
            const pair=token.slice(i,i+2);
            if (!/画面|游戏|一个|可以|出现|进行|看到|这个|玩家|镜头|展示|场景|自己|角色|人物|界面|标题|切换|显示|功能|部分|方面|获得|开始|操作|选择|以及|不同|各种|同时|以下|章节|这里|当前|介绍|玩法|出来|没有|左侧|右侧|中央|上方|下方|对应/.test(pair)) words.add(pair);
        }
    }
    // A topic cue can support a cut, never an exact action or quantity claim.
    for (const [topic,pattern] of [
        ["战斗",/攻击|战斗|敌人|交战|命中|血条|射击|躲避|受击|首领|boss/i],
        ["穿搭",/装扮|衣服|时装|服装|换装|搭配|试穿|套装|裙装|衣柜/],
        ["探索",/探索|探险|攀爬|滑翔|飞行|跳跃|腾空|越过/],
        ["社交",/社交|好友|组队|交谈|聚集|聚会|聊天|对话/],
        ["家园",/家园|家具|建造|布置|装修|住宅|房屋/],
        ["宠物",/宠物|猫咪|小猫|橘猫|小狗|狗狗|抚摸|喂食/],
    ]) if (pattern.test(text)) words.add("@"+topic);
    return words;
}

export function supportingShots(shots,draft,candidates) {
    const indexed=candidates.map(c=>terms(c.fact));
    const frequency=new Map();
    for (const words of indexed) for (const w of words) frequency.set(w,(frequency.get(w)||0)+1);
    return shots.map((shot,i)=>{
        const primary=draft.rows[i];
        const previous=[primary.event,...(primary.alternatives||[])].filter(Boolean);
        const need=terms(shot.need), spoken=terms(shot.line);
        const anchors=[draft.rows[i-1],draft.rows[i+1],primary].map(r=>candidates[r?.event-1]).filter(Boolean);
        const ranked=[];
        for (const [index,c] of candidates.entries()) {
            const id=index+1;
            if (shot.proof?.[id] || /纯黑|黑屏|黑场|全黑|纯白画面|几乎全白|全白画面|纯色背景仅|仅显示标志/.test(c.fact)) continue;
            let score=0;
            for (const w of indexed[index]) if (need.has(w)||spoken.has(w)) {
                score+=(need.has(w)?3:1)*Math.log1p(candidates.length/frequency.get(w));
            }
            const topic=[...need].some(w=>w.startsWith("@") && indexed[index].has(w));
            if (topic) score+=9;
            const related=score>0;
            if (previous.includes(id)) score+=4/(previous.indexOf(id)+1);
            // Extend the scene around an existing editorial choice if the exact
            // action was not filmed. Do not pull arbitrary footage from other games.
            const distance=Math.min(...anchors.filter(a=>a.run.id===c.run.id)
                .map(a=>Math.abs(a.event.startUs-c.event.startUs)));
            if (distance<15e6) score+=2*(1-distance/15e6);
            if (score>0) ranked.push({id,score,related,topic});
        }
        const topical=ranked.some(x=>x.topic);
        const related=ranked.some(x=>x.related);
        const pool=ranked.filter(x=>topical?x.topic:!related||x.related);
        const ids=pool.sort((a,b)=>b.score-a.score).slice(0,12).map(x=>x.id);
        if (!ids.length) return shot;
        return {...shot,event:ids[0],alternatives:ids.slice(1),role:"替代画面",supporting:true,
            missing:shot.need||shot.line,reviewNote:shot.why,proof:{}};
    });
}

export async function recut(draft,candidates,shots,timings,first,signal,preparedHash) {
    const reports=new Map();
    for (const item of candidates) {
        const {project,run}=item;
        if (!project) continue;
        if (!reports.has(run.id)) {
            const view={runId:run.id,media:{id:run.mediaId,sha256:run.sourceSha256,durationUs:run.durationUs}};
            const saved=checkedReport(await client.shotBoundaries(project,run.id,signal),project,view,false);
            const report=saved || checkedReport(await client.detectShots(project,run.id,signal),project,view,true);
            reports.set(run.id,report.blackIntervals);
        }
        item.blackIntervals=reports.get(run.id);
    }
    const support=supportingShots(shots,draft,candidates);
    const next=placeShots(shots.map((shot,i)=>shot.event?shot:support[i]),candidates,timings);
    let rows=refine(next,candidates,first.map((issue,i)=>draft.rows[i].choice && draft.rows[i].event===next[i].event?issue:""),repeated,reserve);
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
    // If a cited cut proved unusable after decoding, re-cut that line with context.
    if (rows.some((r,i)=>last[i] && !r.supporting && support[i].supporting)) {
        const backups=placeShots(support,candidates,timings);
        const replaced=rows.map((r,i)=>last[i] && !r.supporting && backups[i].choice ? backups[i] : r);
        rows=refine(replaced,candidates,last,repeated,reserve,true);
        markRepeats(rows);
        last=await checkFrames(rows,signal,cache);
    }
    for (const [i,row] of rows.entries()) {
        if (!row.choice) continue;
        const clip=row.choice.clip;
        const candidate=candidates[row.event-1];
        const quote=row.proof?.[row.event];
        row.witnessUs=candidate.imageUs.find(us=>clip.startUs<=us && us<clip.endUs);
        if (last[i] || row.witnessUs==null || (!row.supporting && (!quote || !candidate.fact.includes(quote)))
            || candidate.run.id!==clip.runId || candidate.event.eventId!==row.eventId) {
            row.gap=row.need || row.line;
            row.why=last[i] || "剪入的画面缺少可核对的记录。";
            delete row.choice;
            delete row.repeatUs;
            delete row.witnessUs;
            row.unverified=true;
        } else {
            const lastBlack=Math.max(0,...(candidate.blackIntervals||[]).filter(b=>b.endUs<=clip.startUs).map(b=>b.endUs+33334));
            row.availableLeadUs=clip.startUs-Math.max(row.sourceClock.videoStartUs,lastBlack);
            row.why=row.supporting ? "缺少「"+row.missing+"」的直接画面。这里用的是："+candidate.fact : quote;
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

export async function finishDirection(plan, {project,workId,runs,instruction,width,height,motion,kinds,track,tracks,sticker,sound,insert,fx}, signal) {
    if (plan.rows.some(row=>row.gap)) throw Error("请先补齐画面再编排后期。");
    const output={...plan};
    if (motion) {
        const {proposeEffects}=await import("./effects.js");
        const clips=plan.rows.map(({choice:{clip},availableLeadUs})=>{
            const run=runs.find(r=>r.id===clip.runId && r.sourceSha256===clip.sourceSha256);
            if (!run) throw Error("素材已变化，请重新生成导演提案。");
            return {...clip,availableLeadUs:availableLeadUs??(clip.startUs-run.sourceClock.videoStartUs),
                speed:{numerator:1,denominator:1},transitionIn:{type:"cut",frames:0}};
        });
        const state={project,clips,kinds,sticker,sound,insert,fx,editor:{fps:30},overlays:[],subtitleOverrides:[],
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

async function resultLayer(row,shot,total,signal) {
    const {image,png,startFrame,endFrame}=row.resultInset;
    const bytes=Uint8Array.from(atob(png),c=>c.charCodeAt(0));
    const sum=await crypto.subtle.digest("SHA-256",bytes);
    if (Array.from(new Uint8Array(sum),x=>x.toString(16).padStart(2,"0")).join("")!==image)
        throw Error("读数截图已变化，请重新核对原片。");
    const still=await createImageBitmap(new Blob([bytes],{type:"image/png"}));
    const canvas=document.createElement("canvas");
    const combo=row.resultInset.fieldKind==="combo";
    const caption=combo?"连击瞬间":"命中瞬间";
    canvas.width=combo?716:408;canvas.height=combo?356:448;
    const ctx=canvas.getContext("2d");
    ctx.fillStyle="#101d30";ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.drawImage(still,4,64,canvas.width-8,canvas.height-68);still.close();
    ctx.fillStyle="#72f0cf";ctx.fillRect(18,18,6,28);
    ctx.fillStyle="#ffffff";ctx.font="bold 32px Microsoft YaHei";
    ctx.fillText(caption,40,44);
    const body={kind:"image",fileName:"hit.png",dataBase64:canvas.toDataURL().split(",")[1]};
    const asset=await client.api("/api/creation/overlay-assets",{},{body,signal});
    const layer={...newItem(asset,total,1280,720,30),x:330,y:combo?5050:3550,width:combo?3020:2050,
        startFrame,endFrame,fadeInFrames:2,fadeOutFrames:4};
    return {shot,kind:"image",name:caption,why:"保留口播提到的原片读数。",layer};
}

export async function reviewEvidence(plan,project,runs,signal) {
    const {asset}=plan;
    const {records}=await client.api("/api/creation/jobs/"+asset.assetJobId+"/shot-evidence",
        {project,receipt:asset.receiptSha256},{signal});
    const available=runs.map(run=>({...run,videoUrl:client.mediaUrl(project,run.id)}));
    const next=batchEvidence(plan,available,records);
    const changed=next.rows.filter(r=>r.role==="原图复查" || r.role==="保留原镜收尾");
    const issues=await checkFrames(changed,signal);
    if (issues.some(Boolean)) throw Error("换镜后画面检查未通过，已保留原剪辑。");
    const total=next.rows.reduce((sum,r)=>sum+r.frames,0);
    for (const [i,row] of next.rows.entries()) {
        if (!row.resultInset) continue;
        const fx=await resultLayer(row,i+1,total,signal);
        next.effects=[...(next.effects||[]),fx];
        delete row.resultInset;
    }
    markRepeats(next.rows);
    return next;
}

function ActionTiming({plan,row,index,onApply}) {
    const audio=useRef(null), [source,setSource]=useState(null), [word,setWord]=useState(null);
    const [message,setMessage]=useState("");
    const low=row.startFrame/30, high=(row.startFrame+row.frames)/30;
    function setAction(us) {
        if (us>=row.choice.clip.startUs && us<row.choice.clip.endUs) setSource(us/1e6);
        else setMessage("请在这段原片内暂停。");
    }
    return html`<details><summary>核对动作帧和口播 · ${low.toFixed(2)}–${high.toFixed(2)} 秒</summary>
        <p>在原片里暂停到动作出现的位置。按 1/30 秒微调，标记后可按原图尺寸核对小字。</p>
        <${DirectionShotPreview} row=${row} plain=${true} onMark=${setAction} />
        <p>原片动作 ${source==null?"未标记":source.toFixed(3)+" 秒"} · 配音 ${word==null?"未标记":word.toFixed(3)+" 秒"}</p>
        <audio controls preload="none" ref=${audio} src=${plan.asset.audioUrl+"#t="+low+","+high}></audio>
        <button type="button" onClick=${()=>{
            const a=audio.current;a.pause();
            if (a.currentTime<low || a.currentTime>=high) {setMessage("请先播放这句口播，暂停到关键词。");return;}
            setMessage("");setWord(a.currentTime);
        }}>标记说到这里</button>
        <p>在镜头内切一刀，把后半段放到前面。口播不变。只适合能调换先后的画面，连续动作请保留原顺序。</p>
        <button type="button" disabled=${word==null || source==null} onClick=${()=>{
            try {
                const next=alignShot(plan,index,source,word);
                markRepeats(next.rows);onApply({...next,original:plan});
            } catch(e){setMessage(e.message);}
        }}>对齐并预览两段</button>
        <p role="status">${message}</p>
    </details>`;
}

export function DirectionShotPreview({row,effect,width,height,plain=false,onMark}) {
    const still=useRef(null);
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
        ${onMark && html`<div>
            ${[-1,1].map(dir=>html`<button type="button" onClick=${()=>{
                const v=video.current;v.pause();
                v.currentTime=Math.max(start,Math.min(end-0.001,v.currentTime+dir/30));
            }}>${dir<0?"回退":"前进"} 1/30 秒</button>`)}
            <button type="button" onClick=${()=>{
                const v=video.current;v.pause();
                if (!v.seeking && v.readyState>=2) {
                    onMark(SourceClock.playerToSourceUs(clock,v.currentTime));
                    const canvas=still.current;
                    canvas.width=v.videoWidth;canvas.height=v.videoHeight;
                    canvas.getContext("2d").drawImage(v,0,0);canvas.hidden=false;
                }
            }}>标记动作并查看原图</button>
            <div style="overflow:auto;max-height:420px"><canvas hidden ref=${still} style="max-width:none"></canvas></div>
        </div>`}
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
    const [limit,setLimit]=useState("");
    const [aim,setAim]=useState(false);
    const [reviewCues,setReviewCues]=useState(false);
    const targetSeconds=aim && !script.trim()?Number(limit):undefined;
    const [kinds,setKinds]=useState({join:true,camera:true,card:true});
    const [selection,setSelection]=useState(null),[writing,setWriting]=useState("original"),[plan,setPlan]=useState(null);
    const [busy,setBusy]=useState(false),[status,setStatus]=useState("");
    const [local,setLocal]=useState(false), [gentle,setGentle]=useState(true);
    const locked=writing==="original" && !!script.trim();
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
    const sourceKey=JSON.stringify([project,workId,game,selected.map(r=>[r.id,r.status])]);
    useEffect(()=>{setPlan(null);setProposal(null);},[sourceKey]);
    const inserts=runs.filter(r=>!r.removed && r.sourceClock && (r.preparedPreview || r.completedEligible));
    const sharesSource=run=>selected.some(r=>r.sourceSha256===run.sourceSha256);
    const next = blocked ? "请先完成当前操作，保存或撤销修改。" : !workId ? "先点上方「新建作品」，或选择已有作品。"
        : !eligible.length ? "请到「素材」添加录像并分析画面。"
        : !selected.length ? "勾选要用的录像。自动选镜需要先分析画面。"
        : limit!=="" && (!Number.isSafeInteger(Number(limit)) || Number(limit)<1) ? "配音时长请填大于 0 的整秒数。"
        : !local && targetSeconds!==undefined && (targetSeconds<30 || targetSeconds>180) ? "按目标时长写稿，请填 30 到 180 秒。"
        : local && !script.trim() ? "请粘贴口播稿，本机粗剪会保留原文。"
        : local && selected.some(r=>!r.completedEligible) ? "本机粗剪只用分析完整的录像，请取消勾选未完成的录像。"
        : !local && motion && !Object.values(kinds).some(Boolean) && !image && !cueId && !insertId && !fxFile ? "选一种效果，或关闭自动动效。"
        : new Set(selected.map(r=>r.sourceSha256)).size !== selected.length ? "同一段录像只选一个版本。" : "";
    return html`<details id="direction-panel" open=${directionOpen?.current} onToggle=${e=>{if(directionOpen) directionOpen.current=e.currentTarget.open;}}><summary>自动剪整片</summary>
        <p class="next-step" role="status">${busy ? "正在处理，请稍等…" : next || (plan ? plan.rows.some(r=>r.gap) ? "还有 "+plan.rows.filter(r=>r.gap).length+" 句缺画面，已暂停剪片。" : "下方可以直接用整套方案，进时间线后再改。" : local ? "先看本机粗剪，再决定是否保存。" : "有原稿就贴到「口播稿」。没有稿子，在「创作要求」里写想讲什么。")}</p>
        ${pending.length>0 && html`<p role="status">还没分析，暂不参与选镜 · ${pending.map(r=>r.sourceName).join("、")}。请到「素材」点「分析全部待处理素材」。</p>`}
        <fieldset disabled=${blocked||busy} onInput=${()=>{setPlan(null);setStatus("");}}>
        <label class="check"><input type="checkbox" checked=${local} onChange=${e=>{setPlan(null);setLocal(e.target.checked);}}/>本机按稿粗剪</label>
        ${local && html`<p class="hint">请只勾选同一游戏的录像。按整句检索和配音时长排片，找不到时尝试相关画面。保存前可逐镜复看。不会调用云端模型。</p>
        <label class="check"><input type="checkbox" checked=${reviewCues} onChange=${e=>setReviewCues(e.target.checked)}/>优先保留口播线索，自动换镜一次（可能重复更多画面）</label>
        <label class="check"><input type="checkbox" checked=${gentle} onChange=${e=>setGentle(e.target.checked)}/>换片时淡化，环境镜头缓推</label>`}
        ${!local && game && html`<p class="hint">按「${game}」查资料，匹配的摘录会随稿件一起交给 DeepSeek。初剪后自动审片、调整镜头。</p>`}
        <label hidden=${local}>创作类型<select class="select" value=${mode} onChange=${e=>setMode(e.target.value)}>${["自动","攻略","故事","高光"].map(m=>html`<option>${m}</option>`)}</select></label>
        ${eligible.map(r=>html`<label class="check"><input type="checkbox" data-source=${r.id} checked=${ids.includes(r.id)}
          onChange=${e=>setSelection({game,ids:e.target.checked?[...ids,r.id]:ids.filter(i=>i!==r.id)})}/>${r.sourceName}${!r.completedEligible?" · 只查已分析的部分":""}${eligible.some(other=>other!==r && other.sourceSha256===r.sourceSha256) ? " · 版本 "+r.id.slice(0,6) : ""}</label>`)}
        <label>口播稿<textarea class="input" rows="4" placeholder=${local?"粘贴定稿正文":"粘贴原稿，或留空让 DeepSeek 按创作要求写稿。"} value=${script} onInput=${e=>setScript(e.target.value)}></textarea></label>
        ${!local && script.trim() && html`<label>稿件用法<select class="select" value=${writing} onChange=${e=>setWriting(e.target.value)}>
            <option value="original">照原稿剪</option><option value="adapt">参考这篇稿子改写</option>
        </select></label>`}
        <label>配音最长（秒）<input class="input" type="number" min="1" step="1" placeholder="不限时" value=${limit}
            onInput=${e=>setLimit(e.target.value)}/></label>
        ${limit && html`<p class="hint">${local||locked?"原稿逐字保留。超时会先缩短停顿，再加快语速。":"按时长安排字数和镜头，再用本机配音测时。"}</p>`}
        ${!local && !script.trim() && html`<label class="check"><input type="checkbox" checked=${aim} onChange=${e=>setAim(e.target.checked)}/>按目标时长写稿（30 到 180 秒，画面不足时会缩短）</label>`}
        <label hidden=${local} class="check"><input type="checkbox" checked=${motion} onChange=${e=>setMotion(e.target.checked)}/>自动动效（多一次文字调用）</label>
        <details hidden=${local} class="direction-options"><summary>选择动效和附加素材</summary>
        <p class="hint">开启自动动效后生效。</p>
        <div class="actions-row">${[["join","转场"],["camera","运镜"],["card","字卡和标注"]].map(([key,name])=>html`<label class="check">
            <input type="checkbox" checked=${kinds[key]} onChange=${e=>setKinds({...kinds,[key]:e.target.checked})}/>${name}</label>`)}</div>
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
        </details>
        <label>配乐<select class="select" value=${music} onChange=${e=>setMusic(e.target.value)}>
          <option value="">不加配乐</option><option value="sketch">按语速匹配本机试音曲（未确认使用权）</option>
          ${tracks.some(t=>t.licenseStatus==="user_declared") && html`<option value="match">按切点匹配已授权曲库</option>`}
          ${tracks.filter(t=>t.licenseStatus==="user_declared").map(t=>html`<option value=${t.trackId}>${t.title}</option>`)}
        </select></label>
        <label hidden=${local}>创作要求<textarea class="input" value=${instruction} onInput=${e=>setInstruction(e.target.value)}></textarea></label>
        </fieldset>
        <p hidden=${local} class="hint">DeepSeek 会收到稿件、要求和画面描述，按作品预算计费。配音在本机完成。</p>
        <button class="btn" disabled=${!!next||busy} onClick=${()=>run(async signal=>{
            setPlan(null);setProposal(null);
            if (local) {
                const result=await localCut({project,workId,runs:selected,script,reviewCues,maxSeconds:limit?Number(limit):undefined},signal,setStatus);
                if (result.rows.some(r=>r.gap)) { setPlan(result);setStatus("");return; }
                const track=["sketch","match"].includes(music)?music:tracks.find(t=>t.trackId===music && t.licenseStatus==="user_declared");
                if (music && !track) throw Error("曲库已变化，请重选配乐。");
                const effects=gentle?localEffects(result.rows):[];
                const finished=await finishDirection({...result,effects},{project,workId,runs:selected,track,tracks},signal);
                setProposal({rows:result.rows,effects});
                setPlan(finished);setStatus("");return;
            }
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
            const result=await direct({project,workId,runs:selected,mode,script,instruction,locked,game,targetSeconds,maxSeconds:limit?Number(limit):undefined},signal,setStatus);
            if (result.rows.some(r=>r.gap)) {
                setProposal(null);setPlan(result);setStatus("");return;
            }
            setStatus("正在编排后期…");
            const track=["sketch","match"].includes(music)?music:tracks.find(t=>t.trackId===music && t.licenseStatus==="user_declared");
            if (music && !track) throw Error("曲库已变化，请重选配乐。");
            const finished=await finishDirection(result,{project,workId,runs:selected,instruction,width,height,motion,kinds,track,tracks,sticker,sound,insert,fx},signal);
            setProposal({rows:result.rows,effects:finished.effects});
            setPlan(finished);
            setStatus([sticker && !finished.effects?.some(e=>e.kind==="sticker")?"本次未选用表情包。":"",
                sound && !finished.audioMix.effect?"本次未选用音效。":"",
                fx && !finished.effects?.some(e=>e.kind==="fx")?"本次未选用指定的外部画面特效。":"",
                insert && !finished.effects?.some(e=>e.kind==="insert")
                    ? (finished.insertEligible?"导演未选用指定的插入视频，保留原镜。":"本方案没有可用的插镜位置，保留原镜。"):""].join(""));
        })}>${local?"生成本机粗剪":"生成剪辑方案"}</button>
        <p role="status">${status}</p>
        ${plan && html`<section data-direction=${plan.local?"local":plan.preparedHash}><h3>${plan.title}</h3><p>${plan.direction} · 实测旁白 ${plan.asset.durationSeconds.toFixed(1)} 秒</p>
        ${plan.sources?.map(s=>html`<p class="hint">${s.name} · ${s.count} 个候选画面${s.partial?"，只查了已分析的部分":""}</p>`)}
        ${plan.reviewCount && html`<p class="hint">本机共查找 ${plan.sources.reduce((n,s)=>n+s.count,0)} 段画面。初剪发送 ${plan.initialCount} 段描述，审片发送 ${plan.reviewCount} 段描述。</p>`}
        ${plan.local && html`<p role="status">整句检索选用 ${plan.rows.filter(r=>r.localMatch).length} 镜，相关画面 ${plan.rows.filter(r=>r.choice && !r.localMatch).length} 镜，缺 ${plan.rows.filter(r=>r.gap).length} 镜。请展开镜头核对，相关画面不能证明具体动作或数字。</p>`}
        ${plan.local && html`<${LocalReview} rows=${plan.rows} reviewCues=${plan.reviewCues} />`}
        <${MissingShots} plan=${plan} pending=${pending.length} />
        ${!plan.local && plan.rows.some(r=>r.supporting && !r.gap) && html`<details>
            <summary>有 ${plan.rows.filter(r=>r.supporting && !r.gap).length} 句用了替代画面，查看缺什么</summary>
            ${plan.rows.map((r,i)=>r.supporting && !r.gap && html`<p>第 ${i+1} 句 · ${r.why}</p>`)}
        </details>`}
        ${plan.knowledge?.length>0 && html`<details><summary>找到 ${plan.knowledge.length} 段资料 · ${plan.rows.filter(r=>r.knowledgeIndex).length} 镜标注了参考资料</summary>
           ${plan.knowledge.map((k,i)=>html`<p><strong>${k.title}</strong> · ${k.source}</p><p>${k.text}</p>
              <p>${plan.rows.flatMap((r,n)=>r.knowledgeIndex===i+1?["第 "+(n+1)+" 镜"]:[]).join("、")||"未引用"}</p>`)}
        </details>`}
        ${plan.review && html`<details><summary>${plan.local ? "查看黑场和重复画面检查 · 初剪缺 "+plan.review.before.gaps+" 镜，调整后缺 "+plan.review.after.gaps+" 镜" : plan.review.after.gaps ? "查看审片记录" : "审片后调整了 "+plan.review.changes.length+" 镜 · 重复画面 "+plan.review.before.repeated.toFixed(1)+" → "+plan.review.after.repeated.toFixed(1)+" 秒"}</summary>
          ${plan.rows.some(fillWarning) && html`<p>第 ${plan.rows.flatMap((r,i)=>fillWarning(r)?[i+1]:[]).join("、")} 镜可能有转场遮罩。水面或闪光也会触发提示，已保留画面。</p>`}
          ${plan.review.problems>0 && html`<p>重新排镜后发现 ${plan.review.problems} 处问题，再换镜复查后还剩 ${plan.review.after.bad} 处。</p>`}
          <p>本机扫描整段录像避开黑场，每镜抽查三帧，检查白屏和相似画面。遇到大块纯色，会对照相邻帧检查是否有转场遮罩。DeepSeek 对照口播与画面记录复查选镜。统计不含转场。</p>
          ${plan.review.changes.map(c=>html`<p>第 ${c.shot} 镜 · ${c.problem} ${c.reason}</p>`)}
        </details>`}
        ${!plan.rows.some(r=>r.gap) && html`<p>配乐 · ${plan.musicTitle||"无"} · ${plan.effects?`选用 ${plan.effects.length} 项动效`:"未启用动效"}</p>`}
        ${plan.local && !plan.aligned && !plan.rows.some(r=>r.gap) && html`
            <button class="btn" disabled=${busy||blocked} onClick=${()=>run(async signal=>{
                setStatus("正在核对配音与原片…");
                const next=await reviewEvidence(plan,project,selected,signal);
                setPlan(next);setStatus("已按本机识别记录换镜并对齐。请查看新镜头和接缝，可撤销。");
            })}>按本机视觉记录自动换镜对齐</button>`}
        ${plan.applied && html`<details open><summary>自动对齐 ${plan.applied.length} 句 · 待核对 ${plan.skipped.length} 项</summary>
            <p>${plan.applied.join("、")}</p>${plan.skipped.map(reason=>html`<p>${reason}</p>`)}
        </details>`}
        ${plan.aligned && html`<button type="button" onClick=${()=>setPlan(plan.original)}>撤销动作对齐</button>`}
        ${!plan.aligned && plan.effects && proposal.effects.length > 0 && html`<details><summary>调整动效（${plan.effects.length} 项已选）</summary>${proposal.effects.map(e=>html`<label class="check">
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
                ${plan.local && !plan.aligned && html`<${ActionTiming} key=${plan.asset.assetJobId+"-"+i+"-"+r.choice.clip.startUs} plan=${plan} row=${r} index=${i} onApply=${setPlan} />`}
                <${DirectionShotPreview} row=${r} effect=${plan.effects?.includes(fx)?fx:null} width=${width} height=${height} plain=${!fx} />`}</details>`;
        })}</details>
        <button class="btn" disabled=${blocked||busy||plan.rows.some(r=>r.gap)} onClick=${()=>run(async signal=>{
            setStatus("正在保存导演版本…");
            const check=()=>signal.throwIfAborted();
            const audioMix=plan.song?{...plan.audioMix,...await assemblyMusic(plan,signal,check)}:plan.audioMix;
            const done=await createVersion(project,workId,game||plan.title,{...plan,audioMix,narrationOnly:true},signal,check);
            setStatus("已保存 "+done.jobId);onOpen(done);
        })}>用这套方案剪片</button></section>`}
    </details>`;
}
