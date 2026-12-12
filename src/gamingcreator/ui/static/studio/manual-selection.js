import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";

const html = htm.bind(h);
const runIdPattern = /^[a-f0-9]{32}$/;
const sourceHashPattern = /^[a-f0-9]{64}$/;
export const maxClips = 100;
const storageKey = project => `studio-manual-selection-v1:${project}`;
const identity = clip => `${clip.runId}:${clip.sourceSha256}`;
const rangeKey = clip => `${identity(clip)}:${clip.startUs}:${clip.endUs}`;
const markFields = ["startUs", "endUs"];
const validPosition = value => Number.isSafeInteger(value) && value >= 0;

function readMarks(key) {
    if (!key) return {};
    try {
        const stored = JSON.parse(localStorage.getItem(key) || "{}");
        return Object.fromEntries(markFields.filter(name => validPosition(stored?.[name]))
            .map(name => [name, stored[name]]));
    } catch { return {}; }
}

function readClips(project) {
    try {
        const clips = JSON.parse(localStorage.getItem(storageKey(project)) || "[]");
        if (!Array.isArray(clips) || clips.length > maxClips) return [];
        return clips.filter(clip => typeof clip?.runId === "string" && runIdPattern.test(clip.runId)
            && typeof clip.sourceSha256 === "string" && sourceHashPattern.test(clip.sourceSha256)
            && Number.isSafeInteger(clip.startUs) && clip.startUs >= 0
            && Number.isSafeInteger(clip.endUs) && clip.endUs > clip.startUs)
            .map(({runId, sourceSha256, startUs, endUs}) => ({runId, sourceSha256, startUs, endUs}));
    } catch { return []; }
}

export function useManualPlan(project, game, clips, onOpen) {
    const active = useRef(null);
    const [busy, setBusy] = useState(false);
    const [message, setMessage] = useState("");
    useLayoutEffect(() => () => active.current?.abort(), []);

    const submit = async () => {
        if (active.current || !clips.length) return;
        const controller = new AbortController(), {signal} = controller;
        active.current = controller;
        setBusy(true);
        setMessage("");
        try {
            const payload = {projectId: project, game, clips};
            const requestId = client.requestId("manual-plan", payload, project);
            const accepted = await client.api("/api/creation/manual-plans", {}, {body: {...payload, requestId}, signal});
            if (!runIdPattern.test(accepted?.jobId || "")) throw new Error("未能核对剪辑任务，请重试。");
            const job = await client.settle(accepted.jobId, signal);
            if (signal.aborted) return;
            if (job.projectId !== project || job.jobId !== accepted.jobId || job.kind !== "plan") {
                throw new Error("剪辑任务与当前项目不符，请重试。");
            }
            if (job.status !== "completed") {
                client.forgetIntent("manual-plan", project);
                throw new Error(job.error?.message || "未能开始剪辑，请重试。");
            }
            onOpen({...job, planId: "manual"});
        } catch (error) {
            if (!signal.aborted) setMessage(error.message);
        } finally {
            if (!signal.aborted) {
                active.current = null;
                setBusy(false);
            }
        }
    };
    return {busy, message, submit, clearMessage: () => setMessage("")};
}

