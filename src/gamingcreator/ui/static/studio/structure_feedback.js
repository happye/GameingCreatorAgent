import {useEffect, useState} from "../vendor/hooks.module.js";

export const OUTCOME_LABELS = {ctrBps: "点击率（CTR）", retention3sBps: "3 秒留存", completionBps: "完播率"};
const keyFor = scope => `studio-structure-feedback-v1:${scope}`;

function read(key) {
    try { return JSON.parse(localStorage.getItem(key) || "null"); } catch { return null; }
}

export function writeStructureFeedback(scope, value) {
    const key = keyFor(scope);
    try {
        if (value === null) localStorage.removeItem(key);
        else localStorage.setItem(key, JSON.stringify(value));
        // The native storage event fires in other tabs, not our mounted editor.
        window.dispatchEvent(new CustomEvent("studio:structure-feedback", {detail: key}));
        return true;
    } catch { return false; }
}

export function matchesStructureFeedback(value, contentType, platform) {
    const expected = value?.source?.outcome?.platform;
    return value?.contentType === contentType && (!expected || expected === platform);
}

export function feedbackNote(job) {
    const picked = job?.creatorFeedback;
    if (!picked) return "";
    if (job.template && job.template !== "recommended") return "本次按指定结构生成，未由偏好决定。";
    if (!picked.applied) return "本次素材无法使用偏好结构，已按原顺序推荐。";
    const outcome = picked.outcome;
    return outcome
        ? `本次推荐参考 ${outcome.observedOn} 的手录${OUTCOME_LABELS[outcome.metric]} ${(outcome.valueBps / 100).toFixed(2)}%`
        : "本次推荐优先采用已保存的结构偏好。";
}

export function useStructureFeedback(scope) {
    const key = keyFor(scope);
    const [saved, setSaved] = useState(() => ({key, value: read(key)}));
    useEffect(() => {
        const sync = () => setSaved({key, value: read(key)});
        const changed = (event) => { if (event.key === key || event.key === null) sync(); };
        const local = event => { if (event.detail === key) sync(); };
        sync();
        window.addEventListener("storage", changed);
        window.addEventListener("studio:structure-feedback", local);
        return () => {
            window.removeEventListener("storage", changed);
            window.removeEventListener("studio:structure-feedback", local);
        };
    }, [key]);
    return {saved: saved.key === key ? saved.value : null, read: () => read(key),
        write: value => writeStructureFeedback(scope, value)};
}
