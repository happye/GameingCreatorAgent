import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api} from "./api.js";
import {groupRecordings} from "./recordings.js";

const html = htm.bind(h);
const MAX_RUNS = 100;
const MAX_PROJECTS = 12;
const inflight = new Map();
const terminal = new Map();
const empty = {rows: [], error: "", refresh: []};
const labels = new Map([["built", "已生成"], ["reused", "已有预览"], ["failed", "失败"]]);

function verify(report, project, runs) {
    if (report?.schemaVersion !== "make-proxy-batch-v1" || report.project !== project
        || !Array.isArray(report.items) || report.items.length !== runs.length) {
        throw new Error("代理结果与提交范围不一致，请重新核对。");
    }
    return report.items.map((row, index) => {
        const run = runs[index];
        const failed = row.status === "failed";
        if (row.runId !== run.id || !labels.has(row.status)
            || (row.sourceSha256 !== run.sourceSha256 && !(failed && row.sourceSha256 == null))
            || (!failed && row.receipt?.sourceSha256 !== run.sourceSha256)) {
            throw new Error("代理结果的录像身份不一致，请重新核对。");
        }
        return {...row, sourceSha256: run.sourceSha256, sourceName: run.sourceName};
    });
}

function start(project, runs) {
    if (inflight.has(project)) return inflight.get(project);
    const request = api("/api/make-proxy-batch", {}, {body: {project, runs: runs.map(run => run.id)}})
        .then(report => verify(report, project, runs))
        .then(rows => storeTerminal(project, rows, ""), failure => storeTerminal(project, [], failure.message))
        .finally(() => inflight.delete(project));
    inflight.set(project, request);
    return request;
}

function storeTerminal(project, rows, error) {
    const previous = terminal.get(project) || empty;
    const merged = new Map(previous.rows.map(row => [row.sourceSha256, row]));
    for (const row of rows) {
        merged.delete(row.sourceSha256);
        // Terminal UI needs the identities and outcome, not receipt paths or metadata.
        const {runId, sourceSha256, sourceName, status, error} = row;
        merged.set(sourceSha256, {runId, sourceSha256, sourceName, status, error});
    }
    terminal.delete(project);
    terminal.set(project, {
        rows: [...merged.values()].slice(-MAX_RUNS), error,
        refresh: [...new Set([...previous.refresh,
            ...rows.filter(row => row.status !== "failed").map(row => row.sourceSha256)])].slice(-MAX_RUNS),
    });
    if (terminal.size > MAX_PROJECTS) terminal.delete(terminal.keys().next().value);
}

export function ProxyBatchTools({project, runs, currentRun, onReady}) {
    return !project ? null : html`<${ProxyBatchPanel} key=${project}
        project=${project} runs=${runs} currentRun=${currentRun} onReady=${onReady} />`;
}

function ProxyBatchPanel({project, runs, currentRun, onReady}) {
    const [selected, setSelected] = useState(null);
    const [request, setRequest] = useState(() => inflight.get(project) || null);
    const [result, setResult] = useState(() => terminal.get(project) || empty);
    const eligible = runs.filter(run => !run.removed && (run.completedEligible || run.preparedPreview)
        && typeof run.sourceSha256 === "string" && /^[a-f0-9]{64}$/.test(run.sourceSha256));
    const options = groupRecordings(eligible).map(group => group.runs.find(run => run.id === currentRun?.id) || group.runs[0]);
    const current = options.find(run => run.id === currentRun?.id);
    const selectedHashes = selected || (current ? new Set([current.sourceSha256]) : new Set());
    const submitted = options.filter(run => selectedHashes.has(run.sourceSha256));
    const activeIds = new Set(options.map(run => run.sourceSha256));
    const visible = result.rows.filter(row => activeIds.has(row.sourceSha256));
    const failed = new Set(visible.filter(row => row.status === "failed").map(row => row.sourceSha256));

    useLayoutEffect(() => {
        function refresh() {
            const saved = terminal.get(project);
            if (saved?.refresh.length) {
                const sources = saved.refresh;
                saved.refresh = [];
                onReady?.(sources);
            }
        }
        if (!request) {
            refresh();
            return;
        }
        let live = true;
        request.then(() => {
            if (!live) return;
            setResult(terminal.get(project) || empty);
            refresh();
            setRequest(null);
        });
        return () => { live = false; };
    }, [request]);

    function submit(toBuild) {
        if (request || !toBuild.length || toBuild.length > MAX_RUNS) return;
        setResult(previous => ({...previous, error: ""}));
        setRequest(start(project, toBuild));
    }

    return html`<details class="proxy-batch-tools">
        <summary>生成流畅预览</summary>
        <p class="hint">播放卡顿时，勾选录像生成小一号的预览文件。关掉面板也会继续生成，导出仍用原片。</p>
        ${options.length ? html`
            <div role="group" aria-label="选择要生成预览的录像" style=${{maxHeight: "12rem", overflow: "auto"}}>
                ${options.map(run => html`<div class="form-row" key=${run.sourceSha256}><label>
                    <input type="checkbox" checked=${selectedHashes.has(run.sourceSha256)}
                        disabled=${!!request || (!selectedHashes.has(run.sourceSha256) && submitted.length >= MAX_RUNS)}
                        onChange=${e => {
                            const next = new Set(submitted.map(item => item.sourceSha256));
                            if (e.currentTarget.checked) next.add(run.sourceSha256);
                            else next.delete(run.sourceSha256);
                            setSelected(next);
                        }} /> ${run.sourceName}</label>
                    ${run.proxyUrl && html`<span class="meta">预览已就绪</span>`}
                </div>`)}
            </div>
            <div class="actions-row">
                <button class="btn ghost" type="button" disabled=${!!request || !submitted.length}
                    onClick=${() => submit(submitted)}>生成预览文件</button>
                ${failed.size > 0 && html`<button class="btn ghost" type="button" disabled=${!!request}
                    onClick=${() => submit(options.filter(run => failed.has(run.sourceSha256)).slice(0, MAX_RUNS))}>重试失败录像</button>`}
            </div>` : html`<p class="note">当前项目还没有可预览的录像。</p>`}
        ${request && html`<p class="hint" role="status">正在生成预览文件，完成后可逐条查看。</p>`}
        ${result.error && html`<p class="note" role="alert">${result.error}</p>`}
        ${visible.length > 0 && html`<ul aria-live="polite">${visible.map(row => html`
            <li key=${row.sourceSha256} data-proxy-status=${row.status}>${row.sourceName} · ${labels.get(row.status)}
                ${row.status === "failed" && row.error ? html`<span class="hint"> · ${row.error}</span>` : null}
            </li>`)}
        </ul>`}
    </details>`;
}
