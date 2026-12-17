// Local, unfinished script selections only. No media URLs, transcripts of evidence or consent.
const prefix = "studio-script-first-v1:";
const limit = 256 * 1024;
const warning = "本浏览器无法保存按稿草稿，请在关闭前另存正文。";

export function openDraft(project, workId) {
    const key = prefix + encodeURIComponent(JSON.stringify([project, workId || null]));
    try {
        const raw = localStorage.getItem(key);
        if (raw === null) return {key, raw};
        if (raw.length > limit) throw Error();
        const draft = JSON.parse(raw);
        if (draft.key !== key || typeof draft.text !== "string") throw Error();
        return {key, raw, draft};
    } catch {
        return {key, warning: "无法读取本浏览器中的按稿草稿，不会覆盖原记录。"};
    }
}

export function storeDraft(slot, text, result) {
    if (slot.warning) return slot.warning;
    try {
        if (localStorage.getItem(slot.key) !== slot.raw) {
            return "其他窗口已更新草稿，未覆盖。请另存正文后刷新。";
        }
        if (!text) {
            localStorage.removeItem(slot.key);
            slot.raw = null;
            return "";
        }
        const asset = result?.asset;
        const locked = asset && {
            ...(result.fromVersion ? {fromVersion:result.fromVersion} : {}),
            ...(result.tailSeconds ? {tailSeconds:result.tailSeconds} : {}),
            id: asset.assetJobId, receipt: asset.receiptSha256, voice: asset.voice.voiceId, clockHash:result.clockHash,
            rows: result.rows.map(({keyword, startFrame, frames, choice}) => ({
                keyword, startFrame, frames,
                pick: choice && {clip: choice.clip, manual: !!choice.manual,
                    ...(choice.manual && choice.sequential ? {sequential:true} : {}),
                    term: choice.term, eventId: choice.eventId, frameUs: choice.frameUs},
            })),
        };
        const raw = JSON.stringify({key: slot.key, text, locked});
        if (raw.length > limit) return warning;
        localStorage.setItem(slot.key, raw);
        slot.raw = raw;
        return "";
    } catch {
        return warning;
    }
}

export function checkedRecording(saved, job, project, text) {
    const asset = job?.narrationAsset;
    if (job?.kind !== "narration" || job.status !== "completed" || job.projectId !== project
        || job.jobId !== saved.id || asset?.assetJobId !== saved.id || asset.text !== text
        || asset.receiptSha256 !== saved.receipt || typeof saved.voice !== "string" || !saved.voice
        || /^(cosyvoice|qwen-tts):/.test(saved.voice) || asset.voice?.voiceId !== saved.voice) {
        throw Error("原录音或回执与草稿不一致，仅保留正文。");
    }
    return asset;
}

export function checkedClip(pick, row, runs, occupied, fps) {
    if (!pick?.clip) return null;
    const {runId, sourceSha256, startUs, endUs} = pick.clip;
    const run = runs.find(r => r.id === runId && r.sourceSha256 === sourceSha256);
    if (!run || !Number.isSafeInteger(startUs) || !Number.isSafeInteger(endUs)
        || endUs - startUs !== Math.ceil(row.frames * 1e6 / fps)
        || !SourceClock.intervalReplayable(run.sourceClock, startUs, endUs)
        || occupied.some(c => c.sourceSha256 === sourceSha256 && startUs < c.endUs && endUs > c.startUs)) {
        return null;
    }
    return {run, clip: {runId, sourceSha256, startUs, endUs}};
}

// Recording jobs are project-level. Bind reuse to the *saved version* which
// actually selected this full recording. Never scan other work or old jobs.
const id = value => typeof value === "string" && /^[a-f0-9]{32}$/.test(value);
const digest = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);

export function savedRecordingSource(editor) {
    const selected = editor?.narration, asset = editor?.narrationAsset;
    const plan = editor?.ancestry?.filter(parent => parent.kind === "plan") || [];
    if (!asset || plan.length !== 1 || plan[0].planId !== editor.planId || !id(plan[0].jobId)
        || !id(editor.parentJobId) || !digest(editor.expectedParentReceiptSha256) || !digest(editor.rootReceiptSha256)
        || !id(asset.assetJobId) || !digest(asset.receiptSha256) || selected?.assetJobId !== asset.assetJobId
        || selected.receiptSha256 !== asset.receiptSha256 || typeof asset.text !== "string" || !asset.text.trim()
        || typeof asset.voice?.voiceId !== "string" || !asset.voice.voiceId || /^(cosyvoice|qwen-tts):/.test(asset.voice.voiceId)
        || asset.audioUrl !== `/api/creation/jobs/${asset.assetJobId}/narration-files/narration.wav`) return null;
    return {parent:editor.parentJobId, plan:editor.planId, root:plan[0].jobId,
        parentReceipt:editor.expectedParentReceiptSha256, rootReceipt:editor.rootReceiptSha256, selected, asset};
}

export function assertCurrentDraft(slot, progress = "") {
    let current;
    try { current = localStorage.getItem(slot.key); }
    catch { throw Error(progress + "无法核对按稿草稿。请另存正文，恢复本地存储后刷新。"); }
    if (current !== slot.raw) throw Error(progress + "按稿草稿已变化，未覆盖。请另存正文后刷新并核对。");
    if (slot.warning) throw Error(progress + slot.warning);
}
