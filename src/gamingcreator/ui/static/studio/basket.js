// Clip basket and clip search for the Assets workspace. The basket is the user's pick of analysed
// events; a plan generated "from the basket" may use only those events (plan request eventIds).
// Search can filter analysis descriptions or request ranked sentence matches from the local API.
import {h} from "../vendor/preact.module.js";
import {useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {unanalyzedSearchNote} from "./guidance.js";
import {maxClips, useManualPlan} from "./manual-selection.js";
import {clipSelection, recordingRuns} from "./recordings.js";
import {SearchDetailCheck} from "./search-detail-check.js";
import {SearchReview} from "./search-review.js";
import {TimeSearch, looksTimed} from "./time-location.js";
import {usePrefill} from "./hub.js";

const html = htm.bind(h);
const STORE = "studio-basket-v1";
const MAX_ITEMS = 500; // the server's limit for one plan
const SENTENCE_TOP = 10;

const timecode = (us) => { const s = Math.max(0, Math.floor(us / 1e6)); return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; };
const read = () => { try { return JSON.parse(localStorage.getItem(STORE) || "{}") || {}; } catch { return {}; } };
const write = (value) => { try { localStorage.setItem(STORE, JSON.stringify(value)); } catch { /* Storage may be disabled. */ } };
export const factsOf = (event) => event.displayFacts || event.observableFacts || [];
export const basketItemKey = item => item.kind === "source-range" ? item.rangeKey : item.eventId;
const partialOrigin = "部分分析";
export const partialRun = run => run?.preparedPreview === true && run.errorCode === "analysis.coverage_gap";

export function coverageFor(run, view) {
    if (run.completedEligible) return null;
    const {verifiedWindows, plannedWindows} = view.partialCoverage || {};
    const gaps = view.unverifiedWindows;
    if (!Number.isSafeInteger(verifiedWindows) || !Number.isSafeInteger(plannedWindows)
        || verifiedWindows < 0 || verifiedWindows >= plannedWindows || !Array.isArray(gaps)
        || gaps.length !== plannedWindows - verifiedWindows || gaps.some(gap =>
            !Number.isSafeInteger(gap.startUs) || !Number.isSafeInteger(gap.endUs)
            || gap.startUs < 0 || gap.startUs >= gap.endUs || gap.endUs > run.durationUs)) {
        return null;
    }
    return {run, verifiedWindows, plannedWindows, gaps};
}

export function Coverage({reports, onRange, disabled}) {
    const reviewGap = (run, gap) => {
        onRange(run, {origin: "未核验窗口", startUs: Math.max(run.sourceClock?.videoStartUs ?? 0, gap.startUs - 1000000),
            endUs: Math.min(run.sourceClock?.videoEndUs ?? run.durationUs, gap.endUs + 1000000)});
    };
    return reports.map(({run, verifiedWindows, plannedWindows, gaps}) => html`
        <details class="group">
            <summary>${run.sourceName} · 已核验 ${verifiedWindows} / ${plannedWindows} 窗口</summary>
            <p class="hint">以下窗口未通过核验。时间取首末采样帧，邻窗可能重叠。</p>
            ${gaps.map(gap => html`<button class="btn ghost" disabled=${disabled}
                onClick=${() => reviewGap(run, gap)}>回看缺口 ${(gap.startUs / 1e6).toFixed(3)}–${(gap.endUs / 1e6).toFixed(3)} 秒</button>`)}
        </details>`);
}

function validSourceRange(run, startUs, endUs, origin) {
    return (run?.completedEligible || (origin === "时间定位" && run?.preparedPreview) || (origin === partialOrigin && partialRun(run))) && /^[a-f0-9]{32}$/.test(run.id) && /^[a-f0-9]{64}$/.test(run.sourceSha256)
        && globalThis.SourceClock.intervalReplayable(run.sourceClock, startUs, endUs) && manualFrames(startUs, endUs) >= 1;
}

export function sourceRangeItem(run, {startUs, endUs, fact, origin}) {
    if (!validSourceRange(run, startUs, endUs, origin)) return null;
    return {kind: "source-range", rangeKey: `${origin}:${run.id}:${run.sourceSha256}:${startUs}:${endUs}`,
        origin, runId: run.id, runName: run.sourceName || "", sourceSha256: run.sourceSha256, sourceDurationUs: run.durationUs,
        startUs, endUs, fact};
}

export function sourceRangeRun(item, runs) {
    const run = runs.find(row => row.id === item.runId);
    return validSourceRange(run, item.startUs, item.endUs, item.origin) && item.sourceSha256 === run.sourceSha256
        && item.sourceDurationUs === run.durationUs ? run : null;
}

function viewRows(run, view) {
    const images = Object.fromEntries((view.evidence || []).filter((e) => e.kind === "image").map((e) => [e.id, client.sameOrigin(e.url, "/api/evidence")]));
    return (view.timeline || []).map((event) => ({run, event: {...event, sourceDurationUs: view.media?.durationUs || run.durationUs}, thumb: images[event.evidenceIds?.[0]] || null}));
}

// Seconds of distinct footage: overlapping picks from one recording count once (the planner
// plays each source second at most once).
export function uniqueLength(items) {
    const byRun = new Map();
    for (const i of items) byRun.set(i.runId, [...(byRun.get(i.runId) || []), [i.startUs, i.endUs]]);
    let total = 0;
    for (const ranges of byRun.values()) {
        let end = -Infinity;
        for (const [s, e] of ranges.sort((a, b) => a[0] - b[0])) { if (e > end) { total += e - Math.max(s, end); end = e; } }
    }
    return total;
}

export function useBasket(project) {
    const [items, setItems] = useState(() => read()[project] || []);
    // The last cleared basket stays restorable until something new goes in (one misclick is cheap).
    const slot = `cleared:${project}`;
    const [cleared, setCleared] = useState(() => read()[slot] || []);
    useEffect(() => { setItems(read()[project] || []); setCleared(read()[slot] || []); }, [project]);
    const save = useCallback((next, keepCleared = false) => {
        setItems(next);
        const stored = {...read(), [project]: next};
        if (!keepCleared) { delete stored[slot]; setCleared([]); }
        write(stored);
    }, [project, slot]);
    const ids = useMemo(() => new Set(items.map(basketItemKey)), [items]);
    return {
        items, ids,
        hasSourceRanges: items.some(item => item.kind === "source-range"),
        totalUs: items.reduce((sum, i) => sum + (i.endUs - i.startUs), 0),
        uniqueUs: uniqueLength(items),
        toggle: (event, run, thumb) => {
            if (ids.has(event.eventId)) return save(items.filter((i) => i.eventId !== event.eventId));
            if (items.length >= MAX_ITEMS) return;
            const selected = clipSelection(event, event.sourceDurationUs || run.durationUs);
            if (selected.endUs <= selected.startUs) return;
            save([...items, {eventId: event.eventId, runId: run.id, sourceSha256: run.sourceSha256, runName: run.sourceName || "", startUs: selected.startUs, endUs: selected.endUs,
                analysisStartUs: selected.analysisStartUs, analysisEndUs: selected.analysisEndUs, sourceDurationUs: selected.sourceDurationUs,
                fact: factsOf(event)[0] || "", thumb: thumb || null}]);
        },
        updateRange: (eventId, range) => save(items.map((i) => i.eventId === eventId ? {...i, ...range} : i)),
        updateDialogue: (item, fact) => {
            if (ids.has(item.rangeKey)) save(items.map(i => i.rangeKey === item.rangeKey ? {...i, fact} : i), true);
        },
        toggleSourceRange: item => {
            if (ids.has(item.rangeKey)) save(items.filter(i => basketItemKey(i) !== item.rangeKey));
            else if (items.length < MAX_ITEMS) save([...items, item]);
        },
        remove: (key) => save(items.filter(i => basketItemKey(i) !== key)),
        cleared: cleared.length,
        clear: () => { const kept = items; save([], true); setCleared(kept); write({...read(), [slot]: kept}); },
        restore: () => { if (!items.length && cleared.length) save(cleared.slice(0, MAX_ITEMS)); },
    };
}

// Timelines of every finished recording, loaded once per project when search is first used.
function useAllTimelines(project, runs) {
    const cache = useRef(new Map());
    const generation = useRef(0);
    const [state, setState] = useState({loading: false, loaded: false, rows: []});
    const load = useCallback(async () => {
        const request = generation.current;
        const usable = runs.filter((r) => r.completedEligible || partialRun(r));
        setState((s) => ({...s, loading: true}));
        const rows = [];
        let coverage = null;
        for (const run of usable) {
            const partial = !run.completedEligible && partialRun(run);
            const key = `${project}|${run.id}|${partial}`;
            if (!cache.current.has(key)) cache.current.set(key, client.inspect(project, run.id, undefined, partial).catch(() => null));
            const view = await cache.current.get(key);
            if (!client.matchesInspection(view, project, run)) continue;
            if (partial) {
                coverage = coverageFor(run, view);
                if (!coverage) continue;
            }
            for (const row of viewRows(run, view)) rows.push(row);
        }
        if (request === generation.current) setState({loading: false, loaded: true, rows, coverage});
    }, [project, runs]);
    // A different project or recording list invalidates what was loaded.
    useEffect(() => { generation.current += 1; setState({loading: false, loaded: false, rows: []}); return () => { generation.current += 1; }; }, [project, runs]);
    return {...state, load};
}

function rankedCandidates(result, project, runs, query, requestedMode) {
    const known = new Map(runs.map((run) => [run.id, run]));
    if (result?.schemaVersion !== "project-search-v1" || result.project !== project || result.query !== query
        || result.mode !== requestedMode || result.topK !== SENTENCE_TOP || !Array.isArray(result.sources)
        || result.sources.length !== runs.length || !Array.isArray(result.candidates) || result.candidates.length > SENTENCE_TOP) {
        throw new Error("返回的搜索范围或排名不一致，请重新搜索。");
    }
    const sources = new Map();
    for (const source of result.sources) {
        const run = known.get(source?.runId);
        if (!run || sources.has(run.id) || source.mediaId !== run.mediaId || source.sourceSha256 !== run.sourceSha256
            || source.sourceName !== run.sourceName || source.durationUs !== run.durationUs) {
            throw new Error("返回的录像来源不一致，请刷新项目后重试。");
        }
        sources.set(run.id, run);
    }
    return result.candidates.map((candidate, index) => {
        const run = sources.get(candidate?.runId);
        if (!run || candidate.rank !== index + 1 || candidate.mediaId !== run.mediaId
            || candidate.sourceSha256 !== run.sourceSha256 || candidate.sourceName !== run.sourceName
            || !Number.isSafeInteger(candidate.startUs) || !Number.isSafeInteger(candidate.endUs)
            || candidate.startUs < 0 || candidate.endUs <= candidate.startUs || candidate.endUs > run.durationUs
            || typeof candidate.candidateId !== "string" || !candidate.candidateId
            || (candidate.eventId !== null && (typeof candidate.eventId !== "string" || !candidate.eventId))) {
            throw new Error("返回的片段来源或排名不一致，请重新搜索。");
        }
        return {candidate, run};
    });
}

function searchTiming(result) {
    const {elapsedMs, sourceValidationMs, embedding} = result;
    const embeddingMs = embedding?.elapsed_ms;
    if (![elapsedMs, sourceValidationMs, embeddingMs].every(value => Number.isSafeInteger(value) && value >= 0)) return null;
    let reused = 0;
    try {
        const count = JSON.parse(embedding.execution_details)?.memoryPassages;
        if (Number.isSafeInteger(count) && count > 0) reused = count;
    } catch { /* Older servers may omit execution details. */ }
    return {elapsedMs, sourceValidationMs, embeddingMs, reused};
}

function SearchTiming({elapsed, timing}) {
    const summary = `本机检索与候选核对 ${elapsed} 毫秒`;
    if (!timing) return html`<p class="hint">${summary}</p>`;
    return html`<details class="hint">
        <summary>${summary}</summary>
        <p>本机服务检索 ${timing.elapsedMs} 毫秒，其中原片与证据核验 ${timing.sourceValidationMs} 毫秒，语义向量处理 ${timing.embeddingMs} 毫秒。
        ${timing.reused > 0 && `已复用 ${timing.reused} 条片段文本向量。`}</p>
    </details>`;
}

export async function sentenceHits(project, runs, query, signal, requestedMode = "hybrid") {
    const result = await client.searchProject(project, runs.map((run) => run.id), query, SENTENCE_TOP, signal, requestedMode);
    const ranked = rankedCandidates(result, project, runs, query, requestedMode);
    if (signal.aborted) return null;
    const needed = new Map(ranked.map(({run}) => [run.id, run]));
    const timelines = new Map(await Promise.all([...needed.values()].map(async (run) => {
        // New servers return only the matched events from the verified search snapshot.
        // Older responses still need inspection. Never replace a supplied, mismatched view.
        const view = result.candidateViews === undefined
            ? await client.inspect(project, run.id, signal).catch(() => null)
            : result.candidateViews?.[run.id];
        return [run.id, client.matchesInspection(view, project, run) ? new Map(viewRows(run, view).map((row) => [row.event.eventId, row])) : null];
    })));
    const hits = ranked.map(({candidate, run}) => {
        const timeline = timelines.get(run.id);
        if (candidate.eventId === null) return timeline ? {candidate, run, transcript: true}
            : {candidate, run, unavailable: "无法核对语音转录对应的录像，刷新项目后重试。"};
        const row = timeline?.get(candidate.eventId);
        if (!row || row.event.startUs !== candidate.startUs || row.event.endUs !== candidate.endUs) {
            return {candidate, run, unavailable: "无法核对这段画面的时间线，刷新项目后重试。"};
        }
        return {...row, candidate};
    });
    const timing = searchTiming(result);
    const {searchId, searchSha256, mode, topK} = result;
    const review = typeof searchId === "string" && /^[a-f0-9]{32}$/.test(searchId)
        && typeof searchSha256 === "string" && /^[a-f0-9]{64}$/.test(searchSha256)
        ? {project, query, searchId, searchSha256, mode, topK, timing, runs: runs.map(({id, mediaId, sourceSha256, sourceName, durationUs}) =>
            ({runId: id, mediaId, sourceSha256, sourceName, durationUs}))}
        : null;
    return {hits, review, timing};
}

function useSentenceSearch(project, runs, availableRuns, query, scope, mode) {
    // Opening a hit can change which analysis version is preferred for the next all-recordings
    // query. Keep the submitted result tied to its exact runs while the project catalog is stable.
    const runIdentity = JSON.stringify(availableRuns.map((run) => [run.id, run.mediaId, run.sourceSha256, run.sourceName, run.durationUs]));
    const context = useMemo(() => ({}), [project, runIdentity, query, scope, mode]);
    const active = useRef(null);
    const [result, setResult] = useState(null);
    useLayoutEffect(() => () => active.current?.abort(), [context]);
    const submit = async () => {
        active.current?.abort();
        if (!query || !project || !runs.length) return;
        if (runs.length > 100) {
            setResult({context, error: "一句话搜索每次最多支持 100 段录像，请改选当前录像。"});
            return;
        }
        const controller = new AbortController();
        active.current = controller;
        setResult({context, loading: true});
        try {
            const started = performance.now();
            const search = await sentenceHits(project, runs, query, controller.signal);
            if (!controller.signal.aborted) setResult({context, ...search, runs, elapsed: Math.round(performance.now() - started)});
        } catch (error) {
            if (!controller.signal.aborted) setResult({context, error: `一句话搜索失败，请重试。${error.message}`});
        } finally {
            if (active.current === controller) active.current = null;
        }
    };
    return {result: result?.context === context ? result : null, submit};
}

function SearchHit({hit: {run, event, thumb, candidate, unavailable, transcript, matchFact}, detail, basket, onShow, onShowTranscript, onPickGap}) {
    const time = timecode(event?.startUs ?? candidate.startUs);
    const prefix = `${candidate?.rank ? `第 ${candidate.rank} 名 · ` : ""}${(run.sourceName || "").slice(0, 14)} · ${time}${detail ? ` · ${detail.label}` : ""}`;
    const selected = event ? clipSelection(event, event.sourceDurationUs) : null;
    const picked = !!event && basket.ids.has(event.eventId);
    const label = picked ? "移出片段篮" : "加入片段篮";
    const transcriptText = transcript && [candidate.displayFacts, candidate.observableFacts]
        .find((facts) => Array.isArray(facts) && typeof facts[0] === "string" && facts[0].trim())?.[0];
    const spokenRange = transcript ? sourceRangeItem(run, {...candidate, origin: "语音转录", fact: transcriptText || "语音转录片段"}) : null;
    if (event && !run.completedEligible && partialRun(run)) {
        const fact = matchFact || factsOf(event)[0] || "部分分析片段";
        const item = sourceRangeItem(run, {...event, origin: partialOrigin, fact});
        return html`<div class="hit" data-event-id=${event.eventId}>
            <button class="hit-main" aria-label="回看部分分析片段" type="button" onClick=${() => onShowTranscript(run, {...event, origin: partialOrigin})}>
                <span class="hit-text"><span class="meta">${prefix} · 部分分析</span>${fact}</span>
            </button>
            ${item && html`<${SourceRangeBasketButton} basket=${basket} item=${item} />`}
        </div>`;
    }
    return html`<div class="hit" data-rank=${candidate?.rank} data-run-id=${run.id} data-event-id=${event?.eventId ?? candidate?.eventId} data-detail-status=${detail?.status}>
        ${unavailable ? html`<span class="hit-text"><span class="meta">${prefix}</span>${unavailable}</span>` : transcript ? html`
            <button class="hit-main" type="button" aria-label="回看语音转录片段" title=${transcriptText || "仅命中语音转录"}
                onClick=${() => onShowTranscript(run, candidate)}>
                <span class="hit-text"><span class="meta">${prefix} · 仅命中语音转录</span>${transcriptText || "回看语音转录片段"}</span>
            </button>
            ${spokenRange && html`<${SourceRangeBasketButton} basket=${basket} item=${spokenRange} />`}` : html`
            <button class="hit-main" onClick=${() => onShow(run, event, detail && !candidate ? event : null)} title=${factsOf(event).join("；")}>
                <span class="hit-thumb" style=${{backgroundImage: thumb ? `url("${thumb}")` : "none"}}></span>
                <span class="hit-text"><span class="meta">${prefix} · 取景 ${((selected.endUs - selected.startUs) / 1e6).toFixed(1)} 秒</span>${factsOf(event)[0] || ""}</span>
            </button>
            <button class="icon-btn" aria-pressed=${picked} aria-label=${label} title=${label}
                onClick=${() => basket.toggle(event, run, thumb)}>${picked ? "✓" : "+"}</button>
            ${onPickGap && html`<button class="btn ghost" type="button" onClick=${() => onPickGap(run, event)}>带回原方案</button>`}`}
    </div>`;
}

function SentenceHits({result, basket, onShow, onShowTranscript, onPickGap}) {
    const [details, setDetails] = useState(null);
    const hits = result.hits || [];
    return html`
        ${result.elapsed != null && html`<${SearchTiming} elapsed=${result.elapsed} timing=${result.timing} />`}
        ${result.review && hits.length > 0 && html`<${SearchDetailCheck} search=${result.review} hits=${hits} onResult=${setDetails} />`}
        <div class="hits" aria-live="polite">
            ${result.loading ? html`<p class="note">正在本机搜索片段…</p>` : result.error ? html`<p class="note" role="alert">${result.error}</p>`
                : html`<p class="hint">${hits.length ? `找到 ${hits.length} 条候选，按检索排名显示，请回看确认。` : "没有找到合适的片段，试试描述可见动作，或切换录像范围。"}</p>`}
            ${hits.map(hit => html`<${SearchHit} key=${hit.candidate.candidateId} hit=${hit} detail=${details?.get(hit.candidate.candidateId)}
                basket=${basket} onShow=${onShow} onShowTranscript=${onShowTranscript} onPickGap=${onPickGap} />`)}
        </div>`;
}

async function detailHits(project, results, signal) {
    const needed = new Map(results.map(({run}) => [run.id, run]));
    const timelines = new Map(await Promise.all([...needed.values()].map(async run => {
        const view = await client.inspect(project, run.id, signal).catch(() => null);
        return [run.id, client.matchesInspection(view, project, run) ? new Map(viewRows(run, view).map(item => [item.event.eventId, item])) : null];
    })));
    return results.map(({run, row, detail}) => {
        const hit = timelines.get(run.id)?.get(row.eventId);
        const event = hit?.event;
        if (!event || event.startUs !== row.startUs || event.endUs !== row.endUs
            || JSON.stringify(event.evidenceIds) !== JSON.stringify(row.evidenceIds)) {
            return {run, detail, candidate: row, unavailable: "无法核对这段画面的时间线，刷新项目后重试。"};
        }
        return {...hit, detail};
    });
}

export function SourceRangeBasketButton({basket, item}) {
    const picked = basket.ids.has(item.rangeKey);
    const label = picked ? "移出片段篮" : "加入片段篮";
    return html`<button class="icon-btn" type="button" aria-pressed=${picked} aria-label=${label} title=${label}
        onClick=${() => basket.toggleSourceRange(item)}>${picked ? "✓" : "+"}</button>`;
}

export function ClipSearch({project, runs, runId, basket, onShow, onShowTranscript, seed = null, onPickGap = null}) {
    const [query, setQuery] = useState("");
    const [scope, setScope] = useState("current");
    const [mode, setMode] = useState("literal");
    usePrefill("search", ({text, search}) => {
        if (text || search === "dialogue") setQuery(text || "");
        setMode(search);
    });
    const planRuns = seed?.target?.sourceRunIds;
    useEffect(() => {
        if (seed?.target?.browseCandidates) {
            setMode("literal"); setQuery("");
            setScope(seed.target.run ? "current" : planRuns?.length ? "plan" : "all");
        }
        else if (seed?.text) {
            setMode("literal"); setQuery(seed.text);
            setScope(planRuns?.length ? "plan" : "all");
        }
        else setScope(value => value === "plan" ? "current" : value);
    }, [seed?.at]);
    const scopedRuns = useMemo(() => scope === "all" ? recordingRuns(runs, runId)
        : runs.filter(r => scope === "plan" ? planRuns?.includes(r.id) : r.id === runId), [runs, runId, scope, planRuns]);
    const all = useAllTimelines(project, scopedRuns);
    const searchText = query.trim();
    const sentenceMode = mode === "sentence";
    const detailMode = mode === "detail";
    const timed = mode === "time" || mode === "dialogue";
    const timeRuns = scope === "all" ? runs : scopedRuns;
    const timeKey = JSON.stringify([project, scope, mode, timeRuns.map(r => [r.id, r.mediaId, r.sourceSha256, r.durationUs, r.completedEligible, r.preparedPreview, r.errorCode])]);
    const usable = scopedRuns.filter((run) => run.completedEligible);
    const partial = scope === "current" && scopedRuns.some(run => !run.completedEligible && partialRun(run));
    const literalAvailable = usable.length > 0 || partial;
    const availableRuns = scope === "all" ? runs.filter((run) => run.completedEligible) : usable;
    const sentence = useSentenceSearch(project, usable, availableRuns, searchText, scope, mode);
    useEffect(() => {
        if (mode === "literal" && (searchText || partial) && !all.loaded && !all.loading) void all.load();
    }, [mode, searchText, partial, all.loaded, all.loading, all.load]);
    const terms = searchText.toLowerCase().split(/\s+/).filter(Boolean);
    const hits = useMemo(() => (terms.length ? all.rows.flatMap(row => {
        const facts = factsOf(row.event);
        const text = (partial ? facts : [...facts, ...(row.event.mechanicTags || []), row.event.uncertainty || ""]).join(" ").toLowerCase();
        if (!terms.every(term => text.includes(term))) return [];
        const matchFact = partial ? facts.find(fact => terms.some(term => fact.toLowerCase().includes(term))) : null;
        return [{...row, matchFact}];
    }) : []), [all.rows, query]);
    return html`<div class="clip-search">
        <label class="form-row">搜索范围<select class="select" aria-label="搜索范围" value=${scope} onChange=${(e) => setScope(e.currentTarget.value)}>
            ${planRuns?.length ? html`<option value="plan">原方案的分析版本</option>` : null}
            <option value="current">当前录像</option><option value="all">全部录像（可跨游戏）</option>
        </select></label>
        <label class="form-row">搜索方式<select class="select" aria-label="搜索方式" value=${mode} onChange=${(e) => setMode(e.currentTarget.value)}>
            <option value="literal">关键词匹配</option><option value="sentence">一句话搜索</option><option value="detail">细节条件核对</option><option value="time">时间定位</option><option value="dialogue">对白原文</option>
        </select></label>
        ${timed && html`<${TimeSearch} key=${timeKey} dialogue=${mode === "dialogue"} project=${project} runs=${timeRuns} scope=${scope} selectedId=${runId} onShow=${onShow}
            query=${query} onQuery=${setQuery} basket=${basket} onRange=${onShowTranscript} />`}
        ${!timed && !detailMode && looksTimed(searchText) && html`<button type="button" class="btn ghost" onClick=${() => setMode("time")}>用时间定位查找</button>`}
        ${!timed && !detailMode && html`<input class="input" type="search" value=${query} onInput=${(e) => setQuery(e.currentTarget.value)}
            onKeyDown=${(e) => { if (sentenceMode && e.key === "Enter" && !e.isComposing && !sentence.result?.loading) { e.preventDefault(); void sentence.submit(); } }}
            placeholder=${sentenceMode ? "例如：角色开大招击倒对手" : "搜索片段，例如：跳跃 金币"} aria-label="搜索片段" />`}
        ${!timed && !detailMode && (partial ? html`<p class="note">当前录像有分析缺口。关键词匹配只读已核验窗口，命中可入篮并直接剪辑。${all.loaded && !all.coverage ? " 无法核对覆盖范围，请刷新录像状态。" : ""}</p>`
            : !usable.length ? html`<p class="note">${unanalyzedSearchNote()}</p>` : null)}
        ${partial && mode === "literal" && all.coverage?.run.id === runId && html`
            <${Coverage} reports=${[all.coverage]} onRange=${onShowTranscript} />`}
        ${timed ? null : detailMode ? (!usable.length || usable.length > 100 ? html`<p class="note">${usable.length
            ? "每次最多核对 100 段录像，请缩小范围。" : "所选范围需要至少一段已完整分析的录像。"}</p>` : html`
            <${SearchDetailCheck} key=${JSON.stringify([project, scope, usable.map(run => [run.id, run.sourceSha256, run.mediaId, run.sourceName, run.durationUs]).sort()])}
                project=${project} runs=${usable} resolveRows=${(rows, signal) => detailHits(project, rows, signal)}
                renderRows=${rows => html`<div class="hits">${rows.map(hit => html`<${SearchHit} key=${hit.event?.eventId ?? hit.candidate?.eventId}
                    hit=${hit} detail=${hit.detail} basket=${basket} onShow=${onShow} onShowTranscript=${onShowTranscript} onPickGap=${onPickGap} />`)}</div>`} />`)
        : sentenceMode ? html`
            <button class="btn" type="button" onClick=${sentence.submit} disabled=${!searchText || !project || !usable.length || !!sentence.result?.loading}>一句话搜索</button>
            ${sentence.result?.review && html`<${SearchReview} key=${sentence.result.review.searchId}
                search=${sentence.result.review} hits=${sentence.result.hits} runs=${sentence.result.runs} elapsed=${sentence.result.elapsed} onShow=${onShow} onShowTranscript=${onShowTranscript} />`}
            ${usable.length && sentence.result ? html`<${SentenceHits}
                key=${sentence.result.review ? `${sentence.result.review.searchId}:${sentence.result.review.searchSha256}` : "unsaved"}
                result=${sentence.result} basket=${basket} onShow=${onShow} onShowTranscript=${onShowTranscript} onPickGap=${onPickGap} />` : null}` : terms.length && literalAvailable ? html`<div class="hits">
            ${all.loading || !all.loaded ? html`<p class="note">正在读取所有录像的分析片段…</p>`
                : html`<p class="hint">${partial && !all.coverage ? "无法读取部分分析，请刷新录像状态后重试。" : hits.length ? `找到 ${hits.length} 段（按分析描述匹配，未经人工核对）` : "没有匹配的片段，换个词试试。"}</p>`}
            ${hits.slice(0, 60).map((hit) => html`<${SearchHit} key=${hit.event.eventId} hit=${hit} basket=${basket} onShow=${onShow} onShowTranscript=${onShowTranscript} onPickGap=${onPickGap} />`)}
        </div>` : null}
    </div>`;
}

// Manual plans use whole 30 fps output frames.
const manualFrames = (startUs, endUs) => Math.floor((endUs - startUs) * 30 / 1e6);

function basketClips(items, runs) {
    if (!items.length || !runs || items.length > maxClips) return [];
    const byId = new Map(runs.map(run => [run.id, run]));
    const clips = [];
    for (const item of items) {
        const {runId, startUs, endUs} = item;
        const run = byId.get(runId);
        const sourceRange = item.kind === "source-range";
        // Older baskets identified the recording by its original run ID and source duration.
        if (!validSourceRange(run, startUs, endUs, item.origin)
            || ((sourceRange || item.sourceSha256 !== undefined) && item.sourceSha256 !== run.sourceSha256)
            || ((sourceRange || item.sourceDurationUs !== undefined) && item.sourceDurationUs !== run.durationUs)) return [];
        clips.push({runId, sourceSha256: run.sourceSha256, startUs, endUs});
    }
    return clips;
}

function duplicateManualRange(clips) {
    // The manual plan cuts whole frames at 30 fps. Two ranges can end on the same frame.
    const intervals = clips.map(({sourceSha256, startUs, endUs}) =>
        `${sourceSha256}:${startUs}:${manualFrames(startUs, endUs)}`);
    return new Set(intervals).size < intervals.length;
}

export function BasketList({basket, availableItems, canUsePlan, project, game, runs, onShow, onUse, onOpen}) {
    const clips = useMemo(() => basketClips(availableItems, runs), [availableItems, runs]);
    const plan = useManualPlan(project, game, clips, onOpen);
    const blocked = !runs ? "等待当前项目的录像列表。" : !availableItems.length
        ? "恢复素材后即可使用这些片段。" : availableItems.length > maxClips
        ? `直接剪辑最多支持 ${maxClips} 段，请移出部分片段。` : !clips.length
            ? "有片段的原片或入出点无法使用。请调整选段到实际画面内并保留至少一帧，或重新选择片段。"
            : duplicateManualRange(clips) ? "有片段使用同一个原片区间，请调整入出点或移出其中一段。" : "";
    return html`<div class="basket">
        <div class="section-label">片段篮（${basket.items.length} 段 · ${(basket.totalUs / 1e6).toFixed(1)} 秒）</div>
        ${basket.items.length ? html`
            ${basket.items.map((item) => html`<div class="hit" key=${basketItemKey(item)}>
                <button class="hit-main" onClick=${() => onShow(item)} title=${item.fact}>
                    <span class="hit-thumb" style=${{backgroundImage: item.thumb ? `url("${item.thumb}")` : "none"}}></span>
                    <span class="hit-text"><span class="meta">${item.runName.slice(0, 14)} · ${timecode(item.startUs)} · ${((item.endUs - item.startUs) / 1e6).toFixed(1)} 秒${item.origin ? ` · ${item.origin}` : ""}</span>${item.fact}</span>
                </button>
                <button class="icon-btn" aria-label="移出片段篮" title="移出片段篮" disabled=${plan.busy} onClick=${() => basket.remove(basketItemKey(item))}>×</button>
            </div>`)}
            <p class="hint">${basket.hasSourceRanges
                ? "点开可回看。原片选段可直接剪辑，在剪辑页调整入出点。"
                : "短观察点建议取前后画面作为选段；点开可回看并调整入点、出点。描述只对应分析区间，扩展画面请回看确认。"}</p>
            ${availableItems.length > 0 && availableItems.length < basket.items.length &&
                html`<p class="hint">剪辑和新方案只用可用片段。已移除素材的片段会留在篮里。</p>`}
            <div class="actions-row">
                <button class="btn" onClick=${onUse} disabled=${plan.busy || !runs || !canUsePlan}>用片段篮生成方案</button>
                <button class="btn" type="button" onClick=${plan.submit} disabled=${plan.busy || !!blocked}
                    title="按片段篮顺序把当前入出点放入剪辑时间轴">用片段篮直接剪辑</button>
                <button class="btn ghost" onClick=${basket.clear} disabled=${plan.busy}>清空</button>
            </div>
            ${plan.busy && html`<p class="hint" role="status">正在准备剪辑…</p>`}
            ${blocked && html`<p class="hint">${blocked}</p>`}
            ${plan.message && html`<p class="hint" role="alert">${plan.message}</p>`}`
            : html`<p class="note">搜索或在时间轴上选中片段，点“加入片段篮”（快捷键 B）。生成方案时可以只用篮里的片段。</p>
                ${basket.cleared ? html`<p class="hint">已清空 ${basket.cleared} 段 · <button type="button" class="btn ghost" onClick=${basket.restore}>恢复</button></p>` : null}`}
    </div>`;
}
