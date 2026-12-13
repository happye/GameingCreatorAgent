// One measured local narration drives a source-bound first cut. No plan exists until confirmation.
import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {payloadHash} from "./clip_drafts.js";
import {readBase64} from "./audio.js";
import {candidates, verifyFrame} from "./crosscut.js";
import {ProjectDialog} from "./media-preparation.js";
import {SourcePreview} from "./proposal.js";
import {recordingRuns} from "./recordings.js";

const html = htm.bind(h);
const fps = 30;
const seconds = value => (value / 1e6).toFixed(3);
const noSources = "请先在素材页完成至少一段录像分析。";

function measuredRows(timing, asset, project) {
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

async function measure(project, text, voiceId, signal) {
    const payload = {projectId: project, text, voiceId};
    const scope = "script-first:" + await payloadHash(payload);
    signal.throwIfAborted();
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
    return {asset, rows: measuredRows(timing, asset, project)};
}

async function inspections(project, runs, signal) {
    const sources = [];
    for (const run of runs) {
        if (!run.sourceClock) continue;
        try {
            const view = await client.inspect(project, run.id, signal);
            if (client.matchesInspection(view, project, run)) sources.push({run, view});
        } catch { signal.throwIfAborted(); }
    }
    if (!sources.length) throw Error("没有可核对时间和画面的录像，请刷新素材并检查原片。");
    return sources;
}

// Exact keywords override the automatic common-phrase search, never the locked narration.
function matchingTerms(text, keyword, sources) {
    if (keyword.trim()) return [keyword.trim()];
    const words = text.toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
    const terms = new Set();
    for (const word of words) {
        for (let n = Math.min(8, word.length); n >= 2; n--) {
            for (let i = 0; i + n <= word.length; i++) terms.add(word.slice(i, i + n));
        }
    }
    const corpus = sources.map(({view}) => view.timeline.flatMap(row =>
        [...(row.displayFacts || row.observableFacts || []), ...(row.mechanicTags || [])]).join("\n")).join("\n").toLowerCase();
    return [...terms].filter(term => corpus.includes(term)).sort((a, b) => b.length - a.length);
}

async function matchRow(project, sources, row, occupied, signal) {
    const duration = Math.ceil(row.frames * 1e6 / fps);
    for (const term of matchingTerms(row.text, row.keyword, sources)) {
        for (const {view, run} of sources) {
            for (const hit of candidates(project, run, view, term, duration, null, "")) {
                if (occupied.some(other => other && other.clip.sourceSha256 === hit.clip.sourceSha256
                    && other.clip.startUs < hit.clip.endUs && other.clip.endUs > hit.clip.startUs)) continue;
                try { await verifyFrame(hit, signal); }
                catch { signal.throwIfAborted(); continue; }
                return {...hit, url: view.media.videoUrl, clock: run.sourceClock};
            }
        }
    }
    return null;
}

async function findAll(project, sources, rows, signal) {
    const found = [];
    for (const row of rows) {
        const choice = await matchRow(project, sources, row, found.map(r => r.choice), signal);
        found.push({...row, choice});
    }
    return found;
}

async function createVersion(project, workId, game, rows, asset, signal) {
    const clips = rows.map(row => row.choice.clip);
    const payload = {projectId: project, ...(workId ? {workId} : {}), game, clips};
    const scope = "script-first:" + await payloadHash([asset.assetJobId, payload]);
    signal.throwIfAborted();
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
            clip.outputFrames !== rows[i].frames || clip.outputStartFrame !== rows[i].startFrame
            || Object.keys(clips[i]).some(key => clips[i][key] !== clip[key]))) {
        throw Error("方案的镜头或时间与已确认内容不一致，未附加录音。");
    }
    signal.throwIfAborted();
    const narration = {assetJobId: asset.assetJobId, receiptSha256: asset.receiptSha256,
        startFrame: 0, gainDb: 0, ducking: "narration-v1"};
    const revision = {revisionGuard: "new",
        parentJobId: job.jobId, planId: "manual", expectedParentReceiptSha256: editor.expectedParentReceiptSha256,
        clips: editor.clips.map(({clipId, startUs, endUs}) => ({clipId, startUs, endUs,
            speed: {numerator: 1, denominator: 1}, transitionIn: {type: "cut", frames: 0}})), narration,
    };
    const revisionScope = "script-first:" + await payloadHash(revision);
    signal.throwIfAborted();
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
        || child.clips.length !== rows.length || child.clips.some((clip, i) =>
            clip.outputFrames !== rows[i].frames || clip.outputStartFrame !== rows[i].startFrame
            || Object.keys(clips[i]).some(key => clips[i][key] !== clip[key]))) {
        throw Error("首版与定稿录音或选段不一致，未自动打开。");
    }
    return {...done, planId: "manual"};
}

