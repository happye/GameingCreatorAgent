// One measured local narration drives a source-bound first cut. No plan exists until confirmation.
import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {openDraft, storeDraft, checkedRecording, checkedClip, savedRecordingSource, assertCurrentDraft} from "./script_drafts.js";
import {payloadHash} from "./clip_drafts.js";
import {orderedFill, ScriptFill, endingRow, ScriptTail} from "./script_fill.js";
import {assemblyRows, assemblySources, avoidOneBlack, movableRoughRow, ScriptAssembly} from "./script_assembly.js";
import {checkedReport} from "./shot-boundaries.js";
import {prepareSketch, registeredSketch, registerSketch, scoreForSpeech} from "./music_sketches.js";
import {preferLocal, readBase64} from "./audio.js";
import {candidates, verifyFrame} from "./crosscut.js";
import {matchingText} from "./time-location.js";
import {ProjectDialog} from "./media-preparation.js";
import {SourcePreview} from "./proposal.js";
import {ScriptVisual, sentenceOptions} from "./script_visual.js";
import {groupRecordings} from "./recordings.js";

const html = htm.bind(h);
const fps = 30;
const seconds = value => (value / 1e6).toFixed(3);
const noSources = "请先添加至少一段可预览的原片。";

// Adjacent sample boundaries can move while every rounded frame stays the same.
const timingHash = timing => payloadHash([timing.sampleRate, timing.sampleCount,
    timing.spans.map(span => [span.startSample, span.endSample, span.text])]);

export function measuredRows(timing, asset, project) {
    const {sampleRate, sampleCount, spans} = timing;
    if (timing.projectId !== project || timing.assetJobId !== asset.assetJobId
        || timing.receiptSha256 !== asset.receiptSha256 || sampleRate !== asset.sampleRate
        || sampleCount !== asset.sampleCount || !Number.isSafeInteger(sampleRate) || sampleRate <= 0
        || !Number.isSafeInteger(sampleCount) || sampleCount <= 0 || !Array.isArray(spans)
        || spans.map(span => span.text).join("") !== asset.text) {
        throw Error("无法核对本机录音与定稿的逐句时间，请检查稿件。");
    }
    let sample = 0, frame = 0;
    const rows = [];
    for (const span of spans) {
        if (span.startSample !== sample || !Number.isSafeInteger(span.endSample)
            || span.endSample < sample || span.endSample > sampleCount) throw Error("录音分段不连续。");
        sample = span.endSample;
        const end = Math.ceil(sample * fps / sampleRate);
        if (end <= frame || !span.text.trim()) {
            if (span.text.trim()) throw Error("有句子不足一帧，请合并短句后重试。");
            continue;
        }
        rows.push({text: span.text, startFrame: frame, frames: end - frame, keyword: "", choice: null});
        frame = end;
    }
    if (!rows.length || sample !== sampleCount) throw Error("未获得可核对的逐句旁白时长。");
    if (rows.length > 100) throw Error("每个首版最多 100 镜，请拆分稿件。");
    rows.at(-1).frames += Math.ceil(sampleCount * fps / sampleRate) - frame;
    return rows;
}

export async function measure(project, text, voiceId, signal, check, maxSeconds) {
    const payload = {projectId: project, text, voiceId, ...(maxSeconds ? {maxSeconds} : {})};
    const scope = "script-first:" + await payloadHash(payload);
    check();
    const accepted = await client.submit("narration", payload, scope);
    signal.throwIfAborted();
    const done = await client.settle(accepted.jobId, signal);
    const asset = done.narrationAsset;
    if (done.status !== "completed") {
        client.forgetIntent("narration", scope);
        throw Error(done.error?.message || "本机合成未完成，请重试。");
    }
    if (done.kind !== "narration" || done.projectId !== project || done.jobId !== accepted.jobId
        || asset?.assetJobId !== done.jobId || asset.voice?.voiceId !== voiceId || asset.text !== text) {
        throw Error("旁白与当前项目、音色或定稿不一致。");
    }
    const timing = await client.api(`/api/creation/jobs/${asset.assetJobId}/narration-timing`,
        {project, receipt: asset.receiptSha256}, {signal});
    return {asset, rows: measuredRows(timing, asset, project), clockHash:await timingHash(timing)};
}

// Rebind the selection against current evidence rather than trusting cached facts or media paths.
async function recoverChoice(project, pick, row, runs, sources, occupied, signal, fingerprint = false) {
    const checked = checkedClip(pick, row, runs, occupied, fps);
    if (!checked) return null;
    const {run, clip} = checked;
    if (pick.manual === true) {
        return {clip, name: run.sourceName, clock: run.sourceClock, url: run.videoUrl,
            manual: true, sequential:pick.sequential === true, eventId: JSON.stringify(clip)};
    }
    const view = sources.find(source => source.run.id === run.id)?.view;
    const reading = selectedDamage(row, pick);
    if (!view || (!reading && !matchingTerms(row).includes(pick.term))) return null;
    for (const hit of scriptCandidates(project, run, view, row, pick.term, clip.endUs - clip.startUs)) {
        if (reading && damageReading(hit.fact) !== reading) continue;
        if (hit.eventId !== pick.eventId || hit.frameUs !== pick.frameUs || hit.clip.startUs !== clip.startUs) continue;
        try {
            const imageHash = await verifyFrame(hit, signal, fingerprint);
            return {...hit, imageHash, url: view.media.videoUrl, clock: run.sourceClock};
        } catch { signal.throwIfAborted(); return null; }
    }
    return null;
}

// The timing endpoint re-verifies the job, audio and receipt, and rejects
// non-local engines. Bind exact source samples, not just rounded video frames.
async function readRecording(project, text, saved, signal) {
    const asset = checkedRecording(saved, await client.job(saved.id, signal), project, text);
    const timing = await client.api(`/api/creation/jobs/${saved.id}/narration-timing`,
        {project, receipt: saved.receipt}, {signal});
    return {asset, timing, rows: measuredRows(timing, asset, project), clockHash:await timingHash(timing)};
}

export async function reuseRecording(project, workId, text, source, signal, expected = null) {
    if (!source || !workId) throw Error("请先在当前作品打开原先带旁白的已保存版本。");
    if (text !== source.asset.text || [...text].length > 10000) {
        throw Error("定稿正文与原录音不一致或超过一万字。");
    }
    for (const jobId of [source.parent, source.root]) {
        const scope = await client.api("/api/creation/work-scope", {projectId: project, jobId}, {signal});
        if (scope.workId !== workId) throw Error("原版本不属于当前作品，不能复用旁白。");
    }
    const edit = await client.api(`/api/creation/jobs/${source.parent}/edit`, {planId: source.plan}, {signal});
    if (await payloadHash(savedRecordingSource(edit)) !== await payloadHash(source)) {
        throw Error("原版本或旁白绑定已变化，请重新打开版本。");
    }
    const {asset, timing, rows, clockHash} = await readRecording(project, text, {
        id: source.asset.assetJobId, receipt: source.asset.receiptSha256, voice: source.asset.voice.voiceId,
    }, signal);
    // Rounding the first boundary up to a frame can disguise a one-sample sentence.
    if (timing.spans.some(span => /[\p{L}\p{N}]/u.test(span.text)
        && (span.endSample - span.startSample) * fps < timing.sampleRate)) {
        throw Error("原录音有句子不足一帧，不能复用。");
    }
    if (await payloadHash(asset) !== await payloadHash(source.asset) || rows.length !== asset.captionCueCount) {
        throw Error("无法核对完整录音、音色或逐句字幕。");
    }
    const fromVersion = await payloadHash([project, workId, source, timing]);
    if (expected !== null && fromVersion !== expected) throw Error("原版本或逐句时长已变化，请重新核对录音。");
    signal.throwIfAborted();
    return {asset, rows, fromVersion, clockHash};
}

