import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {analysisCap, analysisJumpRun, analysisStartBody} from "./analysis_flow.js";
import {SourcePreview} from "./proposal.js";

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
        || !analysisCap(cap) || cap !== task.configuration?.maxCostCny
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

export function selectedQuote(document, project, row) {
    const tasks = document?.tasks;
    const task = tasks?.[0];
    if (document?.schemaVersion !== "material-tasks-v2" || document.project !== project
        || document.snapshotOnly !== true || tasks?.length !== 1 || !validRun(row.runId)
        || task.runId !== row.runId || task.sourceSha256 !== row.sourceSha256
        || task.sourceName !== row.sourceName) {
        throw new Error("分析任务与当前素材不符，请刷新后重试。");
    }
    if (task.phase === "completed") return {done: row.runId};
    if (requiresRecovery(task)) throw new Error("请在这段录像的分析卡单独确认安全接续。");
    const {progress} = task;
    const cap = task.configuration?.maxCostCny;
    const positive = value => Number.isSafeInteger(value) && value > 0;
    if (!["media_prepared", "analysis_incomplete"].includes(task.phase)
        || task.nextAction !== "analyze" || task.requiresRetryConfirmation !== false
        || !Array.isArray(task.continuationBlockers) || task.continuationBlockers.length
        || progress?.coverageFits !== true || !positive(progress.plannedWindows)
        || !positive(progress.plannedUploadFrames) || !analysisCap(cap)) {
        throw new Error("这段视频暂时无法开始分析。请查看导入记录中的任务状态。");
    }
    return {cap, ...(row.label && task.configuration?.analysis?.model ? {label:row.label + " · " + task.configuration.analysis.model} : {}), windows: progress.plannedWindows, frames: progress.plannedUploadFrames,
        previousFailure: task.runStatus === "failed"};
}

function validRun(id) {
    return typeof id === "string" && /^[a-f0-9]{32}$/.test(id);
}

function requiresRecovery(task) {
    return task?.phase !== "completed" && (task?.errorCode === "provider.schema"
        || (Array.isArray(task?.stages) && task.stages.some(stage => stage?.id === "policy-isolate-schema-v1")));
}

function checkedRecovery(quote, project, row) {
    const positive = value => Number.isSafeInteger(value) && value > 0;
    if (quote?.schemaVersion !== "analysis-recovery-quote-v1" || quote.project !== project
        || quote.runId !== row.runId || quote.sourceSha256 !== row.sourceSha256
        || quote.policyVersion !== "isolate-schema-v1" || !/^[a-f0-9]{64}$/.test(quote.quoteSha256)
        || typeof quote.remainingCny !== "string" || typeof quote.maxCostCny !== "string" || !Number.isFinite(Number(quote.maxCostCny)) || Number(quote.maxCostCny) <= 0
        || !positive(quote.remainingWindows) || !positive(quote.remainingFrames) || !positive(quote.plannedWindows)
        || !Array.isArray(quote.rejectedStageIds) || !Array.isArray(quote.completedStageIds)) {
        throw new Error("接续计划与当前素材不符，请刷新后重试。");
    }
    return {cap: quote.maxCostCny, recovery: quote};
}

function validMissing(quote, windows, task) {
    const report = quote.missing;
    const offer = quote.missingQuote;
    if (report === undefined) return offer === undefined;
    const sha = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
    const natural = value => Number.isSafeInteger(value) && value >= 0;
    if (quote.eligible || quote.windows !== windows || report?.schemaVersion !== "analysis-window-gaps-v1"
        || report.readOnly !== true || !sha(report.evidenceSha256)
        || !natural(report.matchedWindows) || !report.matchedWindows || !Array.isArray(report.windows)
        || !report.windows.length || report.windows.length + report.matchedWindows !== windows
        || !natural(report.frameUses) || !natural(task?.durationUs)
        || (report.unknownAttempts !== null && !natural(report.unknownAttempts))) return false;
    const version = report.priceVersion;
    if (version !== null && (typeof version !== "string" || !/^[a-z0-9.-]{1,100}$/.test(version)
        || version !== task.configuration?.analysis?.price_version)) return false;
    if (version && report.unknownAttempts === 0) {
        if (!analysisCap(report.onePassReservationCny)) return false;
    } else if (report.onePassReservationCny !== null) return false;
    if (offer !== undefined) {
        const cap = analysisCap(offer?.maxCostCny);
        const limits = [report.onePassReservationCny, task.configuration?.maxCostCny].map(analysisCap);
        if (!cap || !sha(offer.quoteSha256) || offer.quoteSha256 === report.evidenceSha256
            || limits.some(limit => !limit || cap.units * 10n ** BigInt(Math.max(0, limit.scale - cap.scale))
                > limit.units * 10n ** BigInt(Math.max(0, cap.scale - limit.scale)))) return false;
    }
    let previous = 0, total = 0, start = 0;
    for (const item of report.windows) {
        if (!natural(item?.number) || item.number <= previous || item.number > windows
            || !natural(item.frames) || !item.frames || item.frames > 9 || !sha(item.fingerprint)
            || !natural(item.firstSampleUs) || !natural(item.lastSampleUs)
            || item.firstSampleUs < start || item.firstSampleUs > item.lastSampleUs
            || item.lastSampleUs >= task.durationUs || (item.frames === 1 && item.firstSampleUs !== item.lastSampleUs)) return false;
        previous = item.number;
        start = item.firstSampleUs;
        total += item.frames;
    }
    return total === report.frameUses && total < task.progress?.plannedUploadFrames;
}

