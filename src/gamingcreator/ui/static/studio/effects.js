import {h} from "../vendor/preact.module.js";
import {useEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api, runs} from "./api.js";
import {directionCandidates} from "./direction.js";
import {measuredRows} from "./script-first.js";
import {editTimeline, joins} from "./preview.js";
import {annotationBody, newItem, overlayProblem} from "./overlays.js";

const html = htm.bind(h);
const names = {...joins, sound:"音效", sticker:"表情包", insert:"插入视频", fx:"外部画面特效", push:"缓推", pull:"缓拉", box:"描框", slide:"滑入", pop:"弹出", type:"逐字显现"};
const joinLength = fps => Math.round(fps * .3);
const corners = ["左下角","右下角","左上角","右上角"];

const clipLocked = (clips,locks,i) => (i === 0 && locks.first) || !!locks["clip:" + clips[i].clipId];

// A nominated video supplies an entire existing shot. Its own source range
// starts at the prepared picture clock, not at a model-supplied timecode.
function insertClip(run, frames, fps) {
    const startUs = run.sourceClock.videoStartUs, endUs = startUs + Math.ceil(frames * 1e6 / fps);
    if (endUs > Math.min(run.sourceClock.videoEndUs, run.durationUs)) return null;
    return {runId: run.id, sourceSha256: run.sourceSha256, startUs, endUs};
}

// All time and position calculations stay on the host, including when a join is rejected.
export function shotOptions(state, locks, facts, voice, fps, width, height) {
    const timeline = editTimeline(state.clips, fps);
    const locked = i => clipLocked(timeline,locks,i);
    const mayShorten = !state.audio.narration && !state.audio.mix.sourceEnvelope && !state.overlays.length;
    return timeline.map((c,i) => {
        const start = c.outStartFrame + c.transitionFrames;
        const end = c.outStartFrame + c.outFrames - (timeline[i+1]?.transitionFrames || 0);
        const caption = state.subtitleOverrides.find(s => s.clipId === c.clipId)?.text;
        const script = voice.filter(s => s.startFrame < end && s.startFrame + s.frames > start).map(s => s.text).join("");
        const line = [script, caption ?? c.scriptDraft].filter(Boolean).join(" ").trim();
        const evidence = facts.filter(({event,run}) => run.id === c.runId && run.sourceSha256 === c.sourceSha256
            && event.startUs < c.endUs && event.endUs > c.startUs);
        const picture = evidence.map(e => e.fact).join(" ");
        const options = [];
        const shot = {shot:i+1, start, end, line, picture, options};
        if (!picture || locked(i) || end-start < 5) return shot;
        if (state.sound && line) options.push("sound");
        if (state.insert && line && !c.transitionFrames && !timeline[i+1]?.transitionFrames
            && insertClip(state.insert.run,end-start,fps)) options.push("insert");
        const occupied = state.overlays.some(s => s.startFrame < end && s.endFrame > start);
        if (!locks.layers && !occupied && state.overlays.length < 16) {
            if (state.sticker && line) options.push("sticker");
            if (state.fx && line) options.push("fx");
            if (line || picture) options.push("slide","pop","type");
            // Only point at a fixed HUD region named in both the script and the visual evidence.
            const region = corners.find(key => line.includes(key) && evidence.some(e =>
                e.fact.includes(key) && /计数|数量|数值|按钮|图标|菜单|血量|进度/.test(e.fact.split(key)[1].slice(0,20))));
            if (region && width > height && !c.camera) {
                const {event} = evidence.find(e => e.fact.includes(region));
                const at = us => c.outStartFrame + Math.round((us-c.startUs) / c.rate * fps / 1e6);
                const from = Math.max(start,at(event.startUs)), to = Math.min(end,at(event.endUs));
                if (to > from) shot.region = {region,from,to,startUs:Math.max(c.startUs,event.startUs),
                    endUs:Math.min(c.endUs,event.endUs), fact:evidence.find(e=>e.event === event).fact};
            }
        }
        if (!c.camera && !occupied && /画面中[央心]|正中央/.test(picture) && end-start >= fps) options.push("push","pull");
        const prev = timeline[i-1];
        // A new director plan can include extra source frames before the incoming cut.
        const lead = c.availableLeadUs >= joinLength(fps)*1e6/fps;
        if ((mayShorten || lead) && prev && !locked(i-1) && !c.transitionFrames
            && Math.min(end-start,prev.outFrames-prev.transitionFrames) > 2*joinLength(fps)
            && !(prev.runId === c.runId && Math.abs(c.startUs-prev.endUs) < 100000))
            options.push(...Object.keys(joins));
        return shot;
    });
}