async function recoverScript(project, workId, text, saved, runs, source, signal) {
    if (typeof saved.id !== "string" || !/^[a-f0-9]{32}$/.test(saved.id)
        || typeof saved.receipt !== "string" || !/^[a-f0-9]{64}$/.test(saved.receipt)
        || !Array.isArray(saved.rows) || saved.rows.length > 100) throw Error("原录音记录无效，仅保留正文。");
    const reused = Object.hasOwn(saved, "fromVersion");
    if (reused && (!source || saved.id !== source.asset.assetJobId || saved.receipt !== source.asset.receiptSha256
        || saved.voice !== source.asset.voice.voiceId || typeof saved.fromVersion !== "string")) {
        throw Error("请先打开复用录音时的原版本，草稿未覆盖。");
    }
    const {asset, rows, fromVersion, clockHash} = reused
        ? await reuseRecording(project, workId, text, source, signal, saved.fromVersion)
        : await readRecording(project, text.trim(), saved, signal);
    if (Object.hasOwn(saved, "tailSeconds")) {
        const extra = endingRow(rows, saved.tailSeconds, fps);
        const last = saved.rows.at(-1);
        if (!extra || saved.clockHash !== clockHash || last?.keyword !== ""
            || (last.pick !== null && last.pick?.manual !== true)) throw Error("收尾镜头无法核对，草稿未覆盖。");
        rows.push(extra);
    }
    if ((saved.clockHash !== undefined && saved.clockHash !== clockHash)
        || rows.length !== saved.rows.length || rows.some((row, i) =>
        row.startFrame !== saved.rows[i]?.startFrame || row.frames !== saved.rows[i]?.frames
        || typeof saved.rows[i]?.keyword !== "string")) throw Error("逐句时长已变化，仅保留正文。");
    const sources = await inspections(project, runs, signal);
    const occupied = [];
    let missing = 0;
    for (const [i, row] of rows.entries()) {
        signal.throwIfAborted();
        const {keyword, pick} = saved.rows[i];
        row.keyword = keyword;
        if (!pick) continue;
        row.choice = await recoverChoice(project, pick, row, runs, sources, occupied, signal);
        if (row.choice) occupied.push(row.choice.clip);
        else missing++;
    }
    return {asset, sources, rows, missing, fromVersion, clockHash, tailSeconds:saved.tailSeconds};
}

async function inspections(project, runs, signal) {
    const sources = [];
    for (const run of runs) {
        if (!run.completedEligible || !run.sourceClock) continue;
        try {
            const view = await client.inspect(project, run.id, signal);
            if (client.matchesInspection(view, project, run)) sources.push({run, view});
        } catch { signal.throwIfAborted(); }
    }
    return sources;
}

// Keep whole phrases from the locked speech; a shared noun isn't evidence
// for the action in a longer phrase. Explicit object searches still work.
function matchingTerms(row) {
    if (row.keyword.trim()) return [row.keyword.trim()];
    const phrases = matchingText(row.text).match(/[\p{L}\p{N}]+(?:(?:[ \t]+|(?<=\d)[.,](?=\d))[\p{L}\p{N}]+)*/gu) || [];
    // Each measured span has one shot. Evidence for a later clause cannot
    // establish the action at the start of that shot.
    return phrases.filter(term => term.length >= 2).slice(0, 1);
}

function scriptCandidates(project, run, view, row, term, duration, trace) {
    return candidates(project, run, view, term, duration, null, "", {requireConsistent: !row.keyword.trim(), trace});
}

// Explicit retry only. The number must belong to this field in one affirmative fact.
function damageReading(text) {
    const line = text.normalize("NFKC").trim();
    const field = /^(?:累计伤害(?:\s*DAMAGE)?|总伤害|DAMAGE栏)(?:达到|为|是|显示)?\s*(?=\d)/i.exec(line);
    if (!field) return null;
    const match = /^([1-9]\d{0,2}(?:,\d{3})+|[1-9]\d*)\s*点?[。!]?$/i.exec(line.slice(field[0].length));
    // A decimal or a second requirement must not fall back to the integer prefix.
    return match?.[1].replaceAll(",", "") ?? "";
}

// A numeric sentence never has "伤害" alone as its opening term. An explicit
// user keyword must still follow the ordinary search path when reopening a draft.
function selectedDamage(row, pick) {
    return pick?.term === "伤害" && !row.keyword.trim() && damageReading(row.text);
}

async function matchRow(project, sources, row, occupied, signal, trace, reading) {
    const duration = Math.ceil(row.frames * 1e6 / fps);
    for (const term of reading ? ["伤害"] : matchingTerms(row)) {
        for (const {view, run} of sources) {
            for (const hit of scriptCandidates(project, run, view, row, term, duration, trace)) {
                if (reading && damageReading(hit.fact) !== reading) {
                    if (trace) trace.numberRejected++;
                    continue;
                }
                if (occupied.some(other => other && other.clip.sourceSha256 === hit.clip.sourceSha256
                    && other.clip.startUs < hit.clip.endUs && other.clip.endUs > hit.clip.startUs)) {
                    if (trace) trace.overlaps++;
                    continue;
                }
                try { await verifyFrame(hit, signal); }
                catch {
                    signal.throwIfAborted();
                    if (trace) trace.unreadable++;
                    continue;
                }
                return {...hit, url: view.media.videoUrl, clock: run.sourceClock};
            }
        }
    }
    return null;
}

function matchTrace(sources, row) {
    return {
        text:row.text, term:matchingTerms(row)[0] || "", started:performance.now(),
        total:sources.reduce((n, s) => n + s.view.timeline.length, 0),
        checked:0, conflicts:0, matches:0, replayable:0, witnesses:0, overlaps:0, unreadable:0
    };
}

// Diagnostics are opt-in. Never persist them in the draft or scan beyond the first usable hit.
function matchOutcome(t, choice) {
    if (choice) return "selected";
    if (!t.term) return "noTerm";
    if (!t.total) return "noAnalysis";
    if (!t.matches) return t.conflicts ? "conflict" : "noPhrase";
    if (!t.replayable) return "range";
    if (!t.witnesses) return "noFrame";
    if (t.numberRejected === t.witnesses) return "numberMismatch";
    return t.unreadable ? "unreadable" : "overlap";
}

export async function findAll(project, sources, rows, signal, diagnostics, {damageStudy = false} = {}) {
    const found = [];
    for (const row of rows) {
        const reading = damageStudy && !row.keyword.trim() && damageReading(row.text);
        const trace = diagnostics && matchTrace(sources, row);
        if (reading && trace) Object.assign(trace, {term:"伤害", reading, numberRejected:0});
        const choice = reading === "" ? null :
            await matchRow(project, sources, row, found.map(r => r.choice), signal, trace, reading);
        if (trace) {
            const {started, ...counts} = trace;
            diagnostics.push({...counts, outcome:reading === "" ? "unsupportedNumber" : matchOutcome(trace, choice), ms:performance.now()-started,
                unchecked:trace.total-trace.checked, frameId:choice?.frameId, clip:choice?.clip});
        }
        found.push({...row, choice});
    }
    return found;
}

