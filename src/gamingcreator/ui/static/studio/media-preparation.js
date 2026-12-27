import {h} from "../vendor/preact.module.js";
import {useEffect, useLayoutEffect, useMemo, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {AnalysisHandoff} from "./analysis.js";

const html = htm.bind(h);
const PAGE_SIZE = 20;
const STATES = {queued: "排队中", pending: "待准备", running: "准备中", cancelling: "正在停止", finished: "准备完成",
    partial: "部分准备完成", failed: "准备失败", stopped: "已中断", cancelled: "已停止", prepared: "已准备", coverage_blocked: "覆盖不足", analysis_started: "后续分析已开始"};
const ACTIVE = ["queued", "running", "cancelling"];
const canPreview = row => ["prepared", "coverage_blocked", "analysis_started"].includes(row.status);
const isActive = (job) => !!job?.live && ACTIVE.includes(job.status);
const validId = (id) => typeof id === "string" && /^[a-f0-9]{32}$/.test(id);
const knownState = (status) => Object.hasOwn(STATES, status);

function validItems(items) {
    return Array.isArray(items) && items.length <= 100 && items.every((row) => row && typeof row.id === "string"
        && typeof row.sourceName === "string" && typeof row.runId === "string" && knownState(row.status)
        && typeof row.verifiedThisInvocation === "boolean");
}

function checkedJob(job, project, id, batch) {
    if (job?.schemaVersion !== "media-preparation-job-v1" || job.project !== project || !validId(job.jobId)
        || (id && job.jobId !== id) || (batch && job.batchId !== batch) || !knownState(job.status) || typeof job.live !== "boolean"
        || typeof job.cancellationRequested !== "boolean" || (job.batchId !== null && !validId(job.batchId))
        || (job.progress !== null && (job.progress?.batchId !== job.batchId || !validItems(job.progress.items)))) {
        throw new Error("准备任务的项目、批次或进度无法核对。");
    }
    return job;
}

function checkedCatalog(catalog, project, offset) {
    if (catalog?.schemaVersion !== "media-preparation-catalog-v1" || catalog.project !== project || catalog.limit !== PAGE_SIZE
        || catalog.offset !== offset || !Number.isSafeInteger(catalog.total) || catalog.total < 0 || !Array.isArray(catalog.batches)
        || catalog.batches.length > PAGE_SIZE || catalog.batches.some((row) => !validId(row?.batchId) || typeof row.readable !== "boolean"
            || (row.readable && (!knownState(row.status) || !validItems(row.items))))) {
        throw new Error("保存的批次清单无法核对。");
    }
    if (catalog.activeJob) checkedJob(catalog.activeJob, project);
    return catalog;
}

function usePreparation(project) {
    const scope = useMemo(() => ({project}), [project]);
    const slot = useRef({});
    const writing = useRef(false);
    const visibilityRevision = useRef(0);
    const [state, setState] = useState({});
    const current = state.scope === scope ? state : {};
    const noteVisibility = (item, removed) => {
        visibilityRevision.current++;
        setState(previous => {
            if (previous.scope !== scope || !previous.catalog) return previous;
            const others = (previous.catalog.removedImports || []).filter(entry =>
                entry.runId !== item.runId || entry.batchId !== item.batchId);
            return {...previous, catalog: {...previous.catalog, removedImports: removed ? [...others, item] : others}};
        });
    };
    const update = (values) => setState((previous) => ({...(previous.scope === scope ? previous : {}), ...values, scope}));
    const stop = () => { slot.current.controller?.abort(); clearTimeout(slot.current.timer); };
    const begin = () => {
        stop();
        const controller = new AbortController();
        slot.current = {controller};
        return controller.signal;
    };
    const watch = (job, signal, offset) => {
        if (!isActive(job)) return;
        slot.current.timer = setTimeout(async () => {
            try {
                const next = checkedJob(await client.preparationJob(project, job.jobId, signal), project, job.jobId, job.batchId);
                if (signal.aborted) return;
                if (isActive(next)) { update({job: next}); watch(next, signal, offset); }
                else void read(offset, next);
            } catch (error) {
                if (!signal.aborted) void read(offset, null, {jobId: job.jobId, message: error.message});
            }
        }, 750);
    };
    const read = async (offset = 0, keep = null, failed = null) => {
        const signal = begin();
        const revision = visibilityRevision.current;
        update({checking: true, error: "", catalog: null, job: keep});
        try {
            const catalog = checkedCatalog(await client.preparationBatches(project, PAGE_SIZE, offset, signal), project, offset);
            if (signal.aborted) return;
            if (revision !== visibilityRevision.current) return void read(offset, keep, failed);
            const job = catalog.activeJob || keep;
            const paused = isActive(job) && failed?.jobId === job.jobId;
            update({checking: false, catalog, job, error: paused ? `暂时无法读取实时进度。${failed.message} 请点击“重新读取批次”。` : ""});
            if (!paused) watch(job, signal, offset);
        } catch (error) {
            if (!signal.aborted) update({checking: false, error: `${error.message} 请重新读取批次。`});
        }
    };
    const write = async (send, expectedId, expectedBatch) => {
        if (writing.current || !current.catalog) return;
        writing.current = true;
        const signal = begin();
        const offset = current.catalog.offset;
        update({writing: true, error: ""});
        try {
            const job = checkedJob(await send(signal), project, expectedId, expectedBatch);
            if (signal.aborted) return;
            if (isActive(job)) { update({job}); watch(job, signal, offset); }
            else void read(offset, job);
            return true;
        } catch (error) {
            if (!signal.aborted) update({catalog: null, job: null, error: `${error.message} 请先重新读取批次，确认任务状态。`});
        } finally {
            writing.current = false;
            // A terminal job may have started a fresh catalog read already.
            update({writing: false});
        }
    };
    useLayoutEffect(() => {
        if (project) slot.current.timer = setTimeout(() => void read(), 250);
        return stop;
    }, [scope]);
    return {...current, read, write, noteVisibility};
}

function ImportActions({batchId, row, removed, onChange, busy}) {
    const [confirm, setConfirm] = useState(false);
    if (!onChange) return removed && html`<p class="hint">请打开原项目，在${removed === "source" ? "素材箱" : "导入记录"}中恢复。</p>`;
    if (removed === "source") return html`<p class="hint">该来源已移除，请到素材箱恢复。</p>`;
    const change = () => {
        setConfirm(false);
        onChange({batchId, runId: row.runId, sourceName: row.sourceName}, !removed);
    };
    if (removed) return html`<button class="btn ghost" type="button" disabled=${busy}
        data-import-action="restore" onClick=${change}>恢复到项目</button>`;
    if (!confirm) return html`<button class="btn ghost" type="button" disabled=${busy}
        data-import-action="remove" onClick=${() => setConfirm(true)}>从项目移除…</button>`;
    return html`<p class="hint">仅移除本次导入的「${row.sourceName}」。原片和同源已有版本不受影响，本地准备不会中断。可在导入记录中恢复。</p>
        <div class="actions-row">
            <button class="btn" type="button" disabled=${busy} data-import-action="confirm" onClick=${change}>确认移除</button>
            <button class="btn ghost" type="button" disabled=${busy} data-import-action="cancel" onClick=${() => setConfirm(false)}>取消</button>
        </div>`;
}

function ProgressRows({project, batchId, items, saved = false, onPreview, disabled, imports}) {
    return html`<ul class="preparation-rows">${items.map((row) => {
        const removed = imports.removal(batchId, row);
        return html`<li key=${row.runId} data-run=${row.runId} data-preparation-state=${row.status} data-import-removed=${removed || null}>
        <strong>${row.sourceName}</strong>
        <p class="hint">${removed ? "已从项目移除" : row.result?.runStatus==="completed" ? "已分析，可以直接剪" : row.status === "prepared" ? "已添加，可预览" : STATES[row.status]}
            ${removed && !saved && ["pending", "running"].includes(row.status) && " · 仍在本机准备队列中"}
            ${!removed && Number.isSafeInteger(row.result?.imageCount) ? html`<span> · ${row.result.imageCount} 张画面 · ${row.result.audioAvailable ? "已保存音轨" : "没有音轨"}</span>` : null}
        </p>
        ${row.message && row.result?.runStatus!=="completed" ? html`<p class="hint">${row.message}</p>` : null}
        ${!saved && !row.verifiedThisInvocation && !["pending", "running"].includes(row.status) ? html`<span class="hint"> · 本次尚未重新核对</span>` : null}
        <div class="actions-row">${!removed && canPreview(row) && onPreview && html`<button class="btn ghost" type="button" disabled=${disabled}
            onClick=${() => onPreview(row.runId)}>预览原片</button>`}
        ${batchId && html`<${ImportActions} batchId=${batchId} row=${row} removed=${removed} onChange=${imports.change} busy=${imports.busy} />`}
        </div>
        ${!removed && saved && row.status === "prepared" && row.result?.coverageFits === true && row.result.nextCommand
            ? html`<${AnalysisHandoff} key=${JSON.stringify([project, row.runId, row.sourceSha256, row.sourceName, row.result])} project=${project} row=${row} onDone=${onPreview} />` : null}
    </li>`;
    })}</ul>`;
}

function PreparationHistory({catalog, job, disabled, onResume, onPreview, read, imports}) {
    if (!catalog) return null;
    const {batches, total, offset} = catalog;
    return html`<section aria-label="以前导入的素材">
        <h3>以前导入的素材</h3>
        <p class="hint">${total ? "可打开已添加的视频，或继续未完成的导入。" : "这个项目还没有导入记录。"}</p>
        ${batches.map((batch) => html`<details class="group" key=${batch.batchId} data-batch=${batch.batchId} open=${batches.length === 1 && !job}>
            <summary>${batch.readable ? `${batch.items[0]?.sourceName || "视频"}${batch.items.length > 1 ? ` 等 ${batch.items.length} 个视频` : ""} · ${STATES[batch.status]}` : "这次导入无法读取"}</summary>
            ${batch.readable ? html`
                <${ProgressRows} project=${catalog.project} batchId=${batch.batchId} imports=${imports} items=${batch.items} saved=${true} disabled=${disabled} onPreview=${onPreview} />
                ${batch.items.some(row => !imports.removal(batch.batchId, row) && !canPreview(row)) && html`
                    <button class="btn ghost" type="button" disabled=${disabled} onClick=${() => onResume(batch.batchId)}>继续导入</button>`}`
                : html`<p class="hint">${batch.message || "批次资料无法核对。"}</p>`}
        </details>`)}
        ${total > PAGE_SIZE ? html`<div class="actions-row">
            <button class="btn ghost" type="button" disabled=${disabled || offset === 0} onClick=${() => read(offset - PAGE_SIZE)}>上一页</button>
            <button class="btn ghost" type="button" disabled=${disabled || offset + PAGE_SIZE >= total} onClick=${() => read(offset + PAGE_SIZE)}>下一页</button>
        </div>` : null}
    </section>`;
}


export function ProjectDialog({title, onClose, closeDisabled, children}) {
    const dialog = useRef(null);
    useEffect(() => { dialog.current?.showModal(); }, []);
    return html`<dialog class="project-dialog" ref=${dialog} aria-label=${title}
        onCancel=${(event) => { event.preventDefault(); if (!closeDisabled) onClose(); }}>
        <header class="entitlement-head"><h2>${title}</h2><span class="spacer"></span>
            <button class="btn ghost" type="button" disabled=${closeDisabled} onClick=${onClose}>关闭</button>
        </header>
        ${children}
    </dialog>`;
}

function keepSearchInPicker(event) {
    if (event.key === "Enter" && !event.isComposing) event.preventDefault();
}

export function SelectedAnalysis({project, run, onClose, onDone, costs}) {
    const row = {runId: run.id, analysisModel:run.analysisModel, sourceSha256: run.sourceSha256, sourceName: run.sourceName, sourceClock: run.sourceClock};
    return html`<${ProjectDialog} title="分析素材" onClose=${onClose}>
        <p>${run.sourceName}</p>
        <${AnalysisHandoff} key=${run.id} project=${project} row=${row} onDone=${onDone} direct=${true} costs=${costs} />
    <//>`;
}

function ProjectLocations({start = "artifacts", selectFolder, openProject, onHistory, busy}) {
    const [folder, setFolder] = useState(start);
    const [listing, setListing] = useState(null);
    const [error, setError] = useState("");
    const [retry, setRetry] = useState(0);
    const [filter, setFilter] = useState("");
    const [search,setSearch]=useState(""), [sort,setSort]=useState("latest"), [kind,setKind]=useState("all");
    const navigate = (path) => { setFilter(""); setSearch(""); setFolder(path); };
    const matches = item=>item.name.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase());
    const compare = (a,b) => {
        const name=a.name.localeCompare(b.name,"zh-CN",{numeric:true});
        if (sort==="name" || sort==="reverse") return sort==="name" ? name : -name;
        if (!a.createdAt || !b.createdAt) return Number(!!b.createdAt)-Number(!!a.createdAt) || name;
        return (Date.parse(b.createdAt)-Date.parse(a.createdAt))*(sort==="latest"?1:-1) || name;
    };
    const current = listing?.folder === folder ? listing : null;
    useEffect(() => {
        const controller = new AbortController();
        setError(""); setListing(null);
        client.projectLocations(folder, controller.signal).then((data) => {
            if (!controller.signal.aborted) setListing(data);
        }).catch((e) => { if (!controller.signal.aborted) setError(e.message); });
        return () => controller.abort();
    }, [folder, retry]);
    const folders = current?.folders.filter(({name}) => name.toLowerCase().includes(filter.trim().toLowerCase())) || [];
    const projects=kind==="unfinished"?[]:(current?.projects||[]).filter(matches).sort(compare);
    const histories=kind==="ready"?[]:(current?.histories||[]).filter(matches).sort(compare);
    const folderList = current?.folders.length ? html`
        ${current.folders.length > 12 && html`<label class="form-row">查找文件夹<input class="input" type="search"
            value=${filter} onKeyDown=${keepSearchInPicker} onInput=${e => setFilter(e.currentTarget.value)} /></label>`}
        ${folders.length ? html`<ul class="project-list" aria-label="子目录">
            ${folders.map(({path, name}) => html`<li key=${path}>
                <button class="project-choice" type="button" disabled=${busy} onClick=${() => navigate(path)}>
                    <strong>${name}</strong><span>浏览文件夹</span>
                </button>
            </li>`)}
        </ul>` : html`<p class="hint">没有匹配的文件夹。</p>`}
    ` : null;
    return html`<section class="project-locations" aria-label="项目目录">
        <div class="actions-row">
            ${folder !== "artifacts" && html`<button class="btn ghost" type="button"
                onClick=${() => navigate(folder.slice(0, folder.lastIndexOf("/")))}>上一级</button>`}
            <span class="project-path">${folder}</span>
            ${selectFolder && html`<button class="btn ghost" type="button" disabled=${busy || !current}
                onClick=${() => selectFolder(current.folder)}>使用这个目录</button>`}
        </div>
        ${error ? html`<p role="alert">${error} <button class="btn ghost" type="button" onClick=${() => setRetry(retry + 1)}>重试</button></p>`
            : !current ? html`<p role="status">正在读取目录…</p>`
            : html`
                ${openProject && html`<div class="actions-row">
                  <label class="form-row">项目名称<input class="input" type="search" placeholder="搜索当前目录" value=${search}
                      onKeyDown=${keepSearchInPicker} onInput=${e=>setSearch(e.currentTarget.value)} /></label>
                  <label class="form-row">排序<select class="select" value=${sort} onChange=${e=>setSort(e.target.value)}>
                    <option value="latest">创建时间从新到旧</option><option value="oldest">创建时间从旧到新</option>
                    <option value="name">名称升序</option><option value="reverse">名称降序</option>
                  </select></label>
                  <label class="form-row">筛选<select class="select" value=${kind} onChange=${e=>setKind(e.target.value)}>
                    <option value="all">全部</option><option value="ready">可打开</option><option value="unfinished">导入未完成</option>
                  </select></label>
                </div>${!projects.length && !histories.length && (search||kind!=="all") && html`<p role="status">没有符合条件的项目。</p>`}`}
                ${openProject && projects.length > 0 && html`<ul class="project-list" aria-label="可打开的项目">
                    ${projects.map(({path, name, createdAt}) => html`<li key=${path}>
                        <button class="project-choice" type="button" disabled=${busy} onClick=${() => openProject(path)}>
                            <strong>${name}</strong><span>${path}</span>
                            ${createdAt && html`<time dateTime=${createdAt}>创建于 ${new Date(createdAt).toLocaleString("zh-CN", {hour12:false})}</time>`}
                        </button>
                        <button class="btn ghost" type="button" disabled=${busy} aria-label=${`查看 ${name} 的导入记录`}
                            onClick=${() => onHistory(path)}>导入记录</button>
                    </li>`)}
                </ul>`}
                ${openProject && histories.length > 0 && html`<ul class="project-list" aria-label="未完成的导入">
                    ${histories.map(({path, name}) => html`<li key=${path}>
                        <button class="project-choice" type="button" disabled=${busy} onClick=${() => onHistory(path)}>
                            <strong>${name}</strong><span>${path} · 导入记录</span>
                        </button>
                    </li>`)}
                </ul>`}
                ${openProject && (search.trim() || kind!=="all") ? null : openProject && (current.projects.length || current.histories?.length) && folderList
                    ? html`<section aria-label="浏览其他目录"><h3>浏览其他目录</h3>${folderList}</section>`
                    : folderList || html`<p class="hint">${openProject && !(current.projects.length || current.histories?.length)
                        ? "这里没有已保存的项目。" : "没有子目录。"}</p>`}            `}
    </section>`;
}

