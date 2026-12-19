// Browser-local supported editing snapshot; assets are resolved only on explicit restore.
import {useEffect, useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import {editTimeline, joins} from "./preview.js";
export const SCHEMA = "studio-clip-draft-v1";
export const FULL_SCHEMA = "studio-clip-draft-v2";
export const V3_SCHEMA = "studio-clip-draft-v3";
export const V4_SCHEMA = "studio-clip-draft-v4";
export function draftKey(project, work, job, plan, receipt) {
    if (!project || !job || !plan) return null;
    if (!work && (!/^[0-9a-f]{32}$/.test(job) || !/^[0-9a-f]{64}$/.test(receipt))) return null;
    const identity = work ? [project, work, job, plan] : [project, null, job, plan, receipt];
    return `${SCHEMA}:${encodeURIComponent(JSON.stringify(identity))}`;
}
export async function payloadHash(payload) {
    const bytes = new TextEncoder().encode(JSON.stringify(payload));
    return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)), b => b.toString(16).padStart(2, "0")).join("");
}
export const clipRows = clips => clips.map(c => ({clipId: c.clipId, startUs: c.startUs, endUs: c.endUs, ...(c.camera !== undefined ? {camera:c.camera} : {}),
    speed: {numerator: c.speed.numerator, denominator: c.speed.denominator},
    transitionIn: {type: c.transitionIn.type, frames: c.transitionIn.frames}}));
