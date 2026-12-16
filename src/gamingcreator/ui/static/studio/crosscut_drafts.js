import {payloadHash} from "./clip_drafts.js";

// Save only local picks and depleted attempts. No facts, media URLs, consent or running jobs.
export const maxFrameChecks = 3;
const prefix = "studio-crosscut-v1:";
const conflict = "其他窗口已更新试剪草稿，未覆盖。请刷新后重新核对。";
const unavailable = "无法保存试剪草稿，请在关闭页面前完成核对。";
const limit = 64 * 1024;

export function openTrial(project, game) {
    const key = prefix + encodeURIComponent(JSON.stringify([project, game]));
    try {
        const raw = localStorage.getItem(key);
        return {key, raw};
    } catch {
        return {key, warning: unavailable};
    }
}

export function beginTrial(pair, text) {
    return {
        text,
        sources: pair.map(({id, sourceSha256}) => ({id, sourceSha256})),
        steps: [0, 1, 2].map(() => ({pick: null, failed: []})),
    };
}

export function identity({clip, eventId, frameId, frameUs}) {
    const {runId, sourceSha256, startUs, endUs} = clip;
    return {runId, sourceSha256, startUs, endUs, eventId, frameId, frameUs};
}

function readPick(row) {
    const {runId, sourceSha256, startUs, endUs, eventId, frameId, frameUs} = row;
    if (![runId, sourceSha256, eventId, frameId].every(id => typeof id === "string" && id)
        || ![startUs, endUs, frameUs].every(Number.isSafeInteger)
        || startUs < 0 || frameUs < startUs || frameUs >= endUs) throw Error();
    return {runId, sourceSha256, startUs, endUs, eventId, frameId, frameUs};
}

export function readTrial(slot, sources) {
    let saved;
    try {
        if (!slot.raw || slot.raw.length > limit) throw Error();
        saved = JSON.parse(slot.raw);
        if (saved.key !== slot.key || typeof saved.text !== "string" || saved.text.length > 512
            || !Array.isArray(saved.sources) || saved.sources.length !== 2
            || saved.sources[0].sourceSha256 === saved.sources[1].sourceSha256
            || !Array.isArray(saved.steps) || saved.steps.length !== 3) throw Error();
        saved.steps = saved.steps.map(({pick, failed}) => {
            if (!Array.isArray(failed) || failed.length > maxFrameChecks
                || (pick !== null && failed.length >= maxFrameChecks)) throw Error();
            return {pick: pick === null ? null : readPick(pick), failed: failed.map(readPick)};
        });
    } catch {
        throw Error("试剪草稿不完整，已停止恢复。可丢弃后重新查找。");
    }
    const pair = saved.sources.map(item => sources.find(run =>
        item?.id === run.id && item?.sourceSha256 === run.sourceSha256));
    if (!pair.every(Boolean)) throw Error("原试剪录像或分析版本已变化，不会自动替换。");
    return {pair, trial: {...beginTrial(pair, saved.text), steps: saved.steps}};
}

export function checkTrial(slot) {
    if (slot.warning) return "";
    try {
        if (localStorage.getItem(slot.key) !== slot.raw) return conflict;
    } catch {
        return unavailable;
    }
    return "";
}

export function storeTrial(slot, trial) {
    if (slot.warning) return slot.warning;
    const error = checkTrial(slot);
    if (error) return error;
    try {
        const raw = trial && JSON.stringify({key: slot.key, ...trial});
        if (!raw) localStorage.removeItem(slot.key);
        else if (raw.length <= limit) localStorage.setItem(slot.key, raw);
        else return unavailable;
        slot.raw = raw;
        return "";
    } catch {
        return unavailable;
    }
}

// Replay the current candidate generator, not a saved ordinal or a persisted URL.
// A strict time request may only match the first current candidate.
export function restorePick(matches, pick, ordered) {
    if (!pick) return matches.next().value;
    for (;;) {
        const shot = matches.next().value;
        if (!shot) break;
        const current = identity(shot);
        if (Object.keys(current).every(key => current[key] === pick[key])) return shot;
        if (ordered) break;
    }
    throw Error("原候选的事件、区间或采样帧已变化，已停止，不会自动换镜。");
}

