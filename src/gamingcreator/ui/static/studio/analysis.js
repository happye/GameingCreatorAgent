import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {analysisJumpRun, analysisStartBody} from "./analysis_flow.js";

const html = htm.bind(h);
const ACTIVE = ["queued", "running", "cancelling"];
const LABELS = {queued: "排队中", running: "分析中", cancelling: "正在停止", finished: "分析完成", failed: "分析失败", cancelled: "已停止"};

function localWindowsPath(path) {
    return typeof path === "string" && /^[A-Za-z]:[\\/]/.test(path) && !/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}"<>|?*]/u.test(path)
        && path.slice(3).split(/[\\/]/).every((part) => part && !part.includes(":") && !/[. ]$/.test(part));
}

function quotePowerShell(word) {
    // PowerShell recognizes typographic single quotes as delimiters, too.
    return `'${word.replace(/['\u2018-\u201B]/gu, "$&$&")}'`;
}

export function checkedHandoff(document, project, row) {
    if (document?.schemaVersion !== "material-tasks-v2" || document.project !== project || document.limit !== 1
        || document.offset !== 0 || document.total !== 1 || document.hasMore !== false || document.snapshotOnly !== true
        || !Array.isArray(document.tasks) || document.tasks.length !== 1 || document.tasks[0]?.runId !== row.runId) {
        throw new Error("返回的项目或任务身份无法核对，请重新读取批次。");
    }
    const [task] = document.tasks;
    if (task.phase === "completed") throw new Error("此任务的分析已完成，可在项目中打开回看。");
    const {result} = row;
    const {stages, cost, progress, nextCommand: args} = task;
    if (task.phase !== "media_prepared" || task.runStatus !== "pending" || task.nextAction !== "analyze" || task.errorCode !== null
        || !Array.isArray(task.continuationBlockers) || task.continuationBlockers.length || task.requiresRetryConfirmation !== false
        || !Array.isArray(stages) || stages.length !== 1 || stages[0]?.id !== "media" || stages[0]?.status !== "completed"
        || task.eventCount !== 0 || task.transcriptCount !== 0 || cost?.remoteRequests !== 0 || cost?.unknownAttempts !== 0
        || cost?.knownCny !== "0" || progress?.completedVisionWindows !== 0 || progress?.coverageFits !== true) {
        throw new Error("当前任务还不能交接分析，请先核对最新任务状态。");
    }
    const cap = result.savedMaxCostCny;
    const digest = (value) => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
    const positive = (value) => Number.isSafeInteger(value) && value > 0;
    if (!validRun(row.runId) || result.runId !== row.runId || result.runStatus !== "pending" || result.modelInvocations !== 0
        || !digest(result.sourceSha256) || result.sourceSha256 !== row.sourceSha256 || result.sourceSha256 !== task.sourceSha256
        || !digest(result.configHash) || result.configHash !== task.configHash || row.sourceName !== task.sourceName
        || !positive(result.durationUs) || result.durationUs !== task.durationUs || !positive(result.imageCount) || result.imageCount !== task.imageCount
        || typeof cap !== "string" || !/^\+?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(cap)
        || !Number.isFinite(Number(cap)) || Number(cap) <= 0 || cap !== task.configuration?.maxCostCny
        || !positive(result.plannedWindows) || result.plannedWindows !== progress.plannedWindows
        || !positive(result.plannedUploadFrames) || result.plannedUploadFrames !== progress.plannedUploadFrames) {
        throw new Error("冻结的素材、分析配置或费用上限与当前任务不一致，请重新读取批次。");
    }
    const frozen = result.nextCommand;
    if (!Array.isArray(args) || !Array.isArray(frozen) || args.length !== 7 || frozen.length !== args.length
        || args.some((arg, index) => typeof arg !== "string" || arg !== frozen[index])
        || args[0] !== "gamingcreator" || args[1] !== "analyze" || args[3] !== "--project" || args[5] !== "--resume"
        || args[6] !== row.runId || !localWindowsPath(args[2]) || !localWindowsPath(args[4]) || args[2].split(/[\\/]/).at(-1) !== row.sourceName) {
        throw new Error("冻结的分析命令无法核对，请重新读取批次。");
    }
    const command = String.raw`& {
    $ErrorActionPreference = 'Stop'
    . '.\scripts\env.ps1'
    & '.\.venv\Scripts\python.exe' -B -m gamingcreator analyze ${quotePowerShell(args[2])} --project ${quotePowerShell(args[4])} --resume ${quotePowerShell(args[6])}
}`;
    return {command, cap, windows: progress.plannedWindows, frames: progress.plannedUploadFrames};
}

