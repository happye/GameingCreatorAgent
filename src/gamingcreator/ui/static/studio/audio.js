// Sound for the Edit workspace: narration (draft script → local or paid cloud voice → placed in the output),
// background music (pick or upload, level), and a preview that plays both in
// step with the plan player. Everything here becomes part of the next saved version.
import {h} from "../vendor/preact.module.js";
import {envelopeDb} from "./waveform.js";
import {useEffect, useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {MusicSketches} from "./music_sketches.js";
import {AudioPreviewGraph} from "./audio-preview-graph.js";
import {CitationCheck, KnowledgePanel} from "./knowledge.js";
import {useNarrationAI} from "./narration_ai.js";
import {clearDraft, draftKey, draftOrigin, readDraft, writeDraft} from "./narration_drafts.js";

const html = htm.bind(h);
const GAINS = [0, -3, -6, -12, -18, -24];
const sameOrigin = (url) => { try { const u = new URL(url, location.origin); return u.origin === location.origin ? u.pathname + u.search : null; } catch { return null; } };
export const musicUrl = (track) => `/api/creation/music/${encodeURIComponent(track.trackId)}/audio?${new URLSearchParams({receipt: track.trackReceiptSha256})}`;
const codepoints = (value) => [...String(value ?? "")].length;
const NARRATION_IMPORT_BYTES = 10 * 1048576;

export function readBase64(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result).split(",", 2)[1] || "");
        reader.onerror = () => reject(new Error("读取文件失败"));
        reader.readAsDataURL(file);
    });
}


const downloadTxt = (value) => {
    const blob = new Blob([value], {type: "text/plain;charset=utf-8"});
    const url = URL.createObjectURL(blob);
    try {
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = "narration-draft.txt";
        anchor.rel = "noopener";
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
    } finally {
        URL.revokeObjectURL(url);
    }
};

const STOPPED_NOTE = "已停止，可重新生成。";
// Server marks a cancelled narration job "interrupted" with this error code (creation_jobs.py).
const wasCancelled = (done) => done?.error?.code === "creation.cancelled";
// Server-provided text link for a finished narration asset (narrationAsset.textUrl); anything else is not shown.
const narrationTextHref = (asset) => asset?.assetJobId
    ? client.sameOrigin(asset.textUrl, `/api/creation/jobs/${encodeURIComponent(asset.assetJobId)}/narration-files/narration.txt`) : null;
const NarrationTextLink = ({asset}) => {
    const href = narrationTextHref(asset);
    return href ? html`<a class="btn ghost" href=${href} download="narration.txt">下载旁白文本</a>` : null;
};
// Asks the server to stop a running narration job; resolves true when a stop was accepted.
const requestNarrationStop = async (jobId) => (await client.api("/api/creation/narration-cancel", {}, {body: {jobId}})).cancelRequested === true;

// Same integer rule as validate_narration_fit: a start is allowed only when
// sampleCount * fps <= (totalFrames - startFrame) * sampleRate.
export function maxNarrationStart(totalFrames, fps, asset) {
    if (!totalFrames || !fps) return 0;
    const count = asset?.sampleCount;
    const rate = asset?.sampleRate;
    if (Number.isSafeInteger(count) && count > 0 && Number.isSafeInteger(rate) && rate > 0) {
        return Math.max(0, totalFrames - Math.ceil((count * fps) / rate));
    }
    const seconds = Number(asset?.durationSeconds) || 0;
    if (!(seconds > 0)) return Math.max(0, totalFrames - 1);
    return Math.max(0, totalFrames - Math.ceil(seconds * fps - 1e-9));
}

export function narrationFits(startFrame, totalFrames, fps, asset) {
    if (startFrame < 0 || startFrame >= totalFrames) return false;
    const count = asset?.sampleCount;
    const rate = asset?.sampleRate;
    if (Number.isSafeInteger(count) && count > 0 && Number.isSafeInteger(rate) && rate > 0) {
        return count * fps <= (totalFrames - startFrame) * rate;
    }
    return startFrame <= maxNarrationStart(totalFrames, fps, asset);
}

// Narration that does not fit after its start point is refused by the server; say so before saving.
export function narrationProblem(audio, totalUs, fps) {
    if (audio.mix?.effect && totalUs && audio.mix.effect.startFrame >= Math.round(totalUs*fps/1e6))
        return "音效起点已超出成片，请重新定位。";
    const {narration, asset} = audio;
    if (!narration || !asset || !totalUs || !fps) return "";
    const totalFrames = Math.round((totalUs * fps) / 1e6);
    if (narrationFits(narration.startFrame, totalFrames, fps, asset)) return "";
    const room = Math.max(0, totalFrames - narration.startFrame) / fps;
    return `旁白 ${asset.durationSeconds.toFixed(1)} 秒，起点后只剩 ${room.toFixed(1)} 秒：请改短文字或提前起点（不会自动截断）`;
}

// Keep narration and music in step with the plan player; the source video follows its level.
export function useAudioPreview(player, audio, fps, video, tracks, identity, active = true) {
    const graph = useRef(null);
    const [audioError, setAudioError] = useState("");
    const voice = useRef(null), music = useRef(null), effect = useRef(null);
    const cue=audio.mix.effect;
    const effectTrack=tracks.find(t=>t.trackId===cue?.trackId && t.trackReceiptSha256===cue.trackReceiptSha256);
    const effectSrc=effectTrack?musicUrl(effectTrack):null;
    const track = tracks.find((t) => t.trackId === audio.mix.bgm?.trackId);
    const voiceSrc = audio.asset ? sameOrigin(audio.asset.audioUrl) : null;
    const musicSrc = track ? musicUrl(track) : null;
    useEffect(() => {
        if (!active) return;
        const videos = video.current?.parentElement?.querySelectorAll("video[data-preview-slot]");
        try {
            graph.current = new AudioPreviewGraph([...videos, music.current, voice.current, effect.current], setAudioError);
        } catch (error) {
            [...(videos || []), voice.current, music.current, effect.current].forEach(el => { if (el) { el.pause(); el.muted = true; } });
            setAudioError(`即时音频试听不可用：${error.message}。请导出成片试听。`);
        }
        return () => { graph.current?.dispose(); graph.current = null; };
    }, [active]);
    useEffect(() => { graph.current?.reset(); }, [identity]);
    useEffect(() => {
        // Keyframed source volume: the preview follows the playhead, as the render does.
        const envelope = audio.mix.sourceEnvelope;
        const mix = envelope?.length ? {...audio.mix, sourceGainDb: Math.max(-60, (audio.mix.sourceGainDb || 0) + envelopeDb(envelope, player.outUs * fps / 1e6))} : audio.mix;
        graph.current?.configure(mix === audio.mix ? audio : {...audio, mix});
        graph.current?.enable(player.playing && !player.buffering);
    });
    useEffect(() => {
        const sync = (el, src, offsetS, gainDb, loop = false) => {
            if (!el) return;
            if (!graph.current?.node || graph.current.failed) { el.pause(); return; }
            if (!src || !player.playing || player.buffering || offsetS < 0) { el.pause(); return; }
            if (!el.src.endsWith(src)) el.src = src;
            el.volume = 1;
            if (Number.isFinite(el.duration) && el.duration > 0 && offsetS >= el.duration) {
                if (!loop) { el.pause(); return; }
                offsetS %= el.duration;
            }
            el.loop = loop;
            // Keep bed/narration on the output clock even while playing; pause-only seeks
            // left looped music free to drift past the 0.12s dissolve assertion (TD030).
            const drift = Math.abs(el.currentTime - offsetS);
            const phase = loop && Number.isFinite(el.duration) && el.duration > 0
                ? Math.min(drift, Math.abs(drift - el.duration))
                : drift;
            if (phase > 0.015) el.currentTime = offsetS;
            if (el.paused) void el.play().catch(() => {});
        };
        const out = player.outUs / 1e6;
        sync(voice.current, voiceSrc, out - (audio.narration?.startFrame || 0) / fps, audio.narration?.gainDb);
        sync(music.current, musicSrc, out, audio.mix.bgm?.gainDb, true);
        sync(effect.current, effectSrc, out - (cue?.startFrame || 0) / fps, cue?.gainDb);
    }, [player.playing, player.buffering, player.outUs, voiceSrc, musicSrc, effectSrc, audio, fps]);
    return html`${audioError && html`<p class="note warn" role="alert">${audioError}</p>`}<audio ref=${voice} preload="auto" hidden></audio><audio ref=${music} preload="auto" hidden></audio><audio ref=${effect} preload="auto" hidden></audio>`;
}

export function useMusicCatalog() {
    const [state, setState] = useState({tracks: [], refreshing: true, error: ""});
    const pending = useRef(null), mounted = useRef(false), channel = useRef(null);
    const reload = async (updatedTrack = null) => {
        if (!mounted.current) return;
        if (updatedTrack) channel.current?.postMessage("updated");
        pending.current?.abort();
        const controller = new AbortController();
        pending.current = controller;
        setState(source => ({
            tracks: updatedTrack ? source.tracks.map(track => track.trackId === updatedTrack.trackId
                && track.trackReceiptSha256 === updatedTrack.trackReceiptSha256 ? updatedTrack : track) : source.tracks,
            refreshing: true, error: "",
        }));
        try {
            const {tracks} = await client.api("/api/creation/music", {}, {signal: controller.signal});
            if (!controller.signal.aborted) setState({tracks, refreshing: false, error: ""});
        } catch (error) {
            if (!controller.signal.aborted) setState(source => ({...source, refreshing: false, error: error.message}));
        }
    };
    useLayoutEffect(() => {
        mounted.current = true;
        const updates = typeof BroadcastChannel === "function" ? new BroadcastChannel("studio-music-catalog") : null;
        channel.current = updates;
        if (updates) updates.onmessage = () => void reload();
        void reload();
        return () => { mounted.current = false; pending.current?.abort(); updates?.close(); channel.current = null; };
    }, []);
    return {...state, reload};
}

const MUSIC_PACES = {cuts: "按剪辑节拍", calm: "舒缓", lively: "动感", intense: "强烈"};
const MUSIC_MOODS = {calm: "舒缓", lively: "动感", intense: "强烈", dramatic: "戏剧", playful: "俏皮", electronic: "电子"};
function secondsUs(value) {
    if (value === "") return null;
    const seconds = Number(value);
    return seconds >= 0 ? Math.round(seconds * 1e6) : NaN;
}
const optionalPoint = (us, limit) => us === null || (Number.isSafeInteger(us) && us >= 0 && us < limit);

function annotationDraft(track) {
    const annotation = track.annotation;
    return {
        receipt: track.trackReceiptSha256, expected: annotation?.annotationSha256 ?? null,
        moods: annotation?.moods || [], energy: String(annotation?.energy ?? ""),
        drop: annotation?.dropUs == null ? "" : String(annotation.dropUs / 1e6),
    };
}

