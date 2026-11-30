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

function downloadReview(search, slots, judgments) {
    const doc = {schemaVersion: "studio-search-review-v1", ...search, exportedAt: new Date().toISOString(),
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

export function SearchReview({search, hits, onShow, onShowTranscript}) {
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
        <button type="button" class="btn ghost" onClick=${() => downloadReview(search, slots, judgments)}>下载本次回看记录</button>
        <ol class="hits" style=${{listStyle: "none", padding: 0}}>
            ${slots.map((slot, index) => html`<${ReviewSlot} key=${slot.rank} slot=${slot} hit=${hits[index]}
                judgment=${judgments[slot.rank]} onJudgment=${setJudgment} onShow=${onShow} onShowTranscript=${onShowTranscript} />`)}
        </ol>
    </details>`;
}