async function findForEditor(project, sources, rows, signal) {
    const diagnostics = [];
    const found = await findAll(project, sources, rows, signal, diagnostics);
    return found.map((row, i) => row.choice ? row : {...row, gap: diagnostics[i].outcome});
}

function gapMessage(row, number) {
    const term = matchingTerms(row)[0];
    const retry = `换个关键词，点「重找第 ${number} 段」，或手动选画面。`;
    switch (row.gap) {
        case "noTerm": return "这句没有可查找的完整短语。" + retry;
        case "noAnalysis": return "当前素材没有可查找的画面描述。可手动选画面。";
        case "numberMismatch": return `没有查到累计伤害为 ${damageReading(row.text)} 的画面。请核对原片或手动选画面。`;
        case "conflict": return `描述里提到了「${term}」，但没有明确显示它发生了。` + retry;
        case "noPhrase": return `画面描述中没找到「${term}」。` + retry;
        case "range": return `找到了「${term}」，但无法按本段时长定位原片。请手动选画面。`;
        case "noFrame": return `找到了「${term}」，但片段内没有可核对的采样帧。请手动选画面。`;
        case "unreadable": return `找到了「${term}」，但采样帧打不开。可点「重找第 ${number} 段」再试，或手动选画面。`;
        case "overlap": return `上次找到的「${term}」片段与其他段落重叠。` + retry;
        default: return `点「重找第 ${number} 段」查找，或手动选画面。`;
    }
}

export async function createVersion(project, workId, game, {rows, asset, fromVersion, audioMix, scriptOrigin, effects = [], narrationOnly=false}, signal, check) {
    const clips = rows.map(row => row.choice.clip);
    // The manual parent contains the extra lead-in frames. The revision spends
    // exactly these frames on each join, so every spoken line keeps its clock.
    const picks = rows.map((_, i) => effects.find(e => e.shot === i + 1));
    const lead = i => picks[i]?.transitionIn?.frames || 0;
    let extra = 0;
    const parentStarts = rows.map((row, i) => {
        const start = row.startFrame + extra;
        extra += lead(i);
        return start;
    });
    const layers = effects.filter(e => e.layer).map(e => e.layer);
    const payload = {projectId: project, ...(workId ? {workId} : {}), game, clips, ...(scriptOrigin ? {scriptOrigin} : {})};
    const scope = "script-first:" + await payloadHash([asset.assetJobId, payload]);
    check();
    const accepted = await client.submit("manual-plan", payload, scope);
    const job = await client.settle(accepted.jobId, signal);
    if (job.kind !== "plan" || job.projectId !== project || job.jobId !== accepted.jobId) {
        throw Error("无法核对首版所属项目。");
    }
    if (job.status !== "completed") {
        client.forgetIntent("manual-plan", scope);
        throw Error(job.error?.message || "未能生成镜头方案。");
    }
    const owner = await client.api("/api/creation/work-scope", {projectId: project, jobId: job.jobId}, {signal});
    if ((owner.workId || null) !== (workId || null)) throw Error("方案不属于当前作品，请重新核对。");
    const editor = await client.api(`/api/creation/jobs/${job.jobId}/edit`, {planId: "manual"}, {signal});
    if (editor.parentJobId !== job.jobId || editor.planId !== "manual" || editor.fps !== fps
        || editor.clips.length !== rows.length || editor.clips.some((clip, i) =>
            clip.outputFrames !== rows[i].frames + lead(i) || clip.outputStartFrame !== parentStarts[i]
            || Object.keys(clips[i]).some(key => clips[i][key] !== clip[key]))) {
        throw Error("方案的镜头或时间与已确认内容不一致，未附加录音。");
    }
    signal.throwIfAborted();
    const narration = {assetJobId: asset.assetJobId, receiptSha256: asset.receiptSha256,
        startFrame: 0, gainDb: 0, ducking: "narration-v1"};
    const revision = {revisionGuard: "new", ...(audioMix ? {audioMix} : {}),
        ...(narrationOnly && asset.captionCueCount>0 ? {
            subtitleOverrides:editor.clips.map(({clipId})=>({clipId,text:""}))
        } : {}),
        parentJobId: job.jobId, planId: "manual", expectedParentReceiptSha256: editor.expectedParentReceiptSha256,
        ...(layers.length ? {overlays:{schemaVersion:"creation-overlays-v1",items:layers}} : {}),
        clips: editor.clips.map(({clipId, startUs, endUs}, i) => ({clipId, startUs, endUs,
            ...(picks[i]?.camera ? {camera:picks[i].camera} : {}),
            speed: {numerator: 1, denominator: 1}, transitionIn: picks[i]?.transitionIn || {type: "cut", frames: 0}})), narration,
    };
    const revisionScope = "script-first:" + await payloadHash(revision);
    check("镜头方案已登记，未附加录音。");
    const saved = await client.submit("revision", revision, revisionScope);
    const done = await client.settle(saved.jobId, signal);
    if (done.jobId !== saved.jobId || done.parentJobId !== job.jobId || done.projectId !== project
        || done.kind !== "revision" || done.status !== "completed") {
        if (done.jobId === saved.jobId && ["failed", "cancelled", "interrupted"].includes(done.status)) client.forgetIntent("revision", revisionScope);
        throw Error(done.error?.message || "镜头方案已登记，旁白版本未完成。请重试。");
    }
    const child = await client.api(`/api/creation/jobs/${done.jobId}/edit`, {planId: "manual"}, {signal});
    if (child.parentJobId !== done.jobId || child.planId !== "manual" || child.fps !== fps
        || Object.keys(narration).some(key => child.narration?.[key] !== narration[key])
        || (audioMix && (audioMix.sourceGainDb !== child.audioMix?.sourceGainDb || audioMix.ducking !== child.audioMix?.ducking
            || (audioMix.bgm == null ? child.audioMix?.bgm != null : Object.keys(audioMix.bgm).some(key => child.audioMix?.bgm?.[key] !== audioMix.bgm[key]))))
        || child.clips.length !== rows.length || child.clips.some((clip, i) =>
            clip.outputFrames !== rows[i].frames + lead(i) || clip.outputStartFrame + lead(i) !== rows[i].startFrame
            || clip.transitionIn?.type !== revision.clips[i].transitionIn.type
            || Object.keys(clips[i]).some(key => clips[i][key] !== clip[key]))) {
        throw Error("首版与定稿录音或选段不一致，未自动打开。");
    }
    if (fromVersion) {
        const childOwner = await client.api("/api/creation/work-scope", {projectId: project, jobId: done.jobId}, {signal});
        const binding = savedRecordingSource(child);
        if (childOwner.workId !== workId || binding?.root !== job.jobId
            || await payloadHash(binding.asset) !== await payloadHash(asset)) {
            throw Error("首版归属或录音回执不一致，未打开。已保留草稿。");
        }
    }
    return {...done, planId: "manual"};
}