function MusicAnnotations({music}) {
    const [trackId, setTrackId] = useState("");
    const [drafts, setDrafts] = useState({});
    const [status, setStatus] = useState(null);
    const preview = useRef(null), pending = useRef(false), mounted = useRef(false);
    useLayoutEffect(() => {
        mounted.current = true;
        return () => { mounted.current = false; };
    }, []);
    const track = music.tracks.find(row => row.trackId === trackId);
    const saved = track && annotationDraft(track);
    const draft = drafts[trackId] || saved;
    const stale = !!(saved && draft && (saved.receipt !== draft.receipt || saved.expected !== draft.expected));
    const blocked = !track || track.annotationIssue || stale || !!status?.busy;
    const energy = draft?.energy === "" ? null : Number(draft?.energy);
    const dropUs = secondsUs(draft?.drop);
    const valid = draft && (energy === null || (Number.isInteger(energy) && energy >= 0 && energy <= 100))
        && optionalPoint(dropUs, track?.durationUs);
    const patch = change => setDrafts(current => ({...current, [trackId]: {...(current[trackId] || saved), ...change}}));
    const reset = () => {
        setDrafts(current => { const next = {...current}; delete next[trackId]; return next; });
        setStatus(null);
    };
    const save = async () => {
        if (blocked || !valid || music.refreshing || music.error || !drafts[trackId] || pending.current) return;
        pending.current = true;
        setStatus({trackId, busy: true});
        try {
            const annotation = await client.api("/api/creation/music-annotations", {}, {body: {
                trackId, trackReceiptSha256: draft.receipt, expectedAnnotationSha256: draft.expected,
                moods: draft.moods, energy, dropUs,
            }});
            if (mounted.current) {
                reset();
                setStatus({trackId, message: "已保存曲库标注。"});
            }
            await music.reload({...track, annotation});
        } catch (error) {
            if (mounted.current) setStatus({trackId, message: error.message});
            await music.reload();
        } finally {
            pending.current = false;
        }
    };
    const usePreviewTime = () => {
        const player = preview.current;
        const time = player?.readyState ? Math.round(player.currentTime * 1e6) : NaN;
        if (optionalPoint(time, track.durationUs)) patch({drop: String(time / 1e6)});
        else setStatus({trackId, message: "请先试听并将进度移到曲目中的高潮。"});
    };
    return html`<details class="group"><summary>曲库标注</summary>
        <label class="form-row">标注曲目<select class="select" value=${trackId} disabled=${!!status?.busy}
            onChange=${event => { setTrackId(event.currentTarget.value); setStatus(null); }}>
            <option value="">选择已登记曲目</option>
            ${trackId && !track && html`<option value=${trackId} disabled>当前曲目不可用</option>`}
            ${music.tracks.map(row => html`<option key=${row.trackId} value=${row.trackId}>${row.title}</option>`)}
        </select></label>
        <button class="btn ghost" type="button" disabled=${music.refreshing || status?.busy} onClick=${() => music.reload()}>刷新曲库</button>
        ${music.error && html`<p class="note" role="status">曲库读取失败。${music.error}</p>`}
        ${track && html`<${MusicAnnotationFields} track=${track} draft=${draft} preview=${preview} blocked=${blocked} stale=${stale}
            saving=${!!status?.busy} patch=${patch} reset=${reset} usePreviewTime=${usePreviewTime} />`}
        ${track && html`<button class="btn" type="button" disabled=${blocked || !valid || music.refreshing || !!music.error || !drafts[trackId]} onClick=${save}>保存曲库标注</button>`}
        ${track && !valid && html`<p class="note">力度须为 0–100 的整数，高潮须在曲目时长内。</p>`}
        ${status?.trackId === trackId && html`<p role="status">${status.busy ? "正在保存曲库标注…" : status.message}</p>`}
    </details>`;
}

function MusicAnnotationFields({track, draft, preview, blocked, stale, saving, patch, reset, usePreviewTime}) {
    return html`<div>
        <audio key=${track.trackReceiptSha256} ref=${preview} src=${musicUrl(track)} controls preload="none" aria-label="试听原音" style="width:100%"></audio>
        ${track.annotationIssue && html`<p class="note" role="alert">曲库标注记录已损坏，无法覆盖。</p>`}
        ${stale && html`<p class="note" role="status">曲目或标注已在别处更新，当前草稿已保留。</p>
            <button class="btn ghost" type="button" disabled=${saving} onClick=${reset}>放弃草稿并载入当前标注</button>`}
        <div role="group" aria-label="曲目情绪">
            ${Object.entries(MUSIC_MOODS).map(([mood, label]) => html`<label class="check" key=${mood}>
                <input type="checkbox" checked=${draft.moods.includes(mood)} disabled=${blocked}
                    onChange=${event => patch({moods: event.currentTarget.checked ? [...draft.moods, mood] : draft.moods.filter(value => value !== mood)})} />${label}
            </label>`)}
        </div>
        <label class="form-row">力度（选填）<input class="input" type="number" min="0" max="100" step="1"
            value=${draft.energy} disabled=${blocked} onInput=${event => patch({energy: event.currentTarget.value})} /></label>
        <label class="form-row">曲目高潮（秒，选填）<input class="input" type="number" min="0" step="0.000001"
            value=${draft.drop} disabled=${blocked} onInput=${event => patch({drop: event.currentTarget.value})} /></label>
        <button class="btn ghost" type="button" disabled=${blocked} onClick=${usePreviewTime}>用试听当前时刻</button>
    </div>`;
}

function useMusicMatches(body, timeline, scope, tracks, disabled) {
    const [state, setState] = useState(null);
    const inputs = [JSON.stringify(body), timeline, scope,
        JSON.stringify(tracks.map(t => [t.trackId, t.trackReceiptSha256, t.annotation?.annotationSha256, t.annotationIssue])), disabled];
    const view = useRef({inputs, generation: 0}), request = useRef(null);
    if (inputs.some((input, i) => input !== view.current.inputs[i])) {
        view.current = {inputs, generation: view.current.generation + 1};
    }
    const {generation} = view.current;
    useLayoutEffect(() => () => {
        request.current?.abort();
        request.current = null;
    }, [generation]);
    const isCurrent = () => !disabled && view.current.generation === generation;
    const analyze = async () => {
        if (!isCurrent() || request.current || !body.tracks.length) return;
        const controller = new AbortController();
        request.current = controller;
        const current = () => request.current === controller && !controller.signal.aborted && view.current.generation === generation;
        setState({generation, busy: true});
        try {
            const data = await client.api("/api/creation/ad-music-matches", {}, {body, signal: controller.signal});
            if (current()) {
                const same = data.pace === body.pace && data.mood === body.mood && data.highlightUs === body.highlightUs;
                setState({generation, suggestions: same ? data.suggestions : []});
            }
        } catch (error) {
            if (current()) setState({generation, error: error.message});
        } finally {
            if (request.current === controller) request.current = null;
        }
    };
    return {...(state?.generation === generation ? state : {}), analyze, isCurrent};
}

function musicMatchText({bpm, nearCuts, checkedCuts, totalCuts}) {
    if (!Number.isFinite(bpm)) return "节拍可信度不足";
    const comparison = !totalCuts ? "无剪辑切换点"
        : !checkedCuts ? `未覆盖任何切换点（共 ${totalCuts} 个）`
        : `近拍点 ${nearCuts}/${checkedCuts} 个切换${checkedCuts < totalCuts ? `（共 ${totalCuts} 个）` : ""}`;
    return `约 ${Math.round(bpm)} BPM · ${comparison}`;
}

function musicAnnotationText({moods, energy, dropUs, dropGapUs, moodMatch}) {
    const facts = moods.map(mood => MUSIC_MOODS[mood]).filter(Boolean);
    if (energy != null) facts.push(`力度 ${energy}`);
    if (dropUs != null) facts.push(`曲目高潮 ${dropUs / 1e6} 秒`);
    if (!facts.length) return "";
    const match = [moodMatch === true && "情绪匹配", dropGapUs != null && `高潮相差 ${(dropGapUs / 1e6).toFixed(2)} 秒`].filter(Boolean);
    return [`创作者标注（${facts.join("、")}）`, ...match].join(" · ");
}

function musicCandidates(durationOrdered, mood, highlightUs, durationUs) {
    const hasMood = track => !!mood && !!track.annotation?.moods.includes(mood);
    const hasDrop = track => highlightUs !== null && track.annotation?.dropUs != null
        && track.annotation.dropUs < Math.min(durationUs, 45_000_000);
    const weight = track => Number(hasMood(track)) + Number(hasDrop(track));
    const ranked = [...durationOrdered].sort((a, b) => weight(b) - weight(a));
    const representatives = [ranked.find(hasMood), ranked.find(hasDrop)].filter(Boolean);
    const shortlist = [...new Set([...representatives, ...ranked])].slice(0, 6);
    return ranked.filter(track => shortlist.includes(track));
}