// A corner name narrows the search. Only measured native-resolution text can anchor a box.
export function locateBox(region, frames, width, height) {
    const text = region.fact.split(region.region)[1].replace(/\s/g,"");
    const targets = text.match(/\d+|[\u4e00-\u9fff]{2,}/g) || [];
    const hits = [];
    for (const f of frames) {
        const {imageWidth:w,imageHeight:h} = f;
        const scale = Math.min(width/w,height/h);
        for (const line of f.lines) {
            const words = line.words.filter(word => targets.includes(word.text)
                && (word.x < w/2) === region.region.includes("左") && (word.y < h/2) === region.region.includes("上"));
            if (!words.length) continue;
            const left = Math.min(...words.map(t => t.x)), right = Math.max(...words.map(t => t.x+t.width));
            const top = Math.min(...words.map(t => t.y)), bottom = Math.max(...words.map(t => t.y+t.height));
            const size = Math.ceil(scale * Math.max((right-left)*1.6,(bottom-top)*5));
            const x = Math.round((width + (left+right-w)*scale-size)/2);
            const y = Math.round((height + (top+bottom-h)*scale-size*240/640)/2);
            if (x < 0 || y < 0 || x+size > width || y+size*240/640 > height*.9) continue;
            hits.push({x:Math.round(x*10000/width),y:Math.round(y*10000/height),width:Math.round(size*10000/width),
                timeUs:f.timeUs, words:words.map(t=>t.text)});
        }
    }
    return hits.sort((a,b) => b.words.length-a.words.length)[0];
}

export function bindSuppliedVisual(kind, supplied, shot, fps, width, height) {
    if (kind === "insert") {
        const {run,description} = supplied;
        const clip = insertClip(run,shot.end-shot.start,fps);
        return {insert:{choice:{clip},name:run.sourceName,url:run.videoUrl,sourceClock:run.sourceClock,
            fact:"创作者指定的插入视频："+description}};
    }
    const {asset,name} = supplied;
    const item = newItem(asset,shot.end,width,height,fps);
    return {name:names.fx+" · "+name,asset,
        layer:{...item,x:0,y:0,width:10000,startFrame:shot.start}};
}