function ManualShot({run, rows, index, use, busy, initialUs}) {
    const video = useRef(null);
    const [position, setPosition] = useState(String((initialUs ?? run.sourceClock.videoStartUs) / 1e6));
    const [observed, setObserved] = useState(null);
    const [message, setMessage] = useState("");
    const [clock] = SourceClock.clockCandidates(run);
    const url = run.videoUrl;
    const startUs = position.trim() ? Math.round(Number(position) * 1e6) : NaN;
    const durationUs = Math.ceil(rows[index].frames * 1e6 / fps);
    const endUs = startUs + durationUs;
    const valid = SourceClock.intervalReplayable(clock, startUs, endUs);
    const overlaps = rows.some(({choice}, i) => i !== index && choice?.clip.sourceSha256 === run.sourceSha256
        && startUs < choice.clip.endUs && endUs > choice.clip.startUs);
    const problem = !valid ? "这段画面超出了原片范围，请重新选择开头或结尾。"
        : overlaps ? "与其他段的原片区间重叠，请换个入点。" : "";
    useLayoutEffect(() => {
        if (!observed || initialUs == null) return;
        const player = video.current;
        const seek = () => {
            const t = SourceClock.sourceUsToPlayerSeconds(observed, initialUs);
            if (t != null && player.paused) player.currentTime = t;
        };
        if (player.readyState >= 1) seek();
        else player.addEventListener("loadedmetadata", seek, {once:true});
        return () => player.removeEventListener("loadedmetadata", seek);
    }, [observed]);
    useLayoutEffect(() => {
        let current = true;
        if (initialUs != null) video.current.scrollIntoView({block:"nearest"});
        SourceClock.establish([clock], new URL(url, location.href).href).then(result => {
            if (!current) return;
            if (result.established) setObserved(result.clock);
            else setMessage("浏览器无法核准进度条时间，可按原片秒数填写。");
        }).catch(() => { if (current) setMessage("读取预览失败，可按原片秒数填写。"); });
        return () => { current = false; };
    }, []);
    const capture = fromEnd => {
        const el = video.current;
        el.pause();
        const us = !el.seeking && el.readyState >= 2 && SourceClock.captureSourceUs(observed, el.currentTime);
        if (!Number.isSafeInteger(us)) { setMessage("请等画面加载后再设置入点。"); return; }
        setMessage(""); setPosition(String((fromEnd ? us - durationUs : us) / 1e6));
    };
    const apply = () => {
        if (problem || busy) return;
        const clip = {runId: run.id, sourceSha256: run.sourceSha256, startUs, endUs};
        use({clip, name: run.sourceName, clock: run.sourceClock, url, manual: true,
            eventId: JSON.stringify(clip)});
    };
    return html`<video ref=${video} src=${url} controls playsinline preload="metadata"
            aria-label=${`第 ${index + 1} 段手动取景`} style=${{width:"100%",maxHeight:"220px"}} />
        <p class="hint">这段需要 ${seconds(durationUs)} 秒。选定开头或结尾，另一端会跟着移动，保持配音同步。</p>
        <div class="actions-row">
            <button class="btn ghost" disabled=${busy || !observed} onClick=${()=>capture(false)}>用当前画面作入点</button>
            <button class="btn ghost" disabled=${busy || !observed} onClick=${()=>capture(true)}>用当前画面作出点</button>
            <label>入点秒 <input class="input" type="number" min="0" step="0.001" value=${position}
                disabled=${busy} aria-label=${`第 ${index + 1} 段入点秒`}
                onInput=${e => setPosition(e.currentTarget.value)} /></label>
            <label>出点秒 <input class="input" type="number" min="0" step="0.000001" disabled=${busy}
                aria-label=${`第 ${index + 1} 段出点秒`} value=${Number.isFinite(endUs) ? endUs/1e6 : ""}
                onInput=${e => setPosition(e.currentTarget.value ? String((Math.round(Number(e.currentTarget.value)*1e6)-durationUs)/1e6) : "")} /></label>
        </div>
        ${message && html`<p class="note">${message}</p>`}
        <p class=${problem ? "note" : "hint"}>${problem || `${rows[index].tail ? "按收尾时长" : "按本句旁白"}取到 ${seconds(endUs)} 秒。`}</p>
        <button class="btn" disabled=${busy || !!problem} onClick=${apply}>采用这段原片</button>`;
}

function ManualPicker({runs, rows, index, busy, update, onClose, seed}) {
    const [id, setId] = useState(seed?.runId || rows[index].choice?.clip.runId || runs[0].id);
    const run = runs.find(item => item.id === id);
    return html`<div class="field">
        <label>来源录像<select class="input" aria-label=${`第 ${index + 1} 段来源录像`} value=${id}
            disabled=${busy} onChange=${e => setId(e.currentTarget.value)}>
            ${runs.map(r => html`<option value=${r.id}>${r.sourceName}</option>`)}
        </select></label>
        ${run && html`<${ManualShot} key=${id} run=${run} rows=${rows} index=${index} busy=${busy}
            initialUs=${seed?.runId === id ? seed.startUs : null}
            use=${choice => { update({...rows[index], choice}); onClose(); }} />`}
        <button class="btn ghost" onClick=${onClose}>取消手动选画面</button>
    </div>`;
}

function ScriptShot({project, sources, guarded, runs, rows, row, index, update, find, busy, automatic, picking, pick, rememberOptions}) {
    const manual = picking === index;
    const [seed, setSeed] = useState(null);
    const manualFrom = (run, candidate) => {
        const {videoStartUs, videoEndUs} = run.sourceClock;
        const last = videoEndUs - Math.ceil(row.frames * 1e6 / fps);
        setSeed({runId:run.id, startUs:Math.max(videoStartUs, Math.min(candidate.startUs, last))});
        setPreview(false);
        pick(index);
    };
    const [preview, setPreview] = useState(false);
    const number = index + 1, hit = row.choice;
    const reading = !row.keyword.trim() && damageReading(row.text);
    return html`<li data-script-shot=${number}>
        <strong>第 ${number} 段 · ${(row.frames / fps).toFixed(2)} 秒</strong>
        <p>${row.text}</p>
        ${hit ? html`<div class="actions-row">
            ${hit.thumb && html`<img width="100" src=${hit.thumb} alt="匹配采样帧" />`}
            <button class="btn ghost" onClick=${() => setPreview(true)}>回看第 ${number} 段</button>
            ${automatic && !manual && html`<button class="btn ghost" disabled=${busy} onClick=${() => find(true)}>换一段画面</button>`}</div>
            <p class="hint">${hit.name} · ${seconds(hit.clip.startUs)}–${seconds(hit.clip.endUs)} 秒 · ${hit.sequential ? "顺序填空（非语义）" : hit.manual ? "手动选段" : `匹配「${selectedDamage(row, hit) ? "累计伤害 " + reading : hit.term}」 · ${hit.fact}`}</p>
            ${preview && html`<${SourcePreview} key=${hit.eventId} source=${{...hit, ...hit.clip}}
                onClose=${() => setPreview(false)} />`}`
        : html`<p class="note">待补画面。${automatic
            ? gapMessage(row, number)
            : "请从原片手动选择，不需要分析。"}</p>`}
        ${manual ? html`<${ManualPicker} runs=${runs} rows=${rows} index=${index} update=${update} busy=${busy} seed=${seed}
            onClose=${() => { setSeed(null); pick(null); }} />` : html`<button class="btn ghost" disabled=${busy}
            onClick=${() => { setPreview(false); pick(index); }}>手动选画面</button>`}
        ${automatic && !hit?.manual && html`<div hidden=${manual}><${ScriptVisual} key=${hit?.eventId} project=${project} sources=${sources}
            rows=${rows} row=${row} fps=${fps} guarded=${guarded} busy=${busy} update=${update} manual=${manual} manualFrom=${manualFrom} rememberOptions=${rememberOptions} /></div>`}
        ${automatic && !manual && html`<div class="actions-row script-query">
            ${!hit && reading && html`<button class="btn ghost" disabled=${busy}
                onClick=${() => find(false, true)}>按累计伤害 ${reading} 重找</button>`}
            <input class="input" aria-label=${`第 ${number} 段画面关键词`} placeholder="换个关键词，留空按原文匹配"
                disabled=${busy} value=${row.keyword} onInput=${e => update({...row, keyword: e.currentTarget.value, choice: null, gap: null})} />
            <button class="btn ghost" disabled=${busy} onClick=${() => find(false)}>重找第 ${number} 段</button>
        </div>`}
    </li>`;
}