function MusicSuggestions({tracks, durationUs, cutUs, cutCount, timeline, scope, contentType, defaultPace,
    preferences, onPreference, selectedId, disabled, onSelect}) {
    const {pace = defaultPace, mood = "", highlight = ""} = preferences || {};
    const highlightUs = secondsUs(highlight);
    const valid = optionalPoint(highlightUs, durationUs);
    const eligible = tracks.filter((track) => track.licenseStatus === "user_declared");
    const covering = eligible.filter((track) => track.durationUs >= durationUs).sort((a, b) => a.durationUs - b.durationUs);
    const looping = eligible.filter((track) => track.durationUs < durationUs).sort((a, b) => b.durationUs - a.durationUs);
    const durationOrdered = [...covering, ...looping];
    const candidates = musicCandidates(durationOrdered, mood, valid ? highlightUs : null, durationUs);
    const match = useMusicMatches({
        durationUs, cutUs, pace, mood: mood || null, highlightUs,
        tracks: candidates.map(({trackId, trackReceiptSha256}) => ({trackId, trackReceiptSha256})),
    }, timeline, scope, tracks, disabled || !valid || durationUs <= 0);
    const ranked = (match.suggestions || []).flatMap(result => {
        const track = candidates.find(t => t.trackId === result.trackId && t.trackReceiptSha256 === result.trackReceiptSha256
            && (t.annotation?.annotationSha256 ?? null) === result.annotationSha256);
        return track ? [{track, result}] : [];
    });
    const catalogChanged = ranked.length !== (match.suggestions?.length || 0);
    const matched = !catalogChanged && ranked.some(({result}) => Number.isFinite(result.bpm) || result.moodMatch === true
        || result.dropGapUs != null || (pace !== "cuts" && Number.isFinite(result.energy)));
    const suggestions = matched ? ranked : durationOrdered.slice(0, 3).map(track => ({track}));
    const select = (track, result) => { if (!disabled && (!result || match.isCurrent())) onSelect(track); };
    return html`<div class="field">
        <div class="k">${contentType === "ad" ? "广告配乐建议" : "配乐建议"}</div>
        ${suggestions.length ? html`
            <p class="hint">${matched ? "按节奏和已填写的偏好排序。" : `按当前 ${(durationUs / 1e6).toFixed(1)} 秒成片匹配时长，优先选一次播完即可覆盖的音乐。`}选用后可随画面试听。</p>
            <p class="hint">当前内容类型的默认节奏为「${MUSIC_PACES[defaultPace]}」，可以更改。情绪和高潮可手动填写。</p>
            ${cutCount > cutUs.length && html`<p class="hint">共 ${cutCount} 个剪辑切换点，节拍分析最多抽样 ${cutUs.length} 个。</p>`}
            <label class="form-row">节奏偏好<select class="select" value=${pace} disabled=${disabled}
                onChange=${event => onPreference({pace: event.currentTarget.value})}>
                ${Object.entries(MUSIC_PACES).map(([value, label]) => html`<option key=${value} value=${value}>${label}</option>`)}
            </select></label>
            <label class="form-row">情绪偏好<select class="select" value=${mood} disabled=${disabled} onChange=${event => onPreference({mood: event.currentTarget.value})}>
                <option value="">不限</option>
                ${Object.entries(MUSIC_MOODS).map(([value, label]) => html`<option key=${value} value=${value}>${label}</option>`)}
            </select></label>
            <label class="form-row">成片高潮（秒，选填）<input class="input" type="number" min="0" step="0.000001"
                value=${highlight} disabled=${disabled} onInput=${event => onPreference({highlight: event.currentTarget.value})} /></label>
            ${!valid && html`<p class="note">高潮时间须在成片时长内。</p>`}
            <p class="hint">最多分析 6 首已声明使用权的本机音乐，优先覆盖所选情绪和已标注高潮，再按时长选曲。</p>
            <button class="btn ghost" type="button" disabled=${disabled || !valid || match.busy} onClick=${match.analyze}>分析本机配乐节拍</button>
            ${match.busy && html`<p class="note" role="status">正在分析本机配乐节拍…</p>`}
            ${catalogChanged ? html`<p class="note" role="status">曲库标注已更新。请在「曲库标注」中刷新曲库后重新分析。</p>`
                : match.suggestions && !matched && html`<p class="note" role="status">没有可信节拍或可用标注匹配，仍按时长推荐。你也可以手工选用曲目。</p>`}
            ${match.error && html`<p class="note" role="status">节拍分析失败，仍按时长推荐。${match.error}</p>`}
            <ul>${suggestions.map(({track, result}) => html`<li key=${track.trackId}>
                <button class="btn ghost" type="button" style="max-width:100%;overflow-wrap:anywhere" disabled=${disabled || selectedId === track.trackId}
                    onClick=${() => select(track, result)}>${selectedId === track.trackId ? "已选用" : "选用"} ${track.title}</button>
                <span class="hint"> ${track.durationUs >= durationUs ? "单次覆盖" : "需要循环"} · ${(track.durationUs / 1e6).toFixed(1)} 秒</span>
                ${result && html`<span class="hint"> · ${musicMatchText(result)}</span>`}
                ${(result?.moods || track.annotation) && html`<div class="hint">${musicAnnotationText(result || track.annotation)}</div>`}
            </li>`)}</ul>` : html`<p class="hint">上传音乐并声明有权使用后，可按成片时长获得建议。</p>`}
    </div>`;
}

// Match the server's paid gate, including Qwen's single-count punctuation.
const isQwen = voice => voice?.voiceId?.startsWith("qwen-tts:");
const billedCharacters = (text, voice) => isQwen(voice)
    ? [...text].reduce((n, c) => n + (/[\p{Unified_Ideograph}\uf900-\ufaff\u{2f800}-\u{2fa1f}]/u.test(c) ? 2 : 1), 0)
    : [...text].reduce((n, c) => n + ((c >= "\u2e80" && c <= "\u9fff") || (c >= "\uf900" && c <= "\uffef") ? 2 : 1), 0);
const costOf = (text, voice) => (voice?.paid ? Math.round(billedCharacters(text, voice) * voice.yuanPer10kCharacters * 10) / 100000 : 0);

const projectMusicPath = "/api/enterprise/brand-music-library";
const maxProjectTracks = 50;
const musicReceiptKey = ({trackId, trackReceiptSha256}) => `${trackId}:${trackReceiptSha256}`;

function rebaseProjectTracks(base, draft, latest) {
    const index = rows => new Map(rows.map(row => [row.trackId, row]));
    const before = index(base), desired = index(draft), merged = index(latest);
    const conflicts = new Map();
    for (const id of new Set([...before.keys(), ...desired.keys()])) {
        const original = before.get(id)?.trackReceiptSha256;
        const local = desired.get(id);
        if (original === local?.trackReceiptSha256) continue;
        const remote = merged.get(id)?.trackReceiptSha256;
        if (remote !== original && remote !== local?.trackReceiptSha256) {
            conflicts.set(id, local?.trackReceiptSha256 ?? null);
        } else if (local) {
            merged.set(id, local);
        } else {
            merged.delete(id);
        }
    }
    return {rows: [...merged.values()], conflicts};
}

function useProjectMusic(project) {
    const [snapshot, setSnapshot] = useState(null);
    const [state, setState] = useState({busy: false, needsRefresh: true, error: ""});
    const controller = useRef(null), pending = useRef(false);
    const request = async (change, received) => {
        const signal = controller.current?.signal;
        if (!signal || signal.aborted || pending.current || (change && state.needsRefresh)) return;
        pending.current = true;
        setState({busy: true, needsRefresh: true, error: ""});
        try {
            const result = change
                ? await client.api(projectMusicPath, {}, {signal, body: {projectId: project, expectedTemplateSha256: snapshot.revisionSha256, ...change}})
                : await client.api(projectMusicPath, {projectId: project}, {signal});
            if (signal.aborted) return;
            if (result.revisionSha256 === undefined) throw Error("未读取到项目配乐库的修订回执。");
            setSnapshot(result);
            setState({busy: false, needsRefresh: false, error: ""});
            received?.(result);
        } catch (reason) {
            if (signal.aborted) return;
            const conflict = reason.status === 409 || /(?:^|[._])conflict$/.test(reason.code || "");
            setState({busy: false, needsRefresh: !change || conflict || reason.status === 404 || reason.status >= 500 || !reason.status, error: reason.message});
        } finally {
            pending.current = false;
        }
    };
    useLayoutEffect(() => {
        controller.current = new AbortController();
        void request();
        return () => controller.current.abort();
    }, []);
    return {...state, snapshot, request};
}

function ProjectMusicRows({rows, catalog, checking, selectedKey, savedKeys, disabled, onSelect, onRemove}) {
    return html`<ul class="facts">${rows.map(ref => {
        const key = musicReceiptKey(ref), track = catalog.get(key);
        const title = track?.title || `曲目 ${ref.trackId.slice(0, 8)}`;
        return html`<li key=${key}>
            <strong>${title}</strong>
            ${track && !checking ? html`
                <audio src=${musicUrl(track)} controls preload="none" aria-label=${`试听原音 ${title}`} style="width:100%"></audio>
                <button type="button" class="btn ghost" disabled=${disabled || !savedKeys.has(key) || selectedKey === key}
                    onClick=${() => onSelect(track)}>${selectedKey === key ? "已用作当前配乐" : "用作当前配乐"}</button>`
                : html`<p class="hint">${checking ? "正在核对曲目…" : "曲目或登记回执失效，可移除。"}</p>`}
            <button type="button" class="btn ghost" aria-label=${`移除 ${title}`} onClick=${() => onRemove(ref.trackId)}>移除</button>
        </li>`;
    })}</ul>`;
}

function ProjectMusicConflicts({conflicts, onResolve}) {
    if (!conflicts.size) return null;
    return html`<div role="alert">
        <p>同一曲目在两边被改动。请重新选择曲目，或确认沿用最新名单中的选择。</p>
        <ul>${[...conflicts].map(([id, receipt]) => html`<li key=${id}>曲目 ${id.slice(0, 8)} ·
            ${receipt ? `本地选择的回执 ${receipt.slice(0, 8)}` : "本地选择移除"}
            <button type="button" class="btn ghost" onClick=${() => onResolve(id)}>保留最新名单中的选择</button>
        </li>`)}</ul>
    </div>`;
}

function ProjectMusicEditor({project, music, selectedKey, disabled, onSelect}) {
    const store = useProjectMusic(project);
    const [draft, setDraft] = useState(null), [candidateId, setCandidateId] = useState("");
    const [actor, setActor] = useState(""), [notice, setNotice] = useState("");
    const [conflicts, setConflicts] = useState(() => new Map());
    const saved = store.snapshot?.template?.tracks ?? [];
    const savedKeys = new Set(saved.map(musicReceiptKey));
    const rows = draft ?? saved;
    const allowed = music.tracks.filter(track => track.licenseStatus === "user_declared");
    const catalog = new Map(allowed.map(track => [musicReceiptKey(track), track]));
    const available = allowed.filter(track => !rows.some(row => row.trackId === track.trackId));
    const candidate = available.find(track => track.trackId === candidateId);
    const additions = rows.map(musicReceiptKey).filter(key => !savedKeys.has(key));
    const save = () => {
        if (!canSave) return;
        setNotice("");
        void store.request({actor: actor.trim(), template: {tracks: rows}}, result => {
            setDraft(null);
            setNotice(result.template ? "项目配乐库已保存。" : "项目配乐库已清空。");
        });
    };
    const refresh = () => {
        setNotice("");
        void music.reload();
        void store.request(undefined, result => {
            if (!draft) return;
            const rebased = rebaseProjectTracks(saved, draft, result.template?.tracks ?? []);
            setDraft(rebased.rows);
            setConflicts(current => new Map([...current, ...rebased.conflicts]));
            setNotice("已根据最新名单合并可保留的本地增删。");
        });
    };
    const resolve = id => setConflicts(current => {
        const next = new Map(current); next.delete(id); return next;
    });
    const add = () => {
        if (!candidate || rows.length >= maxProjectTracks || music.refreshing || music.error) return;
        const {trackId, trackReceiptSha256} = candidate;
        setDraft([...rows, {trackId, trackReceiptSha256}]); setCandidateId(""); setNotice(""); resolve(trackId);
    };
    const remove = id => { setDraft(rows.filter(row => row.trackId !== id)); setNotice(""); resolve(id); };
    const canSave = !store.busy && !store.needsRefresh && draft && !!actor.trim() && !conflicts.size
        && rows.length <= maxProjectTracks
        && (!additions.length || (!music.refreshing && !music.error && additions.every(key => catalog.has(key))));
    return html`<div>
        ${store.snapshot && html`<fieldset class="enterprise-fields" disabled=${store.busy}>
            <p class="hint">已选 ${rows.length} / ${maxProjectTracks} 首。入库须声明使用权。</p>
            ${rows.length > maxProjectTracks && html`<p class="note" role="alert">合并后的曲目超出上限。请移除部分曲目后再保存。</p>`}
            <${ProjectMusicConflicts} conflicts=${conflicts} onResolve=${resolve} />
            <${ProjectMusicRows} rows=${rows} catalog=${catalog} checking=${music.refreshing} selectedKey=${selectedKey}
                savedKeys=${savedKeys}
                disabled=${disabled || !!music.error || store.needsRefresh} onSelect=${onSelect}
                onRemove=${remove} />
            <label class="form-row">选择已声明使用权的曲目<select class="select" value=${candidate?.trackId || ""}
                onChange=${event => setCandidateId(event.currentTarget.value)}>
                <option value="">请选择曲目</option>
                ${available.map(track => html`<option key=${track.trackId} value=${track.trackId}>${track.title}</option>`)}
            </select></label>
            <button type="button" class="btn ghost" disabled=${!candidate || rows.length >= maxProjectTracks || music.refreshing || !!music.error}
                onClick=${add}>添加到项目配乐库</button>
            <label class="form-row">负责人姓名<input class="input" value=${actor} maxLength="50" onInput=${event => setActor(event.currentTarget.value)} /></label>
            <button type="button" class="btn" disabled=${!canSave} onClick=${save}>保存项目配乐库</button>
        </fieldset>`}
        <button type="button" class="btn ghost" disabled=${store.busy} onClick=${refresh}>刷新项目配乐库</button>
        ${store.busy && html`<p class="note" role="status">正在处理项目配乐库…</p>`}
        ${notice && html`<p class="note" role="status">${notice}</p>`}
        ${store.error && html`<p class="note" role="alert">${store.error}</p>`}
        ${music.error && html`<p class="note" role="alert">本机曲库读取失败。${music.error}</p>`}
    </div>`;
}

