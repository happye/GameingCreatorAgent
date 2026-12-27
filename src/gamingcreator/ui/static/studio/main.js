// Studio shell: design system, workspaces, the Assets workspace
// (recordings → viewer + event timeline + inspector) and the Edit workspace (edit.js).
import {h, render} from "../vendor/preact.module.js";
import {useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import "../source-clock.js";
import "../preview-preference.js";
import {BasketList, ClipSearch, sourceRangeItem, sourceRangeRun, uniqueLength, useBasket} from "./basket.js";
import {ImportRecordings, NewStudioProject, OpenStudioProject, SelectedAnalysis} from "./media-preparation.js";
import {LocalShotSegments, ShotMarkers, ShotStatus, useShotBoundaries} from "./shot-boundaries.js";
import {SourceFilmstrip} from "./source-filmstrip.js";
import {FrameText, useFrameText} from "./frame-text.js";
import {KnowledgePanel} from "./knowledge.js";
import {ActionReview} from "./action-review.js";
import {Crosscut} from "./crosscut.js";
import {ManualSelection} from "./manual-selection.js";
import {BatchAnalysis} from "./batch-analysis.js";
import {ProjectCoverageGaps} from "./analysis.js";
import {EventDetailCheck} from "./search-detail-check.js";
import {SavedObservations} from "./saved-observations.js";
import {SourceInventory} from "./source-inventory.js";
import {ProxyBatchTools} from "./proxy-batch.js";
import {PanelResizers} from "./panel-layout.js";
import {PublishWorkspace} from "./publish.js";
import {confirmLeave, renderRate} from "./edit.js";
import {WorksWorkspace} from "./works.js";
import {availableVersions, clipSelection, groupRecordings, pendingRecordings} from "./recordings.js";
import {unanalyzedBasketNote} from "./guidance.js";
import {CommandPalette, HubWorkspace, NoProject, attentionItems, useHubNavigation} from "./hub.js";

const html = htm.bind(h);
const STORE = "studio-v1";
const WORKSPACES = [["home", "总览"], ["assets", "素材"], ["edit", "剪辑"], ["deliver", "发布"]];
const KIND = {render: "成片", plan: "方案", revision: "剪辑版本", publication: "封面与文案", package: "平台预览包", narration: "旁白"};
const canPreviewRun = run => run.completedEligible || run.preparedPreview;
const canOpenWork = (job) => job.status === "completed" && ["plan", "revision", "render", "publication", "package"].includes(job.kind);
const jobArea = kind => ["publication", "package"].includes(kind) ? "deliver" : "edit";

function WorkspacePage({id, active, children}) {
    const panel = useRef(null);
    useLayoutEffect(() => {
        if (!active) panel.current?.querySelectorAll("video, audio").forEach(media => media.pause());
    }, [active]);
    return html`<div ref=${panel} class="studio-workspace" data-workspace=${id} hidden=${!active}
        style=${{display:"contents"}} onPlayCapture=${event => { if (!active) event.target.pause?.(); }}>${children}</div>`;
}

function readJobLink() {
    const params = new URLSearchParams(location.search);
    const project = params.get("project"), id = params.get("job");
    if (!params.has("job")) {
        if (!params.has("project")) return null;
        return {assetsOnly: true, project: params.getAll("project").length === 1 ? project : null};
    }
    return params.getAll("project").length === 1 && project && params.getAll("job").length === 1 && /^[a-f0-9]{32}$/.test(id)
        ? {project, id} : {};
}

function loadPrefs() { try { return JSON.parse(localStorage.getItem(STORE) || "{}") || {}; } catch { return {}; } }
function savePrefs(value) { try { localStorage.setItem(STORE, JSON.stringify(value)); } catch { /* Storage may be disabled. */ } }

async function includeExistingProject(projects, target, signal) {
    if (projects.some((item) => item.path === target)) return;
    // Discovery lists direct project folders. Inspect a saved nested project by its exact path.
    await client.runs(target, signal);
    projects.push({path: target, name: target.split("/").filter(Boolean).at(-1)});
}
const seconds = (us) => us / 1e6;
function timecode(us) {
    const total = Math.max(0, Math.floor(us / 1e3)), ms = total % 1000, s = Math.floor(total / 1000);
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}.${String(ms).padStart(3, "0")}`;
}

// Run one request at a time per slot; a newer request aborts the older one so late replies never land.
function useLatest() {
    const ref = useRef(null);
    return useCallback(async (task) => {
        ref.current?.abort(); const controller = new AbortController(); ref.current = controller;
        try {
            const value = await task(controller.signal);
            return controller.signal.aborted ? {ok: false, aborted: true} : {ok: true, value};
        }
        catch (error) { return controller.signal.aborted ? {ok: false, aborted: true} : {ok: false, error}; }
    }, []);
}

function App() {
    const consumedOpen = useRef(new WeakSet());
    const prefs = useMemo(loadPrefs, []);
    const initialLink = useMemo(readJobLink, []);
    const pendingLink = useRef(initialLink);
    const [linkStatus, setLinkStatus] = useState(initialLink ? "正在打开指定作品…" : "");
    const [workspace, setWorkspace] = useState(() => {
        if (!initialLink) return prefs.workspace || "assets";
        const saved = history.state?.studioArea;
        if (initialLink.assetsOnly && initialLink.project && saved?.project === initialLink.project
            && ["home", "assets", "edit", "deliver"].includes(saved.workspace)) return saved.workspace;
        return "assets";
    });
    const [searchSeed, setSearchSeed] = useState(null);
    const [gapPick, setGapPick] = useState(null);
    const advanceGap = (pick, id, clipId) => setGapPick(current => current === pick
        ? {...current, clipId, target: {...current.target, id, clipId, kind: "revision"}} : current);
    const dirtyRef = useRef({edit: false, deliver: false});
    const editorLocation = useRef(null);
    const onEditorLocation = useCallback(value => { editorLocation.current = value; }, []);
    const onEditDirty = useCallback(value => { dirtyRef.current.edit = value; }, []);
    const onDeliverDirty = useCallback(value => { dirtyRef.current.deliver = value; }, []);
    const leave = useCallback((fn, area = null) => {
        const dirty = area ? dirtyRef.current[area] : Object.values(dirtyRef.current).some(Boolean);
        if (dirty && !confirmLeave(area === "deliver"
            ? "发布信息有未保存的修改。确认切换发布对象吗？" : undefined)) return false;
        pendingLink.current = null;
        setLinkStatus("");
        fn();
        return true;
    }, []);
    const leaveEdit = useCallback(fn => leave(fn, "edit"), [leave]);
    const leaveDeliver = useCallback(fn => leave(fn, "deliver"), [leave]);
    useEffect(() => {
        const onPaletteKey = (event) => {
            if (event.isComposing || event.keyCode === 229) return;
            if ((event.ctrlKey || event.metaKey) && !event.altKey && (event.key === "k" || event.key === "K")) {
                event.preventDefault(); setPaletteOpen(open => !open);
            }
        };
        window.addEventListener("keydown", onPaletteKey);
        return () => window.removeEventListener("keydown", onPaletteKey);
    }, []);
    useEffect(() => {
        const warn = (event) => { if (Object.values(dirtyRef.current).some(Boolean)) { event.preventDefault(); event.returnValue = ""; } };
        window.addEventListener("beforeunload", warn);
        return () => window.removeEventListener("beforeunload", warn);
    }, []);
    const findMaterial = useCallback((text, target) => {
        setLayout(old => old.bin ? old : {...old, bin: true});
        setGapPick(null); setSearchSeed({text, target, at: Date.now()}); setWorkspace("assets");
    }, []);
    const [layout, setLayout] = useState({bin: prefs.bin !== false, insp: prefs.insp !== false});
    const [projects, setProjects] = useState([]);
    const [project, setProject] = useState("");
    const [assetLibrary, setAssetLibrary] = useState(null);
    const visits = useRef({project, areas: new Set()});
    if (visits.current.project !== project) visits.current = {project, areas: new Set()};
    visits.current.areas.add(workspace);
    const gapSearch = searchSeed?.target?.project === project ? searchSeed : null;
    const returnToGap = (run, event) => {
        if (!gapSearch) return;
        const target = gapSearch.target;
        const current = editorLocation.current;
        const sameEditor = current && ["project", "workId", "id", "planId"].every(key => current[key] === target[key]);
        const navigate = () => {
            setGapPick(run && event ? {target, topic: gapSearch.text, runId: run.id, eventId: event.eventId,
                startUs: event.startUs, endUs: event.endUs, clipId: target.clipId} : null);
            setSearchSeed(null);
            if (!sameEditor) setOpen(old => ({...old, edit: {...target, gapReturn: true, at: Date.now()}}));
            setLayout(value => ({...value, insp: true}));
            setWorkspace("edit");
        };
        if (sameEditor) navigate();
        else leaveEdit(navigate);
    };
    const projectNavigation = useRef(0);
    const preparedPreviewIntent = useRef(null);
    const [projectDialog, setProjectDialog] = useState(null);
    const [paletteOpen, setPaletteOpen] = useState(false);
    const [usageOpen, setUsageOpen] = useState(false);
    const [runsRefreshAt, setRunsRefreshAt] = useState(0);
    const [importProgress, setImportProgress] = useState(null);
    const activeImport = importProgress?.project === project ? importProgress : null;
    const importKeys = (activeImport?.progress?.items || []).map(item => item.runId).join(":");
    const importingIds = useMemo(() => new Set(importKeys ? importKeys.split(":") : []), [importKeys]);
    const [hiddenImports, setHiddenImports] = useState([]);
    const [runs, setRuns] = useState([]), [runsLoaded, setRunsLoaded] = useState(false);
    const runsScope = useRef(null);
    const materialChanges = useRef(0);
    const hiddenImportIds = useMemo(() => new Set(hiddenImports.map(item => item.runId)), [hiddenImports]);
    const activeRuns = useMemo(() => runs.filter(row => !row.removed && !hiddenImportIds.has(row.id)
        && (!importingIds.has(row.id) || canPreviewRun(row))), [runs, hiddenImportIds, importingIds]);
    const removedRuns = useMemo(() => runs.filter(row => row.removed), [runs]);
    const [runId, setRunId] = useState("");
    const [view, setView] = useState(null);
    const currentRun = activeRuns.find((row) => row.id === runId);
    const sourceView = view && currentRun && client.matchesInspection(view, project, currentRun) ? view : null;
    const [localRange, setLocalRange] = useState(null);
    const [works, setWorks] = useState([]);
    const [worksProject, setWorksProject] = useState("");
    const [worksStatus, setWorksStatus] = useState({project: "", text: ""});
    const [workSelections, setWorkSelections] = useState(() =>
        typeof prefs.project === "string" && /^[a-f0-9]{32}$/.test(prefs.publishWorkId)
            ? {[prefs.project]: prefs.publishWorkId} : {});
    const workId = workSelections[project] || "";
    const scope = JSON.stringify([project, workId]);
    const [workCatalog, setWorkCatalog] = useState({project: "", works: []});
    const [filtered, setFiltered] = useState({scope: "", jobs: [], status: ""});
    const [refreshAt, setRefreshAt] = useState(0);
    const [catalogAt, setCatalogAt] = useState(0);
    const refreshCatalog = useCallback(() => setCatalogAt(n => n + 1), []);
    const visibleJobs = workId ? (filtered.scope === scope ? filtered.jobs : []) : (worksProject === project ? works : []);
    const filterStatus = workId ? (filtered.scope === scope ? filtered.status : "正在读取作品…")
        : (worksStatus.project === project ? worksStatus.text : "正在读取作品任务…");
    useEffect(() => {
        const controller = new AbortController();
        if (!project) return () => controller.abort();
        setWorkCatalog(old => ({project, works: old.project === project ? old.works : [], status: "正在读取作品目录…"}));
        client.creationWorks(project, controller.signal).then(data => {
            if (!controller.signal.aborted) setWorkCatalog({project, works: data.works || [], status: ""});
        }).catch(error => {
            if (!controller.signal.aborted) setWorkCatalog({project, works: [], status: `作品目录读取失败：${error.message}`});
        });
        return () => controller.abort();
    }, [project, catalogAt]);
    useEffect(() => {
        const controller = new AbortController();
        if (!project || !workId) return () => controller.abort();
        setFiltered(old => ({scope, jobs: old.scope === scope ? old.jobs : [], status: "正在读取作品任务…"}));
        client.creationJobs(project, controller.signal, workId).then(data => {
            if (!controller.signal.aborted) setFiltered({scope, jobs: data.jobs, status: data.truncated ? "仅显示最近的作品任务。" : ""});
        }).catch(error => {
            if (!controller.signal.aborted) setFiltered({scope, jobs: [], status: `作品任务读取失败：${error.message}`});
        });
        return () => controller.abort();
    }, [project, workId, refreshAt]);
    const [selected, setSelected] = useState(null);
    const [unboundSelection, setUnboundSelection] = useState(null);
    const [attachedPreview, setAttachedPreview] = useState(null);
    const [status, setStatus] = useState("正在读取项目…");
    const [time, setTime] = useState(0);
    const [open, setOpen] = useState({});
    const editPublication = useRef(null);
    const onEditPublication = useCallback((target) => { editPublication.current = target; }, []);
    const applyOpen = useCallback((job, projectId, area = jobArea(job.kind)) => {
        setOpen(old => ({...old, [area]: {id: job.jobId, kind: job.kind, planId: job.planId || job.editor?.planId, project: projectId, at: Date.now()}}));
        setWorkspace(area);
    }, []);
    const [pendingEvent, setPendingEvent] = useState(null);
    const [transcriptHit, setTranscriptHit] = useState(null);
    const [basketAt, setBasketAt] = useState(0);
    const [planningSource, setPlanningSource] = useState(null);
    const basket = useBasket(project);
    const video = useRef(null);
    const pendingSeek = useRef(null);
    const [clock, setClock] = useState(null);
    const [preview, setPreview] = useState({url: null, source: null, reason: null});
    const [previewPreferAt, setPreviewPreferAt] = useState(0);
    const httpFailed = useRef(new Set());
    const proxyFailReason = useRef(null);
    const [httpFailAt, setHttpFailAt] = useState(0);
    const preferProxy = (previewPreferAt >= 0) && (httpFailAt >= 0)
        && !httpFailed.current.has(view?.media?.id)
        && ((globalThis.PreviewPreference?.get(view?.media?.id) ?? true));
    const onProxiesReady = sources => {
        const builtSources = new Set(sources);
        for (const run of activeRuns) {
            if (builtSources.has(run.sourceSha256)) httpFailed.current.delete(run.mediaId);
        }
        setHttpFailAt(count => count + 1);
        setRunsRefreshAt(count => count + 1);
    };
    const proxyHttpFailed = Boolean(view?.media?.id && httpFailed.current.has(view.media.id));
    const timeRef = useRef(0);
    const wantPlay = useRef(false);
    const togglePlayback = el => {
        if (!el) return;
        wantPlay.current = el.paused;
        if (wantPlay.current) void el.play().catch(() => {});
        else el.pause();
    };
    timeRef.current = time;
    useEffect(() => {
        let active = true; setClock(null);
        if (video.current && sourceView && preview.view === sourceView) {
            wantPlay.current = !video.current.paused;
            const source = clock ? SourceClock.playerToSourceUs(clock, video.current.currentTime) : null;
            if (source !== null) { timeRef.current = source; setTime(source); }
        } else {
            wantPlay.current = false;
        }
        const media = sourceView?.media;
        const original = media && client.sameOrigin(media.videoUrl, "/api/media");
        const offered = media ? client.choosePreview(media.videoUrl, media.proxyUrl, preferProxy) : {url: null, source: null};
        const attempted = offered.source === "proxy";
        if (!original) {
            setPreview({url: null, source: null, reason: null});
            return () => { active = false; pendingSeek.current?.(); };
        }
        const abs = (url) => new URL(url, location.href).href;
        SourceClock.alignPreview(
            SourceClock.clockCandidates(media),
            abs(original),
            attempted ? abs(offered.url) : null,
            attempted,
        ).then((result) => {
            if (!active) return;
            if (attempted && (result.reason === "proxy_http_failed" || result.reason === "proxy_decode_failed") && media?.id && !httpFailed.current.has(media.id)) {
                httpFailed.current.add(media.id);
                proxyFailReason.current = result.reason;
                setHttpFailAt((n) => n + 1);
            }
            setClock(result.established ? result.clock : null);
            setPreview({
                url: result.url,
                source: result.source,
                reason: attempted && result.source === "original" ? result.reason : null,
                view: sourceView,
            });
        });
        return () => { active = false; pendingSeek.current?.(); };
    }, [sourceView, preferProxy]);
    useEffect(() => {
        const el = video.current;
        if (!el || !clock || !preview.url) return;
        const target = SourceClock.sourceUsToPlayerSeconds(clock, timeRef.current);
        if (target === null) return;
        let active = true;
        const matches = () => {
            try {
                const now = el.currentSrc || el.getAttribute("src") || "";
                return new URL(now, location.href).href === new URL(preview.url, location.href).href;
            } catch { return false; }
        };
        pendingSeek.current?.();
        const onReady = () => {
            if (!active || !matches()) return;
            void SourceClock.settleExact(el, target, {
                toleranceSeconds: clock.axisToleranceUs / 1e6,
                isCurrent: () => active && video.current === el && matches(),
            }).then((actual) => {
                if (!active || actual === null || video.current !== el || !matches()) return;
                const source = SourceClock.playerToSourceUs(clock, actual);
                if (source !== null) setTime(source);
                if (wantPlay.current) void el.play().catch(() => {});
                else el.pause();
            });
        };
        pendingSeek.current = () => { active = false; el.removeEventListener("loadedmetadata", onReady); };
        if (matches() && el.readyState >= 1) onReady();
        else el.addEventListener("loadedmetadata", onReady);
    }, [preview.url, clock]);
    const latestRuns = useLatest(), latestWorks = useLatest();

    useEffect(() => {
        if (project) savePrefs({project, runId, workspace, publishWorkId: workId, bin: layout.bin, insp: layout.insp});
    }, [project, runId, workspace, workId, layout]);

    useEffect(() => {
        // A project link opens Assets once. Refresh keeps this tab's workspace and project.
        if (project && initialLink?.assetsOnly && project === initialLink.project && location.search) {
            history.replaceState({...history.state, studioArea: {project, workspace}}, "");
        }
    }, [project, workspace, initialLink]);

    useEffect(() => {
        const controller = new AbortController();
        const generation = projectNavigation.current;
        const current = () => !controller.signal.aborted && generation === projectNavigation.current;
        const fail = (message) => {
            pendingLink.current = null;
            setLinkStatus(message);
        };
        client.projects(controller.signal).then(async ({projects: list}) => {
            const link = pendingLink.current;
            const preferred = link?.assetsOnly ? link.project : link?.project || prefs.project;
            if (typeof preferred === "string" && preferred) {
                try { await includeExistingProject(list, preferred, controller.signal); }
                catch { /* The saved project may have moved. Use the discovered list. */ }
            }
            if (!current()) return;
            setProjects(list);
            const linkedProject = list.find((item) => item.path === link?.project);
            if (link?.assetsOnly) {
                pendingLink.current = null;
                if (!linkedProject) {
                    setRunsLoaded(true); setProject("");
                    return fail("素材链接的项目不可用，请手动选择项目。");
                }
                setLinkStatus(""); setProject(linkedProject.path);
                return;
            }
            const keep = linkedProject || list.find((item) => item.path === prefs.project) || list[0];
            setProject(keep?.path || "");
            if (!list.length) { setStatus("还没有项目，可导入本地录像。"); setRunsLoaded(true); }
            if (!link) return;
            if (!link.id) return fail("作品链接无效。");
            if (!linkedProject) return fail("作品链接的项目在本机不可用。");
            try {
                const job = await client.job(link.id, controller.signal);
                if (pendingLink.current !== link || !current()) return;
                if (job.jobId !== link.id || job.projectId !== link.project || !canOpenWork(job)) return fail("指定作品在这个项目中不可用。");
                const saved = history.state?.studioRecovery;
                const resume = saved?.project === link.project && saved.id === job.jobId ? saved : null;
                if (resume?.planId && !job.plans?.some(plan => plan.id === resume.planId && plan.ready)) {
                    return fail("原方案已不可用，请在作品任务中手动选择。");
                }
                pendingLink.current = null;
                setLinkStatus("");
                applyOpen(resume?.planId ? {...job, planId: resume.planId} : job, link.project,
                    job.kind === "render" && resume?.area === "deliver" ? "deliver" : jobArea(job.kind));
            } catch {
                if (pendingLink.current === link && current()) fail("无法读取链接中的指定作品。");
            }
        }).catch((error) => {
            if (!current()) return;
            if (pendingLink.current) fail("无法读取作品链接的项目。");
            setStatus(`无法读取项目：${error.message}`);
        });
        return () => controller.abort();
    }, []);

    const addedImportRuns = (activeImport?.progress?.items || [])
        .filter(row => ["prepared", "coverage_blocked", "analysis_started"].includes(row.status)).map(row => row.runId).join(":");
    useEffect(() => {
        if (runsScope.current !== project) {
            runsScope.current = project;
            setRuns([]); setHiddenImports([]); setRunsLoaded(false); setView(null); setSelected(null); setWorks([]);
            setOpen(current => Object.fromEntries(Object.entries(current).filter(([, intent]) => intent?.project === project)));
        }
        if (!project) return;
        setStatus("正在读取录像…");
        let disposed = false, timer = null;
        const readyIds = addedImportRuns ? addedImportRuns.split(":") : [];
        const read = async (attempt = 0) => {
            const materialVersion = materialChanges.current;
            let reuseProblem = "";
            const result = await latestRuns(async signal => {
                const data = await client.runs(project,signal);
                if (projects.some(item=>item.path!==project) && !data.activeAnalysis && !data.activePreparation?.live && availableVersions(data.runs).some(r=>r.analysisKey && !r.removed && r.status==="pending" && r.preparedPreview)) {
                    try {
                        const {restored} = await client.reuseAnalysis(project,signal);
                        if (restored.length) return client.runs(project,signal);
                    } catch(e) { reuseProblem = "没能核对其他项目的分析记录。"+e.message; }
                }
                return data;
            });
            if (disposed || result.aborted || materialVersion !== materialChanges.current) return;
            const intent = preparedPreviewIntent.current;
            const requestedRun = intent?.project === project ? intent.runId : null;
            const expected = requestedRun ? [...readyIds, requestedRun] : readyIds;
            const missing = !result.ok || expected.some(id => !result.value.runs.some(r => r.id === id && (r.removed || canPreviewRun(r))));
            if (expected.length && missing && attempt < 4) {
                timer = setTimeout(() => void read(attempt + 1), 500 * (attempt + 1));
            }
            if (!result.ok) return setStatus(result.error.message);
            const {removedImports = [], removedSources = [], activePreparation} = result.value;
            const list = availableVersions(result.value.runs);
            setHiddenImports(removedImports);
            // The source-level flag controls all versions. A removed import only hides its own run.
            setRuns(list.map(row => row.removedImport ? {...row, removed: removedSources.includes(row.sourceSha256)} : row));
            setRunsLoaded(true);
            if (activePreparation?.project === project && activePreparation.live) {
                setImportProgress(previous => previous?.jobId === activePreparation.jobId ? previous : activePreparation);
            }
            const usable = list.filter(r => !r.removed && canPreviewRun(r));
            const requested = result.value.runs.find(r=>r.id===requestedRun && !r.removed);
            const previewRun = requested && (usable.find(r => r.id === requestedRun) ||
                usable.find(r=>r.sourceSha256===requested.sourceSha256 && r.analysisKey===requested.analysisKey));
            const removedRequest = requestedRun && list.find(r => r.id === requestedRun && r.removed);
            if (requestedRun && !previewRun) {
                if (removedRequest || attempt >= 4) preparedPreviewIntent.current = null;
                setRunId("");
                setStatus(removedRequest ? "这段录像已从项目移除。可以在「已移除素材」中恢复。"
                    : attempt < 4 ? "正在等待所选录像准备好…" : "所选录像暂不可预览，请从导入记录重新打开。");
                return;
            }
            if (previewRun) preparedPreviewIntent.current = null;
            setRunId((previous) => (previewRun
                || usable.find((r) => r.id === previous)
                || usable.find((r) => project === prefs.project && r.id === prefs.runId)
                || usable.find((r) => r.completedEligible) || usable[0])?.id || "");
            if (result.value.activeAnalysis) {
                clearTimeout(timer);
                timer=setTimeout(()=>void read(),2500);
                setStatus("正在后台分析素材…");
                return;
            }
            setStatus(reuseProblem || (usable.length ? "" : "这个项目还没有可预览的录像。"));
        };
        void read();
        reloadWorks();
        return () => { disposed = true; clearTimeout(timer); };
    }, [project, runsRefreshAt, addedImportRuns, activeImport?.live]);
    const importDialogOpen = ["import", "history"].includes(projectDialog?.kind) && projectDialog.path === project;
    useEffect(() => {
        if (!activeImport?.live || importDialogOpen) return;
        const controller = new AbortController();
        const timer = setTimeout(() => {
            void client.preparationJob(project, activeImport.jobId, controller.signal).then(next => {
                if (!controller.signal.aborted && next.project === project && next.jobId === activeImport.jobId) setImportProgress(next);
            }).catch(error => {
                if (!controller.signal.aborted) {
                    setImportProgress({...activeImport, live: false, readError: error.message});
                }
            });
        }, 750);
        return () => { clearTimeout(timer); controller.abort(); };
    }, [activeImport, importDialogOpen, project]);

    useEffect(() => {
        setView(null); setSelected(null); setLocalRange(null); setTime(0);
        pendingSeek.current?.();
    }, [project, runId, currentRun?.sourceSha256]);

    useEffect(() => {
        if (!project || !currentRun) return;
        if (currentRun.preparedPreview) {
            const {mediaId, sourceName, durationUs, sourceHasAudio, sourceClock, sourceSha256, videoUrl, proxyUrl} = currentRun;
            setView({runId, timeline: [], evidence: [], media: {
                id: mediaId, name: sourceName, durationUs, sourceHasAudio, sourceClock,
                sha256: sourceSha256, videoUrl, proxyUrl,
            }});
            setStatus("");
            return;
        }
        if (!currentRun.completedEligible) return;
        setStatus("正在读取时间线…");
        const controller = new AbortController();
        client.inspect(project, runId, controller.signal).then((result) => {
            if (controller.signal.aborted) return;
            if (result.runId !== runId) { setView(null); setStatus("返回的录像与选择不一致，请重试。"); return; }
            setView(result); setStatus("");
        }).catch((error) => {
            if (!controller.signal.aborted) { setView(null); setStatus(`时间线读取失败：${error.message}`); }
        });
        return () => controller.abort();
    }, [project, runId, currentRun]);

    const changeProject = (target) => {
        preparedPreviewIntent.current = null;
        dirtyRef.current = {edit: false, deliver: false};
        clearTranscript(); setPendingEvent(null);
        setSearchSeed(null); setGapPick(null); setAssetLibrary(null);
        if (initialLink?.assetsOnly) history.replaceState(null, "", location.pathname);
        setRunId(""); setProject(target);
    };

    const openPreparedProject = async (target, destination = "assets", signal, runIdToPreview = null) => {
        const {projects: list} = await client.projects(signal);
        await includeExistingProject(list, target, signal);
        if (signal?.aborted) return false;
        const navigate = () => {
            projectNavigation.current += 1;
            setProjects(list);
            if (target === project) {
                clearTranscript(); setPendingEvent(null);
                if (runIdToPreview) {
                    // The dialog closes before the refreshed list can verify the selected run.
                    pendingSeek.current?.();
                    video.current?.pause();
                    setRunId("");
                    setView(null);
                }
                setRunsRefreshAt((n) => n + 1);
            } else changeProject(target);
            preparedPreviewIntent.current = runIdToPreview ? {project: target, runId: runIdToPreview} : null;
            setWorkspace(destination);
        };
        if (target !== project) return leave(navigate);
        navigate();
        return true;
    };

    const clearTranscript = () => {
        if (!transcriptHit) return;
        pendingSeek.current?.();
        video.current?.pause();
        setTranscriptHit(null);
    };
    const selectRun = id => {
        preparedPreviewIntent.current = null;
        if (id === runId) return;
        setPendingEvent(null); setSelected(null); setLocalRange(null); clearTranscript();
        video.current?.pause(); pendingSeek.current?.();
        setRunId(id);
    };
    const changeMaterial = async (sourceSha256, removed) => {
        const result = await client.api("/api/studio/materials", {}, {body: {project, sourceSha256, removed}});
        if (result?.sourceSha256 !== sourceSha256 || result.removed !== removed) throw new Error("返回的素材状态与请求不一致。");
        if (runsScope.current !== project) return;
        materialChanges.current += 1;
        setRuns(rows => rows.map(row => row.sourceSha256 === sourceSha256 ? {...row, removed} : row));
        if (removed) setRunId(id => runs.some(row => row.id === id && row.sourceSha256 === sourceSha256) ? "" : id);
        setRunsRefreshAt(n => n + 1);
    };
    const changeImport = async ({batchId, runId: id, sourceName}, removed) => {
        const body = {project, batchId, runId: id, removed};
        const result = await client.api("/api/studio/materials", {}, {body});
        if (result?.batchId !== batchId || result.runId !== id || result.removed !== removed) {
            throw new Error("返回的导入记录与本次操作不一致，请刷新项目。");
        }
        if (runsScope.current !== project) return;
        materialChanges.current += 1;
        setHiddenImports(previous => {
            const others = previous.filter(item => item.runId !== id || item.batchId !== batchId);
            return removed ? [...others, {batchId, runId: id, sourceName}] : others;
        });
        if (removed) setRunId(current => current === id ? "" : current);
        setRunsRefreshAt(n => n + 1);
    };
    // A search hit or basket item opens its recording, then selects the clip once loaded.
    const showEvent = (runIdToShow, eventId, range = null) => {
        if (!activeRuns.some(row => row.id === runIdToShow)) return setStatus("录像当前不可选，可在「已移除素材」中检查。");
        clearTranscript(); setLocalRange(null); setWorkspace("assets"); setRunId(runIdToShow);
        setPendingEvent({project, runId: runIdToShow, eventId, range});
    };
    const showTranscript = (run, candidate) => {
        if (!activeRuns.some(row => row.id === run.id)) return setStatus("录像当前不可选，可在「已移除素材」中检查。");
        pendingSeek.current?.(); video.current?.pause();
        setSelected(null); setPendingEvent(null); setLocalRange(null); setRunId(run.id);
        setTranscriptHit({project, run, startUs: candidate.startUs, endUs: candidate.endUs, origin: candidate.origin || "语音转录"});
    };
    useEffect(() => {
        const target = gapSearch?.target;
        if (!target?.browseCandidates) return;
        if (target.run && target.sample) {
            const run = activeRuns.find(row => row.id === target.run.id && row.mediaId === target.run.mediaId
                && row.sourceSha256 === target.run.sourceSha256 && canPreviewRun(row));
            if (run) showTranscript(run, {...target.sample, origin: "未入选的策划候选"});
            else setStatus("原录像已移除或变化，请重新选择。");
        } else {
            requestAnimationFrame(() => document.querySelector(".clip-search input[type=search]")?.focus());
        }
    }, [gapSearch]);
    const showBasketItem = (item) => {
        if (item.kind !== "source-range") return showEvent(item.runId, item.eventId, item);
        const run = runsScope.current === project && sourceRangeRun(item, activeRuns);
        if (run) showTranscript(run, item);
        else setStatus("片段篮中的原片或入出点无法核对，请重新选段。");
    };
    const transcript = workspace === "assets" && transcriptHit?.project === project && transcriptHit.run.id === runId ? transcriptHit : null;
    const transcriptRange = transcript && preview.view === view && client.matchesInspection(view, project, transcript.run) ? transcript : null;
    useEffect(() => {
        if (!pendingEvent || workspace !== "assets" || pendingEvent.project !== project || !view
            || pendingEvent.runId !== runId || pendingEvent.runId !== view.runId) return;
        const event = view.timeline.find((e) => e.eventId === pendingEvent.eventId);
        if (event) { setPendingEvent(null); selectEvent(pendingEvent.range ? {...clipSelection(event, view.media?.durationUs), startUs: pendingEvent.range.startUs, endUs: pendingEvent.range.endUs} : event); }
    }, [view, pendingEvent, project, runId, workspace]);
    useEffect(() => {
        if (transcriptHit && !transcript) setTranscriptHit(null);
        else if (transcript && view && !client.matchesInspection(view, project, transcript.run)) {
            // The former recording may still be rendered during the switch.
            if (view.runId !== runId) return;
            setStatus(`无法核对${transcript.origin}对应的录像，请刷新项目后重试。`);
            setTranscriptHit(null);
        }
    }, [transcriptHit, transcript, view, project, runId]);
    const thumbOf = (event) => {
        const image = (view?.evidence || []).find((e) => e.id === event?.evidenceIds?.[0] && e.kind === "image");
        return image ? client.sameOrigin(image.url, "/api/evidence") : null;
    };
    const analysisView = currentRun?.completedEligible ? sourceView : null;
    const activeSelection = analysisView ? selected : null;
    const activeLocalRange = localRange?.runId === runId ? localRange : null;
    const textView = useMemo(() => analysisView || (sourceView && currentRun?.preparedPreview
        ? {...sourceView, preparedMedia:true} : null), [analysisView, sourceView, currentRun?.preparedPreview]);
    const [frameTextView, setFrameTextView] = useState(null);
    const activateFrameText = useCallback(() => setFrameTextView(textView), [textView]);
    const frameText = useFrameText(project, frameTextView === textView ? textView : null);
    const toggleBasket = (event) => { if (event && currentRun?.completedEligible) basket.toggle(event, currentRun, thumbOf(event)); };
    const removedRunIds = new Set([...removedRuns.map(row => row.id), ...hiddenImportIds]);
    const removedSourceIds = new Set(removedRuns.map(row => row.sourceSha256));
    const availableBasketItems = basket.items.filter(item => !removedRunIds.has(item.runId)
        && !(item.sourceSha256 && removedSourceIds.has(item.sourceSha256)));
    const planItems = availableBasketItems.some(item => item.kind === "source-range") ? [] : availableBasketItems;
    const planBasket = planItems.length === basket.items.length ? basket : {...basket, items: planItems,
        totalUs: planItems.reduce((total, item) => total + item.endUs - item.startUs, 0), uniqueUs: uniqueLength(planItems)};

    // A number, not the list: passing the list re-rendered the edit page on every list refresh.
    const secondsPerSecond = useMemo(() => (worksProject === project ? renderRate(works) : null), [works, worksProject, project]);
    const reloadWorks = useCallback(() => {
        setRefreshAt(n => n + 1);
        setWorksStatus({project, text: "正在读取作品任务…"});
        if (project) latestWorks((signal) => client.creationJobs(project, signal)).then((result) => {
            if (result.aborted) return;
            if (result.ok) {
                setWorksProject(project); setWorks(result.value.jobs);
                setWorksStatus({project, text: result.value.truncated ? "仅显示最近的作品任务。" : ""});
            } else setWorksStatus({project, text: `作品任务读取失败：${result.error.message}`});
        });
    }, [project]);
    // After export, open exactly that render in Publish (not just the newest one).
    const openPublication = useCallback((jobId, selectedWorkId) => {
        setWorkSelections(old => ({...old, [project]: selectedWorkId || ""}));
        reloadWorks();
        setOpen(old => ({...old, deliver: jobId ? {id: jobId, kind: "render", project, at: Date.now()} : null}));
        setWorkspace("deliver");
    }, [project, reloadWorks]);
    const publishRender = useCallback((jobId, selectedWorkId) => {
        leaveDeliver(() => openPublication(jobId, selectedWorkId));
    }, [leaveDeliver, openPublication]);
    const changeWorkspace = (target) => {
        if (target === workspace) return;
        const edit = editPublication.current;
        if (target === "deliver" && !visits.current.areas.has("deliver") && edit?.project === project) {
            openPublication(edit.jobId, edit.workId);
        } else setWorkspace(target);
    };
    const openWork = useCallback((job) => {
        if (canOpenWork(job)) leave(() => applyOpen(job, project), jobArea(job.kind));
    }, [project, leave, applyOpen]);
    const openManualPlan = job => { reloadWorks(); refreshCatalog(); openWork(job); };
    const game = projects.find(item => item.path === project)?.name || project.split("/").filter(Boolean).at(-1);

    const seek = useCallback((us, play = false) => {
        const el = video.current, target = SourceClock.sourceUsToPlayerSeconds(clock, us);
        if (!el || target === null) return;
        pendingSeek.current?.(); let active = true;
        const cancel = () => { active = false; };
        pendingSeek.current = cancel;
        void SourceClock.settleExact(el, target, {toleranceSeconds: clock.axisToleranceUs / 1e6, isCurrent: () => active && video.current === el}).then(actual => {
            if (!active || video.current !== el || actual === null) return;
            const source = SourceClock.playerToSourceUs(clock, actual);
            if (source !== null) setTime(source);
            if (play) void el.play().catch(() => {});
        });
        return cancel;
    }, [clock]);
    const selectEvent = useCallback((event) => {
        const selection = clipSelection(event, view?.media?.durationUs);
        clearTranscript(); video.current?.pause(); setLocalRange(null); setUnboundSelection(null);
        setSelected(selection); seek(clock ? Math.max(selection.startUs, clock.videoStartUs) : selection.startUs);
    }, [seek, view, clock, transcriptHit]);
    useEffect(() => { if (clock && selected && selected !== unboundSelection) seek(Math.max(selected.startUs, clock.videoStartUs)); }, [clock]);
    const sourceSeekReady = !!sourceView && preview.view === sourceView && !!clock && !!preview.url && !!attachedPreview
        && attachedPreview.element === video.current && attachedPreview.url === new URL(preview.url, location.href).href;
    const captureManualPosition = () => {
        const el = video.current;
        if (!sourceSeekReady || !el || el.seeking || el.readyState < 2 || el.currentSrc !== attachedPreview.url) return null;
        wantPlay.current = false;
        el.pause();
        return SourceClock.captureSourceUs(clock, el.currentTime);
    };
    const showManualSelection = () => {
        setLayout(old => ({...old, insp: true}));
        requestAnimationFrame(() => document.getElementById("manual-selection")?.focus());
    };
    const seekSourceMarker = (sourceUs) => {
        const el = video.current;
        if (!sourceSeekReady || !el || el.currentSrc !== new URL(preview.url, location.href).href) return;
        clearTranscript(); el.pause(); setLocalRange(null);
        // Release playback bounds while keeping the selected event available in the inspector and basket.
        setUnboundSelection(selected);
        seek(sourceUs);
    };
    const frameTextBasketItem = (timeUs, text) => {
        const axis = currentRun?.sourceClock;
        if (!sourceSeekReady || !axis || timeUs < axis.videoStartUs || timeUs >= axis.videoEndUs) return null;
        return sourceRangeItem(currentRun, {startUs: Math.max(axis.videoStartUs, timeUs - 1_000_000),
            endUs: Math.min(axis.videoEndUs, timeUs + 2_000_000), origin: "画面文字", fact: text});
    };
    const seekPreview = (sourceUs) => {
        if (!sourceSeekReady) return;
        video.current.pause();
        seek(sourceUs);
    };
    const previewSourceRange = (startUs, endUs, origin) => {
        if (!sourceSeekReady || !video.current || video.current.currentSrc !== attachedPreview.url) return;
        const start = Math.max(startUs, clock.videoStartUs), end = Math.min(endUs, clock.videoEndUs);
        if (start >= end) return;
        clearTranscript();
        video.current.pause();
        setLocalRange({startUs: start, endUs: end, runId, origin});
        seek(start, true);
    };
    const transcriptPlayable = !!transcriptRange && !!clock && Math.max(transcriptRange.startUs, clock.videoStartUs) < Math.min(transcriptRange.endUs, clock.videoEndUs);
    useEffect(() => {
        const el = video.current;
        if (!transcriptPlayable || !el || !preview.url) return;
        const source = new URL(preview.url, location.href).href;
        let cancelSeek;
        const start = () => {
            if (el.currentSrc === source && video.current === el) cancelSeek = seek(Math.max(transcriptRange.startUs, clock.videoStartUs), true);
        };
        const cancel = () => { el.removeEventListener("loadedmetadata", start); cancelSeek?.(); };
        if (el.currentSrc === source && el.readyState >= 1) start();
        else {
            pendingSeek.current?.();
            pendingSeek.current = cancel;
            el.addEventListener("loadedmetadata", start);
        }
        return cancel;
    }, [transcriptRange, transcriptPlayable, preview.url, seek]);
    const changeRange = (range) => {
        const next = {...selected, ...range};
        const point = next.analysisStartUs === next.analysisEndUs;
        const covers = point ? next.startUs <= next.analysisStartUs && (next.analysisStartUs < next.endUs || next.endUs === next.sourceDurationUs && next.analysisStartUs === next.endUs)
            : next.startUs < next.analysisEndUs && next.endUs > next.analysisStartUs;
        if (!Number.isSafeInteger(next.startUs) || !Number.isSafeInteger(next.endUs) || next.startUs < 0 || next.endUs <= next.startUs || next.endUs > view.media.durationUs || !covers) return;
        video.current?.pause(); setLocalRange(null); setSelected(next); seek(clock ? Math.max(next.startUs, clock.videoStartUs) : next.startUs);
        if (basket.ids.has(next.eventId)) basket.updateRange(next.eventId, {startUs: next.startUs, endUs: next.endUs});
    };

    useLayoutEffect(() => {
        const onKey = (event) => {
            if (projectDialog || event.target.closest("input, textarea, select") || workspace !== "assets") return;
            if (event.key === " " && event.target.closest(".shot-boundaries button, .shot-detect, .local-shot-segment, .frame-text button, .sample-frame, .action-review button, .action-review summary, #manual-selection button, [aria-controls=manual-selection]")) return;
            const el = video.current, events = analysisView?.timeline || [];
            if (event.key === " " && el && (!transcript || transcriptPlayable)) { event.preventDefault(); togglePlayback(el); }
            else if ((event.key === "ArrowLeft" || event.key === "ArrowRight") && el) {
                event.preventDefault(); const step = (event.shiftKey ? 5 : 1) * (event.key === "ArrowLeft" ? -1 : 1);
                const source = SourceClock.playerToSourceUs(clock, el.currentTime);
                if (source !== null) seek(Math.min(clock.durationUs, Math.max(0, source + step * 1e6)));
            } else if (event.key === "b" || event.key === "B") {
                if (transcript) return;
                if (selected && currentRun?.completedEligible) toggleBasket(selected);
                else if (currentRun?.preparedPreview) setStatus(unanalyzedBasketNote());
            } else if ((event.key === "j" || event.key === "l") && events.length) {
                const index = events.findIndex((e) => e.eventId === selected?.eventId);
                const next = events[Math.min(events.length - 1, Math.max(0, index + (event.key === "l" ? 1 : -1)))];
                if (next) selectEvent(next);
            }
        };
        addEventListener("keydown", onKey); return () => removeEventListener("keydown", onKey);
    }, [analysisView, selected, workspace, selectEvent, basket, currentRun, clock, seek, transcript, transcriptPlayable, projectDialog]);

    const work = `work${layout.bin ? "" : " no-bin"}${layout.insp ? "" : " no-insp"}`;
    const newProject = () => setProjectDialog({kind: "new"});
    const addMedia = () => project ? setProjectDialog({kind: "import", path: project}) : newProject();
    const returnToAnalysis = id => {
        void openPreparedProject(projectDialog.path, "assets", undefined, id)
            .then(opened => { if (opened) setProjectDialog(null); }).catch(error => setStatus(error.message));
    };
    const {navigate, notice, hint} = useHubNavigation(project, workspace, editorLocation);
    const goTo = (target = {}, cap = null) => {
        if (target.recover) {
            const failed = visibleJobs.find(job => job.jobId === target.recover && job.projectId === project);
            const source = failed?.resumeFrom;
            if (!source || source.projectId !== project || !canOpenWork(source)
                || !["failed", "cancelled", "interrupted"].includes(failed.status)) {
                setStatus("无法核对原版本，请在当前项目的作品任务中手动选择。"); return;
            }
            const area = failed.kind === "publication" ? "deliver" : jobArea(source.kind);
            leave(() => {
                // An explicit job link otherwise wins over the recovered version on reload.
                // Preserve a plain /studio session's normal last-opened behavior.
                const url = new URL(location.href);
                if (url.searchParams.has("job") || url.searchParams.has("project")) {
                    url.searchParams.set("project", project);
                    url.searchParams.set("job", source.jobId);
                    const studioRecovery = {project, id: source.jobId, area, planId: source.planId};
                    history.replaceState({...history.state, studioRecovery}, "", url);
                }
                applyOpen(source, project, area);
            }, area);
            return;
        }
        if (target.href) { if (leave(() => {})) location.href = target.href; return; }
        if (target.panel === "usage") { setUsageOpen(true); return; }
        if (target.dialog) {
            if (target.dialog === "new" || (!project && target.dialog === "import")) { newProject(); return; }
            if (target.dialog === "open") { setProjectDialog({kind: "open"}); return; }
            if (!project) { setStatus("请先新建或打开一个项目。"); newProject(); return; }
            if (target.dialog === "import") { addMedia(); return; }
            if (target.dialog === "analysis") {
                const run = target.run || currentRun;
                if (!run) { setStatus(`${cap?.name || "分析素材"}：请先在素材箱选中一段录像。`); goTo({ws: "assets", focus: ".recordings-list"}); return; }
                setProjectDialog({kind: "analysis", path: project, run, costs: target.costs}); return;
            }
            setProjectDialog({kind: target.dialog, path: project}); return;
        }
        if (!target.ws) return;
        changeWorkspace(target.ws);
        if (!project && target.ws === "edit") return;
        if (target.focus) {
            const panel = target.tab || target.panel === "insp" ? "insp" : "bin";
            setLayout(old => ({...old, [panel]: true}));
            navigate({...target, needs: cap?.needs || target.needs});
        }
    };
    const attention = attentionItems({project, runs: activeRuns, works: visibleJobs, jobStatus: client.jobStatus});
    const catalog = workCatalog.project === project ? workCatalog.works : [];
    // An unresolved job link must not mount a provisional editor or publisher:
    // its source may be different, and even same-work settings would be lost.
    const pendingJob = pendingLink.current?.id ? pendingLink.current : null;
    const resumePreviousArea = () => {
        if (!pendingJob || pendingLink.current !== pendingJob || !project) return;
        const url = new URL(location.href);
        url.searchParams.delete("job");
        history.replaceState({...history.state, studioRecovery: null, studioArea: {project, workspace}}, "", url);
        pendingLink.current = null;
        setLinkStatus("");
    };
    const waitingForLink = label => html`<div class="panel-body">
        <p role="status">正在核对链接中的作品，暂不打开上次${label}。</p>
        <button class="btn ghost" disabled=${!project} onClick=${resumePreviousArea}>改为恢复上次${label}</button>
    </div>`;
    const filterControls = html`<label class="field form-row">按作品查看
        <select class="select" aria-label="按作品查看" value=${workId} disabled=${!project} onChange=${e => {
            const next = e.currentTarget.value;
            if (next === workId) return;
            if (!leaveDeliver(() => { setOpen(old => ({...old, deliver: null})); setWorkSelections(old => ({...old, [project]: next})); })) e.currentTarget.value = workId;
        }}>
            <option value="">全部作品</option>
            ${workId && !catalog.some(item => item.workId === workId) ? html`<option value=${workId}>作品 ${workId.slice(0, 8)}</option>` : null}
            ${catalog.map(item => html`<option key=${item.workId} value=${item.workId}>${item.workName || `未命名作品 ${item.workId.slice(0, 8)}`}</option>`)}
        </select></label>
        <p class="hint" role="status">${filterStatus || (workCatalog.project === project ? workCatalog.status : "正在读取作品目录…")}</p>`;
    return html`<div class="shell">
        <${TopBar} ...${{workspace, setWorkspace: changeWorkspace, projects, project, setProject: (p) => p === project || leave(() => changeProject(p)), layout, setLayout, status: linkStatus || hint || status, onImport: newProject, onOpenProject: () => setProjectDialog({kind: "open"}),
            usageOpen, setUsageOpen, onPalette: () => setPaletteOpen(true), attentionCount: project ? attention.length : 0, onAttention: () => changeWorkspace("home")}} />
        ${visits.current.areas.has("home") && html`<${WorkspacePage} key="home" id="home" active=${workspace === "home"}>
            <${HubWorkspace} project=${project} projectName=${game} runs=${activeRuns} works=${visibleJobs} jobStatus=${client.jobStatus} onGo=${goTo} /><//>`}
        ${visits.current.areas.has("assets") && html`<${WorkspacePage} key="assets" id="assets" active=${workspace === "assets"}>
            <div class=${work + " assets-work"}>
                <${Bin} key=${project} project=${project} runs=${activeRuns} removedRuns=${removedRuns} onMaterialChange=${changeMaterial}
                    hiddenImports=${hiddenImports} onImportChange=${changeImport} onInventoryPreview=${showTranscript}
                    runsLoaded=${runsLoaded} importProgress=${activeImport} runId=${runId} setRunId=${selectRun} works=${visibleJobs} onOpen=${openWork} onImport=${addMedia} onBatch=${(all=false) => setProjectDialog({kind: "batch", path: project, all})} onHistory=${() => setProjectDialog({kind: "history", path: project})} hidden=${!layout.bin} filterControls=${filterControls} onGuide=${goTo}
                    top=${html`${gapSearch && html`<button class="btn ghost" type="button" onClick=${() => returnToGap()}>返回原方案</button>`}
                        <${ClipSearch} project=${project} runs=${activeRuns} runId=${runId} basket=${basket} seed=${gapSearch} onPickGap=${gapSearch?.target.ready ? returnToGap : null} onShow=${(run, event, range) => showEvent(run.id, event.eventId, range)} onShowTranscript=${showTranscript} />
                        ${project && html`<${Crosscut} key=${project} project=${project} game=${game}
                            runs=${activeRuns} onShow=${showEvent} onRange=${showTranscript} onOpen=${openManualPlan} />`}
                        <${KnowledgePanel} key=${project} standalone=${true} project=${project} game=${game}
                            onLibrary=${name => setAssetLibrary({project, name})} />
                        <${FrameText} project=${project} view=${textView} frameText=${frameText} onActivate=${activateFrameText}
                            seekReady=${sourceSeekReady} onSeek=${seekSourceMarker} timecode=${timecode} basket=${basket} basketItem=${frameTextBasketItem} />
                        <a class="link" href=${currentRun?.sourceSha256 ? `/proxy-space?${new URLSearchParams({source: currentRun.sourceSha256})}` : "/proxy-space"}>管理预览文件</a>
                        <${ProxyBatchTools} project=${project} runs=${activeRuns} currentRun=${currentRun}
                            onReady=${onProxiesReady} />

                        <${BasketList} key=${project} basket=${basket} project=${project} game=${game}
                            availableItems=${availableBasketItems} canUsePlan=${planItems.length > 0}
                            runs=${runsScope.current === project && runsLoaded ? activeRuns : null} onOpen=${openManualPlan}
                            onShow=${showBasketItem} onUse=${() => { setBasketAt(Date.now()); setWorkspace("edit"); }} />`} />
                <div class="center">
                    <${Viewer} key=${JSON.stringify([project, runId])} onSeek=${seekPreview} togglePlayback=${togglePlayback} onClockInvalid=${() => setClock(null)} clock=${preview.view === sourceView ? clock : null} media=${sourceView?.media} preview=${preview.view === sourceView ? preview : null} sourceName=${currentRun?.sourceName} preferProxy=${preferProxy} proxyHttpFailed=${proxyHttpFailed} proxyFailReason=${proxyFailReason.current} onPreferPreview=${(checked) => { if (view?.media?.id) { PreviewPreference.set(view.media.id, checked); if (checked) { httpFailed.current.delete(view.media.id); proxyFailReason.current = null; } } setPreviewPreferAt((n) => n + 1); }} onProxyHttpError=${(el) => { const id = view?.media?.id; if (!id || httpFailed.current.has(id)) return; httpFailed.current.add(id); proxyFailReason.current = (SourceClock.proxyLoadReason && SourceClock.proxyLoadReason(el)) || "proxy_http_failed"; setHttpFailAt((n) => n + 1); }} videoRef=${video} onPreviewMetadata=${setAttachedPreview} time=${time} setTime=${setTime} selected=${transcriptRange || activeLocalRange || (activeSelection === unboundSelection ? null : activeSelection)} rangeOrigin=${transcript?.origin || activeLocalRange?.origin} onFullSource=${() => { clearTranscript(); setSelected(null); setLocalRange(null); }} />
                    <${Timeline} onManualSelection=${project ? showManualSelection : null} clock=${sourceSeekReady ? clock : null} sourceUrl=${sourceSeekReady ? preview.url : null} project=${project} view=${analysisView} sourceView=${sourceView} localOnly=${!!currentRun?.preparedPreview} onPreviewSegment=${previewSourceRange} seekReady=${sourceSeekReady} onSeekSource=${seekSourceMarker}
                        onPlanSource=${currentRun?.completedEligible ? () => { setPlanningSource({project, runId: currentRun.id}); setBasketAt(0); setWorkspace("edit"); } : null}
                        time=${time} selected=${activeSelection} selectedRange=${activeSelection !== unboundSelection ? activeSelection : null} onSelect=${selectEvent} inBasket=${basket.ids} />
                </div>
                <${Inspector} sourceClock=${sourceSeekReady ? clock : null} onSeekEvidence=${seekSourceMarker}
                    onPlayReview=${previewSourceRange} frameText=${frameText} onLoadFrameText=${activateFrameText}
                    manualSelection=${project && html`<${ManualSelection} key=${project} project=${project}
                    game=${game}
                    run=${currentRun} runs=${activeRuns} clock=${clock} ready=${sourceSeekReady}
                    capture=${captureManualPosition} timecode=${timecode}
                    onOpen=${openManualPlan} />`} project=${project} view=${analysisView} selected=${activeSelection} run=${currentRun} hidden=${!layout.insp} inBasket=${!!activeSelection && basket.ids.has(activeSelection.eventId)} onBasket=${() => toggleBasket(activeSelection)} onRange=${changeRange} />
            </div><//>`}
        ${visits.current.areas.has("edit") && html`<${WorkspacePage} key="edit" id="edit" active=${workspace === "edit"}>
            ${pendingJob ? waitingForLink("剪辑") : !project ? html`<${NoProject} area="剪辑" onNew=${newProject} onOpen=${() => setProjectDialog({kind: "open"})} />`
            : html`<${WorksWorkspace} key=${project} trialGame=${game} libraryGame=${assetLibrary?.project === project ? assetLibrary.name : ""} active=${workspace === "edit"} onCatalogChanged=${refreshCatalog} onScriptVersion=${openManualPlan} leave=${leaveEdit} project=${project} runs=${runs} availableRuns=${activeRuns} open=${open.edit?.project === project ? open.edit : null} isOpenConsumed=${intent => consumedOpen.current.has(intent)} onOpenConsumed=${intent => { if (intent) consumedOpen.current.add(intent); }} onWorksChanged=${reloadWorks} layout=${layout} basket=${planBasket} basketAt=${basketAt} onBasketSeen=${() => setBasketAt(0)} planningSource=${planningSource} onPlanningSourceSeen=${() => setPlanningSource(null)} onFindMaterial=${findMaterial} gapPick=${gapPick?.target.project === project ? gapPick : null} onDismissGap=${() => setGapPick(null)} onAdvanceGap=${advanceGap} onAddMedia=${addMedia} onPublish=${publishRender} onEditPublication=${onEditPublication} onDirtyChange=${onEditDirty} onEditorLocation=${onEditorLocation} renderSecondsPerSecond=${secondsPerSecond} />`}<//>`}
        ${visits.current.areas.has("deliver") && html`<${WorkspacePage} key="deliver" id="deliver" active=${workspace === "deliver"}>
            ${pendingJob ? waitingForLink("发布页") : html`<${PublishWorkspace} key=${scope} active=${workspace === "deliver"} project=${project} workId=${workId} works=${visibleJobs} open=${open.deliver?.project === project ? open.deliver : null} leave=${leaveDeliver} onWorksChanged=${reloadWorks} layout=${layout} onDirtyChange=${onDeliverDirty} filterControls=${filterControls}
                onOpenReference=${choice => openWork({jobId: choice.sourceJobId, planId: choice.sourcePlanId, status: "completed", kind: "plan"})} />`}<//>`}
        ${workspace !== "home" && html`<${PanelResizers} layout=${layout} workspace=${workspace} />`}
        ${notice}
        ${paletteOpen && html`<${CommandPalette} project=${project} onClose=${() => setPaletteOpen(false)} onGo=${goTo} />`}
        ${workspace === "assets" && html`<div class="dock"><span>${!project ? "新建剪辑项目，或打开已有项目。"
            : currentRun?.completedEligible ? "点「去剪辑」按稿剪辑。想自己挑一段，点「手动选段」。"
            : currentRun?.preparedPreview ? "在素材箱点「分析素材」查看费用。手动选段可以直接剪。"
            : activeRuns.length ? "在素材箱选一段录像，查看导入进度或分析记录。"
            : "点「添加素材」选取录像，一次可以添加多段。"}</span></div>`}
        ${projectDialog?.kind === "open"
            ? html`<${OpenStudioProject} onClose=${() => setProjectDialog(null)} onOpenProject=${openPreparedProject}
                onHistory=${path => setProjectDialog({kind: "history", path})} />`
            : projectDialog?.kind === "new"
                ? html`<${NewStudioProject} onClose=${() => setProjectDialog(null)} onOpenProject=${openPreparedProject} />`
                : projectDialog?.kind === "batch"
                    ? html`<${BatchAnalysis} key=${projectDialog.path} project=${projectDialog.path} runs=${activeRuns} all=${projectDialog.all}
                        onClose=${() => {setProjectDialog(null);setRunsRefreshAt(n=>n+1);}} onResult=${returnToAnalysis} />`
                    : projectDialog?.kind === "analysis"
                    ? html`<${SelectedAnalysis} project=${projectDialog.path} run=${projectDialog.run} costs=${projectDialog.costs} onClose=${() => {setProjectDialog(null);setRunsRefreshAt(n=>n+1);}}
                        onDone=${returnToAnalysis} />`
                    : projectDialog && html`<${ImportRecordings} project=${projectDialog.path} history=${projectDialog.kind === "history"}
                hiddenImports=${projectDialog.path === project ? hiddenImports : undefined}
                removedSources=${projectDialog.path === project ? [...removedSourceIds] : undefined}
                onImportChange=${projectDialog.path === project ? changeImport : undefined}
                onClose=${() => {
                    if (projectDialog.kind === "history" && projectDialog.path === project) setRunsRefreshAt(n => n + 1);
                    setProjectDialog(null);
                }} onOpenProject=${openPreparedProject}
                onProgress=${job => { if (job.project === project) setImportProgress(job); }} />`}
    </div>`;
}

function TopBar({workspace, setWorkspace, projects, project, setProject, layout, setLayout, status, onImport, onOpenProject, usageOpen, setUsageOpen, onPalette, attentionCount, onAttention}) {
    return html`<header class="topbar">
        <div class="brand">Gaming Creator</div>
        <div class="project-actions">
            <button class="btn project-start" type="button" onClick=${onImport}>新建剪辑项目</button>
            <button class="btn ghost" type="button" onClick=${onOpenProject}>打开已有项目</button>
        </div>
        <div class="tabs" role="tablist" aria-label="工作区">
            ${WORKSPACES.map(([id, label]) => html`<button role="tab" aria-selected=${workspace === id} onClick=${() => setWorkspace(id)}>${label}</button>`)}
        </div>
        <select class="select" aria-label="项目" title=${(projects.find((p) => p.path === project)?.name) || project}
            value=${project} onChange=${(e) => { if (!setProject(e.currentTarget.value)) e.currentTarget.value = project; }}>
            ${!project && html`<option value="" disabled>选择项目</option>`}
            ${projects.map((p) => html`<option value=${p.path} title=${p.name || p.path}>${p.name || p.path}</option>`)}
        </select>
        <span class="status" role="status" aria-live="polite" title=${status}>${status}</span>
        <span class="spacer"></span>
        <div class="topbar-actions">
            <button class="icon-btn" type="button" title="搜索功能或输入一句话指令（Ctrl+K）" aria-label="搜索功能或输入指令" onClick=${onPalette}><span class="btn-text">搜索功能</span> <kbd>Ctrl K</kbd></button>
            ${attentionCount > 0 && html`<button class="icon-btn attention-btn" type="button" title="查看需要你处理的事项" onClick=${onAttention}>待处理 <span class="count">${attentionCount}</span></button>`}
            <span class="topbar-sep" aria-hidden="true"></span>
            <button class="icon-btn" aria-expanded=${usageOpen} onClick=${() => setUsageOpen(!usageOpen)}>套餐与用量</button>
            <button class="icon-btn" aria-pressed=${layout.bin} title="显示或隐藏素材箱" onClick=${() => setLayout({...layout, bin: !layout.bin})}>素材箱</button>
            <button class="icon-btn" aria-pressed=${layout.insp} title="显示或隐藏检查器" onClick=${() => setLayout({...layout, insp: !layout.insp})}>检查器</button>
            <details class="workspace-menu"><summary title="管理预览文件和其他工具">更多</summary>
                <nav aria-label="更多工具">
                    <span class="menu-label">质量与素材</span>
                    <a class="link" href="/video-retrieval-acceptance.html" target="_blank" rel="noopener">视频检索验收单</a>
                    <a class="link" href="/acceptance">验收流程</a>
                    <a class="link" href="/proxy-space">管理预览文件</a>
                    <span class="menu-label">旧版页面（功能已并入工作台）</span>
                    <a class="link" href="/">旧版素材工作台</a>
                    <a class="link" href="/creation">旧版创作页</a>
                </nav>
            </details>
        </div>
        ${usageOpen && html`<${EntitlementPanel} key=${project} project=${project} onClose=${() => setUsageOpen(false)} />`}
    </header>`;
}

function EntitlementPanel({project, onClose}) {
    const [data, setData] = useState(null);
    const [busy, setBusy] = useState(true);
    const [error, setError] = useState("");
    const active = useRef(null);
    const load = async (signal, plan) => {
        setBusy(true); setError("");
        try {
            if (plan) {
                const selected = await client.api("/api/entitlement", {}, {signal, body: {plan}});
                if (!signal.aborted) setData(selected);
            }
            const next = await client.api("/api/entitlement", {projectId: project || undefined}, {signal});
            if (!signal.aborted) setData(next);
        } catch (reason) {
            if (!signal.aborted) { setData(null); setError(`本地评估套餐 · 本次用量未知。${reason.message}`); }
        } finally {
            if (!signal.aborted) setBusy(false);
        }
    };
    useEffect(() => {
        const controller = new AbortController();
        active.current = controller;
        void load(controller.signal);
        return () => controller.abort();
    }, []);
    const analysis = data?.analysisUsage;
    const analysisQuotaAvailable = data && data.analysisQuotaUnavailable !== true
        && (data.monthlyAnalysisMinutes === null || Number.isFinite(data.monthlyAnalysisMinutes))
        && Number.isFinite(data.analysisMinutesThisMonth) && Number.isInteger(data.analysisRunsThisMonth);
    const quota = (used, limit, unit) => limit == null
        ? `${used} ${unit}（不限）` : `${used} / ${limit} ${unit}`;
    return html`<section class="entitlement-panel" aria-label="套餐与用量">
        <div class="entitlement-head"><h2>套餐与用量</h2><span class="spacer"></span>
            <button class="btn ghost" aria-label="关闭套餐与用量" onClick=${onClose}>关闭</button></div>
        ${data && html`<label class="form-row">本地评估套餐
            <select class="select" aria-label="本地评估套餐" value=${data.plan} disabled=${busy}
                onChange=${e => void load(active.current.signal, e.currentTarget.value)}>
                ${Object.entries(data.plans).map(([id, label]) => html`<option value=${id}>${label}</option>`)}
            </select></label>
            <div class="entitlement-usage">
                <h3>本机用量 · ${data.usageMonth} UTC</h3>
                <dl><dt>成片</dt><dd>${quota(data.rendersThisMonth, data.monthlyRenders, "次")}</dd>
                    <dt>准备录像</dt><dd>${quota(data.preparationMinutesThisMonth, data.monthlyPreparationMinutes, "分钟")}</dd>
                    <dt>视频分析原片时长</dt><dd>${analysisQuotaAvailable
                        ? `${quota(data.analysisMinutesThisMonth.toFixed(2), data.monthlyAnalysisMinutes, "分钟")} · 已受理 ${data.analysisRunsThisMonth} 次`
                        : "本机分析用量暂不可用"}</dd></dl>
                <p class="hint">按本机受理的视频分析运行计入原片时长，同一项目的同一运行续跑只计一次。准备录像单独统计，实际付款以账单为准。</p>
                ${analysis && html`<h3>当前项目 · 已完成视频分析</h3>
                    <dl><dt>本月</dt><dd>${analysis.completedRunsThisMonth} 个版本 · ${analysis.sourceMinutesThisMonth} 分钟</dd>
                        <dt>累计</dt><dd>${analysis.completedRunsTotal} 个版本 · ${analysis.sourceMinutesTotal} 分钟</dd></dl>
                    <p class="hint">按已完成版本的原片时长统计。</p>`}
                ${data.analysisUsageUnavailable && html`<p class="hint">当前项目的分析统计暂不可用。</p>`}
                <p class="hint">${Object.entries(data.features).map(([key, enabled]) =>
                    `${data.featureLabels[key]} ${enabled ? "可用" : "未包含"}`).join(" · ")}</p>
                ${data.watermark && html`<p class="hint">新成片带 ${data.watermark} 水印。</p>`}
            </div>`}
        ${busy && html`<p role="status">正在读取用量…</p>`}
        ${error && html`<p role="alert">${error}</p>`}
        <button class="btn ghost" disabled=${busy} onClick=${() => void load(active.current.signal)}>刷新用量</button>
    </section>`;
}

// "横屏 1280×720 · 0:32 · 15.2 MB" so finished videos can be told apart in the list.
function videoFacts({width, height, durationSeconds, sizeBytes}) {
    const shape = width > height ? "横屏" : width < height ? "竖屏" : "方形";
    const total = Math.round(durationSeconds ?? -1), clock = total < 0 ? null : `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
    return [`${shape} ${width}×${height}`, clock, sizeBytes ? `${(sizeBytes / 1048576).toFixed(1)} MB` : null].filter(Boolean).join(" · ");
}

