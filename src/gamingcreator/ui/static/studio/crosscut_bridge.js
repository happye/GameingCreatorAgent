// Read-only, same-duration middle-shot proposal for a unique A/B/A window of a saved edit.
import * as client from "./api.js";
import {recheckTrial} from "./crosscut.js";
import {checkTrial} from "./crosscut_drafts.js";

const digest = value => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
const equal = (left, right) => left === right || !!left && !!right
    && typeof left === "object" && typeof right === "object"
    && Array.isArray(left) === Array.isArray(right)
    && Object.keys(left).length === Object.keys(right).length
    && Object.keys(left).every(key => Object.hasOwn(right, key) && equal(left[key], right[key]));
const sameSource = (row, clip) => row.runId === clip.runId && row.sourceSha256 === clip.sourceSha256;
const manualPick = row => row.sourceMode === "manual" && !Object.hasOwn(row, "eventId")
    && row.scriptDraft === "" && Array.isArray(row.evidenceIds) && !row.evidenceIds.length;
const sameEndpoint = (row, shot, manual = false) => sameSource(row, shot.clip)
    && (row.sourceMode === "manual" ? manual && manualPick(row) : row.eventId && row.eventId === shot.eventId)
    && row.startUs === shot.clip.startUs && row.endUs === shot.clip.endUs
    && row.startUs <= shot.frameUs && shot.frameUs < row.endUs;
const seconds = us => (us / 1e6).toFixed(3);

function requireEditable(editing, context, locks) {
    const {base, clips, editor} = editing;
    if (context.planWorkId != null && context.workId !== context.planWorkId) {
        throw Error("当前作品与已保存的方案不一致。");
    }
    if (!context.active || editing.status !== "ready" || clips.length < 3) {
        throw Error("请先打开至少三镜的已保存方案。");
    }
    if (base.planId === "manual" && !clips.every(clip => context.runs.some(run =>
        run.completedEligible && run.id === clip.runId && run.sourceSha256 === clip.sourceSha256))) {
        throw Error("手动试剪换镜需要所有录像都已完成分析且可用。");
    }
    if (context.disabled || editing.dirty) throw Error("请先完成当前操作并回到已保存的方案。");
    if (editor.parentJobId !== base.jobId || editor.planId !== base.planId || !digest(editor.expectedParentReceiptSha256)) {
        throw Error("无法核对已保存的父版本或回执。");
    }
    if (!context.game || context.game !== context.planGame) {
        throw Error("项目与方案的游戏名不同，不能套用试剪。");
    }
    if (editing.insertions?.length || Object.keys(editing.replacements || {}).length) {
        throw Error("请先保存已有的插入或换镜操作。");
    }
    if (clips.length === 3) requireWindow(editing, locks, 1);
}

export function requireWindow(editing, locks, index) {
    const {editor, clips} = editing;
    const target = clips[index].clipId;
    if (locks["clip:" + target] || editor.versionProtection?.includes("clip:" + target)) {
        throw Error(`第 ${index + 1} 镜受保护，请先明确解除并另存版本。`);
    }
    if (editing.subtitleOverrides.some(row => row.clipId === target)) {
        throw Error(`第 ${index + 1} 镜有手写或隐藏字幕，请先核对字幕后另存。`);
    }
    if (clips.slice(index - 1, index + 2).some(row => row.speed.numerator !== row.speed.denominator)
        || [clips[index], clips[index + 1]].some(row => row.transitionIn.type !== "cut" || row.transitionIn.frames)) {
        throw Error("试剪窗口须为原速，替换镜头前后须直接切换。");
    }
}

// Never use a lock or a preferred position to break a tie between matching windows.
export function trialWindow(clips, shots, manual = false) {
    const middle = shots[1], indices = [];
    let endpoints = false;
    for (let i = 1; i + 1 < clips.length; i++) {
        if (!sameEndpoint(clips[i - 1], shots[0], manual) || !sameEndpoint(clips[i + 1], shots[2], manual)) continue;
        endpoints = true;
        const current = clips[i];
        const different = current.sourceMode === "manual" ? manual && manualPick(current)
            : current.eventId && current.eventId !== middle.eventId;
        if (sameSource(current, middle.clip) && different
            && (!manual || current.endUs <= middle.clip.startUs || middle.clip.endUs <= current.startUs)
            && current.endUs - current.startUs === middle.clip.endUs - middle.clip.startUs) indices.push(i);
    }
    if (!endpoints) throw Error("试剪首尾镜头和当前版本的录像、事件或区间不一致。");
    if (!indices.length) throw Error("中间镜头须为同一录像中另一事件，且时长不变。");
    if (indices.length !== 1) throw Error("存在多个符合条件的试剪位置，不能唯一确定要替换的镜头。");
    return indices[0];
}

export function middleCandidate(clips, shots, manifest, manual = false) {
    const index = trialWindow(clips, shots, manual);
    const middle = shots[1];
    if (!digest(manifest.candidateManifestSha256)
        || !clips.every(row => manifest.sourceRunIds.includes(row.runId))) {
        throw Error("试剪录像不在本方案的候选清单中。");
    }
    const options = manifest.candidates.filter(row => sameSource(row, middle.clip)
        && row.eventId === middle.eventId && row.startUs <= middle.clip.startUs && row.endUs >= middle.clip.endUs);
    if (options.length !== 1 || !digest(options[0].candidateId)) {
        throw Error("当前候选清单不能唯一覆盖试剪的原区间，不会从片头重新截取。");
    }
    if (manual) {
        if (!middle.frameId || !options[0].evidenceIds?.includes(middle.frameId)) {
            throw Error("候选与试剪核对的画面采样帧不一致。");
        }
        const current = clips[index];
        const previous = manifest.candidates.filter(row => sameSource(row, current)
            && row.startUs <= current.startUs && current.endUs <= row.endUs
            && (manualPick(current) || current.eventId === row.eventId));
        if (previous.length !== 1 || previous[0].eventId === middle.eventId) {
            throw Error("原中镜须完整落在唯一的已分析区间，新镜头须匹配另一段。");
        }
    }
    return options[0];
}

