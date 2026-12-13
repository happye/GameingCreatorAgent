// Local timing diagnostics only. The independent ten-slot benchmark owns formal scoring.
import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";

const html = htm.bind(h);
const interval = row => ({startUs: row.startUs, endUs: row.endUs});
const rangeText = row => [row.startUs, row.endUs].map(v => v / 1000000).join("–") + " 秒";
const fraction = ({count, total}) => total ? count + "/" + total : "未测";

function parseReferences(input, run, parse) {
    const seen = new Set(), rows = [];
    const range = value => {
        const part = parse(value);
        if (!Number.isSafeInteger(part.end) || !globalThis.SourceClock.intervalReplayable(run.sourceClock, part.start, part.end))
            throw Error("请填写画面范围内的起止秒数，如 2–4。");
        return {startUs: part.start, endUs: part.end};
    };
    for (const [i, line] of input.split(/\r?\n/).entries()) {
        if (!line.trim()) continue;
        try {
            const [query, expected, event, extra] = line.split(/[|｜\t]/).map(x => x.trim());
            if (!query || !expected || extra !== undefined) throw Error("每行填写 查询 | 区间，可加第三列事件原始区间。");
            const spec = parse(query);
            const key = JSON.stringify(spec);
            if (seen.has(key)) throw Error("重复的查询，请把多个区间列在同一行。");
            seen.add(key);
            const refs = expected === "无" ? [] : expected.split(/[,，]/).map(range);
            if (new Set(refs.map(rangeText)).size !== refs.length) throw Error("参考区间重复。");
            if (event && (!spec.order || !refs.length)) throw Error("第三列仅给有匹配的首次或末次查询。");
            rows.push({query, spec, refs, target: event ? range(event) : null});
        } catch (e) { throw Error("第 " + (i + 1) + " 行 · " + e.message); }
    }
    if (!rows.length) throw Error("请先填写查询与事前参考。");
    return rows;
}

function iou(a, b) {
    const overlap = Math.min(a.endUs, b.endUs) - Math.max(a.startUs, b.startUs);
    return Math.max(0, overlap) / (Math.max(a.endUs, b.endUs) - Math.min(a.startUs, b.startUs));
}

// Maximum matching prevents both double-counting one hit and greedily losing a second match.
function matchEvidence(matches, refCount) {
    const owners = Array(refCount).fill(-1);
    const assign = (rank, seen) => matches[rank].some((score, ref) => {
        if (score < 0.5 || seen.has(ref)) return false;
        seen.add(ref);
        if (owners[ref] !== -1 && !assign(owners[ref], seen)) return false;
        owners[ref] = rank;
        return true;
    });
    matches.forEach((_, rank) => assign(rank, new Set()));
    return owners.map(rank => rank < 0 ? null : rank + 1);
}

export function compareTime(row, group) {
    const {refs, target} = row;
    const hits = group.hits.map((hit, i) => ({
        rank: i + 1, ...interval(hit), clipped: hit.clipped, gap: !!hit.gap,
        anchor: hit.anchor && {...interval(hit.anchor), eventId: hit.anchor.eventId},
    }));
    const reason = group.unverified || group.coverage ? "分析覆盖不完整"
        : group.unavailable || "";
    const base = {...row, hits, note: group.note, reason};
    if (reason) return {...base, metrics: null};
    if (!refs.length) return {...base, metrics: {falsePositive: hits.length > 0}};
    const scores = hits.slice(0, 10).map(hit => refs.map(ref => iou(hit, ref)));
    const best = scores.map(values => Math.max(...values));
    const anchor = hits[0]?.anchor;
    return {...base, metrics: {
        hit5: best.slice(0, 5).some(v => v >= 0.5), hit10: best.some(v => v >= 0.5),
        hit10Strict: best.some(v => v >= 0.7), bestIoU: Math.max(0, ...best),
        evidenceRanks: matchEvidence(scores, refs.length),
        orderCorrect: !target ? null : !!anchor && (anchor.startUs === anchor.endUs
            ? anchor.startUs >= target.startUs && anchor.startUs < target.endUs : iou(anchor, target) >= 0.5),
    }};
}

