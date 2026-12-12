import {h} from "../vendor/preact.module.js";
import {useEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api} from "./api.js";

const html = htm.bind(h);
const statuses = {observed: "有支持", uncertain: "不确定", absent: "未见", opposed: "有相反证据"};

export function SavedObservations({project, run, selected, clock, onSeek, timecode, options}) {
    const [state, setState] = useState({});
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
            : html`<button type="button" class="btn ghost" disabled=${state.busy} onClick=${lookup}>查已有观察</button>`}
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
