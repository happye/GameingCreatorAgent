// Output-clock overlays; sprites and receipts are registered by the local server.
import {h} from "../vendor/preact.module.js";
import {useEffect, useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {ChapterCards} from "./chapter_cards.js";
import {declaredGameNames} from "./script_assembly.js";
import {measuredRows} from "./script-first.js";
import {api, sameOrigin} from "./api.js";

const html = htm.bind(h);
const halfUp = (n, d) => Math.floor((2 * n + d) / (2 * d));
const integer = (n, min, max) => Number.isSafeInteger(n) && n >= min && n <= max;
const textProblem = (value) => typeof value !== "string" || !value.trim() || [...value].length > 120
    || /[{}\\<>\p{C}\u2028\u2029]/u.test(value) ? "文字须为 1–120 字单行纯文字，不含控制符、花括号、反斜线或尖括号。" : "";
const assetFor = (item, assets) => assets.find((a) => a.assetId === item.assetId && a.assetReceiptSha256 === item.assetReceiptSha256);
const spriteUrl = (asset) => sameOrigin(asset.imageUrl, `/api/creation/overlay-assets/${asset.assetId}/image`);

export function overlayGeometry(item, asset, width, height) {
    if (![width, height, asset?.width, asset?.height].every((v) => integer(v, 1, Number.MAX_SAFE_INTEGER))) return null;
    const x = halfUp(item.x * width, 10000), y = halfUp(item.y * height, 10000);
    const w = Math.max(1, halfUp(item.width * width, 10000));
    const h = Math.max(1, halfUp(w * asset.height, asset.width));
    return [x, y, w, h].every(Number.isFinite) && x >= 0 && y >= 0 && x + w <= width && y + h <= height
        ? {x, y, width: w, height: h} : null;
}

// Integer output-frame clock, the same quadratic distance as overlay_render.slide_strip.
export function overlayLeft(item, asset, geometry, frame, fps) {
    if (asset.preset !== "game-slide" && item.motion !== "slide") return geometry.x;
    const duration = item.endFrame - item.startFrame;
    const frames = Math.min(Math.floor((duration - 1) / 2), Math.max(2, Math.floor((3 * fps + 5) / 10)));
    if (duration < 5 || !Number.isSafeInteger(frames)) return -geometry.width;
    const remaining = Math.max(0, Math.min(frames, frames - (frame - item.startFrame)));
    return geometry.x - halfUp((geometry.x + geometry.width) * remaining ** 2, frames ** 2);
}

export function overlayOpacity(item, frame) {
    if (!Number.isInteger(frame) || frame < item.startFrame || frame >= item.endFrame) return 0;
    return Math.min(1, item.fadeInFrames ? (frame - item.startFrame) / item.fadeInFrames : 1,
        item.fadeOutFrames ? (item.endFrame - frame) / item.fadeOutFrames : 1);
}

export function overlayProblem(items = [], assets = [], totalFrames, width, height) {
    if (!Array.isArray(items) || items.length > 16) return "最多支持 16 个叠加图层。";
    const seen = new Set(), required = new Map();
    for (let i = 0; i < items.length; i++) {
        const item = items[i], prefix = `第 ${i + 1} 个叠加图层：`;
        if (!/^[0-9a-f]{32}$/.test(item.overlayId) || seen.has(item.overlayId)) return prefix + "图层标识重复或无效。";
        seen.add(item.overlayId);
        if (!integer(item.startFrame, 0, totalFrames) || !integer(item.endFrame, item.startFrame + 1, totalFrames)) return prefix + "开始须早于结束，且必须位于成片时长内。";
        const duration = item.endFrame - item.startFrame;
        if (!integer(item.fadeInFrames, 0, duration) || !integer(item.fadeOutFrames, 0, duration)
            || item.fadeInFrames + item.fadeOutFrames > duration) return prefix + "淡入、淡出之和不能超过图层时长。";
        if (!integer(item.x, 0, 10000) || !integer(item.y, 0, 10000) || !integer(item.width, 1, 10000)
            || item.x + item.width > 10000) return prefix + "位置或宽度超出画布。";
        const asset = assetFor(item, assets);
        if (!asset || asset.kind !== item.kind || !/^[0-9a-f]{32}$/.test(item.assetId)
            || !/^[0-9a-f]{64}$/.test(item.assetReceiptSha256)) return prefix + "素材或登记回执不匹配，请重新添加。";
        if (item.kind === "text" && (textProblem(item.text) || item.text !== asset.text)) return prefix + "文字与登记素材不一致，请重新登记文字。";
        if (!["text", "image"].includes(item.kind)) return prefix + "不支持的素材类型。";
        if (item.motion && duration < 5) return prefix + "动态文字至少需要五帧。";
        if (asset.preset === "game-slide" && duration < 5) return prefix + "左滑游戏名至少需要 5 帧，短镜头请使用普通游戏名条。";
        if (!overlayGeometry(item, asset, width, height)) return prefix + "精灵高度或宽度超出画布，请减小宽度或调整位置。";
        if (!spriteUrl(asset)) return prefix + "素材地址无效。";
        required.set(asset.assetId, asset);
    }
    if ([...required.values()].reduce((n, a) => n + a.width * a.height * 4, 0) > 128 * 1024 * 1024) return "叠加图层解码大小超过 128 MiB，请减少素材。";
    return "";
}

export function overlayFrame(outUs, fps) {
    const clock = Math.max(0, outUs) * fps / 1e6;
    // Recover exact integer-frame seek boundaries after microsecond conversion.
    return Math.floor(clock + Math.max(1, clock) * Number.EPSILON * 4);
}

// GIF input times are centiseconds. FFmpeg fps rounds each timestamp to the
// nearest output frame, including later loops; don't round the loop length.
function gifFrameAt(starts, duration, frame, fps) {
    const time = Math.floor(((2 * frame + 1) * 100 - 1) / (2 * fps)) % duration;
    let lo = 0, hi = starts.length;
    while (lo + 1 < hi) {
        const mid = (lo + hi) >>> 1;
        if (starts[mid] <= time) lo = mid;
        else hi = mid;
    }
    return lo;
}

async function gifTiming(decoder, signal) {
    await decoder.tracks.ready;
    const starts = [];
    let duration = 0;
    for (let index = 0; index < decoder.tracks.selectedTrack.frameCount; index++) {
        signal.throwIfAborted();
        const {image} = await decoder.decode({frameIndex: index});
        starts.push(duration);
        const delay = Math.round((image.duration ?? 0) / 10000);
        image.close();
        // Same as the render GIF demuxer: delays below 2 cs use 10 cs.
        duration += delay < 2 ? 10 : delay;
    }
    return {starts, duration, decoder};
}

function GifPreview({url, frame, fps, width, height, style, id}) {
    const canvas = useRef(null);
    const [gif, setGif] = useState(null);
    const [failed, setFailed] = useState(false);
    useEffect(() => {
        const controller = new AbortController(), {signal} = controller;
        let decoder;
        async function open() {
            const response = await fetch(url, {signal});
            if (!response.ok) throw Error("GIF unavailable");
            const data = await response.arrayBuffer();
            signal.throwIfAborted();
            decoder = new ImageDecoder({type: "image/gif", data});
            const timing = await gifTiming(decoder, signal);
            if (!signal.aborted) setGif(timing);
        }
        void open().catch(() => { if (!signal.aborted) setFailed(true); });
        return () => { controller.abort(); decoder?.close(); };
    }, [url]);
    const index = gif ? gifFrameAt(gif.starts, gif.duration, frame, fps) : null;
    useLayoutEffect(() => {
        if (index === null || failed) return;
        let current = true;
        const context = canvas.current.getContext("2d");
        void gif.decoder.decode({frameIndex: index}).then(({image}) => {
            if (current) {
                context.clearRect(0, 0, width, height);
                context.drawImage(image, 0, 0, width, height);
            }
            image.close();
        }).catch(() => { if (current) setFailed(true); });
        return () => { current = false; };
    }, [gif, index, width, height, failed]);
    return failed ? html`<span class="badge" style=${style}>动图预览不可用</span>`
        : html`<canvas ref=${canvas} data-overlay-id=${id} width=${width} height=${height} style=${style} />`;
}

export function OverlayPreview({items = [], assets = [], outUs, fps, width, height}) {
    const frame = overlayFrame(outUs, fps);
    return html`<div aria-hidden="true" style=${{position: "absolute", left: 0, top: 0, width: `${width}px`, height: `${height}px`, pointerEvents: "none"}}>
        ${items.map((item) => {
            const asset = assetFor(item, assets), geometry = overlayGeometry(item, asset, width, height);
            const url = asset && spriteUrl(asset), opacity = overlayOpacity(item, frame);
            if (!geometry || !url || (asset.animated && (frame < item.startFrame || frame >= item.endFrame))) return null;
            const t = Math.max(0, Math.min(1, (frame - item.startFrame + 1) / Math.min(item.endFrame - item.startFrame, Math.max(4, Math.floor(fps / 2)))));
            const count = Array.from(item.text || "").length;
            const transform = item.motion === "pop" ? "scale(" + (1 - .35 * (1 - t) ** 3) + ")" : undefined;
            const clipPath = item.motion === "type" ? "inset(0 " + (100 * (1 - Math.ceil(count * t) / count)) + "% 0 0)" : undefined;
            const style = {position: "absolute", left: `${overlayLeft(item, asset, geometry, frame, fps)}px`,
                top: `${geometry.y}px`, width: `${geometry.width}px`, height: `${geometry.height}px`,
                opacity, transform, clipPath, pointerEvents: "none"};
            return asset.animated && globalThis.ImageDecoder ? html`<${GifPreview} key=${item.overlayId + url} url=${url} frame=${frame - item.startFrame}
                fps=${fps} width=${geometry.width} height=${geometry.height} style=${style} id=${item.overlayId} />`
                : html`<img key=${item.overlayId} data-overlay-id=${item.overlayId} src=${url} alt="" draggable=${false} style=${style} />`;
        })}
    </div>`;
}

export function fileBody(file) {
    if (!file || !/\.(png|gif)$/i.test(file.name) || file.size > 8 * 1024 * 1024 || !file.size) throw new Error("请选择不超过 8 MiB 的 PNG 或 GIF。");
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onerror = () => reject(new Error("读取 PNG 失败。"));
        reader.onload = () => resolve({kind: "image", fileName: file.name, dataBase64: String(reader.result).split(",")[1]});
        reader.readAsDataURL(file);
    });
}