async function readFile(file, signal) {
    if (!file || !file.size || file.size > 10 * 1048576) throw Error("请选择非空且不超过 10 MB 的稿件。");
    const dataBase64 = await readBase64(file);
    const data = await client.api("/api/creation/narration-draft-import", {},
        {signal, body: {filename: file.name, dataBase64}});
    if (!data.text?.trim()) throw Error("文件没有可用文字。");
    return data.text;
}

export async function freeVoices(signal) {
    try {
        const data = await client.api("/api/creation/voices", {}, {signal});
        const local = data.voices.filter(v => v.paid === false && v.available !== false
            && v.voiceId && !/^(cosyvoice|qwen-tts):/.test(v.voiceId));
        if (!local.length) return {problem: "未找到可用的免费本机音色。Windows 请安装兼容 SAPI 的中文语音包；Linux 请核对已预置的本机 Piper 试听环境，再重新读取。"};
        return {local, id: preferLocal(local, data.defaultVoiceId).voiceId};
    } catch (error) {
        signal.throwIfAborted();
        return {problem: ["narration.windows_required", "narration.piper_unavailable"].includes(error.code) ? error.message
            : "无法读取免费本机音色。请检查工作台服务及本机语音环境是否可用，再重新读取。"};
    }
}

function useScriptTask(slot, warning) {
    const active = useRef(null);
    const [busy, setBusy] = useState("");
    const [note, setNote] = useState("");
    useLayoutEffect(() => () => active.current?.abort(), []);
    const perform = async (message, task) => {
        if (active.current) return;
        const controller = new AbortController();
        active.current = controller;
        setBusy(message); setNote("");
        try { await task(controller.signal); }
        catch (error) { if (!controller.signal.aborted) setNote(error.message); }
        finally { if (active.current === controller) { active.current = null; setBusy(""); } }
    };
    const stop = () => {
        active.current?.abort();
        active.current = null;
        setBusy("");
        setNote("已停止等待，保留当前稿件。已提交的本机录音或看图核对可能仍在完成。");
    };
    // The slot is mutable. Capture the exact project/work draft at the click,
    // then recheck after asynchronous work, immediately before each side effect.
    const guarded = (message, task) => perform(message, signal => {
        const snapshot = {key: slot.key, raw: slot.raw, warning: slot.warning || warning};
        const check = progress => {
            signal.throwIfAborted();
            assertCurrentDraft(snapshot, progress);
        };
        check();
        return task(signal, check);
    });
    return {busy, note, setNote, perform, guarded, stop};
}

async function recheckSpeech(project, workId, text, source, result, signal) {
    const {asset, fromVersion, rows, tailSeconds} = result;
    const recorded = fromVersion
        ? await reuseRecording(project, workId, text, source, signal, fromVersion)
        : await readRecording(project, text.trim(), {
            id:asset.assetJobId, receipt:asset.receiptSha256, voice:asset.voice.voiceId,
        }, signal);
    if (tailSeconds) {
        const extra = endingRow(recorded.rows, tailSeconds, fps);
        if (!extra || !rows.at(-1)?.tail) throw Error("收尾镜头无法核对，草稿未覆盖。");
        recorded.rows.push(extra);
    }
    if (result.clockHash !== recorded.clockHash || recorded.asset.sampleCount !== asset.sampleCount || recorded.asset.sampleRate !== asset.sampleRate
        || rows.length !== recorded.rows.length || rows.some(({frames,startFrame,text},i) => {
            const checked = recorded.rows[i];
            return frames !== checked.frames || startFrame !== checked.startFrame || text !== checked.text;
        })) throw Error("录音或逐句时钟已变化，请重新核对。");
}

async function recheckFill(project, workId, text, source, result, selected, preview, signal) {
    const fresh = await client.runs(project, signal);
    await recheckSpeech(project, workId, text, source, result, signal);
    const {rows} = result;
    if (!Array.isArray(fresh.runs) || new Set(fresh.runs.map(run => run.id)).size !== fresh.runs.length
        || orderedFill(rows, fresh.runs, selected, fps).identity !== preview.identity) {
        throw Error("来源或可用区间已变化，请刷新后重新预览。");
    }
}

async function savedText(project, selected, {rows, asset}, signal) {
    const runs = selected.map(r => r.id).sort();
    const narration = asset.assetJobId, receipt = asset.receiptSha256;
    const data = await client.api("/api/script-text-clues", {project, runs:runs.join(","), narration, receipt}, {signal});
    const sha = s => typeof s === "string" && /^[0-9a-f]{64}$/.test(s);
    if (data?.schemaVersion !== "script-text-clues-v1" || data.project !== project || data.narration !== narration
        || data.receipt !== receipt || JSON.stringify(data.runIds) !== JSON.stringify(runs) || !sha(data.digest)
        || !Number.isInteger(data.reports) || data.reports < 0 || data.reports > runs.length
        || !Number.isInteger(data.ambiguous) || data.ambiguous < 0 || data.ambiguous > rows.length
        || !Array.isArray(data.matches) || data.matches.length !== rows.length
        || data.matches.some((hit,i) => hit !== null && (hit.index !== i || !runs.includes(hit.runId)
            || !data.reports || !sha(hit.reportSha256) || !sha(hit.frameSha256)
            || typeof hit.frameId !== "string" || !hit.frameId || !Number.isSafeInteger(hit.frameUs)
            || typeof hit.word !== "string" || !hit.word || !rows[i].text.includes(hit.word)
            || !selected.some(r => r.preparedPreview && r.status === "pending" && r.id === hit.runId && r.sourceSha256 === hit.sourceSha256
                && r.sourceClock.videoStartUs <= hit.frameUs && hit.frameUs < r.sourceClock.videoEndUs)))) {
        throw Error("识字报告与原片或定稿不一致，未采用。");
    }
    return data;
}

async function adjustSavedBlack(project, rows, selected, signal) {
    const eligible = new Set(rows.filter(movableRoughRow).map(row => row.choice.clip.runId));
    const reports = new Map();
    for (const {id, mediaId, sourceSha256, durationUs} of selected) {
        if (!eligible.has(id)) continue;
        const data = await client.shotBoundaries(project, id, signal);
        const view = {runId:id, media:{id:mediaId, sha256:sourceSha256, durationUs}};
        reports.set(id, checkedReport(data, project, view, false));
    }
    const receipt = [...reports].map(([id, report]) =>
        [id, report ? [report.timelineDigest, report.blackIntervals] : null]);
    const adjustment = {total:reports.size, available:[...reports.values()].filter(Boolean).length,
        change:avoidOneBlack(rows, selected, reports, fps)};
    return {receipt, adjustment};
}