export function ManualSelection({project, game, run, runs, clock, ready, capture, timecode, onOpen}) {
    const [clips, setClips] = useState(() => readClips(project));
    const [marks, setMarks] = useState({key: "", range: {}});
    const [notice, setNotice] = useState("");
    const plan = useManualPlan(project, game, clips, onOpen);
    const source = run && runIdPattern.test(run.id) && sourceHashPattern.test(run.sourceSha256)
        ? {runId: run.id, sourceSha256: run.sourceSha256} : null;
    const key = source ? `studio-manual-marks-v1:${JSON.stringify([project, source.runId, source.sourceSha256])}` : "";
    const range = marks.key === key ? marks.range : {};
    useLayoutEffect(() => {
        setMarks({key, range: readMarks(key)});
        setNotice("");
    }, [key]);
    const validRange = ready && globalThis.SourceClock.intervalReplayable(clock, range.startUs, range.endUs);
    const canMark = ready && !!source && !plan.busy;
    const save = next => {
        setClips(next);
        try { localStorage.setItem(storageKey(project), JSON.stringify(next)); setNotice(""); }
        catch { setNotice("选段暂留在本页，未能保存到浏览器。"); }
    };
    const saveMarks = next => {
        setMarks({key, range: next});
        try {
            if (Object.keys(next).length) localStorage.setItem(key, JSON.stringify(next));
            else localStorage.removeItem(key);
            setNotice("");
        } catch { setNotice("入点和出点暂留在本页，未能保存到浏览器。"); }
    };
    const mark = name => {
        if (!canMark) return;
        const position = capture();
        if (!validPosition(position)) { setNotice("请等画面定位完成，再设置选段位置。"); return; }
        saveMarks({...range, [name]: position});
    };
    const add = () => {
        if (!source || !validRange || clips.length >= maxClips || plan.busy) return;
        const clip = {...source, startUs: range.startUs, endUs: range.endUs};
        if (clips.some(item => rangeKey(item) === rangeKey(clip))) { setNotice("这个选段已在列表中。"); return; }
        save([...clips, clip]);
    };
    const move = (from, to) => {
        const next = [...clips];
        [next[from], next[to]] = [next[to], next[from]];
        save(next);
    };

    return html`<section id="manual-selection" class="field" aria-label="手动选段" tabIndex="-1">
        <div class="k">手动选段</div>
        <p class="hint">${ready ? "拖动预览进度或素材时间轴，分别标记开始和结束。手动剪辑无需内容分析。" : "从左侧选择能预览的录像，等画面加载后标记选段。"}</p>
        <div class="actions-row">
            <button class="btn ghost" type="button" disabled=${!canMark} title="把当前预览位置设为这段的开始" onClick=${() => mark("startUs")}>设为入点</button>
            <button class="btn ghost" type="button" disabled=${!canMark} title="把当前预览位置设为这段的结束" onClick=${() => mark("endUs")}>设为出点</button>
            ${Object.keys(range).length > 0 && html`<button class="btn ghost" type="button" disabled=${plan.busy}
                onClick=${() => saveMarks({})}>清除入点和出点</button>`}
        </div>
        <p class="hint num" aria-label="当前选段标记">入点 ${range.startUs === undefined ? "—" : timecode(range.startUs)} · 出点 ${range.endUs === undefined ? "—" : timecode(range.endUs)}</p>
        ${range.startUs !== undefined && range.endUs !== undefined && range.endUs <= range.startUs
            && html`<p class="hint">出点要在入点之后。</p>`}
        <button class="btn ghost" type="button" disabled=${!validRange || clips.length >= maxClips || plan.busy}
            title="把当前入点和出点之间的画面加到列表末尾" onClick=${add}>添加选段</button>
        ${clips.length > 0 && html`<ol class="facts" aria-label="手动选段顺序">${clips.map((clip, index) => {
            const name = runs.find(item => item.id === clip.runId && item.sourceSha256 === clip.sourceSha256)?.sourceName || "已保存素材";
            return html`<li key=${rangeKey(clip)}><div class="v">${name}</div>
                <span class="hint num">${timecode(clip.startUs)} – ${timecode(clip.endUs)}</span>
                <div class="actions-row">
                    <button class="btn ghost" type="button" disabled=${plan.busy || index === 0} title="让这段提前播放" aria-label=${`上移第 ${index + 1} 段`} onClick=${() => move(index, index - 1)}>上移</button>
                    <button class="btn ghost" type="button" disabled=${plan.busy || index === clips.length - 1} title="让这段延后播放" aria-label=${`下移第 ${index + 1} 段`} onClick=${() => move(index, index + 1)}>下移</button>
                    <button class="btn ghost" type="button" disabled=${plan.busy} title="从列表移除此段，原片仍保留" aria-label=${`移除第 ${index + 1} 段`} onClick=${() => save(clips.filter((_, i) => i !== index))}>移除</button>
                </div>
            </li>`;
        })}</ol>`}
        ${clips.length >= maxClips && html`<p class="hint">最多可保留 ${maxClips} 段。</p>`}
        <div class="actions-row"><button class="btn" type="button" disabled=${plan.busy || !clips.length}
            title="按列表顺序把选段放进剪辑时间轴" onClick=${plan.submit}>用选段开始剪辑</button></div>
        ${plan.busy && html`<p class="hint" role="status">正在准备剪辑…</p>`}
        ${(plan.message || notice) && html`<p class="hint" role="alert">${plan.message || notice}</p>`}
    </section>`;
}