function retainAssets(items, assets) {
    const ids = new Set(items.map((item) => item.assetId));
    return [...new Map(assets.filter((a) => ids.has(a.assetId)).map((a) => [a.assetId, a])).values()];
}

function newOverlayId() {
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    return [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
}

const labelFor = preset => preset === "opening" ? "开场标题" : preset === "game" ? "游戏名条" : preset === "game-slide" ? "左滑游戏名条" : preset === "chapter" ? "章节名条" : "文字";

// These are fixed output intervals, not clip attachments. Avoid assigning a
// game name to a dissolve, where both recordings are visible at once.
export function gameInterval(timeline, selectedId, totalFrames) {
    const index = selectedId ? timeline.findIndex(item => item.clipId === selectedId) : -1;
    if (index < 0) return null;
    const shot = timeline[index];
    const startFrame = shot.outStartFrame + shot.transitionFrames;
    const endFrame = shot.outStartFrame + shot.outFrames - (timeline[index + 1]?.transitionFrames || 0);
    return integer(startFrame, 0, totalFrames) && integer(endFrame, startFrame + 1, totalFrames)
        ? {startFrame, endFrame} : null;
}

export function cardLayout(asset, width, height) {
    const opening = asset.preset === "opening";
    const maxHeight = Math.max(1, Math.floor(height * (opening ? 0.22 : 0.1)));
    const w = Math.max(1, Math.floor(Math.min(opening ? 7600 : 3500,
        10000 * maxHeight * asset.width / (asset.height * width))));
    const pixels = Math.max(1, halfUp(w * width, 10000));
    const rows = Math.max(1, halfUp(pixels * asset.height, asset.width));
    return {width:w, x:opening ? Math.floor((10000 - w) / 2) : 400,
        y:opening ? Math.floor(4200 - 5000 * rows / height) : 600};
}

function updateText(item, asset, previous, width, height) {
    const updated = {...item, text:asset.text, assetId:asset.assetId, assetReceiptSha256:asset.assetReceiptSha256};
    if (!previous?.preset || previous.preset !== asset.preset) return updated;
    // Refit defaults for a changed glyph aspect ratio. Never silently replace
    // a creator's custom layout, timing, layer identity or fade settings.
    const defaults = cardLayout(previous, width, height);
    return ["x", "y", "width"].every(key => item[key] === defaults[key])
        ? {...updated, ...cardLayout(asset, width, height)} : updated;
}

export function annotationBody(annotation, label) {
    const canvas = document.createElement("canvas");
    canvas.width = 640; canvas.height = 240;
    const ctx = canvas.getContext("2d");
    ctx.lineCap = ctx.lineJoin = "round";
    ctx.beginPath();
    if (annotation === "box") ctx.roundRect(14, 14, 612, 212, 22);
    if (annotation === "arrow") {
        ctx.moveTo(22, 22); ctx.lineTo(614, 214); ctx.lineTo(516, 110);
        ctx.moveTo(614, 214); ctx.lineTo(470, 220);
    }
    if (annotation === "callout") {
        if (textProblem(label) || [...label].length > 16) throw Error("指示线说明需要 1–16 字单行文字。");
        ctx.moveTo(380, 58); ctx.lineTo(498, 58); ctx.lineTo(606, 208);
        ctx.moveTo(620, 208); ctx.arc(606, 208, 14, 0, Math.PI * 2);
    }
    ctx.strokeStyle = "#102437"; ctx.lineWidth = 22; ctx.stroke();
    ctx.strokeStyle = "#ffdd59"; ctx.lineWidth = 12; ctx.stroke();
    if (annotation === "callout") {
        ctx.beginPath(); ctx.roundRect(4, 4, 460, 108, 28);
        ctx.fillStyle = "#102437"; ctx.fill();
        ctx.lineWidth = 6; ctx.stroke();
        ctx.fillStyle = "white"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.font = "bold 54px Microsoft YaHei"; ctx.fillText(label, 234, 58, 420);
    }
    return {kind:"image", fileName:annotation + ".png", dataBase64:canvas.toDataURL().split(",")[1]};
}

export function newItem(asset, totalFrames, width, height, fps, interval) {
    const item = {overlayId: newOverlayId(),
        kind: asset.kind, startFrame: 0, endFrame: totalFrames, x: 0, y: 0, width: 3000,
        fadeInFrames: 0, fadeOutFrames: 0, assetId: asset.assetId, assetReceiptSha256: asset.assetReceiptSha256};
    if (asset.kind === "text") item.text = asset.text;
    if (asset.preset) {
        const span = asset.preset === "opening" ? {startFrame:0, endFrame:Math.min(totalFrames, 2 * fps)} : interval;
        if (!span) throw Error("没有可独立显示游戏名的镜头区间。");
        const fade = Math.min(Math.round(fps / 5), Math.floor((span.endFrame - span.startFrame - 1) / 2));
        return {...item, ...cardLayout(asset, width, height), ...span, fadeInFrames:asset.preset === "game-slide" ? 0 : fade, fadeOutFrames:fade};
    }
    // Tall sprites start small enough to fit; later manual overflow is reported, never silently clipped.
    while (item.width > 1 && !overlayGeometry(item, asset, width, height)) item.width -= 1;
    return item;
}

function NumberField({label, value, factor, onChange}) {
    return html`<label>${label}<input type="number" aria-label=${label} step=${factor === 100 ? "0.01" : "any"}
        value=${Number.isFinite(value) ? Number((value / factor).toFixed(6)) : ""}
        onInput=${(event) => onChange(event.currentTarget.value === "" ? NaN : Math.round(Number(event.currentTarget.value) * factor))} /></label>`;
}

function OverlayRow({item, preset, index, count, fps, update, move, remove, register}) {
    const [text, setText] = useState(item.text || item.label || "");
    useEffect(() => setText(item.text || item.label || ""), [item.text, item.label]);
    const timeFields = [["开始秒", "startFrame"], ["结束秒", "endFrame"], ["淡入秒", "fadeInFrames"], ["淡出秒", "fadeOutFrames"]];
    const geometryFields = [["横向位置%", "x"], ["纵向位置%", "y"], ["宽度%", "width"]];
    return html`<div class="overlay-row" data-overlay-id=${item.overlayId}>
        <strong>图层 ${index + 1} · ${item.kind === "text" ? labelFor(preset) : ({arrow:"箭头",box:"描框",callout:"指示线"})[item.annotation] || "PNG"}</strong>
        ${item.kind === "text" ? html`<label>文字<input aria-label="图层文字" value=${text} onInput=${(e) => setText(e.currentTarget.value)} /></label>
            <button type="button" disabled=${text === item.text} onClick=${() => register({kind: "text", text, ...(preset ? {preset} : {})}, item.overlayId)}>更新文字</button>` : null}
        ${item.kind === "text" && preset !== "game-slide" && html`<label>入场动画<select value=${item.motion || ""} onChange=${e => update({motion:e.currentTarget.value || undefined})}>
            <option value="">无</option><option value="slide">滑入</option><option value="pop">弹出</option><option value="type">逐字显现</option></select></label>`}
        ${item.annotation === "callout" && html`<label>指示线说明<input value=${text} onInput=${e => setText(e.currentTarget.value)} /></label>
            <button type="button" disabled=${text === item.label} onClick=${() => register(() => annotationBody("callout",text),item.overlayId,{annotation:"callout", label:text})}>更新说明</button>`}
        ${timeFields.map(([label, field]) => html`<${NumberField} key=${field} label=${label} value=${item[field]} factor=${fps} onChange=${(v) => update({[field]: v})} />`)}
        ${geometryFields.map(([label, field]) => html`<${NumberField} key=${field} label=${label} value=${item[field]} factor=${100} onChange=${(v) => update({[field]: v})} />`)}
        <button type="button" disabled=${index === count - 1} onClick=${() => move(1)}>上移一层</button>
        <button type="button" disabled=${index === 0} onClick=${() => move(-1)}>下移一层</button>
        <button type="button" onClick=${remove}>删除图层</button>
    </div>`;
}

const templatePath = "/api/enterprise/brand-visual-template";

function useVisualTemplate(projectId) {
    const controller = useRef(null), pending = useRef(false);
    const [snapshot, setSnapshot] = useState(null);
    const [needsRefresh, setNeedsRefresh] = useState(true);
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState("");
    const [error, setError] = useState("");
    const request = async (template) => {
        const signal = controller.current?.signal;
        if (!signal || signal.aborted || pending.current || (template !== undefined && needsRefresh)) return;
        const loading = template === undefined;
        pending.current = true;
        setBusy(true); setMessage(""); setError("");
        if (loading) setNeedsRefresh(true);
        try {
            const state = loading ? await api(templatePath, {projectId}, {signal})
                : await api(templatePath, {}, {signal, body: {...template, projectId, expectedTemplateSha256: snapshot.revisionSha256}});
            if (signal.aborted) return;
            if (state.revisionSha256 === undefined) { setNeedsRefresh(true); throw Error("未读取到品牌视觉模板的修订回执。"); }
            setSnapshot(state); setNeedsRefresh(false);
            if (!loading) setMessage(state.template ? "品牌视觉模板已保存。" : "品牌视觉模板已清除。");
        } catch (reason) {
            if (!signal.aborted) {
                if (reason.status === 409 || reason.code === "enterprise.template_conflict" || reason.code === "enterprise.visual_template_conflict") setNeedsRefresh(true);
                setError(reason.message);
            }
        } finally {
            if (!signal.aborted) { pending.current = false; setBusy(false); }
        }
    };
    useLayoutEffect(() => {
        controller.current = new AbortController();
        void request();
        return () => controller.current.abort();
    }, []);
    return {snapshot, needsRefresh, busy, message, error, request};
}

const overlayContent = item => JSON.stringify(Object.keys(item).filter(key => key !== "overlayId").sort().map(key => [key, item[key]]));

function scaleFrames(frames, originalLength, targetLength) {
    const denominator = BigInt(originalLength);
    const numerator = BigInt(frames) * BigInt(targetLength);
    return Number((2n * numerator + denominator) / (2n * denominator));
}

function mergeVisualTemplate(template, items, assets, totalFrames) {
    const positions = new Map(), insertions = new Map();
    items.forEach((item, index) => {
        const content = overlayContent(item);
        if (!positions.has(content)) positions.set(content, []);
        positions.get(content).push(index);
    });
    // Match from the top so any missing lower layer is inserted beneath its match.
    let anchor = items.length;
    for (const item of [...template.overlays.items].reverse()) {
        const startFrame = scaleFrames(item.startFrame, template.timelineFrames, totalFrames);
        const endFrame = scaleFrames(item.endFrame, template.timelineFrames, totalFrames);
        const duration = endFrame - startFrame, originalDuration = item.endFrame - item.startFrame;
        const fadeInFrames = scaleFrames(item.fadeInFrames, originalDuration, duration);
        const totalFades = scaleFrames(item.fadeInFrames + item.fadeOutFrames, originalDuration, duration);
        const layer = {...item, startFrame, endFrame, fadeInFrames, fadeOutFrames: totalFades - fadeInFrames};
        const content = overlayContent(layer);
        const existing = positions.get(content) || [];
        const match = existing.findLastIndex(index => index < anchor);
        if (match >= 0) { [anchor] = existing.splice(match, 1); continue; }
        if (existing.length) return {error: "草稿里的模板图层顺序与模板冲突，请先调整顺序后再套用。"};
        if (!insertions.has(anchor)) insertions.set(anchor, []);
        insertions.get(anchor).unshift({...layer, overlayId: newOverlayId()});
    }
    const next = items.flatMap((item, index) => [...(insertions.get(index) || []), item]);
    next.push(...(insertions.get(items.length) || []));
    return {items: next, assets: retainAssets(next, [...assets, ...template.assets])};
}

function BrandVisualEditor({editing, items, assets, totalFrames, width, height, disabled}) {
    const [actor, setActor] = useState("");
    const [selected, setSelected] = useState([]);
    const [notice, setNotice] = useState("");
    const issuedFrom = useRef(null);
    const store = useVisualTemplate(editing.project);
    const template = store.snapshot?.template;
    const blocked = disabled || store.busy || store.needsRefresh;
    const selectedItems = items.filter(item => selected.includes(item.overlayId));
    const assetIssue = template?.assetIssue;
    const save = (clear = false) => {
        if (blocked || !actor.trim() || (clear ? !template : !selectedItems.length)) return;
        setNotice("");
        if (clear) { void store.request({actor: actor.trim(), template: null}); return; }
        const problem = overlayProblem(selectedItems, assets, totalFrames, width, height);
        if (problem) { setNotice(problem); return; }
        void store.request({actor: actor.trim(), template: {
            timelineFrames: totalFrames, overlays: {schemaVersion: "creation-overlays-v1", items: selectedItems},
        }});
    };
    const apply = () => {
        if (blocked || !template || assetIssue || issuedFrom.current === editing.editEpoch) return;
        const next = mergeVisualTemplate(template, items, assets, totalFrames);
        const problem = next.error || overlayProblem(next.items, next.assets, totalFrames, width, height);
        if (problem) { setNotice(problem); return; }
        const count = next.items.length - items.length;
        if (!count) { setNotice("当前草稿已包含模板图层。"); return; }
        issuedFrom.current = editing.editEpoch;
        editing.ops.overlays(next.items, next.assets, editing.overlayEpoch);
        setNotice(`已添加 ${count} 个品牌图层，可随当前剪辑一起保存。`);
    };
    return html`<div>
        ${store.snapshot && html`<p class="hint">${template ? `已保存 ${template.overlays.items.length} 个图层。套用时按成片时长缩放。` : "本项目尚无品牌视觉模板。"}</p>`}
        ${assetIssue && html`<p class="note" role="alert">${assetIssue}</p>`}
        <fieldset disabled=${disabled || store.busy}>
            <legend>选择当前草稿中的图层</legend>
            ${!items.length && html`<p class="hint">添加文字或 PNG 后可保存为模板。</p>`}
            ${items.map((item, index) => html`<label class="check" key=${item.overlayId} style=${{display: "flex", alignItems: "center"}}>
                <input type="checkbox" style="width:auto" checked=${selected.includes(item.overlayId)}
                    onChange=${event => {
                        const checked = event.currentTarget.checked;
                        setSelected(current => checked ? [...current, item.overlayId] : current.filter(id => id !== item.overlayId));
                    }} />
                图层 ${index + 1} · ${item.kind === "text" ? `文字 · ${item.text}` : "PNG"}
            </label>`)}
            <label>负责人姓名<input value=${actor} maxLength="50" onInput=${event => setActor(event.currentTarget.value)} /></label>
            <div class="actions-row">
                <button type="button" disabled=${blocked || !actor.trim() || !selectedItems.length} onClick=${() => save()}>保存所选图层为模板</button>
                <button type="button" disabled=${blocked || !template || !actor.trim()} onClick=${() => save(true)}>清除品牌视觉模板</button>
                <button type="button" disabled=${blocked || !template || !!assetIssue} onClick=${apply}>套用品牌视觉模板</button>
            </div>
        </fieldset>
        <button type="button" disabled=${store.busy} onClick=${() => { setNotice(""); void store.request(); }}>刷新品牌视觉模板</button>
        ${(notice || store.message) && html`<p role="status">${notice || store.message}</p>`}
        ${store.error && html`<p role="alert">${store.error}</p>`}
    </div>`;
}

function alignedScript(plan, editing, timeline, totalFrames) {
    const origin = plan?.scriptOrigin, recording = editing.editor?.narrationAsset;
    const selected = editing.audio?.narration;
    if (origin?.verification !== "registered-intervals-and-narration-clock-v1"
        || editing.base?.kind !== "revision" || editing.status !== "ready" || editing.dirty
        || !recording || selected?.startFrame !== 0 || origin.outputFrames !== totalFrames
        || [recording, selected].some(item => item.assetJobId !== origin.narrationAssetJobId
            || item.receiptSha256 !== origin.narrationReceiptSha256)
        || plan.segments?.length !== timeline.length) return null;
    if (!timeline.every((clip, index) => {
        const before = plan.segments[index];
        return clip.rate === 1 && !clip.transitionFrames && clip.outFrames === before.outputFrames
            && clip.outStartFrame === before.outputStartFrame && ["runId", "sourceSha256", "startUs", "endUs"]
                .every(key => clip[key] === before[key]);
    })) return null;
    return recording;
}

async function draftGameNameplates(project, recording, plan, timeline, runs, fps, totalFrames) {
    const timing = await api(`/api/creation/jobs/${recording.assetJobId}/narration-timing`,
        {project, receipt:recording.receiptSha256});
    const rows = measuredRows(timing, recording, project);
    if (rows.length !== timeline.length - (plan.scriptOrigin.tailFrames ? 1 : 0)
        || rows.some((row, i) => row.startFrame !== timeline[i].outStartFrame || row.frames !== timeline[i].outFrames)) {
        throw Error("逐句旁白时钟已变化，未生成名条。");
    }
    return declaredGameNames(rows, timeline, runs, plan.scriptOrigin.methods).flatMap(item => {
        const span = gameInterval(timeline, item.clipId, totalFrames);
        return !span || textProblem(item.title) || [...item.title].length > 32 ? []
            : [{...item, startFrame:span.startFrame, endFrame:Math.min(span.endFrame, span.startFrame + 2 * fps)}];
    });
}

export function OverlayPanel({editing, referenceRender, scriptPlan, runs = [], onCards, timeline = [], fps, totalFrames, onBusy, disabled, canvasWidth, canvasHeight}) {
    const [text, setText] = useState(""), [busy, setBusy] = useState(false), [error, setError] = useState("");
    const [showTemplate, setShowTemplate] = useState(false);
    const [checking, setChecking] = useState(false);
    const [chapterIds, setChapterIds] = useState([]);
    const [names, setNames] = useState(null);
    const latest = useRef(editing), pending = useRef(false), alive = useRef(true);
    latest.current = editing;
    useEffect(() => () => { alive.current = false; onBusy?.(false); }, []);
    const items = editing.overlays || [], assets = editing.overlayAssets || [];
    const interval = gameInterval(timeline, editing.selectedId, totalFrames);
    const cardScope = useRef("");
    cardScope.current = JSON.stringify([editing.editEpoch, editing.selectedId, interval, canvasWidth, canvasHeight, fps, totalFrames]);
    const apply = (next) => editing.ops.overlays(next, retainAssets(next, assets));
    async function register(body, overlayId, mark) {
        if (pending.current || disabled || (!overlayId && items.length >= 16)) return;
        const snapshot = latest.current, epoch = snapshot.overlayEpoch, before = cardScope.current;
        const identity = (e) => JSON.stringify([e.project, e.base?.jobId, e.base?.planId, e.overlayEpoch]);
        pending.current = true; setBusy(true); onBusy?.(true); setError("");
        try {
            const value = typeof body === "function" ? await body() : body;
            if (value.kind === "text" && textProblem(value.text)) throw new Error(textProblem(value.text));
            if (value.preset && [...value.text].length > 32) throw Error("字卡只支持 1–32 字单行文字。");
            const asset = await api("/api/creation/overlay-assets", {}, {body: value});
            if (!alive.current || identity(latest.current) !== identity(snapshot) || latest.current.status !== "ready") return;
            if (asset.preset !== value.preset || (value.preset && (asset.kind !== "text" || asset.text !== value.text))) {
                throw Error("字卡登记回执不符，请重新添加。");
            }
            if ((value.preset || mark) && cardScope.current !== before) throw Error("所选镜头、剪辑或画布已变化，未套用字卡。请重新确认。");
            const current = latest.current;
            const next = overlayId ? current.overlays.map((item) => item.overlayId === overlayId
                ? mark ? {...item, ...mark, assetId:asset.assetId, assetReceiptSha256:asset.assetReceiptSha256}
                    : updateText(item, asset, assetFor(item, current.overlayAssets), canvasWidth, canvasHeight) : item)
                : [...current.overlays, {...newItem(asset, totalFrames, canvasWidth, canvasHeight, fps, interval), ...(mark && {...interval, ...mark})}];
            current.ops.overlays(next, retainAssets(next, [...current.overlayAssets, asset]), epoch);
            if (!overlayId) setText("");
        } catch (err) { if (alive.current && identity(latest.current) === identity(snapshot)) setError(err.message || "登记叠加素材失败。"); }
        finally { pending.current = false; if (alive.current) { setBusy(false); onBusy?.(false); } }
    }
    const problem = overlayProblem(items, assets, totalFrames, canvasWidth, canvasHeight);
    const recording = alignedScript(scriptPlan, editing, timeline, totalFrames);
    const nameKey = recording && JSON.stringify([editing.editEpoch, editing.overlayEpoch, canvasWidth, canvasHeight,
        runs.map(({id, sourceName, sourceSha256, removed}) => [id, sourceName, sourceSha256, removed])]);
    const nameScope = useRef(nameKey);
    nameScope.current = nameKey;
    const suggestions = nameKey && names?.key === nameKey ? names.rows : null;
    const occupied = suggestions?.some(row => items.some(item => row.startFrame < item.endFrame && row.endFrame > item.startFrame));
    const addNameplates = async (attach) => {
        if (!recording || pending.current || disabled || problem
            || (attach && (!suggestions?.length || occupied || items.length + suggestions.length > 16))) return;
        const stillCurrent = () => alive.current && nameScope.current === nameKey;
        pending.current = true; setBusy(true); onBusy?.(true); setError("");
        try {
            if (!attach) {
                const rows = await draftGameNameplates(editing.project, recording, scriptPlan, timeline, runs, fps, totalFrames);
                if (stillCurrent()) setNames({key:nameKey, rows});
                return;
            }
            const sprites = [];
            for (const {title} of suggestions) {
                const asset = await api("/api/creation/overlay-assets", {}, {body:{kind:"text", preset:"game", text:title}});
                if (!stillCurrent()) return;
                if (asset.kind !== "text" || asset.preset !== "game" || asset.text !== title) throw Error("名条登记回执不符。");
                sprites.push(asset);
            }
            const added = suggestions.map((card, i) => newItem(sprites[i], totalFrames, canvasWidth, canvasHeight, fps, {startFrame:card.startFrame, endFrame:card.endFrame}));
            const next = [...items, ...added], nextAssets = retainAssets(next, [...assets, ...sprites]);
            const reason = overlayProblem(next, nextAssets, totalFrames, canvasWidth, canvasHeight);
            if (reason) throw Error(reason);
            editing.ops.overlays(next, nextAssets, editing.overlayEpoch, editing.editEpoch);
            setNames(null);
            onCards(added[0].startFrame + added[0].fadeInFrames);
        } catch (err) { if (stillCurrent()) setError(err.message || "未添加游戏名条。"); }
        finally { pending.current = false; if (alive.current) { setBusy(false); onBusy?.(false); } }
    };
    const eligible = ["showcase","guide-evidence","commentary-evidence"].includes(editing.base?.planId);
    const query = eligible && referenceRender && !disabled && !editing.dirty && !problem && {
        projectId:editing.project, parentJobId:editing.base.jobId, planId:editing.base.planId,
        expectedParentReceiptSha256:editing.editor.expectedParentReceiptSha256,
        expectedRenderReceiptSha256:referenceRender.expectedReceiptSha256,
    };
    const commitCards = (cards, sprites) => {
        const added = cards.map((card, i) => newItem(sprites[i], totalFrames, canvasWidth, canvasHeight, fps, {startFrame:card.startFrame, endFrame:card.endFrame}));
        const next = [...items, ...added], nextAssets = retainAssets(next, [...assets, ...sprites]);
        const reason = overlayProblem(next, nextAssets, totalFrames, canvasWidth, canvasHeight);
        if (reason) throw Error(reason);
        editing.ops.overlays(next, nextAssets, editing.overlayEpoch, editing.editEpoch);
        setChapterIds(added.map(item => item.overlayId));
        onCards(added[0].startFrame + added[0].fadeInFrames);
    };
    return html`<section class="overlay-panel"><h3>定时文字 / PNG 叠加</h3>
        <p>按成片时间设置，结束帧不显示；列表从底层到顶层。最多 16 层。</p>
        ${query ? html`<${ChapterCards} key=${JSON.stringify([query,referenceRender.jobId,editing.editEpoch,editing.overlayEpoch,canvasWidth,canvasHeight])}
            query=${query} renderId=${referenceRender.jobId} timeline=${timeline} totalFrames=${totalFrames} fps=${fps}
            layers=${items} disabled=${busy} commit=${commitCards}
            onBusy=${value => { pending.current = value; setChecking(value); onBusy?.(value); if (value) setError(""); }} />`
            : eligible && (chapterIds.length && chapterIds.every(id => items.some(item => item.overlayId === id))
                ? html`<p role="status">已将 ${chapterIds.length} 张章卡加入草稿，可一起撤销。尚未保存。</p>`
                : html`<p class="hint">打开成片且没有未保存的修改时，可查看有原画面依据的章卡。</p>`)}
        <fieldset disabled=${disabled || busy || checking || editing.status !== "ready"}>
            ${recording && html`<div aria-label="定稿游戏名条">
                <button type="button" disabled=${!!problem} onClick=${() => addNameplates(false)}>预览定稿游戏名条</button>
                ${suggestions && html`<p class="hint">只用定稿里明确写出的游戏名和文件名直命中，不采用排除法推测。普通名条，不是画面证据章卡。</p>
                    ${suggestions.length ? html`<ol>${suggestions.map(row => html`<li key=${row.clipId}>${row.title} · 第 ${row.index + 1} 镜 · 第 ${row.startFrame + 1}–${row.endFrame} 帧</li>`)}</ol>
                        ${occupied && html`<p class="hint">已有图层占用名条时段，请先检查图层。</p>`}
                        <button type="button" disabled=${occupied || items.length + suggestions.length > 16}
                            onClick=${() => addNameplates(true)}>添加整组游戏名条</button>`
                        : html`<p role="status">没有文件名直命中的定稿游戏名。</p>`}`}
            </div>`}
            <label>文字<input aria-label="叠加文字" value=${text} onInput=${(e) => setText(e.currentTarget.value)} /></label>
            <button type="button" disabled=${items.length >= 16 || !totalFrames} onClick=${() => register({kind: "text", text})}>添加文字</button>
            <div class="actions-row">
                <button type="button" disabled=${items.length >= 16 || !totalFrames} onClick=${() => register({kind:"text", text, preset:"opening"})}>添加开场标题</button>
                <button type="button" disabled=${items.length >= 16 || !interval} onClick=${() => register({kind:"text", text, preset:"game"})}>添加本镜游戏名</button>
                <button type="button" disabled=${items.length >= 16 || !interval || interval.endFrame - interval.startFrame < 5} onClick=${() => register({kind:"text", text, preset:"game-slide"})}>添加左滑游戏名</button>
            </div>
            <p class="hint">字卡限 32 字。开场标题显示前 2 秒，成片不足 2 秒时按全长显示。
                ${interval ? `游戏名将显示在选中镜头的第 ${interval.startFrame + 1}–${interval.endFrame} 帧，不含交叉转场。`
                    : editing.selectedId ? "该镜头没有独立显示区间，无法添加游戏名。" : "请先在时间轴选一个镜头，再加游戏名。"}
                左滑游戏名从画面左侧滑入，约 0.3 秒，短镜头最多占前半段；不足 5 帧请使用普通游戏名条。
                字卡时间固定，不随镜头移动。换字会自动调整默认布局；手调过的位置与宽度不变。</p>
            <div class="actions-row">${[["arrow","箭头"],["box","描框"],["callout","指示线"]].map(([annotation,name]) =>
                html`<button type="button" disabled=${items.length >= 16 || !totalFrames} onClick=${() => register(() => annotationBody(annotation,text), null, {annotation, ...(annotation === "callout" ? {label:text} : {})})}>添加${name}</button>`)}</div>
            <p class="hint">指示线用上方文字作为说明，最多 16 字。标注默认跟随所选镜头的独立区间，未选镜头时覆盖全片。</p>
            <label>上传 PNG 或 GIF（≤8 MiB，动图从入点循环；${globalThis.ImageDecoder ? "预览跟随成片时间" : "此浏览器不支持暂停和拖动时的动图逐帧预览"}）<input type="file" accept="image/png,.png,image/gif,.gif" aria-label="上传PNG或GIF叠加" disabled=${items.length >= 16 || !totalFrames}
                onChange=${(event) => { const file = event.currentTarget.files?.[0]; event.currentTarget.value = ""; if (file) register(() => fileBody(file)); }} /></label>
            ${items.map((item, index) => html`<${OverlayRow} key=${item.overlayId} item=${item} preset=${assetFor(item, assets)?.preset} index=${index} count=${items.length} fps=${fps} register=${register}
                update=${(patch) => apply(items.map((row) => row.overlayId === item.overlayId ? {...row, ...patch} : row))}
                remove=${() => apply(items.filter((row) => row.overlayId !== item.overlayId))}
                move=${(offset) => { const next = [...items]; [next[index], next[index + offset]] = [next[index + offset], next[index]]; apply(next); }} />`)}
        </fieldset>
        <details class="group" onToggle=${event => setShowTemplate(event.currentTarget.open)}>
            <summary>品牌视觉模板</summary>
            ${showTemplate && html`<${BrandVisualEditor}
                key=${JSON.stringify([editing.project, editing.base?.jobId, editing.base?.planId, editing.overlayEpoch])}
                editing=${editing} items=${items} assets=${assets} totalFrames=${totalFrames} width=${canvasWidth} height=${canvasHeight}
                disabled=${disabled || busy || checking || !totalFrames || editing.status !== "ready"} />`}
        </details>
        ${busy ? html`<p role="status">正在登记叠加素材…</p>` : null}
        ${error || problem ? html`<p role="alert">${error || problem}</p>` : null}
    </section>`;
}