function summarize(rows) {
    const metrics = rows.map(row => row.metrics).filter(Boolean);
    const rate = name => {
        const flags = metrics.map(m => m[name]).filter(v => typeof v === "boolean");
        return {count: flags.filter(Boolean).length, total: flags.length};
    };
    const ranks = metrics.flatMap(m => m.evidenceRanks?.length > 1 ? m.evidenceRanks : []);
    return {hit5: rate("hit5"), hit10: rate("hit10"), hit10Strict: rate("hit10Strict"),
        evidenceRecall10: {count: ranks.filter(Boolean).length, total: ranks.length},
        falsePositive: rate("falsePositive"), orderCorrect: rate("orderCorrect"),
        unscored: rows.length - metrics.length};
}

function download(report) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2) + "\n"], {type: "application/json"}));
    a.download = "time-review-" + report.runId.slice(0, 8) + "-" + Date.now() + ".json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function TimeReport({report, play}) {
    const m = report.summary;
    const [index, choose] = useState(0);
    const row = report.rows[index];
    const label = ({reason, metrics: s}) => reason || ("falsePositive" in s ? (s.falsePositive ? "误报" : "正确无匹配")
        : !s.hit10 ? "未命中" : s.orderCorrect === false ? "事件顺序不符" : "命中");
    return html`<section aria-label="时间对照结果">
        <p role="status">前 5 命中 ${fraction(m.hit5)} · 前 10 命中 ${fraction(m.hit10)} · 严格 ${fraction(m.hit10Strict)}
            <br />多区间召回 ${fraction(m.evidenceRecall10)} · 无匹配误报 ${fraction(m.falsePositive)}
            <br />首末事件正确 ${fraction(m.orderCorrect)} · 未计分 ${m.unscored} 条</p>
        <button class="btn ghost" type="button" onClick=${() => download(report)}>下载时间对照报告</button>
        <select class="select" aria-label="查看对照查询" value=${index} onChange=${e => choose(Number(e.currentTarget.value))}>
            ${report.rows.map((r, i) => html`<option value=${i}>${i + 1} · ${label(r)} · ${r.query}</option>`)}
        </select>
        <p class="hint">${row.query} · ${label(row)} ${row.note}
            ${row.metrics?.bestIoU != null && " · 前十最高交并比 " + row.metrics.bestIoU.toFixed(3)}</p>
        ${row.refs.map((ref, i) => html`<button type="button" class="btn ghost" onClick=${() => play(ref)}>
            参考 ${rangeText(ref)}${row.metrics ? (row.metrics.evidenceRanks[i] ? " · 第 " + row.metrics.evidenceRanks[i] + " 位" : " · 未匹配") : ""}</button>`)}
        ${row.target && html`<button type="button" class="btn ghost" onClick=${() => play(row.target)}>事件参考 ${rangeText(row.target)}</button>`}
        ${row.hits.slice(0, 10).map(hit => html`<button type="button" class="btn ghost" onClick=${() => play(hit)}>
            第 ${hit.rank} 位 ${rangeText(hit)}${hit.gap ? " · 含缺口" : ""}</button>`)}
    </section>`;
}

function useTimeReferences(project, run) {
    const clock = run?.sourceClock;
    // Reference times belong to original footage. Never reload scores or old search hits.
    const key = clock && /^[a-f0-9]{64}$/.test(run.sourceSha256) && project
        ? "studio-time-refs-v1:" + JSON.stringify([project, run.sourceSha256,
            run.durationUs, clock.videoStartUs, clock.videoEndUs]) : null;
    const [draft, setDraft] = useState(() => {
        try {
            const text = key && localStorage.getItem(key);
            return {text: text || "", note: text ? "已恢复本机的原片参考，需重新对照当前版本。" : ""};
        } catch { return {text: "", note: "浏览器存储不可用，请自行保留参考。"}; }
    });
    const previous = useRef(draft.text);
    const update = text => {
        let note = "当前输入未保存，请先复制到本机文件。";
        try {
            if (key && (localStorage.getItem(key) || "") === previous.current) {
                if (text) localStorage.setItem(key, text);
                else localStorage.removeItem(key);
                previous.current = text;
                note = text ? "原片参考已保存在本机浏览器。" : "本机参考已清空。";
            } else if (key) note = "其他页面已修改参考，本页未覆盖。请复制当前内容后刷新。";
        } catch { /* Keep the current input editable when storage is unavailable. */ }
        setDraft({text, note});
    };
    return [draft, update];
}

