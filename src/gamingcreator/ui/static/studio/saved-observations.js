import {h} from "../vendor/preact.module.js";
import {useEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api} from "./api.js";
import {ObservationGeneration} from "./observation-generation.js";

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

function SearchCollection({collection, project, run, label, clock, onSeek, timecode}) {
    const choices = new Map();
    for (const row of collection.observations) for (const actor of row.actors) {
        for (const {kind, value, partGroup, status} of actor.attributes) {
            if (status !== "observed" || !partGroup) continue;
            const condition = {kind, value, partGroup};
            choices.set(JSON.stringify(condition), condition);
        }
    }
    const [chosen, setChosen] = useState([]);
    const [state, setState] = useState({});
    const request = useRef(null);
    useEffect(() => () => request.current?.abort(), []);
    if (!choices.size) return null;
    const search = async (allCollections, page = 1, snapshot = null) => {
        if (request.current || !chosen.length) return;
        const controller = new AbortController();
        request.current = controller;
        setState({busy: true});
        try {
            const {collectionId, collectionSha256} = collection;
            const data = await api("/api/studio/search-observations", {}, {
                signal: controller.signal, body: {project, run: run.id, collectionId, collectionSha256,
                    ...(allCollections && {allCollections}), ...(snapshot && {page}),
                    conditions: chosen.map(key => choices.get(key))},
            });
            if (data?.runId !== run.id || data.mediaId !== run.mediaId
                || data.collectionId !== collectionId || data.collectionSha256 !== collectionSha256
                || (data.allCollections ?? false) !== allCollections || (data.page ?? 1) !== page
                || (snapshot && snapshot !== data.snapshot)
                || (allCollections && data.matches.some(hit => !hit.collectionId || !hit.collectionSha256))) {
                throw new Error("结果与当前观察集合不符，请重新查询。");
            }
            if (!controller.signal.aborted) setState({data});
        } catch (error) {
            if (!controller.signal.aborted) setState({error: error.message});
        } finally { request.current = null; }
    };
    const toggle = key => {
        setState({});
        setChosen(old => old.includes(key) ? old.filter(item => item !== key) : [...old, key]);
    };
    return html`<details class="observation-search">
        <summary>用画面特征找相似帧</summary>
        <p class="hint">勾选特征，在当前分析的一个或全部集合中查找。每条记录须由同一帧内的单个主体满足所有条件。不同集合可能记录同一帧，不能据此确认是同一个人。</p>
        ${[...choices].map(([key, item]) => html`<label class="field" key=${key}>
            <input type="checkbox" checked=${chosen.includes(key)} onChange=${() => toggle(key)}
                disabled=${state.busy || (chosen.length >= 16 && !chosen.includes(key))} />
            ${label(item).slice(1).join(" · ")}
        </label>`)}
        <button type="button" class="btn ghost" disabled=${!chosen.length || state.busy} onClick=${() => search(false)}>查整个集合</button>
        <button type="button" class="btn ghost" disabled=${!chosen.length || state.busy} onClick=${() => search(true)}>查本录像全部集合</button>
        ${state.busy && html`<p role="status">正在核对原片及观察记录…</p>`}
        ${state.error && html`<p role="alert">${state.error}</p>`}
        ${state.data && html`<p role="status">${state.data.allCollections ? "全部集合" : "当前集合"} · 匹配 ${state.data.matchCount} 个主体记录 · 第 ${state.data.page || 1} 页</p>
            <div class="actions-row">
                ${state.data.page > 1 && html`<button type="button" class="btn ghost"
                    onClick=${() => search(state.data.allCollections, state.data.page - 1, state.data.snapshot)}>上一页</button>`}
                ${state.data.hasNext && html`<button type="button" class="btn ghost"
                    onClick=${() => search(state.data.allCollections, state.data.page + 1, state.data.snapshot)}>下一页</button>`}
            </div>
            ${state.data.matches.map(hit => html`<div class="actions-row">
                <span class="hint" title=${hit.collectionSha256 || collection.collectionSha256}>${hit.collectionId || collection.collectionId}</span>
                <button type="button" class="btn ghost" onClick=${() => onSeek(hit.sourceTimeUs)}
                    disabled=${!clock || hit.sourceTimeUs < clock.videoStartUs || hit.sourceTimeUs >= clock.videoEndUs}>
                    回看 ${timecode(hit.sourceTimeUs)} · ${hit.actorId}
                </button>
                <a href=${"/api/evidence?" + new URLSearchParams({project, run: run.id, id: hit.evidenceId})}
                    target="_blank" rel="noopener">核对证据图</a>
            </div>`)}`}
    </details>`;
}

export function SavedObservations({project, run, selected, images = [], clock, onSeek, timecode, options}) {
    const [state, setState] = useState({});
    const [importing, setImporting] = useState(false);
    const current = useRef(null);
    useEffect(() => () => current.current?.abort(), []);
    const scope = selected || (images.length && {startUs: 0, endUs: run?.durationUs});
    const lookup = async (range = scope) => {
        if (!range || !run?.completedEligible || current.current) return;
        const {startUs, endUs} = range;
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
        ${!scope || !run?.completedEligible ? html`<p class="hint">请在时间轴选择已分析片段。</p>`
            : html`<button type="button" class="btn ghost" disabled=${state.busy || importing} onClick=${() => lookup()}>查已有观察${!selected && "（全片）"}</button>
                <${ImportObservations} project=${project} run=${run} busy=${state.busy || importing}
                    onBusy=${setImporting} onRefresh=${lookup} />
                <${ObservationGeneration} images=${images} timecode=${timecode}
                    project=${project} run=${run} busy=${state.busy || importing}
                    onBusy=${setImporting} onRefresh=${startUs => lookup({startUs, endUs: startUs + 1})} />`}
        ${state.busy && html`<p class="hint" role="status">正在核对已保存的观察与原片。</p>`}
        ${state.error && html`<p class="note" role="alert">${state.error}</p>`}
        ${state.data && state.data.endUs - state.data.startUs === 1 && html`<p class="hint">正在核对单帧 ${timecode(state.data.startUs)}</p>`}
        ${state.data && !state.data.collections.length && html`<p class="hint" role="status">所选时段没有已保存观察。</p>`}
        ${state.data?.collections.map(collection => html`<details key=${collection.collectionId} open>
            <summary>${collection.observations.length} 帧 · ${collection.model || "已导入观察"}</summary>
            <p class="hint" title=${collection.collectionSha256}>${collection.collectionId} · ${collection.provenance.sourcePayloadVersion}</p>
            <${SearchCollection} collection=${collection} project=${project} run=${run} label=${label}
                clock=${clock} onSeek=${onSeek} timecode=${timecode} />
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
