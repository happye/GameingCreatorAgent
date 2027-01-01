// Time queries use source microseconds. A matching description is a lead, never a full-film verdict.
import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {dialogueRows, DialogueEdit} from "./dialogue.js";
import {TimeReview} from "./time-review.js";
import {groupRecordings} from "./recordings.js";
import {Coverage, coverageFor, partialRun, sourceRangeItem, SourceRangeBasketButton} from "./basket.js";

const html = htm.bind(h);
const seconds = us => (us / 1e6).toFixed(3);
const hint = "例如 00:12–00:18、片尾5秒、首次攻击前2秒、语音「你很能打」后3秒";
const second = 1000000;

function timestamp(text) {
    const parts = text.replace(/^第/, "").replace(/秒$/, "").replace(/分/, ":").split(":");
    if (parts.length > 3 || !/^\d+(?:\.\d{1,6})?$/.test(parts.at(-1))
        || parts.slice(0, -1).some(value => !/^\d+$/.test(value))
        || parts.slice(1).some(value => Number(value) >= 60)) throw Error("时间格式有误。" + hint);
    const us = Math.round(parts.reduce((n, v) => n * 60 + Number(v), 0) * second);
    if (!Number.isSafeInteger(us)) throw Error("时间过长，请检查输入。");
    return us;
}

export function timeRequest(text) {
    const query = text.trim().replace(/\s+/g, "").replaceAll("：", ":").replace(/^(?:帮我)?(?:定位到|跳到|找到|找一下|找|取|从)/, "");
    const range = query.match(/^((?:第)?[\d:.分]+秒?)(?:到|至|[-–—~～])((?:第)?[\d:.分]+秒?)$/);
    if (range) {
        const start = timestamp(range[1]), end = timestamp(range[2]);
        if (start >= end) throw Error("结束时间必须晚于开始时间。");
        return {start, end};
    }
    if (/^第?[\d:.分]+秒?$/.test(query)) {
        const start = timestamp(query);
        return {start, end: start + 3 * second};
    }
    const edge = query.match(/^(片头|开头|最初|前|片尾|结尾|最后|后)(?:的)?(\d+(?:\.\d{1,6})?)(秒|分钟)$/);
    if (edge) {
        const length = timestamp(edge[2]) * (edge[3] === "秒" ? 1 : 60);
        if (!length || !Number.isSafeInteger(length)) throw Error("请输入大于零的有效时长。");
        return {length, tail: /片尾|结尾|最后|后/.test(edge[1])};
    }
    const relative = query.match(/^(首次|第一次|最后一次|末次)?(?:的)?(语音|画面)?(.+?)(?:之)?(前后|前|后)(?:的)?(\d+(?:\.\d{1,6})?)秒$/);
    const ordered = query.match(/^(首次|第一次|最后一次|末次)(?:的)?(语音|画面)?(.+)$/);
    const match = relative || ordered;
    if (!match) throw Error(hint);
    const term = match[3].replace(/^[「“"]|[」”"]$/g, "").toLowerCase();
    const length = relative ? timestamp(match[5]) : null;
    if (!term || length === 0 || /^(第\d+次|每次|最后一次|首次|第一次)/.test(term)) throw Error(hint);
    return {term, kind: match[2] || "画面", order: match[1] ? (/最后|末次/.test(match[1]) ? -1 : 1) : 0,
        side: match[4], length};
}

export function looksTimed(text) {
    return /^(?:第?\d+(?:[:：分]|\.\d+秒|\d*秒(?:$|到|至|[-–—]))|片头|片尾|开头|结尾|最后一次|首次|第一次|末次)|(?:前|后)(?:的)?\d+(?:\.\d+)?秒$/.test(text.trim());
}