async function checkedAssembly(context, options, signal) {
    const {project, workId, text, result, source, runs} = context;
    const {ids, target} = options;
    const {identity} = assemblySources(runs, ids);
    const fresh = await client.runs(project, signal);
    const bound = assemblySources(fresh.runs, ids);
    if (identity !== bound.identity) throw Error("整片来源或时钟已变化，请刷新后重新选择。");
    await recheckSpeech(project, workId, text, source, result, signal);
    const hashes = new Set(bound.selected.map(run => run.sourceSha256));
    const complete = ids.length === runs.length && !fresh.runs.some(run => !run.removed
        && (run.completedEligible || run.preparedPreview) && !hashes.has(run.sourceSha256));
    const clues = options.useText ? await savedText(project, bound.selected, result, signal) : null;
    const rows = assemblyRows(result.rows, bound.selected, target, fps, complete, clues);
    const black = options.avoidBlack ? await adjustSavedBlack(project, rows, bound.selected, signal) : null;
    const matched = bound.selected.filter(run => rows.some(row => row.choice.term && row.choice.clip.runId === run.id));
    const sources = await inspections(project, matched, signal);
    const witnesses = [];
    for (const row of rows) {
        const pick = row.choice;
        if (pick.screenText) {
            const {runId, frameId, frameSha256} = pick.screenText;
            const thumb = client.evidenceUrl(project, runId, frameId);
            if (await verifyFrame({thumb}, signal, true) !== frameSha256) {
                throw Error("画面文字对应的采样帧已变化，请重新预览。");
            }
        }
        if (!pick.term) continue;
        const hit = await recoverChoice(project, pick, row, bound.selected, sources, [], signal, true);
        if (!hit || pick.fact !== hit.fact || (pick.frameId && pick.frameId !== hit.frameId)) {
            throw Error("已有画面证据无法核对，未改用按时长取景。");
        }
        witnesses.push([hit.term, hit.eventId, hit.frameId, hit.frameUs, hit.fact, hit.imageHash]);
    }
    const hash = await payloadHash([identity, rows.map(row => row.choice.clip), witnesses, result.clockHash, clues, black?.receipt]);
    return {rows, hash, clues, adjustment:black?.adjustment};
}

export async function assemblyMusic(preview, signal, check) {
    const {song, sketch} = preview;
    const {tracks} = await client.api("/api/creation/music", {}, {signal});
    const existing = registeredSketch(tracks, sketch);
    const track = existing || await registerSketch(song, sketch, readBase64, check);
    check("试音配乐已登记，未保存版本。");
    if (!existing && typeof BroadcastChannel === "function") {
        const updates = new BroadcastChannel("studio-music-catalog");
        updates.postMessage("updated");
        updates.close();
    }
    return {sourceGainDb:-18, ducking:"off",
        bgm:{trackId:track.trackId, trackReceiptSha256:track.trackReceiptSha256, gainDb:-12}};
}

function assemblyActions(context, guarded, commit) {
    const preview = (options, show) => guarded("正在核对整片来源与配音…", async (signal, check) => {
        const checked = await checkedAssembly(context, options, signal);
        const song = options.score ? scoreForSpeech(context.result.asset) : null;
        const sketch = song && await prepareSketch(song, () => !signal.aborted);
        check();
        show({...options, ...checked, song, sketch});
    });
    const approve = proposal => guarded("正在登记整片粗剪与本机声音…", async (signal, check) => {
        const fresh = await checkedAssembly(context, proposal, signal);
        if (fresh.hash !== proposal.hash) throw Error("画面或配音与预览不一致，请重新预览。");
        check();
        const audioMix = proposal.song ? await assemblyMusic(proposal, signal, check) : null;
        const scriptOrigin = {
            schemaVersion:"script-first-origin-v1", selectionClaim:"whole-recording-v1",
            narrationAssetJobId:context.result.asset.assetJobId,
            narrationReceiptSha256:context.result.asset.receiptSha256,
            methods:fresh.rows.map(({choice}) => choice.term ? "matched" : choice.screenText ? "screenText" :
                choice.inferred ? "inferred" : choice.chapter ? "filename" : "duration"),
        };
        const witnesses = fresh.rows.map(row => row.choice.screenText).filter(Boolean);
        if (witnesses.length) {
            const {digest, runIds} = fresh.clues;
            scriptOrigin.screenText = {digest, runIds, witnesses};
        }
        const next = {...context.result, rows:fresh.rows, audioMix, scriptOrigin};
        try { await commit(next, signal, check); }
        catch (reason) { throw Error((audioMix ? "试音配乐已在本机曲库。" : "") + reason.message); }
    });
    return {preview, approve};
}

function slotActions({slot, guarded, project, workId, text, source, result, setResult, setNote}) {
    const fill = (selected, preview) => guarded("正在核对顺序填空与原录音…", async (signal, check) => {
        await recheckFill(project, workId, text, source, result, selected, preview, signal);
        check();
        const next = {...result, rows:preview.rows};
        const problem = storeDraft(slot, text, next);
        if (problem) throw Error(problem);
        setResult(next);
        setNote(`仅在草稿中按时长补入 ${preview.additions.length} 镜。未判断画面内容，请逐镜回看。`);
    });
    const tail = target => guarded("正在核对原录音和收尾时长…", async (signal, check) => {
        await recheckSpeech(project, workId, text, source, result, signal);
        check();
        const adding = target !== null;
        const extra = adding && endingRow(result.rows, target, fps);
        if (adding ? !extra : !result.tailSeconds) throw Error("当前无需更改收尾。");
        const rows = adding ? [...result.rows, extra] : result.rows.slice(0, -1);
        const next = {...result, rows, tailSeconds:target};
        const problem = storeDraft(slot, text, next);
        if (problem) throw Error(problem);
        setResult(next);
        setNote(adding ? "已在草稿末尾增加一镜，请补上画面。" : "仅移除了草稿的无旁白收尾。");
    });
    return {fill, tail};
}

