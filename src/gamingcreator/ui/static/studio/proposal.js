import {feedbackNote} from "./structure_feedback.js";
import {CampaignMemo} from "./activity.js";
import {h} from "../vendor/preact.module.js";
import {useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";

const html = htm.bind(h);
const seconds = us => (us / 1e6).toFixed(2);
const title = plan => plan.title || plan.structure;
const frameCount = (row, fps) => row.outputFrames ?? Math.round((row.endUs - row.startUs) * fps / 1e6);
const outputLength = (row, fps) => {
    const frames = frameCount(row, fps);
    return `成片 ${(frames / fps).toFixed(2)} 秒（${frames} 帧 · ${fps} fps）`;
};
const segmentKey = (row, fps) => row ? JSON.stringify([
    row.runId, row.startUs, row.endUs, frameCount(row, fps), fps, row.scriptDraft || "",
]) : "";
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
    return {rows, total: (rows.reduce((sum, row) => sum + frameCount(row, fps), 0) / fps).toFixed(1),
        sources: new Set(rows.map(row => row.runId)).size};
}

const scoreLabels = {
    briefMatch: "主题匹配", visualQuality: "取帧亮度对比", gameplayClarity: "事实与玩法标签",
    emotionalIntensity: "情绪强度", narrativeValue: "叙事价值", novelty: "描述独特度",
    platformFit: "候选可用时长", technicalQuality: "分析确定性",
};
const percent = value => Math.round(value * 100) + "%";

export function CandidateScore({score, legend}) {
    if (!score?.parts || !Number.isFinite(score.total) || !Number.isFinite(score.coverage)) return null;
    const range = score.visualRange;
    const sampled = Number.isFinite(score.parts.visualQuality) && score.visualSamples?.length > 0
        && Number.isFinite(range?.startUs) && Number.isFinite(range?.endUs);
    return html`<details class="candidate-score">
        <summary>原候选区间评分 · 总分 ${score.total.toFixed(3)} · 已测维度占权重 ${percent(score.coverage)}</summary>
        <p class="hint">按选片时的原候选计算，不代表裁剪后表现或成片质量。未知项不计入总分。</p>
        ${sampled ? html`<p class="hint">画面亮度对比分 ${score.parts.visualQuality.toFixed(2)} · ${score.visualSamples.length} 个已存取帧
            · 原片 ${seconds(range.startUs)}–${seconds(range.endUs)} 秒，不代表清晰度。</p>` : null}
        <ul class="facts">${Object.entries(scoreLabels).map(([key, label]) => {
            const value = score.parts[key], weight = legend?.weights?.[key];
            const known = Number.isFinite(value) && (key !== "visualQuality" || sampled);
            const basis = known && legend?.basis?.[key];
            return html`<li>${label}：${known ? value.toFixed(3) : "未知"}
                ${Number.isFinite(weight) ? " · 权重 " + percent(weight) : ""}
                ${basis && html`<div class="hint">${basis}</div>`}</li>`;
        })}</ul>
    </details>`;
}

export function ProposalCard({job, plan, sourceFor, onPreview, canAddPreview, onAdopt, disabled}) {
    const [limit, setLimit] = useState(4);
    const {rows, total, sources} = previewStats(plan, job.fps);
    return html`<article class="field" aria-label="待选方案" data-plan-id=${plan.id}>
        <strong>${title(plan)}</strong>
        ${job.creatorFeedback && html`<p class="hint" role="status">${feedbackNote(job)}</p>`}
        <${CampaignMemo} notes=${job.campaignNotes} />
        <p>${total} 秒 · ${rows.length} 段 · ${sources} 个录像</p>
        <p>画面按下列顺序裁接。保留原声，配乐、旁白和叠加视频待添加。文案是每段的描述草稿。</p>
        <ol>${rows.slice(0, limit).map(row => html`<li>
            <strong>${row.role || "镜头"}</strong> · ${sourceFor(row.runId).name} · ${seconds(row.startUs)}–${seconds(row.endUs)} 秒
            · ${outputLength(row, job.fps)}
            <button type="button" class="btn ghost" onClick=${() => onPreview(row, false)}>看片段</button>
            ${canAddPreview(row) && html`<button type="button" class="btn ghost" onClick=${() => onPreview(row, true)}>加入预览</button>`}
            ${row.scriptDraft && html`<p class="hint">文案草稿 ${row.scriptDraft}</p>`}
            <${CandidateScore} score=${row.score} legend=${job.scoring} />
        </li>`)}</ol>
        ${rows.length > limit && html`<button type="button" class="btn ghost" onClick=${() => setLimit(limit + 4)}>显示后 4 段</button>`}
        ${(plan.gaps || []).length > 0 && html`<p class="note">${plan.gaps.join("；")}</p>`}
        ${plan.advisories?.length > 0 && html`<details class="proposal-advice">
            <summary>选用前提醒（${plan.advisories.length}）</summary>
            <ul class="facts">${plan.advisories.map(note => html`<li>${note}</li>`)}</ul>
        </details>`}
        <button type="button" class="btn" disabled=${disabled || !plan.ready} onClick=${onAdopt}>选用并打开剪辑</button>
    </article>`;
}

export function ProposalComparison({entries, sourceName}) {
    if (entries.length < 2) return null;
    const pair = entries.slice(0, 2);
    const key = JSON.stringify(pair.map(({jobId, plan}) => [jobId, plan.id]));
    return html`<${ComparisonPair} key=${key} pair=${pair} sourceName=${sourceName} />`;
}

function ComparisonPair({pair, sourceName}) {
    const [expanded, setExpanded] = useState(false);
    const columns = pair.map(({plan, fps, show}) => ({plan, fps, show, ...previewStats(plan, fps)}));
    const [a, b] = columns;
    const differences = Array.from({length: Math.max(a.rows.length, b.rows.length)}, (_, i) => i)
        .filter(i => segmentKey(a.rows[i], a.fps) !== segmentKey(b.rows[i], b.fps));
    const positions = expanded ? differences : differences.slice(0, 2);
    return html`<details class="group proposal-comparison"><summary>对照两个方案</summary>
        <p class="note">${!differences.length ? "两个方案的素材区间、顺序、成片时长、帧率和文案相同。"
            : differences.length === positions.length ? `共 ${positions.length} 个位置不同，已全部显示。`
            : `${differences.length} 个位置不同，显示最早的 ${positions.length} 个差异。`}</p>
        ${differences.length > 2 && html`<button type="button" class="btn ghost" aria-expanded=${expanded}
            onClick=${() => setExpanded(!expanded)}>${expanded ? "收起差异" : `展开全部 ${differences.length} 个差异`}</button>`}
        <div class="pair">${columns.map(({plan, fps, rows, total, sources, show}, index) => html`<div class="field">
            <strong>${title(plan)}</strong><p>${total} 秒 · ${rows.length} 段 · ${sources} 个录像</p>
            ${positions.map(i => { const row = rows[i]; return html`<div class="hint">第 ${i + 1} 段 ${row
                ? `${sourceName(row.runId)} ${seconds(row.startUs)}–${seconds(row.endUs)} 秒 · ${outputLength(row, fps)}` : "无"}
                ${row?.scriptDraft && html`<p>${row.scriptDraft}</p>`}</div>`; })}
            ${show && index > 0 && html`<button type="button" class="btn ghost" onClick=${show}>查看这套方案</button>`}
        </div>`)}</div>
    </details>`;
}