export function OpenStudioProject({onClose, onOpenProject, onHistory}) {
    const opening = useRef(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");
    useEffect(() => () => opening.current?.abort(), []);
    const open = async (path) => {
        if (opening.current) return;
        const controller = new AbortController();
        opening.current = controller;
        setBusy(true); setError("");
        try { if (await onOpenProject(path, "edit", controller.signal)) onClose(); }
        catch (e) { if (!controller.signal.aborted) setError(`打开项目失败。${e.message}`); }
        finally { opening.current = null; if (!controller.signal.aborted) setBusy(false); }
    };
    return html`<${ProjectDialog} title="打开已有项目" onClose=${onClose}>
        <p>点击项目名称进入剪辑。项目下方显示保存位置和本机创建时间。</p>
        ${busy && html`<p role="status">正在打开项目…</p>`}
        ${error && html`<p role="alert">${error}</p>`}
        <${ProjectLocations} openProject=${open} onHistory=${onHistory} busy=${busy} />
    <//>`;
}

export function NewStudioProject({onClose, onOpenProject}) {
    const [name, setName] = useState("");
    const [folder, setFolder] = useState("artifacts");
    const [showFolders, setShowFolders] = useState(false);
    const [busy, setBusy] = useState(false);
    const [saved, setSaved] = useState("");
    const [error, setError] = useState("");
    const cleanName = name.trim();
    const validName = !!cleanName && !/[\/:*?"<>|]/u.test(cleanName) && !cleanName.endsWith(".");
    const target = validName ? `${folder}/${cleanName}` : "";
    const submit = async (event) => {
        event.preventDefault();
        if (!target || busy) return;
        setBusy(true); setError("");
        try {
            const project = saved || (await client.createStudioProject(target)).project;
            if (project !== target) throw new Error("创建结果与选定目录不一致。");
            setSaved(project);
            if (await onOpenProject(project, "edit")) onClose();
        } catch (e) { setError(e.message); }
        finally { setBusy(false); }
    };
    return html`<${ProjectDialog} title="新建剪辑项目" onClose=${onClose} closeDisabled=${busy}>
        <form class="project-form" onSubmit=${submit}>
            <label class="form-row">项目名称<input class="input" autofocus maxLength="80" value=${name} disabled=${busy || !!saved}
                placeholder="例如：蓝色星原玩法展示" onInput=${e => { setName(e.currentTarget.value); setError(""); }} /></label>
            <div class="project-destination">
                <span class="project-path">保存到 ${target || folder}</span>
                <button class="btn ghost" type="button" disabled=${busy || !!saved} aria-expanded=${showFolders}
                    onClick=${() => setShowFolders(!showFolders)}>${showFolders ? "收起目录" : "更改工作目录"}</button>
            </div>
            ${showFolders && html`<${ProjectLocations} start=${folder} busy=${busy || !!saved}
                selectFolder=${path => { setFolder(path); setShowFolders(false); setError(""); }} />`}
            ${name && !validName && html`<p class="hint">请输入一个有效的目录名称。</p>`}
            ${saved && !busy && html`<p role="status">项目已创建。</p>`}
            ${error && html`<p role="alert">${error}</p>`}
            <div class="actions-row"><button class="btn" type="submit" disabled=${!target || busy}>
                ${busy ? "正在打开…" : saved ? "打开项目" : "创建项目"}
            </button></div>
        </form>
    <//>`;
}

function VideoLocations({entries, toggle, disabled}) {
    const [folder, setFolder] = useState("");
    const [listing, setListing] = useState(null);
    const previous = useRef(null);
    const [error, setError] = useState("");
    const [filter, setFilter] = useState("");
    const [attempt, setAttempt] = useState(0);
    const navigate = path => { setFolder(path); setFilter(""); };
    useEffect(() => {
        const controller = new AbortController();
        const timeout = setTimeout(() => {
            controller.abort();
            setError("读取目录超时。可以换个位置或重试。");
        }, 10000);
        setListing(null); setError("");
        client.videoLocations(folder, controller.signal).then(data => {
            if (!controller.signal.aborted) { previous.current = data; setListing(data); }
        }).catch(e => {
            if (!controller.signal.aborted) setError(e.message);
        }).finally(() => clearTimeout(timeout));
        return () => { clearTimeout(timeout); controller.abort(); };
    }, [folder, attempt]);
    const matches = row => row.name.toLowerCase().includes(filter.trim().toLowerCase());
    const locations = (listing || previous.current)?.locations;
    return html`<section class="project-locations" aria-label="本机视频">
        <div class="actions-row">
            ${locations?.length > 0 && html`<label>位置 <select class="select" aria-label="位置"
                value=${locations.some(row => row.path === listing?.folder) ? listing.folder : ""}
                disabled=${disabled} title="切换磁盘或常用位置" onChange=${e => navigate(e.currentTarget.value)}>
                <option value="" hidden>当前目录</option>
                ${locations.map(({path, name}) => html`<option key=${path} value=${path}>${name}</option>`)}
            </select></label>`}
            ${listing?.parent && html`<button class="btn ghost" type="button" disabled=${disabled}
                onClick=${() => navigate(listing.parent)}>上一级</button>`}
            <span class="project-path">${listing?.folder || folder}</span>
        </div>
        ${error ? html`<div role="alert">${error}
            <button class="btn ghost" type="button" onClick=${() => setAttempt(attempt + 1)}>重试</button>
            ${previous.current && previous.current.folder !== folder && html`<button class="btn ghost" type="button" onClick=${() => navigate(previous.current.folder)}>返回上一位置</button>`}
            ${folder && html`<button class="btn ghost" type="button" onClick=${() => navigate("")}>回到默认位置</button>`}
        </div>` : !listing ? html`<p role="status">正在读取本机目录…</p>` : html`
            ${listing.folders.length + listing.videos.length > 12 && html`<label class="form-row">查找视频或文件夹
                <input class="input" type="search" value=${filter} onKeyDown=${keepSearchInPicker} onInput=${e => setFilter(e.currentTarget.value)} />
            </label>`}
            <ul class="project-list video-picker-list">
                ${listing.folders.filter(matches).map(({name, path}) => html`<li key=${path}>
                    <button class="project-choice" type="button" disabled=${disabled} onClick=${() => navigate(path)}>
                        <strong>${name}</strong><span>文件夹</span>
                    </button>
                </li>`)}
                ${listing.videos.filter(matches).map((video) => html`<li key=${video.path}>
                    <label class="check project-video-choice"><input type="checkbox" checked=${entries.some(row => row.path === video.path)}
                        disabled=${disabled} onChange=${() => toggle(video)} /><span>${video.name}</span></label>
                </li>`)}
            </ul>
            ${![...listing.folders, ...listing.videos].some(matches) && html`<p class="hint">这里没有匹配的视频或文件夹。</p>`}
        `}
    </section>`;
}

export function ImportRecordings({project: scope, history = false, onClose, onOpenProject, onProgress,
    hiddenImports, removedSources, onImportChange}) {
    const [entries, setEntries] = useState([]);
    const [chosenProfile, setChosenProfile] = useState(null);
    const [showVideos, setShowVideos] = useState(false);
    const picker = useRef(null);
    const [picking, setPicking] = useState(false);
    const [error, setError] = useState("");
    const [opening, setOpening] = useState(false);
    const {catalog, job, checking, writing, error: stateError, read, write, noteVisibility} = usePreparation(scope);
    const active = isActive(job);
    const [changing, setChanging] = useState(false);
    const busy = !!writing || opening || picking || changing;
    const locked = busy || active;
    const items = (catalog || hiddenImports) && job?.progress?.items || [];
    const registering = !job?.progress && Array.isArray(job?.registeringNames) ? job.registeringNames : [];
    const removal = (batchId, row) => {
        if ((catalog ? catalog.removedSources : removedSources)?.includes(row.sourceSha256)) return "source";
        return (catalog ? catalog.removedImports : hiddenImports)?.some(item => item.batchId === batchId
            && item.runId === row.runId) ? "import" : null;
    };
    const change = async (item, removed) => {
        if (busy) return;
        setChanging(true); setError("");
        try { await onImportChange(item, removed); noteVisibility(item, removed); }
        catch (e) { setError(e.message); }
        finally { setChanging(false); }
    };
    const imports = {removal, busy, change: onImportChange && change};
    const visible = items.filter(row => !removal(job.batchId, row));
    const hasPrepared = rows => rows.some(canPreview);
    const ready = hasPrepared(visible) || history && catalog?.batches.some(batch => batch.readable
        && hasPrepared(batch.items.filter(row => !removal(batch.batchId, row))));
    const profiles = catalog?.analysisProfiles ?? [];
    const profile = chosenProfile ?? profiles[0]?.id;
    const profileAvailable = profiles.some(option => option.id === profile);
    const canSubmit = !locked && profileAvailable && entries.length > 0;
    const failed = job?.batchId && !active && visible.some(row => !canPreview(row));

    useEffect(() => () => picker.current?.abort(), []);
    useEffect(() => { if (job) onProgress?.(job); }, [job]);
    const chooseVideos = async () => {
        if (picker.current || locked) return;
        const controller = new AbortController();
        picker.current = controller;
        setPicking(true);
        setError("");
        try {
            const {videos} = await client.api("/api/studio/native-videos", {}, {body: {}, signal: controller.signal});
            if (controller.signal.aborted || !videos?.length) return;
            const combined = new Map([...entries, ...videos].map(video => [video.path.toLowerCase(), video]));
            if (combined.size > 100) setError("每次最多添加 100 段视频。请移除一些后再选。");
            else {
                setEntries([...combined.values()]);
                setShowVideos(false);
            }
        } catch (e) {
            if (!controller.signal.aborted) setError(e.message);
        } finally {
            picker.current = null;
            if (!controller.signal.aborted) setPicking(false);
        }
    };

    const submit = (resume = null) => {
        if (resume ? locked || !catalog : !canSubmit) return;
        setError("");
        const base = {project: scope, timeoutSeconds: 3600};
        const body = resume ? {...base, resume}
            : {...base, paths: entries.map(row => row.path), profile, maxCostCny: "5"};
        void write(signal => client.prepareMedia(body, signal), null, resume).then(accepted => {
            if (accepted && !resume) { setEntries([]); setShowVideos(false); }
        });
    };
    const toggle = (video) => {
        setError("");
        if (entries.some(row => row.path === video.path)) {
            setEntries(entries.filter(row => row.path !== video.path));
        } else if (entries.length < 100) {
            setEntries([...entries, video]);
        } else setError("每次最多添加 100 段视频。");
    };
    const open = async (runId = null) => {
        setOpening(true); setError("");
        try { if (await onOpenProject(scope, "assets", undefined, runId)) onClose(); }
        catch (e) { setError(`打开素材页失败。${e.message}`); }
        finally { setOpening(false); }
    };
    return html`<${ProjectDialog} title=${history ? "导入记录" : "添加素材"} onClose=${onClose} closeDisabled=${busy}>
        <p class="project-path">${scope}</p>
        <p class="hint">先选视频，再点「添加到此项目」。本机会查找已有的分析结果，不上传画面。</p>
        <form class="project-form" onSubmit=${(event) => { event.preventDefault(); submit(); }}>
            ${!history && html`<div class="actions-row">
                <button class="btn" type="button" disabled=${locked} onClick=${chooseVideos}
                    title="使用 Windows 文件窗口查看缩略图、预览和多选">选择视频…</button>
                <button class="btn ghost" type="button" disabled=${locked} aria-expanded=${showVideos}
                    onClick=${() => setShowVideos(!showVideos)}>${showVideos ? "收起目录" : "用工作台浏览目录"}</button>
            </div>
            <p class="hint">${picking ? "请到 Windows 文件窗口选片或取消。"
                : "Windows 文件窗口支持缩略图和预览窗格（Alt+P）。按 Ctrl 可多选。"}</p>`}
            ${showVideos && html`<${VideoLocations} entries=${entries} toggle=${toggle} disabled=${locked} />`}
            ${entries.length > 0 && html`<p role="status">已选 ${entries.length} 段视频</p>
                <ul class="project-videos" aria-label="已选视频">
                    ${entries.map(video => html`<li key=${video.path} title=${video.path}>${video.name}
                        <button class="btn ghost" type="button" disabled=${locked} aria-label=${`移除 ${video.name}`}
                            onClick=${() => toggle(video)}>移除</button>
                    </li>`)}
                </ul>`}
            ${showVideos && html`<p class="hint">勾选要添加的视频，可以跨文件夹多选。</p>`}
            ${!history && entries.length > 0 && catalog && html`
                <label class="form-row">画面解析模型
                    <select class="select" value=${profileAvailable ? profile : ""} disabled=${locked || !profiles.length}
                        onChange=${e => setChosenProfile(e.currentTarget.value)}>
                        ${!profileAvailable && html`<option value="" disabled>请选择模型</option>`}
                        ${profiles.map(({id, providerLabel, model}) => html`<option key=${id} value=${id}>${providerLabel} · ${model}</option>`)}
                    </select>
                </label>
                <p class="hint">添加后还可以在「分析素材」或「批量分析」里换模型。确认费用后才会发图。</p>
                ${!profileAvailable && html`<p role="alert">${profiles.length
                    ? "之前选择的模型不再可用，请重新选择。"
                    : "未读到画面解析模型，请更新并重启工作台。"}</p>`}
            `}
            ${active && html`<p class="hint">关闭窗口后继续添加。点「导入记录」查看进度。</p>`}
            ${!history && ready && !active && html`<p class="next-step" role="status">${visible.every(r=>r.result?.runStatus==="completed") ?
                "画面已分析。点「打开素材页」，再点「去剪辑」。" :
                "点「打开素材页」。只需分析还没处理的录像，也可以直接手动选段。"}</p>`}
            <div class="actions-row">
                ${!history && entries.length > 0 && html`<button class="btn" type="submit" disabled=${!canSubmit}>添加到此项目</button>`}
                ${active && html`<button class="btn ghost" type="button" disabled=${writing || job.cancellationRequested || !catalog}
                    onClick=${() => void write(signal => client.cancelPreparation(scope, job.jobId, signal), job.jobId, job.batchId)}>停止本地准备</button>`}
                ${ready && html`<button class="btn" type="button" disabled=${busy} onClick=${() => void open()}>打开素材页</button>`}
                ${!history && failed && html`<button class="btn ghost" type="button" disabled=${locked || checking || !catalog}
                    onClick=${() => submit(job.batchId)}>重试未完成录像</button>`}
            </div>
        </form>
        ${(writing || job || (checking && scope)) && html`<p role="status">${writing ? "正在提交…" : checking ? "正在读取导入记录…" : STATES[job.status]}
            ${visible.length ? ` · 可预览 ${visible.filter(canPreview).length}/${visible.length} 段` : ""}
            ${items.length > visible.length && ` · 已移除 ${items.length - visible.length} 段`}</p>`}
        ${error || stateError || job?.error?.message ? html`<p role="alert">${error || stateError || job.error.message}</p>` : null}
        ${stateError && html`<button class="btn ghost" type="button" disabled=${checking || writing}
            onClick=${() => void read(catalog?.offset || 0)}>重新读取</button>`}
        ${registering.length > 0 && html`<ul class="preparation-rows" aria-label="正在登记的录像">
            ${registering.map(name => html`<li><strong>${name}</strong> · ${active ? "正在登记" : "登记未完成"}</li>`)}
        </ul>`}
        ${items.length ? html`<${ProgressRows} project=${scope} batchId=${job.batchId} imports=${imports} items=${items} disabled=${busy} onPreview=${open} />` : null}
        ${history && html`<${PreparationHistory} catalog=${catalog} job=${job} imports=${imports}
            disabled=${locked || checking} onResume=${submit} onPreview=${open} read=${read} />`}
    <//>`;
}