function validRun(id) {
    return typeof id === "string" && /^[a-f0-9]{32}$/.test(id);
}

function knownJob(job, project, runId) {
    return !!job && job.schemaVersion === "analysis-job-v1" && job.project === project && job.runId === runId
        && typeof job.jobId === "string" && typeof job.status === "string";
}

function delay(ms, signal) {
    return new Promise((resolve, reject) => {
        const timer = setTimeout(resolve, ms);
        signal?.addEventListener("abort", () => { clearTimeout(timer); reject(new DOMException("aborted", "AbortError")); }, {once: true});
    });
}

async function readJob(project, runId, signal) {
    try {
        const job = await client.analysisRunJob(project, runId, signal);
        return knownJob(job, project, runId) ? job : null;
    } catch (error) {
        if (error.status === 404) return null;
        throw error;
    }
}

async function follow(project, job, controller, setState) {
    let current = job;
    while (!controller.signal.aborted && current && ACTIVE.includes(current.status)) {
        await delay(750, controller.signal);
        current = await client.analysisJob(project, current.jobId, controller.signal);
        if (controller.signal.aborted) return;
        if (!knownJob(current, project, job.runId)) throw new Error("分析进度和这条录像对不上。");
        setState((value) => ({...value, job: current, checking: false, busy: false}));
    }
}

function gapText(job) {
    const count = job?.task?.coverageGapSummary?.rejectedCount;
    if (job?.error?.code !== "analysis.coverage_gap" && job?.task?.phase !== "analysis_coverage_gap") return "";
    if (!Number.isSafeInteger(count) || count <= 0) return "有窗口被拒绝，整段还不能当已分析使用。处理办法要你自己定，这里不代选。";
    return `有 ${count} 个窗口被拒绝，整段还不能当已分析使用。处理办法要你自己定，这里不代选。`;
}

function AnalysisStatus({job, onCancel, onDone}) {
    const jump = analysisJumpRun(job);
    const progress = job.task?.progress;
    const windows = Number.isSafeInteger(progress?.completedVisionWindows) && Number.isSafeInteger(progress?.plannedWindows)
        ? `已完成 ${progress.completedVisionWindows} / ${progress.plannedWindows} 个窗口` : "";
    const gap = gapText(job);
    return html`<div data-analysis-status=${job.status}>
        <p role="status">${LABELS[job.status] || job.status}${windows ? `。${windows}` : ""}</p>
        ${job.error?.message ? html`<p role="alert">${job.error.message}</p>` : null}
        ${gap ? html`<p class="hint">${gap} <a class="link" href="/">到旧版素材工作台查看覆盖缺口</a></p>` : null}
        ${ACTIVE.includes(job.status) ? html`<p class="hint">关掉窗口不会自动停止。已经发出的画面调用仍会计费，不会自动再跑。</p>
            <button type="button" class="btn ghost" disabled=${!!job.cancellationRequested} onClick=${onCancel}>停止分析</button>` : null}
        ${jump && onDone ? html`<button type="button" class="btn" onClick=${() => onDone(jump)}>回到这段素材</button>` : null}
    </div>`;
}

async function loadQuote(project, row, active, setState) {
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setState({checking: true});
    try {
        const document = await client.preparedAnalysisTask(project, row.runId, controller.signal);
        const job = await readJob(project, row.runId, controller.signal);
        if (controller.signal.aborted) return;
        let quote = null;
        let quoteError = "";
        try { quote = checkedHandoff(document, project, row); }
        catch (error) { quoteError = error.message; }
        if (quoteError.includes("分析已完成")) {
            setState({done: row.runId});
            return;
        }
        const visibleJob = job && (ACTIVE.includes(job.status) || job.status === "failed" || job.error);
        if (!quote && !visibleJob) {
            setState({error: `核对分析任务失败。${quoteError}`});
            return;
        }
        setState({...(quote || {}), job, error: ""});
        if (job && ACTIVE.includes(job.status)) await follow(project, job, controller, setState);
    } catch (error) {
        if (!controller.signal.aborted) setState({error: `核对分析任务失败。${error.message}`});
    }
}