export function rebuild(payload, editor, speeds, frames, problem) {
    if (![SCHEMA, FULL_SCHEMA, V3_SCHEMA, V4_SCHEMA].includes(payload.schemaVersion) || payload.expectedParentReceiptSha256 !== editor.expectedParentReceiptSha256 || typeof payload.partial !== "boolean") throw Error("镜头快照与父版本不一致");
    if (payload.schemaVersion === FULL_SCHEMA && !same(Object.keys(payload).sort(),
        ["schemaVersion", "expectedParentReceiptSha256", "rows", "partial", "subtitleOverrides", "audioMix", "narration"].sort())) throw Error("编辑快照字段无效");
    if ([V3_SCHEMA, V4_SCHEMA].includes(payload.schemaVersion)) {
        if (!same(Object.keys(payload).sort(), ["schemaVersion", "expectedParentReceiptSha256", "rows", "partial",
            "subtitleOverrides", "audioMix", "narration", "candidateManifestSha256", "replacements", "overlays",
            ...(payload.schemaVersion === V4_SCHEMA ? ["insertions"] : [])].sort())
            || !(payload.candidateManifestSha256 === null || /^[0-9a-f]{64}$/.test(payload.candidateManifestSha256))
            || !Array.isArray(payload.replacements) || !payload.overlays || payload.overlays.schemaVersion !== "creation-overlays-v1"
            || !Array.isArray(payload.overlays.items)) throw Error("编辑快照字段无效");
    }
    if (!Array.isArray(payload.rows) || !payload.rows.length) throw Error("镜头快照为空");
    const byId = new Map(editor.clips.map(c => [c.clipId, c])), seen = new Set();
    const inserted = insertionPlaceholders(payload, byId);
    const clips = payload.rows.map(row => {
        const parent = byId.get(row?.clipId) || inserted.get(row?.clipId), s = row?.speed, t = row?.transitionIn;
        if (!parent || seen.has(row.clipId)) throw Error("镜头快照含未知或重复镜头");
        seen.add(row.clipId);
        if (![row.startUs, row.endUs, s?.numerator, s?.denominator, t?.frames].every(Number.isSafeInteger)
            || (![V3_SCHEMA, V4_SCHEMA].includes(payload.schemaVersion) && (row.startUs < parent.startUs || row.endUs > parent.endUs)) || row.startUs < 0 || row.startUs >= row.endUs
            || !speeds.some(([n, d]) => s.numerator === n && s.denominator === d)
            || !(t.type === "cut" && t.frames === 0 || Object.hasOwn(joins,t.type) && t.frames > 0)) throw Error("镜头快照字段或范围无效");
        const clip = {...parent, camera:row.camera, clipId: row.clipId, startUs: row.startUs, endUs: row.endUs,
            speed: {numerator: s.numerator, denominator: s.denominator}, transitionIn: {type: t.type, frames: t.frames}};
        if (frames(clip, editor.fps) < 1) throw Error("镜头快照含零帧镜头");
        return clip;
    });
    const reason = problem([V3_SCHEMA, V4_SCHEMA].includes(payload.schemaVersion) ? clips.map(({rangeProvenance, ...clip}) => clip) : clips, editor.fps);
    if (reason) throw Error(reason);
    return clips;
}
// These rows have no playback assets; only the server may resolve their source.
function insertionPlaceholders(payload, parents) {
    const inserted = new Map();
    if (payload.schemaVersion !== V4_SCHEMA) return inserted;
    if (!Array.isArray(payload.insertions) || payload.insertions.length > 8) throw Error("插入快照字段无效");
    for (const op of payload.insertions) {
        const composed = op?.editMode === "composed-v1";
        if (!op || (!composed && payload.insertions.length > 1)
            || !same(Object.keys(op).sort(), ["afterClipId", "candidateId", "startUs", "endUs", "newClipId", ...(composed ? ["editMode"] : [])].sort())
            || !parents.has(op.afterClipId) || typeof op.candidateId !== "string" || !op.candidateId
            || typeof op.newClipId !== "string" || !op.newClipId || parents.has(op.newClipId) || inserted.has(op.newClipId)
            || !Number.isSafeInteger(op.startUs) || !Number.isSafeInteger(op.endUs)
            || op.startUs < 0 || op.endUs <= op.startUs || !payload.candidateManifestSha256) throw Error("插入快照字段无效");
        const index = payload.rows?.findIndex(row => row?.clipId === op.newClipId);
        const row = payload.rows?.[index];
        if (!row || (composed ? row.startUs < op.startUs || row.endUs > op.endUs
            : index === 0 || payload.rows[index - 1]?.clipId !== op.afterClipId
                || row.startUs !== op.startUs || row.endUs !== op.endUs)) throw Error("插入快照位置或范围无效");
        inserted.set(op.newClipId, {clipId: op.newClipId});
    }
    return inserted;
}
export async function readSnapshot(storage, key, editor, checks) {
    return decodeSnapshot(storage.getItem(key), editor, checks);
}
async function decodeSnapshot(raw, editor, checks) {
    if (raw === null) return null;
    const envelope = JSON.parse(raw), payload = envelope.payload;
    if (envelope.sha256 !== await payloadHash(payload)) throw Error("镜头快照校验失败");
    rebuild(payload, editor, ...checks);
    return payload;
}
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
// Persist selections, never the public playback asset or a caller-supplied path.
export function fullFields(state) {
    const mix = state.audio.mix, bgm = mix.bgm, n = state.audio.narration;
    return {
        subtitleOverrides: state.subtitleOverrides.map(({clipId, text}) => ({clipId, text})),
        audioMix: {bgm: bgm ? {trackId: bgm.trackId, trackReceiptSha256: bgm.trackReceiptSha256, gainDb: bgm.gainDb} : null,
            sourceGainDb: mix.sourceGainDb, ducking: mix.ducking,
            ...(mix.effect ? {effect:{...mix.effect}} : {}),
            ...(mix.sourceEnvelope ? {sourceEnvelope: mix.sourceEnvelope.map(({frame, gainDb}) => ({frame, gainDb}))} : {})},
        narration: n ? {assetJobId: n.assetJobId, receiptSha256: n.receiptSha256, startFrame: n.startFrame, gainDb: n.gainDb, ducking: n.ducking} : null,
    };
}
const overlayFields = item => {
    const {overlayId, kind, startFrame, endFrame, x, y, width, fadeInFrames, fadeOutFrames, assetId, assetReceiptSha256, text} = item;
    return {overlayId, kind, startFrame, endFrame, x, y, width, fadeInFrames, fadeOutFrames, assetId, assetReceiptSha256, ...(kind === "text" ? {text} : {}), ...(item.motion && {motion:item.motion}), ...(item.annotation && {annotation:item.annotation}), ...(item.label && {label:item.label})};
};
export function replacementFields(state) {
    const kept = new Set(state.clips.map(c => c.clipId));
    return {candidateManifestSha256: state.candidateManifestSha256 ?? state.editor.candidateManifestSha256 ?? null,
        replacements: Object.entries(state.replacements).filter(([id]) => kept.has(id)).map(([targetClipId, candidateId]) => ({targetClipId, candidateId})),
        overlays: {schemaVersion: "creation-overlays-v1", items: state.overlays.map(overlayFields)}};
}
export function supported(state, parentFields) {
    const last = editTimeline(state.clips, state.editor.fps).at(-1);
    const totalFrames = last ? last.outStartFrame + last.outFrames : 0;
    return state.overlays.length <= 16 && new Set(state.overlays.map(i => i.overlayId)).size === state.overlays.length && state.overlays.every(item => /^[0-9a-f]{32}$/.test(item.overlayId) && /^[0-9a-f]{32}$/.test(item.assetId) && /^[0-9a-f]{64}$/.test(item.assetReceiptSha256)
        && ["image", "text"].includes(item.kind)
        && [item.startFrame, item.endFrame, item.x, item.y, item.width, item.fadeInFrames, item.fadeOutFrames].every(Number.isSafeInteger)
        && item.startFrame >= 0 && item.endFrame > item.startFrame && item.endFrame <= totalFrames && item.x >= 0 && item.y >= 0 && item.y <= 10000
        && item.width > 0 && item.x + item.width <= 10000 && item.fadeInFrames >= 0 && item.fadeOutFrames >= 0
        && item.fadeInFrames + item.fadeOutFrames <= item.endFrame - item.startFrame)
        && (!(Object.keys(state.replacements).length || state.insertions?.length) || !!replacementFields(state).candidateManifestSha256);
}
function fullSnapshot(state) {
    return {schemaVersion: V4_SCHEMA, ...fullFields(state), ...replacementFields(state),
        insertions: (state.insertions || []).map(({afterClipId, candidateId, startUs, endUs, newClipId, editMode}) => ({afterClipId, candidateId, startUs, endUs, newClipId, ...(editMode ? {editMode} : {})})),
        expectedParentReceiptSha256: state.editor.expectedParentReceiptSha256, rows: clipRows(state.clips), partial: false};
}

