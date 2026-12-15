// Non-semantic rough assembly from whole recordings. Existing verified hits are
// protected; a title in a file name identifies a chapter, never a gameplay event.
import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {checkedClip} from "./script_drafts.js";
import {endingRow, sourceIdentity} from "./script_fill.js";
import {useAudition} from "./music_sketches.js";

const html = htm.bind(h);
// Speech engines often need two-digit titles spelled out. Keep other names literal.
const numerals = "零一二三四五六七八九";
const normal = text => text.normalize("NFKC").toLowerCase()
    .replace(/[零一二三四五六七八九十]+/gu, raw => {
        const tens = /^([一二三四五六七八九]?)十([一二三四五六七八九]?)$/.exec(raw);
        return tens ? String((numerals.indexOf(tens[1]) || 1) * 10 + numerals.indexOf(tens[2])) : raw;
    }).replace(/[^\p{L}\p{N}]/gu, "");

export function assemblySources(runs, ids) {
    const selected = runs.filter(run => ids.includes(run.id));
    if (!ids.length || selected.length !== ids.length || new Set(selected.map(run => run.id)).size !== ids.length
        || new Set(selected.map(run => run.sourceSha256)).size !== ids.length) {
        throw Error("请重新选择可用且不重复的原片。");
    }
    // Stable order independent of recording import time or checkbox order.
    selected.sort((a,b) => a.sourceSha256 < b.sourceSha256 ? -1 : 1);
    return {selected, identity: JSON.stringify(selected.map(sourceIdentity))};
}

// Prefer a specific sequel name over its contained stem. If unrelated titles
// share a recording, don't let their order or the source hash decide the title.
function chapterIndex(titles, runs, complete) {
    const matched = new Map(), unused = new Set();
    for (const run of runs) {
        const name = normal(run.sourceName.replace(/\.[^.]*$/, ""));
        const keys = [...titles].filter(key => key && name.includes(key));
        if (!keys.length) { unused.add(run.id); continue; }
        const unique = keys.find(key => keys.every(other => key.includes(other)));
        if (!unique || keys.some(key => name.split(unique).some(part => part.includes(key)))) {
            throw Error(`原片「${run.sourceName}」包含多个章节名，未自动分配。`);
        }
        if (!matched.has(unique)) matched.set(unique, []);
        matched.get(unique).push(run.id);
    }
    const missing = [...titles].filter(key => !matched.has(key));
    const infer = complete && matched.size > 0 && missing.length === 1 && missing[0] && unused.size === 1;
    return {matched, inferred:infer ? unused : null};
}

// Names announced in the locked narration, not a chapter inferred from filenames.
export function declaredGameNames(rows, timeline, runs, methods) {
    const titles = rows.map(row => {
        const labels = [...row.text.matchAll(/《([^《》]+)》/gu)];
        return labels.length === 1 ? labels[0][1].trim() : "";
    });
    const known = runs.filter(run => !run.removed && timeline.some(clip =>
        clip.runId === run.id && clip.sourceSha256 === run.sourceSha256));
    const {matched} = chapterIndex(new Set(titles.filter(Boolean).map(normal)), known, false);
    const shown = new Set();
    return titles.flatMap((title, index) => {
        const key = normal(title), item = timeline[index];
        if (!title || shown.has(key) || methods[index] === "inferred" || !matched.get(key)?.includes(item.runId)) return [];
        shown.add(key);
        return [{title, clipId:item.clipId, index}];
    });
}

function chapters(rows, runs, complete) {
    let current = "";
    const sections = rows.map(row => {
        const names = [...row.text.matchAll(/《([^《》]+)》/gu)].map(m => m[1]);
        if (names.length) current = names.length === 1 ? names[0] : "";
        return {title:current, overview:names.length > 1};
    });
    const titles = new Set(sections.map(s => s.title).filter(Boolean).map(normal));
    const {matched, inferred} = chapterIndex(titles, runs, complete);
    const first = sections.findIndex(section => section.title);
    return sections.map(({title, overview}, index) => {
        const label = !overview && index < first ? sections[first].title : title;
        const group = label ? matched.get(normal(label)) : runs.map(run => run.id);
        if (!group && !inferred) throw Error(`《${label}》没有明确对应的原片，请检查文件名与所选范围。`);
        return {label, inferred:!group, ids:new Set(group || inferred)};
    });
}

