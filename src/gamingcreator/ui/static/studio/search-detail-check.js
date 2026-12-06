import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api, matchesInspection, sameOrigin} from "./api.js";

const html = htm.bind(h);
const statuses = new Map([
    ["full", "符合条件"], ["partial", "部分符合"], ["no_match", "不符合"], ["unverified", "未核验"],
]);
const PAGE_SIZE = 10;
const digest = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);

async function matchEvent(project, {run, eventId}, profile, constraint, signal) {
    const view = await api("/api/inspect", {project, run: run.id, query: "", detailProfile: profile}, {signal});
    if (signal.aborted) return null;
    const row = view.timeline?.find(event => event.eventId === eventId);
    if (!matchesInspection(view, project, run) || view.detailRefinementProfile?.profile !== profile || !row) {
        throw new Error("无法核对当前片段或精分析版本，请刷新录像。");
    }
    const saved = row.detailRefinement;
    if (saved?.availability !== "reused" || !digest(saved.requestHash) || !digest(saved.payloadHash)) {
        return {unavailable: saved?.availability === "unsupported" ? "当前片段没有可核对的画面依据。"
            : "当前片段没有这个版本的已保存精分析。"};
    }
    const report = await api("/api/match-details", {}, {signal, body: {project, run: run.id, event: eventId, profile, constraint}});
    if (report?.schemaVersion !== "actor-detail-match-report-v1.1" || report.runId !== run.id
        || report.eventId !== eventId || report.refinementProfile !== profile
        || report.refinementRequestHash !== saved.requestHash || report.refinementPayloadHash !== saved.payloadHash
        || JSON.stringify(JSON.parse(report.constraintJson)) !== JSON.stringify(constraint)
        || !statuses.has(report.result?.status) || !Array.isArray(report.result.matches)) {
        throw new Error("核对结果与当前片段的保存依据不一致，请重新核对。");
    }
    const evidence = new Map((view.evidence || [])
        .filter(item => item.kind === "image" && row.evidenceIds?.includes(item.id))
        .map(item => [item.id, item]));
    return {report, options: view.detailQueryOptions, evidence};
}

function EventMatches({check}) {
    if (check.unavailable) return html`<p class="hint" role="status">${check.unavailable}</p>`;
    const result = check.report.result;
    function label(condition) {
        const kind = check.options?.kinds?.find(item => item.kind === condition.kind);
        const value = kind?.values?.find(item => item.value === condition.value);
        return `${kind?.label || condition.kind}：${value?.label || condition.value}`;
    }
    return html`<p class="hint" role="status">${statuses.get(result.status)}</p>
        ${result.matches.map((actor, index) => html`
            <section>
                <p class="meta">主体 ${index + 1}</p>
                <ul>
                    ${[["satisfied", "有支持"], ["uncertain", "不确定"], ["opposed", "有相反证据"], ["missing", "缺少支持"]]
                        .flatMap(([key, summary]) => actor[key].map(item => html`<li>${summary} · ${label(item.condition || item)}
                            ${(item.evidenceIds || []).map(id => {
                                const frame = check.evidence.get(id);
                                const url = sameOrigin(frame?.url, "/api/evidence");
                                return url && html` <a href=${url} target="_blank" rel="noopener">查看 ${(frame.startUs / 1e6).toFixed(2)} 秒证据</a>`;
                            })}
                        </li>`))}
                </ul>
            </section>`)}
        ${!result.matches.length && html`<p class="note">已保存的精分析没有可核对的主体。</p>`}`;
}

export function EventDetailCheck({project, run, eventId}) {
    if (!run?.completedEligible || !eventId) return null;
    return html`<${SearchDetailCheck} key=${JSON.stringify([project, run.id, run.sourceSha256, eventId])}
        project=${project} event=${{run, eventId}} />`;
}

function resultLabels(report, search, profile, hits) {
    if (report?.schemaVersion !== "search-detail-query-v1" || report.project !== search.project
        || report.search?.searchId !== search.searchId || report.searchSha256 !== search.searchSha256
        || report.refinementProfile !== profile || !Array.isArray(report.matches) || report.matches.length !== hits.length) {
        throw new Error("核对结果与当前搜索不一致，请重试。");
    }
    return new Map(hits.map(({candidate}, index) => {
        const row = report.matches[index];
        if (row?.candidateId !== candidate.candidateId || row.rank !== candidate.rank
            || row.runId !== candidate.runId || row.eventId !== candidate.eventId || !statuses.has(row.status)) {
            throw new Error("核对结果与原候选不一致，请重试。");
        }
        const label = row.status !== "unverified" ? statuses.get(row.status)
            : row.availability === "transcript_only" ? "仅有语音，未核验"
            : row.match?.refinementPayloadHash === null ? "缺少该版本的精分析" : "未核验";
        return [candidate.candidateId, {status: row.status, label}];
    }));
}