export function checkProjection(request, proposal, shots, originals = request.clips, index = 1) {
    // Request rows intentionally omit sources. Compare the full saved rows outside the
    // trial window so an unrelated event cannot change while retaining clock and id.
    const matches = (row, i) => {
        const source = originals[i], clock = request.clips[i];
        const position = i - index + 1;
        const handpicked = request.planId === "manual" && i !== index && manualPick(source);
        if (handpicked && !manualPick(row)) return false;
        if (request.planId === "manual" && i === index
            && (!shots[1].frameId || !row.evidenceIds?.includes(shots[1].frameId))) return false;
        const same = position >= 0 && position < 3 ? sameEndpoint(row, shots[position], handpicked)
            : sameSource(row, source) && row.eventId === source.eventId
                && row.startUs === source.startUs && row.endUs === source.endUs;
        // A replacement candidate has no output clock: applyProposal inherits the
        // saved clock. Do not let a returned value overwrite it on any shot.
        const clocksMatch = ["outputStartFrame", "outputFrames"].every(key =>
            (i === index && !Object.hasOwn(row, key)) || source[key] === row[key]);
        return same && clocksMatch && source.clipId === row.clipId && clock.clipId === row.clipId
            && clock.startUs === row.startUs && clock.endUs === row.endUs
            && equal(source.speed, row.speed) && equal(source.transitionIn, row.transitionIn)
            && equal(clock.speed, row.speed) && equal(clock.transitionIn, row.transitionIn);
    };
    if (proposal.candidateManifestSha256 !== request.candidateManifestSha256
        || !equal(proposal.replacements, request.replacements)
        || !equal(proposal.insertions, request.insertions)
        || !equal(proposal.subtitleOverrides, request.subtitleOverrides)
        || !equal(proposal.audioMix, request.audioMix) || !equal(proposal.narration, request.narration)
        || !equal(proposal.overlays, request.overlays)
        || proposal.clips.length !== originals.length || request.clips.length !== originals.length
        || !proposal.clips.every(matches)) {
        throw Error("核对时发现镜头、字幕、旁白、混音或图层改变，未应用。");
    }
}

export async function trialReplacement(editing, context, locks, revisionFields, signal, expected = null) {
    requireEditable(editing, context, locks);
    // Public job summaries may not carry workId. Resolve the actual parent, not the
    // currently selected listing filter, through the same check used to open a work.
    for (const jobId of new Set([editing.base.jobId, context.planJobId])) {
        if (!jobId) throw Error("原始方案不可用，请重新打开作品。");
        const scope = await client.api("/api/creation/work-scope", {projectId: editing.project, jobId}, {signal});
        if (scope.workId !== context.workId) throw Error("当前作品与已保存的父版本不一致。");
    }
    const {slot, shots, skipped} = await recheckTrial(editing.project, context.game, context.runs, signal);
    if (expected && expected.raw !== slot.raw) throw Error("试剪草稿已变化，请重新预览。");
    const {base, editor, clips} = editing;
    const manual = base.planId === "manual";
    const index = trialWindow(clips, shots, manual);
    requireWindow(editing, locks, index);
    const targetClipId = clips[index].clipId;
    const path = "/api/creation/jobs/" + encodeURIComponent(base.jobId) + "/candidates";
    const manifest = await client.api(path, {planId: base.planId}, {signal});
    const candidate = middleCandidate(clips, shots, manifest, manual);
    const hash = manifest.candidateManifestSha256;
    if ((editor.candidateManifestSha256 && editor.candidateManifestSha256 !== hash)
        || (expected && expected.manifest !== hash)) throw Error("本版候选清单已变化，请重开方案。");
    const trial = {raw: slot.raw, manifest: hash, targetClipId, index, parent: base.jobId,
        receipt: editor.expectedParentReceiptSha256, plan: base.planId, candidate: candidate.candidateId};
    if (expected && !equal(expected, trial)) throw Error("试剪位置、候选或已保存版本已变化，请重新预览。");
    const shot = shots[1];
    const request = {
        projectId: editing.project,
        ...revisionFields({...editing, clips: clips.with(index, {...clips[index], ...shot.clip}),
            candidateManifestSha256: hash, replacements: {[targetClipId]: candidate.candidateId}}),
    };
    const proposal = await client.api("/api/creation/draft-restore-preview", {}, {body: request, signal});
    signal.throwIfAborted();
    const conflict = checkTrial(slot);
    if (conflict) throw Error(conflict);
    checkProjection(request, proposal, shots, clips, index);
    const label = `${shot.name} · ${seconds(shot.clip.startUs)}–${seconds(shot.clip.endUs)} 秒 · ${shot.fact}`;
    const review = (shot.order ? "仅为已有证据中的" + shot.order + "匹配。" : "")
        + (skipped ? "原试剪跳过了未核对的采样帧。" : "");
    return {clips: proposal.clips, proposal, trial,
        detail: `将会：只替换第 ${index + 1} 镜为 ${label}。其余镜头、时长、旁白与图层不动，请回看声画是否匹配。${review}`};
}