export function MissingWindows({report}) {
    const [count, show] = useState(20);
    const missing = report.windows.length;
    const unknown = report.unknownAttempts;
    return html`<div>
        <p class="hint">已有 ${report.matchedWindows} 段分析结果，还差 ${missing} 段。需要发送 ${report.frameUses} 张采样图，含重复画面。</p>
        <details><summary>查看缺少哪些片段</summary>
            <p class="hint">时间对应原片中第一张和最后一张采样图。</p>
            <ul>${report.windows.slice(0, count).map(item => html`<li key=${item.number}>第 ${item.number} 段 · ${item.frames} 张图 · ${item.firstSampleUs / 1e6}${item.frames === 1 ? "" : " 至 " + item.lastSampleUs / 1e6} 秒</li>`)}</ul>
            ${count < missing && html`<button type="button" class="btn ghost" onClick=${() => show(count + 20)}>查看更多片段</button>`}
        </details>
        ${unknown === null ? html`<p role="alert">同源同配置的历史视觉费用无法核对，不提供金额参考。请先核对原任务。</p>`
            : unknown > 0 ? html`<p role="alert">同源同配置有 ${unknown} 次视觉调用费用未确认，不提供金额参考。请先核对原任务。</p>`
            : report.onePassReservationCny ? html`<p class="hint">每个缺少的片段分析一次，最多预留 ¥${report.onePassReservationCny}，不含重试。价表 ${report.priceVersion}。</p>`
            : html`<p class="hint">本机价表或配置不匹配，不提供金额参考。</p>`}
    </div>`;
}

export function checkedReuse(quote, project, row, windows, task) {
    if (quote?.schemaVersion !== "analysis-window-reuse-quote-v1" || quote.project !== project
        || quote.runId !== row.runId || quote.sourceSha256 !== row.sourceSha256 || !validRun(row.runId)
        || !/^[a-f0-9]{64}$/.test(row.sourceSha256) || typeof quote.eligible !== "boolean"
        || !Number.isSafeInteger(quote.windows) || quote.windows < 0 || !validMissing(quote, windows, task)
        || (quote.matchedWindows !== undefined
            && quote.matchedWindows !== (quote.eligible ? windows : quote.missing?.matchedWindows ?? 0))
        || (quote.message !== undefined && typeof quote.message !== "string")
        || (quote.eligible ? typeof quote.quoteSha256 !== "string" || !/^[a-f0-9]{64}$/.test(quote.quoteSha256)
            || quote.windows === 0 || quote.windows !== windows : quote.quoteSha256 !== null)) {
        throw new Error("这份记录属于另一段素材。请刷新分析状态。");
    }
    return quote;
}

function knownJob(job, project, runId) {
    return !!job && job.schemaVersion === "analysis-job-v1" && job.project === project && job.runId === runId
        && typeof job.jobId === "string" && typeof job.status === "string";
}