function useScriptSearch(project, workId, runs, game, source, onOpen) {
    const [slot] = useState(() => openDraft(project, workId));
    const [text, changeText] = useState(slot.draft?.text || "");
    const [pending, setPending] = useState(slot.draft?.locked);
    const [warning, setWarning] = useState(slot.warning);
    const {busy, note, setNote, perform, guarded, stop} = useScriptTask(slot, warning);
    const [result, setResult] = useState(null);
    const [voices, setVoices] = useState([]);
    const [voiceProblem, setVoiceProblem] = useState("");
    const [voice, setVoice] = useState("");
    const remember = (value, selected = null) => {
        setPending(null);
        setWarning(storeDraft(slot, value, selected));
        changeText(value);
        setResult(selected);
    };
    const loadVoices = () => perform("正在读取本机音色…", async signal => {
        const {local, id, problem} = await freeVoices(signal);
        signal.throwIfAborted();
        setVoiceProblem(problem || "");
        setVoices(local || []);
        setVoice(id || "");
    });
    const loadFile = file => perform("正在导入稿件…", async signal => {
        const value = await readFile(file, signal);
        signal.throwIfAborted();
        remember(value);
    });
    const restore = () => guarded("正在核对原录音和已选画面…", async (signal, check) => {
        const recovered = await recoverScript(project, workId, text, pending, runs, source, signal);
        check();
        setResult(recovered);
        setNote(recovered.missing ? `有 ${recovered.missing} 段原画面无法核对，已保留为待补，未替换。`
            : "已恢复本机草稿，未重新合成。请回看核对。");
    });
    const lock = () => guarded("正在合成本机旁白并核对画面…", async (signal, check) => {
        if (!runs.length) throw Error(noSources);
        if (!voices.some(v => v.voiceId === voice)) throw Error("请选择可用的本机音色。");
        if ([...text.trim()].length > 10000) throw Error("定稿超过一万字，请拆分后再试。");
        const sources = await inspections(project, runs, signal);
        check();
        const recorded = await measure(project, text.trim(), voice, signal, check);
        const rows = await findForEditor(project, sources, recorded.rows, signal);
        check("本机录音已生成，未更新画面。");
        remember(text, {...recorded, sources, rows});
    });
    const reuse = () => guarded("正在核对当前版本旁白和画面…", async (signal, check) => {
        if (!runs.length) throw Error(noSources);
        if (pending) throw Error("请先恢复原草稿，核对已选画面。");
        const recorded = await reuseRecording(project, workId, text, source, signal);
        const sources = await inspections(project, runs, signal);
        const rows = await findForEditor(project, sources, recorded.rows, signal);
        check();
        remember(text, {...recorded, sources, rows});
    });
    const update = (index, row) => remember(text, {...result, rows: result.rows.with(index, row)});
    // Keep search results only in this locked session. The draft holds confirmed clips only.
    const rememberOptions = (index, options) => setResult(current => ({
        ...current, rows: current.rows.with(index, {...current.rows[index], options})
    }));
    const findGaps = (semantic = false) => guarded(semantic ? "正在本机按意思查找空段…" : "正在按整句查找缺画面的段落…", async (signal, check) => {
        for (const [index, row] of result.rows.entries()) {
            if (!(semantic ? needsSemantic(row) : needsSearch(row))) continue;
            const options = await sentenceOptions(project, result.sources, row, signal, semantic ? "semantic" : "hybrid");
            check();
            rememberOptions(index, options);
        }
    });
    const {fill, tail} = slotActions({slot, guarded, project, workId, text, source, result, setResult, setNote});
    const find = (index, alternate, byDamage) => guarded("正在核对本段采样帧…", async (signal, check) => {
        const row = result.rows[index];
        const occupied = result.rows.map((r, i) => i === index && !alternate ? null : r.choice);
        const trace = matchTrace(result.sources, row);
        const reading = byDamage ? damageReading(row.text) : alternate && selectedDamage(row, row.choice);
        if (reading) Object.assign(trace, {term:"伤害", numberRejected:0});
        const choice = await matchRow(project, result.sources, row, occupied, signal, trace, reading);
        check();
        if (!choice && alternate) setNote("没有找到其他不重叠的候选，已保留原画面。");
        else {
            const outcome = matchOutcome(trace, choice);
            update(index, {...row, choice, gap: choice ? null :
                reading && outcome === "noPhrase" ? "numberMismatch" : outcome});
        }
    });
    const commit = async (next, signal, check) => {
        const done = await createVersion(project, workId, game, next, signal, check);
        check("带旁白首版已生成，未自动打开。");
        const problem = storeDraft(slot, "");
        if (problem) throw Error("带旁白首版已生成，未自动打开。" + problem);
        onOpen(done);
    };
    const assembly = assemblyActions({project, workId, text, source, result, runs}, guarded, commit);
    const save = () => guarded("正在登记镜头并附加本机录音…", async (signal, check) => {
        if (result.fromVersion || result.tailSeconds) await recheckSpeech(project, workId, text, source, result, signal);
        await commit(result, signal, check);
    });
    return {busy, stop, note, text, guarded, assembly, setText: value => remember(value), result, voices, voice, setVoice,
        voiceProblem, loadVoices, loadFile, lock, reuse, update, fill, tail, find, findGaps, rememberOptions, save, warning, pending, restore,
        unlock: () => { remember(text); setNote(""); }};
}

export function ScriptFirst({project, workId, runs, game, blocked, onOpen, savedEditor}) {
    const source = workId ? savedRecordingSource(savedEditor) : null;
    const sources = groupRecordings(runs).map(group => {
        const usable = group.runs.filter(r => (r.completedEligible || r.preparedPreview)
            && SourceClock.clockCandidates(r).length && !r.removed);
        const run = usable.find(r => r.completedEligible) || usable[0];
        if (!run) return null;
        return {...run, videoUrl: "/api/media?" + new URLSearchParams({project, run: run.id})};
    }).filter(Boolean);
    return html`<${ScriptDialog} project=${project} workId=${workId} runs=${sources} game=${game || project.split("/").at(-1)}
        source=${source} blocked=${blocked} onOpen=${onOpen} key=${JSON.stringify([project, workId, source?.parent, source?.parentReceipt, source?.asset.receiptSha256, source ? game : null,
            sources.map(r => [r.id, r.sourceSha256, r.completedEligible, r.durationUs])])} />`;
}

function needsSearch(row) {
    return !row.choice && !row.tail && !row.options && !row.keyword.trim() && !!row.text.trim();
}

function needsSemantic(row) {
    return !row.choice && !row.tail && !row.keyword.trim() && row.options?.search.mode === "hybrid"
        && !row.options.hits.length && !row.options.more.length;
}

function gapLabel(row, index) {
    const count = row.options && row.options.hits.length + row.options.more.length;
    const status = row.tail ? "收尾" : row.keyword.trim() ? "手填关键词" :
        !row.options ? "待查" : count ? `${row.options.search.mode === "semantic" ? "相近 " : ""}${count} 条候选` : "没有候选";
    return `第 ${index + 1} 段 · ${status} · ${Array.from(row.text.trim()).slice(0, 24).join("")}`;
}