export async function proposeEffects(state, workId, locks, instruction, width, height, signal) {
    if (/禁用|不要动效|无动效|保持原画|连续操作不加/.test(instruction)) return {effects:[],shots:[]};
    if (!workId) throw Error("请先选择作品。");
    const {project, audio, editor:{fps}} = state;
    const available = (await runs(project,signal)).runs;
    const used = available.filter(run => state.clips.some(c => c.runId === run.id));
    if (state.insert) {
        const supplied = state.insert.run;
        const run = available.find(r => r.id === supplied.id && r.sourceSha256 === supplied.sourceSha256
            && r.sourceClock && r.videoUrl && !r.removed && (r.preparedPreview || r.completedEligible));
        if (!run) throw Error("指定的插入视频已变化，请在素材页核对。");
        state = {...state,insert:{...state.insert,run}};
    }
    const facts = await directionCandidates(project,used,signal);
    let voice = [];
    if (audio.narration) {
        const a = audio.asset;
        const timing = await api(`/api/creation/jobs/${a.assetJobId}/narration-timing`,{project,receipt:a.receiptSha256},{signal});
        voice = measuredRows(timing,a,project).map(row => ({...row,
            startFrame:audio.narration.startFrame + Math.round(row.startFrame*fps/30),frames:Math.round(row.frames*fps/30)}));
    }
    const shots = shotOptions(state,locks,facts,voice,fps,width,height);
    if (state.kinds) for (const s of shots) {
        s.options=s.options.filter(k=>Object.hasOwn(joins,k) ? state.kinds.join :
            ["push","pull"].includes(k) ? state.kinds.camera :
            ["slide","pop","type","box"].includes(k) ? state.kinds.card : true);
        if (!state.kinds.card) delete s.region;
    }
    for (const s of shots.filter(s=>s.region)) {
        const c = state.clips[s.shot-1];
        const {startUs,endUs} = s.region;
        const report = await api("/api/ocr-region", {}, {body:{project,run:c.runId,startUs,endUs},signal});
        if (report.runId !== c.runId || report.sourceSha256 !== c.sourceSha256) throw Error("定位证据与镜头来源不符。");
        const proof = locateBox(s.region,report.frames,width,height);
        if (proof) {
            s.region = {...s.region,...proof};
            s.region.from = Math.max(s.region.from,s.start+Math.floor((proof.timeUs-c.startUs)*fps*c.speed.denominator/(1e6*c.speed.numerator)) - c.transitionIn.frames - Math.round(fps/2));
            s.options.push("box");
        } else delete s.region;
    }
    if (!shots.some(s => s.options.length)) return {effects:[],shots};
    const reason = body => api("/api/creation/reasoning", {}, {body,signal});
    const payload = {instruction,fps,...(state.sound?{sound:state.sound.description}:{}),
        ...(state.sticker?{sticker:state.sticker.description}:{}),...(state.insert?{insert:state.insert.description}:{}),
        ...(state.fx?{fx:state.fx.description}:{}),
        shots:shots.map(s => ({...s,options:s.options.map(k => s.shot+"."+k)}))};
    const q = await reason({action:"prepare_effects",projectId:project,workId,payload});
    if (!q.budget.eligible) throw Error("动效提案超出自动预算，未发送。");
    const result = await reason({action:"execute_budget",preparedHash:q.preparedHash,snapshotFingerprint:q.snapshotFingerprint});
    if (!Array.isArray(result.effects)) throw Error("动效提案未通过检查。"+(result.failureStage || result.errorCode || ""));
    const effects = [];
    for (const pick of result.effects) {
        const s = shots[pick.shot-1];
        if (!s.options.includes(pick.kind)) throw Error("动效与可用选项不符。");
        const effect = {...pick, name:names[pick.kind]};
        if (Object.hasOwn(joins,pick.kind)) effect.transitionIn = {type:pick.kind,frames:joinLength(fps)};
        else if (["push","pull"].includes(pick.kind)) {
            const offset = s.start - editTimeline(state.clips,fps)[pick.shot-1].outStartFrame;
            effect.camera = {kind:pick.kind,start:offset,end:offset+s.end-s.start,x:50,y:50,size:32};
        } else if (pick.kind === "sound") {
            const {trackId,trackReceiptSha256}=state.sound.track;
            effect.sound={trackId,trackReceiptSha256,startFrame:s.start,gainDb:-12};
        } else if (pick.kind === "insert" || pick.kind === "fx") {
            Object.assign(effect,bindSuppliedVisual(pick.kind,state[pick.kind],s,fps,width,height));
        } else if (pick.kind === "sticker") {
            const asset=state.sticker.asset;
            const item=newItem(asset,s.end,width,height,fps);
            const w=Math.max(1,Math.floor(Math.min(2000,2500*asset.width*height/(width*asset.height))));
            effect.asset=asset;
            effect.layer={...item,width:w,x:500,y:500,startFrame:s.start,endFrame:Math.min(s.end,s.start+2*fps)};
        } else {
            const box = pick.kind === "box";
            const body = box ? annotationBody("box") : {kind:"text",preset:"chapter",text:pick.text};
            const asset = await api("/api/creation/overlay-assets", {}, {body,signal});
            const span = {startFrame:s.start,endFrame:Math.min(s.end,s.start+Math.round(fps*2.4))};
            const item = newItem(asset,s.end,width,height,fps,span);
            effect.asset = asset;
            effect.layer = box ? {...item,annotation:"box",startFrame:s.region.from,endFrame:s.region.to,
                x:s.region.x,y:s.region.y,width:s.region.width}
                : {...item,motion:pick.kind,fadeInFrames:0};
        }
        effects.push(effect);
    }
    return {effects,shots,blockedEffects:result.blockedEffects,preparedHash:q.preparedHash};
}

export function projectEffects(state, choices, width, height) {
    const {fps} = state.editor;
    const clips = state.clips.map((clip,i) => {
        const effect = choices.find(e => e.shot === i+1);
        if (effect?.transitionIn) return {...clip,transitionIn:effect.transitionIn};
        if (effect?.camera) return {...clip,camera:effect.camera};
        return clip;
    });
    const before = editTimeline(state.clips,fps), after = editTimeline(clips,fps);
    const overlays = [...state.overlays], overlayAssets = [...state.overlayAssets];
    for (const {shot,layer,asset} of choices) {
        if (!layer) continue;
        const shift = before[shot-1].outStartFrame - after[shot-1].outStartFrame;
        overlays.push({...layer,startFrame:layer.startFrame-shift,endFrame:layer.endFrame-shift});
        overlayAssets.push(asset);
    }
    const total = after.at(-1).outStartFrame + after.at(-1).outFrames;
    const problem = overlayProblem(overlays,overlayAssets,total,width,height);
    if (problem) throw Error(problem);
    return {clips,overlays,overlayAssets};
}

