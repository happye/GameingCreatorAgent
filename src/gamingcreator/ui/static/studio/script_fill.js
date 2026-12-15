// Measured speech slots, explicitly selected source ranges. No semantic claims.
import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {checkedClip} from "./script_drafts.js";

const html = htm.bind(h);
const seconds = us => String(us / 1e6);
const microseconds = text => {
    if (typeof text !== "string" || !/^\d{1,5}(?:\.\d{1,6})?$/.test(text)) return NaN;
    const [whole, fraction = ""] = text.split(".");
    return Number(whole) * 1e6 + Number(fraction.padEnd(6, "0"));
};

export function sourceIdentity(run) {
    const clock = SourceClock.clockCandidates({sourceClock:run?.sourceClock})[0];
    if (!clock || !/^[0-9a-f]{32}$/.test(run.id) || !/^[0-9a-f]{64}$/.test(run.sourceSha256)
        || run.durationUs !== clock.durationUs || run.removed || !(run.completedEligible || run.preparedPreview)) {
        throw Error("来源已变化或缺少可核对的原片时钟，请刷新后重选。");
    }
    return [run.id, run.mediaId, run.sourceSha256, run.sourceName, run.durationUs, run.status,
        run.completedEligible, run.preparedPreview, clock];
}

function selectedRanges(selected, runs, identities) {
    const seen = new Set();
    if (!selected.length) throw Error("请至少勾选一段原片。");
    return selected.map(({id, start, end}, index) => {
        const run = runs.find(item => item.id === id);
        identities.set(id, sourceIdentity(run));
        if (seen.has(run.sourceSha256)) throw Error("同一原片只能勾选一次。");
        seen.add(run.sourceSha256);
        const startUs = microseconds(start), endUs = microseconds(end);
        if (!SourceClock.intervalReplayable(run.sourceClock, startUs, endUs)) {
            throw Error(`来源 ${index + 1} 的入点或截止超出原片、顺序不对或不是有效秒数（最多六位小数）。`);
        }
        return {run, cursor:startUs, endUs};
    });
}

// Half-open original times, including picks for *later* sentences. Never steal
// occupied frames or borrow a fractional microsecond to squeeze in the last shot.
function nextSlot(source, frames, fps, occupied) {
    const {run, cursor, endUs} = source;
    const duration = Math.ceil(frames * 1e6 / fps);
    let start = cursor;
    for (const clip of occupied) {
        if (clip.sourceSha256 !== run.sourceSha256 || clip.endUs <= start) continue;
        if (start + duration <= clip.startUs) break;
        start = clip.endUs;
    }
    if (start + duration > endUs) return null;
    return {runId:run.id, sourceSha256:run.sourceSha256, startUs:start, endUs:start + duration};
}

export function orderedFill(rows, runs, selected, fps) {
    const identities = new Map(), occupied = [], additions = [];
    const ranges = selectedRanges(selected, runs, identities);
    for (const row of rows) {
        if (!row.choice) continue;
        const original = checkedClip(row.choice, row, runs, occupied, fps);
        if (!original) throw Error("已有画面的原片或时长无法核对，已停止填空。");
        identities.set(original.run.id, sourceIdentity(original.run));
        occupied.push(original.clip);
    }
    occupied.sort((a, b) => a.startUs - b.startUs);
    let source = 0;
    const next = rows.map((row, index) => {
        if (row.choice) return row;
        for (let i = source; i < ranges.length; i++) {
            const clip = nextSlot(ranges[i], row.frames, fps, occupied);
            if (!clip) continue;
            const {run} = ranges[i];
            if (!checkedClip({clip}, row, runs, occupied, fps)
                || Math.floor((clip.endUs - clip.startUs) * fps / 1e6) !== row.frames) {
                throw Error("无法按原片时钟保留整句帧数，未填入。");
            }
            source = i;
            ranges[i].cursor = clip.endUs;
            // Cursors advance monotonically, one cursor per source hash.
            additions.push({index, clip, source:i + 1, name:run.sourceName});
            return {...row, choice:{clip, name:run.sourceName, clock:run.sourceClock, url:run.videoUrl,
                manual:true, sequential:true, eventId:JSON.stringify(clip)}};
        }
        return row;
    });
    const gaps = next.flatMap((row, i) => row.choice ? [] : [i + 1]);
    const identity = JSON.stringify([Array.from(identities.values()), additions, gaps,
        rows.map(row => [row.startFrame, row.frames, row.choice?.clip])]);
    return {rows:next, additions, gaps, identity};
}