// Match an affirmative occurrence, not just the first mention. Keep the original
// observation for review; a fallback tag cannot override contrary facts.
const contrast = /[，,；;。！？!?\n]|但是?|然而|不过|随后|接着|而后|却/;
const negative = /没|未(?!来)|无法|不(?!断|停|时)|并非|无(?!敌|限|伤|效操作|清晰游戏内容)|看不到|可能|疑似|似乎|预告|即将|将于|将在|计划|未来|敬请期待|(?:^|\D)[零0]\s*(?:次|个)\s*$/;
const deniedAfter = /^\s*["”」』']?\s*(?:(?:数(?:量)?|次数|画面|功能|模式|操作|释放|特效)\s*)?(?:(?:[、和与或及][^、和与或及]{1,8}){1,6}[均都皆])?(?:也|都|均|皆|并|还|尚|暂时?|目前|已)*\s*(?:失败|未|没有|不存在|不可用|不可见|不支持|不开放|不开启|禁用|下线|关闭|(?:(?:仅|只)(?:为|是|在)?)?预告|即将|将在|将于|预计|计划|未来|敬请期待|[:=]?\s*(?:为|是)?\s*[零0](?!\d))/;
// Compare the entire number even when a Chinese phrase touches its first or last digit.
export function matchingText(text) {
    return text.normalize("NFKC").toLowerCase().replace(
        /(?<!\d)(?<!\d[.,])\d{1,3}(?:,\d{3})+(?!\d|,\d)/g, n => n.replaceAll(",", ""));
}

export function supportedFact(event, term, requireConsistent = false, trace) {
    const target = matchingText(term).trim();
    if (!target) return null;
    const facts = event.displayFacts || event.observableFacts || [];
    let mentioned = false, first = null;
    // Ordinary search can show a positive occurrence among conflicting leads.
    // An automatic dual substitution must instead reject any contrary mention.
    const groups = requireConsistent ? [[...facts, ...(event.observableFacts || [])]] : [facts, event.mechanicTags || []];
    for (const group of groups) {
        for (const line of group) {
            for (const clause of matchingText(line).split(contrast)) {
                for (let i = clause.indexOf(target); i >= 0; i = clause.indexOf(target, i + target.length)) {
                    const end = i + target.length;
                    if (/^\d/.test(target) && /\d\.?$/.test(clause.slice(Math.max(0, i - 2), i))) continue;
                    if (/\d$/.test(target) && /^\.?\d/.test(clause.slice(end, end + 2))) continue;
                    if (/^[a-z0-9]+$/.test(target) && /[a-z0-9]/.test((clause[i - 1] || "") + (clause[end] || ""))) continue;
                    mentioned = true;
                    if (!negative.test(clause.slice(Math.max(0, i - 24), i))
                        && !deniedAfter.test(clause.slice(end, end + 32))) {
                        if (!requireConsistent) return line;
                        first ??= line;
                    } else if (requireConsistent) {
                        if (trace) trace.conflicts++;
                        return null;
                    }
                }
            }
        }
        if (mentioned) return first;
    }
    return null;
}

function anchors(view, spec) {
    const speech = spec.kind === "语音";
    const rows = speech ? view.transcripts || [] : view.timeline;
    const found = [];
    for (const row of rows) {
        const corrected = row.dialogue?.corrected;
        const spoken = typeof row.text === "string" && (row.text.toLowerCase().includes(spec.term)
            || corrected?.toLowerCase().includes(spec.term)) && row.text.trim();
        const fact = speech ? spoken : supportedFact(row, spec.term);
        if (!fact || !Number.isSafeInteger(row.startUs) || !Number.isSafeInteger(row.endUs)
            || row.startUs < 0 || row.startUs > row.endUs || row.endUs > view.media.durationUs) continue;
        found.push({fact, dialogue: row.dialogue, uncertainty: speech ? row.uncertainty : undefined, eventId: speech ? null : row.eventId, startUs: row.startUs, endUs: row.endUs});
    }
    found.sort((a, b) => a.startUs - b.startUs || a.endUs - b.endUs);
    return spec.order ? (spec.order < 0 ? found.slice(-1) : found.slice(0, 1)) : found;
}

function dialogueFact(anchor, corrected) {
    return corrected ? "已校对 · " + corrected : anchor.fact + (anchor.uncertainty ? "（" + anchor.uncertainty + "）" : "");
}

function locate(run, spec, anchor) {
    const clock = run.sourceClock;
    const lo = clock.videoStartUs, hi = clock.videoEndUs;
    let {start, end, length, side} = spec;
    let fact = "原片时间定位";
    if (anchor) {
        const {startUs, endUs} = anchor;
        fact = spec.kind + " " + seconds(startUs) + "–" + seconds(endUs) + " 秒 · " + anchor.fact;
        if (spec.dialogue) {
            start = startUs; end = endUs;
            fact = dialogueFact(anchor, anchor.dialogue.corrected);
        } else if (side === "前") { start = startUs - length; end = startUs; }
        else if (side === "后") { start = endUs; end = endUs + length; }
        else {
            const pad = length ?? Math.max(0, Math.ceil((3 * second - endUs + startUs) / 2));
            start = startUs - pad; end = endUs + pad;
        }
    } else if (length) {
        start = spec.tail ? hi - length : lo;
        end = spec.tail ? hi : lo + length;
    }
    const startUs = Math.max(lo, start), endUs = Math.min(hi, end);
    if (!globalThis.SourceClock.intervalReplayable(clock, startUs, endUs)) return null;
    return {startUs, endUs, fact, anchor, origin: spec.dialogue && run.completedEligible ? "语音转录" : "时间定位", clipped: startUs !== start || endUs !== end};
}

async function searchBatch(project, run, specs, signal) {
    const partial = !run.completedEligible && partialRun(run);
    if (!(run.preparedPreview || run.completedEligible) || !run.sourceClock
        || run.sourceClock.durationUs !== run.durationUs) throw Error("原片时钟不可用，请先准备录像。");
    let coverage, view;
    if (partial || (run.completedEligible && specs.some(spec => spec.term || spec.dialogue))) {
        view = await client.inspect(project, run.id, signal, partial);
        if (!client.matchesInspection(view, project, run)) throw Error("录像身份已变化，请刷新后重试。");
        if (partial) coverage = coverageFor(run, view);
    }
    if (view?.transcripts && specs.some(spec => spec.dialogue)) {
        view = {...view, transcripts: dialogueRows(project, run, view.transcripts)};
    }
    return specs.map(spec => findInRun(run, view, spec, coverage));
}

function findInRun(run, view, spec, coverage) {
    const anchored = spec.term || spec.dialogue;
    if (anchored && !run.completedEligible && !coverage) {
        const note = "没有可核验的分析范围，可按时间直接找原片。";
        return {run, hits: [], note, unavailable: note, unverified: true};
    }
    const unavailable = !anchored ? "" : spec.kind === "语音"
        ? (!view.transcripts?.length ? "没有可核对的语音转录" : "")
        : (!view.timeline?.length ? "没有可核对的事件记录" : "");
    const matches = anchored && !unavailable ? anchors(view, spec) : anchored ? [] : [null];
    const hits = matches.map(anchor => locate(run, spec, anchor)).filter(Boolean);
    for (const hit of hits) {
        hit.gap = coverage?.gaps.some(gap => gap.startUs < hit.endUs && gap.endUs > hit.startUs);
    }
    const note = unavailable || (!matches.length ? "已有记录中没有匹配。" : hits.length < matches.length
        ? (matches.length - hits.length) + " 个区间超出可播放画面。" : "");
    return {run, hits, note, coverage, unavailable: unavailable || (matches.length && !hits.length ? note : ""), unverified: !run.completedEligible && !coverage};
}

function TimeGroup({group, basket, onRange, onShow, onCorrect}) {
    const {run, hits, note, coverage, unverified} = group;
    const [limit, setLimit] = useState(10);
    return html`<section data-time-run=${run.id}>
        <strong>${run.sourceName}</strong> <span class="hint">版本 ${run.id.slice(0, 8)}</span>
        ${coverage && html`<${Coverage} reports=${[coverage]} onRange=${onRange} />`}
        ${unverified && html`<p class="hint">整段未核验，仅定位原片。</p>`}
        ${note && html`<p class="note">${note}</p>`}
        ${hits.slice(0, limit).map(hit => {
            const item = sourceRangeItem(run, hit);
            return html`<div class="hit">
                <button class="hit-main" type="button" onClick=${() => onRange(run, hit)} title=${hit.fact}>
                    <span class="hit-text"><span class="meta">回看 ${seconds(hit.startUs)}–${seconds(hit.endUs)} 秒${hit.clipped ? " · 已截到画面边界" : ""}${hit.gap ? " · 含未核验窗口" : ""}</span>${hit.fact}</span>
                </button>
                ${hit.anchor?.eventId && run.completedEligible && html`<button type="button" class="btn ghost"
                    onClick=${() => onShow(run, hit.anchor)}>核对动作</button>`}
                ${item ? html`<${SourceRangeBasketButton} basket=${basket} item=${item} />` : "不足一帧"}
            </div>
            ${hit.anchor?.dialogue && html`<${DialogueEdit} key=${hit.anchor.dialogue.slot}
                anchor=${hit.anchor} onSaved=${text => {
                    const fact = dialogueFact(hit.anchor, text);
                    onCorrect(group, hit, fact, text);
                    if (item) basket.updateDialogue(item, fact);
                }} />`}`;
        })}
        ${hits.length > limit && html`<button type="button" class="btn ghost" onClick=${() => setLimit(limit + 10)}>更多匹配（余 ${hits.length - limit}）</button>`}
    </section>`;
}

function chooseTimeRuns(runs, selectedId) {
    return groupRecordings(runs).map(({runs: group}) =>
        group.find(r => r.id === selectedId && (r.completedEligible || r.preparedPreview))
        || group.find(r => r.completedEligible) || group.find(partialRun)
        || group.find(r => r.preparedPreview) || group[0]);
}

export function TimeSearch({dialogue, project, runs, scope, query, basket, onRange, onQuery, onShow, selectedId}) {
    const [result, setResult] = useState(null);
    const active = useRef(null);
    useLayoutEffect(() => () => active.current?.abort(), []);
    const submit = async event => {
        event.preventDefault();
        active.current?.abort();
        const control = new AbortController();
        active.current = control;
        const started = performance.now();
        try {
            const spec = dialogue ? {dialogue: true, kind: "语音", term: query.trim().toLowerCase()} : timeRequest(query);
            const selected = scope === "all" ? chooseTimeRuns(runs, selectedId) : runs;
            if (!selected.length) throw Error("请先选择录像。");
            const groups = [];
            for (const run of selected) {
                setResult({loading: true, text: "正在核对 " + (groups.length + 1) + " / " + selected.length});
                try { groups.push((await searchBatch(project, run, [spec], control.signal))[0]); }
                catch (error) { groups.push({run, hits: [], note: error.message}); }
                if (control.signal.aborted) return;
            }
            setResult({groups, elapsed: Math.round(performance.now() - started), spec});
        } catch (error) { setResult({error: error.message}); }
    };
    const selected = runs.find(r => r.id === selectedId);
    const changed = scope === "all" && selected && result?.groups?.some(({run}) =>
        run.sourceSha256 && run.sourceSha256 === selected.sourceSha256 && run.id !== selectedId);
    const correct = (group, hit, fact, corrected) => {
        const next = {...hit, fact, anchor: {...hit.anchor, dialogue: {...hit.anchor.dialogue, corrected}}};
        setResult(previous => ({...previous, groups: previous.groups.map(g => g !== group ? g
            : {...g, hits: g.hits.map(row => row === hit ? next : row)})}));
    };
    const current = scope === "current" ? runs.find(r => r.id === selectedId) : null;
    return html`<form onSubmit=${submit}>
        <input type="search" class="input" aria-label="搜索片段" value=${query} placeholder=${dialogue ? "输入台词，留空浏览全部对白" : "输入时间或事件"}
            onInput=${event => { active.current?.abort(); setResult(null); onQuery(event.currentTarget.value); }} />
        <p class="hint">${dialogue ? "查识别原文和本机校对稿。原片转录不变，直接剪辑后可在镜头字幕处采用校对稿。"
            : hint + "。单个时间点向后取 3 秒。画面按已有描述和标签匹配，语音按转录原文匹配。"}</p>
        <button class="btn" disabled=${(!dialogue && !query.trim()) || !!result?.loading}>${dialogue
            ? (query.trim() ? "查找对白" : "浏览全部对白") : "按时间定位"}</button>
        ${result?.loading && html`<button class="btn ghost" type="button" onClick=${() => { active.current?.abort(); setResult(null); }}>取消</button>`}
        ${result?.error && html`<p role="alert">${result.error}</p>`}
        ${result?.loading && html`<p role="status">${result.text}</p>`}
        ${result?.groups && html`<div class="hits">
            <p class="hint" role="status">找到 ${result.groups.reduce((n, group) => n + group.hits.length, 0)} 段 · 读取与定位 ${result.elapsed} 毫秒</p>
            ${!dialogue && result.spec.term && html`<p class="hint">按每条录像的已存匹配排序。采样可能遗漏，不能证明全片首次或最后一次。请回看原片确认。</p>`}
            ${changed && html`<p class="note warn" role="status">已切换分析版本。下方保留上次结果，重新定位可使用当前版本。</p>`}
            ${result.groups.map(group => html`<${TimeGroup} key=${group.run.id} group=${group} onCorrect=${correct} basket=${basket} onRange=${onRange} onShow=${onShow} />`)}
        </div>`}
        ${!dialogue && current && html`<${TimeReview} project=${project} run=${current} parse=${timeRequest} onRange=${onRange}
            search=${(specs, signal) => searchBatch(project, current, specs, signal)} />`}
    </form>`;
}