function ScriptShot({row, index, update, find, busy}) {
    const [preview, setPreview] = useState(false);
    const number = index + 1, hit = row.choice;
    return html`<li data-script-shot=${number}>
        <strong>第 ${number} 段 · ${(row.frames / fps).toFixed(2)} 秒</strong>
        <p>${row.text}</p>
        ${hit ? html`<div class="actions-row">
            <img width="100" src=${hit.thumb} alt="匹配采样帧" />
            <button class="btn ghost" onClick=${() => setPreview(true)}>回看第 ${number} 段</button>
            <button class="btn ghost" disabled=${busy} onClick=${() => find(true)}>换一段画面</button></div>
            <p class="hint">${hit.name} · ${seconds(hit.clip.startUs)}–${seconds(hit.clip.endUs)} 秒 · 匹配「${hit.term}」 · ${hit.fact}</p>
            ${preview && html`<${SourcePreview} key=${hit.eventId} source=${{...hit, ...hit.clip}}
                onClose=${() => setPreview(false)} />`}`
        : html`<p class="note">待补画面。改用画面里的动作或物品搜索，不会改动正文。</p>`}
        <div class="actions-row script-query">
            <input class="input" aria-label=${`第 ${number} 段画面关键词`} placeholder="换个关键词，留空按原文匹配"
                disabled=${busy} value=${row.keyword} onInput=${e => update({...row, keyword: e.currentTarget.value, choice: null})} />
            <button class="btn ghost" disabled=${busy} onClick=${() => find(false)}>重找第 ${number} 段</button>
        </div>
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

function useScriptSearch(project, workId, runs, game, onOpen) {
    const active = useRef(null);
    const [busy, setBusy] = useState("");
    const [note, setNote] = useState("");
    const [text, setText] = useState("");
    const [result, setResult] = useState(null);
    const [voices, setVoices] = useState([]);
    const [voice, setVoice] = useState("");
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
        setNote("已停止等待，保留当前稿件。已提交的本机录音可能仍在完成。");
    };
    const loadVoices = () => perform("正在读取本机音色…", async signal => {
        const data = await client.api("/api/creation/voices", {}, {signal});
        signal.throwIfAborted();
        const local = data.voices.filter(v => v.paid === false && v.voiceId && !v.voiceId.startsWith("cosyvoice:"));
        if (!local.length) throw Error("未找到本机音色，请安装本机语音后重试。");
        setVoices(local);
        setVoice((local.find(v => v.voiceId === data.defaultVoiceId) || local[0]).voiceId);
    });
    const loadFile = file => perform("正在导入稿件…", async signal => {
        const value = await readFile(file, signal);
        signal.throwIfAborted();
        setText(value);
    });
    const lock = () => perform("正在合成本机旁白并核对画面…", async signal => {
        if (!runs.length) throw Error(noSources);
        if (!voices.some(v => v.voiceId === voice)) throw Error("请选择可用的本机音色。");
        if ([...text.trim()].length > 10000) throw Error("定稿超过一万字，请拆分后再试。");
        const sources = await inspections(project, runs, signal);
        signal.throwIfAborted();
        const recorded = await measure(project, text.trim(), voice, signal);
        const rows = await findAll(project, sources, recorded.rows, signal);
        signal.throwIfAborted();
        setResult({...recorded, sources, rows});
    });
    const update = (index, row) => setResult(s => ({...s, rows: s.rows.with(index, row)}));
    const find = (index, alternate) => perform("正在核对本段采样帧…", async signal => {
        const row = result.rows[index];
        const occupied = result.rows.map((r, i) => i === index && !alternate ? null : r.choice);
        const choice = await matchRow(project, result.sources, row, occupied, signal);
        signal.throwIfAborted();
        if (!choice && alternate) setNote("没有找到其他不重叠的候选，已保留原画面。");
        else update(index, {...row, choice});
    });
    const save = () => perform("正在登记镜头并附加本机录音…", async signal => {
        const done = await createVersion(project, workId, game, result.rows, result.asset, signal);
        signal.throwIfAborted();
        onOpen(done);
    });
    return {busy, stop, note, text, setText, result, voices, voice, setVoice, loadVoices, loadFile, lock, update, find, save,
        unlock: () => { setResult(null); setNote(""); }};
}

export function ScriptFirst({project, workId, runs, game, blocked, onOpen}) {
    const sources = recordingRuns(runs, []);
    return html`<${ScriptDialog} project=${project} workId=${workId} runs=${sources} game=${game || project.split("/").at(-1)}
        blocked=${blocked} onOpen=${onOpen} key=${JSON.stringify(sources.map(r => [r.id, r.sourceSha256]))} />`;
}

function ScriptDialog({project, workId, runs, game, blocked, onOpen}) {
    const [open, setOpen] = useState(false);
    const state = useScriptSearch(project, workId, runs, game, job => { setOpen(false); onOpen(job); });
    const {busy, voices, voice, result, text} = state;
    const gaps = result?.rows.filter(row => !row.choice).length;
    const audio = result && client.sameOrigin(result.asset.audioUrl,
        `/api/creation/jobs/${result.asset.assetJobId}/narration-files/narration.wav`);
    return html`<button id="script-first" class="btn ghost" onClick=${() => {
        setOpen(true); if (!voices.length) state.loadVoices();
    }}>按稿找画面</button>
    ${open && html`<${ProjectDialog} title="按稿找画面" closeDisabled=${!!busy} onClose=${() => setOpen(false)}>
        <p class="hint">按本机旁白的逐句时长分镜，每句一镜。只查当前项目的 ${runs.length} 段完整分析录像，按文字匹配。请回看原片核对含义。</p>
        ${!runs.length && html`<p class="note">${noSources}</p>`}
        ${!result && html`<label class="field">导入定稿 · TXT / MD / PDF / DOCX
            <input type="file" accept=".txt,.md,.pdf,.docx" disabled=${!!busy} onChange=${e => {
                const file = e.currentTarget.files[0]; e.currentTarget.value = ""; if (file) state.loadFile(file);
            }} /></label>`}
        <label class="field">定稿正文<textarea class="input" rows=${result ? 2 : 5} aria-label="定稿正文"
            readOnly=${!!result || !!busy} value=${text} onInput=${e => state.setText(e.currentTarget.value)} /></label>
        ${!result && html`<label class="field">免费本机音色<select class="input" value=${voice} disabled=${!!busy}
            onChange=${e => state.setVoice(e.currentTarget.value)}>
            ${voices.map(v => html`<option value=${v.voiceId}>${v.description}</option>`)}
        </select></label>
        ${!voices.length && !busy && html`<button class="btn ghost" onClick=${state.loadVoices}>重新读取本机音色</button>`}
        <button class="btn" disabled=${!!busy || !voice || !text.trim() || !runs.length} onClick=${state.lock}>锁定稿件并找画面</button>`}
        ${result && result.sources.length < runs.length && html`<p class="note">有 ${runs.length - result.sources.length} 段录像无法核对时间或分析结果，已跳过。</p>`}
        ${result && html`<p>已锁定 · 旁白 ${(result.asset.sampleCount / result.asset.sampleRate).toFixed(2)} 秒 · ${result.rows.length} 镜 · 待补 ${gaps} 镜</p>
            <div class="actions-row"><audio controls src=${audio} aria-label="试听定稿旁白"></audio>
            <button class="btn ghost" disabled=${!!busy} onClick=${state.unlock}>解锁并修改稿件</button></div>
            <ol class="script-shots">${result.rows.map((row, index) => html`<${ScriptShot} row=${row} index=${index} busy=${!!busy}
                update=${next => state.update(index, next)} find=${alternate => state.find(index, alternate)} />`)}</ol>
            <p class="hint">选用后新建独立方案并保存带旁白的版本，旁白期间压低原声。不会自动导出。</p>
            ${blocked && html`<p class="note">请先完成当前操作，保存或撤销已有修改。</p>`}
            <button class="btn" disabled=${!!busy || !!gaps || blocked} onClick=${state.save}>生成带旁白首版</button>`}
        <div class="script-status">
            <span role="status">${busy || state.note}</span>
            ${busy && !busy.includes("正在登记") && html`<button class="btn ghost" onClick=${state.stop}>停止等待</button>`}
        </div>
    <//>`}`;
}
