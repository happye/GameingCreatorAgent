import {h} from "../vendor/preact.module.js";
import {useEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {AnalysisCost, selectedQuote} from "./analysis.js";

const html = htm.bind(h);
const MAX = 20;
const ACTIVE = ["queued", "running", "cancelling"];
const LABELS = {queued: "等待", running: "分析中", cancelling: "正在停止", finished: "已完成", failed: "失败", cancelled: "已停止", skipped: "未发送"};
const endpoint = "/api/analyze-batch";

function verifyBatch(batch, project) {
    if (batch?.schemaVersion !== "analysis-batch-v1" || batch.project !== project
        || !/^[a-f0-9]{32}$/.test(batch.batchId) || !Array.isArray(batch.items)
        || !Object.hasOwn(LABELS, batch.status)) throw Error("返回的批次与当前项目不符。");
    return batch;
}

async function readBatch(project, signal, id) {
    try { return verifyBatch(await client.api(endpoint, {project, batch: id}, {signal}), project); }
    catch (error) { if (error.status !== 404 || id) throw error; return null; }
}

function BatchProgress({batch, names, onResult, onStop}) {
    return html`<section aria-label="批量分析进度">
        <p role="status">批次：${LABELS[batch.status]} · ${batch.items.filter(row => row.status === "finished").length} / ${batch.items.length} 段完成</p>
        <ol class="analysis-batch-list">${batch.items.map(row => html`<li key=${row.runId}>
            <strong>${names.get(row.runId) || row.runId}</strong>
            <span class="badge">${LABELS[row.status] || row.status}</span>
            <${AnalysisCost} cost=${row.cost} />
            ${row.error?.message && html`<p class="hint">${row.error.message}</p>`}
            ${row.result?.status === "completed" && row.result.runId === row.runId
                && html`<button class="btn ghost" type="button" title="打开这一段的分析结果" onClick=${() => onResult(row.runId)}>查看结果</button>`}
        </li>`)}</ol>
        ${ACTIVE.includes(batch.status) && html`<button class="btn ghost" type="button"
            disabled=${batch.cancellationRequested} title="停止当前任务和后续排队任务" onClick=${onStop}>停止批量分析</button>`}
    </section>`;
}

export function BatchAnalysis({project, runs, onClose, onResult}) {
    const [selected, select] = useState([]);
    const [quote, setQuote] = useState(null);
    const [consent, setConsent] = useState(false);
    const [busy, setBusy] = useState(true);
    const [error, setError] = useState("");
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
        if (!batch || !ACTIVE.includes(batch.status)) return;
        const controller = new AbortController();
        const timer = setTimeout(() => readBatch(project, controller.signal, batch.batchId)
            .then(setBatch).catch(reason => {
                if (!controller.signal.aborted) { setError(reason.message); setBatch({...batch}); }
            }), 1200);
        return () => { clearTimeout(timer); controller.abort(); };
    }, [batch, project]);

    const candidates = runs.filter(row => row.preparedPreview && !row.completedEligible);
    const names = new Map(runs.map(row => [row.id, row.sourceName]));
    const total = quote ? quote.reduce((sum, row) => sum + Math.ceil(Number(row.cap) * 100), 0) / 100 : 0;
    const toggle = id => {
        setError(""); setQuote(null); setConsent(false);
        select(old => old.includes(id) ? old.filter(item => item !== id) : old.length < MAX ? [...old, id] : old);
    };
    const review = async () => {
        setBusy(true); setError(""); setConsent(false);
        try {
            const rows = await Promise.all(selected.map(async id => {
                const run = candidates.find(row => row.id === id);
                if (!run) throw Error("所选素材已更新，请重新勾选。");
                const task = await client.api("/api/tasks", {project, run: id, limit: 1});
                try { return {runId: id, ...selectedQuote(task, project, {...run, runId: id})}; }
                catch (reason) { throw Error(run.sourceName + "：" + reason.message); }
            }));
            if (rows.some(row => !row.cap)) throw Error("有素材已经完成分析，请重新勾选。");
            setQuote(rows);
        } catch (reason) { setError(reason.message); }
        finally { setBusy(false); }
    };
    const start = async () => {
        if (busy || !quote || !consent) return;
        setBusy(true); setError(""); setConsent(false);
        try {
            const items = quote.map(row => ({runId: row.runId, confirmedMaxCny: row.cap}));
            setBatch(verifyBatch(await client.api(endpoint, {}, {body: {project, items, consent: true}}), project));
            setQuote(null);
        } catch (reason) { setError(reason.message); }
        finally { setBusy(false); }
    };
    const stop = async () => {
        try { setBatch(verifyBatch(await client.api(endpoint + "-cancel", {}, {body: {project, batch: batch.batchId}}), project)); }
        catch (reason) { setError(reason.message); }
    };
    return html`<dialog class="project-dialog batch-analysis-dialog" aria-label="批量分析" ref=${dialog}
        onCancel=${event => { event.preventDefault(); if (!busy) onClose(); }}>
        <header class="entitlement-head"><h2>批量分析</h2><span class="spacer"></span>
            <button class="btn ghost" type="button" disabled=${busy} title="关掉窗口后批次继续" onClick=${onClose}>关闭</button>
        </header>
        ${error && html`<p role="alert">${error}</p>`}
        ${batch ? html`<${BatchProgress} batch=${batch} names=${names} onResult=${onResult} onStop=${stop} />
            ${!ACTIVE.includes(batch.status) && html`<button class="btn ghost" type="button" onClick=${() => { setBatch(null); select([]); }}>选择下一批</button>`}`
            : quote ? html`<p>按下列顺序上传抽帧，合计最高 ¥${total.toLocaleString("zh-CN")}，按实际使用记账。</p>
                <ol class="analysis-batch-list">${quote.map(row => html`<li key=${row.runId}><strong>${names.get(row.runId)}</strong>
                    <span class="hint">${row.frames} 张抽帧 · 本条已保存上限 ¥${row.cap}</span></li>`)}</ol>
                <label class="check"><input type="checkbox" checked=${consent} disabled=${busy} onChange=${event => setConsent(event.currentTarget.checked)} />同意分析以上素材，确认合计最高 ¥${total.toLocaleString("zh-CN")}</label>
                <div class="actions-row"><button class="btn" type="button" disabled=${busy || !consent} onClick=${start}>开始批量分析</button>
                    <button class="btn ghost" type="button" disabled=${busy} onClick=${() => { setQuote(null); setConsent(false); }}>返回选择</button></div>`
                : html`<p>勾选待分析的录像，每批最多 ${MAX} 段。</p>
                    ${candidates.length > 1 && html`<p><button class="btn ghost" type="button" disabled=${busy}
                        onClick=${() => { select(candidates.slice(0, MAX).map(row => row.id)); setError(""); }}>${candidates.length <= MAX ? "全选待分析" : `选择前 ${MAX} 段`}</button></p>`}
                    <ul class="analysis-batch-list">${candidates.map(row => html`<li key=${row.id}><label class="check">
                        <input type="checkbox" checked=${selected.includes(row.id)} disabled=${busy || selected.length >= MAX && !selected.includes(row.id)}
                            onChange=${() => toggle(row.id)} />${row.sourceName}</label></li>`)}</ul>
                    ${!candidates.length && !busy && html`<p class="hint">当前项目没有待分析素材。</p>`}
                    <div class="actions-row"><button class="btn" type="button" disabled=${busy || !selected.length} onClick=${review}>核对所选素材（${selected.length}）</button></div>`}
    </dialog>`;
}
