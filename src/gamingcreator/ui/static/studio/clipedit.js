// Clip editing for the Edit workspace: load the server's editable clip list for a plan or a
// saved version, edit it locally (trim, order, delete, speed, transition, one-line commands),
// and save it as a new version that names its parent's receipt hash.
import {h} from "../vendor/preact.module.js";
import {useCallback, useEffect, useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {clipFrames, positionRole, joins} from "./preview.js";
import {ReasoningDock} from "./reasoning.js";
import {usePrefill} from "./hub.js";
import {openMatch, previousMatch, checkMatchSlot, readMatch, updateMatch, hasPickedMatch, stoppedMatch, previewMatch} from "./crosscut_drafts.js";
import {clipCorrection} from "./dialogue.js";
import {projectCompanions} from "./timeline_companions.js";

import {useClipDrafts, readSnapshot, rebuild, FULL_SCHEMA, V3_SCHEMA, V4_SCHEMA} from "./clip_drafts.js";

const html = htm.bind(h);
// The only speeds the server accepts (creation_editing.py).
export const SPEEDS = [[1, 2, "0.5× 慢放"], [1, 1, "1× 原速"], [2, 1, "2× 快放"]];

function normalize(editor) {
    return editor.clips.map((clip) => ({...clip, speed: clip.speed || {numerator: 1, denominator: 1}, transitionIn: clip.transitionIn || {type: "cut", frames: 0}}));
}

// The server's rule: transitions only between clips, and each clip keeps at least one frame of its own.
export function transitionProblem(clips, fps) {
    for (let i = 0; i < clips.length; i++) {
        const clip = clips[i], p = clip.rangeProvenance;
        if (p) {
            const overlaps = p.analysisStartUs === p.analysisEndUs
                ? clip.startUs <= p.analysisStartUs && (p.analysisStartUs < clip.endUs || clip.startUs < p.analysisStartUs && p.analysisStartUs === clip.endUs && clip.endUs === clip.sourceDurationUs)
                : clip.startUs < p.analysisEndUs && clip.endUs > p.analysisStartUs;
            if (!overlaps) return `第 ${i + 1} 个镜头不含原观察画面，请保留观察位置或替换镜头`;
        }
        if (clip.camera && !(clip.camera.start>=0 && clip.camera.end>clip.camera.start && clip.camera.end<=clipFrames(clip,fps))) return `第 ${i+1} 镜动效超出镜头，请调整起止帧`;
        const t = clips[i].transitionIn, next = clips[i + 1]?.transitionIn.frames || 0;
        if (i === 0 && (t.type !== "cut" || t.frames !== 0)) return "第一个镜头不能有入场转场";
        if (t.frames + next >= clipFrames(clips[i], fps)) return `第 ${i + 1} 个镜头太短，放不下两侧的转场`;
    }
    return "";
}

// Validate without rewriting the user's text; the server owns SRT normalization.
export function captionProblem(overrides) {
    for (const {text} of overrides) {
        if ([...text].length > 2000) return "镜头字幕不能超过 2000 字";
        if (text && (!text.trim() || text.includes("-->") || /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(text))) return "镜头字幕不能仅含空白、空字符或 SRT 时间标记";
    }
    return "";
}
const captionsOf = (editor) => ({subtitleOverrides: editor.subtitleOverrides || []});
const keptCaptions = (overrides, clips) => overrides.filter((o) => clips.some((c) => c.clipId === o.clipId));

// The sound of a version: source and music levels, and an optional narration asset placed in the output.
const audioOf = (editor) => ({mix: editor.audioMix || {bgm: null, sourceGainDb: 0, ducking: "off"}, narration: editor.narration || null, asset: editor.narrationAsset || null});

const rows = (clips) => clips.map(({clipId, startUs, endUs, speed, transitionIn, camera}) => ({clipId, startUs, endUs, speed, transitionIn, ...(camera!==undefined?{camera}:{})}));
const overlaysOf = (editor) => ({overlays: editor.overlays?.items || [], overlayAssets: editor.overlayAssets || []});
function companionFields(state, proposal) {
    return {
        audio: Object.hasOwn(proposal, "narration") ? {...state.audio, narration: proposal.narration} : state.audio,
        overlays: proposal.overlays?.items ?? state.overlays,
    };
}
const pendingManualSwap = state => state.base?.planId === "manual" && Object.keys(state.replacements).length > 0;
const isPendingInsertion = (editing, id) => editing.insertions?.some((op) => op.newClipId === id);
const forcedCut = (clips, index, replacements) => replacements[clips[index].clipId] || replacements[clips[index - 1]?.clipId];
function composedInsertions(state, clips) {
    if (!state.insertions?.length) return state.insertions;
    const kept = new Set(clips.map(clip => clip.clipId));
    const operations = state.insertions.filter(op => kept.has(op.newClipId))
        .map(op => ({...op, editMode: "composed-v1"}));
    return operations.length ? operations : state.editor.insertions ?? null;
}

export function revisionFields(state) {
    const {editor, base, clips, audio, replacements, overlays, subtitleOverrides} = state;
    const kept = new Set(clips.map((c) => c.clipId));
    const swaps = Object.entries(replacements).filter(([id]) => kept.has(id))
        .map(([targetClipId, candidateId]) => ({targetClipId, candidateId}));
    const manifest = state.candidateManifestSha256 || editor.candidateManifestSha256;
    return {
        parentJobId: base.jobId, planId: base.planId, expectedParentReceiptSha256: editor.expectedParentReceiptSha256,
        clips: rows(clips), audioMix: audio.mix, narration: audio.narration,
        subtitleOverrides: subtitleOverrides.filter((o) => kept.has(o.clipId)),
        overlays: {schemaVersion: "creation-overlays-v1", items: overlays},
        ...(manifest ? {candidateManifestSha256: manifest, replacements: swaps} : {}),
        ...(state.insertions !== null ? {insertions: state.insertions} : {}),
    };
}

function replaceClip(state, id, candidate, manifest) {
    if (state.status !== "ready" || isPendingInsertion(state, id)) return state;
    const clips = state.clips.map((clip) => {
        if (clip.clipId !== id) return clip;
        const length = Math.max(1, clip.endUs - clip.startUs);
        const next = {...clip, ...candidate, clipId: id, startUs: candidate.startUs,
            endUs: Math.min(candidate.endUs, candidate.startUs + length),
            speed: {numerator: 1, denominator: 1}, transitionIn: {type: "cut", frames: 0}};
        delete next.sourcePath;
        if (!candidate.rangeProvenance) delete next.rangeProvenance;
        delete next.guideStep;
        delete next.role;
        delete next.topicUses;
        if (!candidate.candidateTopicEvidence) delete next.candidateTopicEvidence;
        return next;
    });
    const at = clips.findIndex((c) => c.clipId === id);
    if (clips[at + 1]) clips[at + 1] = {...clips[at + 1], transitionIn: {type: "cut", frames: 0}};
    return {...state, clips, candidateManifestSha256: state.candidateManifestSha256 ?? state.editor.candidateManifestSha256 ?? manifest,
        insertions: composedInsertions(state, clips), subtitleOverrides: state.subtitleOverrides.filter((o) => o.clipId !== id),
        bounds: {...state.bounds, [id]: {startUs: candidate.startUs, endUs: candidate.endUs}},
        replacements: {...state.replacements, [id]: candidate.candidateId}, dirty: true};
}

export function useClipEditor(project, workId = null) {
    const [state, setState] = useState({status: "idle", base: null, editor: null, clips: [], audio: audioOf({}), ...overlaysOf({}), ...captionsOf({}), bounds: {}, replacements: {}, insertions: null, candidateManifestSha256: null, dirty: false});
    const drafts = useClipDrafts(state, project, workId, {audio: audioOf(state.editor || {}), ...overlaysOf(state.editor || {})}, keptCaptions, [SPEEDS, clipFrames, transitionProblem]);
    const current = useRef(state); current.current = state;
    const overlayEpoch = useRef(0), restoreEpoch = useRef(0);
    const editEpoch = useRef(0);
    const saving = useRef(false);
    // Step undo/redo of local edits (not saved versions): snapshots of the editable fields.
    const history = useRef({past: [], future: [], key: null});
    const snap = (s) => ({clips: s.clips, subtitleOverrides: s.subtitleOverrides, audio: s.audio, overlays: s.overlays, overlayAssets: s.overlayAssets, bounds: s.bounds, replacements: s.replacements, insertions: s.insertions, candidateManifestSha256: s.candidateManifestSha256, dirty: s.dirty});
    const clearHistory = () => { history.current = {past: [], future: [], key: null}; };
    // Apply an edit and remember the state before it; repeated edits with the same key merge.
    const edit = useCallback((updater, key = null) => { restoreEpoch.current++; return setState((s) => {
        if (saving.current || pendingManualSwap(s)) return s;
        const next = updater(s);
        if (next === s || s.status !== "ready") return next;
        editEpoch.current += 1;
        const h = history.current;
        if (!(key && h.key === key)) h.past = [...h.past.slice(-49), snap(s)];
        h.future = []; h.key = key;
        return next;
    }); }, []);
    // Replacement candidates of the plan's recordings, loaded on first use per plan/version.
    const [candidates, setCandidates] = useState(null);
    const [selectedId, setSelectedId] = useState("");
    const loading = useRef(0);
    useLayoutEffect(() => {
        loading.current += 1;
        overlayEpoch.current += 1;
        editEpoch.current += 1;
        setState({status: "idle", base: null, editor: null, clips: [], audio: audioOf({}), ...overlaysOf({}), ...captionsOf({}), bounds: {}, replacements: {}, insertions: null, candidateManifestSha256: null, dirty: false});
        setCandidates(null); setSelectedId(""); clearHistory();
        return () => { loading.current += 1; };
    }, [project, workId]);

    const load = useCallback(async (jobId, planId, kind) => {
        drafts.invalidate();
        const generation = ++loading.current;
        overlayEpoch.current += 1;
        editEpoch.current += 1;
        setState((s) => ({...s, status: "loading"})); setSelectedId("");
        try {
            const editor = await client.api(`/api/creation/jobs/${encodeURIComponent(jobId)}/edit`, {planId});
            if (generation !== loading.current) return null;
            if (editor.parentJobId !== jobId || editor.planId !== planId) throw new Error("剪辑数据与所选方案不一致");
            const clips = normalize(editor);
            setCandidates(null); clearHistory();
            setState({status: "ready", base: {jobId, planId, kind}, editor, clips, audio: audioOf(editor), ...overlaysOf(editor), ...captionsOf(editor), bounds: Object.fromEntries(clips.map((c) => [c.clipId, {startUs: c.startUs, endUs: c.endUs}])), replacements: {}, insertions: editor.insertions ?? null, candidateManifestSha256: editor.candidateManifestSha256 ?? null, dirty: false});
            return editor;
        } catch (error) {
            if (generation !== loading.current) return null;
            // Plans that cannot be edited still preview and export as they are.
            setState({status: "unavailable", base: {jobId, planId, kind}, editor: null, clips: [], audio: audioOf({}), ...overlaysOf({}), ...captionsOf({}), bounds: {}, replacements: {}, insertions: null, candidateManifestSha256: null, dirty: false, reason: error.message});
            return null;
        }
    }, []);

    const change = useCallback((mutate, key = null, expectedEpoch = null, companions = {}) => edit((s) => {
        if (expectedEpoch !== null && editEpoch.current !== expectedEpoch) return s;
        if (s.status !== "ready" || pendingManualSwap(s)) return s;
        const clips = mutate(s.clips.map((c) => ({...c})));
        if (clips[0]) clips[0].transitionIn = {type: "cut", frames: 0};
        if (Object.keys(s.replacements).length) clips.forEach((clip, index) => {
            if (forcedCut(clips, index, s.replacements)) clip.transitionIn = {type: "cut", frames: 0};
        });
        return {...s, ...companionFields(s, companions), clips, insertions: composedInsertions(s, clips), subtitleOverrides: keptCaptions(s.subtitleOverrides, clips), dirty: true};
    }, key), [edit]);

    const ops = {
        caption: (clipId, text) => edit((s) => {
            if (s.status !== "ready" || !s.clips.some((c) => c.clipId === clipId)) return s;
            const subtitleOverrides = s.subtitleOverrides.filter((o) => o.clipId !== clipId);
            if (text !== null) subtitleOverrides.push({clipId, text});
            return {...s, subtitleOverrides, dirty: true};
        }),
        trim: (id, field, seconds) => change((clips) => {
            const clip = clips.find((c) => c.clipId === id), bound = state.bounds[id], fps = state.editor.fps;
            const us = Math.round(seconds * 1e6), minLength = Math.ceil(1e6 / fps);
            if (field === "startUs") clip.startUs = Math.min(Math.max(bound.startUs, us), clip.endUs - minLength);
            else clip.endUs = Math.max(Math.min(bound.endUs, us), clip.startUs + minLength);
            return clips;
        }, `trim:${id}:${field}`),
        speed: (id, numerator, denominator) => change((clips) => { clips.find((c) => c.clipId === id).speed = {numerator, denominator}; return clips; }),
        camera: (id, camera) => change(clips => clips.map(c=>c.clipId===id?{...c,camera}:c)),
        transition: (id, frames, type="crossfade") => change((clips) => { clips.find((c) => c.clipId === id).transitionIn = frames ? {type, frames} : {type: "cut", frames: 0}; return clips; }),
        move: (id, delta) => change((clips) => {
            const i = clips.findIndex((c) => c.clipId === id), j = i + delta;
            if (j < 0 || j >= clips.length) return clips;
            [clips[i], clips[j]] = [clips[j], clips[i]];
            return clips;
        }),
        remove: (id) => {
            const clips = current.current.clips;
            if (clips.length <= 1 || pendingManualSwap(current.current)) return;
            const index = clips.findIndex((c) => c.clipId === id);
            const remaining = clips.filter((c) => c.clipId !== id);
            change((rows) => (rows.length > 1 ? rows.filter((c) => c.clipId !== id) : rows));
            setSelectedId((currentId) => currentId === id ? (remaining[Math.min(Math.max(index, 0), remaining.length - 1)]?.clipId || "") : currentId);
        },
        // A previewed one-line command: take its clip rows, keep everything else we know about each clip.
        apply: (newRows, expectedEpoch, companions) => change((clips) => {
            const byId = new Map(clips.map((c) => [c.clipId, c]));
            return newRows.map((row) => ({...byId.get(row.clipId), ...row}));
        }, null, expectedEpoch, companions),
        applyProposal: (proposal, expectedEpoch = null) => edit((s) => {
            if (s.status !== "ready" || (expectedEpoch !== null && editEpoch.current !== expectedEpoch)) return s;
            const byId = new Map(s.clips.map((c) => [c.clipId, c]));
            const clips = proposal.clips.map((row) => {
                const next = {...byId.get(row.clipId), ...row};
                if ((proposal.replacements || []).some((r) => r.targetClipId === row.clipId)) {
                    if (!row.rangeProvenance) delete next.rangeProvenance;
                    if (!row.sourceMode) delete next.sourceMode;
                    delete next.guideStep;
                    delete next.role;
                    delete next.topicUses;
                    if (!row.candidateTopicEvidence) delete next.candidateTopicEvidence;
                }
                return next;
            });
            return {...s, ...companionFields(s, proposal), clips, subtitleOverrides: proposal.subtitleOverrides ?? keptCaptions(s.subtitleOverrides, clips).filter((o) => !(proposal.replacements || []).some((r) => r.targetClipId === o.clipId)),
                insertions: Object.hasOwn(proposal, "insertions") ? proposal.insertions : s.insertions, bounds: proposal.bounds ?? s.bounds, replacements: proposal.replacements ? Object.fromEntries(proposal.replacements.map((r) => [r.targetClipId, r.candidateId])) : s.replacements,
                candidateManifestSha256: proposal.candidateManifestSha256 ?? s.candidateManifestSha256, dirty: true};
        }),
        mix: (patch) => edit((s) => (s.status === "ready" ? {...s, audio: {...s.audio, mix: {...s.audio.mix, ...patch}}, dirty: true} : s)),
        // Stage C keyframes; an empty envelope drops the key so saved JSON stays as before.
        envelope: (points, key = null) => edit((s) => {
            if (s.status !== "ready") return s;
            const {sourceEnvelope: _old, ...mix} = s.audio.mix;
            return {...s, audio: {...s.audio, mix: points.length ? {...mix, sourceEnvelope: points} : mix}, dirty: true};
        }, key),
        effects: (patch, epoch) => edit(s => s.status === "ready" && epoch === editEpoch.current
            ? {...s, ...patch, dirty:true} : s),
        overlays: (items, assets, expectedEpoch, expectedEdit) => edit((s) => (s.status === "ready" && (expectedEpoch === undefined || expectedEpoch === overlayEpoch.current)
            && (expectedEdit === undefined || expectedEdit === editEpoch.current)
            ? {...s, overlays: items, overlayAssets: assets ?? s.overlayAssets, dirty: true} : s)),
        narration: (selection, asset, key = null) => edit((s) => (s.status === "ready" ? {...s, audio: {...s.audio, narration: selection, asset: selection ? asset ?? s.audio.asset : null}, dirty: true} : s), key),
        // Drag and keyboard only change the start; never write a closed-over asset or selection back.
        narrationStart: (startFrame) => edit((s) => {
            if (s.status !== "ready" || !s.audio?.narration || !s.audio?.asset) return s;
            if (s.audio.narration.startFrame === startFrame) return s;
            return {...s, audio: {...s.audio, narration: {...s.audio.narration, startFrame}}, dirty: true};
        }),
        // Swap a clip's footage for another analysed clip of the same recordings (1x, cut in);
        // its length stays as close to the old one as the new clip allows.
        replace: (id, candidate) => edit((s) => replaceClip(s, id, candidate, candidates?.candidateManifestSha256 ?? null)),
        undo: () => { restoreEpoch.current++; setState((s) => {
            const h = history.current, previous = h.past.at(-1);
            if (!previous || s.status !== "ready") return s;
            h.past = h.past.slice(0, -1); h.future = [...h.future, snap(s)]; h.key = null;
            editEpoch.current += 1;
            return {...s, ...previous};
        }); },
        redo: () => { restoreEpoch.current++; setState((s) => {
            const h = history.current, next = h.future.at(-1);
            if (!next || s.status !== "ready") return s;
            h.future = h.future.slice(0, -1); h.past = [...h.past, snap(s)]; h.key = null;
            editEpoch.current += 1;
            return {...s, ...next};
        }); },
        reset: () => { restoreEpoch.current++; overlayEpoch.current += 1; editEpoch.current += 1; clearHistory(); setState((s) => (s.editor ? {...s, clips: normalize(s.editor), audio: audioOf(s.editor), ...overlaysOf(s.editor), ...captionsOf(s.editor), bounds: Object.fromEntries(normalize(s.editor).map((c) => [c.clipId, {startUs: c.startUs, endUs: c.endUs}])), replacements: {}, insertions: s.editor.insertions ?? null, candidateManifestSha256: s.editor.candidateManifestSha256 ?? null, dirty: false} : s)); },
    };

    const discardDraft = () => { restoreEpoch.current++; return drafts.discard(); };
    const restoreDraft = async (confirm, canRestore = () => true) => {
        if (!canRestore()) return;
        if (state.dirty && !confirm()) return;
        const before = state, mine = ++restoreEpoch.current, generation = loading.current;
        const key = drafts.key, storage = drafts.storage(), raw = storage.getItem(key);
        const valid = () => canRestore() && current.current === before && mine === restoreEpoch.current
            && generation === loading.current && storage.getItem(key) === raw;
        try {
            const editor = await client.api(`/api/creation/jobs/${encodeURIComponent(state.base.jobId)}/edit`, {planId: state.base.planId});
            if (!valid() || editor.parentJobId !== state.base.jobId || editor.planId !== state.base.planId) return;
            if (editor.expectedParentReceiptSha256 !== state.editor.expectedParentReceiptSha256) throw Error("父版本已变化，不能恢复编辑快照");
            const payload = await readSnapshot(storage, key, editor, [SPEEDS, clipFrames, transitionProblem]);
            if (!valid() || !payload) return;
            let clips = rebuild(payload, editor, SPEEDS, clipFrames, transitionProblem);
            let restored = {...overlaysOf(editor), bounds: Object.fromEntries(normalize(editor).map(c => [c.clipId, {startUs: c.startUs, endUs: c.endUs}])), replacements: {}, insertions: editor.insertions ?? null, candidateManifestSha256: editor.candidateManifestSha256 ?? null, audio: audioOf(editor), subtitleOverrides: keptCaptions(editor.subtitleOverrides || [], clips)};
            if ([FULL_SCHEMA, V3_SCHEMA, V4_SCHEMA].includes(payload.schemaVersion)) {
                const projected = await client.api('/api/creation/draft-restore-preview', {}, {body: {
                    projectId: project, parentJobId: state.base.jobId, planId: state.base.planId,
                    expectedParentReceiptSha256: editor.expectedParentReceiptSha256, clips: rows(clips),
                    subtitleOverrides: payload.subtitleOverrides, audioMix: payload.audioMix, narration: payload.narration,
                    ...([V3_SCHEMA, V4_SCHEMA].includes(payload.schemaVersion) ? {candidateManifestSha256: payload.candidateManifestSha256, replacements: payload.replacements, overlays: payload.overlays, ...(payload.schemaVersion === V4_SCHEMA ? {insertions: payload.insertions} : {})} : {}),
                }});
                if (!valid()) return;
                restored = {...restored, audio: audioOf(projected), subtitleOverrides: projected.subtitleOverrides};
                if ([V3_SCHEMA, V4_SCHEMA].includes(payload.schemaVersion)) {
                    clips = projected.clips;
                    const reason = transitionProblem(clips, editor.fps);
                    if (reason) throw Error(reason);
                    restored = {...restored, ...overlaysOf(projected), bounds: projected.bounds,
                        replacements: Object.fromEntries(projected.replacements.map(r => [r.targetClipId, r.candidateId])),
                        candidateManifestSha256: projected.candidateManifestSha256, insertions: projected.insertions?.length || editor.insertions ? projected.insertions ?? [] : null};
                }
            }
            // The snapshot may have changed while either read-only request was in flight.
            if (!valid()) return;
            drafts.invalidate(); overlayEpoch.current++;
            edit(s => { if (s !== before) return s;
                const next = {...s, clips, ...restored, dirty: true};
                drafts.markRestored(next, raw); return next; });
        } catch (e) { if (valid()) setState(s => {
            const next = {...s, draftError: `无法恢复编辑快照：${e.message}`};
            drafts.markRestored(next); return next; }); }
    };

    const loadCandidates = useCallback(async () => {
        if (candidates || !state.base) return candidates;
        const generation = loading.current, base = state.base;
        const data = await client.api(`/api/creation/jobs/${encodeURIComponent(base.jobId)}/candidates`, {planId: base.planId});
        if (generation !== loading.current || current.current.base !== base) return null;
        setCandidates(data); return data;
    }, [candidates, state.base]);

    // Save the local edit as a new version; returns the version's job id.
    const save = useCallback(async (follow, revisionGuard = "new", protection = {}) => {
        if (saving.current) throw Error("正在保存版本");
        const {base, subtitleOverrides} = state;
        const problem = captionProblem(subtitleOverrides);
        if (problem) throw new Error(problem);
        saving.current = true;
        try {
            const accepted = await client.submitRevision({...revisionFields(state), ...protection}, revisionGuard);
            const done = await follow(accepted.jobId);
            if (done && done.jobId === accepted.jobId && ["completed", "failed", "interrupted", "cancelled"].includes(done.status)) accepted.clearBranch?.();
            if (done?.status !== "completed") throw new Error(done ? `保存失败：${done.error?.message || done.status}` : "保存已取消");
            drafts.discard();
            client.forgetIntent("revision");
            await load(done.jobId, base.planId, "revision");
            return done.jobId;
        } catch (error) {
            if (error.code === "creation.revision_conflict" || error.code === "creation.revision_busy") {
                if (current.current === state) {
                    error.backup = await drafts.keepConflict()
                        ? "草稿保存在当前标签页，刷新可恢复。关闭标签页前请另存。"
                        : "本页无法备份，刷新或关闭前请另存。";
                    error.message += " " + error.backup;
                }
            }
            throw error;
        } finally { saving.current = false; }
    }, [state, load]);

    return {...state, pendingManualSwap: pendingManualSwap(state), drafts: {...drafts, discard: discardDraft}, restoreDraft, project, overlayEpoch: overlayEpoch.current, editEpoch: editEpoch.current, selectedId, setSelectedId, load, ops, save, candidates, loadCandidates, rows: () => rows(state.clips),
        canUndo: history.current.past.length > 0, canRedo: history.current.future.length > 0};
}

export function ClipInspector({project, editing, index, previewRole, onSeek, basket, manual, gapPick = null, onDismissGap = () => {}, onExtendGapSource, extensionBlocked}) {
    const clip = editing.clips[index]; if (!clip) return null;
    const fps = editing.editor.fps, bound = editing.bounds[clip.clipId];
    const frames = clipFrames(clip, fps), seconds = (us) => (us / 1e6).toFixed(2);
    const previous=editing.clips[index-1];
    const limit=previous ? Math.max(0,Math.min(clipFrames(previous,fps)-previous.transitionIn.frames,frames-(editing.clips[index+1]?.transitionIn.frames||0))-1) : 0;
    const join=clip.transitionIn;
    const camera=clip.camera;
    const setCamera=patch=>editing.ops.camera(clip.clipId,patch && {start:0,end:frames,x:50,y:50,size:32,...camera,...patch});
    const replacing = !!editing.replacements[clip.clipId], inserted = isPendingInsertion(editing, clip.clipId);
    const mustCut = !!forcedCut(editing.clips, index, editing.replacements);
    const correction = manual && !replacing ? clipCorrection(project, clip) : "";
    const caption = editing.subtitleOverrides.find((o) => o.clipId === clip.clipId);
    const trimmedHighlight = clip.role?.startsWith("高光 · ") && !clip.topicUses?.some(
        use => use.sourceStartUs === clip.startUs && use.sourceEndUs === clip.endUs
    );
    const role = clip.guideStep ? previewRole
        : trimmedHighlight ? "已裁短，核对高光" : positionRole(editing.base?.planId, index, editing.clips.length, clip.role) || clip.role;
    return html`${editing.insertions?.length ? html`<p class="hint">插入、裁剪、删除和其他镜头的替换可一起保存。</p>` : null}<div class="field"><div class="k">第 ${index + 1} 个镜头 · 成片 ${(frames / fps).toFixed(2)} 秒</div>
            <div class="v">${role ? `【${role}】` : ""}${clip.scriptDraft || "无描述"}</div></div>
        <div class="field"><div class="k">取材范围（原片秒，可在 ${seconds(bound.startUs)}–${seconds(bound.endUs)} 内裁短）</div>
            <div class="pair even">
                <label class="form-row">入点<input class="input" type="number" step="0.1" min=${seconds(bound.startUs)} max=${seconds(bound.endUs)} value=${seconds(clip.startUs)}
                    onChange=${(e) => editing.ops.trim(clip.clipId, "startUs", Number(e.currentTarget.value))} /></label>
                <label class="form-row">出点<input class="input" type="number" step="0.1" min=${seconds(bound.startUs)} max=${seconds(bound.endUs)} value=${seconds(clip.endUs)}
                    onChange=${(e) => editing.ops.trim(clip.clipId, "endUs", Number(e.currentTarget.value))} /></label>
            </div></div>
        <div class="field"><label>单镜画面<select class="select" value=${camera?.kind||""} disabled=${replacing}
            onChange=${e=>setCamera(e.target.value?{kind:e.target.value}:null)}>
            <option value="">无动效</option><option value="push">缓推</option><option value="pull">缓拉</option>
            <option value="pan">平移至焦点</option><option value="magnify">局部放大</option><option value="isolate">区域外虚化</option></select></label>
        ${camera && [["start","起始帧",0,frames-1],["end","结束帧（不含）",1,frames],["x","焦点横向 %",0,100],["y","焦点纵向 %",0,100],
            ...(["isolate","magnify"].includes(camera.kind)?[["size","区域大小 %",10,80]]:[])].map(([key,label,min,max])=>html`
            <label class="form-row">${label}<input class="input" type="number" min=${min} max=${max} value=${camera[key]}
            onChange=${e=>{if(e.target.reportValidity())setCamera({[key]:+e.target.value});}}/></label>`)}</div>
        <div class="field"><div class="pair even">
            <label class="form-row">速度<select class="select" disabled=${replacing} value=${`${clip.speed.numerator}/${clip.speed.denominator}`}
                onChange=${(e) => { const [n, d] = e.currentTarget.value.split("/").map(Number); editing.ops.speed(clip.clipId, n, d); }}>
                ${SPEEDS.map(([n, d, label]) => html`<option value=${`${n}/${d}`}>${label}</option>`)}</select></label>
            <label class="form-row">进入方式<select class="select" disabled=${index === 0 || mustCut} value=${join.type}
                onChange=${e => editing.ops.transition(clip.clipId,e.target.value==="cut"?0:join.frames||Math.min(limit,Math.round(fps*.4)),e.target.value)}>
                <option value="cut">直接切换</option>${Object.entries(joins).map(([type,label])=>html`<option disabled=${!limit} value=${type}>${label}</option>`)}</select></label>
            ${join.frames>0 && html`<label>转场帧数<input class="input" type="number" min="1" max=${limit} value=${join.frames}
                onChange=${e=>{if(e.target.reportValidity() && e.target.value)editing.ops.transition(clip.clipId,+e.target.value,join.type);else e.target.value=join.frames;}}/></label>`}
        </div><p class="hint">${mustCut ? "替换镜头及其下一段使用直接切换。" : `此交界最多 ${limit} 帧。即时预览示意运动，精确效果见渲染成片。`}</p></div>
        <div class="field">
            <label class="form-row">镜头字幕<textarea class="input" rows="3" disabled=${replacing} value=${caption?.text ?? ""}
                onInput=${(e) => editing.ops.caption(clip.clipId, e.currentTarget.value)} /></label>
            ${correction && correction !== caption?.text && html`<p class="hint">本机校对稿 · ${correction}</p>
                <button type="button" class="btn ghost" onClick=${() => editing.ops.caption(clip.clipId, correction)}>用校对稿填入字幕</button>`}
            <p class="hint" role="status" aria-label="镜头字幕状态">${!caption ? "自动字幕：有原片转录时使用语音字幕，无转录则无字幕。" : caption.text === "" ? "此镜头不显示字幕。" : "手写字幕：覆盖整个镜头。"}</p>
            <p class="hint">仅修改成片字幕，不修改原片转录。最多 2000 字；保存后导出生效。在导出页选择 SRT 或烧入字幕，即可预览内容与时机；字体排版以导出为准。</p>
            ${replacing && html`<p class="hint">先保存替换版本，再编辑新镜头字幕。</p>`}
            <div class="actions-row"><button class="btn ghost" disabled=${replacing || !caption} onClick=${() => editing.ops.caption(clip.clipId, null)}>恢复自动字幕</button>
                <button class="btn ghost" disabled=${replacing} onClick=${() => editing.ops.caption(clip.clipId, "")}>此镜头不显示字幕</button></div>
        </div>
        <div class="field actions-row">
            <button class="btn ghost" onClick=${() => onSeek(clip.clipId)}>从这段播放</button>
            <button class="btn ghost" disabled=${index === 0} onClick=${() => editing.ops.move(clip.clipId, -1)}>前移</button>
            <button class="btn ghost" disabled=${index === editing.clips.length - 1} onClick=${() => editing.ops.move(clip.clipId, 1)}>后移</button>
            <button class="btn ghost danger" disabled=${editing.clips.length <= 1} onClick=${() => editing.ops.remove(clip.clipId)}>删除这段</button>
        </div>
        ${manual ? null : inserted ? html`<p class="hint">新插入的镜头如需换画面，请先保存版本。</p>` : html`<${ReplacePicker} key=${clip.clipId} editing=${editing} clip=${clip} basket=${basket} gapPick=${gapPick} onDismissGap=${onDismissGap} onExtendGapSource=${onExtendGapSource} extensionBlocked=${extensionBlocked} />`}`;
}

const sameEvent = (a, b) => a.runId === b.runId && a.eventId === b.eventId;

// Replace this clip's footage: basket clips of the same recordings first, then any analysed clip.
function ReplacePicker({editing, clip, basket, gapPick, onDismissGap, onExtendGapSource, extensionBlocked}) {
    const [open, setOpen] = useState(false);
    const [query, setQuery] = useState("");
    const [error, setError] = useState("");
    const [previewId, setPreviewId] = useState("");
    const {loadCandidates} = editing;
    const start = async () => { setOpen(true); setError(""); try { await loadCandidates(); } catch (e) { setError(e.message); } };
    useEffect(() => {
        if (!gapPick) return;
        let active = true;
        setOpen(true); setQuery(""); setError("");
        void loadCandidates().catch(error => { if (active) setError(error.message); });
        return () => { active = false; };
    }, [gapPick, loadCandidates]);
    const close = () => { setOpen(false); if (gapPick) onDismissGap(); };
    if (!open) return html`<div class="field actions-row"><button class="btn ghost" onClick=${start}>替换这段画面</button></div>`;
    const list = editing.candidates?.candidates || [];
    // Footage already in the version is not offered again (the server refuses duplicate intervals).
    const overlaps = (c) => editing.clips.some((x) => x.clipId !== clip.clipId && x.runId === c.runId && x.startUs < c.endUs && c.startUs < x.endUs);
    const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const inBasket = c => basket?.items?.some(item => sameEvent(item, c));
    // Instant events (a moment, not a span) cannot become footage; keep clips of at least half a second.
    const available = list.filter((c) => c.endUs - c.startUs >= 500000 && !sameEvent(c, clip) && !overlaps(c));
    const returned = gapPick ? available.find(c => c.runId === gapPick.runId && c.eventId === gapPick.eventId) : null;
    const external = gapPick && Array.isArray(editing.candidates?.sourceRunIds)
        && !editing.candidates.sourceRunIds.includes(gapPick.runId);
    const shown = available.filter(c => c !== returned && terms.every(t => (c.scriptDraft || "").toLowerCase().includes(t)))
        .sort((a, b) => inBasket(b) - inBasket(a));
    // previewUrl is server-built (replacement_jobs.py); only the same-origin candidate-video path is played.
    const previewHref = (c) => editing.base?.jobId
        ? client.sameOrigin(c.previewUrl, `/api/creation/jobs/${encodeURIComponent(editing.base.jobId)}/candidate-video`) : null;
    const choice = (c) => html`<div class="hit" key=${c.candidateId}>
        <span class="hit-text"><span class="meta">候选${list.indexOf(c) + 1} · ${inBasket(c) ? "片段篮 · " : ""}${(c.sourceName || "").slice(0, 12)} · ${(c.startUs / 1e6).toFixed(1)} 秒起 · 长 ${((c.endUs - c.startUs) / 1e6).toFixed(1)} 秒</span>${c.scriptDraft}</span>
        ${previewHref(c) && html`<button class="btn ghost" type="button" aria-pressed=${previewId === c.candidateId}
            onClick=${() => setPreviewId(previewId === c.candidateId ? "" : c.candidateId)}>${previewId === c.candidateId ? "收起预览" : "预览"}</button>`}
        <button class="btn ghost" type="button" onClick=${() => { editing.ops.replace(clip.clipId, c); close(); }}>换成这段</button>
        ${previewId === c.candidateId && previewHref(c) && html`<video controls preload="none" src=${previewHref(c)} style="max-width:100%" aria-label=${`候选${list.indexOf(c) + 1}预览`}></video>`}</div>`;
    return html`<div class="field replace-picker"><div class="k">替换这段画面（换成 1× 原速、直接切入）</div>
        ${error ? html`<p class="hint warn">${error}</p>` : !editing.candidates ? html`<p class="note">正在读取可替换的片段…</p>` : html`
            ${returned ? html`<section aria-label="从素材搜索带回的片段"><p class="hint">为「${gapPick.topic}」带回的片段</p>${choice(returned)}</section>`
                : external ? html`<section aria-label="从素材搜索带回的片段">
                    <p class="hint">为「${gapPick.topic}」带回的录像尚未纳入方案。纳入会另存新版本并保留当前剪辑，再由你确认换镜。</p>
                    <button class="btn ghost" type="button" disabled=${extensionBlocked || gapPick.endUs - gapPick.startUs < 500000} onClick=${() => onExtendGapSource(gapPick)}>把录像纳入方案</button>
                    ${gapPick.endUs - gapPick.startUs < 500000 ? html`<p class="hint">这条观察的区间太短，请选择至少半秒的片段。</p>` : null}
                    ${editing.dirty ? html`<p class="hint">请先保存当前修改。</p>` : null}
                </section>` : gapPick ? html`<p class="hint" role="status">带回的片段无法用于替换这个镜头。它可能与现有镜头重叠，或区间太短。可以从下方候选中选片。</p>` : null}
            <input class="input" type="search" value=${query} onInput=${(e) => setQuery(e.currentTarget.value)} placeholder="按描述筛选" aria-label="筛选替换片段" />
            <div class="hits">${shown.slice(0, 40).map(choice)}
                ${!shown.length && html`<p class="hint">${returned ? "没有其他可用片段。" : "没有可用的片段。"}</p>`}</div>`}
        <div class="actions-row"><button class="btn ghost" type="button" onClick=${close}>收起</button></div>
    </div>`;
}

function useTimelinePreview(editing, qualifier, onPreview) {
    const [result, setResult] = useState(null), [message, setMessage] = useState("");
    const key = JSON.stringify([editing.base, editing.editEpoch, editing.status, qualifier]);
    const active = useRef(null);
    useLayoutEffect(() => {
        const scope = {showing: false};
        active.current = scope;
        setResult(null);
        setMessage((old) => old.includes("将会：") ? "" : old);
        return () => { active.current = null; if (scope.showing) onPreview(null); };
    }, [key]);
    const preview = (data, detail) => {
        const replacements = data.proposal
            ? Object.fromEntries(data.proposal.replacements.map((r) => [r.targetClipId, r.candidateId]))
            : editing.replacements;
        if (Object.keys(replacements).length && data.clips.some((row, index) => {
            return (forcedCut(data.clips, index, replacements) && row.transitionIn.frames > 0)
                || (replacements[row.clipId] && row.speed.numerator !== row.speed.denominator);
        })) throw Error("替换镜头需保持原速，前后须直接切换。请调整指令或先保存版本。");
        active.current.showing = true;
        const projection = data.proposal ?? {
            ...(editing.insertions?.length ? {insertions: composedInsertions(editing, data.clips)} : {}),
            ...data.companions,
        };
        setResult({data, epoch: editing.editEpoch}); onPreview(data.clips, projection); setMessage(detail);
    };
    const clear = (detail) => {
        active.current.showing = false;
        setResult(null); onPreview(null); setMessage(detail);
    };
    return {result, message, setMessage, active, preview, clear};
}

// Candidate numbers belong to one verified manifest. Resolve all leading swaps
// against that same snapshot before trying any remaining local-only commands.
const swapPrefix = /^(?:请|帮我|把|将)*第([1-9]\d*)(?:个镜头|镜头|段)(?:换成|替换为)候选([1-9]\d*)(?:[。！!]?\s*$|\s*(?:[，,；;]\s*(?:然后|再)?|然后|再)\s*(.+)$)/s;

async function commandPreview(text, editing, follow) {
    if ([...text].length > 500) throw Error("请输入1–500字的修改要求。");
    const fps = editing.editor.fps;
    const seconds = clips => clips.reduce((count, clip) => count + clipFrames(clip, fps) - clip.transitionIn.frames, 0) / fps;
    const run = (instruction, clips) => client.api("/api/creation/timeline-commands", {}, {body: {text: instruction, fps, clips}});
    let swap = swapPrefix.exec(text);
    if (!swap) {
        const result = await run(text, editing.rows());
        return {...result, companions: projectCompanions(editing, result.clips, follow)};
    }
    const available = await editing.loadCandidates();
    const changed = new Set(), substitutions = [];
    let draft = editing, remainder = text;
    while (swap) {
        const [, shotNumber, candidateNumber, tail] = swap;
        const target = draft.clips[Number(shotNumber) - 1];
        if (!target) throw Error(`找不到第${shotNumber}个镜头。`);
        if (changed.has(target.clipId)) throw Error("同一镜头不能在一条指令中重复替换。");
        if (isPendingInsertion(editing, target.clipId)) throw Error("请先保存新插入的镜头，再替换它。");
        const candidate = available?.candidates[Number(candidateNumber) - 1];
        if (!candidate || sameEvent(candidate, target) || candidate.endUs - candidate.startUs < 500000) {
            throw Error(`候选${candidateNumber}不可用于替换该镜头。请核对「替换这段画面」中的编号。`);
        }
        draft = replaceClip(draft, target.clipId, candidate, available.candidateManifestSha256);
        changed.add(target.clipId);
        substitutions.push(`第${shotNumber}个镜头换成候选${candidateNumber}`);
        remainder = tail?.trim() || "";
        swap = swapPrefix.exec(remainder);
    }
    const result = remainder ? await run(remainder, rows(draft.clips))
        : {clips: rows(draft.clips), changes: [], afterSeconds: seconds(draft.clips)};
    const finalClips = result.clips;
    if ([...changed].some(id => !finalClips.some(clip => clip.clipId === id))) {
        throw Error("后续指令删掉了刚替换的镜头，请调整指令。");
    }
    const insertions = composedInsertions(draft, finalClips);
    const proposal = await client.api("/api/creation/draft-restore-preview", {}, {body: {
        projectId: editing.project,
        ...revisionFields({...draft, clips: finalClips, insertions}),
        ...projectCompanions(editing, finalClips, follow, [...changed]),
    }});
    const beforeSeconds = seconds(editing.clips);
    const clips = proposal.clips.map((clip) => ({...clip, rangeProvenance: clip.rangeProvenance ?? null}));
    return {...result, beforeSeconds, clips, proposal: {...proposal, insertions},
        changes: [...substitutions, ...result.changes]};
}

// Parse an absolute shot number, never an ordinal among matching windows.
function shotOrdinal(value) {
    if (/^[1-9]\d*$/.test(value)) return Number.isSafeInteger(Number(value)) ? Number(value) : null;
    const digits = "零一二三四五六七八九";
    if (value === "一百") return 100;
    if (/^[一二三四五六七八九]$/.test(value)) return digits.indexOf(value);
    const tens = /^([二三四五六七八九]?)十([一二三四五六七八九]?)$/.exec(value);
    if (!tens) return null;
    return (tens[1] ? digits.indexOf(tens[1]) : 1) * 10 + (tens[2] ? digits.indexOf(tens[2]) : 0);
}

// A bounded local edit, not a request to search for a new event or synthesize audio.
export function savedTrimCommand(text) {
    if (/\d\s+\d/.test(text)) return null;
    const match = /^(?:请|帮我)?(保留开头旁白[，,、]?)?(?:把|将)?(中间(?:的?一?[段镜]|镜头)?|第[二2]段|第([0-9一二三四五六七八九十百]+)(?:镜|个?镜头))(?:缩短|短)([一二两12])秒[。！!]?$/.exec(
        text.replace(/\s+/g, ""));
    if (!match || (!match[1] && match[2].startsWith("第"))) return null;
    const trim = "一1".includes(match[4]) ? 1 : 2;
    if (match[3]) {
        const ordinal = shotOrdinal(match[3]);
        return ordinal === null ? null : {trim, keepVoice: true, ordinal};
    }
    return {trim, keepVoice: !!match[1], second: match[2].startsWith("第")};
}

// This is a bounded local visual lookup, not a free-form editing instruction.
export function savedMatchCommand(text) {
    if (/\d\s+\d/.test(text)) return null;
    const compact = text.replace(/\s+/g, "");
    if (/^(?:请|帮我)?保留整段旁白/.test(compact)) {
        const command = savedMatchCommand(compact.replace("保留整段旁白", "保留开头旁白"));
        if (!command || command.trim || command.sourceTerm || command.ordinal < 2) return null;
        return {...command, wholeVoice:true};
    }
    const ambiguous = /首|最后|最早|最晚|开头|结尾|末|第|唯一|所有|全部|候选|不|未|没|无|并非|排除|可能|疑似|再|另|然后|并|和|或|换成|删除|缩短|旁白|配乐|字幕|秒|等长/;
    const cross = /^(?:请|帮我)?保留开头旁白[，,](?:把|将)([\p{Script=Han}a-zA-Z0-9]{1,24})和最后一次([\p{Script=Han}a-zA-Z0-9]{1,24})交叉剪(?:辑|在一起)?[，,]第[二2]段短([一二两12])秒[。！!]?$/u.exec(compact);
    if (cross) {
        const [, flankTerm, term, trim] = cross;
        if (ambiguous.test(flankTerm) || ambiguous.test(term) || flankTerm.toLowerCase() === term.toLowerCase()) return null;
        return {ordinal:2, term, flankTerm, keepVoice:true, order:"最晚", trim:"一1".includes(trim) ? 1 : 2};
    }
    const pair = /^(?:请|帮我)?保留开头旁白[，,](?:把|将)?第([0-9一二三四五六七八九十百]+)(?:镜|个?镜头)换成([\p{Script=Han}a-zA-Z0-9]{1,24})[，,](?:把|将)?第([0-9一二三四五六七八九十百]+)(?:镜|个?镜头)换成([\p{Script=Han}a-zA-Z0-9]{1,24})(?:（等长）|\(等长\))[。！!]?$/u.exec(text.replace(/\s+/g, ""));
    if (pair) {
        const first = savedMatchCommand(`保留开头旁白，第${pair[1]}镜换成${pair[2]}（等长）`);
        const second = savedMatchCommand(`保留开头旁白，第${pair[3]}镜换成${pair[4]}（等长）`);
        if (!first || !second || first.ordinal < 2 || second.ordinal - first.ordinal < 2
            || first.term.toLowerCase() === second.term.toLowerCase()) return null;
        // Keep the original 2/4 command shape for existing signed checkpoints.
        return {...first,secondTerm:second.term,
            ...(first.ordinal === 2 && second.ordinal === 4 ? {} : {secondOrdinal:second.ordinal})};
    }
    const match = /^(?:请|帮我)?保留开头旁白[，,、]?(?:(?:把|将)?第([0-9一二三四五六七八九十百]+)(?:镜|个?镜头)|(?:把|将)([\p{Script=Han}a-zA-Z0-9]{1,24}?)的?画面)换成([\p{Script=Han}a-zA-Z0-9]{1,24})(?:（等长）|\(等长\)|[，,]?等长|[，,]?并缩短([一二两12])秒)[。！!]?$/u.exec(text.replace(/\s+/g, ""));
    if (!match) return null;
    const [,number,sourceTerm,query,trim] = match;
    const term = number && trim ? query.replace(/^最后一次的?/, "") : query;
    if (!term || ambiguous.test(term) || (sourceTerm && (ambiguous.test(sourceTerm)
        || /画面|镜头|中间|^的|^把|^将|^\d+$/.test(sourceTerm) || sourceTerm.toLowerCase() === term.toLowerCase()))) return null;
    const position = sourceTerm ? {sourceTerm} : {ordinal:shotOrdinal(number)};
    if (position.ordinal === null) return null;
    const command = {...position, term, keepVoice:true};
    if (term !== query) command.order = "最晚";
    if (trim) command.trim = "一1".includes(trim) ? 1 : 2;
    return command;
}

const pairLabel = command => `第 ${command.ordinal}、${command.secondOrdinal ?? 4} 镜`;

function usePendingMatch(editing, trial) {
    const {project, base, editor} = editing;
    const scope = trial?.active && base && editor && editing.clips.length >= 3
        ? JSON.stringify([project, trial.workId, base.jobId, base.planId, editor.expectedParentReceiptSha256]) : null;
    const [slot, setSlot] = useState(null);
    useLayoutEffect(() => {
        let live = true;
        setSlot(null);
        if (scope) openMatch(scope).then(async data => {
            if (live && data.key && data.raw === null) {
                data.prior = await previousMatch(project, trial.workId, editor);
            }
            if (live) setSlot(data);
        });
        return () => { live = false; };
    }, [scope]);
    return [slot?.scope === scope ? slot : null, setSlot];
}

// One-line edits in the assistant dock: preview the change on the timeline, then apply or discard.
function LocalCommandDock({editing, locks = {}, trial, onPreview, blocked, follow, manual}) {
    const [text, setText] = useState("");
    usePrefill("assistant", setText);
    useLayoutEffect(() => setText(""), [editing.project, editing.base?.jobId, editing.base?.planId]);
    const ready = editing.status === "ready" && !blocked;
    const [checking, setChecking] = useState(false), [confirmed, setConfirmed] = useState(false);
    const checkingRef = useRef(null);
    const trialScope = trial && editing.clips.length >= 3
        ? [trial.game, trial.planGame, trial.workId, trial.planJobId, trial.planWorkId, trial.active, trial.disabled,
            trial.runs.map(r => [r.id, r.sourceSha256, r.completedEligible])] : null;
    const draft = useTimelinePreview(editing, [text, blocked, follow, locks, trialScope], onPreview);
    const pendingTrial = draft.result?.data.trial;
    const [slot, setSlot] = usePendingMatch(editing, trial);
    const bringForward = async () => {
        const scope = draft.active.current;
        try {
            const request = await readMatch(slot.prior, savedMatchCommand);
            if (scope !== draft.active.current) return;
            checkMatchSlot(slot.prior);
            checkMatchSlot(slot);
            setText(request.text);
        } catch (error) {
            if (scope === draft.active.current) draft.setMessage(error.message);
        }
    };
    const [matches, setMatches] = useState(null);
    const [stopped, setStopped] = useState(null);
    const [directing, setDirecting] = useState("");
    const progress = stoppedMatch(slot);
    useLayoutEffect(() => { setMatches(null); setStopped(null); }, [text, blocked, follow, JSON.stringify(locks),
        JSON.stringify(trialScope), editing.editEpoch, editing.status, editing.base?.jobId, editing.base?.planId]);
    useLayoutEffect(() => {
        setConfirmed(false);
        setChecking(false);
        setDirecting("");
        return () => { checkingRef.current?.abort(); checkingRef.current = null; };
    }, [draft.result, JSON.stringify(trialScope), editing.editEpoch, blocked]);
    const checkMiddle = async (applyNow = false, command = pendingTrial?.command, restore = false, direct = false) => {
        if (!ready || checkingRef.current || !trialScope || (applyNow && (!confirmed || !pendingTrial))) return;
        const scope = draft.active.current;
        const controller = new AbortController();
        checkingRef.current = controller;
        let currentSlot = slot;
        setMatches(null);
        setStopped(null);
        setChecking(true);
        if (direct) setDirecting("本机导演：正在核对本版与三镜证据。");
        try {
            const {trialReplacement, trialTrim, trialMatch} = await import("./crosscut_bridge.js");
            let expected = applyNow ? pendingTrial : null;
            if (restore) ({command, expected} = await readMatch(slot, savedMatchCommand));
            else if (command?.term) {
                checkMatchSlot(slot);
                if (!applyNow && slot.raw !== null) throw Error("请先重新核对或放弃上次换镜记录。");
            }
            const active = () => !controller.signal.aborted && draft.active.current === scope;
            const checkpoint = async verified => {
                if (!active()) return controller.abort();
                if (applyNow || expected) return checkMatchSlot(slot);
                await updateMatch(slot, verified, active, next => {
                    currentSlot = next;
                    setSlot(next);
                }, "picked");
                if (!active()) controller.abort();
            };
            const director = direct ? {visual:direct === "vision", report(message) {
                if (!active()) return controller.abort();
                checkMatchSlot(slot);
                setDirecting(message);
            }} : undefined;
            const propose = command?.term ? trialMatch : trialTrim;
            const data = command
                ? await propose(editing, trial, locks, revisionFields, controller.signal, command, expected, checkpoint, director)
                : await trialReplacement(editing, trial, locks, revisionFields, controller.signal, expected);
            if (!active()) return;
            const finish = next => {
                if (next) setSlot(next);
                if (applyNow) {
                    editing.ops.applyProposal(data.proposal, draft.result.epoch);
                    setText("");
                    draft.clear(data.trial.command?.secondTerm ? `仅已修改本机${pairLabel(data.trial.command)}草稿，可一起撤销。请回看后另存版本。`
                        : `仅已修改本机第 ${data.trial.index + 1} 镜草稿，可撤销。请回看后另存版本。`);
                } else {
                    const note = next ? next.warning || "已在本机暂存画面词和校验摘要。取消或应用后清除。" : "";
                    draft.preview(data, data.detail + note);
                }
            };
            if (!command?.term) finish();
            else if (applyNow) await updateMatch(currentSlot, null, active, finish);
            else await previewMatch(currentSlot, data.trial, active, finish);
        } catch (error) {
            if (controller.signal.aborted || draft.active.current !== scope) return;
            if (!direct && !applyNow && !restore && command?.flankTerm && slot?.key && error.checkedShots !== undefined) {
                setStopped({text, checkedShots:error.checkedShots, scope});
            }
            if (!applyNow && !restore && command?.sourceTerm && !command.choice && error.matches) {
                try { checkMatchSlot(slot); }
                catch (conflict) { return draft.clear("没有改动：" + conflict.message); }
                draft.setMessage("");
                setMatches({...error.matches, command, scope});
                return;
            }
            if (currentSlot !== slot && hasPickedMatch(currentSlot)) {
                // The input can be cleared only when this exact command is recoverable.
                try { checkMatchSlot(currentSlot); }
                catch (conflict) { return draft.clear("没有改动：" + conflict.message); }
                setText("");
            }
            draft.clear("没有改动：" + error.message);
        } finally {
            if (checkingRef.current === controller) { checkingRef.current = null; setChecking(false); setDirecting(""); }
        }
    };
    const preview = async (event) => {
        event.preventDefault();
        if (!ready || checking || draft.result || !text.trim()) return;
        const scope = draft.active.current;
        try {
            if ([...text].length > 500) throw Error("请输入1–500字的修改要求。");
            const command = savedTrimCommand(text) || savedMatchCommand(text);
            if (command) {
                if (!trialScope || !trial.active) throw Error("请先打开已保存的 A/B/A 三镜或长版方案。");
                return void checkMiddle(false, command);
            }
            if (/保留整段旁白/.test(text.replace(/\s+/g,""))) {
                throw Error("保留整段旁白仅限按镜号等长替换，例如“保留整段旁白，第2镜换成采集（等长）”。不支持缩短或按原画面名猜镜号。");
            }
            if (/保留开头旁白/.test(text)) throw Error("请指定 A/B/A 中镜，例如“保留开头旁白，第4镜缩短1秒”或“保留开头旁白，把第2镜换成采集并缩短1秒”。双镜等长须按从小到大指定两个不相邻的 A/B/A 中镜。双源单镜还可用「背包画面」代替镜号。每处只限一个词；指定最后一次时须同时缩短中镜。");
            if (manual && /候选\s*\d/.test(text)) throw Error("按内容换镜头需要使用已分析素材生成方案。");
            const data = await commandPreview(text.trim(), editing, follow);
            if (draft.active.current !== scope) return;
            if (data.reorderedClipIds) {
                const scopeIds = new Set(data.reorderedClipIds);
                if (locks.order || editing.editor.clips.some((shot, i) =>
                    (locks["clip:" + shot.clipId] || (i === 0 && locks.first))
                    && (scopeIds.has(shot.clipId) || data.clips[i]?.clipId !== shot.clipId))) {
                    throw Error("重排涉及受保护镜头或顺序，请缩小区间或先解除保护。");
                }
            }
            draft.preview(data, `将会：${data.changes.join("；")}（${data.beforeSeconds.toFixed(1)} → ${data.afterSeconds.toFixed(1)} 秒）`);
        } catch (error) { if (draft.active.current === scope) draft.clear(`没有改动：${error.message}`); }
    };
    const apply = () => {
        if (!ready || !draft.result || checking) return;
        if (pendingTrial) return void checkMiddle(true);
        const {data, epoch} = draft.result;
        if (data.proposal) editing.ops.applyProposal(data.proposal, epoch);
        else editing.ops.apply(data.clips, epoch, data.companions);
        draft.clear("已应用，可以预览检查，满意后导出或保存版本。");
        setText("");
    };
    const keepProgress = async () => {
        const active = () => stopped.scope === draft.active.current && !checkingRef.current;
        try {
            await updateMatch(slot, stopped, active, next => {
                if (!next.raw) return draft.setMessage(next.warning);
                setSlot(next);
                setText("");
                draft.clear("");
            }, "stopped");
        } catch (error) {
            if (active()) draft.setMessage(error.message);
        }
    };
    const discardMatch = async () => {
        const scope = draft.active.current, active = () => draft.active.current === scope;
        if (checkingRef.current) return;
        try {
            await updateMatch(slot, null, active, next => {
                setSlot(next);
                draft.clear("已取消本页换镜，时间轴没有变化。");
            });
        } catch (error) {
            if (active()) draft.clear("没有改动：" + error.message);
        }
    };
    const pauseMatch = () => {
        if (!checkingRef.current || draft.result || !hasPickedMatch(slot)) return;
        checkingRef.current.abort();
        checkingRef.current = null;
        setChecking(false);
        setText("");
        draft.clear("已停止预览，保留原候选供重新核对。时间轴没有变化。");
    };
    const stopDirector = () => {
        checkingRef.current?.abort();
        checkingRef.current = null;
        setChecking(false);
        setDirecting("");
        draft.clear("已停止等待，时间轴未改。已开始的本机推理可能仍会完成；同一句重试会复用已完成的选择。");
    };
    const directorCommand = trial?.active && editing.clips.length === 3 && !manual && savedMatchCommand(text);
    const cancel = () => pendingTrial?.command?.term ? discardMatch() : draft.clear("已取消，时间轴没有变化。");
    return html`<form class="dock assistant" onSubmit=${preview}>
        <strong>创作助手</strong>
        <input class="input" value=${text} disabled=${!ready || checking || !!pendingTrial} onInput=${(e) => setText(e.currentTarget.value)}
            title=${trialScope ? "已保存的 A/B/A 可输入：保留开头旁白，中间缩短1秒（或2秒）。多组请按成片编号指定，例如“保留开头旁白，第4镜缩短1秒”。" : ""}
            placeholder=${ready ? "一句话修改，例如：删掉第3个镜头、第2个镜头慢放、前5秒太慢" : "选中方案后可以用一句话修改镜头"} aria-label="一句话修改镜头" />
        ${pendingTrial && html`<label class="check"><input type="checkbox" disabled=${checking} checked=${confirmed}
            onChange=${e => setConfirmed(e.currentTarget.checked)} />${pendingTrial.retained ? "已核对原镜头和缩短时长" : pendingTrial.command?.wholeVoice ? "已核对整段旁白与等长替换" : pendingTrial.command?.secondTerm ? `已核对${pairLabel(pendingTrial.command)}等长替换` : pendingTrial.command?.trim && pendingTrial.command?.term ? "已核对替换镜头和缩短时长" : pendingTrial.command?.trim ? "已核对试剪缩短镜头" : "已核对试剪替换镜头"}</label>`}
        ${draft.result ? html`<button type="button" class="btn" disabled=${checking || (!!pendingTrial && !confirmed)} onClick=${apply}>应用</button><button type="button" class="btn ghost" disabled=${checking && !!pendingTrial?.command?.term} onClick=${cancel}>取消</button>`
            : html`<button class="btn ghost" disabled=${!ready || checking || !text.trim()}>预览改动</button>
                ${directorCommand?.flankTerm && !checking && html`
                    <button type="button" class="btn ghost" disabled=${!ready || trial.disabled || !slot || slot.raw !== null}
                        onClick=${() => checkMiddle(false, directorCommand, false, "text")}>本机导演试剪</button>
                    <button type="button" class="btn ghost" disabled=${!ready || trial.disabled || !slot || slot.raw !== null}
                        onClick=${() => checkMiddle(false, directorCommand, false, "vision")}>本机导演看图试剪</button>
                    <span class="hint">仅配置可信、不转发的本机离线模型。直连本机，不走代理。发送需求和已存描述，看图试剪另发候选中镜的一张采样帧。最多两轮，仍需原词核对。不用模型请点「预览改动」。</span>`}
                ${trialScope && html`<button type="button" class="btn ghost" disabled=${!ready || checking || !trial.active || !!text.trim()}
                    onClick=${() => checkMiddle()}>${editing.clips.length === 3 ? "用试剪预览第 2 镜" : "用试剪查找替换镜头"}</button>`}`}
        ${stopped && stopped.scope === draft.active.current && html`
            <button type="button" class="btn ghost" disabled=${checking} onClick=${keepProgress}>保存核对进度</button>`}
        ${!draft.result && matches && matches.scope === draft.active.current && html`
            <div class="match-choices" role="group" aria-label="选择要替换的原镜头">
                <strong>成片中有多个镜头符合「${matches.command.sourceTerm}」，请选择一镜再预览。</strong>
                <p class="hint">仅列出原画面描述，选定后再核对替换画面。尚未修改时间轴。</p>
                ${matches.options.map(row => html`<div class="actions-row" key=${row.ordinal}>
                    <button type="button" class="btn ghost" disabled=${!ready || checking || !!row.blocked}
                        onClick=${() => matches.scope === draft.active.current && checkMiddle(false,
                            {...matches.command,choice:{ordinal:row.ordinal,fingerprint:matches.fingerprint}})}>
                        选择第 ${row.ordinal} 镜</button>
                    <span>成片 ${row.span} 秒 · ${row.fact}</span>
                    ${row.blocked && html`<span class="hint">${row.blocked}</span>`}
                </div>`)}
                <button type="button" class="btn ghost" onClick=${() => setMatches(null)}>取消选择</button>
            </div>`}
        ${!draft.result && slot?.prior && !text.trim() && html`
            <span>旧版 ${slot.prior.jobId.slice(0,8)} 有未应用的换镜。带入后请核对本版镜号，再点「预览改动」重新找片。</span>
            <button type="button" class="btn ghost" disabled=${!ready || checking || trial.disabled}
                onClick=${bringForward}>带入旧版换镜要求</button>`}
        ${!draft.result && slot && slot.raw !== null && html`
            <span>${progress ? `上次核对了 ${progress.checkedShots}/3 镜，停在${progress.checkedShots === 3 ? "最晚候选" : "第 " + (progress.checkedShots + 1) + " 镜"}。仅保存原句和进度，须从头核对：「${progress.text}」。`
                : hasPickedMatch(slot) ? "本版已暂存候选，尚未完成预览。" : "本版有待核对换镜，尚未应用。"}${text.trim() ? "清空输入后可重新核对，也可先放弃记录。" :
                trial.disabled ? "请先回到已保存的原版本。" : ""}</span>
            <button type="button" class="btn ghost" disabled=${!ready || checking || !!text.trim() || trial.disabled}
                onClick=${() => checkMiddle(false, null, true)}>重新核对换镜预览</button>
            ${checking && hasPickedMatch(slot) && html`<button type="button" class="btn ghost" onClick=${pauseMatch}>暂停并保留候选</button>`}
            <button type="button" class="btn ghost" disabled=${checking} onClick=${discardMatch}>放弃换镜记录</button>`}
        ${checking && (directing ? html`<span role="status">${directing}</span>
            <button type="button" class="btn ghost" onClick=${stopDirector}>停止本机导演</button>`
            : html`<span>正在核对试剪与当前版本…</span>`)}
        ${draft.message && html`<span class="dock-msg" role="status">${draft.message}</span>`}
        <p class="hint">直接切换的区间可说「第2到第4个镜头倒序」或「第2到第4个镜头按时长从短到长」，同长保持原序。${manual ? "例如「删掉第3个镜头」或「第2个镜头慢放」。已保存且全部分析的 A/B/A 手选版可说「保留开头旁白，第2镜换成采集（等长）」。仅换一处，三镜需各有唯一的原片事件。" : "可以先换一个或多个镜头，例如「第2个镜头换成候选8，然后删掉第3个镜头」。候选编号在「替换这段画面」里查看。已保存的全分析 A/B/A 原速直切还可说「保留开头旁白，把第2镜换成采集并缩短1秒」。双源方案也可把「第2镜」换成「背包画面」。如需保留跨镜的本机配音，请用「保留整段旁白，第2镜换成采集（等长）」，只按镜号换一处或两处。已保存的全分析版也可按从小到大指定两个不相邻的 A/B/A 中镜，例如「保留开头旁白，第3镜换成采集，第5镜换成潜水（等长）」。只按原词匹配成片中的肯定描述，不猜同义词。多处命中时请点选，超过 6 镜请指定镜号。可缩短1秒或2秒，保留时长请改说「换成采集（等长）」。按镜号换一镜并缩短时也可说「换成最后一次成功并缩短2秒」，仅查本镜录像已核验的可用描述。已存三镜还可说「保留开头旁白，把失败和最后一次成功交叉剪在一起，第二段短两秒」，首尾两镜须各有失败的画面证据。"}</p>
    </form>`;
}

// P030: shorten shots so cuts land on the selected BGM's local beat estimate; preview first.
export function BeatSnap({editing, onPreview, blocked}) {
    const [busy, setBusy] = useState(false);
    const bgm = editing.audio?.mix?.bgm;
    const draft = useTimelinePreview(editing, [bgm?.trackId, bgm?.trackReceiptSha256, blocked], onPreview);
    if (!bgm || editing.status !== "ready") return null;
    const preview = async () => {
        if (blocked) return;
        const scope = draft.active.current;
        setBusy(true); draft.setMessage("正在本机分析配乐节拍…");
        try {
            const data = await client.api("/api/creation/beat-snap", {}, {body: {fps: editing.editor.fps, clips: editing.rows(), sources: editing.clips.map((c) => c.runId || ""), trackId: bgm.trackId, trackReceiptSha256: bgm.trackReceiptSha256}});
            if (draft.active.current !== scope) return;
            draft.preview(data, `约 ${data.bpm} BPM（本机估计，置信度 ${data.confidence}）。将会：${data.changes.join("；")}（${data.beforeSeconds.toFixed(1)} → ${data.afterSeconds.toFixed(1)} 秒）`);
        } catch (error) { if (draft.active.current === scope) draft.clear(`没有改动：${error.message}`); }
        finally { setBusy(false); }
    };
    const apply = () => { if (blocked) return; editing.ops.apply(draft.result.data.clips, draft.result.epoch); draft.clear("已应用：镜头只缩短不加长；预览检查后保存版本。"); };
    const cancel = () => draft.clear("已取消，时间轴没有变化。");
    return html`<div class="field beat-snap"><div class="k">按配乐节拍对齐剪辑点（本机，免费）</div>
        <p class="hint">只缩短镜头，让每次切换落在它之前最近的拍点（0.7 秒内）。节拍是本机估计，未人工核对。</p>
        <div class="actions-row">${draft.result ? html`<button type="button" class="btn" onClick=${apply}>应用</button><button type="button" class="btn ghost" onClick=${cancel}>取消</button>`
            : html`<button type="button" class="btn ghost" disabled=${busy || blocked} onClick=${preview}>${busy ? "分析中…" : "预览对齐节拍"}</button>`}</div>
        <p class="hint" role="status" aria-label="节拍对齐状态">${draft.message}</p>
    </div>`;
}

export function CommandDock({editing, locks, trial, onPreview, blocked, showingPreview, manual, onOverlayPreview = () => {}}) {
    const [mode, setMode] = useState("local");
    const [follow, setFollow] = useState({narration: false, overlays: false});
    usePrefill("mode", next => {
        if (blocked || showingPreview || (manual && next !== "local")) return false;
        setMode(next);
    });
    useLayoutEffect(() => setFollow({narration: false, overlays: false}), [editing.project, editing.base?.jobId, editing.base?.planId]);
    const followOption = (key, label) => html`<label class="check"><input type="checkbox" checked=${follow[key]}
        disabled=${blocked || showingPreview} onChange=${(e) => setFollow({...follow, [key]: e.currentTarget.checked})} />${label}</label>`;
    const hasNarration = !!editing.audio?.narration, hasOverlays = !!editing.overlays.length;
    return html`<div class="assistant-host">${!manual && html`<label class="assistant-mode">创作助手模式
        <select class="select" aria-label="创作助手模式" value=${mode} onChange=${(e) => { onPreview(null); onOverlayPreview(null); setMode(e.currentTarget.value); }}>
            <option value="local">本地指令（免费）</option><option value="ai">AI对话（预算内自动）</option><option value="ai-replacement">AI换镜头（预算内自动）</option><option value="ai-scoped-replacement">AI只换选中镜头（预算内自动）</option><option value="ai-insertion">AI插入镜头（预算内自动）</option>
            <option value="ai-mixed">AI组合剪辑（预算内自动）</option>
        </select></label>`}
        ${manual || mode === "local" ? html`<${LocalCommandDock} editing=${editing} trial=${trial} locks=${locks} blocked=${blocked} onPreview=${onPreview} follow=${follow} manual=${manual} />` : html`<${ReasoningDock} key=${mode} mode=${mode.slice(3) || "edit"} editing=${editing} onPreview=${onPreview} onOverlayPreview=${onOverlayPreview} follow=${follow} />`}
        ${mode !== "ai-scoped-replacement" && editing.status === "ready" && (hasNarration || hasOverlays) && html`<div class="actions-row assistant-follow">
            ${hasNarration && followOption("narration", "旁白随原镜移动")}
            ${hasOverlays && followOption("overlays", "图层随原镜移动")}
            <span class="hint">按起点对应的原画面定位，时长保留。默认使用原时间。</span>
        </div>`}
    </div>`;
}
