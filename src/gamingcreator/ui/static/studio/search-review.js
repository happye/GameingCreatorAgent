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

// The daily review is separate from the formal benchmark. Count identical usable
// events or source intervals once, without rewriting the user's original judgment.
function countReview(slots, judgments) {
    const counted = new Set(), duplicates = new Map();
    let reviewed = 0, manualDuplicates = 0;
    for (const slot of slots) {
        const judgment = judgments[slot.rank];
        if (slot.status !== "available" || !judgment) continue;
        reviewed++;
        if (judgment === "duplicate") manualDuplicates++;
        if (judgment !== "useful") continue;
        const match = slot.comparisons.find(row => counted.has(row.rank)
            && ["同一分析事件", "同一原片区间"].includes(row.relation));
        if (match) duplicates.set(slot.rank, match.rank);
        else counted.add(slot.rank);
    }
    return {reviewed, useful: counted.size, repeated: manualDuplicates + duplicates.size, duplicates};
}

function reviewDocument(search, slots, draft, elapsed) {
    const {judgments, misses, restoredFrom} = draft;
    const {useful, repeated, duplicates} = countReview(slots, judgments);
    return {schemaVersion: "studio-search-review-v1", ...search, misses, searchAndResolveMs: elapsed,
        useful, repeated, restoredFrom, savedAt: new Date().toISOString(),
        slots: slots.map(slot => ({...slot, judgment: judgments[slot.rank] || null,
            ...(duplicates.has(slot.rank) ? {duplicateOf: duplicates.get(slot.rank)} : {})}))};
}

function readReview(key) {
    try { return localStorage.getItem(key) || ""; }
    catch { return null; }
}

function priorReview(raw, search, slots, runs) {
    if (!raw) return null;
    try {
        const doc = JSON.parse(raw);
        if (doc.schemaVersion !== "studio-search-review-v1" || doc.project !== search.project
            || doc.query !== search.query || !/^[a-f0-9]{32}$/.test(doc.searchId)
            || !/^[a-f0-9]{64}$/.test(doc.searchSha256) || !Array.isArray(doc.slots)) return null;
        const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
        const valid = doc.mode === search.mode && doc.topK === search.topK && same(doc.runs, search.runs)
            && doc.slots.length === slots.length && doc.slots.every(({judgment, duplicateOf, ...slot}, i) =>
                same(slot, slots[i]) && (judgment === null || (slot.status === "available"
                    && ["useful", "duplicate", "not-useful"].includes(judgment))))
            && Array.isArray(doc.misses) && doc.misses.every(row => {
                const run = runs.find(r => r.id === row.runId);
                return run && run.sourceSha256 === row.sourceSha256 && run.mediaId === row.mediaId
                    && run.sourceName === row.sourceName && typeof row.reason === "string"
                    && globalThis.SourceClock.intervalReplayable(run.sourceClock, row.startUs, row.endUs);
            });
        return {doc, valid};
    } catch { return null; }
}

function useReviewDraft(search, slots, runs, elapsed) {
    const key = "studio-search-review-v1:" + JSON.stringify([search.project, search.query]);
    const [raw, setRaw] = useState(() => readReview(key));
    const [initial] = useState(() => priorReview(raw, search, slots, runs));
    const [draft, setDraft] = useState({judgments: {}, misses: []});
    const [note, setNote] = useState("");
    const [pending, setPending] = useState(initial);
    const save = next => {
        setDraft(next);
        try {
            if (raw === null || readReview(key) !== raw) throw Error();
            const data = JSON.stringify(reviewDocument(search, slots, next, elapsed));
            localStorage.setItem(key, data);
            setRaw(data);
            setNote("本次判断和已记录的漏检已存到本机。");
        } catch {
            setNote("存储不可用或其他页面已修改记录。当前输入仅在本页，请下载留存。");
        }
    };
    const restore = () => {
        const {searchId, searchSha256, slots: previous, misses} = pending.doc;
        const judgments = Object.fromEntries(previous.map(slot => [slot.rank, slot.judgment]));
        setPending(null);
        save({judgments, misses, restoredFrom: {searchId, searchSha256}});
    };
    const clear = () => {
        if (!confirm("清空本机该项目此查询的回看判断和漏检记录？已下载的文件不变。")) return;
        try {
            if (raw === null || readReview(key) !== raw) throw Error();
            localStorage.removeItem(key);
            setRaw(""); setPending(null); setDraft({judgments: {}, misses: []}); setNote("已清空。");
        } catch { setNote("无法清空，请检查浏览器存储或刷新后重试。"); }
    };
    return {draft, save, note, pending, restore, clear, start: () => setPending(null)};
}