async function runAnalysis(project, row, state, active, setState) {
    if (state.consent !== true || !state.cap || state.busy) return;
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setState((value) => ({...value, busy: true, error: "", notice: ""}));
    try {
        const accepted = await client.startAnalysis(analysisStartBody(project, row.runId, state.cap, true), controller.signal);
        if (!knownJob(accepted, project, row.runId)) throw new Error("开始的任务和这条录像不一致。");
        setState((value) => ({...value, job: accepted, busy: false}));
        await follow(project, accepted, controller, setState);
    } catch (error) {
        if (!controller.signal.aborted) setState((value) => ({...value, busy: false, error: error.message}));
    }
}

async function stopAnalysis(project, job, active, setState) {
    if (!job?.jobId) return;
    const signal = active.current?.signal;
    try {
        const next = await client.cancelAnalysis(project, job.jobId, signal);
        if (!signal?.aborted) setState((value) => ({...value, job: next}));
    } catch (error) {
        if (!signal?.aborted) setState((value) => ({...value, error: error.message}));
    }
}

export function AnalysisHandoff({project, row, onDone}) {
    const active = useRef(null);
    const writing = useRef(false);
    const [state, setState] = useState({});
    useLayoutEffect(() => () => active.current?.abort(), []);
    const running = !!state.job && ACTIVE.includes(state.job.status);
    const start = () => {
        if (writing.current || running) return;
        writing.current = true;
        void runAnalysis(project, row, state, active, setState).finally(() => { writing.current = false; });
    };
    const copy = () => {
        const signal = active.current?.signal;
        const notice = (message) => { if (!signal?.aborted) setState((value) => ({...value, notice: message})); };
        void client.copyText(state.command, () => notice("已复制分析命令。"), () => notice("无法自动复制，请手动选中下方命令复制。"));
    };
    return html`<div class="actions-row">
        <button type="button" class="btn ghost" disabled=${!!state.checking || !!state.busy} onClick=${() => void loadQuote(project, row, active, setState)}>查看语义分析说明</button>
        ${state.checking ? html`<p role="status">正在核对分析任务…</p>` : null}
        ${state.error ? html`<p role="alert">${state.error}</p>` : null}
        ${state.done && onDone ? html`<p role="status">这段已经分析完了。</p><button type="button" class="btn" onClick=${() => onDone(state.done)}>回到这段素材</button>` : null}
        ${state.job ? html`<${AnalysisStatus} job=${state.job} onDone=${onDone} onCancel=${() => void stopAnalysis(project, state.job, active, setState)} />` : null}
        ${state.command ? html`<div>
            <p class="hint">保存的分析上限 ¥${state.cap}（实际费用以账单为准） · 计划 ${state.windows} 个窗口、${state.frames} 张上传帧。</p>
            <p class="hint">勾选同意后才会开始，会上传画面并按这个上限计费。也可以复制命令，在应用根目录的 PowerShell 里运行。</p>
            <label class="check"><input type="checkbox" aria-label="同意本次内容分析费用" checked=${!!state.consent} disabled=${!!state.busy || running}
                onChange=${(event) => setState((value) => ({...value, consent: event.currentTarget.checked}))} />我同意开始这次内容分析，并确认费用上限。</label>
            <button type="button" class="btn" disabled=${!state.consent || !!state.busy || running} onClick=${start}>确认本次调用（最高 ¥${state.cap}）</button>
            <button type="button" class="btn ghost" onClick=${copy}>复制分析命令</button>
            <textarea class="input" aria-label="分析命令（PowerShell）" readonly rows="5" value=${state.command}></textarea>
            ${state.notice ? html`<p role="status">${state.notice}</p>` : null}
        </div>` : null}
    </div>`;
}