function Bin({onGuide, project, runs, removedRuns, hiddenImports, onImportChange, onMaterialChange, runsLoaded = false, importProgress, runId, setRunId, works, onOpen, onImport, onBatch, onHistory, onInventoryPreview, hidden, top, filterControls}) {
    const [confirming, setConfirming] = useState(null);
    const [busy, setBusy] = useState(false);
    const [materialMessage, setMaterialMessage] = useState(null);
    const change = async (group, removed) => {
        setBusy(true); setMaterialMessage(null);
        try {
            if (group.batchId) await onImportChange(group, removed);
            else await onMaterialChange(group.key, removed);
            setConfirming(null);
            setMaterialMessage({text: removed ? "已从项目移除录像。" : "已恢复录像。"});
        } catch (error) {
            setMaterialMessage({error: true, text: `${removed ? "移除" : "恢复"}失败：${error.message}`});
        } finally { setBusy(false); }
    };
    const groups = Object.keys(KIND).map((kind) => [kind, works.filter((job) => job.kind === kind)]).filter(([, list]) => list.length);
    const selectedRun = runs.find(run => run.id === runId);
    const active = groupRecordings(runs), removed = groupRecordings(removedRuns);
    const inventoryRuns = active.map(group => group.runs.find(run => run.completedEligible) || group.runs[0]);
    const registeredIds = new Set([...runs, ...removedRuns].map(run => run.id));
    for (const item of hiddenImports) registeredIds.add(item.runId);
    const hiddenCount = removed.length + hiddenImports.length;
    const removedSources = new Set(removed.map(group => group.key));
    const importing = (importProgress?.progress?.items || []).filter(row =>
        !registeredIds.has(row.runId) && !removedSources.has(row.sourceSha256) && !runs.some(r=>row.sourceSha256 && row.sourceSha256===r.sourceSha256 && r.completedEligible && row.status==="prepared"));
    const pendingCount = pendingRecordings(runs).length;
    const registering = importProgress?.live && !importProgress.progress ? importProgress.registeringNames || [] : [];
    return html`<aside class="panel media-bin" hidden=${hidden} aria-label="素材箱">
        <div class="panel-head">素材箱</div>
        <div class="panel-body">
            ${project && html`<div class="media-bin-actions">
                <button class="btn" type="button" title="用 Windows 文件管理器多选本机视频" onClick=${onImport}>添加素材</button>
                <button class="btn ghost" type="button" title="勾选多段录像，确认后按顺序分析" onClick=${()=>onBatch()}>批量分析</button>
                <button class="btn ghost" type="button" title="查看导入任务和历史" onClick=${onHistory}>导入记录</button>
            </div>`}
            ${project && pendingCount>0 && !importProgress?.live && html`<button class="btn analyze-all" onClick=${()=>onBatch(true)}>${pendingCount>20?"先分析前 20 段":"分析全部待处理素材（"+pendingCount+"）"}</button>`}
            ${project && selectedRun && !importProgress?.live && html`<div class="next-step" aria-label="下一步" role="region">
                ${selectedRun.completedEligible ? html`<strong>画面已分析</strong>
                    <button class="btn ghost" onClick=${()=>onGuide({dialog:"analysis",run:selectedRun})}>分析记录</button>
                    <p>按稿子自动剪，也可以在下方搜片段。</p>
                    <button class="btn" onClick=${()=>onGuide({ws:"edit",focus:"#direction-panel"})}>去剪辑</button>`
                : selectedRun.preparedPreview ? html`<strong>${selectedRun.errorCode==="analysis.coverage_gap"?"有片段需要补分析":selectedRun.status==="failed"?"分析未完成":"已导入，可以预览"}</strong>
                    <p>${selectedRun.status==="failed"?"点「分析素材」查看原因、继续分析或换模型。":"只分析这段，或直接标记起点和终点。"}</p>
                    <button class="btn" onClick=${()=>onGuide({dialog:"analysis",run:selectedRun})}>分析素材</button>
                    <button class="btn ghost" onClick=${()=>onGuide({ws:"assets",panel:"insp",focus:"#manual-selection"})}>去手动选段</button>`
                : html`<p>打开「导入记录」查看这段录像的进度。</p>`}
            </div>`}
            ${project && html`<${ProjectCoverageGaps} key=${project} project=${project} runs=${runs}
                   onInspect=${run=>onGuide({dialog:"analysis",run})} />`}
            ${project && html`<${SourceInventory} key=${JSON.stringify(inventoryRuns.map(run => [run.id, run.sourceSha256]))}
                project=${project} runs=${inventoryRuns} onSelect=${setRunId} onPreview=${onInventoryPreview} />`}
            <div class="section-label">原始录像（${active.length} 个文件${importing.length ? ` · 另有 ${importing.length} 个${importProgress.live ? "导入中" : "待处理"}` : ""}）</div>
            <div class="recordings-list">${registering.map(name => html`<div class="row"><span class="name">${name}</span><span class="meta">正在登记</span></div>`)}
                ${active.map(group => html`<${Recording} key=${group.key} group=${group} runId=${runId} onSelect=${setRunId}
                busy=${busy} confirming=${confirming === group.key} onRemove=${project && group.runs[0].sourceSha256 && (() => { setConfirming(group.key); setMaterialMessage(null); })}
                onConfirm=${() => change(group, true)} onCancel=${() => setConfirming(null)} />`)}
                ${importing.map(row => html`<${PendingRecording} key=${row.runId} row=${row} job=${importProgress}
                    busy=${busy} confirming=${confirming === row.runId} onConfirm=${() => change({...row, batchId: importProgress.batchId}, true)}
                    onRemove=${() => { setConfirming(row.runId); setMaterialMessage(null); }} onCancel=${() => setConfirming(null)} />`)}</div>
            ${importProgress?.live && html`<p class="hint" role="status">正在准备导入的录像。完成后会自动更新列表。</p>`}
            ${importProgress?.readError && html`<p class="hint" role="alert">暂时无法刷新导入进度。请打开「导入记录」。</p>`}
            ${importing.length > 0 && !importProgress.live && !importProgress.readError && html`<p class="hint">未完成的录像可在「导入记录」继续。</p>`}
            ${materialMessage && html`<p class="note" role=${materialMessage.error ? "alert" : "status"}>${materialMessage.text}</p>`}
            ${hiddenCount > 0 && html`<details class="group">
                <summary>已移除素材（${hiddenCount}）</summary>
                ${hiddenImports.map(item => html`<div class="actions-row" key=${item.runId}>
                    <span>${item.sourceName} · 单次导入</span>
                    <button class="btn ghost" type="button" disabled=${busy}
                        aria-label=${`恢复导入 ${item.sourceName}`} onClick=${() => change(item, false)}>恢复</button>
                </div>`)}
                ${removed.map(group => html`<div class="actions-row" key=${group.key}>
                    <span>${group.runs[0].sourceName}</span>
                    <button class="btn ghost" type="button" disabled=${busy}
                        aria-label=${`恢复 ${group.runs[0].sourceName}`} onClick=${() => change(group, false)}>恢复</button>
                </div>`)}
            </details>`}
            ${!runs.length && !hiddenCount && !importProgress?.live && !importing.length && (runsLoaded ? html`<div class="note first-run" role="note" aria-label="第一次使用">
                <strong>第一次使用：三步出片</strong>
                <ol><li>${!project ? html`<button class="btn ghost" type="button" onClick=${onImport}>新建项目</button>` : "点击「添加素材」导入视频。"}</li>
                <li>点「分析素材」，确认要发送的画面和费用。</li><li>点「去剪辑」，贴入稿件，选好方案后导出。</li></ol>
            </div>` : html`<p class="note">这里会列出项目里的录像。</p>`)}
            <div class="media-bin-tools">${top}</div>
            <div class="section-label">我的作品</div>
            ${filterControls}
            ${groups.map(([kind, list]) => html`<details class="group" open=${kind === "render"}>
                <summary>${KIND[kind]}（${list.length}）</summary>
                ${list.slice(0, 20).map((job) => {
                    const openable = canOpenWork(job);
                    const newest = openable && job === list.find((j) => j.status === "completed");
                    const reason = job.error?.message || "";
                    const meta = job.status === "completed" ? (openable ? (newest ? "最新 · 打开" : "打开") : "") : client.jobStatus(job.status) + (reason ? `：${reason}` : "");
                    return html`<button class="row" disabled=${!openable} title=${openable ? (["publication", "package"].includes(job.kind) ? "在发布区打开" : "在剪辑区打开") : reason || client.jobStatus(job.status)} onClick=${() => onOpen(job)}><span class=${`dot ${job.status === "completed" ? "ok" : job.status === "failed" ? "bad" : "warn"}`}></span>
                    <span class="name">${job.name ? html`${job.name}<small style=${{display: "block", opacity: 0.7}}>${new Date(job.createdAt).toLocaleString("zh-CN", {hour12: false})}</small>` : new Date(job.createdAt).toLocaleString("zh-CN", {hour12: false})}${job.video ? html`<small class="video-facts" style=${{display: "block", opacity: 0.7}}>${videoFacts(job.video)}</small>` : null}</span><span class="meta">${meta}</span></button>`;
                })}
            </details>`)}
            ${!groups.length && html`<p class="note">生成的成片、方案会出现在这里。</p>`}
        </div>
    </aside>`;
}