async function projectPage(report, project, runs, request, signal, resolveRows) {
    const known = new Map(runs.map(run => [run.id, run]));
    if (report?.schemaVersion !== "project-detail-query-v1" || report.project !== project
        || report.refinementProfile !== request.profile || report.offset !== request.offset || report.limit !== PAGE_SIZE
        || report.status !== request.status || !/^[a-f0-9]{64}$/.test(report.snapshotId)
        || (request.snapshot && report.snapshotId !== request.snapshot)
        || JSON.stringify(JSON.parse(report.constraintJson)) !== JSON.stringify(request.constraint)
        || !Array.isArray(report.sources) || report.sources.length !== runs.length
        || !Array.isArray(report.results) || report.results.length > PAGE_SIZE) {
        throw new Error("细节结果与所选范围不一致，请重新核对。");
    }
    const sources = new Set();
    for (const source of report.sources) {
        const run = known.get(source.runId);
        if (!run || sources.has(run.id) || source.mediaId !== run.mediaId || source.durationUs !== run.durationUs
            || source.sourceSha256 !== run.sourceSha256 || source.sourceName !== run.sourceName) {
            throw new Error("细节结果的录像来源不一致，请刷新项目。");
        }
        sources.add(run.id);
    }
    const rows = report.results.map((row, index) => {
        const run = known.get(row.runId);
        const status = row.match?.result?.status;
        if (!run || row.position !== request.offset + index + 1 || row.mediaId !== run.mediaId
            || row.sourceSha256 !== run.sourceSha256 || row.sourceName !== run.sourceName
            || row.match?.runId !== run.id || row.match.eventId !== row.eventId
            || !statuses.has(status) || (request.status !== "all" && status !== request.status)) {
            throw new Error("细节结果的片段身份不一致，请重新核对。");
        }
        const label = status === "unverified" && row.match.refinementPayloadHash === null
            ? "缺少该版本的精分析" : statuses.get(status);
        return {run, row, detail: {status, label}};
    });
    return {...report, hits: await resolveRows(rows, signal)};
}

