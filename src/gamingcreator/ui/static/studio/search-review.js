import {h} from "../vendor/preact.module.js";
import {useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";

const html = htm.bind(h);
const seconds = (us) => (us / 1e6).toFixed(6);
const hasCandidateText = (facts) => Array.isArray(facts) && typeof facts[0] === "string" && facts[0].trim();

function comparison(hit, earlier) {
    const {candidate, event} = hit;
    const other = earlier.candidate;
    if (candidate.sourceSha256 !== other.sourceSha256) return null;
    const sameRun = candidate.runId === other.runId;
    if (sameRun && candidate.eventId && candidate.eventId === other.eventId) return "同一分析事件";
    if (candidate.startUs === other.startUs && candidate.endUs === other.endUs) return "同一原片区间";
    if (sameRun && event?.evidenceIds?.some(id => earlier.event?.evidenceIds?.includes(id))) return "共享观察证据";
    if (candidate.startUs < other.endUs && other.startUs < candidate.endUs) return "原片区间重叠";
    return null;
}

function reviewSlots(hits, topK) {
    return Array.from({length: topK}, (_, index) => {
        const hit = hits[index];
        if (!hit) return {rank: index + 1, status: "missing", candidate: null};
        const {candidate, run, unavailable} = hit;
        const {rank, candidateId, eventId, startUs, endUs} = candidate;
        const {id: runId, mediaId, sourceSha256, sourceName} = run;
        return {
            rank,
            status: unavailable ? "unavailable" : "available",
            candidate: {candidateId, eventId, runId, mediaId, sourceSha256, sourceName, startUs, endUs, kind: eventId === null ? "transcript" : "event"},
            comparisons: hits.slice(0, index).flatMap(earlier => {
                const relation = comparison(hit, earlier);
                return relation ? [{rank: earlier.candidate.rank, relation}] : [];
            }),
        };
    });
}

function downloadReview(search, slots, judgments, misses, elapsed) {
    const doc = {schemaVersion: "studio-search-review-v1", ...search, misses, searchAndResolveMs: elapsed, exportedAt: new Date().toISOString(),
        slots: slots.map(slot => ({...slot, judgment: judgments[slot.rank] || null}))};
    const url = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 2) + "\n"], {type: "application/json;charset=utf-8"}));
    const link = document.createElement("a");
    link.href = url;
    link.download = `studio-search-review-${search.searchId}.json`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function ReviewSlot({slot, hit, judgment, onJudgment, onShow, onShowTranscript}) {
    const {rank, candidate, comparisons} = slot;
    if (!candidate) return html`<li data-review-rank=${rank}>第 ${rank} 名 · 缺位</li>`;
    const {run, event, unavailable, transcript} = hit;
    const fact = [event?.displayFacts, event?.observableFacts, hit.candidate.displayFacts, hit.candidate.observableFacts]
        .find(hasCandidateText)?.[0];
    const show = () => transcript ? onShowTranscript(run, candidate) : onShow(run, event, candidate);
    return html`<li data-review-rank=${rank}>
        <div>第 ${rank} 名 · ${candidate.sourceName}${transcript ? " · 语音转录" : ""}</div>
        <div class="hint">原片 ${seconds(candidate.startUs)}–${seconds(candidate.endUs)} 秒</div>
        ${fact && html`<div>${fact}</div>`}
        ${comparisons.length > 0 && html`<div class="hint">${comparisons.map(({rank, relation}) => `与第 ${rank} 名${relation}`).join("；")}</div>`}
        ${unavailable ? html`<div class="note">${unavailable}</div>` : html`
            <div class="actions-row">
                <button type="button" class="btn ghost" onClick=${show}>回看原片</button>
                <select class="select" aria-label=${`第 ${rank} 名人工判断`} value=${judgment || ""}
                    onChange=${e => onJudgment(rank, e.currentTarget.value)}>
                    <option value="">待判断</option><option value="useful">可用</option>
                    <option value="not-useful">不可用</option><option value="duplicate">重复</option>
                </select>
            </div>`}
    </li>`;
}