function ProjectMusicLibrary(props) {
    const [visited, setVisited] = useState(false);
    return html`<details class="group" onToggle=${event => {
        const details = event.currentTarget;
        if (details.open) { setVisited(true); void props.music.reload(); }
        else for (const audio of details.querySelectorAll("audio")) audio.pause();
    }}>
        <summary>项目配乐库</summary>
        ${visited && html`<${ProjectMusicEditor} ...${props} />`}
    </details>`;
}

const localVoice = v => v?.paid === false && v.available !== false
    && typeof v.voiceId === "string" && !!v.voiceId && !/^(cosyvoice|qwen-tts):/.test(v.voiceId);
const usableVoice = v => localVoice(v) || (v?.paid === true && v.available === true && !!v.voiceId);
const simplifiedChinese = language => typeof language === "string" && language.split(";")
    .some(tag => ["804", "0804", "zh-cn"].includes(tag.trim().toLowerCase()));
export const preferLocal = (voices, id) => voices.find(v => localVoice(v) && v.voiceId === id)
    || voices.find(v => localVoice(v) && simplifiedChinese(v.language))
    || voices.find(localVoice);

function ShotNarration({editing, project, segment, scope, voices, defaultVoiceId, voicesStatus, blocked}) {
    const [text, setText] = useState("");
    const [status, setStatus] = useState({});
    const [jobId, setJobId] = useState("");
    const [textAsset, setTextAsset] = useState(null);
    const request = useRef(null);
    const view = useRef(null);
    if (view.current?.epoch !== editing.editEpoch || view.current?.blocked !== blocked) {
        view.current = {epoch: editing.editEpoch, blocked};
    }
    useLayoutEffect(() => () => request.current?.abort(), []);

    const original = editing.audio.narration;
    const voiceId = original ? editing.audio.asset?.voice?.voiceId : defaultVoiceId;
    const voice = voices.find(v => v.voiceId === voiceId && localVoice(v));
    const index = editing.editor?.clips.findIndex(clip => clip.clipId === segment.clipId) ?? -1;
    const clip = editing.editor?.clips[index];
    const problem = !clip ? "请在时间轴上选中一个镜头。"
        : blocked ? "请先结束当前操作，再编辑镜头旁白。"
        : editing.dirty ? "请先保存当前剪辑版本。"
        : voiceId?.startsWith("piper:") ? "Piper 只支持整篇内部试听，不能单独替换镜头旁白。"
        : voicesStatus || (!voice ? (original ? "需要原旁白的本机音色，当前音色不可用。" : "未找到已安装的本机音色。") : "");

    const synthesize = async () => {
        if (problem || request.current || !text.trim()) return;
        const controller = new AbortController();
        request.current = controller;
        const startedFrom = view.current;
        const active = () => !controller.signal.aborted;
        const current = () => active() && view.current === startedFrom;
        setStatus({busy: true, message: "正在用本机声音合成选中镜头的旁白…"});
        setTextAsset(null);
        try {
            const accepted = await client.submit("narration", {projectId: project, text: text.trim(), voiceId, segment}, scope);
            if (!current()) return;
            setJobId(accepted.jobId);
            const done = await client.settle(accepted.jobId, controller.signal);
            if (!current()) return;
            client.forgetIntent("narration", scope);
            if (wasCancelled(done)) { setStatus({message: STOPPED_NOTE}); return; }
            if (done.status !== "completed") throw Error(done.error?.message || client.jobStatus(done.status));
            const asset = done.narrationAsset;
            const placement = asset?.segmentPlacement;
            const startFrame = Math.min(original?.startFrame ?? clip.outputStartFrame, clip.outputStartFrame);
            const gainDb = original?.gainDb ?? 0;
            const ducking = original?.ducking ?? "off";
            if (asset?.assetJobId !== accepted.jobId || asset.voice?.voiceId !== voiceId
                || !/^[a-f0-9]{64}$/.test(asset.receiptSha256) || !placement
                || Object.entries(segment).some(([key, value]) => placement[key] !== value)
                || placement.startFrame !== startFrame || placement.gainDb !== gainDb || placement.ducking !== ducking) {
                throw Error("返回的旁白与选中镜头或剪辑版本不一致。");
            }
            editing.ops.narration({assetJobId: asset.assetJobId, receiptSha256: asset.receiptSha256,
                startFrame, gainDb, ducking}, asset);
            setTextAsset(asset);
            setStatus({message: "已应用选中镜头的旁白和字幕。可试听、撤销或保存版本。"});
        } catch (error) {
            if (current()) setStatus({error: true, message: `选中镜头旁白合成失败：${error.message}`});
        } finally {
            if (request.current === controller) request.current = null;
            setJobId("");
            if (active() && !current()) setStatus({error: true, message: "编辑状态已变化，当前音轨已保留。"});
        }
    };

    const stop = async () => {
        const controller = request.current;
        if (!controller || !jobId) return;
        try {
            if (!await requestNarrationStop(jobId)) { setStatus({...status, message: "任务已结束，无需停止。"}); return; }
            client.forgetIntent("narration", scope);
            request.current = null;
            controller.abort();
            setJobId("");
            setStatus({message: STOPPED_NOTE});
        } catch (error) {
            setStatus({...status, message: `停止失败：${error.message}`});
        }
    };

    return html`<div class="rules-result" role="group" aria-label="选中镜头旁白">
        ${clip && html`<p class="hint">第 ${index + 1} 个镜头${voice ? ` · ${voice.description}（本机）` : ""}</p>
            <label class="form-row">选中镜头旁白文字<textarea class="input" rows="3" value=${text} disabled=${!!problem || status.busy}
                onInput=${event => setText(event.currentTarget.value)}></textarea></label>
            <button type="button" class="btn" disabled=${!!problem || status.busy || !text.trim()} onClick=${synthesize}>本机合成选中镜头旁白</button>
            ${status.busy && jobId && html`<button type="button" class="btn ghost" onClick=${stop}>停止生成</button>`}
            <${NarrationTextLink} asset=${textAsset} />`}
        ${problem && html`<p class="hint">${problem}</p>`}
        ${status.message && html`<p class=${status.error ? "note warn" : "note"} role="status" aria-label="选中镜头旁白状态">${status.message}</p>`}
    </div>`;
}

