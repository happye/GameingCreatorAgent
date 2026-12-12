import {h} from "../vendor/preact.module.js";
import {useEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api} from "./api.js";

const html = htm.bind(h);
const statuses = {observed: "有支持", uncertain: "不确定", absent: "未见", opposed: "有相反证据"};

function ImportObservations({project, run, busy, onRefresh, onBusy}) {
    const [file, setFile] = useState(null);
    const [message, setMessage] = useState("");
    const active = useRef(true);
    useEffect(() => () => { active.current = false; }, []);
    const upload = async () => {
        if (!file || busy) return;
        onBusy(true);
        setMessage("正在核对整段原片和证据图，大文件需要一些时间。");
        try {
            if (!file.size || file.size > 1048576) throw new Error("请选择不超过 1 MiB 的非空观察包。");
            let declaration, manifest;
            try {
                declaration = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true}).decode(await file.arrayBuffer());
                manifest = JSON.parse(declaration);
            } catch { throw new Error("请使用 UTF-8 格式的 JSON 观察包。"); }
            if (!active.current) return;
            if (manifest?.runId !== run.id || manifest.mediaId !== run.mediaId
                || manifest.sourceSha256 !== run.sourceSha256 || !manifest.collectionId) {
                throw new Error("文件与当前录像或分析版本不符，请核对后再导入。");
            }
            const collectionId = manifest.collectionId;
            const result = await api("/api/studio/import-observations", {}, {
                body: {project, run: run.id, collectionId, declaration},
            });
            if (!active.current) return;
            if (result?.runId !== run.id || result.mediaId !== run.mediaId || result.collectionId !== collectionId
                || !["created", "unchanged"].includes(result.status)) {
                throw new Error("无法确认导入结果，请重新查询已有观察。");
            }
            setMessage(`${result.status === "created" ? "已导入" : "已有相同内容，未重复写入"} · ${collectionId} · 全片 ${result.observationCount} 条。下方仅显示当前选段。`);
            await onRefresh();
        } catch (error) {
            if (active.current) setMessage(error.message);
        } finally { if (active.current) onBusy(false); }
    };
    return html`<details>
        <summary>导入已有观察包</summary>
        <p class="hint">仅在本机核对并保存整份 JSON，最多 1 MiB。同名集合不可覆盖，不调用模型。</p>
        <input type="file" aria-label="选择静态观察包" accept=".json,application/json" disabled=${busy}
            style="max-width:100%" onChange=${e => { setFile(e.target.files[0]); setMessage(""); }} />
        <button type="button" class="btn ghost" disabled=${busy || !file} onClick=${upload}>核对并导入</button>
        ${message && html`<p class="hint" role="status">${message}</p>`}
    </details>`;
}

export function SavedObservations({project, run, selected, clock, onSeek, timecode, options}) {
    const [state, setState] = useState({});
    const [importing, setImporting] = useState(false);
    const current = useRef(null);
    useEffect(() => () => current.current?.abort(), []);
    const lookup = async () => {
        if (!selected || !run?.completedEligible || current.current) return;
        const {startUs, endUs} = selected;
        const request = new AbortController();
        current.current = request;
        setState({busy: true});
        try {
            const data = await api("/api/studio/saved-observations", {
                project, run: run.id, startUs, endUs,
            }, {signal: request.signal});
            if (!data || data.runId !== run.id || data.mediaId !== run.mediaId
                || data.startUs !== startUs || data.endUs !== endUs) {
                throw new Error("观察与当前录像或选段不符。");
            }
            if (!request.signal.aborted) setState({data});
        } catch (error) {
            if (!request.signal.aborted) setState({error: error.message});
        } finally { current.current = null; }
    };
    const label = attribute => {
        const kind = options?.kinds?.find(item => item.kind === attribute.kind);
        const value = kind?.values?.find(item => item.value === attribute.value);
        return [statuses[attribute.status] || attribute.status, kind?.label || attribute.kind, value?.label || attribute.value];
    };
    return html`<details class="group saved-observations">
        <summary>核对这段 · 静态画面</summary>
        ${!selected || !run?.completedEligible ? html`<p class="hint">请在时间轴选择已分析片段。</p>`
            : html`<button type="button" class="btn ghost" disabled=${state.busy || importing} onClick=${lookup}>查已有观察</button>
                <${ImportObservations} project=${project} run=${run} busy=${state.busy || importing}
                    onBusy=${setImporting} onRefresh=${lookup} />`}
        ${state.busy && html`<p class="hint" role="status">正在核对已保存的观察与原片。</p>`}
        ${state.error && html`<p class="note" role="alert">${state.error}</p>`}
        ${state.data && !state.data.collections.length && html`<p class="hint" role="status">所选时段没有已保存观察。</p>`}
        ${state.data?.collections.map(collection => html`<details key=${collection.collectionId} open>
            <summary>${collection.observations.length} 帧 · ${collection.model || "已导入观察"}</summary>
            <p class="hint" title=${collection.collectionSha256}>${collection.collectionId} · ${collection.provenance.sourcePayloadVersion}</p>
            ${collection.observations.map(row => {
                const params = new URLSearchParams({project, run: run.id, id: row.evidenceId});
                const canSeek = clock && row.sourceTimeUs >= clock.videoStartUs && row.sourceTimeUs < clock.videoEndUs;
                return html`<div class="field" key=${row.observationId}>
                    <div class="actions-row">
                        <button class="btn ghost" type="button" disabled=${!canSeek} onClick=${() => onSeek(row.sourceTimeUs)}>
                            定位原片 ${timecode(row.sourceTimeUs)}
                        </button>
                        <a href=${"/api/evidence?" + params} target="_blank" rel="noopener">查看证据图</a>
                    </div>
                    ${row.actors.map(actor => html`<ul class="facts" aria-label=${`主体 ${actor.actorId}`}>
                        ${actor.attributes.map(attribute => html`<li>${label(attribute).join(" · ")}</li>`)}
                    </ul>`)}
                    ${!row.actors.length && html`<p class="hint">此帧没有已记录的主体。</p>`}
                </div>`;
            })}
        </details>`)}
        ${state.data?.truncated && html`<p class="hint">还有未显示的观察。可缩短选段后分别核对。</p>`}
    </details>`;
}