function PendingRecording({row, job, busy, confirming, onRemove, onConfirm, onCancel}) {
    const ready = ["prepared", "coverage_blocked", "analysis_started"].includes(row.status);
    const label = ready ? "正在加入列表" : job.live && row.status === "pending" ? "已登记，排队中"
        : job.live && row.status === "running" ? "本机准备中" : "准备未完成";
    return html`<div class="pending-recording" data-import-run=${row.runId}>
        <div class="row"><span class="name">${row.sourceName}</span><span class="meta">${label}</span></div>
        ${confirming ? html`<div class="note">
            <p>只移除本次导入。本地准备会继续，原文件和其他版本都会保留。</p>
            <div class="actions-row">
                <button class="btn" type="button" disabled=${busy} onClick=${onConfirm}>确认移除</button>
                <button class="btn ghost" type="button" disabled=${busy} onClick=${onCancel}>取消</button>
            </div>
        </div>` : html`<button class="btn ghost" type="button" disabled=${busy || !job.batchId}
            aria-label=${`从项目移除… ${row.sourceName}`} onClick=${onRemove}>从项目移除…</button>`}
    </div>`;
}

function Recording({group, runId, onSelect, busy, confirming, onRemove, onConfirm, onCancel}) {
    const run = group.runs.find((r) => r.id === runId) || group.runs.find((r) => r.completedEligible) || group.runs.find(canPreviewRun) || group.runs[0];
    return html`<div class="recording">
        <button class="row" aria-current=${group.runs.some((r) => r.id === runId)} disabled=${!canPreviewRun(run)} title=${run.sourceName + (run.completedEligible ? " · 可按内容查找片段" : run.preparedPreview ? " · 可预览原片或手动剪辑" : "")}
            onClick=${() => onSelect(run.id)}><span class=${`dot ${run.completedEligible ? "ok" : run.preparedPreview ? "warn" : "bad"}`}></span><span class="name">${run.sourceName || run.id.slice(0, 8)}</span><span class="meta">${run.completedEligible ? "已分析" : run.status === "failed" ? "分析未完成" : run.preparedPreview ? "可预览" : "未就绪"}</span></button>
        ${group.runs.length > 1 && html`<details class="group"><summary>分析记录（${group.runs.length}）</summary>
            ${group.runs.map((version, i) => html`<button class="row" data-analysis-run=${version.id} title=${version.id} disabled=${!canPreviewRun(version)} aria-current=${version.id === runId}
                onClick=${() => onSelect(version.id)}><span class="name">${version.analysisModel || version.analysisProfile || "分析"} · ${i + 1} · ${version.id.slice(0, 8)}</span><span class="meta">${version.completedEligible ? "查看" : version.status === "failed" ? "分析未完成" : version.preparedPreview ? "预览原片" : "未完成"}</span></button>`)}
        </details>`}
        ${onRemove && (confirming ? html`<div class="note">
            <p>将「${run.sourceName}」从项目素材列表移除？本地原文件、分析记录和已保存的剪辑会保留。正在进行的分析会继续。</p>
            <div class="actions-row">
                <button class="btn" type="button" disabled=${busy} onClick=${onConfirm}>确认移除</button>
                <button class="btn ghost" type="button" disabled=${busy} onClick=${onCancel}>取消</button>
            </div>
        </div>` : html`<button class="btn ghost" type="button" disabled=${busy}
            aria-label=${`从项目移除… ${run.sourceName}`} onClick=${onRemove}>从项目移除…</button>`)}
    </div>`;
}

