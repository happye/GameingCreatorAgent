// Only an explicit choice can turn verified chapter observations into editable layers.
import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api} from "./api.js";

const html = htm.bind(h);
const changed = "成片、镜头或证据已变化，请重新核对。";
const overlap = (a, b) => a.startFrame < b.endFrame && b.startFrame < a.endFrame;
const sourceFields = ["runId", "eventId", "mediaId", "sourceSha256", "startUs", "endUs"];

export function ChapterCards({query, renderId, timeline, totalFrames, fps, layers, disabled, onBusy, commit}) {
    // The parent remounts this control whenever the editor epoch, render, canvas
    // or parent changes. No permission is inherited from the previous selection.
    const [preview, setPreview] = useState(null), [picked, setPicked] = useState([]);
    const [notice, setNotice] = useState(""), [busy, setBusy] = useState(false);
    const controller = useRef(null);
    useLayoutEffect(() => () => {
        if (controller.current) { controller.current.abort(); onBusy(false); }
    }, []);
    const rows = preview?.cards || [];
    const blocked = card => layers.some(layer => overlap(card, layer));
    const chosen = rows.filter(card => picked.includes(card.ordinal) && !blocked(card));
    const over = layers.length + chosen.length > 16;

    const check = async signal => {
        const path = "/api/creation/jobs/" + encodeURIComponent(renderId) + "/chapter-cards";
        const result = await api(path, query, {signal});
        signal.throwIfAborted();
        if (result.renderJobId !== renderId || result.totalFrames !== totalFrames || result.fps !== fps
            || Object.keys(query).some(key => result[key] !== query[key])
            || !Array.isArray(result.cards) || result.cards.length > 6) throw Error(changed);
        let last = 0;
        for (const card of result.cards) {
            const index = card.ordinal - 1, shot = timeline[index];
            if (!Number.isInteger(card.ordinal) || card.ordinal <= last || !shot
                || sourceFields.some(field => shot[field] !== card[field])
                || card.startFrame !== shot.outStartFrame + shot.transitionFrames
                || card.endFrame !== Math.min(timeline[index + 1]?.outStartFrame ?? totalFrames, card.startFrame + 2 * fps)
                || 2 * (card.endFrame - card.startFrame) < fps || typeof card.title !== "string"
                || !card.title.trim() || [...card.title].length > 32
                || !Array.isArray(card.observationQuotes) || !card.observationQuotes.length
                || !card.observationQuotes.every(text => typeof text === "string" && text)
                || !Array.isArray(card.evidenceSha256) || !card.evidenceSha256.length
                || !card.evidenceSha256.every(hash => /^[a-f0-9]{64}$/.test(hash))) throw Error(changed);
            last = card.ordinal;
        }
        return result;
    };
    const run = async apply => {
        if (disabled || controller.current || (apply && (!chosen.length || over))) return;
        const current = new AbortController(), signal = current.signal;
        controller.current = current;
        setBusy(true); onBusy(true); setNotice(""); setPicked([]);
        try {
            const result = await check(signal);
            if (!apply) { setPreview(result); return; }
            const same = data => JSON.stringify(data) === JSON.stringify(preview);
            if (!same(result)) throw Error(changed);
            const assets = [];
            for (const card of chosen) {
                const body = {kind:"text", preset:"chapter", text:card.title};
                const asset = await api("/api/creation/overlay-assets", {}, {signal, body});
                signal.throwIfAborted();
                if (asset.kind !== body.kind || asset.preset !== body.preset || asset.text !== body.text) throw Error(changed);
                assets.push(asset);
            }
            // Asset registration takes time. Recheck before the one and only
            // history entry, not between partial edits to the draft.
            if (!same(await check(signal))) throw Error(changed);
            signal.throwIfAborted();
            commit(chosen, assets);
        } catch (err) {
            if (!signal.aborted) {
                setPreview(null);
                setNotice("未添加章卡。" + (err.message || "请核对原片、抽帧和成片。"));
            }
        } finally {
            if (!signal.aborted) { controller.current = null; setBusy(false); onBusy(false); }
        }
    };
    return html`<section class="chapter-cards">
        <button type="button" disabled=${busy || disabled} onClick=${() => run(false)}>查看成片章节</button>
        ${busy && html`<p role="status">正在核对成片、原录像和采样帧…</p>`}
        ${notice && html`<p role="alert">${notice}</p>`}
        ${preview && !busy && (rows.length ? html`<fieldset disabled=${disabled}>
            <legend>选择章卡（默认不选）</legend>
            <p class="hint">最多列出 6 个有原画面依据的主题。每张最多 2 秒，跳过转场。只加入当前草稿，可一起撤销；之后移镜不会跟随。</p>
            ${rows.map(card => html`<label class="check" key=${card.ordinal}>
                <input type="checkbox" style="width:auto" checked=${picked.includes(card.ordinal)}
                    disabled=${blocked(card)} aria-label=${"章卡：" + card.title}
                    onChange=${e => setPicked(e.currentTarget.checked ? [...picked,card.ordinal] : picked.filter(i => i !== card.ordinal))} />
                <span>${card.title} · 第 ${card.ordinal} 镜 · 第 ${card.startFrame + 1}–${card.endFrame} 帧
                    <br/>${card.observationQuotes.join("；")}${blocked(card) ? "（已有图层占用此时段）" : ""}</span>
            </label>`)}
            ${over && html`<p role="alert">加上所选章卡将超过 16 层，请减少选择。</p>`}
            <button type="button" disabled=${!chosen.length || over} onClick=${() => run(true)}>添加所选章卡</button>
            <button type="button" onClick=${() => { setPicked([]); setPreview(null); }}>取消选择</button>
        </fieldset>` : html`<p role="status">没有保留完整原证据的可用章节，请手填文字。</p>`)}
    </section>`;
}