function freeSpace(run, occupied) {
    const gaps = [];
    let start = run.sourceClock.videoStartUs, load = 0;
    const end = run.sourceClock.videoEndUs;
    for (const clip of occupied.filter(item => item.runId === run.id).sort((a,b) => a.startUs - b.startUs)) {
        const from = Math.max(run.sourceClock.videoStartUs, clip.startUs);
        const to = Math.min(end, clip.endUs);
        if (from >= to) continue;
        if (start < from) gaps.push({start, space:from - start, planned:[]});
        start = Math.max(start, to);
        load += to - from;
    }
    if (start < end) gaps.push({start, space:end - start, planned:[]});
    return {run, load, gaps};
}

// Allocate long lines first so shorter lines cannot fragment the closing shot.
// Then distribute spare time across the edges and between takes in original order.
function place(rows, pool, groups, fps) {
    const missing = rows.flatMap((row, i) => row.choice ? [] : [{i, length:Math.ceil(row.frames * 1e6 / fps)}]);
    missing.sort((a,b) => b.length - a.length);
    for (const request of missing) {
        const {i, length} = request;
        const candidates = pool.filter(item => groups[i].ids.has(item.run.id))
            .sort((a,b) => a.load - b.load);
        const source = candidates.find(item => item.gaps.some(gap => gap.space >= length));
        if (!source) throw Error(`第 ${i + 1} 镜没有足够的连续空闲画面。请增加原片或缩短目标，未重复取景。`);
        const gap = source.gaps.filter(item => item.space >= length).sort((a,b) => a.space - b.space)[0];
        gap.planned.push(request);
        gap.space -= length;
        source.load += length;
    }
    for (const {run, gaps} of pool) {
        for (const {start, space, planned} of gaps) {
            const margin = Math.floor(space / (planned.length + 1));
            let cursor = start + margin;
            for (const {i, length} of planned.sort((a,b) => a.i - b.i)) {
                const clip = {runId:run.id, sourceSha256:run.sourceSha256, startUs:cursor, endUs:cursor + length};
                rows[i].choice = {clip, name:run.sourceName, chapter:groups[i].label, inferred:groups[i].inferred};
                cursor += length + margin;
            }
        }
    }
}

// Reserve an entire measured line around the unique saved instant. Never
// displace an existing visual match or cross a chapter to get a text clue.
function reserveText(rows, selected, groups, fps, occupied, clues) {
    for (const [index, hit] of clues.matches.entries()) {
        const row = rows[index];
        if (!hit || row.choice || !groups[index].ids.has(hit.runId)) continue;
        const run = selected.find(r => r.id === hit.runId);
        const length = Math.ceil(row.frames * 1e6 / fps);
        const gap = freeSpace(run, occupied).gaps.find(g => g.space >= length &&
            g.start <= hit.frameUs && hit.frameUs < g.start + g.space);
        if (!gap) continue;
        const startUs = Math.max(gap.start, Math.min(hit.frameUs - Math.floor(length / 2),
            gap.start + gap.space - length));
        const clip = {runId:run.id, sourceSha256:run.sourceSha256, startUs, endUs:startUs + length};
        if (!checkedClip({clip}, row, selected, occupied, fps)) throw Error("画面文字对应的原片时钟无法核对。");
        row.choice = {clip, name:run.sourceName, chapter:groups[index].label, inferred:groups[index].inferred, screenText:hit};
        occupied.push(clip);
    }
}

export function assemblyRows(locked, selected, target, fps, complete, clues = null) {
    if (locked.some(row => row.tail || row.choice?.manual || row.keyword)) {
        throw Error("已有手选、收尾或关键词调整，请保留原方案或解锁后重新计时。");
    }
    const extra = endingRow(locked, target, fps);
    const rows = locked.map(row => ({...row}));
    if (extra) rows.push(extra);
    const groups = chapters(rows, selected, complete);
    const occupied = [];
    for (const [i,row] of rows.entries()) {
        if (!row.choice) continue;
        if (!groups[i].ids.has(row.choice.clip.runId)) {
            throw Error(`第 ${i+1} 镜已匹配的画面不在所选章节范围内。未替换原命中，请核对来源。`);
        }
        if (!checkedClip(row.choice, row, selected, occupied, fps)) throw Error("已匹配的原片时钟无法核对。");
        occupied.push(row.choice.clip);
    }
    if (clues) reserveText(rows, selected, groups, fps, occupied, clues);
    place(rows, selected.map(run => freeSpace(run, occupied)), groups, fps);
    const used = [];
    for (const row of rows) {
        if (!checkedClip(row.choice, row, selected, used, fps)) throw Error("不能核对逐镜时间或原片区间。");
        used.push(row.choice.clip);
    }
    return rows;
}