// One pending visual swap per saved work/version. Store short user keywords
// and hashes, never the command, transcript, observed facts, URLs or consent.
const matchPrefix = "studio-saved-match-v1:";
const changed = "其他页面已更新待核对换镜。未覆盖，请刷新后重新核对。";
const temporary = "本页可预览和应用，但无法保存待核对换镜，刷新后不能接续。";
const hash = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);

// Display only: restoring still verifies the full checksum, parent and evidence.
function matchSummary(slot) {
    if (!slot?.raw || slot.raw.length > 4096) return null;
    try { return JSON.parse(slot.raw)?.payload; }
    catch { return null; }
}

export const hasPickedMatch = slot => matchSummary(slot)?.phase === "picked";

export function stoppedMatch(slot) {
    const data = matchSummary(slot);
    return data?.phase === "stopped" && typeof data.text === "string"
        && [0,1,2,3].includes(data.checkedShots) ? data : null;
}

export async function openMatch(scope) {
    try {
        if (navigator.locks?.request && crypto.randomUUID) {
            const key = matchPrefix + await payloadHash(scope);
            return {scope, key, raw:localStorage.getItem(key)};
        }
    } catch { /* A restricted origin may have neither Web Crypto nor storage. */ }
    return {scope, raw:null, warning:temporary};
}

// Follow only the verified parent chain, nearest first. No localStorage scan
// and no reuse of a previous version's selected shot or confirmation.
export async function previousMatch(project, work, editor) {
    for (const parent of editor.ancestry || []) {
        const digest = editor.ancestorReceipts?.[parent.jobId];
        if (!hash(digest) || parent.planId !== editor.planId) continue;
        const scope = JSON.stringify([project, work, parent.jobId, parent.planId, digest]);
        const prior = await openMatch(scope);
        if (prior.raw && !stoppedMatch(prior)) return {...prior, jobId:parent.jobId};
    }
    return null;
}

export function checkMatchSlot(slot) {
    if (!slot) throw Error("正在读取本版待核对换镜，请稍后重试。");
    if (!slot.key) return;
    let raw;
    try { raw = localStorage.getItem(slot.key); }
    catch { throw Error("无法核对本机换镜记录，请恢复存储权限后刷新。"); }
    if (slot.raw !== raw) throw Error(changed);
}

export async function readMatch(slot, parse) {
    checkMatchSlot(slot);
    try {
        if (!slot.raw || slot.raw.length > 4096) throw Error();
        const record = JSON.parse(slot.raw), {payload, sha256} = record;
        if (JSON.stringify(record) !== slot.raw || sha256 !== await payloadHash(payload)
            || payload.key !== slot.key) throw Error();
        if (stoppedMatch(slot)) {
            const command = parse(payload.text);
            if (!command?.flankTerm) throw Error();
            return {command, text:payload.text};
        }
        if (![undefined,"picked","preview"].includes(payload.phase)
            || !hash(payload.signature) || !Array.isArray(payload.attempts)
            || ![1,2].includes(payload.attempts.length) || !payload.attempts.every(hash)) throw Error();
        const {ordinal, sourceTerm, term, order, flankTerm, secondTerm, secondOrdinal, trim, signature, attempts, choice} = payload;
        const timing = trim === undefined ? "（等长）" : `并缩短${trim}秒`;
        const target = sourceTerm === undefined ? `第${ordinal}镜` : `${sourceTerm}画面`;
        const pair = secondTerm !== undefined;
        if (pair && (attempts.length !== 2 || (!Number.isSafeInteger(secondOrdinal)
            && !(secondOrdinal === undefined && ordinal === 2)) || sourceTerm !== undefined
            || trim !== undefined || choice !== undefined)) throw Error();
        if (!pair && secondOrdinal !== undefined) throw Error();
        const prefix = payload.wholeVoice ? "保留整段旁白" : "保留开头旁白";
        const text = pair ? `${prefix}，第${ordinal}镜换成${term}，第${secondOrdinal ?? 4}镜换成${secondTerm}（等长）`
            : flankTerm ? `${prefix}，把${flankTerm}和最后一次${term}交叉剪在一起，第二段短${trim}秒`
            : `${prefix}，把${target}换成${order ? "最后一次" : ""}${term}${timing}`;
        const command = parse(text);
        if (!command || command.ordinal !== ordinal || command.sourceTerm !== sourceTerm
            || command.term !== term || command.flankTerm !== flankTerm || command.order !== order || command.trim !== trim || command.secondTerm !== secondTerm
            || command.secondOrdinal !== secondOrdinal || command.wholeVoice !== payload.wholeVoice) throw Error();
        if (choice !== undefined) {
            if (!sourceTerm || !Number.isSafeInteger(choice?.ordinal) || choice.ordinal < 2
                || !hash(choice.fingerprint) || Object.keys(choice).length !== 2) throw Error();
            command.choice = {ordinal:choice.ordinal, fingerprint:choice.fingerprint};
        }
        return {command, text, expected:{signature, attempts}};
    } catch {
        throw Error("待核对换镜记录不完整或已损坏。可放弃记录后重新预览。");
    }
}