function ScriptDialog({project, workId, runs, game, blocked, onOpen, source}) {
    const [open, setOpen] = useState(false);
    const state = useScriptSearch(project, workId, runs, game, source, job => { setOpen(false); onOpen(job); });
    const {busy, voices, voice, result, text} = state;
    const analysed = runs.filter(run => run.completedEligible).length;
    const [picking, pick] = useState(null);
    const gaps = result?.rows.filter(row => !row.choice).length;
    const pendingSearch = result?.rows.filter(needsSearch).length;
    const retryCount = result?.rows.filter(needsSemantic).length;
    const searched = result?.rows.filter(r => !r.choice && r.options);
    const [expanded, setExpanded] = useState(false);
    const compact = result?.rows.length > 4 && !expanded;
    const [focus, setFocus] = useState(-1);
    const missing = result?.rows[focus] && !result.rows[focus].choice ? focus :
        result?.rows.findIndex(row => !row.choice);
    const audio = result && client.sameOrigin(result.asset.audioUrl,
        `/api/creation/jobs/${result.asset.assetJobId}/narration-files/narration.wav`);
    return html`<button id="script-first" class="btn ghost" onClick=${() => {
        setOpen(true); if (!voices.length && !source && !state.pending?.fromVersion) state.loadVoices();
    }}>按稿找画面</button>
    ${open && html`<${ProjectDialog} title="按稿找画面" closeDisabled=${!!busy} onClose=${() => { pick(null); setOpen(false); }}>
        <p class="hint">这里按每句旁白找画面。想一次剪完整篇，请关闭这里，点「自动剪整片」。</p>
        <p class=${state.warning ? "note" : "hint"}>${state.warning || "正文和已选画面位置暂存于本浏览器，清空正文或生成成功后清除。"}</p>
        ${!result && state.pending && html`<button class="btn ghost" disabled=${!!busy || !runs.length}
            onClick=${state.restore}>恢复并核对已选画面</button>`}
        ${!runs.length && html`<p class="note">${noSources}</p>`}
        ${!!runs.length && !analysed && html`<p class="note">暂无可用的画面分析结果。旁白计时后仍可逐句手动选画面，或用整片自动粗剪按时长补画面。要按画面描述自动查找，请到「素材」选择「分析素材」，先核对发送范围与费用；这里不会自动提交分析。</p>`}
        ${!result && html`<label class="field">导入定稿 · TXT / MD / PDF / DOCX
            <input type="file" accept=".txt,.md,.pdf,.docx" disabled=${!!busy} onChange=${e => {
                const file = e.currentTarget.files[0]; e.currentTarget.value = ""; if (file) state.loadFile(file);
            }} /></label>`}
        <label class="field">定稿正文<textarea class="input" rows=${result ? 2 : 5} aria-label="定稿正文"
            readOnly=${!!result || !!busy} value=${text} onInput=${e => state.setText(e.currentTarget.value)} /></label>
        ${!result && source && !state.pending && html`<p class="hint">正文须与当前版本的本机旁白一致。复用时不重新合成，不改变原版本。</p>
            ${text === "" && html`<button class="btn ghost" disabled=${!!busy || blocked}
                onClick=${() => state.setText(source.asset.text)}>带入当前版本旁白正文</button>`}
            <button class="btn" disabled=${!!busy || blocked || !runs.length || !text.trim() || text !== source.asset.text}
                onClick=${state.reuse}>复用当前版本旁白找画面</button>
            ${!!text.trim() && text !== source.asset.text && html`<p class="note">正文与原录音不一致，无法复用。</p>`}`}
        ${!result && html`<label class="field">免费本机音色<select class="input" value=${voice} disabled=${!!busy || !voices.length}
            onChange=${e => state.setVoice(e.currentTarget.value)}>
            ${voices.map(v => html`<option value=${v.voiceId}>${v.description}</option>`)}
        </select></label>
        ${voice?.startsWith("piper:") && html`<p class="note">Piper 本机离线合成。音色授权未知，仅限内部试听，不代表获得商用或分发授权。</p>`}
        ${!voices.length && !busy && state.voiceProblem && html`<p class="note" role="alert">${state.voiceProblem} 暂时无法新合成旁白，不会自动改用付费音色。</p>`}
        ${!voices.length && !busy && html`<button class="btn ghost" onClick=${state.loadVoices}>重新读取本机音色</button>`}
        <button class="btn" disabled=${!!busy || !voice || !text.trim() || !runs.length} onClick=${state.lock}>锁定稿件并找画面</button>`}
        ${result && result.sources.length < analysed && html`<p class="note">有 ${analysed - result.sources.length} 段录像无法核对时间或分析结果，已跳过。</p>`}
        ${result && html`<p>已锁定 · 旁白 ${(result.asset.sampleCount / result.asset.sampleRate).toFixed(2)} 秒 · ${result.rows.length} 镜 · 待补 ${gaps} 镜</p>
            <div class="actions-row"><audio controls src=${audio} aria-label="试听定稿旁白"></audio>
            <button class="btn ghost" disabled=${!!busy || picking !== null} onClick=${() => { setFocus(-1); state.unlock(); }}>解锁并修改稿件</button></div>
            <${ScriptAssembly} runs=${runs} result=${result} disabled=${!!busy || blocked || picking !== null}
                onPreview=${state.assembly.preview} onApprove=${state.assembly.approve} />
            <${ScriptTail} result=${result} fps=${fps} disabled=${!!busy || blocked || picking !== null} onSet=${state.tail} />
            ${gaps > 0 && html`<${ScriptFill} runs=${runs} rows=${result.rows} fps=${fps}
                disabled=${!!busy || blocked || picking !== null} onApply=${state.fill} />`}
            <p class="next-step">${gaps ? `还有 ${gaps} 段缺画面。只需补上缺的部分。` : "画面已配齐，可以直接生成带旁白首版。"}</p>
            ${!!result.sources.length && gaps > 0 && html`<div class="actions-row">
                ${pendingSearch > 0 && (pendingSearch > 1 || searched.length > 0) && html`<button class="btn ghost"
                    disabled=${!!busy || blocked || picking !== null} onClick=${() => state.findGaps()}>按整句查找剩余 ${pendingSearch} 段</button>`}
                ${retryCount > 0 && html`<button class="btn ghost" disabled=${!!busy || blocked || picking !== null}
                    onClick=${() => state.findGaps(true)}>按意思再查 ${retryCount} 个空段</button>`}
                ${searched.length > 0 && html`<span role="status">已查 ${searched.length} 段，${searched.filter(r => r.options.hits.length || r.options.more.length).length} 段有候选。</span>`}
                ${(pendingSearch > 1 || searched.length > 0) && html`<span class="hint">只查本机已有描述，跳过已选画面和手填关键词的段落。候选需逐段确认，刷新后需重新查找。</span>`}
            </div>`}
            ${compact && gaps > 1 && html`<label class="field">跳到待补段落
                <select class="input" value=${missing} disabled=${!!busy || picking !== null}
                    onChange=${e => setFocus(Number(e.currentTarget.value))}>
                    ${result.rows.map((r,i) => !r.choice && html`<option key=${i} value=${i}>${gapLabel(r,i)}</option>`)}
                </select></label>`}
            ${result.rows.length > 4 && html`<button type="button" class="btn ghost" disabled=${!!busy || picking !== null}
                aria-expanded=${expanded} onClick=${()=>setExpanded(!expanded)}>${expanded ? "收起镜头列表" : `查看全部 ${result.rows.length} 个镜头`}</button>`}
            <ol class="script-shots">${result.rows.map((row, index) => compact && index !== (picking ?? missing) ? null : html`<${ScriptShot} key=${index} project=${project} guarded=${state.guarded} sources=${result.sources} rows=${result.rows} runs=${runs} automatic=${!!result.sources.length && !row.tail} row=${row} index=${index}
                picking=${picking} pick=${pick} busy=${!!busy || (picking !== null && picking !== index)} update=${next => state.update(index, next)} rememberOptions=${options => state.rememberOptions(index, options)} find=${(alternate, byDamage) => state.find(index, alternate, byDamage)} />`)}</ol>
            ${result.fromVersion && html`<p class="hint">复用已核对的原录音，从第 0 秒开始、增益 0 dB。不复制原版本的起点、混音或画面。</p>`}
            <p class="hint">选用后新建独立方案并保存带旁白的版本，旁白期间压低原声。不会自动导出。</p>
            ${blocked && html`<p class="note">请先完成当前操作，保存或撤销已有修改。</p>`}
            <button class="btn" disabled=${!!busy || !!gaps || blocked || picking !== null} onClick=${state.save}>生成带旁白首版</button>`}
        <div class="script-status">
            <span role="status">${busy || state.note}</span>
            ${busy && !busy.includes("正在登记") && html`<button class="btn ghost" onClick=${state.stop}>停止等待</button>`}
        </div>
    <//>`}`;
}