function downloadReview(data) {
    const doc = {...data, exportedAt: new Date().toISOString()};
    const url = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 2) + "\n"], {type: "application/json;charset=utf-8"}));
    const link = document.createElement("a");
    link.href = url;
    link.download = `studio-search-review-${doc.searchId}.json`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function ReviewSlot({slot, hit, judgment, duplicateOf, pending, onJudgment, onShow, onShowTranscript}) {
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
        ${duplicateOf && html`<p class="hint">与第 ${duplicateOf} 名重复，保留判断，计分只算一次。</p>`}
        ${unavailable ? html`<div class="note">${unavailable}</div>` : html`
            <div class="actions-row">
                <button type="button" class="btn ghost" onClick=${show}>回看原片</button>
                <select class="select" disabled=${!!pending} aria-label=${`第 ${rank} 名人工判断`} value=${judgment || ""}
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
    const slots = reviewSlots(hits, search.topK);
    const {draft, save, note, pending, restore, clear, start} = useReviewDraft(search, slots, runs, elapsed);
    const {misses, judgments} = draft;
    const counts = countReview(slots, judgments);
    const available = slots.filter(slot => slot.status === "available").length;
    const setJudgment = (rank, judgment) => save({...draft, judgments: {...judgments, [rank]: judgment}});
    const setMisses = next => save({...draft, misses: next});
    return html`<details class="search-review">
        <summary>回看前 10 名</summary>
        <p class="hint">每个项目按查询词保存最近一次回看。重搜后可继续相同结果的判断。正式验收单独计分。</p>
        ${pending && html`<div class="field">
            <p class="hint">${pending.valid ? "上次的录像版本和排名一致，可恢复判断与漏检。"
                : "录像、顺序或可用状态已变化，不能沿用旧判断。"} 开始新判断并修改后会覆盖上次记录。</p>
            ${pending.valid && html`<button class="btn ghost" type="button" onClick=${restore}>恢复上次回看</button>`}
            <button class="btn ghost" type="button" onClick=${() => downloadReview(pending.doc)}>下载上次记录</button>
            <button class="btn ghost" type="button" onClick=${start}>重新判断</button>
        </div>`}
        <p class="hint" role="status">已判断 ${counts.reviewed} / ${available} · 可用 ${counts.useful} / ${search.topK} · 重复 ${counts.repeated} · 缺位 ${search.topK - hits.length}</p>
        ${note && html`<p class="hint">${note}</p>`}
        ${!pending && html`<button type="button" class="btn ghost" onClick=${() => downloadReview(reviewDocument(search, slots, draft, elapsed))}>下载本次回看记录</button>
            <${MissedMoments} runs=${runs} misses=${misses} setMisses=${setMisses} onShow=${onShowTranscript} />`}
        ${(pending || note) && html`<button type="button" class="btn ghost" onClick=${clear}>清空本机回看记录</button>`}
        <p class="hint">同一事件只算一次，缺位和重复记零。<a href="/acceptance" target="_blank" rel="noopener">打开正式验收流程</a></p>
        <ol class="hits" style=${{listStyle: "none", padding: 0}}>
            ${slots.map((slot, index) => html`<${ReviewSlot} key=${slot.rank} slot=${slot} hit=${hits[index]}
                pending=${pending} duplicateOf=${counts.duplicates.get(slot.rank)} judgment=${judgments[slot.rank]} onJudgment=${setJudgment} onShow=${onShow} onShowTranscript=${onShowTranscript} />`)}
        </ol>
    </details>`;
}