function Viewer({sourceName, onSeek, togglePlayback, onClockInvalid, clock, media, preview, preferProxy, proxyHttpFailed, proxyFailReason, onPreferPreview, onProxyHttpError, videoRef, onPreviewMetadata, time, setTime, selected, rangeOrigin, onFullSource}) {
    const src = preview?.url || null;
    const [playing, setPlaying] = useState(false);
    const [originalError, setOriginalError] = useState("");
    const [player, setPlayer] = useState({position: 0, duration: 0});
    useEffect(() => { setOriginalError(""); setPlayer({position: 0, duration: 0}); }, [src]);
    const bounded = selected && clock && selected.startUs < selected.endUs
        && SourceClock.sourceUsToPlayerSeconds(clock, selected.startUs) !== null
        && SourceClock.sourceUsToPlayerSeconds(clock, selected.endUs) !== null;
    const playableStart = bounded ? Math.max(selected.startUs, clock.videoStartUs) : null;
    const hasPicture = bounded && playableStart < Math.min(selected.endUs, clock.videoEndUs);
    const canPlay = src && (!rangeOrigin || hasPicture);
    const min = hasPicture ? playableStart : clock?.videoStartUs ?? 0;
    const max = hasPicture ? Math.min(selected.endUs, clock.videoEndUs) : clock?.videoEndUs ?? player.duration;
    const position = clock ? time : player.position;
    const updatePlayer = (el) => {
        if (!clock && Number.isFinite(el.duration)) setPlayer({position: el.currentTime * 1e6, duration: el.duration * 1e6});
    };
    const scrub = (value) => {
        if (clock) { onSeek(value); return; }
        const el = videoRef.current;
        if (el && Number.isFinite(el.duration)) {
            el.pause();
            el.currentTime = value / 1e6;
            updatePlayer(el);
        }
    };
    useLayoutEffect(() => {
        const el = videoRef.current;
        if (!el || !bounded) return;
        let frame = 0;
        const bound = () => {
            cancelAnimationFrame(frame);
            if (el.seeking) { if (!el.paused) frame = requestAnimationFrame(bound); return; }
            const source = SourceClock.playerToSourceUs(clock, el.currentTime);
            if (source !== null && source >= selected.endUs) {
                el.pause();
                if (Math.abs(source - selected.endUs) > 1000) el.currentTime = SourceClock.sourceUsToPlayerSeconds(clock, selected.endUs);
                setTime(selected.endUs);
            } else if (!el.paused) frame = requestAnimationFrame(bound);
        };
        const play = () => {
            if (!hasPicture) { el.pause(); return; }
            const source = SourceClock.playerToSourceUs(clock, el.currentTime);
            if (source === null || source >= selected.endUs || source < playableStart) el.currentTime = SourceClock.sourceUsToPlayerSeconds(clock, playableStart);
            cancelAnimationFrame(frame); bound();
        };
        const pause = () => cancelAnimationFrame(frame);
        el.addEventListener("play", play); el.addEventListener("timeupdate", bound); el.addEventListener("pause", pause);
        return () => { cancelAnimationFrame(frame); el.removeEventListener("play", play); el.removeEventListener("timeupdate", bound); el.removeEventListener("pause", pause); };
    }, [selected, src, clock, bounded, playableStart, hasPicture]);
    return html`<section class="viewer source-viewer" aria-label="预览窗" data-source-clock=${clock ? "ready" : "unavailable"}>
        <header class="source-preview-head"><strong>原片预览</strong>
            ${sourceName && html`<span title=${sourceName}>${sourceName}</span>`}</header>
        ${src
            ? html`<video ref=${videoRef} src=${src} preload="metadata" playsinline
                onLoadedMetadata=${(e) => {
                    updatePlayer(e.currentTarget);
                    onPreviewMetadata({element: e.currentTarget, url: e.currentTarget.currentSrc});
                }}
                onTimeUpdate=${(e) => { const source = SourceClock.playerToSourceUs(clock, e.currentTarget.currentTime); if (source !== null) setTime(source); else updatePlayer(e.currentTarget); }}
                onDurationChange=${e => { if (clock && SourceClock.durationChangeVerdict(clock, e.currentTarget.duration, true)) onClockInvalid(); }}
                onError=${(e) => {
                    const el = e.currentTarget;
                    const src = el.currentSrc || el.getAttribute("src") || "";
                    const assigned = preview?.url || "";
                    if (!assigned || !src) return;
                    try { if (new URL(src, location.href).href !== new URL(assigned, location.href).href) return; } catch { return; }
                    if (preview?.source === "proxy") onProxyHttpError?.(el);
                    else setOriginalError(SourceClock.playbackErrorText(el.error));
                }}
                onPlay=${() => setPlaying(true)} onPause=${() => setPlaying(false)} onClick=${(e) => { if (canPlay) togglePlayback(e.currentTarget); }}></video>`
            : html`<div class="empty">${sourceName ? "正在打开「" + sourceName + "」" : "从素材列表选择一段录像"}</div>`}
        <div class="transport">
            <button class="icon-btn" title="播放或暂停原片（空格键）" disabled=${!canPlay} onClick=${() => togglePlayback(videoRef.current)}>${playing ? "暂停" : "播放"}</button>
            ${src && html`<input class="preview-progress" type="range" min=${min} max=${Math.max(min, max)}
                step="any" value=${Math.max(min, Math.min(max, position))} disabled=${!canPlay || max <= min}
                aria-label="预览进度" aria-valuetext=${timecode(position)} title="拖动定位画面，方向键微调"
                onInput=${e => scrub(Math.round(e.currentTarget.valueAsNumber))} />`}
            <span class="tc">${clock ? timecode(time) : src ? timecode(player.position) : "00:00.000"} / ${media ? timecode(media.durationUs) : "00:00.000"}</span>
            ${src ? html`<span class="preview-source" data-preview-source=${preview.source}>${preview.source === "proxy" ? "编辑代理（非原片）" : "原始素材"}</span>` : null}
            ${media?.sourceHasAudio === false ? html`<span class="hint" data-audio-status="silent">这段录像没有声音</span>` : null}
            ${src && media?.proxyUrl ? html`<label id="proxy-toggle"><input type="checkbox" id="proxy-toggle-input" checked=${preferProxy !== false} onChange=${(e) => onPreferPreview(e.currentTarget.checked)} /> 使用编辑代理预览（360p，仅用于流畅浏览）</label>` : null}
            ${originalError ? html`<span class="hint" data-original-playback-error>${originalError}</span>` : proxyHttpFailed ? html`<span class="hint" data-preview-clock-reason=${proxyFailReason || "proxy_http_failed"}>${SourceClock.previewClockReason(proxyFailReason || "proxy_http_failed")}</span>` : preview?.reason ? html`<span class="hint" data-preview-clock-reason=${preview.reason}>${SourceClock.previewClockReason(preview.reason)}</span>` : null}
            <span class="spacer"></span>
            ${!clock && src ? html`<span class="hint">无法精确定位片段，可观看整段录像</span>` : null}
            ${bounded && !hasPicture ? html`<span class="hint">选段内没有可播放画面，不能预览；取景范围已保留</span>`
                : bounded && selected.startUs < clock.videoStartUs ? html`<span class="hint">片段开头无画面，从首个可播放画面开始，仍在选段终点暂停</span>` : null}
            ${(selected || rangeOrigin) && html`<span class="hint">${bounded ? `仅播放${rangeOrigin || "选中"}片段` : "片段寻址不可用"}</span><button class="btn ghost" onClick=${onFullSource}>查看整段录像</button>`}
            <span class="tc">空格 播放/暂停 · ←/→ 1 秒 · J/L 上/下一段</span>
        </div>
    </section>`;
}