export function SearchDetailCheck({search, hits, onResult = () => {}, project, runs, resolveRows, renderRows, event}) {
    const direct = !search && !event;
    const [text, setText] = useState("");
    const [profile, setProfile] = useState("");
    const [draft, setDraft] = useState(null);
    const [subset, setSubset] = useState(false);
    const [pending, setPending] = useState("");
    const [message, setMessage] = useState("");
    const [error, setError] = useState("");
    const [filter, setFilter] = useState("full");
    const [page, setPage] = useState(null);
    const [eventCheck, setEventCheck] = useState(null);
    const active = useRef(null);
    useLayoutEffect(() => () => active.current?.abort(), []);

    function resetMatch() {
        active.current?.abort();
        onResult(null);
        setPage(null);
        setEventCheck(null);
        setPending("");
        setMessage("");
        setError("");
    }

    async function run(step, request, pageRequest = null) {
        if (!pageRequest?.snapshot) resetMatch();
        else setError("");
        const controller = new AbortController();
        active.current = controller;
        setPending(step);
        try {
            const result = await request(controller.signal);
            if (controller.signal.aborted) return;
            if (step === "draft") {
                if (result?.schemaVersion !== "actor-detail-query-draft-v1" || result.originalText !== text
                    || !Array.isArray(result.spans) || !Array.isArray(result.unparsed)) {
                    throw new Error("解析结果与当前描述不一致，请重试。");
                }
                setDraft(result);
            } else if (event) {
                setEventCheck(result);
            } else if (direct) {
                const next = await projectPage(result, project, runs, pageRequest, controller.signal, resolveRows);
                if (!controller.signal.aborted) setPage(next);
            } else {
                const labels = resultLabels(result, search, profile, hits);
                const rows = [...labels.values()];
                const count = status => rows.filter(row => row.status === status).length;
                onResult(labels);
                setMessage(`符合 ${count("full")} · 部分符合 ${count("partial")} · 不符合 ${count("no_match")} · 未核验 ${count("unverified")}`);
            }
        } catch (failure) {
            if (!controller.signal.aborted) setError(failure.message);
        } finally {
            if (active.current === controller) {
                active.current = null;
                if (!controller.signal.aborted) setPending("");
            }
        }
    }

    function check(offset = 0, snapshot = null) {
        if (event) {
            void run("match", signal => matchEvent(project, event, profile, draft.constraint, signal));
            return;
        }
        const body = direct
            ? {project, runs: runs.map(item => item.id), profile, constraint: draft.constraint,
                limit: PAGE_SIZE, offset, status: filter, snapshot}
            : {project: search.project, searchId: search.searchId, searchSha256: search.searchSha256,
                profile, constraint: draft.constraint};
        void run("match", signal => api(direct ? "/api/match-project-details" : "/api/match-search-details",
            {}, {signal, body}), direct ? body : null);
    }

    const canMatch = draft?.constraint && (draft.status === "ready" || subset) && profile && !pending;
    return html`<details class=${event ? "search-detail-check event-detail-check" : "search-detail-check"} open=${direct || undefined}>
        <summary>${event ? "核对当前片段的细节" : direct ? "核对所选录像" : "按细节条件核对"}</summary>
        <p class="hint">${event ? "使用该片段已保存的精分析证据。"
            : direct ? `核对 ${runs.length} 段已完整分析的录像，仅使用已有精分析。`
            : "用已保存的精分析核对当前候选。不会重新分析录像或调整排名。"}</p>
        <label class="form-row">细节描述<input class="input" value=${text} placeholder="例如：白发、穿黑色上衣"
            maxLength=${2048} onInput=${e => {
                resetMatch(); setText(e.currentTarget.value); setDraft(null); setSubset(false);
            }} /></label>
        <button class="btn ghost" type="button" disabled=${!text.trim() || !!pending} onClick=${() => {
            setDraft(null); setSubset(false);
            void run("draft", signal => api("/api/draft-detail-query", {}, {signal, body: {text}}));
        }}>解析细节条件</button>
        ${draft && html`
            <ul>${draft.spans.filter(span => span.kind === "recognized").map(span => html`<li>${span.text} · ${span.reason}</li>`)}
                ${draft.unparsed.map(span => html`<li>未解析：${span.text} · ${span.reason}</li>`)}</ul>
            ${!draft.constraint ? html`<p class="hint">没有可核对的条件，请修改描述后重新解析。</p>` : html`
                ${draft.status !== "ready" && html`<label><input type="checkbox" checked=${subset} disabled=${!!pending}
                    onChange=${e => { resetMatch(); setSubset(e.currentTarget.checked); }} />只核对已识别的条件</label>`}
                <label class="form-row">精分析版本<select class="select" value=${profile} disabled=${!!pending}
                    onChange=${e => { resetMatch(); setProfile(e.currentTarget.value); }}>
                    <option value="">请选择</option><option value="v2">精分析 v2</option>
                    <option value="v1">早期精分析 v1</option><option value="v3">部件绑定 v3</option>
                    <option value="v4">连续实体 v4</option>
                    <option value="v5">连续实体 v5</option>
                </select></label>
                ${direct && html`<label class="form-row">显示结果<select class="select" value=${filter} disabled=${!!pending}
                    onChange=${e => { resetMatch(); setFilter(e.currentTarget.value); }}>
                    ${[...statuses].map(([value, label]) => html`<option value=${value}>${label}</option>`)}
                    <option value="all">全部结果</option>
                </select></label>`}
                <button class="btn" type="button" disabled=${!canMatch} onClick=${() => check()}>
                    ${event ? "确认核对当前片段" : direct ? "确认核对所选录像" : "确认核对已有候选"}</button>
            `}
        `}
        ${(pending || message) && html`<p class="hint" role="status">${pending === "draft" ? "正在解析条件…" : pending === "match" ? "正在核对已保存的细节…" : message}</p>`}
        ${error && html`<p class="note" role="alert">${error}</p>`}
        ${eventCheck && html`<${EventMatches} check=${eventCheck} />`}
        ${page && html`
            <p class="hint" role="status">符合 ${page.counts.full} · 部分符合 ${page.counts.partial} · 不符合 ${page.counts.no_match} · 未核验 ${page.counts.unverified}</p>
            ${page.hits.length ? renderRows(page.hits) : html`<p class="note">当前筛选没有结果。可切换显示结果后重新核对。</p>`}
            ${(page.offset > 0 || page.hasNext) && html`<div class="actions-row">
                <button class="btn ghost" type="button" disabled=${!!pending || !page.offset}
                    onClick=${() => check(page.offset - PAGE_SIZE, page.snapshotId)}>上一页</button>
                <button class="btn ghost" type="button" disabled=${!!pending || !page.hasNext}
                    onClick=${() => check(page.offset + PAGE_SIZE, page.snapshotId)}>下一页</button>
            </div>`}
        `}
    </details>`;
}
