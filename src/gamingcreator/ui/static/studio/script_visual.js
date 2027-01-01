// V3.1 C is an explicit comparison, never the default cut or a substitute for review.
import {h} from "../vendor/preact.module.js";
import {useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api, evidenceUrl} from "./api.js";
import {sentenceHits} from "./basket.js";
import {verifyFrame} from "./crosscut.js";
import {SourcePreview} from "./proposal.js";
import {payloadHash} from "./clip_drafts.js";
import {checkedClip} from "./script_drafts.js";

const html = htm.bind(h);
const seconds = us => (us / 1e6).toFixed(3);
const labels = {support:"画面支持", contradict:"画面冲突", insufficient:"证据不足"};

const denseSampling = "registered-dense-v1";

function checkedReview(answer, search, candidate, view, sampling) {
    if (answer?.schemaVersion !== "script-visual-review-v1" || answer.sampling !== sampling
        || answer.searchSha256 !== search.searchSha256 || answer.searchId !== search.searchId
        || answer.query !== search.query || !Object.hasOwn(labels, answer.verdict)
        || ["candidateId", "eventId", "runId", "sourceSha256", "startUs", "endUs"].some(k => candidate[k] !== answer[k])) {
        throw Error("看图结果与这句口播或原片不符，请重新找片。");
    }
    const frames = new Map(view.evidence.filter(f => f.kind === "image").map(f => [f.id, f.startUs]));
    const cited = answer.frames.filter(f => answer.frameIds.includes(f.id));
    if (cited.length !== answer.frameIds.length || cited.some(f => !frames.has(f.id) || f.sourceUs !== frames.get(f.id))
        || (answer.verdict !== "insufficient" && !cited.some(f => f.sourceUs >= candidate.startUs && f.sourceUs < candidate.endUs))) {
        throw Error("模型引用的画面无法对上原片，请回看核对。");
    }
    return {...answer, cited};
}

