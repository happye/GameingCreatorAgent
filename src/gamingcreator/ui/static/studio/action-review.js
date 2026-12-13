import {h} from "../vendor/preact.module.js";
import {useMemo} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {sameOrigin} from "./api.js";

const html = htm.bind(h);
const inSource = (time, duration) => Number.isSafeInteger(time) && time >= 0 && time <= duration;
const canSeek = (clock, time) => !!clock && time >= clock.videoStartUs && time < clock.videoEndUs;
const canPlay = (clock, start, end) => !!clock && Math.max(start, clock.videoStartUs) < Math.min(end, clock.videoEndUs);

function reviewWindow(view, lo, hi, evidenceIds) {
    const duration = view.media.durationUs;
    if (!inSource(lo, duration) || !inSource(hi, duration) || hi < lo) return null;
    const cited = new Set(evidenceIds);
    const byTime = new Map();
    for (const item of view.evidence || []) {
        if (item.kind !== "image" || !inSource(item.startUs, duration) || item.startUs === duration) continue;
        const src = sameOrigin(item.url, "/api/evidence");
        if (src && (!byTime.has(item.startUs) || cited.has(item.id))) byTime.set(item.startUs, {...item, src});
    }
    let before = null, after = null;
    const inside = [];
    for (const frame of [...byTime.values()].sort((a, b) => a.startUs - b.startUs)) {
        if (frame.startUs < lo) before = frame;
        else if (frame.startUs <= hi) inside.push(frame);
        else { after = frame; break; }
    }
    const startUs = before?.startUs ?? lo, endUs = after?.startUs ?? hi;
    const transcripts = (view.transcripts || []).filter(row => inSource(row.startUs, duration)
        && inSource(row.endUs, duration) && row.startUs < row.endUs
        && row.startUs < endUs && row.endUs > startUs).sort((a, b) => a.startUs - b.startUs);
    return {startUs, endUs, before, inside, after, transcripts};
}

function ReviewFrames({window, clock, onSeek, timecode}) {
    const {before, inside, after} = window;
    const missing = [!before && "前", !inside.length && "内", !after && "后"].filter(Boolean);
    const frames = [[before, "区间前"], ...inside.map(frame => [frame, "区间内"]), [after, "区间后"]];
    return html`<div class="thumbs" role="group" aria-label="用于核对动作的采样帧">
        ${frames.map(([frame, label]) => frame && html`<button class="sample-frame btn ghost" key=${frame.id}
            type="button" disabled=${!canSeek(clock, frame.startUs)} data-action-frame-us=${frame.startUs}
            aria-label=${`${label} · ${timecode(frame.startUs)}`} onClick=${() => onSeek(frame.startUs)}>
            <span><img src=${frame.src} alt="" loading="lazy" />${label}<br />${timecode(frame.startUs)}</span>
        </button>`)}
    </div>
    ${missing.length ? html`<p class="hint">缺少分析区间${missing.join("、")}的采样帧。</p>` : null}`;
}

function ReviewSpeech({window, clock, onPlay, timecode}) {
    return html`<div class="k">窗口内语音转录（待核对）</div>
        ${!window.transcripts.length ? html`<p class="hint">这个窗口没有可对照的语音转录。</p>` : html`<ul class="facts">
            ${window.transcripts.map(({startUs, endUs, text, uncertainty}, index) => {
                const start = Math.max(startUs, window.startUs), end = Math.min(endUs, window.endUs);
                return html`<li key=${index}><span class="num">${timecode(startUs)} – ${timecode(endUs)}</span> ${text}
                    ${uncertainty ? html`<small>（${uncertainty}）</small>` : null}
                    <div><button class="btn ghost" type="button" disabled=${!canPlay(clock, start, end)}
                        aria-label=${`回放语音 ${timecode(start)}`} onClick=${() => onPlay(start, end, "语音对照")}>回放语音</button></div>
                </li>`;
            })}
        </ul>`}`;
}

function ReviewFrameText({window, frameText, clock, onSeek, timecode}) {
    const rows = useMemo(() => (frameText.report?.frames || [])
        .filter(({timeUs, lines}) => timeUs >= window.startUs && timeUs <= window.endUs && lines.length)
        .sort((a, b) => a.timeUs - b.timeUs), [frameText.report, window]);
    const hint = frameText.error || {
        loading: "正在读取已有画面文字…", scanning: "正在本机识别画面文字…",
        empty: "还没有保存的文字。回看原片的界面和提示。",
        legacy: "旧版文字记录需重新识别。回看原片的界面和提示。",
    }[frameText.status] || "窗口内暂无可对照的文字。回看原片的界面和提示。";
    return html`<div class="k">窗口内画面文字（本机识别，待核对）</div>
        ${rows.length ? html`<ul class="facts">${rows.map(({timeUs, lines}) => html`<li key=${timeUs}>
            <button class="btn ghost" type="button" disabled=${!canSeek(clock, timeUs)}
                aria-label=${`定位画面文字 ${timecode(timeUs)}`} onClick=${() => onSeek(timeUs)}>${timecode(timeUs)}</button>
            ${lines.map(({text}) => html`<div>${text}</div>`)}
        </li>`)}</ul>` : html`<p class="hint" role="status">${hint}</p>`}`;
}

export function ActionReview({view, selected, clock, onSeek, onPlay, timecode, frameText, onLoadFrameText}) {
    const window = useMemo(() => reviewWindow(view, selected.analysisStartUs, selected.analysisEndUs, selected.evidenceIds),
        [view, selected.analysisStartUs, selected.analysisEndUs, selected.evidenceIds]);
    return html`<details class="group action-review" onToggle=${event => { if (event.currentTarget.open && window) onLoadFrameText(); }}>
        <summary>多帧动作核对</summary>
        ${!window ? html`<p class="field hint">分析区间的原片时间不可用。</p>` : html`
            <div class="field">
                <div class="k">核对窗口 ${timecode(window.startUs)} – ${timecode(window.endUs)}</div>
                <button class="btn ghost" type="button" disabled=${!canPlay(clock, window.startUs, window.endUs)}
                    onClick=${() => onPlay(window.startUs, window.endUs, "动作核对")}>回放核对窗口</button>
                ${!clock ? html`<p class="hint">原片时间校准后可定位。</p>` : null}
                <${ReviewFrames} window=${window} clock=${clock} onSeek=${onSeek} timecode=${timecode} />
                <p class="hint">采样帧间及窗口外可能还有动作，无法据此判断“最后一次”。</p>
            </div>
            <div class="field"><${ReviewSpeech} window=${window} clock=${clock} onPlay=${onPlay} timecode=${timecode} /></div>
            <div class="field"><${ReviewFrameText} window=${window} frameText=${frameText} clock=${clock} onSeek=${onSeek} timecode=${timecode} /></div>
            <div class="field">
                <p class="hint">按先后顺序回看动作和画面提示。成功、失败、否定和语音画面冲突都需要人工确认。</p>
                <label class="form-row">本页观察（临时）<select class="select" disabled=${!clock}>
                    <option value="pending">待人工确认</option>
                    <option value="sequence">可辨认动作先后</option>
                    <option value="success">看到动作成功</option>
                    <option value="failure">看到动作失败</option>
                    <option value="conflict">语音和画面冲突</option>
                    <option value="uncertain">覆盖不足或无法判断</option>
                </select></label>
            </div>`}
    </details>`;
}
