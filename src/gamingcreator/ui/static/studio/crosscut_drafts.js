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