function Timeline({clock, sourceUrl, onManualSelection, onPlanSource, project, view, sourceView, localOnly, onPreviewSegment, seekReady, onSeekSource, time, selected, selectedRange, onSelect, inBasket}) {
    const area = useRef(null);
    const [width, setWidth] = useState(800);
    const [zoom, setZoom] = useState(1);
    const [scrollLeft, setScrollLeft] = useState(0);
    const shots = useShotBoundaries(project, sourceView);
    useEffect(() => {
        const el = area.current; if (!el) return;
        const observer = new ResizeObserver(([entry]) => setWidth(Math.max(1, entry.contentRect.width)));
        observer.observe(el); return () => observer.disconnect();
    }, []);
    const duration = sourceView?.media?.durationUs || view?.media?.durationUs || 0;
    const scale = duration ? (width * zoom) / duration : 0; // px per µs
    const step = duration ? [1, 2, 5, 10, 15, 30, 60, 120, 300].find((s) => s * 1e6 * scale >= 70) || 600 : 0;
    const ticks = step ? Array.from({length: Math.floor(seconds(duration) / step) + 1}, (_, i) => i * step) : [];
    const analysis = useMemo(() => {
        const ends = [];
        const intervals = [...(view?.timeline || [])].sort((a, b) => a.startUs - b.startUs).map(event => {
            const free = ends.findIndex(end => end <= event.startUs);
            const lane = free < 0 ? ends.length : free;
            ends[lane] = event.endUs;
            return {event, lane};
        });
        return {intervals, height: ends.length * 16};
    }, [view]);
    return html`<section class="timeline asset-timeline" aria-label="时间轴">
        <div class="panel-head">时间轴
            <span class="track-label">${view ? `${view.timeline.length} 个分析片段` : ""}</span>
            <span class="spacer"></span>
            ${onPlanSource && html`<button class="btn" type="button" onClick=${onPlanSource}>用这段录像做方案</button>`}
            ${onManualSelection && html`<button class="btn ghost" type="button" aria-controls="manual-selection"
                title="标记入点和出点，把素材放入剪辑时间轴" onClick=${onManualSelection}>手动选段</button>`}
            <button class=${localOnly ? "btn shot-detect" : "btn ghost shot-detect"} type="button"
                title=${localOnly ? "免费扫描镜头切换，把录像分成可点播的片段" : "标出原片的镜头切换位置"} disabled=${!sourceView || shots.status === "scanning"} onClick=${shots.detect}>${localOnly ? "本机分片" : "检测镜头切换"}</button>
            <div class="timeline-zoom" role="group" aria-label="时间轴缩放">
                <button class="icon-btn" title="缩小时间轴" aria-label="缩小时间轴" onClick=${() => setZoom(Math.max(1, zoom / 2))} disabled=${zoom <= 1}>－</button>
                <button class="icon-btn" title="显示整段录像" onClick=${() => setZoom(1)}>适配</button>
                <button class="icon-btn" title="放大时间轴" aria-label="放大时间轴" onClick=${() => setZoom(Math.min(32, zoom * 2))}>＋</button>
            </div>
        </div>
        <${ShotStatus} localOnly=${localOnly} status=${shots.status} report=${shots.report} error=${shots.error} seekReady=${seekReady} />
        <div class="track-area" ref=${area} onScroll=${e => setScrollLeft(e.currentTarget.scrollLeft)}>
            ${(view || sourceView) && html`<div style=${{width: `${width * zoom}px`, position: "relative"}}>
                ${clock && html`<input class="timeline-progress" type="range" min=${clock.videoStartUs}
                    max=${clock.videoEndUs} step="any" value=${Math.max(clock.videoStartUs, Math.min(clock.videoEndUs, time))}
                    disabled=${!seekReady} aria-label="素材时间轴进度" aria-valuetext=${timecode(time)}
                    title="拖动跳到原片任意位置，方向键微调"
                    onInput=${e => onSeekSource(Math.round(e.currentTarget.valueAsNumber))} />`}
                <div class="ruler">${ticks.filter(s => s === 0 || (duration - s * 1e6) * scale > 62).map((s) => html`<span style=${{left: `${s * 1e6 * scale}px`}}>${timecode(s * 1e6).slice(0, 5)}</span>`)}
                    ${duration > 0 && html`<span class="source-end">${timecode(duration)}</span>`}</div>
                ${duration > 0 && html`<${SourceFilmstrip} key=${JSON.stringify([project, sourceView?.runId, sourceUrl])}
                    src=${sourceUrl} clock=${clock} duration=${duration} width=${width * zoom} viewportWidth=${width}
                    scrollLeft=${scrollLeft} timecode=${timecode} seekReady=${seekReady} onSeek=${onSeekSource} />`}
                ${shots.report ? html`<${ShotMarkers} report=${shots.report} scale=${scale} timecode=${timecode} seekReady=${seekReady} onSeek=${onSeekSource} />` : null}
                ${analysis.intervals.length > 0 && html`<div class="source-track-label">分析片段 · 点击预览 · 空白处无分析片段</div>`}
                ${(analysis.intervals.length > 0 || (localOnly && shots.report)) && html`<div class=${view ? "track analysis-track" : "track"}
                    style=${view ? {height: `${analysis.height}px`} : null}>
                    ${localOnly && shots.report && html`<${LocalShotSegments} report=${shots.report} duration=${duration} scale=${scale}
                        timecode=${timecode} seekReady=${seekReady} onPreview=${onPreviewSegment} />`}
                    ${analysis.intervals.map(({event, lane}) => {
                        return html`<button key=${event.eventId} class=${`clip analysis-interval${inBasket.has(event.eventId) ? " in-basket" : ""}`} aria-current=${selected?.eventId === event.eventId} title=${`${timecode(event.startUs)} – ${timecode(event.endUs)} · ${event.displayFacts?.[0] || ""}`}
                            data-start-us=${event.startUs} data-end-us=${event.endUs}
                            style=${{left: `${event.startUs * scale}px`, width: `${event.startUs === event.endUs ? 3 : (event.endUs - event.startUs) * scale}px`, top: `${lane * 16 + 1}px`}}
                            onClick=${() => onSelect(event)} aria-label=${`片段 ${event.startTimecode}`}></button>`;
                    })}
                </div>`}
                <div class="playhead source-playhead" style=${{left: `${Math.min(width * zoom - 1, time * scale)}px`}}></div>
                ${selectedRange && html`<div class="selected-range-track" role="group" aria-label="选段播放范围">
                    <span style=${{left: `${selectedRange.startUs * scale}px`, width: `${(selectedRange.endUs - selectedRange.startUs) * scale}px`}}
                        title=${`播放范围 ${timecode(selectedRange.startUs)} – ${timecode(selectedRange.endUs)}`}></span>
                </div>`}
            </div>`}
            ${!view && !sourceView && html`<p class="note">选择录像后，这里显示整段原片预览和已有分析片段。</p>`}
        </div>
    </section>`;
}