export function AudioPanel({sketchActive = false, workId = null, commandPreview = false, musicSuggestion, musicSuggestionsDisabled = false, projectLibraryDisabled = false, shotNarrationDisabled = false,
    editing, project, game = "", fps, totalUs, music, onBusy}) {
    const {audio} = editing;
    const [voices, setVoices] = useState([]);
    const [defaultLocalVoiceId, setDefaultLocalVoiceId] = useState("");
    const [voicesStatus, setVoicesStatus] = useState("正在读取本机音色…");
    const [billing, setBilling] = useState({spent: 0, cap: 0});
    const [voicePreference, setVoicePreference] = useState("");
    const [explicitCloudId, setExplicitCloudId] = useState("");
    const voiceEpoch = useRef(0);
    // A saved draft is a preference for a local voice, not consent to select a paid one.
    const voiceId = voices.find(v => v.voiceId === voicePreference
        && (localVoice(v) || (v.voiceId === explicitCloudId && usableVoice(v))))?.voiceId || defaultLocalVoiceId;
    const [script, setScript] = useState(null);
    const [text, setText] = useState("");
    const [note, setNote] = useState("");
    const [working, setWorking] = useState("");
    const [declared, setDeclared] = useState(false);
    const musicFile = useRef(null), effectFile=useRef(null);
    const [draftMode, setDraftMode] = useState("");
    const [sourceMode, setSourceMode] = useState("");
    const [sourceNote, setSourceNote] = useState("");
    const [importing, setImporting] = useState(false);
    const [original, setOriginal] = useState(null);
    const [revisionOpen, setRevisionOpen] = useState(false);
    const [revisionText, setRevisionText] = useState("");
    const [revisionPreference, setRevisionPreference] = useState("");
    const revisionVoiceId = voices.find(v => localVoice(v) && v.voiceId === revisionPreference)?.voiceId
        || defaultLocalVoiceId;
    const [revisionNote, setRevisionNote] = useState("");
    const [narrationJobId, setNarrationJobId] = useState("");
    const narrationAbort = useRef(null);
    const busyEpoch = useRef(0);
    const draftEpoch = useRef(0);
    const synthEpoch = useRef(0);
    const revisionEpoch = useRef(0);
    const importRequest = useRef(null);
    const startAIOnOpen = useRef(false);
    const mounted = useRef(true);
    const scopeRef = useRef({project: "", jobId: "", planId: "", assetJobId: ""});
    const editGeneration = useRef({clips: editing.clips, audio, version: 0});
    if (editGeneration.current.clips !== editing.clips || editGeneration.current.audio !== audio) {
        editGeneration.current = {clips: editing.clips, audio, version: editGeneration.current.version + 1};
    }

    const baseJobId = editing.base?.jobId || "";
    const planId = editing.base?.planId || "";
    const attachedAssetJobId = audio.narration?.assetJobId || "";
    const parentReceipt = editing.editor?.expectedParentReceiptSha256;
    const importScope = JSON.stringify([project, workId, baseJobId, planId, attachedAssetJobId, parentReceipt]);
    const sourceScope = /^[0-9a-f]{64}$/.test(parentReceipt) ? importScope : null;
    const origin = useRef(null);
    const [originStatus, setOriginStatus] = useState("");
    const [checking, setChecking] = useState(false);
    const currentImportScope = useRef(importScope);
    currentImportScope.current = importScope;
    const freeKey = draftKey(project, baseJobId, planId, "", workId);
    const attachedDraftKey = draftKey(project, baseJobId, planId, attachedAssetJobId, workId);
    const projectLibraryScope = JSON.stringify([project, baseJobId, planId, editing.editor?.expectedParentReceiptSha256]);
    const segment = {parentJobId: baseJobId, planId, clipId: editing.selectedId,
        expectedParentReceiptSha256: editing.editor?.expectedParentReceiptSha256};
    const segmentScope = JSON.stringify(["shot-narration", project, segment]);
    const libraryDisabled = projectLibraryDisabled || commandPreview || !!working || editing.status !== "ready";
    const libraryTarget = useRef(null);
    libraryTarget.current = {scope: projectLibraryScope, disabled: libraryDisabled || music.refreshing || !!music.error};

    useEffect(() => {
        mounted.current = true;
        return () => {
            mounted.current = false;
            busyEpoch.current += 1;
            draftEpoch.current += 1;
            synthEpoch.current += 1;
            revisionEpoch.current += 1;
            importRequest.current?.abort();
        };
    }, []);

    const refreshVoices = async () => {
        const token = ++voiceEpoch.current;
        setVoicesStatus("正在读取本机音色…");
        setExplicitCloudId("");
        try {
            const data = await client.api("/api/creation/voices");
            if (!mounted.current || token !== voiceEpoch.current) return;
            const rows = data.voices || [];
            setVoices(rows);
            setBilling({spent: data.spentThisMonthYuan || 0, cap: data.monthlyCapYuan || 0});
            setDefaultLocalVoiceId(preferLocal(rows, data.defaultVoiceId)?.voiceId || "");
            setVoicesStatus("");
        } catch (error) {
            if (!mounted.current || token !== voiceEpoch.current) return;
            setVoices([]);
            setDefaultLocalVoiceId("");
            setVoicesStatus(`读取本机音色失败：${error.message}`);
        }
    };
    useEffect(() => { void refreshVoices(); }, []);

    // Recovery never replaces the edited text or synthesizes audio. AI results
    // are read only on request, never by replaying quote preparation or execution.
    const rememberOrigin = value => {
        origin.current = value;
        setChecking(false);
        setOriginStatus("");
    };
    const checkOrigin = async saved => {
        const current = () => mounted.current && origin.current === saved && currentImportScope.current === importScope;
        if (!saved || !sourceScope || !current()) return;
        setChecking(true);
        setOriginStatus("正在核对起草时的引用…");
        try {
            const prepared = saved.preparedHash;
            const result = prepared
                ? await ai.readSaved(prepared)
                : await client.api(`/api/creation/jobs/${encodeURIComponent(baseJobId)}/narration-script`, {planId});
            const data = prepared
                ? result.status === "completed" && result.purpose === "narration" && result.script
                : result;
            const verified = await draftOrigin(sourceScope, data, prepared);
            if (!current()) return;
            if (verified?.fingerprint !== saved.fingerprint) {
                setOriginStatus("起草来源已变化或不可用，未挂接引用；已保留手改正文。");
                return;
            }
            setScript(data);
            setOriginal({text: data.text, citations: data.citations || []});
            if (!attachedAssetJobId) setDraftMode(prepared ? "ai" : "drafted");
            setOriginStatus("已核对起草版本。引用只对应原稿，请另行核对修改后的正文。");
        } catch (error) {
            if (current()) setOriginStatus(`无法读取起草来源：${error.message}。未挂接引用，已保留正文。`);
        } finally {
            if (current()) setChecking(false);
        }
    };
    const restoreOrigin = saved => {
        rememberOrigin(saved);
        if (!saved || !sourceScope) setOriginStatus("没有可核对的起草版本，仅恢复正文。");
        else if (saved.preparedHash) setOriginStatus("原 AI 稿引用待核对，不会重新起草。");
        else void checkOrigin(saved);
    };

    // Scope change: bump epochs; do not write old text into the new key.
    useEffect(() => {
        draftEpoch.current += 1;
        synthEpoch.current += 1;
        revisionEpoch.current += 1;
        importRequest.current?.abort();
        startAIOnOpen.current = false;
        scopeRef.current = {project, jobId: baseJobId, planId, assetJobId: attachedAssetJobId};
        busyEpoch.current += 1;
        setScript(null);
        setText("");
        setNote("");
        setDraftMode("");
        setSourceMode("");
        setSourceNote("");
        setImporting(false);
        setOriginal(null);
        setWorking("");
        setRevisionOpen(false);
        setRevisionText("");
        setRevisionNote("");
        onBusy(false);
        rememberOrigin(null);
        setVoicePreference("");
        setRevisionPreference("");
        setExplicitCloudId("");
        // Attached drafts are restored only when their own editor is opened.
        if (attachedAssetJobId) return;
        const loaded = readDraft(localStorage, freeKey);
        if (loaded.ok && loaded.draft) {
            setText(loaded.draft.text);
            if (loaded.draft.voiceId) setVoicePreference(loaded.draft.voiceId);
            setDraftMode("handwritten");
            restoreOrigin(loaded.draft.origin);
            setNote(loaded.draft.origin ? "已恢复本机未合成文字。" : "已恢复本机未合成文字，来源需重新核对");
        } else if (!loaded.ok) {
            setNote(loaded.reason || "本机草稿异常");
        }
    }, [importScope]);

    useEffect(() => {
        scopeRef.current = {project, jobId: baseJobId, planId, assetJobId: attachedAssetJobId};
    }, [project, baseJobId, planId, attachedAssetJobId]);

    const busy = (value) => { setWorking(value); onBusy(!!value); return ++busyEpoch.current; };

    const persistFreeDraft = (nextText, nextVoice) => {
        const result = writeDraft(localStorage, freeKey, nextText, nextVoice, origin.current);
        if (!result.ok) setNote(result.reason);
    };

    const persistAttachedDraft = (nextText, nextVoice) => {
        const result = writeDraft(localStorage, attachedDraftKey, nextText, nextVoice, origin.current);
        if (!result.ok) setRevisionNote(result.reason);
    };

    const fillAttachedDraft = (data, reference = null) => {
        const loaded = readDraft(localStorage, attachedDraftKey);
        if (!loaded.ok) { setRevisionNote(loaded.reason); return false; }
        const previous = revisionOpen ? revisionText : loaded.draft?.text || "";
        if (previous.trim() && previous !== data.text
            && !confirm("替换当前待合成稿？当前修改将丢失，正在使用的音轨保持原样。")) return false;
        const requested = revisionOpen ? revisionVoiceId : loaded.draft?.voiceId || audio.asset?.voice?.voiceId;
        const chosen = voices.find(v => localVoice(v) && v.voiceId === requested)
            || preferLocal(voices, defaultLocalVoiceId);
        rememberOrigin(reference);
        setScript(reference ? data : null);
        setRevisionText(data.text);
        setRevisionPreference(chosen?.voiceId || "");
        setRevisionOpen(true);
        setOriginal({text: data.text, citations: data.citations || []});
        persistAttachedDraft(data.text, chosen?.voiceId || "");
        setRevisionNote("已填入待合成稿；请核对来源，再明确点击本机重新合成。旧音轨仍有效。");
        return true;
    };

    const draft = async () => {
        const editVersion = editGeneration.current.version;
        const token = ++draftEpoch.current;
        const task = busy("script"); setNote("");
        try {
            const data = await client.api(`/api/creation/jobs/${encodeURIComponent(editing.base.jobId)}/narration-script`, {planId: editing.base.planId});
            const reference = await draftOrigin(sourceScope, data);
            if (draftEpoch.current !== token || !mounted.current || currentImportScope.current !== importScope) return;
            if (editGeneration.current.version !== editVersion) return;
            if (audio.narration) { fillAttachedDraft(data, reference); return; }
            if (text.trim() && text !== data.text && !confirm("替换当前旁白稿？当前修改将丢失。")) return;
            rememberOrigin(reference);
            const citations = Array.isArray(data.citations) ? data.citations : [];
            setScript(data);
            setText(data.text);
            setDraftMode("drafted");
            setOriginal({text: data.text, citations});
            persistFreeDraft(data.text, voiceId);
        } catch (error) {
            if (draftEpoch.current === token && mounted.current) setNote(error.message);
        } finally {
            if (busyEpoch.current === task && mounted.current) busy("");
        }
    };

    const ai = useNarrationAI({editing, commandPreview, working: !!working || sourceMode === "import" || sourceMode === "closed", project,
        text: audio.narration ? revisionText : text, fallback: draft, adopt: async (data, preparedHash) => {
        const token = ++draftEpoch.current;
        const version = editGeneration.current.version;
        let reference = null;
        try {
            if (preparedHash) reference = await draftOrigin(sourceScope, data, preparedHash);
        } catch (error) {
            if (mounted.current && token === draftEpoch.current) setNote(`无法记录旁白来源：${error.message}`);
            return;
        }
        if (!mounted.current || token !== draftEpoch.current || currentImportScope.current !== importScope
            || version !== editGeneration.current.version) return;
        if (audio.narration) { fillAttachedDraft(data, reference); return; }
        if (text.trim() && text !== data.text && !confirm("替换当前旁白稿？当前修改将丢失。")) return;
        rememberOrigin(reference);
        setScript(data); setText(data.text); setDraftMode("ai");
        setOriginal({text: data.text, citations: data.citations || []});
        persistFreeDraft(data.text, voiceId);
        setNote("已填入 AI 旁白草稿，请核对后用本机声音试听。");
    }});

    const stopImport = () => {
        importRequest.current?.abort();
        setImporting(false);
    };

    const changeSource = (mode) => {
        startAIOnOpen.current = false;
        stopImport();
        draftEpoch.current += 1;
        if (working === "script") busy("");
        setSourceMode(mode);
        setSourceNote(mode === "closed" ? "已退出旁白来源编辑，当前稿件保留。" : "");
        if (mode === "ai") {
            if (sourceMode === "" || sourceMode === "ai") void ai.start();
            else startAIOnOpen.current = true;
        }
    };

    useEffect(() => {
        if (sourceMode !== "ai" || !startAIOnOpen.current) return;
        startAIOnOpen.current = false;
        void ai.start();
    }, [sourceMode]);

    const importDraft = async (file) => {
        if (!file) return;
        if (!/\.(txt|md|pdf|docx)$/i.test(file.name) || file.size > NARRATION_IMPORT_BYTES || !file.size) {
            setSourceNote("请选择 10 MB 以内且非空的 TXT、MD、PDF 或 DOCX 旁白稿。");
            return;
        }
        stopImport();
        const controller = new AbortController();
        importRequest.current = controller;
        const current = () => !controller.signal.aborted && mounted.current && currentImportScope.current === importScope;
        setImporting(true);
        setSourceNote(`正在读取「${file.name}」…`);
        try {
            const dataBase64 = await readBase64(file);
            if (!current()) return;
            const data = await client.api("/api/creation/narration-draft-import", {},
                {signal: controller.signal, body: {filename: file.name, dataBase64}});
            if (!current()) return;
            if (typeof data?.text !== "string" || !data.text.trim()) throw new Error("文件没有可用文字");
            if (audio.narration) {
                if (!fillAttachedDraft({text: data.text})) {
                    setSourceNote("文件已读出，当前待合成稿保留。");
                    return;
                }
            } else {
                rememberOrigin(null);
                setScript(null);
                setOriginal(null);
                setText(data.text);
                setDraftMode("imported");
                persistFreeDraft(data.text, voiceId);
            }
            setSourceNote(data.requiresReview
                ? `已读取「${file.name}」。PDF 文字经 OCR 识别，合成前请核对。`
                : `已读取「${file.name}」，可编辑后用本机声音合成。`);
        } catch (error) {
            if (current()) setSourceNote(`导入旁白稿失败：${error.message}。原稿仍保留。`);
        } finally {
            if (importRequest.current === controller && mounted.current) {
                importRequest.current = null;
                setImporting(false);
            }
        }
    };

    const restoreOriginal = () => {
        if (draftMode !== "drafted" || !original) return;
        if (!confirm("恢复起草原文？当前修改将丢失。")) return;
        setText(original.text);
        setScript((prev) => prev ? {...prev, text: original.text, citations: original.citations} : {text: original.text, citations: original.citations, charactersPerSecond: 3.5});
        setNote("已恢复起草原文（未发起网络请求）。");
        persistFreeDraft(original.text, voiceId);
    };

    const synthesize = async () => {
        const chosen = voices.find(v => usableVoice(v) && v.voiceId === voiceId), body = text.trim();
        if (!chosen || voicesStatus || (chosen.paid && explicitCloudId !== voiceId) || !body) return;
        const token = ++synthEpoch.current;
        busy("voice"); setNote(chosen?.paid ? "正在用云端语音合成…" : "正在用本机语音合成…");
        const controller = new AbortController();
        narrationAbort.current = controller;
        try {
            const accepted = await client.submit("narration", {projectId: project, text: body, voiceId, ...(chosen?.paid ? {costConfirmationYuan: costOf(body, chosen)} : {})});
            if (synthEpoch.current !== token || !mounted.current) return;
            // Stopping is offered for free local voices only: a paid job may already be billed.
            if (!chosen?.paid) setNarrationJobId(accepted.jobId);
            const done = await client.settle(accepted.jobId, controller.signal);
            if (synthEpoch.current !== token || !mounted.current) return;
            if (wasCancelled(done)) { client.forgetIntent("narration"); setNote(STOPPED_NOTE); return; }
            if (done.status !== "completed" || !done.narrationAsset) throw new Error(`合成失败：${done.error?.message || done.status}`);
            client.forgetIntent("narration");
            const asset = done.narrationAsset;
            editing.ops.narration({assetJobId: asset.assetJobId, receiptSha256: asset.receiptSha256, startFrame: 0, gainDb: 0, ducking: "narration-v1"}, asset);
            setNote(`已合成 ${asset.durationSeconds.toFixed(1)} 秒旁白，播放预览可以试听；满意后保存版本。`);
            if (chosen?.paid) void client.api("/api/creation/voices").then((data) => setBilling({spent: data.spentThisMonthYuan || 0, cap: data.monthlyCapYuan || 0})).catch(() => {});
        } catch (error) {
            if (synthEpoch.current === token && mounted.current) setNote(error.message);
        } finally {
            if (narrationAbort.current === controller) { narrationAbort.current = null; if (mounted.current) setNarrationJobId(""); }
            if (synthEpoch.current === token && mounted.current) busy("");
        }
    };

    // Stop the running local narration job: ask the server, stop polling, free the panel for a new try.
    const stopNarration = async () => {
        const controller = narrationAbort.current, id = narrationJobId, kind = working;
        if (!controller || !id || !["voice", "revise"].includes(kind)) return;
        const setMessage = kind === "revise" ? setRevisionNote : setNote;
        try {
            if (!await requestNarrationStop(id)) { setMessage("任务已结束，无需停止。"); return; }
            if (kind === "revise") { revisionEpoch.current += 1; client.forgetIntent("narration", `revise:${attachedAssetJobId || "none"}`); }
            else { synthEpoch.current += 1; client.forgetIntent("narration"); }
            narrationAbort.current = null;
            controller.abort();
            setNarrationJobId("");
            busy("");
            setMessage(kind === "revise" ? "已停止，已保留旧音轨，可重新合成。" : STOPPED_NOTE);
        } catch (error) {
            setMessage(`停止失败：${error.message}`);
        }
    };

    const openRevision = () => {
        if (!audio.narration || !audio.asset) return;
        setOriginal(null);
        setScript(null);
        rememberOrigin(null);
        const initial = String(audio.asset.text ?? "");
        const key = attachedDraftKey;
        const loaded = readDraft(localStorage, key);
        let nextText = initial;
        let nextVoice = audio.asset?.voice?.voiceId || defaultLocalVoiceId;
        let msg = "待合成稿已打开；旧音轨仍有效，直到本机重合成成功并适配当前时间线。";
        if (loaded.ok && loaded.draft) {
            nextText = loaded.draft.text;
            if (loaded.draft.voiceId) nextVoice = loaded.draft.voiceId;
            msg = loaded.draft.origin ? "已恢复本机未合成文字。" : "已恢复本机未合成文字，来源需重新核对";
            restoreOrigin(loaded.draft.origin);
        } else if (!loaded.ok) {
            msg = loaded.reason || msg;
        } else {
            writeDraft(localStorage, key, initial, nextVoice);
        }
        setRevisionText(nextText);
        setRevisionPreference(nextVoice);
        setRevisionOpen(true);
        setRevisionNote(msg);
    };

    const cancelRevision = () => {
        // Keep local unfinished text; do not remove old track.
        rememberOrigin(null);
        setRevisionOpen(false);
        setRevisionNote("已取消文字编辑；旧音轨未移除，本机未合成文字仍保留。");
    };

    const clearRevisionDraft = () => {
        if (!confirm("清除本机草稿？仅删除当前条目的未合成文字，不会移除已保存音轨。")) return;
        const key = attachedDraftKey;
        const result = clearDraft(localStorage, key);
        if (!result.ok) {
            setRevisionNote(result.reason);
            return;
        }
        rememberOrigin(null);
        setScript(null);
        setRevisionText(String(audio.asset?.text ?? ""));
        setOriginal(null);
        setRevisionNote("已清除本机草稿；已保存音轨保持原样。");
    };

    const clearFreeDraft = () => {
        if (!confirm("清除本机草稿？仅删除当前条目的未合成文字。")) return;
        const key = freeKey;
        const result = clearDraft(localStorage, key);
        if (!result.ok) {
            setNote(result.reason);
            return;
        }
        rememberOrigin(null);
        setNote("已清除本机草稿。");
    };

    const resynthesize = async () => {
        const chosen = voices.find((v) => v.voiceId === revisionVoiceId);
        if (!chosen || voicesStatus || !usableVoice(chosen)) {
            setRevisionNote("请选择可用的本机声音。");
            return;
        }
        if (chosen.paid) {
            setRevisionNote("新增编辑/重合成路径仅支持本机免费声音；付费音色请使用原有付费合成流程。");
            return;
        }
        const body = String(revisionText ?? "");
        if (!body.trim()) {
            setRevisionNote("待合成稿为空。");
            return;
        }
        const token = ++revisionEpoch.current;
        const editVersion = editGeneration.current.version;
        const scopeSnapshot = {
            project,
            jobId: baseJobId,
            planId,
            assetJobId: attachedAssetJobId,
            startFrame: audio.narration?.startFrame ?? 0,
            gainDb: audio.narration?.gainDb ?? 0,
            ducking: audio.narration?.ducking ?? "off",
            mix: audio.mix,
        };
        busy("revise");
        setRevisionNote("正在用本机语音重新合成…");
        const controller = new AbortController();
        narrationAbort.current = controller;
        try {
            const payload = {projectId: project, text: body.trim(), voiceId: revisionVoiceId};
            const accepted = await client.submit("narration", payload, `revise:${attachedAssetJobId || "none"}`);
            if (revisionEpoch.current !== token || !mounted.current) return;
            setNarrationJobId(accepted.jobId);
            const done = await client.settle(accepted.jobId, controller.signal);
            if (revisionEpoch.current !== token || !mounted.current) return;
            if (wasCancelled(done)) {
                client.forgetIntent("narration", `revise:${attachedAssetJobId || "none"}`);
                setRevisionNote("已停止，已保留旧音轨，可重新合成。");
                return;
            }
            // Still same attached scope?
            if (
                scopeRef.current.project !== scopeSnapshot.project
                || scopeRef.current.jobId !== scopeSnapshot.jobId
                || scopeRef.current.planId !== scopeSnapshot.planId
                || scopeRef.current.assetJobId !== scopeSnapshot.assetJobId
            ) {
                return;
            }
            if (done.status !== "completed" || !done.narrationAsset) {
                throw new Error(`重合成失败：${done.error?.message || done.status}`);
            }
            const asset = done.narrationAsset;
            if (editGeneration.current.version !== editVersion) {
                setRevisionNote("时间线或声音设置已改变，已保留当前音轨；请重新合成。");
                return;
            }
            const trial = {
                narration: {
                    assetJobId: asset.assetJobId,
                    receiptSha256: asset.receiptSha256,
                    startFrame: scopeSnapshot.startFrame,
                    gainDb: scopeSnapshot.gainDb,
                    ducking: scopeSnapshot.ducking,
                },
                asset,
            };
            const problem = narrationProblem(trial, totalUs, fps);
            if (problem) {
                setRevisionNote(`新旁白不适配当前时间线，已保留旧音轨：${problem}`);
                return;
            }
            client.forgetIntent("narration", `revise:${scopeSnapshot.assetJobId || "none"}`);
            editing.ops.narration(trial.narration, asset);
            setRevisionNote(`已用新旁白替换音轨（${asset.durationSeconds.toFixed(1)} 秒），位置/增益/闪避与配乐保持不变。`);
            setRevisionOpen(false);
        } catch (error) {
            if (revisionEpoch.current === token && mounted.current) {
                setRevisionNote(`重合成失败，已保留旧音轨：${error.message}`);
            }
        } finally {
            if (narrationAbort.current === controller) { narrationAbort.current = null; if (mounted.current) setNarrationJobId(""); }
            if (revisionEpoch.current === token && mounted.current) busy("");
        }
    };

    const upload = async (file, asEffect=false) => {
        if (!file) return;
        if (file.size > 30 * 1048576) { setNote("音乐文件不能超过 30 MB。"); return; }
        const token = ++synthEpoch.current;
        busy("music"); setNote("正在登记音乐…");
        try {
            const data = await readBase64(file);
            if (synthEpoch.current !== token || !mounted.current) return;
            const track = await client.api("/api/creation/music", {}, {body: {fileName: file.name, dataBase64: data, title: file.name.replace(/\.[^.]+$/, ""), licenseStatus: declared ? "user_declared" : "unknown"}});
            if (synthEpoch.current !== token || !mounted.current) return;
            await music.reload();
            if (asEffect) {
                selectEffect(track);
                setNote("已加入一次性音效 · "+track.title);
                return;
            }
            editing.ops.mix({bgm: {trackId: track.trackId, trackReceiptSha256: track.trackReceiptSha256, gainDb: -12}});
            setNote(`已加入音乐“${track.title}”（${(track.durationUs / 1e6).toFixed(0)} 秒）。`);
        } catch (error) {
            if (synthEpoch.current === token && mounted.current) setNote(error.message);
        } finally {
            if (synthEpoch.current === token && mounted.current) busy("");
        }
    };

    const n = audio.narration, asset = audio.asset, bgm = audio.mix.bgm;
    const effect=audio.mix.effect;
    const selectEffect=track=>editing.ops.mix({effect:track?{
        trackId:track.trackId,trackReceiptSha256:track.trackReceiptSha256,
        startFrame:effect?.startFrame??0,gainDb:effect?.gainDb??-12,
    }:undefined});
    const selectMusic = (track) => editing.ops.mix({bgm: track ? {
        trackId: track.trackId, trackReceiptSha256: track.trackReceiptSha256, gainDb: bgm?.gainDb ?? -12,
    } : null});
    const selected = voices.find(v => usableVoice(v) && v.voiceId === voiceId), paid = !!selected?.paid, cost = costOf(text.trim(), selected);
    const modelOf = v => v.paid ? v.model : "本机免费";
    const models = [...new Set(voices.map(modelOf))];
    const showModels = voices.some(v => v.paid && v.model);
    const currentModel = selected ? modelOf(selected) : "";
    const matchingVoices = showModels ? voices.filter(v => modelOf(v) === currentModel) : voices;
    const chooseVoice = value => {
        setVoicePreference(value);
        setExplicitCloudId(voices.some(v => v.voiceId === value && v.paid && usableVoice(v)) ? value : "");
        persistFreeDraft(text, value);
    };
    const chooseModel = model => {
        const options = voices.filter(v => modelOf(v) === model && usableVoice(v));
        const chosen = options.find(v => v.voiceId === voicePreference || v.voiceId === defaultLocalVoiceId) || options[0];
        if (chosen) chooseVoice(chosen.voiceId);
    };
    const revisionVoice = voices.find(v => localVoice(v) && v.voiceId === revisionVoiceId);
    const loadingVoices = voicesStatus === "正在读取本机音色…";
    const estimate = text.trim() ? text.trim().length / (script?.charactersPerSecond || 3.5) : 0;
    const charCount = codepoints(text);
    const citations = ["drafted", "ai"].includes(draftMode) ? (original?.citations || script?.citations || []) : [];
    const editedAway = ["drafted", "ai"].includes(draftMode) && original && text !== original.text;
    const sourceLines = original && script?.lines?.filter(line => line.observationQuote || line.clipId);
    const referenceView = html`<div class="draft-references">
        ${originStatus && html`<p class="hint" role="status">${originStatus}</p>`}
        ${origin.current && !original && sourceScope && html`<button type="button" class="btn ghost"
            disabled=${checking || !!working} onClick=${() => void checkOrigin(origin.current)}>核对起草引用（只读）</button>`}
        ${sourceLines?.length > 0 && html`<details class="group" aria-label="起草镜头引用">
            <summary>${script.generator === "offline-ad-evidence-v1" ? "卖点对应画面"
                : script.generator === "offline-commentary-evidence-v1" ? "解说对应画面" : "起草镜头引用"}（${sourceLines.length}）</summary>
            <ul class="facts">${sourceLines.map(line => html`<li>
                ${Number.isFinite(line.outputStartFrame) ? (line.outputStartFrame / fps).toFixed(2) + " 秒 · " : ""}
                ${line.topic || line.text}
                ${line.observationQuote && html`<div class="hint">${line.observationQuote}</div>`}
                ${(line.knowledgeUses || []).map(use => html`<blockquote>知识引文：${use.quote}</blockquote>`)}
            </li>`)}</ul>
        </details>`}
    </div>`;
    const showEditor = !n && !!draftMode;
    const revising = working === "revise";
    const paramsLocked = revising;
    const gainSelect = (value, onChange, label, locked = false) => html`<label class="form-row">${label}<select class="select" value=${String(value ?? 0)} disabled=${locked} onChange=${(e) => onChange(Number(e.currentTarget.value))}>
        ${GAINS.map((g) => html`<option value=${String(g)}>${g === 0 ? "原音量" : `${g} dB`}</option>`)}</select></label>`;

    const toolButtons = (value, labelPrefix) => {
        const usable = String(value ?? "").trim().length > 0;
        return html`<div class="actions-row">
            <button type="button" class="btn ghost" disabled=${!usable} aria-label=${`${labelPrefix}复制旁白稿`}
                onClick=${() => void client.copyText(value, () => setNote("已复制旁白稿到剪贴板"), () => setNote("无法自动复制，请手动选择旁白文字复制"))}>复制旁白稿</button>
            <button type="button" class="btn ghost" disabled=${!usable} aria-label=${`${labelPrefix}下载旁白TXT`}
                onClick=${() => { downloadTxt(value); setNote("已下载 narration-draft.txt"); }}>下载旁白TXT</button>
        </div>`;
    };

    return html`<div class="field audio-panel"><div class="k">旁白</div>
        <div class="voice-availability">
            ${voicesStatus && html`<p role="status">${voicesStatus}</p>`}
            ${!loadingVoices && !defaultLocalVoiceId && html`<p class="note">未找到可用的本机声音。Windows 请安装兼容 SAPI 的中文语音包；Linux 请核对已预置的本机 Piper 试听环境，再重新检测。不会自动切换到付费声音。</p>`}
            ${!loadingVoices && defaultLocalVoiceId && (revisionOpen
                ? revisionPreference && revisionPreference !== revisionVoiceId
                : !n && voicePreference && voicePreference !== voiceId)
                && html`<p class="hint">未沿用原音色，已选择当前可用的免费本机声音。请在合成前核对。</p>`}
            <button type="button" class="btn ghost" disabled=${loadingVoices || !!working}
                onClick=${refreshVoices}>重新检测本机音色</button>
        </div>
        <div class="actions-row" role="group" aria-label="旁白稿来源">
            <button type="button" class="btn ghost" disabled=${!!working || ai.busy || commandPreview || editing.dirty || editing.status !== "ready"}
                aria-pressed=${sourceMode === "ai"} onClick=${() => changeSource("ai")}>${working === "script" || ai.busy ? "正在起草…" : "AI 编写"}</button>
            <button type="button" class="btn ghost" disabled=${!!working && working !== "script"}
                aria-pressed=${sourceMode === "import"} onClick=${() => changeSource("import")}>导入旁白稿</button>
            ${["ai", "import"].includes(sourceMode) && html`<button type="button" class="btn ghost"
                onClick=${() => changeSource("closed")}>取消选择旁白来源</button>`}
        </div>
        ${sourceMode === "import" && html`<label class="form-row">选择旁白文件
            <input class="input" type="file" accept=".txt,.md,.pdf,.docx" disabled=${importing}
                onChange=${e => { void importDraft(e.currentTarget.files?.[0]); e.currentTarget.value = ""; }} />
        </label>`}
        ${sourceNote && html`<p class="hint" role="status" aria-label="旁白来源状态">${sourceNote}</p>`}
        ${sourceMode === "ai" && ai.view}
        ${n && asset ? html`
            <div class="v">${asset.voice?.description || "本机语音"} · ${asset.durationSeconds.toFixed(1)} 秒</div>
            ${asset.captionCueCount > 0 ? html`<p class="hint">${asset.captionCueCount} 段旁白字幕随音轨移动，在导出设置开启字幕即可查看。</p>`
                : asset.captionCueCount === 0 ? html`<p class="hint">可在「编辑旁白文字」中用本机重新合成，生成旁白字幕。</p>` : null}
            <p class="hint clamp" aria-label="正在使用的旁白文字">${asset.text}</p>
            ${toolButtons(asset.text || "", "已挂接")}
            <div class="actions-row"><${NarrationTextLink} asset=${asset} /></div>
            <div class="pair even">
                <label class="form-row">起点（成片秒）<input class="input" type="number" min="0" step="0.5" max=${(maxNarrationStart(Math.round((totalUs * fps) / 1e6), fps, asset) / fps).toFixed(1)} disabled=${paramsLocked} value=${(n.startFrame / fps).toFixed(1)}
                    onChange=${(e) => editing.ops.narration({...n, startFrame: Math.max(0, Math.min(maxNarrationStart(Math.round((totalUs * fps) / 1e6), fps, asset), Math.round(Number(e.currentTarget.value) * fps)))})} /></label>
                ${gainSelect(n.gainDb, (g) => editing.ops.narration({...n, gainDb: g}), "旁白音量", paramsLocked)}
            </div>
            <label class="check"><input type="checkbox" disabled=${paramsLocked} checked=${n.ducking === "narration-v1"} onChange=${(e) => editing.ops.narration({...n, ducking: e.currentTarget.checked ? "narration-v1" : "off"})} /> 旁白响起时压低原声和音乐</label>
            <div class="actions-row">
                <button type="button" class="btn ghost" disabled=${revising} aria-label="编辑旁白文字" onClick=${openRevision}>编辑旁白文字</button>
                <button type="button" class="btn ghost danger" disabled=${paramsLocked} onClick=${() => editing.ops.narration(null)}>移除旁白</button>
            </div>
            ${revisionOpen && html`<div class="rules-result" aria-label="旁白待合成稿区域">
                <p class="hint">待合成稿（与正在使用的音轨区分；旧音轨仍有效）</p>
                <textarea class="input" rows="6" value=${revisionText} disabled=${revising} aria-label="旁白待合成稿"
                    onInput=${(e) => {
                        const value = e.currentTarget.value;
                        if (importing) { stopImport(); setSourceNote("已停止导入，保留当前编辑。"); }
                        draftEpoch.current += 1;
                        setRevisionText(value);
                        persistAttachedDraft(value, revisionVoiceId);
                    }}></textarea>
                <p class="hint" aria-label="待合成稿字符数">${codepoints(revisionText)} 字</p>
                ${original && revisionText !== original.text && script && html`<p class="note warn" role="status">起草时参考资料，正文已编辑，请核对</p>`}
                ${referenceView}
                ${original?.citations?.length > 0 && html`<details aria-label="待合成旁白知识引用"><summary>起草时参考资料（正文修改后请重新核对）</summary>
                    <ul>${original.citations.map(row => html`<li>${row.text}<div class="hint">${row.citation || row.title || ""}</div><${CitationCheck} entryId=${row.entryId} excerpt=${row.text} /></li>`)}</ul></details>`}
                ${toolButtons(revisionText, "待合成")}
                <label class="form-row">声音（仅本机）<select class="select" value=${revisionVoiceId} disabled=${revising} aria-label="待合成声音"
                    onChange=${(e) => {
                        const value = e.currentTarget.value;
                        setRevisionPreference(value);
                        persistAttachedDraft(revisionText, value);
                    }}>
                    ${!revisionVoiceId && html`<option value="">暂无可用本机声音</option>`}
                    ${voices.filter(localVoice).map((v) => html`<option value=${v.voiceId}>${v.description}</option>`)}
                    ${voices.some((v) => v.paid) ? html`<option value="" disabled=${true}>付费音色不可用于本路径</option>` : null}
                </select></label>
                ${revisionVoice?.paid ? html`<p class="note warn">付费音色已禁用该新增重合成路径。</p>` : revisionVoiceId?.startsWith("piper:") ? html`<p class="note">Piper 离线整篇重合成。音色授权未知，仅限内部试听。</p>` : html`<p class="hint">本机 Windows 语音重合成，免费离线。</p>`}
                <div class="actions-row">
                    <button type="button" class="btn" disabled=${importing || revising || !!voicesStatus || !revisionVoice || !String(revisionText).trim()} onClick=${() => void resynthesize()}>${revising ? "正在重合成…" : "本机重新合成"}</button>
                    ${revising && narrationJobId && html`<button type="button" class="btn ghost" onClick=${stopNarration}>停止生成</button>`}
                    <button type="button" class="btn ghost" disabled=${revising} onClick=${cancelRevision}>取消文字编辑</button>
                    <button type="button" class="btn ghost" disabled=${revising} onClick=${clearRevisionDraft}>清除本机草稿</button>
                </div>
                <p class="note" role="status" aria-label="旁白修订状态">${revisionNote}</p>
            </div>`}`
        : showEditor ? html`<p class="hint">${["handwritten", "imported"].includes(draftMode)
                ? "旁白稿可继续编辑，合成前请核对。"
                : draftMode === "ai" ? `AI 草稿待核对，约 ${estimate.toFixed(0)} 秒。` : `离线模板稿，请先改一遍再合成。约 ${estimate.toFixed(0)} 秒 / 成片 ${(totalUs / 1e6).toFixed(0)} 秒${estimate > totalUs / 1e6 ? "：太长了，请删减" : ""}`}</p>
                <textarea class="input" rows="6" value=${text} onInput=${(e) => {
                    const value = e.currentTarget.value;
                    if (importing) { stopImport(); setSourceNote("已停止导入，保留当前编辑。"); }
                    draftEpoch.current += 1;
                    setText(value);
                    persistFreeDraft(value, voiceId);
                }} aria-label="旁白稿"></textarea>
                <p class="hint" aria-label="旁白字符数">${charCount} 字</p>
                ${toolButtons(text, "草稿")}
                ${["drafted", "ai"].includes(draftMode) && editedAway && html`<p class="note warn" role="status">起草时参考资料，正文已编辑，请核对</p>`}
                ${referenceView}
                ${["drafted", "ai"].includes(draftMode) && citations.length > 0 && html`<details class="group" aria-label="旁白知识引用"><summary>起草时参考资料（${citations.length}）</summary>
                    <ul class="facts">${citations.map((row) => html`<li key=${row.entryId}>
                        <div>${row.text}</div>
                        <div class="hint">${row.citation || ""}</div>
                        <${CitationCheck} entryId=${row.entryId} excerpt=${row.text} />
                        <details><summary>条目 ID</summary><code style=${{overflowWrap: "anywhere"}}>${row.entryId}</code></details>
                    </li>`)}</ul>
                </details>`}
                <div class="actions-row">
                    <button type="button" class="btn ghost" disabled=${draftMode !== "drafted" || !editedAway} aria-label="恢复起草原文" onClick=${restoreOriginal}>恢复起草原文</button>
                    <button type="button" class="btn ghost" aria-label="清除本机草稿" onClick=${clearFreeDraft}>清除本机草稿</button>
                </div>
                ${showModels && html`<label class="form-row">配音模型<select class="select" aria-label="配音模型" value=${currentModel}
                    disabled=${!!working} onChange=${e => chooseModel(e.currentTarget.value)}>
                    ${!currentModel && html`<option value="" disabled>请选择配音模型</option>`}
                    ${models.map(model => {
                        const options = voices.filter(v => modelOf(v) === model);
                        const first = options[0];
                        return html`<option value=${model} disabled=${!options.some(usableVoice)}>
                            ${model}${first.paid ? ' · ￥' + first.yuanPer10kCharacters + '/万计费字符' : ''}
                        </option>`;
                    })}</select></label>`}
                <label class="form-row">声音<select class="select local-voice" value=${voiceId}
                    disabled=${!!working || !matchingVoices.length} onChange=${e => chooseVoice(e.currentTarget.value)}>
                    ${!voiceId && html`<option value="">请先选择模型</option>`}
                    ${matchingVoices.map((v) => html`<option value=${v.voiceId} disabled=${!usableVoice(v)}>${v.description}${!usableVoice(v) ? "（不可用）" : ""}</option>`)}</select></label>
                ${paid ? html`<p class="hint">云端付费，约 ￥${cost.toFixed(Number.isInteger(selected.yuanPer10kCharacters) ? 4 : 5)}（${billedCharacters(text.trim(), selected)} 计费字符上限）。本月已用约 ￥${billing.spent.toFixed(2)} / 上限 ￥${billing.cap.toFixed(0)}；同项目已完成的同模型、音色和文字可复用。</p>`
                    : voiceId?.startsWith("piper:") ? html`<p class="note">Piper 离线整篇合成，不收取接口费用。音色授权未知，仅限内部试听，不代表获得商用或分发授权。</p>`
                    : html`<p class="hint">${selected ? "本机 Windows 语音，免费离线，听感偏机械。" : "请手动选择配音模型，确认费用后才会合成。"}</p>`}
                ${voices.some(v => isQwen(v) && !v.available) && html`<p class="hint">千问配音需设置北京业务空间 DASHSCOPE_WORKSPACE_ID 和有语音权限的 DASHSCOPE_API_KEY 后重启工作台。</p>`}
                <div class="actions-row"><button type="button" class="btn" disabled=${importing || !!working || !!voicesStatus || !text.trim() || !selected} onClick=${synthesize}>${working === "voice" ? "正在合成…" : paid ? `确认付费合成（约 ￥${cost.toFixed(Number.isInteger(selected.yuanPer10kCharacters) ? 4 : 5)}）` : "合成旁白"}</button>
                    ${working === "voice" && narrationJobId && html`<button type="button" class="btn ghost" onClick=${stopNarration}>停止生成</button>`}</div>`
            : null}
        <${ShotNarration} key=${segmentScope} scope=${segmentScope} segment=${segment} editing=${editing} project=${project}
            voices=${voices} defaultVoiceId=${defaultLocalVoiceId} voicesStatus=${voicesStatus}
            blocked=${shotNarrationDisabled || commandPreview || !!working || ai.busy || !baseJobId || !segment.expectedParentReceiptSha256} />
        </div>
        <${KnowledgePanel} key=${`${project}:${String(game || "")}`} project=${project} game=${game || ""} />
        <div class="field audio-panel"><div class="k">配乐与原声</div>
            ${musicSuggestion && html`<${MusicSuggestions} key=${musicSuggestion.contentType} ...${musicSuggestion} tracks=${music.tracks}
                selectedId=${bgm?.trackId} disabled=${!!working || musicSuggestionsDisabled || music.refreshing || !!music.error} onSelect=${selectMusic} />`}
            <label class="form-row">配乐<select class="select" value=${bgm?.trackId || ""} onChange=${(e) => {
                selectMusic(music.tracks.find((track) => track.trackId === e.currentTarget.value));
            }}><option value="">不加配乐</option>${music.tracks.map((t) => html`<option value=${t.trackId}>${t.title}（${(t.durationUs / 1e6).toFixed(0)} 秒）</option>`)}</select></label>
            <div class="pair even">
                ${bgm ? gainSelect(bgm.gainDb, (g) => editing.ops.mix({bgm: {...bgm, gainDb: g}}), "配乐音量") : null}
                ${gainSelect(audio.mix.sourceGainDb, (g) => editing.ops.mix({sourceGainDb: g}), "原声音量")}
            </div>
            ${bgm && html`<label class="check"><input type="checkbox" checked=${audio.mix.ducking === "source-v1"} onChange=${(e) => editing.ops.mix({ducking: e.currentTarget.checked ? "source-v1" : "off"})} /> 游戏声音大时自动压低配乐</label>`}
            <label class="check"><input type="checkbox" checked=${declared} onChange=${(e) => setDeclared(e.currentTarget.checked)} /> 我有权在作品中使用这首音乐</label>
            <div class="actions-row">
                <button type="button" class="btn ghost import-local-music" disabled=${!!working} onClick=${() => musicFile.current?.click()}>
                    ${working === "music" ? "正在导入…" : "导入并使用本机音乐"}
                </button>
                ${bgm && html`<button type="button" class="btn ghost" disabled=${!!working} onClick=${() => selectMusic(null)}>移除配乐</button>`}
                <input ref=${musicFile} type="file" accept=".mp3,.wav,.flac,.ogg,.m4a,.aac,audio/*" hidden aria-label="选择本机音乐"
                    onChange=${(e) => { void upload(e.currentTarget.files?.[0]); e.currentTarget.value = ""; }} />
            </div>
            <p class="hint">配乐从成片开头播放。音乐较短时会循环。</p>
            <label class="form-row">一次性音效<select class="select" value=${effect?.trackId||""}
                onChange=${e=>selectEffect(music.tracks.find(t=>t.trackId===e.currentTarget.value))}>
                <option value="">不加音效</option>
                ${music.tracks.map(t=>html`<option value=${t.trackId}>${t.title}</option>`)}</select></label>
            <input type="file" ref=${effectFile} hidden accept="audio/*" aria-label="选择本机音效"
                onChange=${e=>{void upload(e.currentTarget.files?.[0],true);e.currentTarget.value="";}}/>
            <button type="button" class="btn ghost" disabled=${!!working} onClick=${()=>effectFile.current.click()}>导入本机音效</button>
            ${effect && html`<label class="form-row">音效起始帧<input type="number" min="0" step="1"
                max=${Math.round(totalUs*fps/1e6)-1} value=${effect.startFrame}
                onChange=${e=>editing.ops.mix({effect:{...effect,startFrame:Number(e.currentTarget.value)}})}/></label>
                ${gainSelect(effect.gainDb,gainDb=>editing.ops.mix({effect:{...effect,gainDb}}),"音效音量")}
                <p class="hint">音效播放一次，片尾截断。交接时参考混音保留音效，独立干轨不含音效。</p>`}
            <${MusicSketches} key=${projectLibraryScope} music=${music} readBase64=${readBase64}
                disabled=${!sketchActive || libraryDisabled} />
            ${project && html`<${ProjectMusicLibrary} key=${project} project=${project} music=${music}
                selectedKey=${bgm && musicReceiptKey(bgm)} disabled=${libraryDisabled} onSelect=${track => {
                    if (mounted.current && !libraryTarget.current.disabled && libraryTarget.current.scope === projectLibraryScope) selectMusic(track);
                }} />`}
            <${MusicAnnotations} music=${music} />
        </div>
        ${note && html`<p class="note" role="status">${note}</p>`}`;
}
