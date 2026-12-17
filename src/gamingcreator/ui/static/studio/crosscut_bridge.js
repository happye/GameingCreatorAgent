// Read-only proposals for one verified A/B/A window of a saved edit.
import * as client from "./api.js";
import {candidates, FrameDecodeError, orderedEvents, recheckTrial, verifyFrame} from "./crosscut.js";
import {payloadHash} from "./clip_drafts.js";
import {supportedFact} from "./time-location.js";
import {editTimeline} from "./preview.js";
import {checkTrial, identity} from "./crosscut_drafts.js";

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

function requireEditable(editing, context, locks, locating = false) {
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
    if (clips.length === 3 && !locating) requireWindow(editing, locks, 1);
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
export function trialWindow(clips, shots, manual = false, trim = 0) {
    if (![0,1,2].includes(trim) || (manual && trim)) throw Error("当前试剪不支持该缩短时长。");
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
            && current.endUs - current.startUs - trim * 1e6 === middle.clip.endUs - middle.clip.startUs) indices.push(i);
    }
    if (!endpoints) throw Error("试剪首尾镜头和当前版本的录像、事件或区间不一致。");
    if (!indices.length) throw Error(trim ? "中间镜头的事件或缩短时长不符。" : "中间镜头须为同一录像中另一事件，且时长不变。");
    if (indices.length !== 1) throw Error("存在多个符合条件的试剪位置，不能唯一确定要替换的镜头。");
    return indices[0];
}