async function downloadReview(answer) {
    const {model, verdict, sourceSha256, startUs, endUs, promptSha256, searchSha256, callId} = answer;
    const frames = answer.frames.map(({id, sourceUs, position, sha256}) =>
        ({sourceUs, position, sha256, cited:answer.frameIds.includes(id)}));
    const record = {schemaVersion:"script-visual-audit-v1", model, verdict, sourceSha256, startUs, endUs,
        sampling:answer.sampling ?? "standard", queryJsonSha256:await payloadHash(answer.query), promptSha256, searchSha256, callId, frames};
    const url = URL.createObjectURL(new Blob([JSON.stringify(record, null, 2) + "\n"], {type:"application/json;charset=utf-8"}));
    const link = document.createElement("a");
    link.href = url;
    link.download = `script-visual-${callId.slice(0, 12)}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function proposedClip(answer, run, row, rows, fps) {
    if (answer?.verdict !== "support") return null;
    const duration = Math.ceil(row.frames * 1e6 / fps);
    const first = answer.cited[0].sourceUs, last = answer.cited.at(-1).sourceUs;
    const startUs = Math.max(run.sourceClock.videoStartUs, Math.min(run.sourceClock.videoEndUs - duration,
        Math.floor((first + last - duration) / 2)));
    if (first < startUs || last >= startUs + duration) return null;
    const clip = {runId:run.id, sourceSha256:run.sourceSha256, startUs, endUs:startUs + duration};
    return checkedClip({clip}, row, [run], rows.flatMap(r => r !== row && r.choice ? [r.choice.clip] : []), fps)?.clip;
}

function VisualCandidate({hit, search, view, row, rows, fps, guarded, busy, update, manual}) {
    const {run, candidate} = hit;
    const {project, searchId, searchSha256} = search;
    const inside = view.evidence.filter(f => f.kind === "image" && candidate.startUs <= f.startUs && f.startUs < candidate.endUs);
    const more = new Set(inside.map(f => f.startUs)).size > 7 && inside.some(f => hit.event.evidenceIds.includes(f.id));
    const [dense, setDense] = useState(false);
    const [answers, setAnswers] = useState({});
    const sampling = dense ? denseSampling : undefined;
    const answer = answers[sampling ?? "standard"];
    const [preview, setPreview] = useState(false);
    const clip = proposedClip(answer, run, row, rows, fps);
    const review = (cloud = false) => guarded(cloud ? "Qwen4-Max 正在核对这句口播…" : "本机模型正在按时间顺序看图…", async (signal, check) => {
        if (cloud && !window.confirm("将这句口播、时间点和候选区间前后的采样图（最多 14 张）发送给阿里云百炼北京区 Qwen4-Max。按每百万输入 10 元、输出 30 元计费。确认发送？")) return;
        const result = await api("/api/script-visual-review", {}, {signal,
            body:{project, searchId, searchSha256, candidateId:candidate.candidateId, sampling, ...(cloud ? {model:"qwen4-max", consent:true} : {})}});
        check();
        setAnswers({...answers, [sampling ?? "standard"]:checkedReview(result, search, candidate, view, sampling)});
        setPreview(false);
    });
    const adopt = () => guarded("正在核对引用帧和取景区间…", async (signal, check) => {
        for (const frame of answer.cited) {
            if (await verifyFrame({thumb:evidenceUrl(project, run.id, frame.id)}, signal, true) !== frame.sha256)
                throw Error("引用帧已变化，未选用。请重新找片。");
        }
        check();
        // Save a confirmed manual selection only. Never persist a model guess as an observed fact.
        update({...row, choice:{clip, name:run.sourceName, clock:run.sourceClock, url:run.videoUrl,
            manual:true, eventId:JSON.stringify(clip)}});
    });
    const source = {name:run.sourceName, clock:run.sourceClock, url:run.videoUrl, ...(clip || candidate)};
    return html`<div class="field" data-visual-rank=${candidate.rank}>
        <strong>第 ${candidate.rank} 名 · ${run.sourceName} · ${seconds(candidate.startUs)}–${seconds(candidate.endUs)} 秒</strong>
        <p class="hint">${candidate.displayFacts?.[0] || candidate.observableFacts?.[0]}</p>
        ${more && html`<label class="check"><input type="checkbox" aria-label="更多已登记帧" checked=${dense}
            disabled=${busy} onChange=${e => { setDense(e.currentTarget.checked); setPreview(false); }} />
            更多已登记帧（区间内最多 12 张）。不重新抽帧或分析原片，点击核对后才会调用所选模型。</label>`}
        <div class="actions-row">
            <button class="btn ghost" onClick=${() => setPreview(true)}>${clip ? "预览实际选段" : "回看候选原片"}</button>
            ${!answer && html`<button class="btn ghost" disabled=${busy} onClick=${() => review(true)}>Qwen4-Max 云端核对</button>
            <button class="btn ghost" disabled=${busy} onClick=${() => review(false)}>本机看图核对</button>`}
        </div>
        ${answer && html`<p role="status">模型判断：${labels[answer.verdict]} · ${answer.reason}（${answer.model}）${answer.costCny && " · 标价估算 ¥" + answer.costCny}</p>
            <button type="button" class="btn ghost" onClick=${() => downloadReview(answer)}>下载核对记录（JSON）</button>
            <span class="hint">输入 ${answer.frames.length} 帧，引用 ${answer.cited.length} 帧。记录含时间与摘要，不含图片或口播原文。</span>
            <div class="actions-row">${answer.cited.map(f => html`<span><img width="100" alt="引用帧"
                src=${evidenceUrl(project, run.id, f.id)} /><br />${seconds(f.sourceUs)} 秒</span>`)}</div>`}
        ${preview && !manual && html`<${SourcePreview} source=${source} onClose=${() => setPreview(false)} />`}
        ${clip ? html`<p class="hint">请先预览核实动作。按旁白取 ${seconds(clip.startUs)}–${seconds(clip.endUs)} 秒，确认后记为手动选段。</p>
            <button class="btn" disabled=${busy} onClick=${adopt}>确认选用这段</button>`
            : answer?.verdict === "support" && html`<p class="note">取景无法容纳引用帧或与已选画面重叠，请手动选择。</p>`}
    </div>`;
}

export async function sentenceOptions(project, sources, row, signal, mode = "hybrid") {
    const ranked = await sentenceHits(project, sources.map(source => source.run), row.text.trim(), signal, mode);
    if (!ranked?.review) throw Error("没有可核对的本机检索记录，请重新找片。");
    // Only the first three visual positions are eligible for model review.
    const visual = ranked.hits.filter(hit => hit.candidate.eventId !== null);
    if (mode === "semantic") return {hits:[], more:visual.filter(hit => !hit.unavailable), search:ranked.review};
    const hits = visual.slice(0, 3).filter(hit => !hit.unavailable);
    const more = visual.slice(3).filter(hit => !hit.unavailable);
    return {hits, more, search:ranked.review};
}

export function ScriptVisual({project, sources, rows, row, fps, busy, guarded, update, manual, manualFrom, rememberOptions}) {
    const result = row.options;
    const similar = result?.search.mode === "semantic";
    const search = (mode) => guarded("正在本机按整句检索…", async (signal, check) => {
        const next = await sentenceOptions(project, sources, row, signal, mode);
        check();
        rememberOptions(next);
    });
    return html`<div class="field">
        <button class="btn ghost" disabled=${busy} onClick=${() => search("hybrid")}>按这句找片</button>
        ${result && (result.hits.length || result.more.length ? html`${similar ? html`<p class="hint">这些片段的描述和口播意思相近，动作和数值可能不同。请查看原片后手动取景。</p>`
            : html`<p class="hint">按整句检索，前三条画面候选可看图核对。${row.choice ? "确认选用前保留原画面。" : "不自动选用。"}
            云端核对需确认上传这句口播与采样图。本机核对使用另行配置的离线模型。</p>`}
            ${result.hits.map(hit => html`<${VisualCandidate} key=${result.search.searchId + hit.candidate.candidateId}
                hit=${hit} view=${sources.find(s => s.run.id === hit.run.id).view} search=${result.search} row=${row}
                rows=${rows} fps=${fps} guarded=${guarded} busy=${busy} update=${update} manual=${manual} />`)}
            ${result.more.length > 0 && html`<details>
                <summary>${similar ? "查看相近的" : "再看"} ${result.more.length} 条候选，手动选画面</summary>
                <p class="hint">打开原片后可以调整入点。点「采用这段原片」才会换画面。</p>
                ${result.more.map(({run, candidate:c}) => html`<div class="field" key=${c.candidateId}>
                    <strong>第 ${c.rank} 名 · ${run.sourceName} · ${seconds(c.startUs)}–${seconds(c.endUs)} 秒</strong>
                    <p class="hint">${c.displayFacts?.[0] || c.observableFacts?.[0]}</p>
                    <button class="btn ghost" disabled=${busy} onClick=${() => manualFrom(run, c)}>从第 ${c.rank} 名手动取景</button>
                </div>`)}
            </details>`}`
            : html`<p class="note">没有能核对的画面候选，${row.choice ? "已保留原画面" : "仍待补"}。可手动选画面。</p>
                ${!similar && html`<button class="btn ghost" disabled=${busy} onClick=${() => search("semantic")}>按这句的意思再找</button>`}`)}
    </div>`;
}