async function encodeMatch(slot, trial, phase) {
    const header = {key:slot.key, nonce:crypto.randomUUID(), phase};
    if (phase === "stopped") {
        const payload = {...header, text:trial.text, checkedShots:trial.checkedShots};
        return JSON.stringify({payload, sha256:await payloadHash(payload)});
    }
    const {ordinal, sourceTerm, term, order, flankTerm, secondTerm, secondOrdinal, trim, choice} = trial.command;
    const payload = {...header, ordinal, sourceTerm, term, order, flankTerm, secondTerm, secondOrdinal, trim, choice,
        ...(trial.command.wholeVoice ? {wholeVoice:true} : {}),
        attempts:await Promise.all(trial.attempts.map(pick => payloadHash(pick))),
        signature:await payloadHash(trial)};
    return JSON.stringify({payload, sha256:await payloadHash(payload)});
}

// Create, recheck (undefined) or clear (null). Keep comparison, update and
// the final synchronous UI step in one origin lock, after all awaited reads.
export async function updateMatch(slot, trial, active, commit, phase = "preview") {
    if (!active()) return;
    checkMatchSlot(slot);
    if (!slot.key) return commit(slot);
    if (trial && slot.raw !== null && !(phase === "picked" && stoppedMatch(slot))) {
        throw Error("本版已有待核对换镜，请先重新核对或放弃记录。");
    }
    const raw = trial ? await encodeMatch(slot, trial, phase) : trial;
    return writeMatch(slot, raw, active, commit);
}

// Existing previews (including legacy records with no phase) remain read-only.
// A delayed projection may advance only the exact pick that was just verified.
export async function previewMatch(slot, trial, active, commit) {
    if (!active()) return;
    checkMatchSlot(slot);
    if (!hasPickedMatch(slot)) return updateMatch(slot, undefined, active, commit);
    const {payload, sha256} = JSON.parse(slot.raw);
    if (payload.key !== slot.key || sha256 !== await payloadHash(payload)
        || payload.signature !== await payloadHash(trial)
        || !["ordinal","sourceTerm","term","secondTerm","secondOrdinal","trim","wholeVoice"].every(key => payload[key] === trial.command[key])
        || JSON.stringify(payload.choice) !== JSON.stringify(trial.command.choice)
        || JSON.stringify(payload.attempts) !== JSON.stringify(await Promise.all(trial.attempts.map(pick => payloadHash(pick))))) {
        throw Error("待核对候选已变化，请重新核对。");
    }
    const next = {...payload, phase:"preview"};
    const raw = JSON.stringify({payload:next, sha256:await payloadHash(next)});
    return writeMatch(slot, raw, active, commit);
}

function writeMatch(slot, raw, active, commit) {
    return navigator.locks.request(slot.key, () => {
        if (!active()) return;
        checkMatchSlot(slot);
        let next = slot;
        if (raw !== undefined && !(raw === null && slot.raw === null)) {
            try {
                if (raw === null) localStorage.removeItem(slot.key);
                else localStorage.setItem(slot.key, raw);
                next = {scope:slot.scope, key:slot.key, raw};
            } catch {
                if (raw === null) throw Error("无法清除待核对换镜，未应用。请恢复存储权限后重试。");
                if (slot.raw !== null) throw Error("未能更新预览记录，已保留原候选。请恢复存储权限后重新核对。");
                next = {...slot, raw:null, warning:temporary};
            }
        }
        commit(next);
    });
}
