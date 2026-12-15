import {h} from "../vendor/preact.module.js";
import {useEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {analysisQuoteTotal} from "./analysis_flow.js";
import {AnalysisCost, AnalysisHandoff, selectedQuote} from "./analysis.js";

const html = htm.bind(h);
const MAX = 20;
const ACTIVE = ["queued", "running", "cancelling"];
const LABELS = {queued: "等待", running: "分析中", cancelling: "正在停止", finished: "已完成", failed: "失败", cancelled: "已停止", skipped: "未发送", interrupted: "已中断", unknown: "状态未知"};
const endpoint = "/api/analyze-batch";

function verifyBatch(batch, project) {
    if (batch?.schemaVersion !== "analysis-batch-v1" || batch.project !== project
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

function BatchProgress({batch, names, onResult, onStop, onInspect}) {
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
        ${batch.externalActive ? html`<p class="hint">另一个工作台仍在运行此批次，请回原窗口查看或手动刷新批次记录。</p>`
            : unknown > 0 && html`<p class="hint">中断时正在分析的录像可能已产生费用，请先核对原任务和账本。</p>`}
        ${!batch.externalActive && failed > 0 && html`<p class="hint">${batch.status === "cancelling" ? "正在停止批次，结束后可查看接续选项。"
            : active ? "正在继续其他已确认的录像。批次结束后可处理失败项。"
            : "失败项保留已存的进度和费用。点「查看接续选项」核对下一步。"}</p>`}
        <ol class="analysis-batch-list">${batch.items.map(row => html`<li key=${row.runId}>
            <strong title=${row.runId}>${names.get(row.runId) || row.runId}</strong>
            <span class="badge">${LABELS[row.status] || row.status}</span>
            ${row.phaseLabel && html`<p class="hint">当前任务 · ${row.phaseLabel}${Number.isSafeInteger(row.progress?.plannedWindows) ? ` · 已完成 ${row.progress.completedVisionWindows} / ${row.progress.plannedWindows} 个窗口` : ""}</p>`}
            <${AnalysisCost} cost=${row.cost} />
            ${row.error?.message && html`<p class="hint">${row.error.message}</p>`}
            ${row.unavailable && html`<p class="hint">原录像或配置已变化，无法打开原任务。</p>`}
            ${!row.unavailable && row.result?.status === "completed" && row.result.runId === row.runId
                && html`<button class="btn ghost" type="button" title="打开这一段的分析结果" onClick=${() => onResult(row.runId)}>查看结果</button>`}
            ${!batch.externalActive && !row.unavailable && names.has(row.runId) && ["failed", "cancelled", "skipped", "unknown"].includes(row.status) && html`<button class="btn ghost" type="button"
                disabled=${active} onClick=${() => onInspect(row.runId)}>${row.status === "unknown" ? "核对原任务" : "查看接续选项"}</button>`}
        </li>`)}</ol>
        ${active && !batch.externalActive && html`<button class="btn ghost" type="button"
            disabled=${batch.cancellationRequested} title="停止当前任务和后续排队任务" onClick=${onStop}>停止批量分析</button>`}
    </section>`;
}

export function BatchAnalysis({project, runs, onClose, onResult}) {
    const [selected, select] = useState([]);
    const [quote, setQuote] = useState(null);
    const [excluded, setExcluded] = useState([]);
    const [inspectId, setInspectId] = useState(null);
    const [consent, setConsent] = useState(false);
    const [busy, setBusy] = useState(true);
    const [error, setError] = useState("");
    const [pollError, setPollError] = useState("");
    const [batch, setBatch] = useState(null);
    const dialog = useRef(null);
    useEffect(() => { dialog.current?.showModal(); }, []);
    useEffect(() => {
        const controller = new AbortController();
        readBatch(project, controller.signal).then(setBatch).catch(reason => {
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

    const candidates = runs.filter(row => row.preparedPreview && !row.completedEligible);
    const inspected = runs.find(row => row.id === inspectId);
    const names = runLabels(runs);
    const total = quote ? analysisQuoteTotal(quote.map(row => row.cap)) : "";
    const stale = quote?.some(item => item.project !== project || !candidates.some(run =>
        run.id === item.runId && run.sourceSha256 === item.sourceSha256 && run.sourceName === item.sourceName));
    useEffect(() => {
        if (!stale) return;
        setConsent(false); setQuote(null); select([]);
        setError("所选素材已变化，请重新选择并核对费用。");
    }, [stale]);
    const toggle = id => {
        setError(""); setQuote(null); setExcluded([]); setConsent(false);
        select(old => old.includes(id) ? old.filter(item => item !== id) : old.length < MAX ? [...old, id] : old);
    };
    const review = async () => {
        setBusy(true); setError(""); setExcluded([]); setConsent(false);
        try {
            const checked = await Promise.allSettled(selected.map(async id => {
                const run = candidates.find(row => row.id === id);
                if (!run) throw Error("所选素材已更新，请重新勾选。");
                const task = await client.api("/api/tasks", {project, run: id, limit: 1});
                const result = selectedQuote(task, project, {...run, runId: id});
                if (!result.cap) throw Error("这段录像已经完成分析。");
                const quoteSha256 = task.tasks[0].batchQuoteSha256;
                if (typeof quoteSha256 !== "string" || !/^[a-f0-9]{64}$/.test(quoteSha256)) {
                    throw Error("缺少有效的报价摘要，请刷新工作台并重新核对。");
                }
                const config = task.tasks[0].configuration.analysis;
                return {project, runId:id, sourceName:run.sourceName, label:names.get(id),
                    sourceSha256:run.sourceSha256, language:config?.asr_language, quoteSha256, ...result};
            }));
            setExcluded(checked.flatMap((row, index) => row.status === "rejected"
                ? [{runId: selected[index], message: row.reason.message}] : []));
            const eligible = checked.flatMap(row => row.status === "fulfilled" ? [row.value] : []);
            if (eligible.length) setQuote(eligible);
        } catch (reason) { setError(reason.message); }
        finally { setBusy(false); }
    };
    const start = async () => {
        if (busy || stale || !quote || !consent) return;
        setBusy(true); setError(""); setConsent(false);
        try {
            const items = quote.map(row => ({runId: row.runId, confirmedMaxCny: row.cap, quoteSha256:row.quoteSha256}));
            setBatch(verifyBatch(await client.api(endpoint, {}, {body: {project, items, consent: true}}), project));
            setQuote(null); setExcluded([]);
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
            setExcluded([]); select([]); setQuote(null); setConsent(false); setPollError("");
        }
        catch (reason) { setError(reason.message); }
        finally { setBusy(false); }
    };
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
        ${inspected ? html`<section aria-label="单条录像的分析接续">
            <button class="btn ghost" type="button" onClick=${() => setInspectId(null)}>返回批量分析</button>
            <h3 title=${inspected.id}>${names.get(inspected.id)}</h3>
            <${AnalysisHandoff} key=${inspected.id} project=${project} direct=${true} onDone=${onResult}
                row=${{runId: inspected.id, sourceSha256: inspected.sourceSha256, sourceName: inspected.sourceName}} />
        </section>` : html`${excluded.length > 0 && html`<section aria-label="未纳入本批的录像">
            <p>以下录像未纳入本次确认，其他可分析的录像可继续。</p>
            <ul class="analysis-batch-list">${excluded.map(row => html`<li key=${row.runId}>
                <strong title=${row.runId}>${names.get(row.runId) || row.runId}</strong><p class="hint">${row.message}</p>
                ${names.has(row.runId) && html`<button class="btn ghost" type="button" disabled=${busy} onClick=${() => setInspectId(row.runId)}>查看分析状态</button>`}
            </li>`)}</ul>
        </section>`}
        ${batch ? html`<${BatchProgress} batch=${batch} names=${names} onResult=${onResult} onStop=${stop} onInspect=${setInspectId} />
            ${(batch.externalActive || !ACTIVE.includes(batch.status)) && html`<div class="actions-row">
                ${batch.olderBatchId && html`<button class="btn ghost" type="button" disabled=${busy} onClick=${() => refresh(batch.olderBatchId)}>上一批</button>`}
                ${batch.newerBatchId && html`<button class="btn ghost" type="button" disabled=${busy} onClick=${() => refresh(batch.newerBatchId)}>下一批记录</button>`}
                <button class="btn ghost" type="button" disabled=${busy} onClick=${() => refresh(batch.batchId)}>刷新批次记录</button>
                ${!batch.externalActive && html`<button class="btn ghost" type="button" disabled=${busy} onClick=${() => { setBatch(null); select([]); setError(""); }}>选择下一批</button>`}
            </div>`}`
            : quote ? html`<p>按下列顺序逐条分析。每条按时间窗口上传抽帧，合计最高 ¥${total}，按实际使用记账。单条失败不重发，其他已确认的录像继续。</p>
                <ol class="analysis-batch-list">${quote.map(row => html`<li key=${row.runId}><strong title=${row.runId}>${row.label}</strong>
                    <span class="hint">${row.windows} 窗 · ${row.frames} 张抽帧 · 本条已保存上限 ¥${row.cap} · 素材 ${row.sourceSha256.slice(0, 10)}${row.language ? " · 语音 " + row.language : ""}</span></li>`)}</ol>
                <label class="check"><input type="checkbox" checked=${consent} disabled=${busy || stale} onChange=${event => setConsent(event.currentTarget.checked)} />同意分析以上素材，确认合计最高 ¥${total}</label>
                <div class="actions-row"><button class="btn" type="button" disabled=${busy || stale || !consent} onClick=${start}>开始批量分析</button>
                    <button class="btn ghost" type="button" disabled=${busy} onClick=${() => { setQuote(null); setExcluded([]); setConsent(false); }}>返回选择</button></div>`
                : html`<p>勾选待分析的录像，每批最多 ${MAX} 段。</p>
                    ${candidates.length > 1 && html`<p><button class="btn ghost" type="button" disabled=${busy}
                        onClick=${() => { select(candidates.slice(0, MAX).map(row => row.id)); setExcluded([]); setError(""); }}>${candidates.length <= MAX ? "全选待分析" : `选择前 ${MAX} 段`}</button></p>`}
                    <ul class="analysis-batch-list">${candidates.map(row => html`<li key=${row.id}><label class="check" title=${row.id}>
                        <input type="checkbox" checked=${selected.includes(row.id)} disabled=${busy || selected.length >= MAX && !selected.includes(row.id)}
                            onChange=${() => toggle(row.id)} />${names.get(row.id)}</label></li>`)}</ul>
                    ${!candidates.length && !busy && html`<p class="hint">当前项目没有待分析素材。</p>`}
                    <div class="actions-row"><button class="btn" type="button" disabled=${busy || !selected.length} onClick=${review}>核对所选素材（${selected.length}）</button></div>`}`}
    </dialog>`;
}