export function TimeReview({project, run, parse, search, onRange}) {
    const [{text, note}, setText] = useTimeReferences(project, run);
    const [state, setState] = useState({});
    const pending = useRef(null);
    useLayoutEffect(() => () => pending.current?.abort(), []);
    if (!run || !run.sourceClock) return null;
    const compare = async () => {
        if (pending.current) return;
        const ctrl = new AbortController();
        pending.current = ctrl;
        try {
            const rows = parseReferences(text, run, parse);
            const started = performance.now();
            const submittedAt = new Date().toISOString();
            setState({busy: true});
            const results = await search(rows.map(row => row.spec), ctrl.signal);
            if (ctrl.signal.aborted) return;
            const scored = rows.map((row, i) => compareTime(row, results[i]));
            const {sourceSha256, mediaId, sourceName, durationUs} = run;
            setState({report: {schemaVersion: "studio-time-review-v1", purpose: "development", project,
                sourceSha256, mediaId, sourceName, durationUs, runId: run.id, submittedAt,
                videoStartUs: run.sourceClock.videoStartUs, videoEndUs: run.sourceClock.videoEndUs,
                elapsedMs: Math.round(performance.now() - started),
                gaps: results[0].coverage?.gaps.map(interval) || [], rows: scored, summary: summarize(scored)}});
        } catch (e) { if (!ctrl.signal.aborted) setState({error: e.message}); }
        finally { if (pending.current === ctrl) pending.current = null; }
    };
    return html`<details class="time-review">
        <summary>用事前标注检查时间定位</summary>
        <p class="hint">仅对照当前录像「${run.sourceName}」 · ${run.id.slice(0, 8)}。每行一题，支持从表格粘贴。此处只做本机试测，不提交正式人评。</p>
        <p class="hint">查询 | 期望片段起止秒（多个用逗号，无匹配填“无”） | 首次或末次事件本身的区间（选填）。请在看搜索结果前记录。</p>
        <textarea class="input" rows="4" aria-label="时间定位事前参考" value=${text} disabled=${state.busy}
            placeholder=${"首次采集前2秒 | 3-5 | 5-6\n采集前后1秒 | 4-7,9-12\n最后一次跳跃 | 无"}
            onInput=${e => {setText(e.currentTarget.value);setState({});}}></textarea>
        <p class="hint">同一项目、原片和时钟共用参考草稿。只保存输入，不保留分数。<span role="status">${note}</span></p>
        <button type="button" class="btn ghost" disabled=${!text.trim() || state.busy} onClick=${compare}>批量对照</button>
        ${text && !state.busy && html`<button type="button" class="btn ghost" onClick=${() => {
            if (confirm("清空该项目这条原片在本机浏览器中的参考及当前对照结果？")) { setText(""); setState({}); }
        }}>清空参考</button>`}
        ${state.busy && html`<button type="button" class="btn ghost" onClick=${() => {pending.current?.abort();pending.current = null;setState({});}}>取消对照</button>`}
        ${state.error && html`<p role="alert">${state.error}</p>`}
        ${state.report && html`<${TimeReport} key=${state.report.submittedAt} report=${state.report}
            play=${r => onRange(run, {...r, origin: "时间对照"})} />`}
        <p class="hint">按原片时序，前 5 和前 10 至少一段交并比达 0.5 即命中，严格为前 10 达 0.7。多个区间逐一匹配，每段最多算一次。首末按事件区间交并比 0.5 核对。未填或缺覆盖不计。请在修改或切换录像前下载报告。</p>
    </details>`;
}