export function useClipDrafts(state, project, workId, parentFields, keptCaptions, checks) {
    const key = state.base && draftKey(project, workId, state.base.jobId, state.base.planId, state.editor?.expectedParentReceiptSha256);
    const [view, setView] = useState({key: null, payload: null, message: "", ready: false});
    const restored = useRef(null);
    const tab = useRef(false);
    const scope = workId ? `${project}:work:${workId}` : project;
    const pin = `studio-conflict-v1:${scope}`;
    const storage = () => tab.current ? sessionStorage : localStorage;
    const version = useRef(null);
    const epoch = useRef(0), latest = useRef(null), previous = useRef({key: null, dirty: false}); latest.current = key;
    useLayoutEffect(() => {
        const mine = ++epoch.current;
        setView({key, payload: null, message: key ? "" : "尚未确认父版本，镜头修改暂不可备份", ready: false});
        version.current = null;
        if (!key || state.status !== "ready") return;
        void (async () => {
            try {
                try { tab.current = sessionStorage.getItem(key) !== null; }
                catch { tab.current = false; }
                const raw = storage().getItem(key);
                version.current = {key, raw};
                const payload = await decodeSnapshot(raw, state.editor, checks);
                if (mine === epoch.current) setView({key, payload, message: "", ready: true});
            } catch (e) {
                if (mine === epoch.current) setView({key, payload: null, message: `无法读取镜头快照：${e.message}；保留原存储`, ready: false});
            }
        })();
        return () => { epoch.current++; };
    }, [key, state.editor]);
    function updateStorage(raw) {
        if (!key || latest.current !== key || version.current?.key !== key
            || storage().getItem(key) !== version.current.raw) {
            throw Error("另一标签页已更新镜头快照，当前输入仍在");
        }
        if (raw !== version.current.raw) {
            if (raw === null) {
                storage().removeItem(key);
                if (tab.current) {
                    const pinned = JSON.parse(sessionStorage.getItem(pin) || "null");
                    if (pinned?.key === key) sessionStorage.removeItem(pin);
                    tab.current = false;
                }
            } else storage().setItem(key, raw);
            version.current = {key, raw, written: raw !== null};
        }
    }

    useEffect(() => {
        const prior = previous.current; previous.current = {key, dirty: state.dirty};
        if (key && prior.key === key && prior.dirty && !state.dirty && state.status === "ready") {
            epoch.current++;
            try { updateStorage(null); setView(v => ({...v, payload: null, message: ""})); }
            catch (error) { setView(v => ({...v, message: `无法清除镜头快照：${error.message}；保留原存储`})); }
            return;
        }
        if (restored.current === state) return;
        if (state.status !== "ready" || !key || !view.ready || view.key !== key || !state.dirty) return;
        const mine = ++epoch.current;
        const timer = setTimeout(async () => {
            try {
                const partial = !supported(state, parentFields, keptCaptions);
                if (partial && !view.payload) {
                    if (mine === epoch.current) setView(v => ({...v, message: "当前修改无法备份为镜头快照"}));
                    return;
                }
                const payload = partial ? {...view.payload, partial: true} : fullSnapshot(state);
                rebuild(payload, state.editor, ...checks);
                const sha256 = await payloadHash(payload);
                if (mine !== epoch.current || latest.current !== key) return;
                const raw = JSON.stringify({payload, sha256});
                updateStorage(raw);
                setView(v => ({...v, payload, message: ""}));
            } catch (e) {
                if (mine === epoch.current) setView(v => ({...v, message: `无法保存镜头快照：${e.message}；保留输入与原存储`}));
            }
        }, 250);
        return () => { clearTimeout(timer); epoch.current++; };
    }, [state, key, view.ready]);
    const keepConflict = async () => {
        if (!key || key !== latest.current || !supported(state, parentFields, keptCaptions)) return false;
        const mine = ++epoch.current;
        const payload = fullSnapshot(state);
        try {
            rebuild(payload, state.editor, ...checks);
            const raw = JSON.stringify({payload, sha256: await payloadHash(payload)});
            if (mine !== epoch.current || key !== latest.current) return false;
            sessionStorage.setItem(key, raw);
            sessionStorage.setItem(pin, JSON.stringify({key, id: state.base.jobId, planId: state.base.planId}));
            const prior = version.current;
            if (!tab.current && prior?.key === key && prior.written && localStorage.getItem(key) === prior.raw) {
                localStorage.removeItem(key);
            }
            tab.current = true;
            version.current = {key, raw};
            setView({key, payload, ready: true, message: "本标签页已保留最近编辑快照，刷新后可恢复。"});
            return true;
        } catch { return false; }
    };
    const discard = () => {
        epoch.current++;
        try { if (key) updateStorage(null); setView(v => ({...v, payload: null, message: "已丢弃镜头快照"})); return true; }
        catch (error) { setView(v => ({...v, message: `无法清除镜头快照：${error.message}；保留原存储`})); return false; }
    };
    return {...view, payload: view.key === key ? view.payload : null, discard, keepConflict, storage,
        markRestored: (next, raw) => {
            restored.current = next;
            if (raw !== undefined && latest.current === key) version.current = {key, raw};
        },
        invalidate: () => { epoch.current++; },
        message: view.key === key ? view.message || (view.payload?.partial ? "上次编辑快照；之后的替换或图层修改未备份" : view.payload ? "有最近编辑快照，可手动恢复" : "") : ""};
}
