import {h} from "../vendor/preact.module.js";
import {useEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {pendingRecordings} from "./recordings.js";
import {analysisQuoteTotal} from "./analysis_flow.js";
import {PriceDetails, AnalysisCost, AnalysisHandoff, AnalysisModel, MissingWindows, checkedReuse, selectedQuote} from "./analysis.js";

const html = htm.bind(h);
const MAX = 20;
const ACTIVE = ["queued", "running", "cancelling"];
const LABELS = {queued: "等待", running: "分析中", cancelling: "正在停止", finished: "已完成", failed: "失败", cancelled: "已停止", skipped: "未发送", interrupted: "已中断", unknown: "状态未知"};
const endpoint = "/api/analyze-batch";

function verifyBatch(batch, project) {
    if (!["analysis-batch-v1", "analysis-batch-v2"].includes(batch?.schemaVersion) || batch.project !== project
        || !/^[a-f0-9]{32}$/.test(batch.batchId) || !Array.isArray(batch.items)
        || !Object.hasOwn(LABELS, batch.status)) throw Error("返回的批次与当前项目不符。");
    return batch;
}

async function readBatch(project, signal, id) {
    try {
        const batch = verifyBatch(await client.api(endpoint, {project, batch: id}, {signal}), project);
        if (id && batch.batchId !== id) throw Error("返回的批次与原批次不符。");
        return batch;
    }
    catch (error) { if (error.status !== 404 || id) throw error; return null; }
}

// The same file can have several prepared runs, even at the same price.
function runLabels(runs) {
    const counts = new Map(), tails = new Map();
    for (const row of runs) {
        counts.set(row.sourceName, (counts.get(row.sourceName) || 0) + 1);
        const tail = row.id.slice(-8);
        tails.set(tail, (tails.get(tail) || 0) + 1);
    }
    return new Map(runs.map(row => {
        const tail = row.id.slice(-8);
        const tag = tails.get(tail) === 1 ? tail : row.id;
        return [row.id, counts.get(row.sourceName) > 1 ? row.sourceName + " · 任务 " + tag : row.sourceName];
    }));
}

function BatchProgress({batch, names, onResult, onStop, onInspect, onHistory}) {
    const done = batch.items.filter(row => row.status === "finished").length;
    const failed = batch.items.filter(row => row.status === "failed").length;
    const stopped = batch.items.filter(row => ["cancelled", "skipped"].includes(row.status)).length;
    const unknown = batch.items.filter(row => row.status === "unknown").length;
    const pending = batch.items.filter(row => ACTIVE.includes(row.status)).length;
    const active = ACTIVE.includes(batch.status);
    const label = batch.externalActive ? "其他窗口正在处理" : batch.status === "finished" && done < batch.items.length ? (done ? "部分完成" : "没有录像完成") : LABELS[batch.status];
    return html`<section aria-label="批量分析进度">
        <p role="status">批次：${label} · ${done} / ${batch.items.length} 段完成${failed ? ` · ${failed} 段失败` : ""}${stopped ? ` · ${stopped} 段停止或未发送` : ""}${unknown ? ` · ${unknown} 段状态未知` : ""}${pending ? ` · ${pending} 段处理中或排队` : ""}</p>
        ${batch.createdAt && html`<p class="hint">创建于 ${new Date(batch.createdAt).toLocaleString("zh-CN")}</p>`}
        ${batch.restored && html`<p class="hint">已恢复批次记录，不会自动重发。下方列出原批次结果和原任务当前进度、累计费用。</p>`}
        ${batch.storageError && html`<p role="alert">${batch.storageError}</p>`}
        ${batch.continuationUnavailable && html`<p class="hint">较新的批次记录无法核对，仍可查看旧结果，暂不从这里接续。</p>`}
        ${batch.externalActive ? html`<p class="hint">另一个工作台仍在运行此批次，请回原窗口查看或手动刷新批次记录。</p>`
            : unknown > 0 && html`<p class="hint">中断时正在分析的录像可能已产生费用，请先核对原任务和账本。</p>`}
        ${!batch.externalActive && failed > 0 && html`<p class="hint">${batch.status === "cancelling" ? "正在停止批次，结束后可查看接续选项。"
            : active ? "正在继续其他已确认的录像。批次结束后可处理失败项。"
            : "失败项保留已存的进度和费用。点「查看接续选项」核对下一步。"}</p>`}
        <ol class="analysis-batch-list">${batch.items.map(row => html`<li key=${row.runId}>
            <strong title=${row.runId}>${names.get(row.runId) || row.runId}</strong>
            <span class="badge">${LABELS[row.status] || row.status}</span>
            ${row.mode === "missing" && html`<p class="hint">只分析缺少的片段 · 本次上限 ¥${row.confirmedMaxCny}</p>`}
            ${row.phaseLabel && html`<p class="hint">当前任务 · ${row.phaseLabel}${Number.isSafeInteger(row.progress?.plannedWindows) ? ` · 已分析 ${row.progress.completedVisionWindows} / ${row.progress.plannedWindows} 段` : ""}</p>`}
            ${Number.isSafeInteger(row.eventCount) && html`<p>${row.eventCount} 个画面事件 · ${row.transcriptCount} 段语音</p>`}
            <${AnalysisCost} cost=${row.cost} />
            ${row.cost?.remoteRequests>0 && html`<${PriceDetails} pricing=${row.pricing} />`}
            ${(row.analysisIssue||row.error?.message) && html`<p class="hint">${row.analysisIssue||row.error.message}</p>`}
            ${row.unavailable && html`<p class="hint">原录像或配置已变化，无法打开原任务。</p>`}
            ${row.recoveredResult && html`<p class="hint">原任务已有可核对的本机结果，无需重发。</p>`}
            ${row.continuedBatchId && html`<button class="btn ghost" type="button"
                onClick=${() => onHistory(row.continuedBatchId)}>查看已转入的续批</button>`}
            ${!row.unavailable && row.result?.status === "completed" && row.result.runId === row.runId
                && html`<button class="btn ghost" type="button" title="打开这一段的分析结果" onClick=${() => onResult(row.runId)}>查看结果</button>`}
            ${!batch.externalActive && !row.unavailable && !row.continuedBatchId && names.has(row.runId) && ["failed", "cancelled", "skipped", "unknown"].includes(row.status) && html`<button class="btn ghost" type="button"
                disabled=${active} onClick=${() => onInspect(row.runId)}>${row.status === "unknown" ? "核对原任务" : "查看接续选项"}</button>`}
        </li>`)}</ol>
        ${active && !batch.externalActive && html`<button class="btn ghost" type="button"
            disabled=${batch.cancellationRequested} title="停止当前任务和后续排队任务" onClick=${onStop}>停止批量分析</button>`}
    </section>`;
}

// A quote for the entire recording never doubles as consent for missing windows.
async function reuseRoute(project, row, task, signal) {
    const requests = task.cost?.remoteRequests;
    if (!Number.isSafeInteger(requests) || requests < 0) throw Error("无法核对历史请求，请查看原任务。");
    if (requests > 0) return null; // Existing continuation, not a fresh local-reuse target.
    try {
        const answer = await client.api("/api/analyze-reuse", {project, run:row.runId}, {signal});
        const windows = task.progress.plannedWindows;
        const reuse = checkedReuse(answer, project, row, windows, task);
        if (reuse.windows !== windows) throw Error("计划窗口数与当前任务不符。");
        if (reuse.eligible) return {message: `全部 ${windows} 段都已分析，可以直接用，不用再付费。`, action:"打开本机复用"};
        if (reuse.missingQuote) return {
            cap: reuse.missingQuote.maxCostCny,
            missingQuoteSha256: reuse.missingQuote.quoteSha256,
            windows: reuse.missing.windows.length, frames: reuse.missing.frameUses, missing: reuse.missing
        };
        if (reuse.missing) return {message:`部分命中（${reuse.missing.matchedWindows}/${windows} 窗），未获可提交报价，不计入本批费用。`,
            missing:reuse.missing, action:"查看待补片段"};
        // Earlier servers may omit both the count and mixed-hit detail. Don't guess from prose.
        if (reuse.matchedWindows !== 0) throw Error("未返回明确的命中数，请刷新工作台。");
        return null;
    } catch (reason) {
        throw Error(`无法核对本机复用，本次不纳入付费确认。${reason.message}`);
    }
}

export function BatchAnalysis({project, runs:initialRuns, all, onClose, onResult}) {
    const [updated,setUpdated]=useState(null), [notice,setNotice]=useState("");
    const runs=updated||initialRuns;
    const [selected, select] = useState([]);
    const [continuing, setContinuing] = useState(null);
    const [quote, setQuote] = useState(null);
    const [excluded, setExcluded] = useState([]);
    const [inspectId, setInspectId] = useState(null);
    const [consent, setConsent] = useState(false);
    const [busy, setBusy] = useState(true);
    const [error, setError] = useState("");
    const [pollError, setPollError] = useState("");
    const [batch, setBatch] = useState(null);
    const dialog = useRef(null);
    const reviewing = useRef(null);
    useEffect(() => () => reviewing.current?.abort(), [project]);
    useEffect(() => { dialog.current?.showModal(); }, []);
    useEffect(() => {
        const controller = new AbortController();
        readBatch(project, controller.signal).then(async current=>{
            if (controller.signal.aborted) return;
            if (!all || current?.externalActive || ACTIVE.includes(current?.status)) { setBatch(current); return; }
            const ids=pendingRecordings(runs).slice(0,MAX).map(row=>row.id);
            select(ids);
            if (ids.length) await review(ids);
        }).catch(reason => {
            if (!controller.signal.aborted) setError(reason.message);
        }).finally(() => { if (!controller.signal.aborted) setBusy(false); });
        return () => controller.abort();
    }, [project]);
    useEffect(() => {
        if (!batch || batch.externalActive || !ACTIVE.includes(batch.status)) return;
        const controller = new AbortController();
        const timer = setTimeout(() => readBatch(project, controller.signal, batch.batchId)
            .then(next => {
                if (!controller.signal.aborted) { setPollError(""); setBatch(next); }
            }).catch(reason => {
                if (!controller.signal.aborted) { setPollError(reason.message); setBatch({...batch}); }
            }), 1200);
        return () => { clearTimeout(timer); controller.abort(); };
    }, [batch, project]);

    const candidates = runs.filter(row => row.preparedPreview && !row.completedEligible
        && (!continuing || continuing.ids.includes(row.id)));
    const bulk = continuing ? candidates : pendingRecordings(runs);
    const inspected = runs.find(row => row.id === inspectId);
    const names = runLabels(runs);
    const picked=candidates.filter(r=>selected.includes(r.id));
    const switchModels=(versions,list)=>{
        setConsent(false);setQuote(null);setExcluded([]);setContinuing(null);setUpdated(list);
        select(versions.filter(r=>!r.completedEligible).map(r=>r.id));
        const done=versions.filter(r=>r.completedEligible);
        setNotice(done.length?"已有分析，可以直接剪："+done.map(r=>r.sourceName).join("、"):"已切换模型，请重新核对费用。");
        setError("");
    };
    const total = quote ? analysisQuoteTotal(quote.map(row => row.cap)) : "";
    const stale = [...(quote || []), ...excluded].some(item => item.project !== project || !candidates.some(run =>
        run.id === item.runId && run.sourceSha256 === item.sourceSha256 && run.sourceName === item.sourceName));
    useEffect(() => {
        if (!stale) return;
        setConsent(false); setQuote(null); setExcluded([]); select([]);
        setError("所选素材已变化，请重新选择并核对费用。");
    }, [stale]);
    const toggle = id => {
        setError(""); setQuote(null); setExcluded([]); setConsent(false);
        const row=candidates.find(r=>r.id===id);
        const alternate=candidates.filter(other=>row.analysisModel && row.sourceSha256
            && other.sourceSha256===row.sourceSha256 && other.analysisModel!==row.analysisModel);
        select(old => old.includes(id) ? old.filter(item => item !== id)
            : [...old.filter(item=>!alternate.some(other=>other.id===item)),id].slice(0,MAX));
    };
    const review = async (ids) => {
        reviewing.current?.abort();
        const control = new AbortController();
        reviewing.current = control;
        const {signal} = control;
        setBusy(true); setError(""); setQuote(null); setExcluded([]); setConsent(false);
        try {
            const checked = await Promise.all(ids.map(async id => {
                const run = candidates.find(row => row.id === id);
                if (!run) throw Error("所选素材已更新，请重新勾选。");
                const row = {project, runId:id, sourceName:run.sourceName, label:names.get(id), sourceSha256:run.sourceSha256};
                try {
                    const document = await client.api("/api/tasks", {project, run: id, limit: 1}, {signal});
                    const result = selectedQuote(document, project, row);
                    if (!result.cap) throw Error("这段录像已经完成分析。");
                    const task = document.tasks[0];
                    row.pricing = task.pricing;
                    const route = await reuseRoute(project, row, task, signal);
                    if (route) return {...row, ...route};
                    const quoteSha256 = task.batchQuoteSha256;
                    if (typeof quoteSha256 !== "string" || !/^[a-f0-9]{64}$/.test(quoteSha256)) {
                        throw Error("缺少有效的报价摘要，请刷新工作台并重新核对。");
                    }
                    return {...row, language:task.configuration.analysis?.asr_language, quoteSha256, ...result};
                } catch (reason) {
                    return {...row, message:reason.message || "无法核对这段录像，请刷新后重试。"};
                }
            }));
            if (signal.aborted) return;
            setExcluded(checked.filter(row => !row.cap));
            const eligible = checked.filter(row => row.cap);
            if (eligible.length) setQuote(eligible);
        } catch (reason) { if (!signal.aborted) setError(reason.message); }
        finally { if (!signal.aborted) setBusy(false); }
    };
    const inspect = id => {
        // The single-recording card refreshes and may change the same task independently.
        setConsent(false); setQuote(null); setExcluded([]); setError(""); setInspectId(id);
    };
    const start = async () => {
        if (busy || stale || !quote || !consent) return;
        setBusy(true); setError(""); setConsent(false);
        try {
            const items = quote.map(row => ({runId: row.runId, confirmedMaxCny: row.cap,
                ...(row.missingQuoteSha256 ? {missingQuoteSha256: row.missingQuoteSha256} : {quoteSha256: row.quoteSha256})}));
            const body = {project, items, consent: true, ...(continuing ? {resumesBatchId: continuing.id} : {})};
            setBatch(verifyBatch(await client.api(endpoint, {}, {body}), project));
            setContinuing(null); setQuote(null); setExcluded([]);
        } catch (reason) {
            // A stale review is not a new authorization. Never fetch and resubmit
            // a replacement quote, even when the displayed price is unchanged.
            if (reason.status === 400 || reason.status === 409) {
                setQuote(null); setExcluded([]);
            }
            setError(reason.message);
        }
        finally { setBusy(false); }
    };
    const refresh = async id => {
        setBusy(true); setError("");
        try {
            setBatch(await readBatch(project, undefined, id));
            setContinuing(null); setExcluded([]); select([]); setQuote(null); setConsent(false); setPollError("");
        }
        catch (reason) { setError(reason.message); }
        finally { setBusy(false); }
    };
    const untouched = batch?.items.filter(row => row.canRequote && names.has(row.runId)).map(row => row.runId) || [];
    const continueBatch = () => {
        setContinuing({id: batch.batchId, ids: untouched});
        setBatch(null); select(untouched);
        void review(untouched);
    };
    const reviewOrder = continuing ? continuing.ids.filter(id => selected.includes(id)) : selected;
    const stop = async () => {
        try {
            setBatch(verifyBatch(await client.api(endpoint + "-cancel", {}, {body: {project, batch: batch.batchId}}), project));
            setPollError("");
        }
        catch (reason) { setError(reason.message); }
    };
    return html`<dialog class="project-dialog batch-analysis-dialog" aria-label="批量分析" ref=${dialog}
        onCancel=${event => { event.preventDefault(); if (!busy) onClose(); }}>
        <header class="entitlement-head"><h2>批量分析</h2><span class="spacer"></span>
            <button class="btn ghost" type="button" disabled=${busy} title="关掉窗口后批次继续" onClick=${onClose}>关闭</button>
        </header>
        ${error && html`<p role="alert">${error}</p>`}
        ${pollError && html`<p role="alert">暂时无法刷新批量分析进度，正在重试。${pollError}</p>`}
        ${continuing && html`<p class="hint">以下录像上次还没发送。确认费用后继续分析。
            <button class="btn ghost" type="button" disabled=${busy} onClick=${() => refresh(continuing.id)}>返回原批次记录</button></p>`}
        ${batch?.resumesBatchId && html`<button class="btn ghost" type="button" disabled=${busy}
            onClick=${() => refresh(batch.resumesBatchId)}>查看原批次</button>`}
        ${inspected ? html`<section aria-label="单条录像的分析接续">
            <button class="btn ghost" type="button" onClick=${() => setInspectId(null)}>返回批量分析</button>
            <h3 title=${inspected.id}>${names.get(inspected.id)}</h3>
            <${AnalysisHandoff} key=${inspected.id} project=${project} direct=${true} onDone=${onResult}
                row=${{runId: inspected.id, analysisModel:inspected.analysisModel, sourceSha256: inspected.sourceSha256, sourceName: inspected.sourceName}} />
        </section>` : html`
        ${!batch && candidates.some(r=>r.analysisModel) && html`<${AnalysisModel} project=${project}
            rows=${picked} disabled=${busy} onChange=${switchModels}
            onBusy=${v=>{setBusy(v);setConsent(false);}} />`}
        ${!batch && notice && html`<p role="status">${notice}</p>`}
        ${excluded.length > 0 && html`<section aria-label="未纳入本批的录像">
            <p>这些录像先跳过。其余录像可以继续分析。</p>
            <ul class="analysis-batch-list">${excluded.map(row => html`<li key=${row.runId}>
                <strong title=${row.runId}>${names.get(row.runId) || row.runId}</strong><p class="hint">${row.message}</p>
                ${row.missing && html`<${MissingWindows} report=${row.missing} />`}
                ${names.has(row.runId) && html`<button class="btn ghost" type="button" disabled=${busy || stale} onClick=${() => inspect(row.runId)}>${row.action || "查看分析状态"}</button>`}
            </li>`)}</ul>
        </section>`}
        ${batch && ACTIVE.includes(batch.status) && html`<p class="hint">关闭窗口后继续分析。回到「素材」点「批量分析」看进度。</p>`}
        ${batch ? html`<${BatchProgress} batch=${batch} names=${names} onResult=${onResult} onStop=${stop} onInspect=${setInspectId} onHistory=${refresh} />
            ${(batch.externalActive || !ACTIVE.includes(batch.status)) && html`<div class="actions-row">
                ${batch.olderBatchId && html`<button class="btn ghost" type="button" disabled=${busy} onClick=${() => refresh(batch.olderBatchId)}>上一批</button>`}
                ${batch.newerBatchId && html`<button class="btn ghost" type="button" disabled=${busy} onClick=${() => refresh(batch.newerBatchId)}>下一批记录</button>`}
                <button class="btn ghost" type="button" disabled=${busy} onClick=${() => refresh(batch.batchId)}>刷新批次记录</button>
                ${!batch.externalActive && untouched.length > 0 && html`<button class="btn ghost" type="button"
                    disabled=${busy} onClick=${continueBatch}>重新核价接续未发送录像</button>`}
                ${!batch.externalActive && html`<button class="btn ghost" type="button" disabled=${busy} onClick=${() => { setBatch(null); select([]); setError(""); }}>选择下一批</button>`}
            </div>`}`
            : quote ? html`<p>将分析 ${quote.length} 段，合计最高 ¥${total}。只发送采样图。单段记录无效时会跳过并继续，最后列出缺少的片段。</p>
                ${all && candidates.length>MAX && html`<p>一次最多分析 ${MAX} 段。剩下的录像可以下一批再选。</p>`}
                <ol class="analysis-batch-list">${quote.map(row => html`<li key=${row.runId}><strong title=${row.runId}>${row.label}</strong>
                    <p class="hint">${row.missing ? "只补 " : "分成 "}${row.windows} 段 · 发送 ${row.frames} 张采样图 · 最高 ¥${row.cap}</p>
                    ${!row.missing && html`<${PriceDetails} pricing=${row.pricing} />`}
                    ${row.missing && html`<${MissingWindows} report=${row.missing} />`}</li>`)}</ol>
                <label class="check"><input type="checkbox" checked=${consent} disabled=${busy || stale} onChange=${event => setConsent(event.currentTarget.checked)} />同意分析以上素材，确认合计最高 ¥${total}</label>
                <div class="actions-row"><button class="btn" type="button" disabled=${busy || stale || !consent} onClick=${start}>开始批量分析</button>
                    <button class="btn ghost" type="button" disabled=${busy} onClick=${() => { setQuote(null); setExcluded([]); setConsent(false); }}>返回选择</button></div>`
                : html`<p>勾选待分析的录像，每批最多 ${MAX} 段。</p>
                    ${bulk.length > 1 && html`<p><button class="btn ghost" type="button" disabled=${busy}
                        onClick=${() => { select(bulk.slice(0, MAX).map(row => row.id)); setExcluded([]); setError(""); }}>${bulk.length <= MAX ? "全选待分析" : `选择前 ${MAX} 段`}</button></p>`}
                    <ul class="analysis-batch-list">${candidates.map(row => html`<li key=${row.id}><label class="check" title=${row.id}>
                        <input type="checkbox" checked=${selected.includes(row.id)} disabled=${busy || selected.length >= MAX && !selected.includes(row.id)}
                            onChange=${() => toggle(row.id)} />${names.get(row.id)}${row.analysisModel?" · "+row.analysisModel:""}</label></li>`)}</ul>
                    ${!candidates.length && !busy && html`<p class="hint">当前项目没有待分析素材。</p>`}
                    <div class="actions-row"><button class="btn" type="button" disabled=${busy || !selected.length} onClick=${() => review(reviewOrder)}>核对所选素材（${selected.length}）</button></div>`}`}
    </dialog>`;
}