function delay(ms, signal) {
    return new Promise((resolve, reject) => {
        const abort = () => { clearTimeout(timer); reject(new DOMException("aborted", "AbortError")); };
        const timer = setTimeout(() => { signal.removeEventListener("abort", abort); resolve(); }, ms);
        if (signal.aborted) abort();
        else signal.addEventListener("abort", abort, {once: true});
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

const REPAIR_STATUS = {ready: "费用待确认", running: "正在补分析", completed: "补分析已完成",
    failed: "补分析失败", interrupted: "补分析已中断", blocked: "当前无法补分析",
    pending: "补分析已登记，尚未完成", cancelled: "补分析已取消"};

function checkedGapRepair(document, project, row) {
    if (document?.schemaVersion !== "analysis-gap-repair-v1" || document.project !== project
        || document.runId !== row.runId || document.sourceSha256 !== row.sourceSha256
        || !Object.hasOwn(REPAIR_STATUS, document.status)
        || (document.status === "completed" && (!validRun(document.repairRunId) || document.repairRunId === row.runId))) {
        throw new Error("补分析状态与当前录像不符，请重新核对。");
    }
    if (document.status === "ready") {
        const {quoteSha256, maxCostCny, targets} = document;
        if (typeof quoteSha256 !== "string" || !/^[a-f0-9]{64}$/.test(quoteSha256)
            || typeof maxCostCny !== "string" || !Number.isFinite(Number(maxCostCny)) || Number(maxCostCny) <= 0
            || !Array.isArray(targets) || !targets.length || targets.some(target => !target
                || !/^vision-\d{6}$/.test(target.stageId) || !Number.isSafeInteger(target.startUs)
                || !Number.isSafeInteger(target.endUs) || target.startUs < 0 || target.endUs <= target.startUs
                || !Number.isSafeInteger(target.frames) || target.frames <= 0)
            || new Set(targets.map(target => target.stageId)).size !== targets.length) {
            throw new Error("没查到需要补的片段或费用上限。");
        }
    }
    return document;
}

function useGapRepair(project, row) {
    const active = useRef(null);
    const writing = useRef(false);
    const [state, setState] = useState({checking: true});
    const request = async (body) => {
        active.current?.abort();
        const controller = new AbortController();
        active.current = controller;
        const {signal} = controller;
        const update = value => { if (!signal.aborted) setState(value); };
        const read = async payload => checkedGapRepair(await client.api("/api/analyze-gap",
            payload ? {} : {project, run: row.runId}, {body: payload, signal}), project, row);
        update({checking: true});
        try {
            let repair;
            try { repair = await read(body); }
            catch (error) {
                if (!body || signal.aborted) throw error;
                repair = await read();
                if (repair.status === "ready") {
                    update({repair, error: `确认未完成，已重新核对状态。${error.message}`});
                    return;
                }
            }
            update({repair});
            while (repair.status === "running" && !signal.aborted) {
                await delay(750, signal);
                repair = await read();
                update({repair});
            }
        } catch (error) {
            update({error: `暂时无法核对补分析。${error.message}`});
        }
    };
    useLayoutEffect(() => {
        void request();
        return () => active.current?.abort();
    }, [project, row.runId, row.sourceSha256]);
    const confirm = () => {
        if (writing.current || !state.consent || state.repair?.status !== "ready") return;
        const {quoteSha256, maxCostCny} = state.repair;
        writing.current = true;
        void request({project, runId: row.runId, quoteSha256, confirmedMaxCny: maxCostCny, consent: true})
            .finally(() => { writing.current = false; });
    };
    return {...state, confirm, refresh: () => void request(), consentTo: consent => setState(previous => ({...previous, consent}))};
}

function GapRepair({project, row, onDone}) {
    const state = useGapRepair(project, row);
    const [deferred, setDeferred] = useState(false);
    const {repair} = state;
    if (deferred) return html`<div aria-label="缺口补分析">
        <p role="status">本次不补分析，未发送画面。已分析的片段和费用记录都已保留。</p>
        <button type="button" class="btn ghost" onClick=${() => { setDeferred(false); state.refresh(); }}>重新核对补分析费用</button>
    </div>`;
    return html`<div aria-label="缺口补分析">
        ${state.checking && html`<p role="status">正在核对补分析状态…</p>`}
        ${state.error && html`<p role="alert">${state.error}</p>`}
        ${repair && html`<p role="status">${REPAIR_STATUS[repair.status]}</p>`}
        ${repair?.error?.message && html`<p class="hint">${repair.error.message}</p>`}
        ${repair?.status === "ready" && html`<div>
            <p class="hint">只发送下列片段。其余片段直接用上次的分析结果。</p>
            <ul>${repair.targets.map(target => html`<li key=${target.stageId}>${(target.startUs / 1e6).toFixed(2)}–${(target.endUs / 1e6).toFixed(2)} 秒，${target.frames} 张画面</li>`)}</ul>
            <p class="hint">套餐用量按整条原片时长计算。</p>
            <label class="check"><input type="checkbox" checked=${!!state.consent} onChange=${e => state.consentTo(e.currentTarget.checked)} />同意发送上述画面，确认本次补分析费用上限 ¥${repair.maxCostCny}。</label>
            <button type="button" class="btn" disabled=${!state.consent} onClick=${state.confirm}>确认补分析（最高 ¥${repair.maxCostCny}）</button>
            <button type="button" class="btn ghost" onClick=${() => { state.consentTo(false); setDeferred(true); }}>暂不补分析，保留现有结果</button>
        </div>`}
        ${repair?.status === "running" && html`<p class="hint">可以关掉面板。重开时会自动读取进度。</p>`}
        ${repair?.task?.cost && html`<${AnalysisCost} cost=${repair.task.cost} />`}
        ${repair?.status === "completed" && onDone && html`<button type="button" class="btn" onClick=${() => onDone(repair.repairRunId)}>打开补全后的分析</button>`}
        ${!state.checking && repair?.status !== "running" && repair?.status !== "completed" && html`<button type="button" class="btn ghost" onClick=${state.refresh}>刷新补分析状态</button>`}
    </div>`;
}

function CoverageGap({project, row, task, onDone}) {
    const [preview, setPreview] = useState(null);
    const {completedVisionWindows, plannedWindows} = task?.progress || {};
    const summary = task?.coverageGapSummary;
    return html`<section aria-label="分析覆盖缺口">
        <p role="status">${Number.isSafeInteger(plannedWindows) ? `已完成 ${completedVisionWindows} / ${plannedWindows} 段。` : ""}有些片段已发送，但模型没返回可用结果。可以单独补分析。</p>
        <p class="hint">已分析的片段可以在素材页搜索和剪辑。</p>
        ${(summary?.rejectedWindows || []).filter(window => Number.isSafeInteger(window.startUs) && Number.isSafeInteger(window.endUs) && window.endUs > window.startUs).map(window => html`<div key=${window.stageId}>
            <button type="button" class="btn ghost" onClick=${() => setPreview(window)}>预览缺口 ${(window.startUs / 1e6).toFixed(2)}–${(window.endUs / 1e6).toFixed(2)} 秒</button>
        </div>`)}
        ${preview && html`<${SourcePreview} key=${preview.stageId} source=${{...preview, name: row.sourceName, url: client.mediaUrl(project, row.runId), clock: row.sourceClock}} onClose=${() => setPreview(null)} />`}
        <${GapRepair} key=${`${project}:${row.runId}`} project=${project} row=${row} onDone=${onDone} />
        ${onDone && html`<button type="button" class="btn" onClick=${() => onDone(row.runId)}>回到原片，手动选段</button>`}
    </section>`;
}

export function PriceDetails({pricing:p}) {
    if (!p) return null;
    const varies=p.inputRate!==p.offInputRate || p.outputRate!==p.offOutputRate || p.cachedRate!==p.offCachedRate;
    return html`<div>${p.referenceEstimate && html`<p>预计 ¥${p.referenceEstimate}。参考本项目同一模型、同一设置的 ${p.referenceRuns} 条录像，按每张采样图的平均费用计算。</p>`}
        ${p.historyUnavailable && html`<p>项目里有一笔分析记录读不出来，暂时算不了历史均价。请先检查费用记录。</p>`}
        <details><summary>${p.model} · 费用怎么算</summary>
        ${p.inputTokens && html`<p>输入 ${p.inputTokens}，输出 ${p.outputTokens} 个 token。</p>`}
        <p>每百万 token${varies?"（高峰）":""}，输入 ¥${p.inputRate}，输出 ¥${p.outputRate}。${p.cachedRate!==p.inputRate?"缓存命中 ¥"+p.cachedRate+"。":""}</p>
        ${varies && html`<p>低峰每百万 token，输入 ¥${p.offInputRate}，缓存命中 ¥${p.offCachedRate}，输出 ¥${p.offOutputRate}。</p>`}
        ${p.onePassCeiling && html`<p>每段请求都用满额度，分析一遍最多 ¥${p.onePassCeiling}。达到本次费用上限会停下。</p>`}
        <p>按 ${p.version} 价表计算。免费额度和折扣以平台账单为准。</p>
    </details></div>`;
}

export function AnalysisCost({cost}) {
    if (!Number.isSafeInteger(cost?.remoteRequests) || typeof cost.knownCny !== "string") return null;
    const unknown = Number.isSafeInteger(cost.unknownAttempts) ? cost.unknownAttempts : null;
    const frames = Number.isSafeInteger(cost.remoteFrames) ? `共 ${cost.remoteFrames} 张采样图` : "抽帧数量未确认";
    if (!cost.remoteRequests && !unknown && Number(cost.knownCny)===0) return null;
    return html`<p class="hint">已发送 ${cost.remoteRequests} 次，${frames}。
        ${unknown && Number(cost.knownCny)===0 ? "" : (cost.billingConfirmed ? "已确认费用" : "按用量估算")+" ¥"+cost.knownCny+"。"}
        ${unknown === null ? "" : unknown ? `另有 ${unknown} 次费用未确认。` : ""}</p>`;
}

const gapPageSize = 20;

export function ProjectCoverageGaps({project, runs, onInspect}) {
    const [state, setState] = useState(null);
    const active = useRef(null);
    useLayoutEffect(() => () => active.current?.abort(), []);
    const load = async (offset = 0) => {
        active.current?.abort();
        const controller = new AbortController();
        active.current = controller;
        setState({loading: true, offset});
        try {
            const report = await client.api("/api/coverage-gap-report", {project, offset, limit: gapPageSize}, {signal: controller.signal});
            const page = report?.page;
            if (report?.schemaVersion !== "coverage-gap-report-v1" || report.project !== project
                || report.snapshotOnly !== true || report.coverageGapsCleared !== false || report.optionChosen !== null
                || !Array.isArray(report.runs) || report.runs.length > gapPageSize || page?.offset !== offset
                || page.limit !== gapPageSize || !Number.isSafeInteger(page.total) || typeof page.hasMore !== "boolean") {
                throw Error("缺口报告与当前项目或页码不符。");
            }
            if (!controller.signal.aborted) setState({report, offset});
        } catch (error) {
            if (!controller.signal.aborted) setState({error: error.message, offset});
        }
    };
    const report = state?.report;
    return html`<details class="group" onToggle=${event => { if (event.currentTarget.open && !state) void load(); }}>
        <summary>哪些画面还没分析完</summary>
        <p class="hint">这些时段可能搜不到，自动剪辑也可能漏选。原片仍能播放和手动剪辑。</p>
        ${state?.loading && html`<p role="status">正在查找未完成的时段…</p>`}
        ${state?.error && html`<p role="alert">${state.error}</p><button class="btn ghost" type="button" onClick=${() => void load(state.offset)}>重试读取</button>`}
        ${report && html`
            <p class="hint">本页 ${report.runs.length} 个未完整分析的任务${report.page.total ? ` · 第 ${Math.floor(state.offset / gapPageSize) + 1} / ${Math.ceil(report.page.total / gapPageSize)} 页` : ""}。</p>
            ${report.runs.map(entry => {
                const run = runs.find(row => row.id === entry.runId);
                const summary = entry.windowSummary?.runId === entry.runId ? entry.windowSummary : null;
                return html`<div class="field" key=${entry.runId}>
                    <strong>${run?.sourceName || entry.sourceName || "录像"}</strong>
                    <p class="hint">${summary ? `完成 ${summary.counts.completed} 段 · 被拒 ${summary.counts.rejected} 段 · 未处理 ${summary.counts.unexecuted} 段` : "暂无分段记录。"}</p>
                    ${run && html`<button class="btn ghost" type="button" onClick=${() => onInspect(run)}>查看详情和补分析费用</button>`}
                </div>`;
            })}
            <div class="actions-row">
                ${state.offset > 0 && html`<button class="btn ghost" type="button" onClick=${() => void load(state.offset - gapPageSize)}>上一页</button>`}
                ${report.page.hasMore && html`<button class="btn ghost" type="button" onClick=${() => void load(state.offset + gapPageSize)}>下一页</button>`}
                <button class="btn ghost" type="button" onClick=${() => void load(state.offset)}>刷新缺口</button>
            </div>`}
    </details>`;
}

const detailMoney = value => typeof value === "string" && /^\d+(?:\.\d+)?$/.test(value) ? `¥${value}` : "未知";
const detailStates = {planned: "待核对发送状态", completed: "完成", failed: "失败", cancelled: "取消", recorded: "历史记录"};

function DetailCostSummary({title, data, reconciled}) {
    if (!data.attemptCount) return null;
    return html`<section class="field">
        <strong>${title}</strong>
        <p class="hint">${data.attemptCount} 次请求${data.attemptCount>data.unknownCostCount?" · 按用量估算 "+detailMoney(data.knownEstimatedCostCny):""}</p>
        ${data.unknownCostCount>0 && html`<p class="hint">含待确认费用，合计占用 ${detailMoney(data.commitmentCny)}</p>`}
        ${data.unknownCostCount > 0 && html`<p class="hint">${data.unknownCostCount} 次费用未知 · 预留 ${detailMoney(data.unknownReservedCny)}</p>`}
        ${reconciled?.confirmedNoChargeCount > 0 && html`<p class="hint">${reconciled.confirmedNoChargeCount} 次经人工核实未扣费。核对后占用 ${detailMoney(reconciled.reconciledCommitmentCny)}。</p>`}
    </section>`;
}

function DetailCostHistory({project, runId, costs}) {
    const active = useRef(null);
    const [report, setReport] = useState(null);
    const [error, setError] = useState("");
    const [limit, setLimit] = useState(5);
    useLayoutEffect(() => () => active.current?.abort(), []);
    const load = async () => {
        active.current?.abort();
        const controller = new AbortController();
        active.current = controller;
        setError("");
        try {
            const value = await client.api("/api/detail-cost-history", {project, run: runId}, {signal: controller.signal});
            if (value.schemaVersion !== "detail-refinement-cost-history-v1" || value.runId !== runId
                || value.currency !== "CNY" || !value.summary || !value.sharedCommitment || !Array.isArray(value.attempts)) {
                throw Error("费用记录和当前录像对不上。");
            }
            if (!controller.signal.aborted) setReport(value);
        } catch (reason) {
            if (!controller.signal.aborted) setError(reason.message);
        }
    };
    useLayoutEffect(()=>{ void load(); },[project,runId]);
    if (!report?.sharedCommitment?.attemptCount && !report?.summary?.attemptCount && !error) return null;
    return html`<details class="group" open=${costs || undefined} onToggle=${event => { if (event.currentTarget.open && !report) void load(); }}>
        <summary>额外精分析费用（不含整段分析）</summary>
        ${error ? html`<p role="alert">${error}</p><button class="btn ghost" type="button" onClick=${load}>重试读取</button>`
            : !report ? html`<p class="hint" role="status">正在读取费用记录…</p>` : html`
                <${DetailCostSummary} title="这段录像单独细看的费用" data=${report.summary} reconciled=${report.humanBillingSummary} />
                <${DetailCostSummary} title="这个项目所有录像的精分析合计（含本段）" data=${report.sharedCommitment} reconciled=${report.sharedHumanBillingSummary} />
                ${report.attempts.slice(-limit).reverse().map(attempt => html`<details class="field">
                    <summary>${detailStates[attempt.status] || "待核对"} · 第 ${attempt.attemptNo} 次 · 估价 ${detailMoney(attempt.estimatedCostCny)}</summary>
                    <p class="hint">原预留 ${detailMoney(attempt.reservationCny)}${attempt.errorCode ? ` · ${attempt.errorCode}` : ""}</p>
                    ${attempt.metadata?.actualModel && html`<p class="hint">模型 ${attempt.metadata.actualModel} · 请求编号 ${attempt.metadata.requestId || "未记录"}</p>`}
                </details>`)}
                ${report.attempts.length > limit && html`<button class="btn ghost" type="button" onClick=${() => setLimit(n => n + 5)}>显示更早 5 次</button>`}
                ${report.attemptsTruncated && html`<p class="hint">共 ${report.totalAttemptCount} 次。较早的记录已纳入金额汇总。</p>`}`}
    </details>`;
}

function AnalysisStatus({job, onCancel, onDone}) {
    const jump = analysisJumpRun(job);
    const progress = job.task?.progress;
    const windows = Number.isSafeInteger(progress?.completedVisionWindows) && Number.isSafeInteger(progress?.plannedWindows)
        ? `已分析 ${progress.completedVisionWindows} / ${progress.plannedWindows} 段` : "";
    const localReuse = job.mode === "reuse";
    return html`<div data-analysis-status=${job.status}>
        <p role="status">${LABELS[job.status] || job.status}${windows ? `。${windows}` : ""}</p>
        <${AnalysisCost} cost=${job.task?.cost} />
        ${job.error?.message ? html`<p role="alert">${job.task?.analysisIssue||job.error.message}</p>` : null}
        ${ACTIVE.includes(job.status) ? html`<p class="hint">${localReuse
            ? "正在本机复用已有结果。关掉窗口不会自动停止。"
            : "关掉窗口不会自动停止。已经发出的画面调用仍会计费，不会自动再跑。"}</p>
            <button type="button" class="btn ghost" disabled=${!!job.cancellationRequested} title=${localReuse ? "停止本地复用" : "停止后续分析，已经发送的请求仍可能计费"} onClick=${onCancel}>停止分析</button>` : null}
        ${jump && onDone ? html`<p class="next-step">现在可以回到素材页，点「去剪辑」。</p><button type="button" class="btn" title="打开分析结果，按内容查找片段" onClick=${() => onDone(jump)}>回到这段素材</button>` : null}
    </div>`;
}

async function loadReuse(project, row, task, signal) {
    try {
        const proposed = await client.api("/api/analyze-reuse", {project, run: row.runId}, {signal});
        return checkedReuse(proposed, project, row, task.progress?.plannedWindows, task);
    } catch (error) {
        return {eligible: false, message: `暂时无法核对本地复用。${error.message}`};
    }
}

async function loadQuote(project, row, active, setState, direct) {
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setState({checking: true});
    try {
        const document = direct
            ? await client.api("/api/tasks", {project, run: row.runId, limit: 1}, {signal: controller.signal})
            : await client.preparedAnalysisTask(project, row.runId, controller.signal);
        const job = await readJob(project, row.runId, controller.signal);
        if (controller.signal.aborted) return;
        let quote = null;
        let quoteError = "";
        const task = document?.tasks?.[0];
        const matchesTask = document?.project === project && task?.runId === row.runId && task.sourceSha256 === row.sourceSha256;
        if (matchesTask && task.phase === "analysis_coverage_gap") {
            setState({task, coverageGap: task, cost: task.cost});
            return;
        }
        const recovery = matchesTask && requiresRecovery(task);
        try {
            if (!recovery) quote = direct ? selectedQuote(document, project, row) : checkedHandoff(document, project, row);
            else if (!job || !ACTIVE.includes(job.status)) {
                const proposed = await client.api("/api/analyze-recovery", {project, run: row.runId}, {signal: controller.signal});
                quote = checkedRecovery(proposed, project, row);
            }
        } catch (error) { quoteError = error.message; }
        if (controller.signal.aborted) return;
        if (quote?.done || quoteError.includes("分析已完成")) {
            setState({done: row.runId, cost:matchesTask ? task.cost : null, task:matchesTask ? task : null});
            return;
        }
        const prepared = document?.schemaVersion === "material-tasks-v2" && document.project === project
            && document.snapshotOnly === true && document.tasks?.length === 1 && task?.runId === row.runId
            && task.sourceSha256 === row.sourceSha256 && ["media_prepared", "analysis_incomplete"].includes(task.phase)
            && task.cost?.remoteRequests === 0;
        const checkingReuse = prepared && !recovery && (!job || !ACTIVE.includes(job.status));
        const visibleJob = job && (ACTIVE.includes(job.status) || job.status === "failed" || job.error);
        const cost = document?.project === project && task?.runId === row.runId
            && task.sourceSha256 === row.sourceSha256 ? task.cost : null;
        if (!quote && !visibleJob) {
            setState({task, error: `核对分析任务失败。${quoteError}`, cost, checkingReuse});
        } else {
            setState({...(quote || {}), job, cost, checkingReuse, task, model:task?.configuration?.analysis?.model,
                error: quoteError && !ACTIVE.includes(job?.status) ? `${recovery ? "无法安全接续。" : ""}${quoteError}` : ""});
        }
        if (checkingReuse) {
            const reuse = await loadReuse(project, row, task, controller.signal);
            if (!controller.signal.aborted) setState(value => ({...value, reuse, checkingReuse: false}));
        }
        if (job && ACTIVE.includes(job.status)) await follow(project, job, controller, setState);
    } catch (error) {
        if (!controller.signal.aborted) setState({error: `核对分析任务失败。${error.message}`});
    }
}

async function runAnalysis(project, row, state, active, setState, mode) {
    const offer = state.reuse?.missingQuote;
    if (state.busy || state.checkingReuse) return;
    if (mode === "reuse" ? !state.reuse?.eligible
        : mode === "missing" ? !offer || !state.missingConsent
        : state.reuse?.missing || state.consent !== true || !state.cap) return;
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setState((value) => ({...value, consent: false, missingConsent: false, busy: true, checkingReuse: false, error: "", notice: ""}));
    try {
        let accepted;
        if (mode === "reuse" || mode === "missing") {
            const body = mode === "reuse" ? {project, runId: row.runId, quoteSha256: state.reuse.quoteSha256}
                : {...analysisStartBody(project, row.runId, offer.maxCostCny, true), missingQuoteSha256: offer.quoteSha256};
            accepted = await client.api("/api/analyze-reuse", {}, {body, signal: controller.signal});
        } else {
            const request = analysisStartBody(project, row.runId, state.cap, true);
            if (state.recovery) request.recoveryQuoteSha256 = state.recovery.quoteSha256;
            accepted = await client.startAnalysis(request, controller.signal);
        }
        if (controller.signal.aborted) return;
        if (!knownJob(accepted, project, row.runId) || (mode !== "regular" && accepted.mode !== mode)) {
            throw new Error("开始的任务和这条录像不一致。");
        }
        setState({job: accepted});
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

// Model selection prepares a new local version or opens an existing one. Consent
// and pricing always belong to a single version and are never carried across.
export function AnalysisModel({project, rows, disabled, onChange, onBusy}) {
    const [profiles,setProfiles]=useState([]);
    const [error,setError]=useState("");
    const [busy,setBusy]=useState(false);
    const active=useRef(null);
    useLayoutEffect(()=>{
        const controller=new AbortController();
        active.current=controller;
        client.preparationBatches(project,20,0,controller.signal).then(data=>{
            if (!controller.signal.aborted && data.project===project) setProfiles(data.analysisProfiles||[]);
        }).catch(e=>{if (!controller.signal.aborted) setError(e.message);});
        return ()=>controller.abort();
    },[project]);
    const models=new Set(rows.map(r=>r.analysisModel));
    const current=profiles.find(p=>models.size===1 && models.has(p.model));
    const change=async e=>{
        const profile=profiles.find(p=>p.id===e.target.value);
        if (!profile || busy || disabled || !rows.length) return;
        const signal=active.current.signal;
        setError("");setBusy(true);onBusy(true);
        try {
            const body={project,profile:profile.id,runIds:rows.map(r=>r.id)};
            const result=await client.api("/api/studio/analysis-model",{},{body});
            if (result.project!==project || result.model!==profile.model) throw Error("模型设置已变化，请重新选择。");
            let job=result.job;
            while (job?.live) {
                await delay(600,signal);
                job=await client.preparationJob(project,job.jobId,signal);
            }
            if (job && (job.status!=="finished" || job.project!==project))
                throw Error(job.error?.message || job.progress?.items?.find(r=>r.errorCode)?.message || "模型切换未完成，请查看导入记录。");
            const ids=new Map(Object.entries(result.existing));
            for (const r of job?.result?.items||[]) ids.set(r.sourceSha256,r.runId);
            const data=await client.runs(project,signal);
            const selected=[...new Set(rows.map(r=>r.sourceSha256))].map(sha=>
                data.runs.find(r=>r.id===ids.get(sha) && !r.removed && r.sourceSha256===sha && r.analysisModel===profile.model));
            if (selected.some(r=>!r)) throw Error("素材版本已变化，请重新打开分析。");
            if (!signal.aborted) onChange(selected,data.runs.filter(r=>!r.removed));
        } catch(e) {if (!signal.aborted) setError(e.message);}
        finally {if (!signal.aborted) {setBusy(false);onBusy(false);}}
    };
    return html`<div>
        <label class="form-row">分析模型<select aria-label="分析模型" class="select" disabled=${disabled || busy || !profiles.length || !rows.length}
            value=${current?.id||""} onChange=${change}>
            ${!current && html`<option value="" disabled>${!rows.length?"先勾选录像":models.size>1?"各用原模型":rows[0]?.analysisModel||"选择模型"}</option>`}
            ${profiles.map(p=>html`<option value=${p.id}>${p.providerLabel} · ${p.model}</option>`)}
        </select></label>
        <p class="hint">${busy?"正在本机查找已有结果、准备录像…":"切换模型会保留原进度。新模型单独分析，确认费用后才发图。"}</p>
        ${error && html`<p role="alert">${error}</p>`}
    </div>`;
}

export function AnalysisHandoff(props) {
    const [chosen,choose]=useState(null);
    const row=chosen||props.row;
    return html`<${AnalysisCard} ...${props} key=${row.runId} row=${row} direct=${!!chosen||props.direct}
        onModel=${([run])=>choose({...run,runId:run.id})}/>`;
}

function AnalysisCard({project, row, onDone, direct = false, costs = false, onModel}) {
    const [switching,setSwitching]=useState(false);
    const active = useRef(null);
    const writing = useRef(false);
    const [state, setState] = useState({});
    useLayoutEffect(() => {
        if (direct) void loadQuote(project, row, active, setState, true);
        return () => active.current?.abort();
    }, [project, row.runId, row.sourceSha256, direct]);
    const running = !!state.job && ACTIVE.includes(state.job.status);
    const gap = state.coverageGap || (state.job?.task?.phase === "analysis_coverage_gap" ? state.job.task : null);
    const offer = state.reuse?.missingQuote;
    const start = (mode = "regular") => {
        if (writing.current || running) return;
        writing.current = true;
        void runAnalysis(project, row, state, active, setState, mode).finally(() => { writing.current = false; });
    };
    const copy = () => {
        const signal = active.current?.signal;
        const notice = (message) => { if (!signal?.aborted) setState((value) => ({...value, notice: message})); };
        void client.copyText(state.command, () => notice("已复制分析命令。"), () => notice("无法自动复制，请手动选中下方命令复制。"));
    };
    const model=row.analysisModel||state.task?.configuration?.analysis?.model||state.coverageGap?.configuration?.analysis?.model||state.job?.task?.configuration?.analysis?.model;
    return html`<div class="analysis-summary">
        ${model && html`<${AnalysisModel} project=${project} rows=${[{...row,id:row.runId,analysisModel:model}]}
            disabled=${running||state.checking||state.busy} onChange=${onModel}
            onBusy=${flag=>{setSwitching(flag);setState(old=>({...old,consent:false,missingConsent:false}));}}/>`}
        ${!switching && html`
        <button type="button" class="btn ghost" disabled=${!!state.checking || !!state.busy} onClick=${() => void loadQuote(project, row, active, setState, direct)}>${direct ? "刷新分析状态" : "分析素材"}</button>
        ${state.checking ? html`<p role="status">正在核对分析任务…</p>` : null}
        ${state.error ? html`<p role="alert">${state.error}</p>` : null}
        ${!state.job && state.task?.analysisIssue && html`<p class="hint">${state.task.analysisIssue}</p>`}
        ${state.previousFailure && !state.job && html`<p class="hint">上次分析未完成。已保存的进度和费用仍可核对，再次启动前需要重新确认。</p>`}
        ${state.done && state.task && html`<strong>${state.task.eventCount} 个画面事件 · ${state.task.transcriptCount} 段语音</strong>
            ${state.cost?.remoteRequests===0 && html`<p>${state.task.copiedAnalysis?"已复制其他项目的分析结果，原片和画面记录保存在当前项目。":"已在本机完成。"}没有新增云端请求。</p>`}`}
        ${!state.job && html`<${AnalysisCost} cost=${state.cost} />`}
        ${!state.reuse?.eligible && !state.reuse?.missing && !state.checkingReuse && !state.task?.copiedAnalysis && html`<${PriceDetails} pricing=${state.job ? state.job.task?.pricing : state.task?.pricing} />`}
        ${direct && html`<${DetailCostHistory} costs=${costs} key=${`${project}:${row.runId}`} project=${project} runId=${row.runId} />`}
        ${gap && html`<${CoverageGap} project=${project} row=${row} task=${gap} onDone=${onDone} />`}
        ${state.done && onDone ? html`<p role="status">画面已分析。回到素材页，点「去剪辑」。</p><button type="button" class="btn" onClick=${() => onDone(state.done)}>回到这段素材</button>` : null}
        ${state.job ? html`<${AnalysisStatus} job=${state.job} onDone=${onDone} onCancel=${() => void stopAnalysis(project, state.job, active, setState)} />` : null}
        ${state.checkingReuse && html`<p class="hint" role="status">正在查找这段录像的分析记录…</p>`}
        ${state.reuse && (state.reuse.eligible ? html`<div>
            <p class="hint">这 ${state.reuse.windows} 段都分析过了。直接用本机结果，不发图、不收费。</p>
            <button type="button" class="btn" disabled=${!!state.busy || running} onClick=${() => start("reuse")}>复用已有分析</button>
        </div>` : html`<p class="hint">${state.reuse.message || "暂无可用于整段分析的本地缓存。"}</p>`)}
        ${state.reuse?.missing && html`<${MissingWindows} key=${state.reuse.missing.evidenceSha256} report=${state.reuse.missing} />`}
        ${state.reuse?.missing && (offer && state.cap ? html`<div>
            <p class="hint">只向 ${state.model} 发送上面列出的片段，每段发一次。相邻片段的重叠画面会重复发送。</p>
            <label class="check"><input type="checkbox" checked=${!!state.missingConsent} disabled=${!!state.busy || running}
                onChange=${event => setState(value => ({...value, missingConsent: event.currentTarget.checked}))} />同意发送待补片段的采样图，最高 ¥${offer.maxCostCny}。</label>
            <button type="button" class="btn" disabled=${!state.missingConsent || !!state.busy || running}
                onClick=${() => start("missing")}>只分析缺少的 ${state.reuse.missing.windows.length} 段</button>
        </div>` : html`<p class="hint">暂时无法只补这几段。请先查看上次分析的费用记录。</p>`)}
        ${state.cap && !state.checkingReuse && !state.reuse?.missing && !state.reuse?.eligible && !state.done && !analysisJumpRun(state.job) ? html`<div>
            <p class="hint">同组里能核对的画面会保留。遇到无效记录会跳过，最后列出缺少的片段。</p>
            ${state.recovery ? html`<p class="hint">已分析 ${state.recovery.completedStageIds.length} 段，跳过 ${state.recovery.rejectedStageIds.length} 段。继续分析会发送剩下 ${state.recovery.remainingWindows} 段的 ${state.recovery.remainingFrames} 张采样图，含与上次重叠的画面。</p>
                <p class="hint">这段录像累计费用上限 ¥${state.cap}，当前剩余预算 ¥${state.recovery.remainingCny}。已分析的内容会保留，补齐后才能搜索整段录像。</p>` : html`
            <p class="hint">本次分 ${state.windows} 段，上传 ${state.frames} 张采样图，费用上限 ¥${state.cap}。</p>
            <p class="hint">分析完就可以按内容搜片段，或让工作台自动剪片。</p>`}
            <label class="check"><input type="checkbox" aria-label="同意本次内容分析费用" checked=${!!state.consent} disabled=${!!state.busy || running}
                onChange=${(event) => setState((value) => ({...value, consent: event.currentTarget.checked}))} />${state.recovery ? "同意发送剩余采样图（含重复画面），并确认累计费用上限。" : "同意发送采样图，并确认费用上限。"}</label>
            <button type="button" class="btn" disabled=${!state.consent || !!state.busy || running} onClick=${() => start()}>${state.recovery ? `确认接续（累计上限 ¥${state.cap}）` : `确认分析（最高 ¥${state.cap}）`}</button>
            ${state.command && html`<details><summary>命令行备用方式</summary><button type="button" class="btn ghost" onClick=${copy}>复制分析命令</button>
            <textarea class="input" aria-label="分析命令（PowerShell）" readonly rows="5" value=${state.command}></textarea></details>`}
            ${state.notice ? html`<p role="status">${state.notice}</p>` : null}
        </div>` : null}
        `}
    </div>`;
}