export function movableRoughRow({choice, tail}) {
    return choice && !tail && !choice.term && !choice.screenText && !choice.manual;
}

// Preserve every other shot. Only the worst eligible overlap gets one attempt.
export function avoidOneBlack(rows, selected, reports, fps) {
    let worst = null;
    for (const [index, row] of rows.entries()) {
        if (!movableRoughRow(row)) continue;
        const clip = row.choice.clip, ranges = reports.get(clip.runId)?.blackIntervals;
        if (!ranges) continue;
        let overlap = 0, edge = clip.startUs;
        for (const range of [...ranges].sort((a,b) => a.startUs - b.startUs)) {
            const start = Math.max(edge, range.startUs);
            const end = Math.min(clip.endUs, range.endUs);
            if (start < end) { overlap += end - start; edge = end; }
        }
        if (overlap > (worst?.overlap ?? 0)) worst = {index, overlap, clip, ranges};
    }
    if (!worst) return null;
    const {index, overlap, clip, ranges} = worst;
    const run = selected.find(item => item.id === clip.runId);
    const occupied = rows.map(row => row.choice.clip).filter((_, i) => i !== index);
    const blocked = [...occupied, ...ranges.map(range => ({...range, runId:run.id}))];
    const length = clip.endUs - clip.startUs;
    let startUs = null;
    for (const gap of freeSpace(run, blocked).gaps) {
        if (gap.space < length) continue;
        const near = Math.max(gap.start, Math.min(clip.startUs, gap.start + gap.space - length));
        if (startUs === null || Math.abs(near - clip.startUs) < Math.abs(startUs - clip.startUs)) startUs = near;
    }
    const moved = startUs === null ? null : {...clip, startUs, endUs:startUs + length};
    if (moved && checkedClip({clip:moved}, rows[index], selected, occupied, fps)) {
        const row = rows[index];
        rows[index] = {...row, choice:{...row.choice, clip:moved}};
        return {index, overlap, clip, moved};
    }
    return {index, overlap, clip, moved:null};
}

function BlackAdjustment({adjustment}) {
    const {available, total, change} = adjustment;
    const seconds = us => (us / 1e6).toFixed(3);
    return html`<p aria-label="黑场避让结果">已读取 ${available}/${total} 份候选原片的本机报告。
        ${!available ? "没有可用报告，镜头未改。"
            : !change ? "已读报告未标出可移动镜头的黑场交叠，镜头未改。"
            : change.moved ? `第 ${change.index + 1} 镜避开 ${seconds(change.overlap)} 秒已标黑场：
                原片 ${seconds(change.clip.startUs)}–${seconds(change.clip.endUs)} 秒 →
                ${seconds(change.moved.startUs)}–${seconds(change.moved.endUs)} 秒。其他镜头及旁白字幕不变；若有该镜原声或源字幕，随新区间。`
            : `第 ${change.index + 1} 镜交叠 ${seconds(change.overlap)} 秒；同源无足够连续空闲画面，镜头未改。`}</p>`;
}

function AssemblyReview({preview, disabled, onApprove}) {
    const {rows, song, sketch, clues, adjustment} = preview;
    const sound = useAudition(!disabled && !!song);
    return html`<section aria-label="整片粗剪预览">
        <p>${rows.length} 镜 · ${preview.target} 秒 · 已有证据 ${rows.filter(r => r.choice.term).length} 镜，其余非语义。</p>
        ${adjustment && html`<${BlackAdjustment} adjustment=${adjustment} />`}
        ${clues && html`<p>已核对 ${clues.reports} 份准备阶段的识字报告，采用画面文字线索 ${rows.filter(r => r.choice.screenText).length} 镜。
            ${clues.ambiguous} 句匹配多个时点或来源，未按文字取景。未命中、跨章节或可用区间不足时仍按原规则粗排。</p>`}
        ${rows.some(row => row.choice.inferred) && html`<p class="note">一个标题未匹配文件名，按唯一剩余原片推测，可能与稿件不符。请核对下方来源。</p>`}
        <ol>${rows.map(({choice:c, tail}, i) => html`<li key=${i}>第 ${i+1} 镜${tail ? "（无旁白收尾）" : ""} · ${c.name} ·
            ${(c.clip.startUs / 1e6).toFixed(3)}–${(c.clip.endUs / 1e6).toFixed(3)} 秒 ·
            ${c.term ? `已有证据：${c.fact}` : c.screenText ? `画面文字「${c.screenText.word}」· ${(c.screenText.frameUs/1e6).toFixed(3)} 秒${c.inferred ? "（章节由排除法推测）" : ""}` : c.inferred ? `排除法推测《${c.chapter}》，可能不符` : c.chapter ? `文件名线索《${c.chapter}》，按时长取景` : "仅按时长取景"}</li>`)}</ol>
        ${song && html`<p>按稿件密度选用「${song.title}」，配乐 −12 dB，原声 −18 dB。旁白期间自动压低两者。</p>
            <button class="btn ghost" type="button" disabled=${disabled}
                onClick=${sound.phase ? sound.stop : () => sound.listen(song, sketch)}>${sound.phase ? "停止试听" : "试听项目配乐"}</button>
            ${sound.error && html`<p class="note" role="alert">${sound.error}</p>`}`}
        <p class="hint">确认后另存为新版本，不覆盖当前版本，不自动导出。</p>
        <button class="btn" type="button" disabled=${disabled}
            onClick=${() => { sound.stop(); onApprove(preview); }}>采用自动粗剪并生成首版</button>
    </section>`;
}