export function middleCandidate(clips, shots, manifest, manual = false, trim = 0) {
    const index = trialWindow(clips, shots, manual, trim);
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

async function checkSavedWork(editing, context, signal) {
    // Public job summaries may not carry workId. Resolve the actual parent, not the
    // currently selected listing filter, through the same check used to open a work.
    for (const jobId of new Set([editing.base.jobId, context.planJobId])) {
        if (!jobId) throw Error("原始方案不可用，请重新打开作品。");
        const scope = await client.api("/api/creation/work-scope", {projectId: editing.project, jobId}, {signal});
        if (scope.workId !== context.workId) throw Error("当前作品与已保存的父版本不一致。");
    }
}

export async function trialReplacement(editing, context, locks, revisionFields, signal, expected = null) {
    requireEditable(editing, context, locks);
    await checkSavedWork(editing, context, signal);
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
    const proposal = await projectSwap(editing, revisionFields, signal, shots, index, candidate, hash);
    const conflict = checkTrial(slot);
    if (conflict) throw Error(conflict);
    const shot = shots[1];
    const label = `${shot.name} · ${seconds(shot.clip.startUs)}–${seconds(shot.clip.endUs)} 秒 · ${shot.fact}`;
    const review = (shot.order ? "仅为已有证据中的" + shot.order + "匹配。" : "")
        + (skipped ? "原试剪跳过了未核对的采样帧。" : "");
    return {clips: proposal.clips, proposal, trial,
        detail: `将会：只替换第 ${index + 1} 镜为 ${label}。其余镜头、时长、旁白与图层不动，请回看声画是否匹配。${review}`};
}

async function projectSwap(editing, revisionFields, signal, shots, index, candidate, hash, other = null) {
    const swaps = [{index, shots, candidate}];
    if (other) swaps.push(other);
    const clips = editing.clips.slice(), replacements = {}, bounds = {...editing.bounds};
    const expected = editing.clips.slice();
    for (const {index:i, shots:group, candidate:pick} of swaps) {
        const {clipId, speed, transitionIn} = clips[i];
        clips[i] = {...clips[i], ...group[1].clip};
        replacements[clipId] = pick.candidateId;
        bounds[clipId] = {startUs:pick.startUs,endUs:pick.endUs};
        expected[i] = {...pick,clipId,speed,transitionIn,startUs:clips[i].startUs,endUs:clips[i].endUs};
    }
    const request = {projectId:editing.project, ...revisionFields({...editing, clips,
        candidateManifestSha256:hash, replacements})};
    const proposal = await client.api("/api/creation/draft-restore-preview", {}, {body:request,signal});
    signal.throwIfAborted();
    // For each window, only the independently predicted *other* target is
    // substituted into the saved rows. Never trust an echoed projection.
    for (const swap of swaps) {
        const originals = other ? expected.with(swap.index, editing.clips[swap.index]) : editing.clips;
        checkProjection(request, proposal, swap.shots, originals, swap.index);
    }
    if (other && (!equal(proposal.narrationAsset,editing.audio.asset)
        || !equal(proposal.bounds,bounds) || !equal(proposal.clips,expected))) {
        throw Error("双镜来源、取材范围或旁白发生额外变化，未应用。");
    }
    return proposal;
}

// A saved trial can outlive its original browser slot. A trim must stay on
// the saved event, not replay a replacement or silently select a new match.
export function savedTrialIndex(clips, ordinal) {
    const indices = [];
    for (let i = 1; i + 1 < clips.length; i++) {
        const [a, b, c] = clips.slice(i - 1, i + 2);
        if (sameSource(a, c) && a.runId !== b.runId && a.sourceSha256 !== b.sourceSha256) indices.push(i);
    }
    if (ordinal === undefined && indices.length !== 1) {
        if (!indices.length) throw Error("找不到来自两段不同录像的 A/B/A 镜头。");
        throw Error("不能唯一确定中间镜。请按成片编号指定，例如“保留开头旁白，第4镜缩短1秒”。");
    }
    if (ordinal !== undefined && (!Number.isSafeInteger(ordinal) || !indices.includes(ordinal - 1))) {
        throw Error("指定镜号不是成片中的 A/B/A 中镜，请核对编号和前后录像。");
    }
    const i = ordinal === undefined ? indices[0] : ordinal - 1;
    if (clips[i - 1].endUs > clips[i + 1].startUs) throw Error("试剪首尾须按原片先后排列且不重叠。");
    return i;
}

function savedCandidate(clip, manifest) {
    const selected = manifest.candidates.filter(row => sameSource(row, clip)
        && row.startUs <= clip.startUs && clip.endUs <= row.endUs
        && (manualPick(clip) || clip.eventId && row.eventId === clip.eventId));
    if (selected.length !== 1 || !digest(selected[0].candidateId)) {
        throw Error("保存的镜头无法匹配唯一的已分析事件，请回看原片。");
    }
    return selected[0];
}

async function inspectOnce(project, run, views, signal) {
    if (!views.has(run.id)) {
        const inspection = await client.inspect(project, run.id, signal, false);
        if (!client.matchesInspection(inspection, project, run)) throw Error("原片身份已变化。");
        views.set(run.id, inspection);
    }
    return views.get(run.id);
}

// Establish uniqueness on the saved timeline *before* filtering by locks,
// replayability, transitions, length or replacement availability. A tag or
// an unused candidate is never evidence of what the user meant to remove.
async function locateSavedFact(editing, context, views, signal, term) {
    const runs = new Set(editing.clips.map(clip => clip.runId));
    if (runs.size !== 2) throw Error("按原画面定位只支持两段录像的已保存方案，请指定镜号。");
    const events = new Map();
    for (const id of runs) {
        const run = context.runs.find(item => item.id === id);
        const view = await inspectOnce(editing.project, run, views, signal);
        const index = new Map(view.timeline.map(event => [event.eventId, event]));
        if (index.size !== view.timeline.length) throw Error("原片事件身份重复，请先核对素材。");
        events.set(id, index);
    }
    const hits = [];
    for (const [index, clip] of editing.clips.entries()) {
        const event = events.get(clip.runId).get(clip.eventId);
        if (!event || event.startUs > clip.startUs || event.endUs < clip.endUs) {
            throw Error("原镜头的事件或取材区间不完整，不能按画面定位。");
        }
        if (event.modality === "audio") continue;
        const fact = supportedFact({...event, mechanicTags:[]}, term);
        if (!fact) continue;
        if (supportedFact(event, term, true) !== fact) throw Error("原画面描述相互矛盾，请按成片镜号指定。");
        if (event.uncertainty) throw Error("原画面的描述不确定，请按成片镜号指定。");
        const {runId, sourceSha256, eventId, startUs, endUs} = clip;
        hits.push({ordinal:index + 1, fact, runId, sourceSha256, eventId, startUs, endUs});
    }
    if (!hits.length) throw Error("当前成片中没有肯定描述该画面的镜头，请核对原片或指定镜号。");
    if (hits.length > 6) throw Error("多个镜头符合原画面描述，超过 6 镜，请改用成片镜号指定。");
    return hits;
}

async function verifySavedClip(editing, context, clip, manifest, signal, views, fingerprint, flankTerm) {
    const run = context.runs.find(item => item.id === clip.runId && item.sourceSha256 === clip.sourceSha256);
    if (!run?.completedEligible || !run.sourceClock ||
        !globalThis.SourceClock.intervalReplayable(run.sourceClock, clip.startUs, clip.endUs)) {
        throw Error("这组试剪需要完整分析，并且原片区间可回放。");
    }
    const candidate = savedCandidate(clip, manifest);
    const view = await inspectOnce(editing.project, run, views, signal);
    const event = view.timeline.find(item => item.eventId === candidate.eventId);
    if (!event || event.modality === "audio" || event.startUs !== candidate.startUs || event.endUs !== candidate.endUs) {
        throw Error("事件与候选原区间不一致。");
    }
    const fact = flankTerm && supportedFact(event, flankTerm, true);
    const label = flankTerm ? `第 ${editing.clips.indexOf(clip) + 1} 镜` : "";
    if (flankTerm && !fact) throw Error(`${label}缺少明确的「${flankTerm}」画面描述，不能保留首尾交叉剪。`);
    const frame = view.evidence.find(item => item.kind === "image" && Number.isSafeInteger(item.startUs)
        && item.startUs >= clip.startUs && item.startUs < clip.endUs && item.id
        && event.evidenceIds?.includes(item.id) && candidate.evidenceIds?.includes(item.id)
        && (manualPick(clip) || clip.evidenceIds?.includes(item.id)));
    if (!frame) throw Error(label + "原区间缺少可复核的画面采样帧。");
    const frameSha256 = await verifyFrame({thumb: client.evidenceUrl(editing.project, run.id, frame.id)}, signal, fingerprint);
    return {clipId:clip.clipId, candidate:candidate.candidateId, eventId:event.eventId, ...(fact ? {fact} : {}),
        frameId:frame.id, frameUs:frame.startUs, ...(frameSha256 ? {frameSha256} : {})};
}

async function evidenceStep(checked, task) {
    try { return await task; }
    catch (error) { error.checkedShots = checked; throw error; }
}

async function windowEvidence(editing, context, index, manifest, signal, views, verified, command) {
    const proof = [];
    for (const clip of editing.clips.slice(index - 1, index + 2)) {
        proof.push(verified.get(clip) ?? await evidenceStep(proof.length,
            verifySavedClip(editing, context, clip, manifest, signal, views, !!command.term,
                clip === editing.clips[index] ? undefined : command.flankTerm)));
    }
    if (proof[0].eventId === proof[2].eventId) throw Error("首尾不能使用同一事件。");
    return proof;
}

function trimmedLength(clip, trim, fps) {
    const length = clip.endUs - clip.startUs - trim * 1000000;
    if (![1,2].includes(trim) || !Number.isSafeInteger(fps) || fps < 1 || length < 500000) {
        throw Error("缩短后不足半秒，请改用较短的裁切时长。");
    }
    return length;
}

export function retainedRange(clip, frameUs, trim, fps) {
    const length = trimmedLength(clip, trim, fps);
    // Prefer a simple tail cut. If it drops the only verified frame, move the
    // kept range in whole frames, still entirely within the saved shot.
    const lastShift = trim * fps;
    const shift = frameUs < clip.startUs + length ? 0 :
        Math.min(lastShift, Math.max(0, Math.round((frameUs - clip.startUs - length / 2) * fps / 1e6)));
    const startUs = clip.startUs + Math.floor(shift * 1000000 / fps), endUs = startUs + length;
    if (!(clip.startUs <= startUs && startUs <= frameUs && frameUs < endUs && endUs <= clip.endUs)) {
        throw Error("缩短后无法保留已核对的采样帧。");
    }
    return {...clip, startUs, endUs};
}

function preserveIntro(editing, index, keepVoice, before) {
    const {narration, asset, mix} = editing.audio;
    const boundary = before[index].outStartFrame;
    if (editing.overlays.some(layer => layer.endFrame > boundary)
        || mix.sourceEnvelope?.some(point => point.frame >= boundary)) {
        throw Error("中镜或后续镜头有定位图层或音量关键帧，请先核对其时机，不能自动移位。");
    }
    if (!narration && !keepVoice) return "此版没有旁白。";
    if (!narration || !asset || narration.assetJobId !== asset.assetJobId
        || narration.receiptSha256 !== asset.receiptSha256 || !digest(asset.receiptSha256)
        || ![asset.sampleCount, asset.sampleRate].every(n => Number.isSafeInteger(n) && n > 0)) {
        throw Error("本版没有已核对的开头旁白，请先选用原录音并另存。");
    }
    const start = narration.startFrame, fps = editing.editor.fps;
    if (!Number.isSafeInteger(start) || start < 0 || start >= before[1].outStartFrame
        || BigInt(asset.sampleCount) * BigInt(fps) > BigInt(boundary - start) * BigInt(asset.sampleRate)) {
        throw Error("旁白未从首镜开始或延伸至中镜，无法按要求保留开头旁白。");
    }
    return `保留开头旁白 ${(start / fps).toFixed(3)}–${(start / fps + asset.sampleCount / asset.sampleRate).toFixed(3)} 秒，录音与音量不变。`;
}

export function checkTrimProjection(editing, request, proposal, index, trim) {
    const {clips, editor, audio} = editing;
    if (!["candidateManifestSha256","replacements","insertions","subtitleOverrides","audioMix","narration","overlays"]
        .every(key => equal(proposal[key], request[key])) || !equal(proposal.narrationAsset, audio.asset)
        || proposal.clips.length !== clips.length || !equal(proposal.bounds, editing.bounds)
        || !proposal.clips.every((row,i) => equal(row, {...clips[i], ...request.clips[i]}))) {
        throw Error("核对时发现来源、原版时钟、字幕、旁白、混音或图层改变，未应用。");
    }
    checkDurationDelta(clips, proposal.clips, editor.fps, index, trim);
}

function checkDurationDelta(clips, proposed, fps, index, trim) {
    // The restore endpoint returns parent clocks, not the newly rendered
    // clock. Recompute exactly as the preview player will, then check the delta.
    const after = editTimeline(proposed, fps);
    const frames = trim * fps;
    if (!after.every((row, i) => row.outStartFrame === clips[i].outputStartFrame - (i > index ? frames : 0)
        && row.outFrames === clips[i].outputFrames - (i === index ? frames : 0))) {
        throw Error("输出时钟与期望的缩短时长不一致，未应用。");
    }
}

async function savedManifest(editing, signal) {
    const {base, editor, clips} = editing;
    const manifest = await client.api("/api/creation/jobs/" + encodeURIComponent(base.jobId) + "/candidates",
        {planId: base.planId}, {signal});
    const hash = manifest.candidateManifestSha256;
    if (!digest(hash) || (editor.candidateManifestSha256 && editor.candidateManifestSha256 !== hash)
        || !clips.every(clip => manifest.sourceRunIds.includes(clip.runId))) throw Error("候选清单与当前方案不符。");
    return manifest;
}

// Show every positive hit, including protected and non-middle shots. Decisions
// depend on the complete list, not just the row that happens to be eligible.
// Never choose on the user's behalf, even when just one button is enabled.
async function resolveHit(hits, editing, context, locks, signal, views, manifest, before, verified, command) {
    const {choice, sourceTerm, term, trim} = command;
    const {clips, base, editor} = editing;
    const stale = "原镜头列表、保护、版本或候选已变化，请重新预览并选择。";
    if (hits.length === 1) {
        if (choice) throw Error(stale);
        return hits[0];
    }
    const options = [];
    for (const {ordinal, fact} of hits) {
        const index = ordinal - 1, clip = clips[index], row = before[index];
        if (savedCandidate(clip, manifest).uncertainty) throw Error("原画面候选尚不确定，请先回看。");
        // Missing evidence is not a reason to hide a competing hit.
        verified.set(clip, await verifySavedClip(editing, context, clip, manifest, signal, views, true));
        let blocked = "";
        try {
            savedTrialIndex(clips, ordinal);
            requireWindow(editing, locks, index);
            preserveIntro(editing, index, true, before);
            if (trim) trimmedLength(clip, trim, editor.fps);
        } catch (error) {
            blocked = error.message;
        }
        const span = seconds(row.outStartUs) + "–" + seconds(row.outStartUs + row.outDurUs);
        options.push({ordinal, span, fact, blocked});
    }
    // The manifest binds the candidates. Also bind the inspected observations,
    // order and frame times used to look up the replacement, which come from
    // separate reads. Neither this material nor the choices persist as text.
    const observations = Array.from(views, ([id, view]) => [id,
        view.timeline.map(e => [e.eventId, e.startUs, e.endUs, e.modality, e.uncertainty,
            e.displayFacts || e.observableFacts, e.evidenceIds]),
        view.evidence.filter(e => e.kind === "image").map(e => [e.id, e.startUs])]);
    const fingerprint = await payloadHash([editing.project, context.workId, base.jobId, base.planId,
        editor.expectedParentReceiptSha256, editor.fps, manifest.candidateManifestSha256,
        manifest.candidates.map(c => [c.candidateId,c.runId,c.sourceSha256,c.eventId,c.startUs,c.endUs,
            c.evidenceIds,c.uncertainty]), sourceTerm, term, trim, hits, options, observations,
        Array.from(verified.values()), Object.keys(locks).filter(key => locks[key]).sort(),
        editor.versionProtection, clips.map(c => [c.clipId,c.runId,c.eventId,c.sourceSha256,c.startUs,c.endUs,
            c.speed.numerator,c.speed.denominator,c.transitionIn.type,c.transitionIn.frames])]);
    signal.throwIfAborted();
    if (!choice) throw Object.assign(Error("多个镜头符合原画面描述，请选一镜再核对替换画面。"),
        {matches:{options, fingerprint}});
    const row = options.find(item => item.ordinal === choice.ordinal);
    if (choice.fingerprint !== fingerprint || !row) throw Error(stale);
    if (row.blocked) throw Error(row.blocked);
    return hits.find(hit => hit.ordinal === row.ordinal);
}

// Full narration is a separate, equal-length-only contract. A signed replay
// re-reads the actual local recording, never just the cached duration.
async function matchVoice(editing, command, index, before, signal) {
    if (!command.wholeVoice) return {voice:preserveIntro(editing, index, command.keepVoice, before)};
    const {editor, clips, audio, overlays, subtitleOverrides} = editing;
    const {asset, narration, mix} = audio;
    if (command.wholeVoice !== true || !command.keepVoice || !command.term || command.trim
        || command.sourceTerm || !command.ordinal || editing.base.planId === "manual"
        || clips.some(c => c.speed.numerator !== c.speed.denominator
            || c.transitionIn.type !== "cut" || c.transitionIn.frames !== 0)) {
        throw Error("整段旁白只支持已分析方案的原速直切、按镜号等长换镜。");
    }
    if (!narration || !asset || !equal(asset, editor.narrationAsset) || !equal(narration, editor.narration)
        || !equal(mix, editor.audioMix) || !equal(subtitleOverrides, editor.subtitleOverrides)
        || !equal(overlays, editor.overlays?.items || []) || narration.assetJobId !== asset.assetJobId
        || narration.receiptSha256 !== asset.receiptSha256 || !digest(asset.receiptSha256)
        || ![asset.sampleCount, asset.sampleRate, editor.fps].every(v => Number.isSafeInteger(v) && v > 0)) {
        throw Error("整段旁白须有本版已保存的本机配音、混音、图层与字幕。");
    }
    const start = narration.startFrame, last = before.at(-1), end = last.outStartFrame + last.outFrames;
    if (!Number.isSafeInteger(start) || start < 0 || !Number.isSafeInteger(end)
        || BigInt(start) * BigInt(asset.sampleRate) + BigInt(asset.sampleCount) * BigInt(editor.fps)
            > BigInt(end) * BigInt(asset.sampleRate)) throw Error("本版不能完整容纳整段旁白。");
    const timing = await client.api(`/api/creation/jobs/${asset.assetJobId}/narration-timing`,
        {project:editing.project,receipt:asset.receiptSha256}, {signal});
    let sample = 0;
    if (timing.projectId !== editing.project || timing.assetJobId !== asset.assetJobId
        || timing.receiptSha256 !== asset.receiptSha256 || timing.sampleCount !== asset.sampleCount
        || timing.sampleRate !== asset.sampleRate || !Array.isArray(timing.spans)
        || timing.spans.map(s => s.text).join("") !== asset.text
        || timing.spans.filter(s => s.text.trim()).length !== asset.captionCueCount) {
        throw Error("无法核对本机整段旁白的文本或逐句时间。");
    }
    for (const span of timing.spans) {
        if (span.startSample !== sample || !Number.isSafeInteger(span.endSample) || span.endSample <= sample) {
            throw Error("整段旁白缺少连续的逐句时间。");
        }
        sample = span.endSample;
    }
    if (sample !== asset.sampleCount) throw Error("旁白时间未覆盖整段录音。");
    const voiceSnapshot = await payloadHash([timing, narration, mix, overlays, subtitleOverrides]);
    return {voiceSnapshot, voice:`保留整段旁白（${asset.captionCueCount} 句），字幕、图层与混音设置不变。换镜会更换原声，请回看画面与台词是否相符。`};
}

function checkSourceDialogue(view, old, pick) {
    if (!Array.isArray(view.transcripts) || view.transcripts.some(s =>
        !Number.isSafeInteger(s.startUs) || !Number.isSafeInteger(s.endUs) || s.startUs >= s.endUs
        || [old, pick].some(c => c.startUs < s.endUs && s.startUs < c.endUs))) {
        throw Error("换入或换出区间含原片对白，无法保证字幕不变。请手动核对。");
    }
}

async function savedWindow(editing, context, locks, signal, command) {
    requireEditable(editing, context, locks, !!command.sourceTerm);
    const {clips, editor, base} = editing;
    const {second} = command;
    if (command.flankTerm && clips.length !== 3) throw Error("交叉剪只支持已保存的 A/B/A 三镜。长版请指定中镜编号。");
    if (command.term && base.planId === "manual") {
        if (!command.ordinal || command.trim || command.wholeVoice) {
            throw Error("手选版按词换镜只支持明确镜号、保留开头旁白并等长替换一处中镜。");
        }
    } else if (command.term && !clips.every(clip => clip.eventId &&
        context.runs.some(run => run.id === clip.runId && run.sourceSha256 === clip.sourceSha256 && run.completedEligible))) {
        throw Error("按描述换镜需要全程已分析的方案。");
    }
    const views = new Map(), verified = new Map();
    const before = editTimeline(clips, editor.fps);
    let original = null, manifest;
    if (command.sourceTerm) {
        await checkSavedWork(editing, context, signal);
        const hits = await locateSavedFact(editing, context, views, signal, command.sourceTerm);
        if (hits.length > 1) manifest = await savedManifest(editing, signal);
        original = await resolveHit(hits, editing, context, locks, signal, views, manifest, before, verified, command);
    }
    const index = savedTrialIndex(clips, original?.ordinal ?? command.ordinal);
    if (second && index !== 1) throw Error("试剪中镜不是成片第二镜，请明确说“中间缩短”。");
    requireWindow(editing, locks, index);
    const {voice, voiceSnapshot} = await matchVoice(editing, command, index, before, signal);
    if (!original) await checkSavedWork(editing, context, signal);
    manifest ??= await savedManifest(editing, signal);
    const hash = manifest.candidateManifestSha256;
    if (original && savedCandidate(clips[index], manifest).uncertainty) {
        throw Error("原画面候选尚不确定，请先回看。");
    }
    const proof = await windowEvidence(editing, context, index, manifest, signal, views, verified, command);
    return {index, before, voice, voiceSnapshot, manifest, hash, proof, views, original};
}

async function projectTrim(editing, revisionFields, signal, run, index, next, trim) {
    if (!globalThis.SourceClock.intervalReplayable(run.sourceClock, next.startUs, next.endUs)) {
        throw Error("保留的原片区间无法回放。");
    }
    const request = {projectId:editing.project, candidateManifestSha256:null, replacements:[],
        ...revisionFields({...editing,clips:editing.clips.with(index,next)})};
    const proposal = await client.api("/api/creation/draft-restore-preview", {}, {body:request,signal});
    signal.throwIfAborted();
    checkTrimProjection(editing, request, proposal, index, trim);
    return proposal;
}

export async function trialTrim(editing, context, locks, revisionFields, signal, command, expected) {
    const {clips, editor, base} = editing, {trim} = command;
    const {index, before, voice, hash, proof} = await savedWindow(editing, context, locks, signal, command);
    const old = clips[index];
    const next = retainedRange(old, proof[1].frameUs, trim, editor.fps);
    const run = context.runs.find(item => item.id === old.runId && item.sourceSha256 === old.sourceSha256);
    const trial = {command, index, proof, manifest:hash, receipt:editor.expectedParentReceiptSha256,
        parent:base.jobId, plan:base.planId, work:context.workId, startUs:next.startUs, endUs:next.endUs};
    if (expected && !equal(expected, trial)) throw Error("方案、候选、目标或采样帧已变化，请重新预览。");
    const proposal = await projectTrim(editing, revisionFields, signal, run, index, next, trim);
    const end = before.at(-1), duration = (end.outStartFrame + end.outFrames) / editor.fps;
    const span = clip => `${seconds(clip.startUs)}–${seconds(clip.endUs)} 秒`;
    return {clips:proposal.clips, proposal, trial,
        detail:`将会：只缩短第 ${index+1} 镜 ${trim} 秒（${run.sourceName}，${span(old)} → ${span(next)}）。`
            + `保留 ${seconds(proof[1].frameUs)} 秒采样帧。成片 ${duration.toFixed(3)} → ${(duration-trim).toFixed(3)} 秒。`
            + voice + `后续镜头与原声提前 ${trim} 秒，配乐不移位，请回看声画。`};
}

const pairConflict = "两处候选重复或区间重叠，未应用。请指定两个不同画面。";

// Source time is local to recording bytes, not to the run or either output
// track. Two analyses of identical bytes still share one half-open clock.
export function pairSourceConflict(left, right) {
    return left.candidateId === right.candidateId
        || (left.runId === right.runId && left.eventId === right.eventId)
        || (left.sourceSha256 === right.sourceSha256
            && left.startUs < right.endUs && right.startUs < left.endUs);
}


// A decoded-file failure may use one alternative during preview only. At confirmation
// re-read the same pair of identities and decode only the exact selected frame.
async function matchingShot(editing, run, view, manifest, old, command, signal, expected, {conflicts, current}) {
    const {term, trim} = command;
    const rows = new Map(manifest.candidates.filter(row => sameSource(row, old)).map(row => [row.eventId, row]));
    let events = view.timeline;
    if (current) {
        // An existing crosscut may already contain the last success. Resolve
        // its identity before filtering for eligibility, never fall back in time.
        const latest = orderedEvents(events, command.order).find(event =>
            event.modality !== "audio" && supportedFact({...event, mechanicTags:[]}, term));
        if (!latest) throw Error(`第二镜录像没有明确的「${term}」画面描述。`);
        if (latest.eventId === current.eventId) {
            const clip = retainedRange(old, current.frameUs, trim, editing.editor.fps);
            const shot = {...current, clip, term, name:run.sourceName, fact:supportedFact(latest, term)};
            return {shot, candidate:rows.get(current.eventId), attempts:[identity(shot)],
                frameSha256:current.frameSha256, retained:true};
        }
        events = [latest];
    }
    const length = trim === undefined ? old.endUs - old.startUs : trimmedLength(old, trim, editing.editor.fps);
    const used = editing.clips.filter(clip => clip.sourceSha256 === old.sourceSha256);
    const timeline = events.filter(event => {
        const row = rows.get(event.eventId);
        return event.modality !== "audio" && !event.uncertainty && row && !row.uncertainty && digest(row.candidateId)
            && row.startUs === event.startUs && row.endUs === event.endUs && row.endUs - row.startUs >= length
            && !used.some(clip => clip.eventId === event.eventId);
    }).map(event => ({...event, mechanicTags:[]}));
    const attempts = [];
    let skipped;
    for (const shot of candidates(editing.project, run, {...view, timeline}, term, length, null, command.order ?? "", {allWitnesses: true})) {
        const candidate = rows.get(shot.eventId);
        if (!candidate.evidenceIds?.includes(shot.frameId)
            || used.some(clip => clip.startUs < shot.clip.endUs && shot.clip.startUs < clip.endUs)) continue;
        // Only a valid but conflicting later target can spend this correction.
        // Ignore other witnesses of that same event, not a second distinct event.
        if (skipped && shot.eventId === skipped.shot.eventId) continue;
        if (conflicts?.(shot, candidate)) {
            if (skipped) throw Error(pairConflict);
            skipped = {shot, candidate, frameSha256:await verifyFrame(shot, signal, true)};
            continue;
        }
        attempts.push(identity(shot));
        if (expected) {
            const pick = expected.signature ? await payloadHash(attempts.at(-1)) : attempts.at(-1);
            if (!equal(pick, expected.attempts[attempts.length - 1])) break;
            if (attempts.length < expected.attempts.length) continue;
        }
        try {
            const frameSha256 = await verifyFrame(shot, signal, true);
            return {shot, candidate, attempts, frameSha256, skipped};
        } catch (error) {
            signal.throwIfAborted();
            if (!(error instanceof FrameDecodeError) || expected || command.secondTerm || attempts.length === 2) throw error;
        }
    }
    if (expected) throw Error("原候选或采样帧已变化，请重新预览。");
    if (skipped) throw Error(pairConflict);
    if (attempts.length) throw Error("匹配的画面采样帧不可用，未找到可核对的备用帧。");
    throw Error("该录像中没有未使用、时长足够且有采样帧的匹配画面。请换一个画面词或手动选镜。");
}

// Bind every original and replacement observation, not just its server ID.
// Only the digest is included in the trial; the checkpoint stores no facts.
async function swapEvidence(manifest, views, proof, picks, locks, editor, skipped) {
    const subject = picks.length === 2 ? "双镜" : "换镜";
    const witnesses = proof.concat(picks.map(p => ({candidate:p.candidate.candidateId,
        frameId:p.shots[1].frameId, term:p.shots[1].term, fact:p.shots[1].fact})));
    if (skipped) witnesses.push({candidate:skipped.candidate.candidateId, frameId:skipped.shot.frameId,
        term:skipped.shot.term, fact:skipped.shot.fact});
    const rows = witnesses.map(({candidate:id, frameId, term, fact}) => {
        const found = manifest.candidates.filter(row => row.candidateId === id);
        const candidate = found[0], view = views.get(candidate?.runId);
        const events = view?.timeline.filter(e => e.eventId === candidate.eventId);
        const frames = view?.evidence.filter(e => e.id === frameId);
        if (found.length !== 1 || events?.length !== 1 || frames?.length !== 1
            || !candidate.sourceClock || !equal(candidate.sourceClock, view.media.sourceClock)
            || candidate.uncertainty || events[0].uncertainty) {
            throw Error(subject + "候选、时钟或原画面不确定，无法核对。");
        }
        const event = events[0];
        if (term && supportedFact(event, term, true) !== fact) {
            throw Error(subject + "候选有相互矛盾的画面描述，请核对原片。");
        }
        return [candidate, event.startUs, event.endUs, event.modality, event.uncertainty,
            event.displayFacts, event.observableFacts, event.evidenceIds, frames[0]];
    });
    return payloadHash([rows, editor.versionProtection, Object.keys(locks).filter(key => locks[key]).sort()]);
}

// A single atomic proposal for two explicit, non-adjacent indices. Each
// target gets one verified pick. Only the later target may avoid one verified
// collision; no retry on a bad observation, failed frame or clock.
async function trialPair(editing, context, locks, revisionFields, signal, command, expected, onPicked) {
    requireEditable(editing,context,locks);
    const {clips,base,editor} = editing;
    if (base.planId === "manual" || !command.keepVoice || command.trim || command.sourceTerm || command.choice
        || !clips.every(clip => clip.eventId && context.runs.some(run => run.completedEligible
            && run.id === clip.runId && run.sourceSha256 === clip.sourceSha256))) {
        throw Error("双镜等长替换需要已保存、全部分析且非手选的方案。");
    }
    const ordinals = [command.ordinal, command.secondOrdinal ?? 4];
    if (!ordinals.every(n => Number.isSafeInteger(n) && n >= 2 && n < clips.length)
        || ordinals[1] - ordinals[0] < 2) {
        throw Error("请从小到大指定两个不相邻的中镜，不支持首尾镜。");
    }
    const indices = ordinals.map(ordinal => savedTrialIndex(clips,ordinal));
    for (const index of indices) requireWindow(editing,locks,index);
    const before = editTimeline(clips,editor.fps);
    const {voice, voiceSnapshot} = await matchVoice(editing, command, indices[0], before, signal);
    await checkSavedWork(editing,context,signal);
    const manifest = await savedManifest(editing,signal), hash = manifest.candidateManifestSha256;
    const proof = [], views = new Map(), witnesses = new Map();
    // The two windows may share a saved neighbour. Decode it once and use
    // the same receipt in both projections. Ordered union preserves old 2/4 signatures.
    const positions = [...new Set(indices.flatMap(i => [i-1,i,i+1]))].sort((a,b) => a-b);
    for (const position of positions) {
        const clip = clips[position];
        const evidence = await verifySavedClip(editing,context,clip,manifest,signal,views,true);
        if (proof.some(row => row.eventId === evidence.eventId && row.runId === clip.runId)) {
            throw Error("原版有重复事件，请改用单镜指令。");
        }
        const witness = {...evidence, runId:clip.runId, startUs:clip.startUs, endUs:clip.endUs};
        proof.push(witness);
        witnesses.set(position,witness);
    }
    const picks = [], attempts = [], details = [];
    let skipped;
    for (const index of indices) {
        const k = picks.length, old = clips[index], term = k ? command.secondTerm : command.term;
        const run = context.runs.find(item => item.id === old.runId && item.sourceSha256 === old.sourceSha256);
        const prior = expected && {signature:expected.signature, attempts:[expected.attempts[k]]};
        const windowFor = shot => [index-1,index,index+1].map(position =>
            position === index ? shot : {...witnesses.get(position),clip:clips[position]});
        const conflicts = (shot, candidate) => {
            if (middleCandidate(clips,windowFor(shot),manifest) !== candidate) throw Error(pairConflict);
            return picks.some(pick => pairSourceConflict(
                {...pick.candidate, ...pick.shots[1].clip}, {...candidate, ...shot.clip}));
        };
        const item = await matchingShot(editing,run,views.get(run.id),manifest,old,{...command,term},signal,prior,{conflicts});
        const {shot,candidate} = item;
        if (voiceSnapshot) checkSourceDialogue(views.get(run.id), old, shot.clip);
        skipped = item.skipped;
        picks.push({index,shots:windowFor(shot),candidate,frameSha256:item.frameSha256});
        attempts.push(identity(shot));
        details.push(`第 ${index+1} 镜（${shot.name}，${seconds(old.startUs)}–${seconds(old.endUs)} → ${seconds(shot.clip.startUs)}–${seconds(shot.clip.endUs)} 秒）：${shot.fact}；核对帧 ${seconds(shot.frameUs)} 秒`);
    }
    const trial = {command, index:indices[0], proof, attempts, manifest:hash, receipt:editor.expectedParentReceiptSha256,
        ...(voiceSnapshot ? {voiceSnapshot} : {}),
        parent:base.jobId, plan:base.planId, work:context.workId,
        evidence:await swapEvidence(manifest, views, proof, picks, locks, editor, skipped),
        ...(skipped ? {collision:[identity(skipped.shot),skipped.frameSha256]} : {}),
        picks:picks.map(p => [p.candidate.candidateId,p.frameSha256,p.shots[1].fact])};
    if (expected && (expected.signature ? await payloadHash(trial) !== expected.signature : !equal(trial,expected))) {
        throw Error("双镜候选、原画面或版本已变化，请重新预览。");
    }
    signal.throwIfAborted();
    if (onPicked) await onPicked(trial);
    signal.throwIfAborted();
    if (skipped) {
        const {startUs, endUs} = skipped.shot.clip;
        details.push(`第 ${ordinals[1]} 镜首选（${seconds(startUs)}–${seconds(endUs)} 秒）与第 ${ordinals[0]} 镜重复或重叠，已核对下一处匹配`);
    }
    const proposal = await projectSwap(editing,revisionFields,signal,picks[0].shots,indices[0],picks[0].candidate,hash,picks[1]);
    const after = editTimeline(proposal.clips,editor.fps);
    if (!after.every((row,i) => row.outStartFrame === before[i].outStartFrame && row.outFrames === before[i].outFrames
        && row.outStartFrame === clips[i].outputStartFrame && row.outFrames === clips[i].outputFrames)) {
        throw Error("镜头时间发生变化，未应用。");
    }
    return {clips:proposal.clips,proposal,trial,
        detail:`将会：等长替换${details.join("；")}。其余镜头和总时长不变。${voice}请回看两处声画。`};
}

// The model nominates a B event from the saved observations. The host independently
// proves the time order, decodes that frame, then asks for a decision, never an edit.
async function directMiddle(editing, context, command, proof, signal, {visual, report}) {
    const body = {project:editing.project, work:context.workId, parent:editing.base.jobId,
        plan:editing.base.planId, receipt:editing.editor.expectedParentReceiptSha256,
        visual, flank:command.flankTerm, term:command.term, trim:command.trim,
        proof:proof.map(p => ({id:p.frameId, sha256:p.frameSha256}))};
    const turn = extra => client.api("/api/studio/local-director", {}, {body:{...body,...extra}, signal});
    report("本机导演 1/2：已核对三镜采样帧，正在从中镜录像的画面描述中找片。");
    const first = await turn({});
    signal.throwIfAborted();
    if (!first.eventId || first.choice === "stop") throw Error("本机导演未找到能确认的中镜，已停止。");
    return async (shot, sha256) => {
        if (first.eventId !== shot.eventId) throw Error("本机导演选择与已知最晚匹配事件不一致，已停止。");
        report(visual ? "本机导演 2/2：正将候选中镜的一张采样帧交给本机模型复查。"
            : "本机导演 2/2：已核对候选采样帧与时长，正在复查三镜画面描述。");
        const {startUs, endUs} = shot.clip;
        const second = await turn({first:first.call, pick:{eventId:shot.eventId, id:shot.frameId,
            sha256, startUs, endUs}});
        signal.throwIfAborted();
        if (second.choice !== "preview") throw Error("本机导演复查后未建议试剪，已停止。");
        return `本机导演（${first.model}）选择 ${first.choice}，两轮均已核对。`
            + (visual ? "已向模型提交候选中镜的一张采样帧复查，未发全片。" : "模型读的是已有画面描述，未看原片。");
    };
}

export async function trialMatch(editing, context, locks, revisionFields, signal, command, expected, onPicked, director) {
    if (command.secondTerm) return trialPair(editing,context,locks,revisionFields,signal,command,expected,onPicked);
    const {index, before, voice, voiceSnapshot, manifest, hash, proof, views, original} = await savedWindow(editing, context, locks, signal, command);
    const {clips, editor, base} = editing, old = clips[index];
    const run = context.runs.find(item => item.id === old.runId && item.sourceSha256 === old.sourceSha256);
    const review = director && await directMiddle(editing, context, command, proof, signal, director);
    const {shot, candidate, attempts, frameSha256, retained} = await evidenceStep(proof.length,
        matchingShot(editing, run, views.get(run.id), manifest, old, command, signal, expected,
            {current:command.flankTerm && proof[1]}));
    const shots = proof.map((item, i) => i === 1 ? shot : {...item, clip:clips[index + i - 1]});
    if (!retained && middleCandidate(clips, shots, manifest, base.planId === "manual", command.trim) !== candidate) throw Error("无法核对目标镜头与候选。");
    if (voiceSnapshot) checkSourceDialogue(views.get(run.id), old, shot.clip);
    const trial = {command, index, proof, attempts, ...(original ? {original} : {}), frameSha256,
        ...(voiceSnapshot ? {voiceSnapshot} : {}), ...(retained ? {retained} : {}),
        evidence:await swapEvidence(manifest, views, proof, [{candidate, shots}], locks, editor),
        fact:shot.fact, manifest:hash, candidate:candidate.candidateId,
        parent:base.jobId, receipt:editor.expectedParentReceiptSha256, plan:base.planId, work:context.workId};
    if (expected && (expected.signature ? await payloadHash(trial) !== expected.signature : !equal(trial, expected))) {
        throw Error(expected.signature
            ? "原记录缺少完整核验或画面已变化。请放弃换镜记录后重新预览。"
            : "版本、候选或采样帧已变化，请重新预览。");
    }
    const explanation = review ? await review(shot, frameSha256) : "";
    // All target and fallback identities are known; persist before the next
    // network round-trip. A reload must not choose a new frame or spend a retry.
    signal.throwIfAborted();
    if (onPicked) await onPicked(trial);
    signal.throwIfAborted();
    let proposal;
    if (retained) {
        proposal = await projectTrim(editing, revisionFields, signal, run, index, shot.clip, command.trim);
    } else {
        proposal = await projectSwap(editing, revisionFields, signal, shots, index, candidate, hash);
        const target = {...candidate, clipId:old.clipId, speed:old.speed, transitionIn:old.transitionIn,
            startUs:shot.clip.startUs, endUs:shot.clip.endUs};
        const bounds = {...editing.bounds, [old.clipId]:{startUs:candidate.startUs,endUs:candidate.endUs}};
        if (!equal(proposal.narrationAsset, editing.audio.asset) || !equal(proposal.bounds, bounds)
            || !equal(proposal.clips, clips.with(index, target))) {
            throw Error("核对时发现来源、取材范围或旁白发生额外变化，未应用。");
        }
        if (command.trim) checkDurationDelta(clips, proposal.clips, editor.fps, index, command.trim);
    }
    if (voiceSnapshot && !editTimeline(proposal.clips, editor.fps).every((row, i) =>
        row.outStartFrame === before[i].outStartFrame && row.outFrames === before[i].outFrames
        && row.outStartFrame === clips[i].outputStartFrame && row.outFrames === clips[i].outputFrames)) {
        throw Error("镜头时间发生变化，未应用。");
    }
    const span = clip => `${seconds(clip.startUs)}–${seconds(clip.endUs)} 秒`;
    let timing = "总时长不变。";
    if (command.trim) {
        const last = before.at(-1), duration = (last.outStartFrame + last.outFrames) / editor.fps;
        timing = `并缩短 ${command.trim} 秒，成片 ${duration.toFixed(3)} → ${(duration-command.trim).toFixed(3)} 秒。`
            + "后续镜头与原声提前，配乐不移位。";
    }
    return {clips:proposal.clips, proposal, trial, detail:
        explanation + `将会：${retained ? "原镜已是最晚匹配，保留第" : "只替换第"} ${index + 1} 镜（${shot.name}，${span(old)} → ${span(shot.clip)}），${timing}`
        + (original ? `原镜头描述：${original.fact}。核对原帧 ${seconds(proof[1].frameUs)} 秒。` : "")
        + (command.flankTerm ? `保留第 1、3 镜：${proof[0].fact}（${seconds(proof[0].frameUs)} 秒）、${proof[2].fact}（${seconds(proof[2].frameUs)} 秒）。` : "")
        + (command.order ? `本镜录像已核验的可用事件中，「${command.term}」匹配时间最晚，不代表逐帧查遍全片。` : "")
        + `已有描述：${shot.fact}。核对采样帧 ${seconds(shot.frameUs)} 秒。`
        + (attempts.length > 1 ? "首帧核对失败，已改用备用帧。" : "")
        + voice + "请回看该镜头的原声与画面。"};
}
