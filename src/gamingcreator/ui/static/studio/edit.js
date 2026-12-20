// Edit workspace, step 2: brief → plans as filmstrips → instant preview → export an MP4.
import {CampaignMemo} from "./activity.js";
import {h} from "../vendor/preact.module.js";
import {useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {EffectsPanel} from "./effects.js";
import {DirectionPanel} from "./direction.js";
import {ScriptFirst} from "./script-first.js";
import {usePrefill} from "./hub.js";
import * as client from "./api.js";
import "../preview-preference.js";
import {recordingRuns} from "./recordings.js";
import {editTimeline, shots, timeline, usePlanPlayer} from "./preview.js";
import {BeatSnap, ClipInspector, CommandDock, captionProblem, transitionProblem, useClipEditor} from "./clipedit.js";
import {AudioPanel, narrationProblem, useAudioPreview, useMusicCatalog} from "./audio.js";
import {BRIEF_PLATFORMS, BriefSentence, briefPlatforms, topicConflicts} from "./brief_sentence.js";
import {BriefKnowledge} from "./knowledge.js";
import {KnowledgeUses, PlanReasoningPanel, TopicCoverage} from "./planning.js";
import {CandidateScore, PLAN_STYLES, ProposalCard, ProposalComparison, SourcePreview} from "./proposal.js";
import {ProgramTrack} from "./multitrack.js";
import {SubtitlePreview, useSubtitlePreview, WordHighlightSwitch, wordHighlightDraft, asrWordsPayload} from "./subtitles.js";
import {OverlayPanel, OverlayPreview, overlayProblem} from "./overlays.js";
import {feedbackNote, matchesStructureFeedback, useStructureFeedback} from "./structure_feedback.js";
import {AdBatches, adBatchPlan} from "./ad_batches.js";

const html = htm.bind(h);

// A guard compares the draft with the saved parent, never with a moving preview.
function protectionConflict(editor, draft, flags) {
    const conflicts = [];
    const speed = clip => [clip.speed?.numerator ?? 1, clip.speed?.denominator ?? 1].join("/");
    const join = clip => [clip?.transitionIn?.type ?? "cut", clip?.transitionIn?.frames ?? 0].join("/");
    for (const [i, before] of editor.clips.entries()) {
        const first = i === 0 && flags.first;
        if (!first && !flags["clip:" + before.clipId]) continue;
        const after = draft.clips[i];
        if (!after || draft.replacements?.[before.clipId]
            || ["clipId", "startUs", "endUs"].some(key => before[key] !== after[key])
            || ["kind","start","end","x","y","size"].some(k=>before.camera?.[k]!==after.camera?.[k])
            || speed(before) !== speed(after) || join(before) !== join(after)
            || join(editor.clips[i+1]) !== join(draft.clips[i+1])) {
            const label = first ? "首镜" : `第 ${i + 1} 镜`;
            conflicts.push(label + "的画面、序号、入出点、速度、动效或转场设置已改变");
            break;
        }
    }
    if (flags.voice && ["assetJobId", "receiptSha256", "startFrame", "gainDb", "ducking"]
        .some(key => editor.narration?.[key] !== draft.narration?.[key])) {
        conflicts.push("旁白的录音、起点或混音已改变");
    }
    if (flags.order && (editor.clips.length !== draft.clips.length
        || editor.clips.some((clip, i) => clip.clipId !== draft.clips[i]?.clipId))) {
        conflicts.push("镜头数量或顺序已改变");
    }
    if (flags.captions && editor.subtitleOverrides?.some(saved =>
        draft.replacements?.[saved.clipId] ||
        !draft.subtitleOverrides.some(row => row.clipId === saved.clipId && row.text === saved.text))) {
        conflicts.push("已保存的手写字幕或隐藏字幕设置已改变");
    }
    if (flags.layers) {
        const layers = editor.overlays?.items || [];
        if (layers.length !== draft.overlays.length || layers.some((row, i) =>
            Object.keys(row).length !== Object.keys(draft.overlays[i]).length
            || Object.keys(row).some(key => JSON.stringify(row[key]) !== JSON.stringify(draft.overlays[i][key])))) {
            conflicts.push("叠加图层的内容、位置、时段或层序已改变");
        }
    }
    return conflicts.length ? conflicts.join("，") + "。请撤销相应改动或取消对应保护后再保存。" : "";
}

function useVersionProtection(editing, project, workId) {
    const {editor, base} = editing;
    const key = editing.status === "ready" && editor?.clips?.length
        ? "studio-protect-v1:" + JSON.stringify([project, workId, base.jobId, base.planId, editor.expectedParentReceiptSha256]) : "";
    const [local, setLocal] = useState(null);
    // Leaving the editor discards this draft. Browser reload keeps sessionStorage.
    useLayoutEffect(() => {
        setLocal(null);
        return () => {
            if (key) try { sessionStorage.removeItem(key); } catch {}
        };
    }, [key]);
    const stored = useMemo(() => {
        if (!key) return {};
        const baseline = Object.fromEntries((editor.versionProtection || []).map(name => [name, true]));
        try { return JSON.parse(sessionStorage.getItem(key)) || baseline; } catch { return baseline; }
    }, [key]);
    const flags = local?.key === key ? local.flags : stored;
    const toggle = (name, value) => {
        const next = {...flags, [name]: value};
        let temporary = false;
        try { sessionStorage.setItem(key, JSON.stringify(next)); } catch { temporary = true; }
        setLocal({key, flags: next, temporary});
    };
    const problem = key ? protectionConflict(editor, {...editing, narration: editing.audio.narration}, flags) : "";
    const ids = key ? editor.clips.map(clip => "clip:" + clip.clipId) : [];
    const selected = ["captions", "first", "layers", "order", "voice", ...ids]
        .filter(name => flags[name] === true).sort();
    const changed = !!key && selected.join() !== (editor.versionProtection || []).join();
    const fields = changed ? {versionProtection: selected} : {};
    const saved = () => {
        try { sessionStorage.removeItem(key); } catch {}
        setLocal({key, flags: Object.fromEntries((editor.versionProtection || []).map(name => [name, true]))});
    };
    return {key, flags, toggle, problem, changed, fields, saved, temporary: local?.key === key && local.temporary};
}

function ProtectionControls({guard, editor, disabled}) {
    if (!guard.key) return null;
    const choices = [["first", "保护首镜"], ["order", "保护镜头顺序"]];
    if (editor.subtitleOverrides?.length) choices.push(["captions", "保护已有字幕设置"]);
    if (editor.overlays?.items?.length) choices.push(["layers", "保护叠加图层"]);
    if (editor.narration) choices.push(["voice", "保护旁白"]);
    return html`<fieldset class="field" id="version-protection" tabindex="-1" disabled=${disabled}>
        <legend>版本保护</legend>
        <div class="actions-row">${choices.map(([id, label]) => html`<label>
            <input type="checkbox" checked=${!!guard.flags[id]}
                onChange=${event => guard.toggle(id, event.currentTarget.checked)} />${label}
        </label>`)}</div>
        <details>
            <summary>逐镜保护（已选 ${editor.clips.filter(clip => guard.flags["clip:" + clip.clipId]).length} 镜）</summary>
            <p class="hint">按已保存的序号保护素材、入出点、速度和两侧转场。前面镜头的时长变化会让本镜随之顺移，不锁定绝对时间。</p>
            <div class="actions-row" style=${{maxHeight: "12rem", overflowY: "auto"}}>
                ${editor.clips.map((clip, i) => html`<label key=${clip.clipId}>
                    <input type="checkbox" checked=${!!guard.flags["clip:" + clip.clipId]}
                        onChange=${event => guard.toggle("clip:" + clip.clipId, event.currentTarget.checked)} />保护第 ${i + 1} 镜
                </label>`)}
            </div>
        </details>
        <p class="hint">以当前保存的内容为准。可试改，有冲突时不能保存或导出。保存版本后，保护会随新版本保留。取消保护后保存也不会改动旧版。
            旁白、手写字幕和图层保存后可保护。
            ${guard.temporary ? "浏览器无法记录选择，刷新后需重新勾选。" : ""}</p>
    </fieldset>`;
}

const DRAFT = "studio-brief-v1";
const LAST = "studio-last-job-v1";
const MAX_PROPOSAL_PREVIEWS = 4;
const PROPOSAL_PANE_DRAG = "application/x-gamingcreator-proposal-pane";
const TYPES = [["feature_showcase", "玩法展示"], ["guide", "攻略"], ["campaign", "活动投稿"], ["commentary", "游戏解说"], ["live_cut", "实况精剪"], ["highlight", "高光"], ["ad", "广告/买量"]];
const BRIEF_LABELS = {game: "游戏", contentType: "类型", targetDuration: "秒数", platforms: "平台", objective: "创作目标", audience: "受众", tone: "语气", mandatoryTopics: "必讲内容", exclude: "避开内容"};
const DEFAULTS = {runIds: [], game: "", contentType: "feature_showcase", targetDuration: "60", platforms: ["bilibili"], objective: "整理已有素材中的玩法片段", audience: "新玩家", tone: "清楚简洁", mandatoryTopics: "", exclude: "", fps: "30"};
const MUSIC_PACE_BY_TYPE = new Map([
    ["feature_showcase", "lively"], ["campaign", "lively"], ["guide", "calm"], ["commentary", "calm"],
    ["live_cut", "cuts"], ["ad", "cuts"], ["highlight", "intense"],
]);
const MAX_MUSIC_CUTS = 1000;

const list = (text) => [...new Set(text.split(/[,，、\n]/).map((s) => s.trim()).filter(Boolean))];
const secondsText = (us) => `${(us / 1e6).toFixed(1)} 秒`;
function timecode(us) { const s = Math.max(0, Math.floor(us / 1e6)); return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; }

// J1 2026-11-11: a work is named when it is exported; the name labels the render in the lists
// and names the downloaded file. Empty means "game + date".
const stamp = () => new Date().toLocaleString("zh-CN", {month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false});
const workName = (draft) => (draft.workName || "").trim() || `${draft.game.trim() || "作品"} ${stamp()}`;
const fileName = (name) => `${name.replace(/[\\/:*?"<>|\s]+/g, "_").slice(0, 60) || "gamingcreator"}.mp4`;

function readDraft(project) {
    try {
        const all = JSON.parse(localStorage.getItem(DRAFT) || "{}");
        const {platform, platforms, ...fields} = all[project] || {};
        const targets = briefPlatforms(platforms, platform);
        return {...DEFAULTS, ...fields, ...(targets.length ? {platforms: targets} : {})};
    } catch { return {...DEFAULTS}; }
}
// The last plan or video opened per project comes back after a reload.
// Seconds of wall clock per second of finished video on this machine: median of the last five
// completed renders that record both times and a length (null when there is no history).
export function renderRate(jobs = []) {
    const rates = jobs.filter((j) => j.kind === "render" && j.status === "completed" && j.video?.durationSeconds > 0)
        .slice(0, 5).map((j) => (Date.parse(j.updatedAt) - Date.parse(j.createdAt)) / 1000 / j.video.durationSeconds)
        .filter((r) => Number.isFinite(r) && r > 0).sort((a, b) => a - b);
    return rates.length ? rates[Math.floor((rates.length - 1) / 2)] : null; // lower median
}

function renderStage(job) {
    if (job.kind !== "render" || job.status !== "running") return "";
    const {stage, completedClips:n, totalClips:total} = job.renderProgress || {};
    if (!Number.isSafeInteger(n) || !Number.isSafeInteger(total) || total <= 0 || n < 0 || n > total) return "";
    if (stage === "clips") return `已处理镜头 ${n}/${total}，`;
    if (n !== total) return "";
    if (stage === "encoding") return `镜头 ${n}/${total}，正在合成与编码，`;
    if (stage === "verifying") return "正在核验成片音画和来源，";
    return "";
}

function renderWaiting(job, rate = null, outputSeconds = 0) {
    const seconds = Math.max(0, Math.round((Date.now() - Date.parse(job.createdAt)) / 1000));
    const used = Number.isFinite(seconds) ? seconds : 0;
    const estimate = rate && outputSeconds > 0 ? Math.max(5, Math.round(rate * outputSeconds)) : null;
    const hint = estimate == null ? "" : used > estimate * 2 ? "，比平时慢，仍在处理" : `，按本机以往约需 ${estimate} 秒`;
    return `正在生成成片（${renderStage(job)}已用 ${used} 秒${hint}），可以先去别处，回来会接着显示。`;
}

function lastJob(project, value) {
    try {
        const all = JSON.parse(localStorage.getItem(LAST) || "{}");
        if (value === undefined) return all[project] || null;
        all[project] = value; localStorage.setItem(LAST, JSON.stringify(all));
        const key = `studio-conflict-v1:${project}`;
        const pin = JSON.parse(sessionStorage.getItem(key) || "null");
        if (pin && value && (pin.id !== value.id || (value.planId && pin.planId !== value.planId))) {
            sessionStorage.removeItem(key);
        }
    } catch { /* Storage may be disabled. */ }
    return null;
}
function writeDraft(project, draft) {
    try { const all = JSON.parse(localStorage.getItem(DRAFT) || "{}"); all[project] = draft; localStorage.setItem(DRAFT, JSON.stringify(all)); return true; } catch { return false; }
}

// Fit the entire output canvas in the viewer, including portrait exports.
function useOutputCanvas(stage, width, height) {
    const [bounds, setBounds] = useState({width: 0, height: 0});
    useEffect(() => {
        const element = stage.current;
        if (!element) return;
        const measure = () => setBounds({width: element.clientWidth, height: element.clientHeight});
        const observer = new ResizeObserver(measure);
        observer.observe(element); measure();
        return () => observer.disconnect();
    }, []);
    const scale = Math.min(bounds.width / width, bounds.height / height);
    return {width: width * scale, height: height * scale, scale};
}

function RevisionReview({comparison, project, backup, blocked, onSave, onClose}) {
    const dialog = useRef(null);
    useLayoutEffect(() => { dialog.current.showModal(); }, []);
    return html`<dialog ref=${dialog} aria-label="保存版本冲突" onCancel=${onClose}>
        <h3>同一方案已有新版本</h3>
        <p>最近保存 ${comparison.savedClips} 镜，当前草稿 ${comparison.draftClips} 镜。</p>
        <p>${comparison.differences.length ? "提交内容有差异的部分包括" + comparison.differences.join("、") : "两份提交的剪辑内容一致。"}</p>
        <a href=${client.studioJobLink(project, comparison.jobId)} target="_blank" rel="noopener">在新窗口查看已保存版本</a>
        ${backup && html`<p role="status">${backup}</p>`}
        <p class="hint">另存会从原方案生成独立版本，两份修改都会保留。</p>
        <div class="actions-row">
            <button class="btn ghost" onClick=${onClose}>保留草稿，继续编辑</button>
            <button class="btn" disabled=${blocked} onClick=${onSave}>另存为独立版本</button>
        </div>
    </dialog>`;
}

export function EditWorkspace({project, trialGame, libraryGame, onScriptVersion, active = true, workId = null, workControls = null, directionOpen, runs, availableRuns = runs, open, onWorksChanged, layout, basket, basketAt, onBasketSeen, planningSource, onPlanningSourceSeen, onFindMaterial = () => {}, gapPick = null, onDismissGap = () => {}, onAdvanceGap = () => {}, onAddMedia, onPublish = () => {}, onEditPublication, onDirtyChange = () => {}, onEditorLocation, renderSecondsPerSecond = null}) {
    const scope = workId ? `${project}:work:${workId}` : project;
    const alive = useRef(true);
    useEffect(() => () => { alive.current = false; work.current?.abort(); }, []);
    const [draft, setDraft] = useState(() => readDraft(scope));
    const structureFeedback = useStructureFeedback(scope);
    const [saved, setSaved] = useState("");
    const [planJob, setPlanJob] = useState(null);
    const [proposals, setProposals] = useState([]);
    const [proposalView, setProposalView] = useState(null);
    const latestProposal = proposals[0];
    const proposalScope = JSON.stringify([scope, latestProposal?.jobId, latestProposal?.plans?.[0]?.id]);
    const rawPreviews = proposalView?.scope === proposalScope ? proposalView.rows : [];
    const previewingProposal = rawPreviews.length > 0;
    const [planId, setPlanId] = useState("");
    const [musicPreferences, setMusicPreferences] = useState({});
    const [renderJob, setRenderJob] = useState(null);
    const [reopenedSize, setReopenedSize] = useState(null);
    const [mode, setMode] = useState("plan");
    const [busy, setBusy] = useState("");
    const [message, setMessage] = useState("");
    const [durationFeedback, setDurationFeedback] = useState(null);
    const [selectedShot, setSelectedShot] = useState(null);
    const [size, setSize] = useState("1280,720");
    const [subtitles, setSubtitles] = useState("none"), [subtitleStyle, setSubtitleStyle] = useState("standard");
    const [subtitleFont, setSubtitleFont] = useState(""), [subtitleColor, setSubtitleColor] = useState("#ffffff");
    const [wordHighlight, setWordHighlight] = useState(() => wordHighlightDraft(project));
    useEffect(() => { setWordHighlight(wordHighlightDraft(project)); }, [project]);
    const [overlayBusy, setOverlayBusy] = useState(false);
    const stage = useRef(null);
    const [canvasWidth, canvasHeight] = size.split(",").map(Number);
    const canvas = useOutputCanvas(stage, canvasWidth, canvasHeight);
    const planVideo = useRef(null), planVideoNext = useRef(null), resultVideo = useRef(null), work = useRef(null), restoring = useRef(null);
    const editing = useClipEditor(project, workId);
    const protection = useVersionProtection(editing, project, workId);
    const dirty = editing.dirty || protection.changed;
    const [command, setCommand] = useState(null);
    const commandRows = command?.rows;
    const setCommandRows = useCallback((rows, projection = null) => setCommand(current => rows
        ? {rows, projection, owner: "assistant"} : current?.owner === "assistant" ? null : current), []);
    const previewEffects = useCallback(patch => setCommand(current => patch
        ? {owner:"effects", rows:patch.clips, projection:{overlays:{items:patch.overlays}}, assets:patch.overlayAssets}
        : current?.owner === "effects" ? null : current), []);
    const setBeatRows = useCallback((rows, projection = null) => setCommand(current => current?.owner === "assistant" || current?.owner === "effects"
        ? current : rows ? {rows, projection, owner: "beat"} : null), []);
    const [commandOverlays, setCommandOverlays] = useState(null);
    const commandPreview = !!commandRows || !!commandOverlays;
    useLayoutEffect(() => { onDirtyChange(!!dirty || commandPreview); }, [dirty, commandPreview]);
    useLayoutEffect(() => () => onDirtyChange(false), []);
    const editorJobId = editing.base?.planId === planId ? editing.base.jobId : planJob?.jobId;
    useLayoutEffect(() => {
        onEditorLocation?.({project, workId, id: editorJobId, planId});
        return () => onEditorLocation?.(null);
    }, [onEditorLocation, project, workId, editorJobId, planId]);
    // A monotonic edit generation preserves changes even after an A/B/A roundtrip.
    const adoptionView = [project, workId, planJob?.jobId, planId, editing.clips, editing.subtitleOverrides, editing.audio, editing.replacements, editing.overlays, commandRows, commandOverlays];
    const adoptionGuard = useRef({view: adoptionView, generation: 0});
    if (adoptionView.some((value, index) => value !== adoptionGuard.current.view[index])) {
        adoptionGuard.current = {view: adoptionView, generation: adoptionGuard.current.generation + 1};
    }

    useEffect(() => {
        setDraft(readDraft(scope)); setPlanJob(null); setRenderJob(null); setPlanId(""); setMode("plan"); setProposals([]);
        const controller = new AbortController();
        const pending = lastJob(`${scope}:proposal`);
        if (pending) {
            setBusy("plan");
            void client.settle(pending.id, controller.signal).then(job => {
                if (controller.signal.aborted) return;
                if (job.projectId === project && job.kind === "plan" && job.status === "completed" && job.template) setProposals([job]);
                else setMessage(`方案未生成：${job.error?.message || client.jobStatus(job.status)}`);
            }).catch(error => { if (!controller.signal.aborted) setMessage(error.message); })
                .finally(() => { if (!controller.signal.aborted) setBusy(value => value === "plan" ? "" : value); });
        }
        return () => controller.abort();
    }, [scope]);
    const update = (patch) => { if (!alive.current) return; const next = {...draft, ...patch}; setDraft(next); setSaved(writeDraft(scope, next) ? "草稿已保存" : "浏览器不允许保存草稿"); };
    // "用片段篮生成方案" in Assets turns the basket option on.
    // Coming from the basket, the target length is the basket's distinct footage (J1: 24 s picked, 10 s target).
    const basketSeconds = distinctSeconds(basket);
    useEffect(() => { if (basketAt) { update({useBasket: true, ...(basket.items.length ? {targetDuration: String(basketSeconds)} : {})}); onBasketSeen(); } }, [basketAt]);
    useEffect(() => {
        if (planningSource?.project !== project || !availableRuns.some(run => run.id === planningSource.runId && run.completedEligible)) return;
        update({useBasket: false, runIds: [planningSource.runId]});
        onPlanningSourceSeen();
    }, [planningSource, project, availableRuns]);
    const fromBasket = !!draft.useBasket && basket.items.length > 0;

    // Abort polling of a previous job when another one is opened.
    const follow = useCallback(async (id, apply, onError = setMessage) => {
        work.current?.abort(); const controller = new AbortController(); work.current = controller;
        try { return await client.settle(id, controller.signal, (job) => { if (alive.current) apply(job); }); }
        catch (error) { if (!controller.signal.aborted) onError(error.message); return null; }
    }, []);

    const showPlan = useCallback((job, selectedPlanId = null, gapReturn = false) => {
        if (!alive.current) return;
        setPlanJob(job); setRenderJob(null); setReopenedSize(null); setMode("plan"); setSelectedShot(null); setDurationFeedback(null);
        const first = (job.plans || []).find((p) => (p.ready || gapReturn) && p.id === selectedPlanId) || (job.plans || []).find((p) => p.ready);
        if (gapReturn && first && !first.ready) setMessage("已返回原方案。方案还没有可编辑的镜头，可先补足素材并重新生成方案。");
        lastJob(scope, {id: job.jobId, kind: "plan", planId: first?.id || ""});
        setPlanId(first ? first.id : "");
    }, [project]);

    const seenOpen = useRef(null);
    useEffect(() => {
        if (!active || seenOpen.current === (open || scope)) return;
        seenOpen.current = open || scope;
        const target = open || lastJob(scope);
        if (!target) return;
        setProposalView(null);
        setMessage("正在打开…");
        void follow(target.id, (job) => {
            if (job.kind === "render" && ["pending", "running"].includes(job.status)) {
                // A render started before leaving or reloading: keep export busy and show progress.
                setBusy("render"); return setMessage(renderWaiting(job));
            }
            if (job.kind === "render" && job.status !== "completed") {
                setBusy(""); if (job.parentJobId) lastJob(scope, {id: job.parentJobId, kind: "parent"});
                return setMessage(`成片生成失败：${job.error?.message || job.status}`);
            }
            if (job.status !== "completed") return setMessage(job.status === "failed" ? `任务失败：${job.error?.message || ""}` : "处理中…");
            setMessage(""); if (job.kind === "render") setBusy("");
            if (job.kind === "plan") {
                if (target.planId && !job.plans?.some(plan => plan.id === target.planId)) {
                    return setMessage("原方案已不可用，请在作品任务中手动选择。");
                }
                showPlan(job, target.planId, target.gapReturn === true);
            }
            if (job.kind === "revision") {
                setReopenedSize(null);
                void reopenVersion(job);
            }
            if (job.kind === "render") {
                const {width, height} = job.artifact || {};
                const preset = height > width ? "720,1280" : width > height ? "1280,720" : null;
                setReopenedSize(preset ? {preset} : null);
                setRenderJob(job); setMode("result"); lastJob(scope, {id: job.jobId, kind: "render"});
                // Bring back the plans this video came from, so preview and re-export stay one click away.
                if (job.parentJobId) void client.job(job.parentJobId).then((parent) => {
                    if (!alive.current || parent.status !== "completed") return;
                    if (parent.kind === "revision") return reopenVersion(parent, false);
                    if (parent.kind !== "plan") return;
                    const renderedPlan = (parent.plans || []).find((p) => p.ready && p.id === job.artifact?.planId);
                    setPlanJob(parent); setPlanId(renderedPlan?.id || (parent.plans || []).find((p) => p.ready)?.id || "");
                }).catch(() => {});
            }
        });
    }, [active, open, scope]);

    // A saved version reopens with its edits, and with the plan job it started from.
    const reopenVersion = async (job, remember = true) => {
        const editor = await editing.load(job.jobId, job.editor?.planId || job.planId || "", "revision").catch(() => null);
        if (!alive.current || !editor) return;
        const root = editor.ancestry?.find(row => row.kind === "plan");
        const parent = root ? await client.job(root.jobId).catch(() => null) : null;
        if (!alive.current) return;
        if (parent?.kind !== "plan" || parent.projectId !== project || parent.jobId !== root.jobId
            || root.planId !== editor.planId || !parent.plans?.some(plan => plan.id === editor.planId && plan.ready)) {
            setMessage("无法核对该版本的原方案，请重新打开。"); return;
        }
        restoring.current = editor.planId; setPlanJob(parent); setPlanId(editor.planId);
        if (alive.current && remember) lastJob(scope, {id: job.jobId, kind: "revision"});
        return editor;
    };

    const generate = async () => {
        const eventIds = fromBasket ? basket.items.map((i) => i.eventId) : null;
        const runIds = fromBasket ? [...new Set(basket.items.map((i) => i.runId))]
            : recordingRuns(availableRuns.filter((r) => draft.runIds.includes(r.id)), draft.runIds).map((r) => r.id);
        if (!runIds.length) return setMessage("先在上面勾选至少一段录像。");
        if (!draft.game.trim()) return setMessage("请填写游戏名。");
        const brief = {game: draft.game.trim(), contentType: draft.contentType, platforms: draft.platforms, targetDuration: Number(draft.targetDuration),
            objective: draft.objective, audience: draft.audience, tone: draft.tone, mandatoryTopics: list(draft.mandatoryTopics), exclude: list(draft.exclude)};
        const conflicts = topicConflicts(brief);
        if (conflicts.length) return setMessage(`必讲内容和避开内容重复：${conflicts.join("、")}。请先修改需求。`);
        setBusy("plan"); setMessage("正在准备方案预览…");
        try {
            const preferred = structureFeedback.read();
            const accepted = await client.submit("plan", {projectId: project, ...(workId ? {workId} : {}), runIds, brief, fps: Number(draft.fps),
                template: draft.template || "recommended",
                ...(draft.contentType === "campaign" && draft.campaignNotes?.trim()
                    ? {campaignNotes: draft.campaignNotes.trim()} : {}),
                ...(matchesStructureFeedback(preferred, draft.contentType, draft.platforms[0]) ? {creatorFeedback: preferred.source} : {}), ...(eventIds ? {eventIds,
                clipRanges: basket.items.map(({runId, eventId, startUs, endUs}) => ({runId, eventId, startUs, endUs}))} : {})});
            if (!alive.current) return;
            lastJob(`${scope}:proposal`, {id: accepted.jobId});
            const done = await follow(accepted.jobId, () => {});
            if (!alive.current) return;
            if (done?.status === "completed") {
                client.forgetIntent("plan");
                setProposals(rows => [done, ...rows.filter(row => row.template !== done.template)].slice(0, 2));
                setMessage("方案预览已就绪。查看素材后，可选用并打开剪辑。");
            }
            else if (done) setMessage(`方案生成失败：${done.error?.message || done.status}`);
        } catch (error) { setMessage(`${error.message}。再次点击会复用同一请求，不会重复创建。`); }
        finally { setBusy(""); }
    };

    const plan = planJob?.plans?.find((p) => p.id === planId) || null;
    const fps = planJob?.fps || 30;
    // The confirmed reopen wins over an advisory rule, including when the parent arrives later.
    const ruleOrientation = reopenedSize ? null : planJob?.campaignRules?.fields?.orientation?.value;
    const rulePlanId = reopenedSize ? null : planJob?.jobId;
    useEffect(() => {
        if (reopenedSize) setSize(reopenedSize.preset);
        else if (ruleOrientation) setSize(ruleOrientation === "vertical" ? "720,1280" : "1280,720");
    }, [reopenedSize, ruleOrientation, rulePlanId]);
    // Choosing a plan loads its editable clips (unless a saved version of it was just reopened).
    useEffect(() => {
        if (!planJob || !plan?.ready) return;
        if (restoring.current === planId) { restoring.current = null; return; }
        void editing.load(planJob.jobId, planId, "plan");
    }, [planJob, planId]);
    const editable = editing.status === "ready";
    const exportClips = editable ? editing.clips : plan?.segments || [];
    const shownClips = useMemo(() => {
        if (!commandRows || !editable) return editable ? editing.clips : null;
        const byId = new Map(editing.clips.map((c) => [c.clipId, c]));
        const replaced = new Set(command?.projection?.replacements?.map(row => row.targetClipId));
        return commandRows.map((row) => {
            const clip = {...byId.get(row.clipId), ...row};
            if (replaced.has(row.clipId)) {
                delete clip.guideStep;
                delete clip.role;
                delete clip.topicUses;
                if (!row.candidateTopicEvidence) delete clip.candidateTopicEvidence;
            }
            return clip;
        });
    }, [commandRows, command?.projection, editable, editing.clips]);
    const items = useMemo(() => {
        if (!plan) return [];
        return (shownClips ? editTimeline(shownClips, fps, plan.id) : timeline(plan.segments || [], fps)).map(item => ({...item, sourceClock: runs.find(run => run.id === item.runId)?.sourceClock}));
    }, [shownClips, plan, fps, runs]);
    const changed = useMemo(() => {
        if (!commandRows || !shownClips) return new Set();
        // Compare merged source identities as well as timing. Plain timing commands
        // omit the source fields, and a deletion alone should not mark later clips.
        const key = c => JSON.stringify([c.runId, c.eventId, c.sourceSha256, c.startUs, c.endUs,
            c.speed?.numerator ?? 1, c.speed?.denominator ?? 1,
            c.transitionIn?.type ?? "cut", c.transitionIn?.frames ?? 0,c.camera]);
        const before = new Map(editing.clips.map(c => [c.clipId, key(c)]));
        const kept = new Set(shownClips.map(c => c.clipId));
        const expected = editing.clips.map(c => c.clipId).filter(id => kept.has(id));
        const swapped = new Set((command?.projection?.replacements || [])
            .filter(row => editing.replacements[row.targetClipId] !== row.candidateId)
            .map(row => row.targetClipId));
        return new Set(shownClips.filter((row, i) => swapped.has(row.clipId)
            || before.get(row.clipId) !== key(row) || expected[i] !== row.clipId).map(row => row.clipId));
    }, [commandRows, shownClips, command?.projection, editing.clips, editing.replacements]);
    const previewProblem = (shownClips ? transitionProblem(shownClips, fps) : "") || (items.some(item => !SourceClock.clockCandidates({sourceClock: item.sourceClock}).length) ? "素材源时钟不支持即时预览，请导出成片后观看" : "");
    const totalFrames = items.length ? items.at(-1).outStartFrame + items.at(-1).outFrames : 0;
    const matchesAdoptedEditor = editing.base?.planId === planId && (editing.base?.kind === "revision"
        ? editing.editor?.ancestry?.some(parent => parent.kind === "plan" && parent.jobId === planJob?.jobId)
        : editing.base?.jobId === planJob?.jobId);
    const musicType = planJob?.brief?.contentType;
    const defaultMusicPace = MUSIC_PACE_BY_TYPE.get(musicType);
    const musicDurationUs = defaultMusicPace && plan && editable && matchesAdoptedEditor && !commandPreview && fps
        ? Math.round(totalFrames * 1e6 / fps) : 0;
    const problem = editable ? protection.problem || captionProblem(editing.subtitleOverrides) || transitionProblem(editing.clips, fps) || narrationProblem(editing.audio, items.length ? items.at(-1).outStartUs + items.at(-1).outDurUs : 0, fps)
        || overlayProblem(editing.overlays, editing.overlayAssets, totalFrames, canvasWidth, canvasHeight) : "";
    const groups = useMemo(() => shots(items), [items]);
    const musicCuts = useMemo(() => {
        if (!musicDurationUs) return {cutUs: [], cutCount: 0};
        const cuts = new Set();
        for (let index = 1; index < items.length; index++) {
            const item = items[index], prior = items[index - 1];
            const continuous = prior.runId === item.runId && prior.endUs === item.startUs
                && prior.rate === item.rate && !item.transitionFrames;
            const us = Math.round(item.outStartUs);
            if (!continuous && us > 0 && us < musicDurationUs) cuts.add(us);
        }
        const ordered = [...cuts].sort((a, b) => a - b);
        const cutUs = ordered.length <= MAX_MUSIC_CUTS ? ordered : Array.from({length: MAX_MUSIC_CUTS},
            (_, i) => ordered[Math.round(i * (ordered.length - 1) / (MAX_MUSIC_CUTS - 1))]);
        return {cutUs, cutCount: ordered.length};
    }, [items, musicDurationUs]);
    const musicSuggestion = musicDurationUs ? {
        ...musicCuts, durationUs: musicDurationUs, timeline: items, contentType: musicType, defaultPace: defaultMusicPace,
        scope: JSON.stringify([scope, planJob.jobId, planId, editing.base.jobId, editing.editor?.expectedParentReceiptSha256]),
        preferences: musicPreferences[musicType],
        onPreference: patch => setMusicPreferences(current => ({...current, [musicType]: {...current[musicType], ...patch}})),
    } : null;
    const [playable, setPlayable] = useState({});
    useEffect(() => {
        let live = true;
        const rows = runs || [];
        (async () => {
            const next = {};
            for (const run of rows) {
                const original = run.videoUrl || client.mediaUrl(project, run.id);
                const preferProxy = globalThis.PreviewPreference?.get(run.mediaId) ?? true;
                const offered = client.choosePreview(original, run.proxyUrl, preferProxy);
                if (offered.source !== "proxy") {
                    next[run.id] = {url: offered.url, source: offered.source || "original", reason: null};
                    continue;
                }
                const result = await SourceClock.alignPreview(
                    SourceClock.clockCandidates({sourceClock: run.sourceClock}),
                    new URL(original, location.href).href,
                    new URL(offered.url, location.href).href,
                    true,
                );
                next[run.id] = {
                    url: result.url,
                    source: result.source,
                    reason: result.source === "original" ? result.reason : null,
                };
            }
            if (live) setPlayable(next);
        })();
        return () => { live = false; };
    }, [project, runs]);
    const previewClockNotice = Object.values(playable).map((item) => item.reason).find(Boolean);
    const urlFor = useCallback((runId) => {
        if (playable[runId]?.url) return playable[runId].url;
        const run = (runs || []).find((item) => item.id === runId);
        return client.choosePreview(run?.videoUrl || client.mediaUrl(project, runId), null).url;
    }, [project, runs, playable]);
    const player = usePlanPlayer(planVideo, items, urlFor, planVideoNext, previewProblem, active);
    useLayoutEffect(() => {
        if (active) return;
        player.stop(); resultVideo.current?.pause();
        stage.current?.querySelectorAll(".proposal-previews video").forEach(video => video.pause());
    }, [active, player.stop]);
    const captionPreview = useSubtitlePreview(project, editing, shownClips, subtitles, wordHighlight, command?.projection,
        {width:canvasWidth, height:canvasHeight, style:subtitleStyle});
    const previewNarration = command?.projection?.narration;
    const previewAudio = useMemo(() => previewNarration ? {...editing.audio, narration: previewNarration} : editing.audio,
        [editing.audio, previewNarration]);
    const music = useMusicCatalog();
    const [audioBusy, setAudioBusy] = useState(false);
    const draftRestoreAllowed = useRef(false);
    draftRestoreAllowed.current = !busy && !commandPreview && !audioBusy && !overlayBusy;
    const saveReason = !editable ? "正在读取可编辑镜头" : busy ? "任务正在处理，完成后可保存"
        : commandPreview ? "请先应用或取消创作助手的改动" : audioBusy ? "声音任务正在处理，完成后可保存" : overlayBusy ? "叠加素材正在处理，完成后可保存"
        : problem || (!dirty ? "修改镜头、声音或叠加后可保存新版本" : "");
    // The inspector has three pages so sound and export stay reachable while a clip is selected.
    const [inspTab, setInspTab] = useState("shot");
    usePrefill("inspector", setInspTab);
    const activeGap = gapPick && gapPick.target.project === project && gapPick.target.workId === workId
        && gapPick.target.id === editing.base?.jobId && gapPick.target.planId === editing.base?.planId ? gapPick : null;
    const extension = useRef(null);
    const extensionBlocked = !!editing.dirty || commandPreview || audioBusy || overlayBusy;
    const extensionContext = useRef(null);
    extensionContext.current = {gap: activeGap, base: editing.base, clipId: editing.selectedId, blocked: extensionBlocked};
    useEffect(() => {
        if (activeGap?.clipId && editing.clips.some(clip => clip.clipId === activeGap.clipId)) {
            editing.setSelectedId(activeGap.clipId); setInspTab("shot");
        }
    }, [activeGap]);
    const findGap = (text, targetPlanId = planId) => {
        if (!planJob || !targetPlanId) return;
        const base = matchesAdoptedEditor && editing.base?.planId === targetPlanId && editing.status === "ready" ? editing.base : null;
        onFindMaterial(text, {project, workId, id: base?.jobId || planJob.jobId, kind: base?.kind || "plan",
            planId: targetPlanId, clipId: base ? editing.selectedId || null : null,
            ready: planJob.plans.some(p => p.id === targetPlanId && p.ready),
            sourceRunIds: (base && editing.editor?.sourceRunIds) || planJob.sourceRunIds || []});
    };
    const [conflict, setConflict] = useState(null);
    const handleSaveError = (error, generation, gap = null) => {
        if (!alive.current || generation !== adoptionGuard.current.generation) return;
        const comparison = error.comparison;
        if (comparison && comparison.parentJobId === editing.base?.jobId && comparison.planId === editing.base?.planId
            && /^[0-9a-f]{64}$/.test(comparison.revisionGuard) && /^[0-9a-f]{32}$/.test(comparison.jobId)) {
            setConflict({comparison, generation, gap, backup: error.backup});
        }
        setMessage(error.message);
    };
    const extendGapSource = async (pick, revisionGuard = "new") => {
        const context = extensionContext.current;
        if (!context.base || context.gap !== pick || !context.clipId || context.blocked || busy || extension.current) return;
        const {base, clipId} = context;
        const {jobId, planId: selectedPlanId} = base;
        const generation = adoptionGuard.current.generation;
        const receipt = editing.editor.expectedParentReceiptSha256;
        const current = () => alive.current && adoptionGuard.current.generation === generation
            && extensionContext.current.gap === pick && extensionContext.current.base === base
            && extensionContext.current.clipId === clipId && !extensionContext.current.blocked;
        extension.current = context;
        setBusy("extend-source"); setMessage("正在核对录像及保存版本…");
        try {
            const quote = await client.api(`/api/creation/jobs/${encodeURIComponent(jobId)}/source-extension`,
                {planId: selectedPlanId, runId: pick.runId, eventId: pick.eventId, clipId});
            if (!current()) { if (alive.current) setMessage("当前剪辑已变化，请重新选择要补入的录像。"); return; }
            if (quote?.projectId !== project || quote.parentJobId !== jobId || quote.planId !== selectedPlanId
                || quote.expectedParentReceiptSha256 !== receipt || quote.sourceExtensionRunId !== pick.runId) {
                throw Error("录像来源或父版本已变化，请重新选择素材。");
            }
            const {projectId: _projectId, ...request} = quote;
            const accepted = await client.submitRevision({...request, ...protection.fields}, revisionGuard);
            if (!alive.current) return;
            const done = await follow(accepted.jobId, () => {});
            if (!alive.current) return;
            if (done?.jobId === accepted.jobId && ["completed", "failed", "interrupted", "cancelled"].includes(done.status)) accepted.clearBranch?.();
            if (done?.status !== "completed" || done.kind !== "revision" || done.jobId !== accepted.jobId
                || done.projectId !== project || done.parentJobId !== jobId) {
                throw Error(done?.error?.message || "未能核对纳入录像的新版本。");
            }
            onWorksChanged();
            if (!current()) { setMessage("录像已纳入新版本，当前编辑已保留。可从作品列表打开新版本。"); return; }
            const editor = await reopenVersion(done);
            if (!alive.current) return;
            if (!editor) throw Error("录像已纳入新版本。请从作品列表重新打开。");
            client.forgetIntent("revision");
            protection.saved();
            onAdvanceGap(pick, done.jobId, clipId);
            setMessage("录像已纳入方案。请确认是否用带回的片段替换镜头。");
        } catch (error) { if (current()) handleSaveError(error, generation, pick); }
        finally {
            extension.current = null;
            if (alive.current) setBusy(value => value === "extend-source" ? "" : value);
        }
    };
    const sound = useAudioPreview(player, previewAudio, fps, planVideo, music.tracks, `${project}:${editing.base?.jobId}:${editing.base?.planId}`, active);
    const thumb = useCallback((item) => (item?.evidenceIds?.[0] ? client.evidenceUrl(project, item.runId, item.evidenceIds[0]) : null), [project]);



    const [timelineMessage, setTimelineMessage] = useState("");
    const [timelineBusy, setTimelineBusy] = useState(false);
    const [timelineWithoutMusic, setTimelineWithoutMusic] = useState("");
    const timelineWork = useRef(null);
    const timelineReason = !plan?.ready || !editing.base || editing.status !== "ready" ? "先选择并读取已保存方案"
        : dirty ? "请先保存版本" : commandPreview ? "请先应用或取消创作助手的改动"
        : busy || audioBusy || overlayBusy ? "任务正在处理" : problem;
    const referenceRender = renderJob?.status === "completed" && renderJob?.parentJobId === editing.base?.jobId
        && renderJob.artifact?.planId === editing.base?.planId && renderJob.artifact?.receiptSha256
        ? {jobId: renderJob.jobId, expectedReceiptSha256: renderJob.artifact.receiptSha256} : null;
    const timelineView = [project, editing.base?.jobId, editing.base?.planId, size, adoptionGuard.current.generation, timelineReason, referenceRender?.expectedReceiptSha256];
    const timelineSelection = JSON.stringify(timelineView.slice(0, 3));
    const hasTimelineMusic = !!editing.audio?.mix?.bgm;
    const hasTimelineLayers = !!editing.overlays?.length && !!editing.editor?.expectedParentReceiptSha256;
    const includeTimelineMusic = hasTimelineMusic && timelineWithoutMusic !== timelineSelection;
    const timelineGuard = useRef({view: timelineView, generation: 0});
    if (timelineView.some((value, index) => value !== timelineGuard.current.view[index])) {
        timelineWork.current?.abort();
        timelineGuard.current = {view: timelineView, generation: timelineGuard.current.generation + 1};
    }
    useEffect(() => () => { timelineWork.current?.abort(); timelineGuard.current.generation++; }, []);
    const downloadTimeline = async (format) => {
        if (timelineReason || timelineBusy) return;
        const controller = new AbortController(); timelineWork.current = controller;
        const generation = timelineGuard.current.generation;
        const current = () => !controller.signal.aborted && generation === timelineGuard.current.generation;
        const base = editing.base;
        setTimelineBusy(true); setTimelineMessage("");
        try {
            const selectedSize = size.replace(",", "x");
            const selectedPlan = base.planId || planId;
            const query = new URLSearchParams({planId: selectedPlan, format, size: selectedSize});
            if (format !== "srt" && includeTimelineMusic) query.set("music", "include");
            const bundleFormat = format === "layers" || format === "mix";
            const response = bundleFormat
                ? await fetch("/api/creation/timeline-bundle", {method: "POST", headers: {"Content-Type": "application/json"}, signal: controller.signal, body: JSON.stringify({projectId: project, jobId: base.jobId, planId: selectedPlan,
                    expectedReceiptSha256: editing.editor.expectedParentReceiptSha256, size: selectedSize, includeMusic: includeTimelineMusic,
                    ...(format === "mix" ? {render: referenceRender} : {})})})
                : await fetch(`/api/creation/jobs/${encodeURIComponent(base.jobId)}/timeline?${query}`, {signal: controller.signal});
            if (!response.ok) {
                let detail; try { detail = await response.json(); } catch { /* HTTP status remains useful. */ }
                throw new Error(detail?.error?.message || detail?.message || `时间线下载失败（${response.status}）`);
            }
            const blob = await response.blob();
            if (!current()) return;
            const url = URL.createObjectURL(blob), link = document.createElement("a");
            const suffix = bundleFormat ? `-${format}.zip` : (format === "xmeml" ? "-premiere" : "") +
                (format !== "srt" && hasTimelineMusic && !includeTimelineMusic ? "-no-music" : "") +
                (format === "xmeml" ? ".xml" : `.${format}`);
            link.href = url; link.download = `gamingcreator-${base.jobId.slice(0, 8)}${suffix}`;
            document.body.append(link); link.click(); link.remove();
            setTimeout(() => URL.revokeObjectURL(url), 0);
            setTimelineMessage(format === "mix" ? "成片混音交接包已下载。" : format === "layers" ? "图层交接包已下载。" : format === "srt" ? "字幕 SRT 已下载。" : "时间线已下载，请在剪辑软件中复核。");
        } catch (error) { if (current()) setTimelineMessage(error.message); }
        finally { if (timelineWork.current === controller) { timelineWork.current = null; setTimelineBusy(false); } }
    };

    const saveVersion = async (revisionGuard = "new") => {
        if (protection.problem) { setMessage(protection.problem); return null; }
        const generation = adoptionGuard.current.generation;
        setBusy("save"); setMessage("正在保存版本…"); player.stop();
        try { const id = await editing.save((jobId) => follow(jobId, () => {}), revisionGuard, protection.fields); if (!alive.current) return null; protection.saved(); setMessage("已保存为新版本。"); onWorksChanged(); lastJob(scope, {id, kind: "revision"}); return id; }
        catch (error) { handleSaveError(error, generation); return null; }
        finally { setBusy(""); }
    };

    const adoptPlans = async (jobId, generation = adoptionGuard.current.generation) => {
        setBusy("adopt"); setMessage("正在登记动态方案，不会再次调用模型…"); player.stop();
        try {
            const done = await follow(jobId, () => {});
            if (!alive.current) return;
            onWorksChanged();
            if (adoptionGuard.current.generation !== generation) {
                setMessage("动态方案已登记到作品，当前编辑已保留，可稍后打开。"); return;
            }
            if (done?.status !== "completed") throw new Error(done?.error?.message || "动态方案未能登记完成");
            setCommand(null); showPlan(done); setMessage("");
        } catch (error) { setMessage(error.message); }
        finally { setBusy(value => value === "adopt" ? "" : value); }
    };

    const durationBlocked = mode !== "plan" || !!busy || editing.status !== "ready" || dirty || commandPreview || audioBusy || overlayBusy;
    const completeDuration = async (requestedPlan) => {
        if (durationBlocked || !canCompleteDuration(requestedPlan)) return;
        const generation = adoptionGuard.current.generation;
        const report = (text) => {
            if (alive.current) setDurationFeedback({planId: requestedPlan.id, text});
        };
        setBusy("complete"); report("正在用已保存的本地候选补足目标时长…"); player.stop();
        try {
            const job = await client.api("/api/creation/reasoning", {}, {body: {
                action: "complete_plan_duration", jobId: planJob.jobId, planId: requestedPlan.id,
            }});
            if (!alive.current) return;
            if (adoptionGuard.current.generation !== generation) {
                onWorksChanged(); report("补时任务已登记，当前编辑已保留。可在作品中查看任务进度。"); return;
            }
            const done = await follow(job.jobId, () => {}, report);
            if (!alive.current || !done) return;
            onWorksChanged();
            if (adoptionGuard.current.generation !== generation) {
                report("补时任务已保存在作品中，当前编辑已保留。"); return;
            }
            if (done.status !== "completed") throw new Error(done.error?.message || "方案补时未完成。");
            const completed = done.plans?.find((p) => p.id === requestedPlan.id);
            if (!completed?.ready) {
                const gap = completed?.gaps?.join("；") || "未找到可使用的补时方案";
                report(`补时结果：${gap}。当前方案已保留，可补选其他素材后生成方案。`); return;
            }
            setCommand(null); showPlan(done, completed.id); report("已使用补足目标时长的方案。");
        } catch (error) { report(error.message); }
        finally { setBusy(value => value === "complete" ? "" : value); }
    };

    const exportVideo = async () => {
        if (!plan?.ready || !planJob || problem) return;
        setProposalView(null);
        const [width, height] = size.split(",").map(Number);
        // Unsaved edits become a version first; the video is always rendered from a saved state.
        // Compare preview must not change the adopted plan or the render source.
        let source = {planJobId: planJob.jobId, planId: plan.id};
        if (editable && dirty) { const id = await saveVersion(); if (!id) return; source = {revisionJobId: id}; }
        else if (editable && editing.base?.kind === "revision") source = {revisionJobId: editing.base.jobId};
        setBusy("render"); setMessage("正在提交成片任务…"); player.stop();
        try {
            const accepted = await client.submit("render", {
                ...source, width, height, subtitleMode: subtitles,
                ...(subtitles === "burn" ? {
                    subtitleStyle,
                    ...(subtitleFont ? {subtitleFont} : {}),
                    ...(subtitleColor !== "#ffffff" ? {subtitleColor} : {}),
                    ...asrWordsPayload(wordHighlight, exportClips),
                } : {}),
            });
            if (!alive.current) return;
            // Naming is a label only; a failure here never blocks the render.
            void client.api("/api/creation/job-name", {}, {body: {jobId: accepted.jobId, name: workName(draft)}}).then(onWorksChanged).catch(() => {});
            // Remember the render at once, so leaving or reloading reopens it while it runs.
            lastJob(scope, {id: accepted.jobId, kind: "render"});
            const rate = renderSecondsPerSecond, outputSeconds = player.totalUs / 1e6;
            const done = await follow(accepted.jobId, (job) => { setRenderJob(job); if (job.status !== "completed") setMessage(renderWaiting(job, rate, outputSeconds)); });
            if (done?.status === "completed") { client.forgetIntent("render"); setMode("result"); setMessage(""); onWorksChanged(); lastJob(scope, {id: done.jobId, kind: "render"}); }
            else if (done) setMessage(`成片生成失败：${done.error?.message || done.status}`);
        } catch (error) { setMessage(`${error.message}。再次点击会复用同一请求，不会重复创建。`); }
        finally { setBusy(""); }
    };

    const result = renderJob?.status === "completed" ? renderJob.artifact : null;
    const publishJobId = result ? renderJob.jobId : null;
    useLayoutEffect(() => {
        onEditPublication?.({project, workId, jobId: publishJobId});
        return () => onEditPublication?.(null);
    }, [onEditPublication, project, workId, publishJobId]);
    const resultSrc = result ? client.sameOrigin(result.previewUrl, `/api/creation/jobs/${renderJob.jobId}/video`) : null;
    const resultDownload = result ? client.sameOrigin(result.downloadUrl, `/api/creation/jobs/${renderJob.jobId}/video`) : null;
    const resultNarrationText = result?.narrationTextUrl ? client.sameOrigin(result.narrationTextUrl, `/api/creation/jobs/${renderJob.jobId}/narration-text`) : null;
    // Why export is unavailable, shown next to the button (not only as a tooltip).
    const exportBlocker = !plan ? "先在左侧选择一个方案" : !plan.ready ? "这个方案有缺口，不能导出"
        : problem || (commandPreview ? "先应用或取消一句话修改" : audioBusy || overlayBusy ? "声音或叠加正在处理，稍候" : "");

    // Layout effect: the listener must see the new selection before the next key arrives
    // (a Delete pressed right after a click acted on the stale, empty selection).
    useLayoutEffect(() => {
        if (!active || previewingProposal) return;
        const onKey = (event) => {
            if (event.target.closest("input, textarea, select, [contenteditable]")) return;
            // Undo/redo edit the timeline, not the player, so they also work while the result shows.
            const key = event.key.toLowerCase();
            if ((event.ctrlKey || event.metaKey) && (key === "z" || key === "y") && editable && !commandPreview && !busy) {
                event.preventDefault();
                if (key === "y" || event.shiftKey) editing.ops.redo(); else editing.ops.undo();
                return;
            }
            if (mode !== "plan" || !items.length) return;
            if (event.key === " ") {
                if (event.defaultPrevented || event.target.closest('button, a[href], summary, [role="button"]')) return;
                event.preventDefault();
                player.toggle();
            }
            if ((event.key === "Delete" || event.key === "Backspace") && editing.selectedId && editable) {
                event.preventDefault();
                // Match the inspector: never change the version being saved or rendered.
                if (!busy && !commandPreview) editing.ops.remove(editing.selectedId);
                return;
            }
            if (event.key === "ArrowLeft" || event.key === "ArrowRight") { event.preventDefault(); void player.seek(player.outUs + (event.key === "ArrowLeft" ? -1 : 1) * (event.shiftKey ? 5e6 : 1e6), player.playing); }
        };
        addEventListener("keydown", onKey); return () => removeEventListener("keydown", onKey);
    }, [active, player, mode, items, editing, editable, commandPreview, busy, previewingProposal]);

    const cls = `work edit${layout.bin ? "" : " no-bin"}${layout.insp ? "" : " no-insp"}`;
    const selectedIndex = editable ? editing.clips.findIndex((c) => c.clipId === editing.selectedId) : -1;
    const selectedClip = editing.clips[selectedIndex];
    const [filledFields, setFilledFields] = useState([]);
    const sourceFor = id => {
        const run = runs.find(row => row.id === id);
        return {name: run?.sourceName || "已登记录像", url: client.choosePreview(run?.videoUrl || client.mediaUrl(project, id), null).url, clock: run?.sourceClock};
    };
    const previewSourceKey = row => JSON.stringify([proposalScope, row.runId, row.startUs, row.endUs]);
    const openProposalSource = (row, add) => {
        player.stop(); resultVideo.current?.pause();
        setProposalView(current => {
            const rows = add && current?.scope === proposalScope ? current.rows : [];
            if (rows.some(item => previewSourceKey(item) === previewSourceKey(row)) || rows.length >= MAX_PROPOSAL_PREVIEWS) return current;
            return {scope: proposalScope, rows: [...rows, row]};
        });
    };
    const canAddProposalSource = row => rawPreviews.length > 0 && rawPreviews.length < MAX_PROPOSAL_PREVIEWS
        && !rawPreviews.some(item => previewSourceKey(item) === previewSourceKey(row));
    const moveProposalSource = (sourceKey, targetKey) => setProposalView(current => {
        if (current?.scope !== proposalScope || sourceKey === targetKey) return current;
        const rows = [...current.rows];
        const from = rows.findIndex(row => previewSourceKey(row) === sourceKey);
        const to = rows.findIndex(row => previewSourceKey(row) === targetKey);
        if (from < 0 || to < 0) return current;
        rows.splice(to, 0, rows.splice(from, 1)[0]);
        return {...current, rows};
    });
    const compareEntries = proposals.length >= 2 ? proposals.map(job => ({jobId: job.jobId, plan: job.plans[0], fps: job.fps, show: () => {
        setProposalView(null);
        setProposals(rows => [job, ...rows.filter(row => row.jobId !== job.jobId)]);
        lastJob(`${scope}:proposal`, {id: job.jobId});
    }}))
        : (planJob?.plans || []).filter(p => p.ready).slice(0, 2).map(p => ({jobId: planJob.jobId, plan: p, fps}));
    const focusBrief = fields => {
        setFilledFields(fields);
        const form = document.getElementById("studio-brief-fields");
        if (form) {
            form.querySelector(".brief-details").open = true;
            form.querySelector(`[name="${fields[0]}"]`)?.focus();
        }
    };
    const selectedScore = selectedClip?.score && matchesAdoptedEditor && !editing.replacements[selectedClip.clipId]
        && plan?.segments.some(row => row.runId === selectedClip.runId && row.eventId === selectedClip.eventId
            && row.startUs <= selectedClip.startUs && row.endUs >= selectedClip.endUs)
        ? selectedClip.score : null;
    const seekClip = (clipId) => { const item = items.find((i) => i.clipId === clipId); if (item) { setProposalView(null); setMode("plan"); void player.seek(item.outStartUs, true); } };
    return html`<div class=${cls}>
        <aside class="panel" hidden=${!layout.bin} aria-label="需求与方案">
            <div class="panel-head">需求<span class="spacer"></span><span class="track-label">${saved}</span></div>
            <div class="panel-body">
                ${workControls}
                ${!plan && html`<p class="hint">整篇交给工作台剪，选「自动剪整片」。要逐句换镜，选「按稿找画面」。</p>`}
                ${plan?.ready && !busy && html`<p class="next-step">${result ? "成片已生成。点「下载 MP4」保存视频，或去发布页做封面和平台包。" : "先播放检查一遍。需要字幕就到右侧「导出」里选好，再点「导出成片」。"}</p>`}
                <${DirectionPanel} directionOpen=${directionOpen} width=${canvasWidth} height=${canvasHeight} tracks=${music.tracks} key=${scope} project=${project} workId=${workId} runs=${availableRuns} game=${draft.game.trim() || libraryGame}
                    blocked=${!!busy || dirty || commandPreview || audioBusy || overlayBusy} onOpen=${onScriptVersion} />
                <${ScriptFirst} project=${project} workId=${workId} runs=${availableRuns} game=${draft.game.trim()}
                    savedEditor=${active && workId && matchesAdoptedEditor && editing.status === "ready" ? editing.editor : null}
                    blocked=${!!busy || dirty || commandPreview || audioBusy || overlayBusy} onOpen=${onScriptVersion} />
                <${BriefSentence} key=${scope} project=${project} workId=${workId} draft=${draft} update=${update} runs=${availableRuns} onApply=${focusBrief} />
                <${Brief} key=${scope} project=${project} active=${active} libraryGame=${libraryGame} onAddMedia=${onAddMedia} runs=${availableRuns} draft=${draft} update=${update} busy=${busy} onGenerate=${generate} basket=${basket} filledFields=${filledFields} />
                ${latestProposal?.plans?.[0] && html`<${ProposalCard} key=${latestProposal.jobId} job=${latestProposal} plan=${latestProposal.plans[0]}
                    sourceFor=${sourceFor} disabled=${!!busy || overlayBusy || audioBusy || commandPreview}
                    onPreview=${openProposalSource} canAddPreview=${canAddProposalSource}
                    onAdopt=${() => {
                        if (dirty && !confirmLeave()) return;
                        setProposalView(null); setCommand(null); showPlan(latestProposal, latestProposal.plans[0].id);
                        lastJob(`${scope}:proposal`, null); setProposals([]); setMessage(""); onWorksChanged();
                    }} />`}
                <${ProposalComparison} entries=${compareEntries} sourceName=${id => sourceFor(id).name} />
                ${planJob && html`<div class="section-label">当前作品方案</div>`}
                <${CampaignMemo} notes=${planJob?.campaignNotes} />
                ${planJob && planJob.candidateCountReason ? html`<p class="note">${planJob.candidateCountReason}</p>` : null}
                ${planJob ? planJob.plans.map((p) => html`<${PlanCard} plan=${p} mandatoryTopics=${planJob.brief?.mandatoryTopics} fps=${fps} active=${p.id === planId} thumb=${thumb} onFind=${text => findGap(text, p.id)}
                    recommended=${planJob.creatorFeedback?.applied ? p.rankedByCreatorFeedback : p.mode}
                    durationBlocked=${durationBlocked} onComplete=${() => completeDuration(p)}
                    durationMessage=${durationFeedback?.planId === p.id ? durationFeedback.text : ""}
                    onPick=${() => { if (overlayBusy || audioBusy || busy) return; if (dirty && !confirmLeave()) return; if (p.id !== planId) setReopenedSize(null); setPlanId(p.id); setMode("plan"); setSelectedShot(null); setCommand(null); lastJob(scope, {id: planJob.jobId, kind: "plan", planId: p.id}); }} />`)
                    : null}
                ${adBatchPlan(planJob, project) && html`<${AdBatches} key=${JSON.stringify([scope, planJob.jobId, planJob.resultReceiptSha256])}
                    project=${project} planJob=${planJob} selectedPlanId=${planId}
                    revisionRefreshId=${editing.base?.kind === "revision" ? editing.base.jobId : ""}
                    dirty=${dirty || commandPreview} disabled=${!!busy || overlayBusy || audioBusy} onChanged=${onWorksChanged} />`}
                <${StructureFeedback} contentType=${draft.contentType} platform=${draft.platforms[0]} saved=${structureFeedback.saved} plan=${plan} job=${planJob} disabled=${!!busy}
                    update=${value => setSaved(structureFeedback.write(value) ? value ? "结构偏好已保存" : "结构偏好已清除" : "浏览器不允许保存结构偏好")} />
                ${planJob && planJob.sourceMode !== "manual" ? html`<${PlanReasoningPanel} key=${`${project}:${planJob.jobId}`} project=${project} jobId=${planJob.jobId}
                    runs=${availableRuns} onBrowse=${(run, sample) => onFindMaterial("", {
                        project, workId, id: editing.base?.jobId || planJob.jobId, kind: editing.base?.kind || "plan",
                        planId, browseCandidates: true, sourceRunIds: planJob.sourceRunIds || [], run, sample,
                    })}
                    disabled=${!!busy || dirty || commandPreview || audioBusy || overlayBusy} onAdopt=${adoptPlans} />` : null}
            </div>
        </aside>
        <div class="center">
            <section class="viewer" aria-label="预览窗">
                <div class="stage" ref=${stage} style=${{position: "relative"}}>
                    <div class="program-frame" hidden=${previewingProposal || mode !== "plan" || !items.length} style=${{position: "absolute", overflow: "hidden", left: "50%", top: "50%", transform: "translate(-50%, -50%)", width: `${canvas.width}px`, height: `${canvas.height}px`}}>
                    ${active && html`<video ref=${planVideo} hidden=${mode !== "plan" || !items.length} playsinline preload="metadata" onClick=${() => { if (!previewProblem) player.toggle(); }}></video><video ref=${planVideoNext} hidden=${mode !== "plan" || !items.length} playsinline preload="auto" onClick=${() => { if (!previewProblem) player.toggle(); }}></video>${sound}`}
                    ${editable ? html`<div class="overlay-scale" style=${{position: "absolute", pointerEvents: "none", left: 0, top: 0, width: `${canvasWidth}px`, height: `${canvasHeight}px`, transform: `scale(${canvas.scale})`}}>
                        <${SubtitlePreview} sidecarClips=${subtitles === "sidecar" ? shownClips : null} cues=${captionPreview.displayCues ?? captionPreview.cues} outUs=${player.outUs} styleName=${subtitles === "burn" ? subtitleStyle : "standard"}
                            font=${subtitles === "burn" ? subtitleFont : undefined} color=${subtitles === "burn" ? subtitleColor : undefined}
                            wordHighlights=${captionPreview.wordHighlights} subtitleSource=${captionPreview.subtitleSource} />
                        <${OverlayPreview} items=${commandOverlays ?? command?.projection?.overlays?.items ?? editing.overlays} assets=${command?.assets ?? editing.overlayAssets} outUs=${player.outUs} fps=${fps} width=${canvasWidth} height=${canvasHeight} />
                    </div>` : null}
                    </div>
                    ${!previewingProposal && mode === "plan" && (previewProblem || player.error) ? html`<div class="empty">${previewProblem || player.error}</div>` : null}
                    ${mode === "result" && resultSrc ? html`<video ref=${resultVideo} hidden=${previewingProposal} src=${resultSrc} controls playsinline preload="metadata" aria-label="成片预览" title="拖动播放器进度条定位成片"></video>` : null}
                    ${!previewingProposal && ((mode === "plan" && !items.length) || (mode === "result" && !resultSrc)) ? html`<div class="empty">在左侧选用方案后，在这里预览剪辑</div>` : null}
                    ${previewingProposal && html`<div class="proposal-previews" data-panes=${rawPreviews.length} aria-label="候选片段预览">
                        ${rawPreviews.map((row, index) => {
                            const key = previewSourceKey(row);
                            const moveBefore = index > 0 ? () => moveProposalSource(key, previewSourceKey(rawPreviews[index - 1])) : null;
                            return html`<${SourcePreview} key=${key} central=${true}
                                dragKit=${rawPreviews.length > 1 ? {type: PROPOSAL_PANE_DRAG, key, moveBefore,
                                    drop: draggedKey => moveProposalSource(draggedKey, key)} : null}
                                source=${{...row, ...sourceFor(row.runId)}} onClose=${() => setProposalView(current => ({
                                    ...current, rows: current.rows.filter(item => item !== row),
                                }))} onPlay=${video => {
                                    for (const other of video.closest(".proposal-previews").querySelectorAll("video")) {
                                        if (other !== video) other.pause();
                                    }
                                }} />`;
                        })}
                    </div>`}
                </div>
                <div class="transport">
                    ${previewingProposal ? html`<span class="badge">候选原片 · ${rawPreviews.length}/${MAX_PROPOSAL_PREVIEWS} 窗</span>` : mode === "plan"
                        ? html`<button class="icon-btn" disabled=${!items.length} onClick=${player.toggle}>${player.playing ? "暂停" : "预览方案"}</button>
                            <span class="tc">${timecode(player.outUs)} / ${timecode(player.totalUs)}</span>
                            <input class="preview-progress" type="range" min="0" max=${Math.max(0, Math.round(player.totalUs * fps / 1e6) - 1)}
                                value=${Math.max(0, Math.round(player.outUs * fps / 1e6))} disabled=${!player.totalUs || !!previewProblem}
                                aria-label="方案预览进度" aria-valuetext=${timecode(player.outUs)} title="拖动进度条定位方案预览"
                                onInput=${e => void player.seek((Number(e.currentTarget.value) / fps) * 1e6)} />
                            <span class="badge" title="直接播放原片，未渲染">即时预览·未渲染</span>
                            ${player.proxyHttpFallback ? html`<span class="hint" role="status" data-preview-clock-reason=${player.proxyFailReason || "proxy_http_failed"}>${SourceClock.previewClockReason(player.proxyFailReason || "proxy_http_failed")}</span>` : previewClockNotice ? html`<span class="hint" role="status" data-preview-clock-reason=${previewClockNotice}>${SourceClock.previewClockReason(previewClockNotice)}</span>` : null}`
                        : html`<span class="badge">成片</span>`}
                    <span class="spacer"></span>
                    ${result ? html`<div class="tabs"><button aria-selected=${!previewingProposal && mode === "plan"} onClick=${() => { setProposalView(null); setMode("plan"); }}>方案预览</button><button aria-selected=${!previewingProposal && mode === "result"} onClick=${() => { setProposalView(null); player.stop(); setMode("result"); }}>成片</button></div>` : null}
                    ${result && resultDownload ? html`<a class="btn ghost" href=${resultDownload} download=${fileName(renderJob.name || (draft.workName || "").trim() || `gamingcreator-${renderJob.jobId.slice(0, 8)}`)}>下载 MP4（${(result.sizeBytes / 1048576).toFixed(1)} MB）</a>` : null}
                    ${resultNarrationText ? html`<a class="btn ghost" href=${resultNarrationText} download="narration.txt">下载旁白文本</a>` : null}
                    ${result ? html`<button type="button" class="btn" onClick=${() => onPublish(renderJob.jobId)}>去发布：写标题和封面</button>` : null}
                    ${plan && exportBlocker && !busy ? html`<span class="hint" role="status" aria-label="导出状态">${exportBlocker}</span>` : null}
                    <button class="btn export-movie" disabled=${!plan?.ready || !!busy || audioBusy || overlayBusy || !!problem || commandPreview} title=${exportBlocker || (dirty ? "先保存为新版本，再渲染 MP4" : "按当前内容渲染 MP4")} onClick=${exportVideo}>${busy === "render" ? "正在生成…" : busy === "save" ? "正在保存…" : "导出成片"}</button>
                </div>
            </section>
            <${ProgramTrack} items=${items} totalUs=${player.totalUs} outUs=${player.outUs} thumb=${thumb} selectedId=${editing.selectedId} changed=${changed} preview=${!!commandRows} lanes=${editable ? audioLanes(previewAudio, music.tracks, fps, player.totalUs) : []}
                onLane=${() => setInspTab("sound")}
                onPick=${(item) => { setProposalView(null); editing.setSelectedId(item.clipId || ""); setInspTab("shot"); setMode("plan"); void player.seek(item.outStartUs, false); }}
                onTrim=${editable && !editing.pendingManualSwap && !commandPreview && !busy ? (id, field, seconds) => editing.ops.trim(id, field, seconds) : null}
                project=${project} sourceGainDb=${editable ? editing.audio?.mix?.sourceGainDb ?? 0 : 0}
                envelope=${editable && !editing.pendingManualSwap && !commandPreview && !busy ? {points: editing.audio.mix.sourceEnvelope || [], fps, totalFrames: Math.round(player.totalUs * fps / 1e6), onChange: editing.ops.envelope} : null}
                fps=${fps} sidecar=${subtitles === "sidecar"} cues=${captionPreview.cues} captionStatus=${captionPreview.status}
                onSeek=${(us) => { setMode("plan"); void player.seek(us, false); }}
                onOpenCaption=${(clipId, source) => { setInspTab(source === "narration" ? "sound" : "shot"); setMode("plan"); if (clipId) editing.setSelectedId(clipId); }}
                narrationMove=${editable && !editing.pendingManualSwap && !commandPreview && !busy && editing.status === "ready" && editing.audio?.narration && editing.audio?.asset ? {startFrame: editing.audio.narration.startFrame, durationSeconds: editing.audio.asset.durationSeconds, sampleCount: editing.audio.asset.sampleCount, sampleRate: editing.audio.asset.sampleRate, problem: narrationProblem(editing.audio, player.totalUs, fps), onMove: (frame) => editing.ops.narrationStart(frame), onStopPlayer: () => player.stop(), onCommitPreview: (frame) => void player.seek((frame / fps) * 1e6, true), editEpoch: editing.editEpoch, assetJobId: editing.audio.asset.assetJobId, receiptSha256: editing.audio.asset.receiptSha256, status: editing.status} : null}
                scope=${`${project}:${editing.base?.jobId}:${editing.base?.planId}`} />

        </div>
        <aside class="panel" hidden=${!layout.insp} aria-label="检查器">
            <div class="panel-head">检查器</div>
            <div class="tabs insp-tabs" role="tablist" aria-label="检查器页面">
                ${[["shot", "镜头"], ["overlay", "叠加"], ["sound", "声音"], ["export", "导出"]].map(([key, label]) => html`<button role="tab" aria-selected=${inspTab === key} onClick=${() => setInspTab(key)}>${label}</button>`)}
            </div>
            <div class="panel-body">
                ${message && html`<p class="note" role="status">${message}</p>`}
                ${active && conflict && conflict.generation === adoptionGuard.current.generation
                    && (!conflict.gap || conflict.gap === activeGap) && html`<${RevisionReview}
                        project=${project} comparison=${conflict.comparison} backup=${conflict.backup}
                        blocked=${conflict.gap ? extensionBlocked || !!busy : !!saveReason}
                        onClose=${() => { setConflict(null); setMessage(conflict.backup || "当前修改已保留，可继续编辑。"); }}
                        onSave=${() => {
                            setConflict(null);
                            const token = conflict.comparison.revisionGuard;
                            if (conflict.gap) void extendGapSource(conflict.gap, token);
                            else void saveVersion(token);
                        }} />`}
                <div hidden=${inspTab !== "export"}>
                <label class="form-row">作品名<input class="input" aria-label="作品名" maxLength="60" value=${draft.workName || ""} placeholder=${`默认：${draft.game.trim() || "作品"} + 日期`}
                    onInput=${(e) => update({workName: e.currentTarget.value})} /></label>
                <p class="hint">导出成片时用这个名字标记作品，并作为下载文件名。</p>
                <div class="field"><div class="k">专业时间线</div>
                    <p class="hint">三种格式均可交接镜头、源音和已保存的旁白与配乐。配乐按整帧循环。Premiere XML 中的字幕是定位标记，可同时下载 SRT 交接字幕轨。剪辑软件中的导入和混音需复核。</p>
                    <p class="hint">变速和叠化时，OTIO 和 Premiere XML 也不引用已确认缺失的原声轨；后续原声位置不变。</p>
                    <p class="hint">FCPXML 与 Premiere XML 分轨写入静态音量，OTIO 只记分贝值。原速直切、整帧入点且未自动压低时，两种 XML 都会在可核对的原声轨写入音量关键帧。仅有原声、剪口对齐整帧的变速直切，FCPXML 也可写入。请在剪辑软件里对照参考混音，核听音量变化。</p>
                    ${hasTimelineMusic ? html`<label class="check"><input type="checkbox" checked=${includeTimelineMusic} disabled=${!!timelineReason || timelineBusy} onChange=${(event) => setTimelineWithoutMusic(event.currentTarget.checked ? "" : timelineSelection)} />包含已保存的配乐</label>` : null}
                    <div class="actions-row">${[["fcpxml", "下载 FCPXML"], ["otio", "下载 OTIO"], ["xmeml", "下载 Premiere XML"], ["srt", "下载字幕 SRT"]].map(([format, label]) => html`<button class="btn ghost" disabled=${!!timelineReason || timelineBusy} title=${timelineReason || "下载已保存版本"} onClick=${() => downloadTimeline(format)}>${label}</button>`)}</div>
                    ${hasTimelineLayers ? html`<button class="btn ghost" disabled=${!!timelineReason || timelineBusy} onClick=${() => downloadTimeline("layers")}>下载图层交接包</button>
                        <p class="hint">ZIP 包含三种时间线和每层透明 MOV。解压后如需重链，请选择 layers 文件夹。文字图层可移动和裁切，字样保存在透明素材中。</p>` : null}
                    ${referenceRender ? html`<button class="btn ghost" disabled=${!!timelineReason || timelineBusy} onClick=${() => downloadTimeline("mix")}>下载成片混音交接包</button>
                        <p class="hint">ZIP 同时提供分轨和成片混音两种时间线。配乐勾选只影响分轨；分轨格式无法导出配乐时，混音 WAV 仍保留成片中的声音。</p>
                        <p class="hint">有音量关键帧或自动压低时另附 mix-automation.json，供对照分轨调整。它不是实测压低曲线，不会自动套用，请勿再对混音 WAV 加效果。</p>
                        <p class="hint">有烧录字幕存档时另附 captions.ass，保留原成片尺寸、样式和时间。请单独导入并核对字体，旧成片不会从 SRT 补造样式。</p>` : null}
                    <p class="hint" role="status" aria-label="时间线下载状态">${timelineReason || timelineMessage || (timelineBusy ? "正在下载…" : "下载当前已保存版本")}</p>
                </div>
                <div class="field">
                    <div class="k">导出设置（导出按钮在预览窗下方）</div>
                    <div class="pair even">
                        <label class="form-row">尺寸<select class="select" value=${size} onChange=${(e) => setSize(e.currentTarget.value)}><option value="1280,720">横屏 1280×720</option><option value="720,1280">竖屏 720×1280</option></select></label>
                        <p role="status" aria-label="字幕预览状态">${captionPreview.status}</p>
                        <label class="form-row">字幕<select class="select subtitle-choice" value=${subtitles} onChange=${(e) => setSubtitles(e.currentTarget.value)}><option value="none">不加字幕</option><option value="sidecar">导出 SRT</option><option value="burn">烧入并导出 SRT</option></select></label>
                        ${subtitles === "sidecar" && html`<p class="hint">SRT 导出整段字幕。要在画面上逐词显示，请选“烧入并导出 SRT”。</p>`}
                        ${subtitles === "burn" ? html`<${WordHighlightSwitch} project=${project} runs=${plan ? runs.filter(run => exportClips.some(clip => clip.runId === run.id)) : runs} draft=${wordHighlight} onChange=${setWordHighlight} />` : null}
                        ${subtitles === "burn" ? html`
                            <label class="form-row">字幕样式<select class="select" value=${subtitleStyle} onChange=${(e) => setSubtitleStyle(e.currentTarget.value)}><option value="standard">标准（细描边）</option><option value="large">大字（手机更清楚）</option><option value="boxed">半透明底框</option></select></label>
                            <label class="form-row">字幕字体<select class="select" value=${subtitleFont} onChange=${(e) => setSubtitleFont(e.currentTarget.value)}><option value="">默认</option><option value="yahei">微软雅黑</option><option value="simsun">宋体</option></select></label>
                            <p class="hint">优先使用所选本机字体，未安装会回退；预览字号以成片为准。</p>
                            <label class="form-row">字幕颜色<input type="color" value=${subtitleColor} onInput=${(e) => setSubtitleColor(e.currentTarget.value)} /></label>
                            <button type="button" class="btn ghost" disabled=${!subtitleFont && subtitleColor === "#ffffff"} onClick=${() => { setSubtitleFont(""); setSubtitleColor("#ffffff"); }}>恢复默认字体和颜色</button>` : null}
                    </div>
                </div>
                </div>
                ${plan && html`<div class="field"><div class="k">编辑状态</div>
                    <div class="v">${editing.status === "loading" ? "正在读取镜头…" : !editable ? `只能预览和导出${editing.reason ? `（${editing.reason}）` : ""}` : dirty ? "有未保存的修改" : editing.base?.kind === "revision" ? "已保存的版本" : "方案原样"}</div>
                    ${editable && html`<p class="hint" role="status" aria-label="镜头快照状态">${editing.draftError || editing.drafts.message}</p>
                        ${editing.drafts.payload && html`<div class="actions-row"><button class="btn ghost" disabled=${!!busy || editing.pendingManualSwap || commandPreview || audioBusy || overlayBusy} onClick=${() => { if (busy || commandPreview || audioBusy || overlayBusy) return; void editing.restoreDraft(confirmLeave, () => draftRestoreAllowed.current); }}>恢复镜头快照</button>
                        <button class="btn ghost" disabled=${!!busy || audioBusy || overlayBusy} onClick=${() => { if (busy || audioBusy || overlayBusy) return; editing.drafts.discard(); }}>丢弃镜头快照</button></div>`}`}
                    ${editing.pendingManualSwap && html`<p class="hint" role="status">请先保存版本或撤销本次手动试剪，再继续调整镜头、声音、字幕或图层。</p>`}
                    <${ProtectionControls} guard=${protection} editor=${editing.editor}
                        disabled=${!!busy || editing.pendingManualSwap || commandPreview || audioBusy || overlayBusy} />
                    ${problem && html`<p class="hint warn">${problem}</p>`}
                    ${editable && html`<p class="hint" role="status" aria-label="版本保存状态">${saveReason || "修改已就绪，可以保存新版本"}</p><div class="actions-row"><button class="btn ghost" disabled=${!!saveReason} title=${saveReason || "保存新版本"} onClick=${() => saveVersion()}>保存版本</button>
                        ${editing.base?.kind === "revision" && html`<button type="button" class="btn ghost" onClick=${() => {
                            const link = client.studioJobLink(project, editing.base.jobId);
                            void client.copyText(link, () => setMessage("已复制剪辑版本链接。"), () => setMessage(link));
                        }}>复制已保存版本的链接</button>`}
                        <button class="btn ghost" disabled=${!editing.canUndo || !!busy || commandPreview} title="Ctrl+Z" onClick=${() => editing.ops.undo()}>撤销一步</button>
                        <button class="btn ghost" disabled=${!editing.canRedo || !!busy || commandPreview} title="Ctrl+Shift+Z" onClick=${() => editing.ops.redo()}>重做</button>
                        <button class="btn ghost" disabled=${!dirty || !!busy} onClick=${() => { protection.saved(); editing.ops.reset(); }}>撤销修改</button></div>`}</div>`}
                <div hidden=${inspTab !== "shot"}>
                <${TopicCoverage} plan=${plan} clips=${matchesAdoptedEditor ? shownClips : null}
                    preview=${!!commandRows} onFind=${text => findGap(text, plan?.id)} onSeek=${seekClip} />
                ${activeGap && selectedIndex < 0 && html`<p class="hint" role="status">已带回「${activeGap.topic}」的片段。请在时间轴选择需要替换的镜头。</p>`}
                ${selectedIndex >= 0 && !commandPreview ? html`<fieldset aria-label="镜头编辑" disabled=${editing.pendingManualSwap || busy === "save" || busy === "render" || busy === "extend-source"} style=${{border: 0, padding: 0, margin: 0, minWidth: 0}}>
                    <${CandidateScore} score=${selectedScore} legend=${planJob?.scoring} />
                    <${ClipInspector} project=${project} editing=${editing} index=${selectedIndex} previewRole=${items[selectedIndex]?.role} onSeek=${seekClip} basket=${basket} manual=${planJob?.sourceMode === "manual"} gapPick=${activeGap && (!activeGap.clipId || activeGap.clipId === selectedClip?.clipId) ? activeGap : null} onDismissGap=${onDismissGap}
                        onExtendGapSource=${extendGapSource} extensionBlocked=${extensionBlocked || !!busy} /></fieldset>`
                    : plan ? html`<p class="hint">${planJob?.sourceMode === "manual" ? "点时间轴上的镜头，可以裁短、调速或换顺序。" : "点时间轴上的一个镜头，可以裁短、调速、换顺序或替换画面。"}</p><${PlanInspector} plan=${plan} groups=${groups} count=${items.length} totalUs=${player.totalUs} shot=${null} />` : html`<p class="note">选中方案后，这里显示它的时长、镜头和缺口。</p>`}
                </div>
                <div hidden=${inspTab !== "sound"} inert=${editing.pendingManualSwap || undefined}>
                ${editable ? html`<${AudioPanel} sketchActive=${active && layout.insp && inspTab === "sound" && !player.playing && !editing.pendingManualSwap}
                    workId=${workId} commandPreview=${commandPreview} musicSuggestion=${musicSuggestion}
                    shotNarrationDisabled=${!!busy || overlayBusy || !matchesAdoptedEditor}
                    musicSuggestionsDisabled=${!!busy} projectLibraryDisabled=${!!busy || commandPreview || !matchesAdoptedEditor} editing=${editing} project=${project}
                    game=${planJob?.brief?.game || ""} fps=${fps} totalUs=${player.totalUs} music=${music} onBusy=${setAudioBusy} />
                    <${BeatSnap} editing=${editing} blocked=${!!busy || editing.pendingManualSwap || command?.owner === "assistant" || !!commandOverlays} onPreview=${setBeatRows} />`
                    : html`<p class="note">${plan ? "这个方案还不能编辑声音（正在读取或只能导出）。" : "先在左侧选一个方案，再在这里加旁白和配乐。"}</p>`}
                </div>
                <div hidden=${inspTab !== "overlay"} inert=${editing.pendingManualSwap || undefined}>
                ${editable && matchesAdoptedEditor && html`<${EffectsPanel}
                    key=${JSON.stringify([project,workId,editing.base,editing.editEpoch,canvasWidth,canvasHeight])}
                    editing=${editing} workId=${workId} locks=${protection.flags} width=${canvasWidth} height=${canvasHeight}
                    blocked=${!!busy || audioBusy || overlayBusy || (commandPreview && command?.owner !== "effects")}
                    preview=${previewEffects} seek=${frame => { setMode("plan"); setProposalView(null); void player.seek(frame*1e6/fps,false); }} />`}
                ${editable ? html`<${OverlayPanel} key=${`${project}:${editing.base?.jobId}:${editing.base?.planId}`} editing=${editing} timeline=${items} fps=${fps} totalFrames=${totalFrames}
                    scriptPlan=${plan} runs=${availableRuns}
                    referenceRender=${!dirty && !audioBusy && !editing.pendingManualSwap ? referenceRender : null}
                    onCards=${frame => { setMode("plan"); setProposalView(null); void player.seek(frame * 1e6 / fps, false); }} canvasWidth=${canvasWidth} canvasHeight=${canvasHeight} onBusy=${setOverlayBusy} disabled=${!!busy || commandPreview || !matchesAdoptedEditor} />`
                    : html`<p class="note">选中可编辑的方案后，可以添加定时文字或PNG图片。</p>`}
                </div>
            </div>
        </aside>
    </div>
    <${CommandDock} editing=${editing} locks=${protection.flags}
        trial=${{game: trialGame, runs: availableRuns, active, workId, planJobId: planJob?.jobId, planWorkId: planJob?.workId || null,
            planGame: planJob?.brief?.game, disabled: dirty || audioBusy || overlayBusy || !matchesAdoptedEditor}} manual=${planJob?.sourceMode === "manual"} blocked=${!!busy || editing.pendingManualSwap || command?.owner === "effects"} showingPreview=${commandPreview} onPreview=${setCommandRows} onOverlayPreview=${setCommandOverlays} />`;
}

function audioLanes(audio, tracks, fps, totalUs) {
    const lanes = [], track = tracks.find((t) => t.trackId === audio.mix.bgm?.trackId);
    lanes.push(audio.narration && audio.asset
        ? {kind: "voice", label: `旁白 ${audio.asset.durationSeconds.toFixed(1)} 秒`, startUs: (audio.narration.startFrame / fps) * 1e6, durUs: audio.asset.durationSeconds * 1e6}
        : {kind: "voice", label: "旁白轨：未添加，点此添加", startUs: 0, durUs: 0});
    lanes.push(audio.mix.bgm
        ? {kind: "music", label: `配乐 ${track?.title || ""}`, startUs: 0, durUs: totalUs}
        : {kind: "music", label: "配乐轨：未添加，点此添加", startUs: 0, durUs: 0});
    return lanes;
}

export function confirmLeave(message = "当前方案有未保存的修改，切换会丢弃这些修改。继续吗？") {
    // window.confirm may be unavailable in some hosts; then keep the edits.
    try { return window.confirm(message); } catch { return false; }
}

const distinctSeconds = (basket) => Math.max(1, Math.round(basket.uniqueUs / 1e6));

function Brief({project, active, libraryGame, onAddMedia, runs, draft, update, busy, onGenerate, basket, filledFields}) {
    const usable = recordingRuns(runs, draft.runIds), basketSeconds = distinctSeconds(basket);
    const [previewId, setPreviewId] = useState(null);
    const previewRun = usable.find(run => run.id === previewId);
    const field = (name, label, props = {}) => html`<label class="form-row">${label}<input class="input" name=${name} value=${draft[name]} onInput=${(e) => update({[name]: e.currentTarget.value})} ...${props} /></label>`;
    return html`<form id="studio-brief-fields" class="brief" onSubmit=${(e) => { e.preventDefault(); void onGenerate(); }}>
        ${filledFields.length > 0 && html`<p class="note" role="status">已填入 ${filledFields.map(key => BRIEF_LABELS[key]).join("、")}。可以直接在这里修改。</p>`}
        ${basket.items.length ? html`<label class="check basket-option"><input type="checkbox" checked=${!!draft.useBasket} onChange=${(e) => update({useBasket: e.currentTarget.checked})} />
            <span>只用片段篮里的 ${basket.items.length} 段（共 ${(basket.totalUs / 1e6).toFixed(0)} 秒${basket.uniqueUs < basket.totalUs - 500000 ? `，去掉重叠后 ${basketSeconds} 秒` : ""}）</span></label>
            ${draft.useBasket && Math.abs(basketSeconds - Number(draft.targetDuration)) >= 2 ? html`<p class="hint warn" role="status" aria-label="时长提示">目标 ${draft.targetDuration} 秒，片段篮有 ${basketSeconds} 秒不重复的画面：${basketSeconds > Number(draft.targetDuration) ? "方案只会用其中一部分" : "方案会偏短"}。
                <button type="button" class="btn ghost" onClick=${() => update({targetDuration: String(basketSeconds)})}>改为 ${basketSeconds} 秒</button></p>` : null}` : null}
        <fieldset class="runs"><legend>录像${draft.useBasket && basket.items.length ? "（按片段篮自动选择）" : ""}</legend>
            ${usable.map((run) => html`<div class="actions-row" key=${run.id}><label class="check"><input type="checkbox" checked=${draft.runIds.includes(run.id)} disabled=${!!draft.useBasket && basket.items.length > 0}
                onChange=${(e) => update({runIds: e.currentTarget.checked ? [...draft.runIds, run.id] : draft.runIds.filter((id) => id !== run.id)})} /><span>${run.sourceName}</span></label>
                <button type="button" class="btn ghost" aria-label=${`预览录像 ${run.sourceName}`} onClick=${() => setPreviewId(previewId === run.id ? null : run.id)}>预览</button></div>`)}
            ${previewRun && html`<${SourcePreview} key=${previewRun.id} source=${{name: previewRun.sourceName, url: previewRun.videoUrl || client.mediaUrl(project, previewRun.id)}} onClose=${() => setPreviewId(null)} />`}
            ${!usable.length && html`<p class="note">${runs.length ? "生成语义方案需要已分析的素材。" : "添加视频，开始准备项目素材。"}</p>`}
            ${project && onAddMedia && html`<button class="btn ghost" type="button" onClick=${onAddMedia}>添加素材</button>`}
        </fieldset>
        ${field("game", "游戏", {placeholder: "例如：漫画群星：大集结", maxLength: 500})}
        ${libraryGame && html`<div class="library-choice">
            ${draft.game.trim() === libraryGame ? html`<p class="hint">与素材页知识库同名 · ${libraryGame}</p>`
                : html`<button type="button" class="btn ghost" disabled=${!!busy}
                    onClick=${() => update({game: libraryGame})}>使用素材页游戏「${libraryGame}」</button>`}
        </div>`}
        <${BriefKnowledge} game=${draft.game.trim()} active=${active}
            query=${[...list(draft.mandatoryTopics), draft.objective].join(" ").trim()} />
        <div class="pair">
            <label class="form-row">类型<select class="select" name="contentType" aria-label="类型" value=${draft.contentType} onChange=${(e) => update({contentType: e.currentTarget.value, template: "recommended"})}>${TYPES.map(([v, l]) => html`<option value=${v}>${l}</option>`)}</select></label>
            ${field("targetDuration", "秒数", {type: "number", min: 1, max: 86400})}
        </div>
        <label class="form-row">平台<select class="select" name="platforms" aria-label="平台" value=${draft.platforms[0]} onChange=${(e) => {
            const primary = e.currentTarget.value;
            update({platforms: [primary, ...draft.platforms.slice(1).filter(id => id !== primary)]});
        }}>${BRIEF_PLATFORMS.map(([v, l]) => html`<option value=${v}>${l}</option>`)}</select></label>
        <details class="group" open=${draft.platforms.length > 1 || undefined}><summary>同时出包的平台</summary>
            ${BRIEF_PLATFORMS.filter(([key]) => key !== draft.platforms[0]).map(([key, label]) => html`<label class="check">
                <input type="checkbox" checked=${draft.platforms.includes(key)} onChange=${(e) => update({
                    platforms: e.currentTarget.checked ? [...draft.platforms, key] : draft.platforms.filter(id => id !== key),
                })} /><span>${label}</span>
            </label>`)}
        </details>
        <details class="group brief-details"><summary>创作目标、受众和内容要求</summary>
            ${field("objective", "创作目标", {maxLength: 500})}
            ${field("audience", "受众", {maxLength: 500})}
            ${field("tone", "语气", {maxLength: 500})}
            ${field("mandatoryTopics", "必讲内容", {placeholder: "用逗号分隔"})}
            ${field("exclude", "避开内容", {placeholder: "用逗号分隔"})}
        </details>
        ${draft.contentType === "campaign" && html`<details class="group"><summary>活动规则备忘（可选）</summary>
            <label class="form-row">投稿前要人工核对的事项<textarea class="input campaign-notes" rows="3" maxLength="1000" value=${draft.campaignNotes || ""}
                onInput=${e => update({campaignNotes: e.currentTarget.value})} /></label>
            <p class="hint">随需求草稿保存。预览方案时固定一份，发布页可回看；修改后请重新生成方案。投稿平台和时长请在上方填写。</p>
        </details>`}
        <label class="form-row">剪辑结构<select class="select" aria-label="剪辑结构" value=${draft.template || "recommended"} onChange=${e => update({template: e.currentTarget.value})}>
            ${PLAN_STYLES.map(([value, label]) => html`<option value=${value}>${label}</option>`)}
            ${draft.contentType === "ad" && html`<option value="ad-evidence-demo">广告演示版</option><option value="ad-variants">广告双版本</option>`}
        </select></label>
        <button class="btn wide preview-proposal" type="submit" disabled=${!!busy}>${busy === "plan" ? "正在准备…" : "预览剪辑方案"}</button>
    </form>`;
}

// P024: a topic the footage lacks gets a one-click search in the Assets workspace.
const gapExplanations = [
    "（素材记录中未找到，请补充画面或在旁白说明）", "（素材中已有描述，本版未排入，请加镜头或延长时长）",
    "（请预览核对或补充镜头）", "（可在旁白或字幕里讲，或补充画面）",
];
export function gapTopics(plan, mandatoryTopics = []) {
    const missing = (plan.topicCoverage || []).filter(row => ["missing", "available"].includes(row.status))
        .map(row => row.topic);
    const topics = new Set(missing);
    const saved = new Set([...mandatoryTopics, ...missing]);
    for (const note of [...(plan.gaps || []), ...(plan.advisories || [])]) {
        const raw = /^(?:主题(?:缺少|未在)[^：]*|缺少主题映射)：(.+)$/s.exec(note)?.[1].trim();
        if (!raw) continue;
        // Parentheses can be part of the topic. Only remove a known generated
        // explanation, and never strip an exact topic in the saved brief.
        const suffix = !saved.has(raw) && gapExplanations.find(text => raw.endsWith(text));
        const topic = suffix ? raw.slice(0, -suffix.length).trim() : raw;
        if (topic) topics.add(topic);
    }
    return [...topics];
}
const canCompleteDuration = (plan) => plan?.ready && plan.id.startsWith("dynamic-") && plan.actualFrames < plan.targetFrames;

function AssemblyHistory({plan, fps}) {
    const origin = plan.scriptOrigin;
    if (!origin || origin.schemaVersion !== "script-first-origin-v1"
        || origin.verification !== "registered-intervals-and-narration-clock-v1") return null;
    const labels = {matched:"按词命中", screenText:"画面文字线索", filename:"文件名线索", inferred:"排除法推测", duration:"仅按时长"};
    const counts = Object.entries(labels).map(([method, label]) =>
        label + " " + origin.methods.filter(m => m === method).length + " 镜").join(" · ");
    return html`<details class="group">
        <summary>首版取景记录 · 按稿自动粗剪</summary>
        <p class="hint">工作台申报：${counts}。仅记录初始方案，后续修订可能不同。</p>
        <p class="hint">服务端核对原片区间与本机旁白逐句时钟，未复算取景算法或验证画面含义。
            共 ${origin.outputFrames} 帧，含无旁白收尾 ${origin.tailFrames} 帧。${origin.methods.includes("inferred") ? "排除法推测可能不符，请回看原片。" : ""}</p>
        ${origin.screenText && html`<p class="hint">以下是建立初版时核对的同一原片时钟文字，不是动作理解，也不代表缓存仍存在。</p>
            ${origin.screenText.witnesses.map(hit => html`<p key=${hit.index}>第 ${hit.index + 1} 镜 · 「${hit.word}」·
                ${(hit.frameUs / 1e6).toFixed(3)} 秒 · 采样帧 ${hit.frameSha256.slice(0,10)} · 报告 ${hit.reportSha256.slice(0,10)}</p>`)}`}
        <ol>${plan.segments.map((item,i) => html`<li key=${i}>${timecode(item.outputStartFrame / fps * 1e6)} ·
            ${labels[origin.methods[i]]} · 原片 ${item.sourceSha256.slice(0,10)} ·
            ${(item.startUs/1e6).toFixed(3)}–${(item.endUs/1e6).toFixed(3)} 秒</li>`)}</ol>
    </details>`;
}

function PlanCard({plan, mandatoryTopics, fps, active, thumb, recommended, onPick, onFind, onComplete, durationBlocked, durationMessage}) {
    const items = timeline(plan.segments || [], fps), groups = shots(items);
    const topics = gapTopics(plan, mandatoryTopics);
    const total = items.length ? items.at(-1).outStartUs + items.at(-1).outDurUs : 0;
    const title = plan.title || plan.structure;
    const short = canCompleteDuration(plan);
    return html`<article class="plan-card" data-plan-id=${plan.id}><button class="plan" aria-current=${active} disabled=${!plan.ready} onClick=${onPick} title=${plan.ready ? "选中后在预览窗播放" : "方案有缺口，不能选择"}>
        <span class="plan-title">${recommended ? html`<span class="badge rec">${plan.rankedByCreatorFeedback ? "按你的偏好推荐" : "推荐"}</span>` : null}${title}</span>
        <span class="plan-meta">${secondsText(total)}${short ? ` · 目标 ${(plan.targetFrames / fps).toFixed(1)} 秒` : ""} · ${groups.length} 个镜头${groups.length !== items.length ? `（${items.length} 段）` : ""} · 平均 ${(total / 1e6 / Math.max(1, groups.length)).toFixed(1)} 秒</span>
        <span class="strip">${groups.slice(0, 8).map((g) => { const src = thumb(g.items[0]); return html`<span style=${{backgroundImage: src ? `url("${src}")` : "none"}}></span>`; })}</span>
        ${!plan.ready && html`<span class="plan-gap">缺口：${(plan.gaps || []).join("；")}</span>`}
    </button><${AssemblyHistory} plan=${plan} fps=${fps} />${short || durationMessage ? html`<div class="plan-duration">
        ${short && html`<button type="button" class="btn ghost"
            aria-label=${`${title} · 补时后使用`} title="用已保存的本地候选补时" disabled=${durationBlocked} onClick=${onComplete}>补时后使用</button>`}
        <div role="status">${durationMessage && html`<p class="hint">${durationMessage}</p>`}</div>
    </div>` : null}
    ${topics.length ? html`<div class="actions-row gap-find">${topics.map((t) => html`<button type="button" class="btn ghost" onClick=${() => onFind(t)}>在素材里找「${t}」</button>`)}</div>` : null}</article>`;
}

function StructureFeedback({contentType, platform, saved, plan, job, disabled, update}) {
    const canRecord = job?.feedbackReceiptSha256 && plan?.ready && job.brief?.contentType === contentType;
    const remember = () => update({
        contentType,
        label: plan.title || plan.structure,
        source: {sourceJobId: job.jobId, sourcePlanId: plan.id, sourceReceiptSha256: job.feedbackReceiptSha256},
    });
    const note = feedbackNote(job);
    return html`${canRecord || saved ? html`<div class="actions-row" role="group" aria-label="方案结构反馈">
        ${canRecord && html`<button class="btn ghost" type="button" disabled=${disabled} onClick=${remember}>下次优先用此结构</button>`}
        ${saved && html`<button class="btn ghost" type="button" disabled=${disabled} onClick=${() => update(null)}>清除结构偏好</button>`}
    </div>` : null}
    ${saved && html`<p class="hint" role="status">${matchesStructureFeedback(saved, contentType, platform) ? "本作品同类型方案优先" : "其他类型或平台的偏好"}：${saved.label}</p>`}
    ${note && html`<p class="hint" role="status">${note}</p>`}`;
}

// J1 2026-11-11: drag the selected shot's edges to trim it, as in PR/AE. Dragging moves the
// source in/out point; the trim operation clamps to the shot's source bounds and one drag is
// one undo step.
function PlanInspector({plan, groups, count, totalUs, shot}) {
    return html`
        <div class="field"><div class="k">方案</div><div class="v">${plan.structure}</div></div>
        <${KnowledgeUses} uses=${plan.knowledgeUses} />
        <div class="field"><div class="k">时长与镜头</div><div class="v num">${secondsText(totalUs)} · ${groups.length} 个镜头${count && count !== groups.length ? `（${count} 段）` : ""}</div></div>
        ${(plan.advisories || []).length ? html`<div class="field"><div class="k">提醒</div><ul class="facts">${plan.advisories.map((a) => html`<li>${a}</li>`)}</ul></div>` : null}
        ${shot ? html`<div class="field"><div class="k">选中镜头 · 成片 ${timecode(shot.outStartUs)} 起 ${(shot.outDurUs / 1e6).toFixed(1)} 秒</div>
            <ul class="facts">${shot.items.map((i) => html`<li>${i.role ? `【${i.role}】` : ""}原片 ${(i.startUs / 1e6).toFixed(1)} 秒：${i.scriptDraft || "无描述"}</li>`)}</ul></div>`
        : html`<p class="note">点下方时间轴上的镜头，查看它取自原片哪里、描述是什么。</p>`}
        <p class="note">${plan.scriptOrigin ? "此方案来自整片粗剪流程，原片区间与初始旁白逐句时长已核对，画面含义请自行回看。"
            : plan.id === "manual" ? "此方案使用已登记的原片区间，未记录选段方式。导出前可在时间轴上预览和调整。" : "镜头已按画面描述排序，点播放查看效果。"}</p>`;
}