function details(effect, shot, fps) {
    const {layer, camera, transitionIn} = effect;
    const start = layer?.startFrame ?? (shot.start - (transitionIn?.frames || 0));
    const end = layer?.endFrame ?? (transitionIn ? shot.start : shot.end);
    const seconds = f => (f/fps).toFixed(2);
    const param = layer ? [layer.text || shot.region.region,
        "左 " + layer.x/100 + "% · 上 " + layer.y/100 + "% · 宽 " + layer.width/100 + "%"].join(" · ")
        : camera ? "中心 50% × 50% · 1–1.22 倍" : "上一镜交界 · " + transitionIn.frames + " 帧";
    return {start, label:`第 ${effect.shot} 镜 · ${effect.name} · ${seconds(start)}–${seconds(end)} 秒 · ${param}`};
}

export function EffectsPanel({editing, workId, locks, width, height, blocked, preview, seek}) {
    const [instruction,setInstruction] = useState(""), [proposal,setProposal] = useState(null);
    const [selected,setSelected] = useState([]), [busy,setBusy] = useState(false), [message,setMessage] = useState("");
    const controller = useRef(null);
    useEffect(() => () => { controller.current?.abort(); preview(null); }, [preview]);
    const fps = editing.editor.fps;
    const protectedItem = e => clipLocked(editing.clips,locks,e.shot-1)
        || (e.transitionIn && clipLocked(editing.clips,locks,e.shot-2)) || (e.layer && locks.layers);
    const accepted = selected.filter(e=>!protectedItem(e));
    const clear = () => { setProposal(null); setSelected([]); preview(null); setMessage(""); };
    async function generate() {
        clear();
        setBusy(true);
        controller.current = new AbortController();
        try {
            const p = await proposeEffects(editing,workId,locks,instruction,width,height,controller.current.signal);
            setProposal(p);
            setSelected(p.effects);
            if (!p.effects.length) setMessage("本次保留原剪辑，零新增动效。");
        } catch (err) { setMessage(err.message); }
        finally { setBusy(false); }
    }
    function show(choices, save, frame) {
        try {
            const patch = projectEffects(editing,choices,width,height);
            if (save) {
                editing.ops.effects(patch,editing.editEpoch);
                clear();
            } else {
                preview(patch);
                seek(frame);
            }
        } catch (err) { setMessage(err.message); }
    }
    return html`<details class="group" id="effects-panel"><summary>助手提案 · 按内容编排动效</summary>
        <fieldset disabled=${blocked || busy || editing.status !== "ready"}>
            <label>动效要求<textarea class="input" value=${instruction} placeholder="留空由助手选择，也可填写禁用动效"
                onInput=${e => { clear(); setInstruction(e.currentTarget.value); }} /></label>
            <p class="hint">按作品预算发送稿句、镜头边界和画面文字给 DeepSeek。保留锁定内容。勾选接受，取消勾选拒绝。</p>
            <button class="btn" type="button" onClick=${generate}>生成动效提案</button>
            ${proposal?.blockedEffects?.map(reason=>html`<p role="alert">${reason}</p>`)}
            ${proposal?.effects.map(effect => {
                const shot = proposal.shots[effect.shot-1];
                const {start,label} = details(effect,shot,fps);
                return html`<section key=${effect.shot}>
                    <label class="check"><input type="checkbox" disabled=${!!protectedItem(effect)} checked=${accepted.includes(effect)}
                        onChange=${e => {preview(null); setSelected(e.currentTarget.checked ? [...selected,effect] : selected.filter(s=>s!==effect));}}/>${label} ${protectedItem(effect) ? "· 已保护" : ""}</label>
                    <p>${effect.why}</p><details><summary>稿句与画面依据</summary><p>${shot.line}</p><p>${shot.picture}</p></details>
                    <button type="button" disabled=${!!protectedItem(effect)} onClick=${()=>show([effect],false,start)}>预览此项</button>
                </section>`;
            })}
            ${proposal?.effects.length > 0 && html`<button type="button" disabled=${!accepted.length} onClick=${()=>show(accepted,false,0)}>预览所选</button>
                <button type="button" disabled=${!accepted.length} onClick=${()=>show(accepted,true)}>应用所选到草稿</button>
                <button type="button" onClick=${clear}>取消提案</button>`}
        </fieldset><p role="status">${busy ? "正在核对镜头并编排动效…" : message}</p>
    </details>`;
}
