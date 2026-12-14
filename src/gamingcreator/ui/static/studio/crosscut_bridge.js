// Read-only, same-duration middle-shot proposal for a saved A/B/A edit.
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
const sameEndpoint = (row, shot) => sameSource(row, shot.clip) && row.eventId === shot.eventId
    && row.startUs === shot.clip.startUs && row.endUs === shot.clip.endUs
    && row.startUs <= shot.frameUs && shot.frameUs < row.endUs;
const seconds = us => (us / 1e6).toFixed(3);

function requireEditable(editing, context, locks) {
    const {base, clips, editor} = editing;
    if (context.planWorkId != null && context.workId !== context.planWorkId) {
        throw Error("当前作品与已保存的方案不一致。");
    }
    if (!context.active || editing.status !== "ready" || clips.length !== 3 || base?.planId === "manual") {
        throw Error("请先打开已保存的三镜方案，不能使用手动方案。");
    }
    if (context.disabled || editing.dirty) throw Error("请先完成当前操作并回到已保存的方案。");
    if (editor.parentJobId !== base.jobId || editor.planId !== base.planId || !digest(editor.expectedParentReceiptSha256)) {
        throw Error("无法核对已保存的父版本或回执。");
    }
    if (!context.game || context.game !== context.planGame) {
        throw Error("项目与方案的游戏名不同，不能套用试剪。");
    }
    const target = clips[1].clipId;
    if (locks["clip:" + target] || editor.versionProtection?.includes("clip:" + target)) {
        throw Error("第 2 镜受保护，请先明确解除并另存版本。");
    }
    if (editing.subtitleOverrides.some(row => row.clipId === target)) {
        throw Error("第 2 镜有手写或隐藏字幕，请先核对字幕后另存。");
    }
    if (clips.some(row => row.speed.numerator !== row.speed.denominator
        || row.transitionIn.type !== "cut" || row.transitionIn.frames)) {
        throw Error("仅支持原速、直接切换的三镜方案。");
    }
}

export function middleCandidate(clips, shots, manifest) {
    const middle = shots[1], current = clips[1];
    if (![0, 2].every(i => sameEndpoint(clips[i], shots[i]))) {
        throw Error("试剪首尾镜头和当前版本的录像、事件或区间不一致。");
    }
    if (!sameSource(current, middle.clip) || current.eventId === middle.eventId
        || current.endUs - current.startUs !== middle.clip.endUs - middle.clip.startUs) {
        throw Error("第 2 镜须为同一录像中另一事件，且时长不变。");
    }
    if (!digest(manifest.candidateManifestSha256)
        || !clips.every(row => manifest.sourceRunIds.includes(row.runId))) {
        throw Error("试剪录像不在本方案的候选清单中。");
    }
    const options = manifest.candidates.filter(row => sameSource(row, middle.clip)
        && row.eventId === middle.eventId && row.startUs <= middle.clip.startUs && row.endUs >= middle.clip.endUs);
    if (options.length !== 1 || !digest(options[0].candidateId)) {
        throw Error("当前候选清单不能唯一覆盖试剪的原区间，不会从片头重新截取。");
    }
    return options[0];
}

export function checkProjection(request, proposal, shots) {
    if (proposal.candidateManifestSha256 !== request.candidateManifestSha256
        || !equal(proposal.replacements, request.replacements)
        || !equal(proposal.subtitleOverrides, request.subtitleOverrides)
        || !equal(proposal.audioMix, request.audioMix) || !equal(proposal.narration, request.narration)
        || !equal(proposal.overlays, request.overlays)
        || proposal.clips.length !== 3 || !proposal.clips.every((row, i) => sameEndpoint(row, shots[i])
            && request.clips[i].clipId === row.clipId && equal(request.clips[i].speed, row.speed)
            && equal(request.clips[i].transitionIn, row.transitionIn))) {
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
    const path = "/api/creation/jobs/" + encodeURIComponent(base.jobId) + "/candidates";
    const manifest = await client.api(path, {planId: base.planId}, {signal});
    const candidate = middleCandidate(clips, shots, manifest);
    const hash = manifest.candidateManifestSha256;
    if ((editor.candidateManifestSha256 && editor.candidateManifestSha256 !== hash)
        || (expected && expected.manifest !== hash)) throw Error("本版候选清单已变化，请重开方案。");
    const shot = shots[1];
    const request = {
        projectId: editing.project,
        ...revisionFields({...editing, clips: clips.with(1, {...clips[1], ...shot.clip}),
            candidateManifestSha256: hash, replacements: {[clips[1].clipId]: candidate.candidateId}}),
    };
    const proposal = await client.api("/api/creation/draft-restore-preview", {}, {body: request, signal});
    signal.throwIfAborted();
    const conflict = checkTrial(slot);
    if (conflict) throw Error(conflict);
    checkProjection(request, proposal, shots);
    const label = `${shot.name} · ${seconds(shot.clip.startUs)}–${seconds(shot.clip.endUs)} 秒 · ${shot.fact}`;
    const review = (shot.order ? "仅为已有证据中的" + shot.order + "匹配。" : "")
        + (skipped ? "原试剪跳过了未核对的采样帧。" : "");
    return {clips: proposal.clips, proposal, trial: {raw: slot.raw, manifest: hash},
        detail: `将会：只替换第 2 镜为 ${label}。首尾、时长、旁白与图层不动，请回看声画是否匹配。${review}`};
}