export function ScriptFill({runs, rows, fps, disabled, onApply}) {
    const [selected, setSelected] = useState([]);
    const [preview, setPreview] = useState(null);
    const [error, setError] = useState("");
    const reset = next => { setSelected(next); setPreview(null); setError(""); };
    useLayoutEffect(() => reset([]), [rows]);
    useLayoutEffect(() => { if (disabled) setPreview(null); }, [disabled]);
    const toggle = run => {
        if (selected.some(item => item.id === run.id)) return reset(selected.filter(item => item.id !== run.id));
        reset([...selected, {id:run.id, start:seconds(run.sourceClock.videoStartUs), end:seconds(run.sourceClock.videoEndUs)}]);
    };
    const change = (index, key, value) => reset(selected.with(index, {...selected[index], [key]:value}));
    const review = () => {
        try { setPreview(orderedFill(rows, runs, selected, fps)); setError(""); }
        catch (reason) { setPreview(null); setError(reason.message); }
    };
    return html`<details class="script-fill" onToggle=${event => { if (!event.currentTarget.open) reset([]); }}>
        <summary>顺序填空（非语义）</summary>
        <p class="hint">本机免费，不分析画面。按勾选顺序从入点向后取景，跳过已选区间，当前录像放不下整句才换下一段。
            可提前设截止秒，让下一段更早接上。已有镜头不变；没有合适时长会留空。</p>
        ${runs.map(run => html`<label class="check" key=${run.id}><input type="checkbox"
            disabled=${disabled || !run.sourceClock} checked=${selected.some(item => item.id === run.id)}
            onChange=${() => toggle(run)} />${run.sourceName} · ${run.sourceSha256.slice(0, 10)}</label>`)}
        ${selected.map(({id,start,end}, i) => html`<div class="actions-row" key=${id}>
            <strong>来源 ${i + 1} · ${runs.find(run => run.id === id)?.sourceName}</strong>
            ${[["start","入点秒",start],["end","截止秒",end]].map(([key,label,value]) => html`
                <label>${label} <input class="input" type="number" min="0" step="0.000001" disabled=${disabled}
                    aria-label=${"来源 " + (i+1) + " " + label} value=${value} onInput=${e => change(i,key,e.currentTarget.value)} /></label>`)}
        </div>`)}
        <div class="actions-row">
            <button type="button" class="btn ghost" disabled=${disabled || !selected.length} onClick=${review}>预览顺序填空</button>
            <button type="button" class="btn ghost" disabled=${disabled} onClick=${() => reset([])}>取消填空</button>
        </div>
        ${error && html`<p class="note" role="alert">${error}</p>`}
        ${preview && html`<section aria-label="顺序填空预览">
            <p>拟填 ${preview.additions.length} 镜 · 仍缺 ${preview.gaps.length} 镜。只按时长取景，不代表与台词相符。</p>
            <ol>${preview.additions.map(({index,clip,source,name}) => html`<li key=${index}>第 ${index+1} 段 · 来源 ${source} ${name} · ${seconds(clip.startUs)}–${seconds(clip.endUs)} 秒</li>`)}</ol>
            ${preview.gaps.length > 0 && html`<p class="note">第 ${preview.gaps.join("、")} 段没有足够的连续画面。请另选范围或手动补齐。</p>`}
            <button type="button" class="btn" disabled=${disabled || !preview.additions.length}
                onClick=${() => onApply(selected,preview)}>采用顺序填空</button>
        </section>`}
    </details>`;
}

// This is one extra picture slot. Never append artificial speech, pad a subtitle,
// or change any of the sample-derived boundaries to reach the requested time.
export function endingRow(rows, targetSeconds, fps) {
    if (!Number.isSafeInteger(targetSeconds) || targetSeconds < 1 || targetSeconds > 86400) {
        throw Error("请输入 1 到 86400 之间的整数秒。");
    }
    const last = rows.at(-1);
    if (!last || last.tail || fps !== 30) throw Error("请先核对逐句旁白。");
    const startFrame = last.startFrame + last.frames;
    const frames = targetSeconds * fps - startFrame;
    if (frames < 0) throw Error("目标短于原旁白画面时长，不会裁掉台词。");
    if (!frames) return null;
    if (rows.length >= 100) throw Error("首版最多 100 镜，已没有收尾位置。");
    const durationUs = rows.reduce((total, row) => total + Math.ceil(row.frames * 1e6 / fps), Math.ceil(frames * 1e6 / fps));
    if (durationUs > 86400e6) throw Error("逐镜折算后超过 24 小时，请缩短目标。");
    return {tail:true, startFrame, frames, text:`无旁白收尾 · ${frames} 帧`, keyword:"", choice:null};
}

export function ScriptTail({result, fps, disabled, onSet}) {
    const [time, setTime] = useState("90");
    const {rows, tailSeconds} = result;
    const target = /^\d{1,5}$/.test(time) ? Number(time) : NaN;
    let proposed, error;
    if (!tailSeconds) {
        try { proposed = endingRow(rows, target, fps); }
        catch (reason) { error = reason.message; }
    }
    return html`<details class="script-tail">
        <summary>无旁白收尾${tailSeconds ? ` · 总长 ${tailSeconds} 秒（${tailSeconds * fps} 帧）` : ""}</summary>
        <p class="hint">只在末尾增加一个镜头，不改变原录音、字幕和已有选段。需手选或顺序填入一段连续画面，原片声音保留。</p>
        ${tailSeconds ? html`<p>最后一镜 ${rows.at(-1).frames} 帧。移除时一并取消这一镜的选段。</p>
            <button type="button" class="btn ghost" disabled=${disabled} onClick=${() => onSet(null)}>移除无旁白收尾</button>`
            : html`<label>目标总秒数 <input class="input" type="number" min="1" max="86400" step="1"
                    aria-label="目标总秒数" disabled=${disabled} value=${time} onInput=${e => setTime(e.currentTarget.value)} /></label>
                <p class=${error ? "note" : "hint"}>${error || (proposed
                    ? `原分镜 ${proposed.startFrame} 帧，待补 ${proposed.frames} 帧，合计 ${target * fps} 帧。`
                    : `当前已是 ${target * fps} 帧，无需补收尾。`)}</p>
                <button type="button" class="btn ghost" disabled=${disabled || !proposed}
                    onClick=${() => onSet(target)}>添加无旁白收尾</button>`}
    </details>`;
}