export function ScriptAssembly({runs, result, disabled, onPreview, onApprove}) {
    const [ids, setIds] = useState([]);
    const [time, setTime] = useState("90");
    const [score, setScore] = useState(false);
    const [useText, setUseText] = useState(false);
    const [avoidBlack, setAvoidBlack] = useState(false);
    const [preview, setPreview] = useState(null);
    useLayoutEffect(() => { setPreview(null); }, [result]);
    if (result.rows.some(row => row.tail || row.choice?.manual || row.keyword)) return null;
    const edit = (set, value) => { setPreview(null); set(value); };
    const target = /^\d{1,5}$/.test(time) ? Number(time) : NaN;
    return html`<details class="script-assembly" onToggle=${e => { if (!e.currentTarget.open) setPreview(null); }}>
        <summary>整片自动粗剪（非语义）</summary>
        <p class="hint">只选整部录像。保留已核对的画面命中，缺镜时按稿中《标题》对照文件名并沿用至下个标题，开头参考首章。
            在原片空闲区间按时长取景，自动补无旁白收尾。不会分析新画面，不能保证镜头与台词相符。</p>
        <button type="button" class="btn ghost" disabled=${disabled}
            onClick=${() => edit(setIds, runs.map(run => run.id))}>选用全部原片</button>
        ${runs.map(run => html`<label key=${run.id} class="check"><input type="checkbox" disabled=${disabled}
            checked=${ids.includes(run.id)} onChange=${e => edit(setIds, e.currentTarget.checked
                ? [...ids,run.id] : ids.filter(id => id !== run.id))} />${run.sourceName} · ${run.sourceSha256.slice(0,10)}</label>`)}
        <label>自动粗剪总秒数 <input class="input" type="number" min="1" max="86400" step="1" value=${time}
            disabled=${disabled} onInput=${e => edit(setTime,e.currentTarget.value)} /></label>
        <label class="check"><input type="checkbox" checked=${useText} disabled=${disabled}
            onChange=${e => edit(setUseText,e.currentTarget.checked)} />使用已保存的画面文字线索</label>
        ${useText && html`<p class="hint">仅查已准备且尚未分析的录像，在素材页手动识字后可用。按原片同一时钟重抽的画面文字整行匹配，
            不代表理解动作，不会启动识别或付费分析。</p>`}
        <label class="check"><input type="checkbox" checked=${avoidBlack} disabled=${disabled}
            onChange=${e => edit(setAvoidBlack, e.currentTarget.checked)} />避让一处已标黑场</label>
        ${avoidBlack && html`<p class="hint">只读已有本机分片报告，不重新检测。只尝试移动一个等长、非语义镜头；不保证全片无暗场。</p>`}
        <label class="check"><input type="checkbox" checked=${score} disabled=${disabled}
            onChange=${e => edit(setScore,e.currentTarget.checked)} />使用本机试音配乐</label>
        ${score && html`<p class="note">仅供内部试音，授权未知。确认整版后才加入本机共享曲库并用于本版，已登记则复用。</p>`}
        <button class="btn ghost" type="button" disabled=${disabled || !ids.length}
            onClick=${() => { setPreview(null); onPreview({ids,target,score,useText,avoidBlack},setPreview); }}>预览自动粗剪</button>
        ${preview && html`<${AssemblyReview} preview=${preview} disabled=${disabled} onApprove=${onApprove} />`}
    </details>`;
}