function Inspector({project, view, selected, run, hidden, inBasket, onBasket, onRange, manualSelection, sourceClock, onSeekEvidence,
    onPlayReview, frameText, onLoadFrameText}) {
    const {images, registered} = useMemo(() => {
        const frames = (view?.evidence || []).filter(e => e.kind === "image");
        const byId = new Map(frames.map(({id, startUs, url}) => [id, {
            id, startUs, src: client.sameOrigin(url, "/api/evidence"),
        }]));
        const chosen = new Set(selected?.evidenceIds || []);
        const images = [...chosen].map(id => byId.get(id)).filter(frame => frame?.src);
        const registered = [...images, ...[...byId.values()].filter(frame => !chosen.has(frame.id))]
            .filter(frame => Number.isSafeInteger(frame.startUs) && frame.startUs >= 0)
            .map(({id, startUs}) => ({id, startUs,
                src: "/api/evidence?" + new URLSearchParams({project, run: run?.id, id})}));
        return {images, registered};
    }, [view, selected, project, run?.id]);
    return html`<aside class="panel" hidden=${hidden} aria-label="检查器">
        <div class="panel-head">检查器</div>
        <div class="panel-body">
            ${manualSelection}
            ${project && html`<${SavedObservations}
                key=${JSON.stringify([project, run?.id, run?.mediaId, run?.sourceSha256, selected?.eventId, selected?.startUs, selected?.endUs, images, registered[0]?.id])}
                project=${project} run=${run} selected=${selected} images=${registered} clock=${sourceClock} onSeek=${onSeekEvidence}
                timecode=${timecode} options=${view?.detailQueryOptions} />`}
            ${Array.isArray(view?.visionWindowReuse) && view.visionWindowReuse.length > 0 && html`
                <div class="field"><div class="k">复用的视觉窗口</div>
                    <ul class="facts">${view.visionWindowReuse.map(({sourceRunId, windows}) => html`
                        <li key=${sourceRunId}>${windows} 窗 · 原分析 <code>${sourceRunId}</code></li>`)}</ul>
                </div>`}
            ${selected && view ? html`
                <div class="field"><div class="k">取景选段</div><div class="v num">${timecode(selected.startUs)} – ${timecode(selected.endUs)}（${(seconds(selected.endUs - selected.startUs)).toFixed(1)} 秒）</div>
                    <div class="pair even"><label class="form-row">入点（秒）<input class="input" aria-label="选段入点" type="number" min="0" step="0.1" value=${selected.startUs / 1e6} onInput=${(e) => { if (e.currentTarget.value !== "") onRange({startUs: Math.round(Number(e.currentTarget.value) * 1e6)}); }} /></label>
                        <label class="form-row">出点（秒）<input class="input" aria-label="选段出点" type="number" min="0" max=${view.media.durationUs / 1e6} step="0.1" value=${selected.endUs / 1e6} onInput=${(e) => { if (e.currentTarget.value !== "") onRange({endUs: Math.round(Number(e.currentTarget.value) * 1e6)}); }} /></label></div>
                    <p class="hint">分析区间 ${timecode(selected.analysisStartUs)} – ${timecode(selected.analysisEndUs)}；取景可包含上下文，需覆盖原观察位置。扩展画面请回看确认。</p>
                    <div class="actions-row"><button class=${inBasket ? "btn ghost" : "btn"} onClick=${onBasket}>${inBasket ? "移出片段篮" : "加入片段篮"}</button><span class="hint">快捷键 B</span></div></div>
                <div class="field"><div class="k">分析描述（模型观察，未经人工核对）</div><ul class="facts">${(selected.displayFacts || selected.observableFacts || []).map((fact) => html`<li>${fact}</li>`)}</ul></div>
                <${ActionReview} key=${JSON.stringify([project, run?.id, run?.sourceSha256, selected.eventId])}
                    view=${view} selected=${selected} clock=${sourceClock} onSeek=${onSeekEvidence} onPlay=${onPlayReview}
                    timecode=${timecode} frameText=${frameText} onLoadFrameText=${onLoadFrameText} />
                ${run?.completedEligible && selected.eventId && html`<${EventDetailCheck}
                    key=${JSON.stringify([project, run.id, run.sourceSha256, selected.eventId])} project=${project} run=${run} eventId=${selected.eventId} />`}
                ${selected.uncertainty && html`<div class="field"><div class="k">不确定</div><div class="v">${selected.uncertainty}</div></div>`}
                ${images.length ? html`<div class="field"><div class="k">模型引用的采样帧</div><div class="thumbs">${images.map(({id, startUs, src}) => {
                    const canSeek = sourceClock && Number.isSafeInteger(startUs)
                        && startUs >= sourceClock.videoStartUs && startUs < sourceClock.videoEndUs;
                    const label = Number.isSafeInteger(startUs) ? `${(startUs / 1e6).toFixed(3)} 秒` : "时间不可用";
                    return html`<button class="sample-frame btn ghost" key=${id} type="button" disabled=${!canSeek}
                        data-evidence-source-us=${startUs} aria-label=${`定位采样帧 ${label}`} onClick=${() => onSeekEvidence(startUs)}>
                        <img src=${src} alt="" loading="lazy" /><span>${label}</span></button>`;
                })}</div></div>` : null}`
            : run ? html`
                <div class="field"><div class="k">录像</div><div class="v">${run.sourceName}</div></div>
                <div class="field"><div class="k">时长</div><div class="v num">${timecode(run.durationUs || 0)}</div></div>
                <div class="field"><div class="k">分析</div><div class="v"><span class="badge">${view ? `${view.timeline.length} 个片段 · ${view.evidence.length} 张采样帧` : run.preparedPreview ? (run.status === "failed" ? "可预览 · 分析未完成" : "可预览 · 尚未按内容分析") : "读取中"}</span></div></div>
                <p class="note">${run.preparedPreview ? "在时间轴点「本机分片」，再点片段播放。按内容搜索要先做分析；手动选段不用分析。" : "点时间轴上的片段，查看它的描述和采样帧。"}</p>`
            : html`<p class="note">选中录像或片段后，这里显示它的详细信息。</p>`}
        </div>
    </aside>`;
}

const root = document.getElementById("studio");
root.replaceChildren(); root.classList.remove("boot");
render(html`<${App} />`, root);