function MissedMoments({runs, misses, setMisses, onShow}) {
    const [id, setId] = useState(runs[0]?.id);
    const [start, setStart] = useState("");
    const [end, setEnd] = useState("");
    const [reason, setReason] = useState("");
    const run = runs.find(row => row.id === id);
    const parse = value => /^\d+(?:\.\d{1,6})?$/.test(value) ? Math.round(Number(value) * 1e6) : null;
    const startUs = parse(start), endUs = parse(end);
    const valid = run && globalThis.SourceClock.intervalReplayable(run.sourceClock, startUs, endUs);
    const repeated = misses.some(row => row.runId === id && row.startUs === startUs && row.endUs === endUs);
    const show = (source, a, b) => onShow(source, {startUs: a, endUs: b, origin: "待核对的漏检"});
    const add = () => {
        if (!valid || !reason.trim() || repeated) return;
        setMisses([...misses, {runId: id, sourceSha256: run.sourceSha256, mediaId: run.mediaId,
            sourceName: run.sourceName, startUs, endUs, reason: reason.trim()}]);
        setStart(""); setEnd(""); setReason("");
    };
    return html`<details>
        <summary>记录漏掉的画面（${misses.length}）</summary>
        <p class="hint">按原片秒数填写。记录随本次回看一起下载，不改变原排名和评分。</p>
        <label>录像<select class="select" aria-label="漏检录像" value=${id}
            onChange=${e => { setId(e.currentTarget.value); setStart(""); setEnd(""); setReason(""); }}>
            ${runs.map(row => html`<option value=${row.id}>${row.sourceName}</option>`)}
        </select></label>
        <div class="pair even">
            <input class="input" aria-label="漏检入点秒" placeholder="入点秒" value=${start} onInput=${e => setStart(e.currentTarget.value)} />
            <input class="input" aria-label="漏检出点秒" placeholder="出点秒" value=${end} onInput=${e => setEnd(e.currentTarget.value)} />
        </div>
        ${start && end && !valid && html`<p role="alert">请按可播放画面填写递增秒数，最多六位小数。</p>`}
        ${repeated && html`<p class="hint">此区间已记录。</p>`}
        <input class="input" aria-label="漏检说明" placeholder="这段出现了什么？" maxlength="500" value=${reason} onInput=${e => setReason(e.currentTarget.value)} />
        <div class="actions-row">
            <button type="button" class="btn ghost" disabled=${!valid} onClick=${() => show(run, startUs, endUs)}>核对区间</button>
            <button type="button" class="btn ghost" disabled=${!valid || !reason.trim() || repeated} onClick=${add}>记录漏检</button>
        </div>
        ${misses.map((row, i) => html`<div class="field">
            <button type="button" class="btn ghost" onClick=${() => show(runs.find(r => r.id === row.runId), row.startUs, row.endUs)}>
                ${row.sourceName} · ${seconds(row.startUs)}–${seconds(row.endUs)} 秒</button>
            ${row.reason}
            <button class="btn ghost" type="button" onClick=${() => setMisses(misses.filter(item => item !== row))}>移除此条</button>
        </div>`)}
    </details>`;
}

export function SearchReview({search, hits, runs, elapsed, onShow, onShowTranscript}) {
    const [misses, setMisses] = useState([]);
    const [judgments, setJudgments] = useState({});
    const slots = reviewSlots(hits, search.topK);
    const reviewed = Object.values(judgments).filter(Boolean);
    const count = (value) => reviewed.filter(judgment => judgment === value).length;
    const available = slots.filter(slot => slot.status === "available").length;
    const setJudgment = (rank, judgment) => setJudgments(old => ({...old, [rank]: judgment}));
    return html`<details class="search-review">
        <summary>回看前 10 名</summary>
        <p class="hint">当前查询的人工回看记录。正式验收使用固定测试集。请在重新搜索、离开素材页或刷新前下载记录。</p>
        <p class="hint" role="status">已判断 ${reviewed.length} / ${available} · 可用 ${count("useful")} / ${search.topK} · 重复 ${count("duplicate")} · 缺位 ${search.topK - hits.length}</p>
        <button type="button" class="btn ghost" onClick=${() => downloadReview(search, slots, judgments, misses, elapsed)}>下载本次回看记录</button>
        <${MissedMoments} runs=${runs} misses=${misses} setMisses=${setMisses} onShow=${onShowTranscript} />
        <p class="hint">同一事件只算一次，缺位和重复记零。<a href="/acceptance" target="_blank" rel="noopener">打开正式验收流程</a></p>
        <ol class="hits" style=${{listStyle: "none", padding: 0}}>
            ${slots.map((slot, index) => html`<${ReviewSlot} key=${slot.rank} slot=${slot} hit=${hits[index]}
                judgment=${judgments[slot.rank]} onJudgment=${setJudgment} onShow=${onShow} onShowTranscript=${onShowTranscript} />`)}
        </ol>
    </details>`;
}
