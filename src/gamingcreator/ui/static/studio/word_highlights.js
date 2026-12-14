// Project-scoped word-highlight switch. A finished job started here fills the fields.
// Opening the switch never picks a result hash from disk.
import {h} from "../vendor/preact.module.js";
import {useEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {asrDraftFromJob, asrStartBody} from "./asr_flow.js";
const html = htm.bind(h);

const drafts = new Map();
const ASR_ACTIVE = new Set(["queued", "running", "cancelling"]);
const ASR_LABEL = {queued: "排队中", running: "识别中", cancelling: "正在停止", finished: "识别完成", failed: "识别失败", cancelled: "已停止"};

export function wordHighlightDraft(project) {
    return drafts.get(project) || {enabled: false, runId: "", resultHash: ""};
}

export function setWordHighlightDraft(project, patch) {
    const current = wordHighlightDraft(project);
    const next = {
        enabled: patch.enabled ?? current.enabled,
        runId: patch.runId ?? current.runId,
        resultHash: patch.resultHash ?? current.resultHash,
    };
    drafts.set(project, next);
    return next;
}

export function asrWordsPayload(draft) {
    if (!draft?.enabled) return {wordHighlights: false};
    if (!draft.runId || !draft.resultHash) return {wordHighlights: true};
    return {wordHighlights: true, asrWords: {runId: draft.runId, resultHash: draft.resultHash}};
}

function delay(ms, signal) {
    return new Promise((resolve, reject) => {
        const timer = setTimeout(resolve, ms);
        signal?.addEventListener("abort", () => { clearTimeout(timer); reject(new DOMException("aborted", "AbortError")); }, {once: true});
    });
}

async function runAsr(project, runId, model, signal, onJob) {
    let current = await client.startAsrWords(asrStartBody(project, runId, model), signal);
    onJob(current);
    while (!signal.aborted && ASR_ACTIVE.has(current.status)) {
        await delay(750, signal);
        current = await client.asrWordsJob(project, current.taskId, signal);
        if (current.projectId !== project || current.runId !== runId) throw new Error("识别进度和这条录像对不上。");
        onJob(current);
    }
    return current;
}

function AsrWordsPanel({project, runs, draft, onChange, disabled}) {
    const [models, setModels] = useState(null);
    const [model, setModel] = useState("");
    const [job, setJob] = useState(null);
    const [error, setError] = useState("");
    const [busy, setBusy] = useState(false);
    const active = useRef(null);
    const starting = useRef(false);
    useEffect(() => {
        const controller = new AbortController();
        active.current = controller;
        client.asrModels(controller.signal).then((data) => {
            if (controller.signal.aborted) return;
            const rows = Array.isArray(data?.models) ? data.models : [];
            setModels(rows);
            setModel((current) => current || rows[0]?.name || "");
        }).catch((reason) => { if (!controller.signal.aborted) setError(reason.message); });
        return () => { controller.abort(); active.current?.abort(); };
    }, [project]);
    const chosen = (models || []).find((row) => row.name === model);
    const running = !!job && ASR_ACTIVE.has(job.status);
    const start = async () => {
        if (starting.current || busy || running || disabled || !draft.runId || !chosen?.installed) return;
        starting.current = true;
        const controller = new AbortController();
        active.current?.abort();
        active.current = controller;
        setBusy(true); setError("");
        try {
            const finished = await runAsr(project, draft.runId, chosen.name, controller.signal, setJob);
            const filled = asrDraftFromJob(finished);
            if (filled) onChange(filled);
            else if (finished?.error?.message) setError(finished.error.message);
        } catch (reason) {
            if (!controller.signal.aborted) setError(reason.message);
        } finally {
            starting.current = false;
            if (!controller.signal.aborted) setBusy(false);
        }
    };
    const cancel = async () => {
        if (!job?.taskId) return;
        try { setJob(await client.cancelAsrWords(project, job.taskId, active.current?.signal)); }
        catch (reason) { if (!active.current?.signal.aborted) setError(reason.message); }
    };
    const analyzed = (runs || []).filter((run) => run.completedEligible);
    return html`<div>
        <p class="hint">本机逐词识别，不上传、不另收费。没有装模型时不会自动下载。没有词级结果时，成片仍用原来的整段字幕。</p>
        ${analyzed.length ? html`<label class="form-row">用哪段录像<select class="select" aria-label="用哪段录像识别" disabled=${!!disabled || busy || running}
            value=${analyzed.some((run) => run.id === draft.runId) ? draft.runId : ""}
            onChange=${(event) => { const runId = event.currentTarget.value; if (runId && runId !== draft.runId) onChange({runId, resultHash: ""}); }}>
            <option value="">选择已分析的录像</option>
            ${analyzed.map((run) => html`<option key=${run.id} value=${run.id}>${run.sourceName || run.id}</option>`)}
        </select></label>` : null}
        ${models ? html`<label class="form-row">本机模型<select class="select" aria-label="本机识别模型" disabled=${!!disabled || busy || running || !models.length}
            value=${model} onChange=${(event) => setModel(event.currentTarget.value)}>
            ${models.map((row) => html`<option key=${row.name} value=${row.name}>${row.name}${row.installed ? "" : "（未安装）"}</option>`)}
        </select></label>` : html`<p role="status">正在读取本机模型…</p>`}
        ${chosen && !chosen.installed ? html`<p class="hint">本机还没有安装这个模型，这里不会下载。</p>` : null}
        <div class="actions-row">
            <button type="button" class="btn" disabled=${!!disabled || busy || running || !draft.runId || !chosen?.installed} onClick=${() => void start()}>开始本机识别</button>
            ${running ? html`<button type="button" class="btn ghost" disabled=${!!job.cancellationRequested} onClick=${() => void cancel()}>停止识别</button>` : null}
        </div>
        ${job ? html`<p role="status">${ASR_LABEL[job.status] || job.status}${Number.isSafeInteger(job.result?.wordCount) ? `，${job.result.wordCount} 个词` : ""}</p>` : null}
        ${job?.status === "finished" && job.result?.fallbackSegmentCount > 0 && html`<p class="hint">${job.result.fallbackSegmentCount} 段有词缺少有效时长，烧录时保留整句，不补造词时间。SRT 仍使用原字幕。</p>`}
        ${job?.status === "finished" && job.result?.wordCount === 0 && html`<p class="hint">没有识别到可高亮的词，未填入新校对码。可关闭逐词高亮，使用已有的整段字幕。</p>`}
        ${error ? html`<p role="alert">${error}</p>` : null}
    </div>`;
}

export function WordHighlightSwitch({project, draft, onChange, disabled, runs = []}) {
    const current = draft || wordHighlightDraft(project);
    const change = (patch) => onChange(setWordHighlightDraft(project, patch));
    return html`<div>
        <label class="form-row"><input type="checkbox" aria-label="逐词高亮预览" disabled=${!!disabled} checked=${!!current.enabled} onChange=${(event) => change({enabled: event.currentTarget.checked})} />逐词高亮预览</label>
        ${current.enabled ? html`
            <label class="form-row">识别任务<input class="input" aria-label="词级结果任务" value=${current.runId} onInput=${(event) => change({runId: event.currentTarget.value.trim()})} /></label>
            <label class="form-row">已核对结果<input class="input" aria-label="词级结果校对码" value=${current.resultHash} onInput=${(event) => change({resultHash: event.currentTarget.value.trim()})} /></label>
            <${AsrWordsPanel} project=${project} runs=${runs} draft=${current} onChange=${change} disabled=${disabled} />
        ` : null}
    </div>`;
}
