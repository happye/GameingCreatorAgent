import {CampaignMemo} from "./activity.js";
import {h} from "../vendor/preact.module.js";
import {useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";

const html = htm.bind(h);
const seconds = us => (us / 1e6).toFixed(2);
const title = plan => plan.title || plan.structure;
const segmentKey = row => row ? JSON.stringify([row.runId, row.startUs, row.endUs, row.outputFrames, row.scriptDraft]) : "";
export const PLAN_STYLES = [["recommended", "按作品类型推荐"], ["chronological", "按原片顺序"], ["hook-first", "高分片段先开场"]];

export function SourcePreview({source, onClose, central = false, onPlay, dragKit}) {
    const [error, setError] = useState(false);
    const bounded = source.startUs != null;
    const clock = bounded && globalThis.SourceClock?.clockCandidates({sourceClock: source.clock})[0];
    const origin = clock?.originUs || 0;
    const start = (origin + Math.max(source.startUs, clock?.videoStartUs || 0)) / 1e6;
    const end = (origin + Math.min(source.endUs, clock?.videoEndUs ?? Infinity)) / 1e6;
    const canSeek = bounded && !!clock && start < end;
    return html`<div class="field" aria-label="原片预览"
        onDragOver=${dragKit ? event => {
            if (event.dataTransfer.types.includes(dragKit.type)) event.preventDefault();
        } : null}
        onDrop=${dragKit ? event => {
            const key = event.dataTransfer.getData(dragKit.type);
            if (key) { event.preventDefault(); dragKit.drop(key); }
        } : null}>
        <div class="actions-row">
            ${dragKit && html`<span class="proposal-pane-grip" title="拖动调整预览窗顺序" draggable=${true}
                onDragStart=${event => { event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData(dragKit.type, dragKit.key); }}>⠿</span>`}
            <strong>${source.name}</strong>
            ${dragKit?.moveBefore && html`<button type="button" class="btn ghost" aria-label="将预览窗前移"
                title="将预览窗前移" onClick=${dragKit.moveBefore}>←</button>`}
            <button type="button" class="btn ghost" onClick=${onClose}>关闭预览</button>
        </div>
        ${source.startUs != null && html`<p class="hint">原片 ${seconds(source.startUs)}–${seconds(source.endUs)} 秒</p>`}
        <video src=${source.url} controls playsinline preload="metadata" aria-label=${`预览 ${source.name}`} style=${central ? null : {width: "100%", maxHeight: "220px"}}
            onLoadedMetadata=${e => { if (canSeek) e.currentTarget.currentTime = start; }}
            onSeeking=${e => {
                const video = e.currentTarget;
                if (central && canSeek && (video.currentTime < start - 0.001 || video.currentTime > end)) video.currentTime = start;
            }}
            onPlay=${e => {
                const video = e.currentTarget;
                onPlay?.(video);
                if (canSeek && (video.currentTime < start || video.currentTime >= end)) video.currentTime = start;
            }}
            onTimeUpdate=${e => { if (canSeek && e.currentTarget.currentTime >= end) e.currentTarget.pause(); }}
            onError=${() => setError(true)} />
        ${bounded && !canSeek && html`<p class="hint">该片段无法自动定位，当前打开的是整段原片。</p>`}
        ${error && html`<p class="note" role="status">原片无法在此播放器打开，可到素材页检查视频文件。</p>`}
    </div>`;
}

function previewStats(plan, fps) {
    const rows = plan.segments || [];
    return {rows, total: (rows.reduce((sum, row) => sum + (row.outputFrames ?? Math.round((row.endUs - row.startUs) * fps / 1e6)), 0) / fps).toFixed(1),
        sources: new Set(rows.map(row => row.runId)).size};
}

export function ProposalCard({job, plan, sourceFor, onPreview, canAddPreview, onAdopt, disabled}) {
    const [limit, setLimit] = useState(4);
    const {rows, total, sources} = previewStats(plan, job.fps);
    return html`<article class="field" aria-label="待选方案" data-plan-id=${plan.id}>
        <strong>${title(plan)}</strong>
        <${CampaignMemo} notes=${job.campaignNotes} />
        <p>${total} 秒 · ${rows.length} 段 · ${sources} 个录像</p>
        <p>画面按下列顺序裁接。保留原声，配乐、旁白和叠加视频待添加。文案是每段的描述草稿。</p>
        <ol>${rows.slice(0, limit).map(row => html`<li>
            <strong>${row.role || "镜头"}</strong> · ${sourceFor(row.runId).name} · ${seconds(row.startUs)}–${seconds(row.endUs)} 秒
            <button type="button" class="btn ghost" onClick=${() => onPreview(row, false)}>看片段</button>
            ${canAddPreview(row) && html`<button type="button" class="btn ghost" onClick=${() => onPreview(row, true)}>加入预览</button>`}
            ${row.scriptDraft && html`<p class="hint">文案草稿 ${row.scriptDraft}</p>`}
        </li>`)}</ol>
        ${rows.length > limit && html`<button type="button" class="btn ghost" onClick=${() => setLimit(limit + 4)}>显示后 4 段</button>`}
        ${(plan.gaps || []).length > 0 && html`<p class="note">${plan.gaps.join("；")}</p>`}
        <button type="button" class="btn" disabled=${disabled || !plan.ready} onClick=${onAdopt}>选用并打开剪辑</button>
    </article>`;
}

export function ProposalComparison({entries, sourceName}) {
    if (entries.length < 2) return null;
    const columns = entries.slice(0, 2).map(({plan, fps, show}) => ({plan, show, ...previewStats(plan, fps)}));
    const [a, b] = columns;
    const differences = Array.from({length: Math.max(a.rows.length, b.rows.length)}, (_, i) => i)
        .filter(i => segmentKey(a.rows[i]) !== segmentKey(b.rows[i]));
    const positions = differences.length ? differences.slice(0, 2) : a.rows.slice(0, 2).map((_, i) => i);
    return html`<details class="group proposal-comparison"><summary>对照两个方案</summary>
        <div class="pair">${columns.map(({plan, rows, total, sources, show}, index) => html`<div class="field">
            <strong>${title(plan)}</strong><p>${total} 秒 · ${rows.length} 段 · ${sources} 个录像</p>
            ${positions.map(i => { const row = rows[i]; return html`<div class="hint">第 ${i + 1} 段 ${row
                ? `${sourceName(row.runId)} ${seconds(row.startUs)}–${seconds(row.endUs)} 秒` : "无"}
                ${row?.scriptDraft && html`<p>${row.scriptDraft}</p>`}</div>`; })}
            ${show && index > 0 && html`<button type="button" class="btn ghost" onClick=${show}>查看这套方案</button>`}
        </div>`)}</div>
        <p class="note">${differences.length ? `${differences.length} 个位置不同，显示最早的 ${positions.length} 个差异。` : "这两个方案的素材、顺序和文案相同。"}</p>
    </details>`;
}
