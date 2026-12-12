import {h} from "../vendor/preact.module.js";
import {useEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api} from "./api.js";

const html = htm.bind(h);
const FIRST_MATCHES = 5;
const oneDecimal = value => Number(value).toFixed(1);

function previewRange(run, first, last) {
    const clock = run?.sourceClock;
    if (!clock || !Number.isFinite(first) || !Number.isFinite(last) || first < 0 || last < first) return null;
    // Inventory samples are relative to the first video frame. Studio uses the source clock.
    const startUs = clock.videoStartUs + Math.round(first * 1e6);
    const endUs = Math.min(clock.videoEndUs, clock.videoStartUs + Math.round((last + 1) * 1e6));
    return endUs > startUs ? {startUs, endUs, origin: "共用画面候选"} : null;
}

function InventoryReport({report, runs, onSelect, onPreview}) {
    const [limit, setLimit] = useState(FIRST_MATCHES);
    const byId = new Map(runs.map(run => [run.id, run]));
    const title = id => byId.get(id)?.sourceName || "录像已移除";
    const locate = (id, first, last) => {
        const run = byId.get(id), range = previewRange(run, first, last);
        return run && html`<button class="btn ghost" type="button"
            onClick=${() => range ? onPreview(run, range) : onSelect(id)}>
            <span>${range ? "回看" : "打开"} ${title(id)}</span>
            <small>${oneDecimal(first)}–${oneDecimal(last)} 秒</small>
        </button>`;
    };
    return html`<div class="inventory-report">
        <p role="status">已读 ${report.sources.length} / ${report.runIds.length} 段 · ${report.shared.length} 处共用画面候选</p>
        ${report.shared.length > 0 && html`<ul class="facts" aria-label="共用画面候选">
            ${report.shared.slice(0, limit).map(row => html`<li>
                <span>${row.mirrored ? "镜像匹配" : "画面匹配"} · ${row.matchedFramesA} 帧命中</span>
                <div class="actions-row">
                    ${locate(row.runA, row.aFirstSeconds, row.aLastSeconds)}
                    ${locate(row.runB, row.bFirstSeconds, row.bLastSeconds)}
                </div>
            </li>`)}
        </ul>`}
        ${report.shared.length > limit && html`<button class="btn ghost" type="button"
            onClick=${() => setLimit(limit + FIRST_MATCHES)}>再看 ${Math.min(FIRST_MATCHES, report.shared.length - limit)} 处</button>`}
        ${report.duplicates.map(group => html`<p>文件内容相同 · ${group.map(title).join("、")}</p>`)}
        ${[...report.failed, ...report.notComparable].map(row => html`<p class="note">${row.name} · ${row.message || row.reason}</p>`)}
        ${report.sources.length > 0 && html`<details><summary>已盘点的录像</summary><ul class="facts">
            ${report.sources.map(row => html`<li key=${row.runId}>
                <button class="btn ghost" type="button" onClick=${() => onSelect(row.runId)}>${row.name}</button>
                <small>${row.video.width}×${row.video.height} · ${oneDecimal(row.durationUs / 1e6)} 秒 · ${oneDecimal(row.byteSize / 1048576)} MB</small>
            </li>`)}
        </ul></details>`}
        <p class="hint">时间从该视频的首帧起算。候选需回看片段，未匹配也可能包含共用画面。</p>
    </div>`;
}

export function SourceInventory({project, runs, onSelect, onPreview}) {
    const [excluded, setExcluded] = useState([]);
    const [state, setState] = useState({busy: false});
    const current = useRef(null);
    useEffect(() => () => current.current?.abort(), []);
    const runIds = runs.filter(run => !excluded.includes(run.id)).map(run => run.id);
    const scan = async event => {
        event.preventDefault();
        if (!runIds.length || current.current) return;
        const request = new AbortController();
        current.current = request;
        setState({busy: true});
        try {
            const report = await api("/api/studio/source-inventory", {}, {
                body: {project, runIds}, signal: request.signal,
            });
            if (JSON.stringify(report?.runIds) !== JSON.stringify(runIds)) throw new Error("结果与本次选择不符。");
            if (!request.signal.aborted) setState({busy: false, report});
        } catch (error) {
            if (!request.signal.aborted) setState({busy: false, error: error.message});
        } finally { current.current = null; }
    };
    return html`<details class="group source-inventory">
        <summary>盘点素材与共用画面</summary>
        ${!runs.length ? html`<p class="hint">添加素材并等录像出现在列表后，即可盘点。</p>` : html`<form onSubmit=${scan}>
            <fieldset disabled=${state.busy}>
                <legend>选择录像（${runIds.length} 段）</legend>
                ${runs.map(run => html`<label class="check" key=${run.id}><input type="checkbox" checked=${!excluded.includes(run.id)}
                    onChange=${e => { const checked = e.currentTarget.checked; setExcluded(old => checked ? old.filter(id => id !== run.id) : [...old, run.id]); setState({busy: false}); }} />${run.sourceName}</label>`)}
                <button class="btn ghost" type="submit" disabled=${!runIds.length}>开始本机盘点</button>
            </fieldset>
        </form>`}
        ${state.busy && html`<p class="hint" role="status">正在本机读取录像并比较画面，长录像需要较久。</p>`}
        ${state.error && html`<p class="note" role="alert">${state.error}</p>`}
        ${state.report && html`<${InventoryReport} report=${state.report} runs=${runs} onSelect=${onSelect} onPreview=${onPreview} />`}
    </details>`;
}
