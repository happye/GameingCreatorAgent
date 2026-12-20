// Local game knowledge shared by Assets and the sound inspector.
import {h} from "../vendor/preact.module.js";
import {useEffect, useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api, copyText} from "./api.js";

const html = htm.bind(h);
const SOURCE_KINDS = [
    {value: "official", label: "官方说明"},
    {value: "wiki", label: "Wiki/攻略站"},
    {value: "user", label: "用户资料"},
];
const SOURCE_LABEL = Object.fromEntries(SOURCE_KINDS.map((row) => [row.value, row.label]));
const LIMITS = {game: 100, title: 100, text: 20000, sourceLabel: 200};
const FILE_MAX = 10 * 1024 * 1024;
const FILE_EXT = new Set(["txt", "md", "html", "htm", "png", "jpg", "jpeg", "bmp", "pdf"]);
const codepoints = (value) => [...String(value ?? "")].length;
const preview = (value, n = 300) => {
    const chars = [...String(value ?? "")];
    return chars.length <= n ? chars.join("") : chars.slice(0, n).join("") + "…";
};
const sourceLine = (entry) => {
    const kind = SOURCE_LABEL[entry?.source?.kind] || entry?.source?.kind || "";
    const label = entry?.source?.label || "";
    return entry?.citation || `（来源：${kind}·${label}）`;
};
const toBase64 = async (file) => {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = "";
    for (let i = 0; i < bytes.length; i += 32768) binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
    return btoa(binary);
};

function httpsUrl(value) {
    if (typeof value !== "string" || !value.trim()) return null;
    try {
        const url = new URL(value);
        return url.protocol === "https:" && !url.username && !url.password ? url.href : null;
    } catch { return null; }
}

function useKnowledgeWeb(project, game) {
    const [url, setUrl] = useState("");
    const [result, setResult] = useState(null);
    const [text, setText] = useState("");
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");
    const pending = useRef(null);
    const scope = JSON.stringify([project, game]);
    const latest = useRef(scope);
    latest.current = scope;
    const reset = (nextUrl = "") => {
        pending.current?.abort(); pending.current = null;
        setUrl(nextUrl); setResult(null); setText(""); setBusy(false); setError("");
    };
    useLayoutEffect(() => {
        reset();
        return () => { pending.current?.abort(); pending.current = null; };
    }, [scope]);
    const read = async () => {
        if (pending.current || latest.current !== scope) return;
        const target = url.trim();
        reset(url);
        if (!game || codepoints(game) > LIMITS.game) { setError("请先填写有效游戏名。"); return; }
        if (!httpsUrl(target)) { setError("请填写公开 HTTPS 网页 URL。"); return; }
        const controller = new AbortController();
        pending.current = controller; setBusy(true);
        const current = () => pending.current === controller && !controller.signal.aborted && latest.current === scope;
        try {
            const data = await api("/api/knowledge-web-preview", {}, {signal: controller.signal, body: {game, url: target}});
            if (!current()) return;
            setResult({scope, data}); setText(data.text);
        } catch (reason) {
            if (current()) setError(reason.message);
        } finally {
            if (current()) { pending.current = null; setBusy(false); }
        }
    };
    return {url, preview: result?.scope === scope ? result.data : null, text, busy, error, reset, read, setText};
}

function WebSourceDetails({source, link = false}) {
    const href = httpsUrl(source?.url);
    if (!href) return null;
    return html`<div class="field" style=${{overflowWrap: "anywhere"}}>
        <div class="k">网页来源</div>
        <div class="v">${link ? html`<a href=${href} target="_blank" rel="noopener noreferrer">${source.url}</a>` : source.url}</div>
        ${source.retrievedAt && html`<p class="hint">读取时间 ${source.retrievedAt}</p>`}
    </div>`;
}

// Only read the version cited by the work. A later revision never replaces it.
export function CitationCheck({entryId, excerpt}) {
    if (!entryId || !excerpt) return html`<p class="hint">缺少资料编号或摘录，无法核对原文。</p>`;
    return html`<${CitationLookup} key=${JSON.stringify([entryId, excerpt])} entryId=${entryId} excerpt=${excerpt} />`;
}

function CitationLookup({entryId, excerpt}) {
    const [state, setState] = useState(null);
    const pending = useRef(null);
    useEffect(() => () => pending.current?.abort(), []);
    const check = async () => {
        if (pending.current) return;
        const controller = new AbortController();
        pending.current = controller;
        setState({busy: true});
        try {
            const value = await api("/api/knowledge", {citation: entryId}, {signal: controller.signal});
            if (controller.signal.aborted) return;
            if (value.entry?.entryId !== entryId) {
                setState({note: "本机未找到引用版本。已保留稿中摘录，请核对原始来源。"});
            } else {
                setState({...value, offset: value.entry.text.indexOf(excerpt)});
            }
        } catch (error) {
            if (!controller.signal.aborted) setState({note: "核对失败，请重试。" + error.message});
        } finally {
            pending.current = null;
        }
    };
    const {entry, newer, offset, busy, note, ambiguous, incomplete} = state || {};
    const style = {whiteSpace: "pre-wrap", overflowWrap: "anywhere"};
    return html`<div class="citation-check" style=${{overflowWrap: "anywhere"}}>
        <button type="button" class="btn ghost" disabled=${!!busy} onClick=${check}>${busy ? "正在核对…" : state ? "重新核对原文" : "核对原文"}</button>
        ${note && html`<p role="status">${note}</p>`}
        ${entry && html`<div>
            <p role="status">${offset < 0 ? "未在引用版本找到相同摘录，请人工核对。" : "摘录与引用版本逐字一致，含义和真实性仍需核对。"}
            ${ambiguous ? "版本关系异常，无法判断后续修订。" : newer ? "已有后续修订，原稿未改动。" : incomplete ? "" : "本机未查到后续修订。"}
            ${incomplete && "部分资料超出检索范围或无法读取，修订记录可能不完整。"}
            ${newer && offset >= 0 && (newer.text.includes(excerpt) ? "修订版仍含这段原文，请核对上下文。" : "修订版不再包含这段原文，请重新核对稿件。")}</p>
            <details><summary>引用时的全文 · ${entry.title}</summary>
                <p class="hint">${entry.game} · ${entry.createdAt} · ${sourceLine(entry)}</p>
                <${WebSourceDetails} source=${entry.web} link=${true} />
                <p style=${style}>${offset < 0 ? entry.text : html`${entry.text.slice(0, offset)}<mark>${excerpt}</mark>${entry.text.slice(offset + excerpt.length)}`}</p>
            </details>
            ${newer && html`<details><summary>查看后续修订 · ${newer.title}</summary>
                <p class="hint">${newer.createdAt} · ${sourceLine(newer)}</p>
                <${WebSourceDetails} source=${newer.web} link=${true} />
                <p style=${style}>${newer.text}</p>
            </details>`}
        </div>`}
    </div>`;
}

function KnowledgeComparison({value, onOpen}) {
    const [showEqual, setShowEqual] = useState(false);
    const labels = {equal: "未变", removed: "删除", added: "新增"};
    return html`<section class="field" aria-label="知识版本差异" style=${{minWidth: 0, overflowWrap: "anywhere"}}>
        <div class="k">知识文本版本对比</div>
        <p class="hint">只对照已登记原文，不自动判断玩法变化；方向由你选择。</p>
        <div>${[["before", "旧版"], ["after", "新版"]].map(([key, label]) => html`<div style=${{marginBottom: "12px"}}>
            <strong>${label}：${value[key].title}</strong>
            <p class="hint">${value[key].citation}</p>
            <details><summary>条目 ID 与登记时间</summary>
                <code style=${{overflowWrap: "anywhere"}}>${value[key].entryId}</code>
                <p class="hint">${value[key].createdAt}</p>
            </details>
            <button type="button" class="btn ghost" onClick=${() => onOpen(value[key])}>查看${label}原文</button>
        </div>`)}</div>
        ${value.sameText && html`<p class="note">正文无差异；两侧出处和日期仍可分别核对。</p>`}
        <label class="check"><input type="checkbox" checked=${showEqual} onChange=${(e) => setShowEqual(e.currentTarget.checked)} />显示未变化行</label>
        <div style=${{maxHeight: "320px", overflow: "auto"}} aria-label="知识逐行差异">
            ${value.rows.map((row, index) => row.kind === "equal" && !showEqual ? null : html`<div key=${index} data-change=${row.kind}>
                <span class="hint" style=${{color: row.kind === "added" ? "#65d4a4" : row.kind === "removed" ? "#ef7b7b" : "inherit"}}>${labels[row.kind]}</span>
                <pre style=${{whiteSpace: "pre-wrap", overflowWrap: "anywhere", margin: "0 0 8px"}}>${row.text}</pre>
            </div>`)}
        </div>
    </section>`;
}

export function BriefKnowledge({game, query, active}) {
    const [state, setState] = useState({});
    const pending = useRef(null);
    useLayoutEffect(() => {
        setState({});
        return () => { pending.current?.abort(); pending.current = null; };
    }, [game, query, active]);
    const preview = async () => {
        if (pending.current || !game || !query) return;
        const controller = new AbortController();
        pending.current = controller;
        setState({busy: true});
        try {
            const data = await api("/api/knowledge", {game, planning: query}, {signal: controller.signal});
            if (pending.current !== controller) return;
            if (data.game !== game || data.query !== query || !Array.isArray(data.entries))
                throw Error("无法核对本次资料，请重试。");
            setState({entries: data.entries});
        } catch (error) {
            if (!controller.signal.aborted) setState({error: error.message});
        } finally { if (pending.current === controller) pending.current = null; }
    };
    if (!game) return null;
    return html`<details class="group brief-knowledge">
        <summary>检查策划可参考的游戏资料</summary>
        <p class="hint">在本机按游戏、必讲内容和创作目标查找最多三条当前版本。不会启动策划或发送资料。真实引用以采用方案中的原句和出处为准。</p>
        <p class="hint">${game} · ${query || "请先填写必讲内容或创作目标。"}</p>
        <button type="button" class="btn ghost" disabled=${!query || state.busy} onClick=${preview}>
            ${state.busy ? "正在查找…" : "查看匹配资料"}</button>
        ${state.error && html`<p role="alert">${state.error}</p>`}
        ${state.entries && html`<p role="status">${state.entries.length ? "可参考 " + state.entries.length + " 条" :
            "没有匹配资料。请核对游戏名，或在“必讲内容”填资料原文中的关键词。"}</p>`}
        ${state.entries?.map(entry => html`<details key=${entry.entryId} class="group" style=${{overflowWrap:"anywhere"}}>
            <summary>${entry.title}</summary>
            <p class="hint">${sourceLine(entry)} · ${entry.createdAt}</p>
            <p style=${{whiteSpace:"pre-wrap"}}>${entry.text}</p>
            <p class="hint">版本 ${entry.entryId}</p>
            <${CitationCheck} entryId=${entry.entryId} excerpt=${entry.text} />
        </details>`)}
    </details>`;
}

export function KnowledgePanel({project, game, standalone = false, onLibrary}) {
    const panelRoot = useRef(null);
    const [webResults,setWebResults]=useState(null);
    const [topic,setTopic]=useState("");
    const [notice,setNotice]=useState("");
    const [detailsOpen,setDetailsOpen]=useState(false);
    const [library, setLibrary] = useState("");
    const [draftGame, setDraftGame] = useState(game || "");
    const gameScope = standalone ? library : game;
    const gameName = String(gameScope || "").trim();
    const [query, setQuery] = useState("");
    const [entries, setEntries] = useState(null);
    const [searchNote, setSearchNote] = useState("");
    const [searching, setSearching] = useState(false);
    const [selected, setSelected] = useState(null);
    const [history, setHistory] = useState(null);
    const [historyNote, setHistoryNote] = useState("");
    const [historyBusy, setHistoryBusy] = useState(false);
    const [historyOwner, setHistoryOwner] = useState("");
    const [compareBefore, setCompareBefore] = useState(null);
    const [compareAfter, setCompareAfter] = useState(null);
    const [comparison, setComparison] = useState(null);
    const [comparing, setComparing] = useState(false);
    const [compareNote, setCompareNote] = useState("");
    const [mode, setMode] = useState("text"); // text | file | web
    const [title, setTitle] = useState("");
    const [text, setText] = useState("");
    const [sourceKind, setSourceKind] = useState("official");
    const [sourceLabel, setSourceLabel] = useState("");
    const [file, setFile] = useState(null);
    const [fileInputKey, setFileInputKey] = useState(0);
    const [replaces, setReplaces] = useState("");
    const [editingCurrent, setEditingCurrent] = useState(false);
    const [saving, setSaving] = useState(false);
    const [saveNote, setSaveNote] = useState("");
    const [formError, setFormError] = useState("");
    const [copyNote, setCopyNote] = useState("");
    // Directory import (existing POST /api/knowledge-import)
    const [importDir, setImportDir] = useState("");
    const [importKind, setImportKind] = useState("official");
    const [importLabel, setImportLabel] = useState("");
    const [includeMedia, setIncludeMedia] = useState(false);
    const [importing, setImporting] = useState(false);
    const [importNote, setImportNote] = useState("");
    const [importSummary, setImportSummary] = useState(null);
    const [importItems, setImportItems] = useState(null);
    const [importFilter, setImportFilter] = useState("all");
    const [importError, setImportError] = useState("");
    const searchEpoch = useRef(0);
    const saveEpoch = useRef(0);
    const historyEpoch = useRef(0);
    const importEpoch = useRef(0);
    const compareEpoch = useRef(0);
    const panelEpoch = useRef(0);
    const mounted = useRef(true);
    const fileInputRef = useRef(null);
    const excerptRef = useRef(null);
    const web = useKnowledgeWeb(project, gameName);
    const effectiveTitle = title.trim() || (mode === "web" ? web.preview?.title?.trim() || "" : "");

    useEffect(() => () => {
        mounted.current = false;
        panelEpoch.current += 1;
        searchEpoch.current += 1;
        saveEpoch.current += 1;
        historyEpoch.current += 1;
        importEpoch.current += 1;
    }, []);

    useLayoutEffect(() => {
        panelEpoch.current += 1;
        searchEpoch.current += 1;
        saveEpoch.current += 1;
        historyEpoch.current += 1;
        importEpoch.current += 1;
        setEntries(null);
        setSearchNote("");
        setSearching(false);
        setSelected(null);
        setHistory(null);
        setHistoryNote("");
        setHistoryBusy(false);
        setHistoryOwner("");
        compareEpoch.current += 1;
        setCompareBefore(null);
        setCompareAfter(null);
        setComparison(null);
        setComparing(false);
        setCompareNote("");
        setTitle("");
        setText("");
        setSourceLabel("");
        setImportDir("");
        setImportLabel("");
        setSaving(false);
        setMode("text");
        setFile(null);
        setFileInputKey((k) => k + 1);
        setReplaces("");
        setEditingCurrent(false);
        setSaveNote("");
        setFormError("");
        setCopyNote("");
        setQuery("");
        setImportNote("");
        setImportSummary(null);
        setImportItems(null);
        setImportError("");
        setImporting(false);
        setNotice(""); setWebResults(null); setTopic(""); setDetailsOpen(false);
    }, [project, gameName]);

    const invalidateSearch = () => {
        searchEpoch.current += 1;
        setSearching(false);
    };

    const invalidateHistory = () => {
        historyEpoch.current += 1;
        setHistoryBusy(false);
        setHistory(null);
        setHistoryNote("");
        setHistoryOwner("");
    };

    const openDetail = (entry) => {
        // R03: opening another full text must invalidate in-flight history.
        invalidateHistory();
        setSelected(entry);
        setCopyNote("");
    };

    const runSearch = async (rawQuery, detail = null) => {
        if (!gameName) {
            setSearchNote("请先在已加载方案中填写游戏名（当前方案无游戏名，无法查询）。");
            setEntries(null);
            return;
        }
        const q = String(rawQuery ?? query);
        const token = ++searchEpoch.current;
        const panel = panelEpoch.current;
        invalidateHistory();
        setSearching(true);
        setSearchNote("正在查找…");
        setEntries(null);
        setSelected(detail);
        try {
            const data = await api("/api/knowledge", {game: gameName, q});
            if (searchEpoch.current !== token || panelEpoch.current !== panel || !mounted.current) return;
            if (panelRoot.current?.closest("[hidden]")) return;
            const list = data.entries || [];
            setEntries(list);
            setSearchNote(list.length ? `找到 ${list.length} 条` : "没有匹配的知识条目");
        } catch (error) {
            if (searchEpoch.current !== token || panelEpoch.current !== panel || !mounted.current) return;
            setEntries(null);
            setSearchNote(`查找失败：${error.message}（查询仍为「${q}」，可再试）`);
        } finally {
            if (searchEpoch.current === token && panelEpoch.current === panel && mounted.current) setSearching(false);
        }
    };

    const onSearchSubmit = (event) => {
        event.preventDefault();
        if (searching) return;
        void runSearch(query);
    };

    const validateForm = () => {
        if (!gameName) return "请先在已加载方案中填写游戏名。";
        if (codepoints(gameName) > LIMITS.game) return `游戏名超过 ${LIMITS.game} 字。`;
        const t = effectiveTitle;
        if (!t) return "请填写标题。";
        if (codepoints(t) > LIMITS.title) return `标题超过 ${LIMITS.title} 字。`;
        if (!SOURCE_KINDS.some((row) => row.value === sourceKind)) return "来源类型无效。";
        if (mode !== "web") {
            const label = sourceLabel.trim();
            if (!label) return "请填写来源说明。";
            if (codepoints(label) > LIMITS.sourceLabel) return `来源说明超过 ${LIMITS.sourceLabel} 字。`;
        }
        if (mode === "file") {
            if (!file) return "请选择本地文件。";
            if (file.size <= 0) return "文件不能为空（0 字节）。";
            if (file.size > FILE_MAX) return "文件不能超过 10 MiB。";
            const ext = (file.name.split(".").pop() || "").toLowerCase();
            if (!FILE_EXT.has(ext)) return "仅支持 txt/md/html/htm/png/jpg/jpeg/bmp/pdf。";
        } else {
            const body = mode === "web" ? web.text : text;
            if (mode === "web" && !web.preview) return "请先读取公开网页。";
            if (!body.trim()) return "请填写正文。";
            if (codepoints(body) > LIMITS.text) return `正文超过 ${LIMITS.text} 字。`;
            if (mode === "web" && !web.preview.text.includes(body.trim())) return "请选择网页中的一段连续原文作为摘录。";
        }
        return "";
    };

    const clearNativeFile = () => {
        setFile(null);
        setFileInputKey((k) => k + 1);
        if (fileInputRef.current) fileInputRef.current.value = "";
    };

    const changeMode = (next) => {
        if (mode === "web" && web.busy) web.reset(web.url);
        setMode(next);
        setFormError("");
    };

    const manualExcerpt = () => {
        const href = httpsUrl(web.preview?.url || web.url);
        if (!href || web.busy || saving) return;
        if (!text && web.text) setText(web.text);
        if (!title && effectiveTitle) setTitle(effectiveTitle);
        const origin = new URL(href).origin;
        const label = `手动摘录 · ${origin}`;
        const keep = !!sourceLabel.trim() && sourceLabel !== label;
        if (!keep && codepoints(label) <= LIMITS.sourceLabel) setSourceLabel(label);
        changeMode("text");
        setSaveNote(keep
            ? "已保留原有正文与来源。请核对出处后保存，手动摘录未经网页核验。"
            : "请核对正文与来源，只保存有权使用的内容。自动填写仅限站点，手动摘录未经网页核验。");
        requestAnimationFrame(() => excerptRef.current?.focus());
    };

    const keepExcerpt = () => {
        const field = excerptRef.current;
        if (!field || field.selectionStart === field.selectionEnd) {
            setFormError("请先在正文中选中一段连续原文。");
            return;
        }
        web.setText(field.value.slice(field.selectionStart, field.selectionEnd));
        setFormError("");
    };

    useEffect(()=>{
        if (standalone && gameName) void runSearch("");
    },[project,gameName]);

    const collect = async (operation) => {
        if (saving || !gameName) return;
        const epoch=panelEpoch.current;
        setSaving(true); setNotice("正在读取资料…");
        try {
            const result=await operation();
            if (epoch!==panelEpoch.current) return;
            if (result.results) {
                setWebResults(result.results);
                setNotice(result.results.length?"点开看原文，合适就存进资料库。":"没找到相关条目。");
            } else {
                setNotice(result.message||"已保存「"+result.title+"」。");
                setQuery(""); await runSearch("");
            }
        } catch (error) {
            if (epoch===panelEpoch.current) setNotice(error.message);
        } finally {
            if (epoch===panelEpoch.current) setSaving(false);
        }
    };
    const importFiles = async files => {
        const messages=[];
        for (const file of files) {
            if (file.size>FILE_MAX) { messages.push(file.name+" 超过 10 MB"); continue; }
            try {
                const result=await api("/api/knowledge",{},{body:{game:gameName,documentImport:true,
                    fileName:file.name,dataBase64:await toBase64(file)}});
                messages.push(result.source+" · 新增 "+result.added+" 条"+(result.skipped?"，已有 "+result.skipped+" 条":""));
            } catch (error) { messages.push(file.name+" · "+error.message); }
        }
        return {message:messages.join("。")};
    };

    const save = async (event) => {
        event.preventDefault();
        if (saving) return;
        const err = validateForm();
        if (err) {
            setFormError(err);
            return;
        }
        setFormError("");
        const token = ++saveEpoch.current;
        const previousSearch = searchEpoch.current;
        const panel = panelEpoch.current;
        const gameAtStart = gameName;
        const keptFile = file;
        setSaving(true);
        setSaveNote("正在保存…");
        try {
            const body = {
                game: gameAtStart,
                title: effectiveTitle,
                sourceKind,
            };
            if (mode !== "web") body.sourceLabel = sourceLabel.trim();
            if (replaces) body.replaces = replaces;
            if (mode === "web") {
                body.text = web.text.trim();
                body.webPreviewId = web.preview.previewId;
            } else if (mode === "text") {
                body.text = text;
            } else {
                body.fileName = keptFile.name;
                body.dataBase64 = await toBase64(keptFile);
            }
            if (saveEpoch.current !== token || panelEpoch.current !== panel || !mounted.current) return;
            const saved = await api("/api/knowledge", {}, {body});
            if (saveEpoch.current !== token || panelEpoch.current !== panel || !mounted.current) return;
            if (gameName !== gameAtStart) {
                setSaveNote(`已保存到「${gameAtStart}」：${saved.title}（${saved.entryId}）。当前游戏已切换，未改动当前表单。`);
                return;
            }
            setSaveNote(`已保存「${saved.title}」（${saved.entryId}）`);
            setTitle("");
            setText("");
            setSourceLabel("");
            web.reset();
            // R02: clear file state and native input so the same file can be re-selected.
            clearNativeFile();
            setReplaces("");
            setEditingCurrent(false);
            if (!searching && previousSearch === searchEpoch.current) {
                setQuery(saved.title);
                void runSearch(saved.title, saved);
            }
        } catch (error) {
            if (saveEpoch.current !== token || panelEpoch.current !== panel || !mounted.current) return;
            // R05: keep form fields (including file selection) after real reject.
            setSaveNote(`保存失败：${error.message}`);
            if (mode === "file" && keptFile) setFile(keptFile);
        } finally {
            if (saveEpoch.current === token && panelEpoch.current === panel && mounted.current) setSaving(false);
        }
    };

    const loadHistory = async (entryId) => {
        const token = ++historyEpoch.current;
        const panel = panelEpoch.current;
        const owner = entryId;
        setHistoryBusy(true);
        setHistoryNote("正在读取历史…");
        setHistory(null);
        setHistoryOwner(owner);
        try {
            const data = await api("/api/knowledge", {entryId});
            if (historyEpoch.current !== token || panelEpoch.current !== panel || !mounted.current) return;
            // R03: only apply when this history still belongs to the requested entry.
            const rows = data.history || [];
            setHistory(rows);
            setHistoryNote(rows.length ? `共 ${rows.length} 个版本（首项为当前查询版本）` : "没有历史版本");
            // Do not overwrite a different full-text selection with late history.
            setSelected((prev) => {
                if (prev && prev.entryId !== owner && !rows.some((r) => r.entryId === prev.entryId)) {
                    return prev;
                }
                return rows[0] || prev;
            });
        } catch (error) {
            if (historyEpoch.current !== token || panelEpoch.current !== panel || !mounted.current) return;
            setHistory(null);
            setHistoryNote(`读取历史失败：${error.message}`);
        } finally {
            if (historyEpoch.current === token && panelEpoch.current === panel && mounted.current) setHistoryBusy(false);
        }
    };

    // R01: both edit entries + internal guard while saving.
    const beginEdit = (entry) => {
        if (saving) return;
        setEditingCurrent(true);
        setReplaces(entry.entryId);
        setDetailsOpen(true);
        setTitle(entry.title || "");
        setText(entry.text || "");
        setSourceKind(entry.source?.kind || "official");
        setSourceLabel(entry.source?.label || "");
        const originalUrl = httpsUrl(entry.web?.url);
        setMode(originalUrl ? "web" : "text");
        web.reset(originalUrl || "");
        clearNativeFile();
        setFormError("");
        setSaveNote(`正在修改「${entry.title}」，保存将生成新版本。`);
    };

    const cancelEdit = () => {
        if (saving) return;
        setEditingCurrent(false);
        setReplaces("");
        setTitle("");
        setText("");
        setSourceLabel("");
        web.reset();
        clearNativeFile();
        setFormError("");
        setSaveNote("");
    };

    const runImport = async (event) => {
        event.preventDefault();
        if (importing) return;
        if (!gameName) {
            setImportError("请先在已加载方案中填写游戏名。");
            return;
        }
        const directory = importDir.trim();
        if (!directory) {
            setImportError("请填写本机目录路径。");
            return;
        }
        if (!SOURCE_KINDS.some((row) => row.value === importKind)) {
            setImportError("来源类型无效。");
            return;
        }
        const label = importLabel.trim();
        if (!label) {
            setImportError("请填写来源说明。");
            return;
        }
        setImportError("");
        const token = ++importEpoch.current;
        const panel = panelEpoch.current;
        const gameAtStart = gameName;
        setImporting(true);
        setImportNote("本机导入中");
        try {
            const body = {
                game: gameAtStart,
                directory,
                sourceKind: importKind,
                sourceLabel: label,
                includeMedia: !!includeMedia,
            };
            const data = await api("/api/knowledge-import", {}, {body});
            if (importEpoch.current !== token || panelEpoch.current !== panel || !mounted.current) return;
            if (gameName !== gameAtStart) {
                setImportNote(`目录导入已在「${gameAtStart}」完成，当前游戏已切换，未改动当前列表。`);
                return;
            }
            if (data?.schemaVersion !== "knowledge-directory-import-v1") {
                setImportSummary(null);
                setImportItems(null);
                setImportNote(`导入失败：无法识别响应 schema（${data?.schemaVersion || "无"}）`);
                return;
            }
            setImportSummary(data.summary || null);
            setImportItems(Array.isArray(data.items) ? data.items : []);
            const s = data.summary || {};
            setImportNote(`导入完成：导入 ${s.imported ?? "?"} / 跳过 ${s.skipped ?? "?"} / 失败 ${s.failed ?? "?"} / 候选 ${s.considered ?? "?"}`);
        } catch (error) {
            if (importEpoch.current !== token || panelEpoch.current !== panel || !mounted.current) return;
            setImportSummary(null);
            setImportItems(null);
            setImportNote(`导入失败：${error.message}`);
        } finally {
            if (importEpoch.current === token && panelEpoch.current === panel && mounted.current) setImporting(false);
        }
    };

    const exportFailures = () => {
        const failed = (importItems || []).filter((row) => row.status === "failed");
        const lines = failed.map((row) => `${row.file}\t${row.reason || ""}`);
        const blob = new Blob([lines.join("\n")], {type: "text/plain;charset=utf-8"});
        const url = URL.createObjectURL(blob);
        try {
            const anchor = document.createElement("a");
            anchor.href = url;
            anchor.download = "knowledge-import-failures.txt";
            anchor.rel = "noopener";
            document.body.appendChild(anchor);
            anchor.click();
            anchor.remove();
        } finally {
            URL.revokeObjectURL(url);
        }
    };

    const viewing = selected;
    const chooseComparison = (entry, side) => {
        compareEpoch.current += 1;
        setComparing(false);
        setComparison(null);
        setCompareNote("");
        if (side === "before") setCompareBefore(entry);
        else setCompareAfter(entry);
    };
    const compareButtons = (entry) => html`<button type="button" class="btn ghost" onClick=${() => chooseComparison(entry, "before")}>设为旧版</button>
        <button type="button" class="btn ghost" onClick=${() => chooseComparison(entry, "after")}>设为新版</button>`;
    const runComparison = async () => {
        if (!compareBefore || !compareAfter || comparing) return;
        const token = ++compareEpoch.current;
        const panel = panelEpoch.current;
        setComparing(true);
        setComparison(null);
        setCompareNote("正在对比…");
        try {
            const data = await api("/api/knowledge", {before: compareBefore.entryId, after: compareAfter.entryId});
            if (compareEpoch.current !== token || panelEpoch.current !== panel || !mounted.current) return;
            if (data.schemaVersion !== "game-knowledge-comparison-v1") throw new Error("无法识别对比响应版本。");
            setComparison(data);
            setCompareNote("");
        } catch (error) {
            if (compareEpoch.current === token && panelEpoch.current === panel && mounted.current) setCompareNote(`对比失败：${error.message}`);
        } finally {
            if (compareEpoch.current === token && panelEpoch.current === panel && mounted.current) setComparing(false);
        }
    };
    const canEditSelected = !!(viewing && entries?.some((row) => row.entryId === viewing.entryId));
    const filteredItems = !importItems ? null : importFilter === "all"
        ? importItems
        : importItems.filter((row) => row.status === importFilter);

    const chooseGame = event => {
        event.preventDefault();
        const next = draftGame.trim();
        if (!next || next === library || saving || importing || web.busy) return;
        if ((editingCurrent || title || text || file || web.url || web.text || sourceLabel || importDir)
            && !globalThis.confirm("切换游戏会清空未保存的知识输入，已保存的版本不受影响。继续吗？")) return;
        setLibrary(next);
        onLibrary?.(next);
    };
    return html`<details ref=${panelRoot} class=${standalone ? "group asset-knowledge" : "group knowledge-panel"}>
        <summary>游戏知识（本机）</summary>
        ${standalone && html`<form onSubmit=${chooseGame}>
            <p class="hint">按游戏存资料。其他项目选同一款游戏，也能用这里的内容。</p>
            <label class="form-row">游戏名<input class="input" aria-label="知识库游戏名" value=${draftGame} maxlength="100"
                onInput=${event => setDraftGame(event.currentTarget.value)} /></label>
            <button class="btn ghost" disabled=${!draftGame.trim() || draftGame.trim() === library || saving || importing || web.busy}>
                ${library ? "切换知识库" : "打开知识库"}</button>
        </form>`}
        ${standalone && !library ? null : html`<div>
        <section class="library-tools">
            <strong>${gameName||"先填写游戏名"}</strong>
            <p>导入攻略、世界观或开发故事。剪片时，会按稿子查找相关段落。</p>
            <label class="form-row">导入文档
                <input type="file" multiple disabled=${saving || !gameName} accept=".md,.txt,.docx,.pdf,.html,.htm,.png,.jpg,.jpeg,.bmp" aria-label="导入文档"
                  onChange=${e=>{ const files=Array.from(e.currentTarget.files);e.currentTarget.value="";if(files.length)void collect(()=>importFiles(files)); }} />
            </label>
            <p class="hint">支持 Word、PDF、文本、网页和截图。每份最多 10 MB。</p>
            <details><summary>联网找资料</summary>
                <label class="form-row">想了解什么<input class="input" placeholder="可留空，也可以写开发商或游戏背景" value=${topic}
                    maxlength="100" onInput=${e=>{setTopic(e.currentTarget.value);setWebResults(null);}} disabled=${saving} /></label>
                <button class="btn" disabled=${!gameName||saving} onClick=${()=>collect(()=>api("/api/knowledge-web-preview",{},{body:{game:gameName,topic}}))}>搜索中文维基百科</button>
                ${webResults?.map(item=>html`<details><summary>${item.title}</summary><p>${item.text}</p>
                  <a href=${item.url} target="_blank" rel="noopener noreferrer">查看来源</a>
                  <button class="btn" disabled=${saving} onClick=${()=>collect(async ()=>{
                    const saved=await api("/api/knowledge",{},{body:{game:gameName,sourceKind:"wiki",title:item.title,text:item.text,webPreviewId:item.previewId}});
                    setWebResults(webResults.filter(x=>x!==item)); return saved;
                  })}>保存这篇</button>
                </details>`)}
            </details>
            <p role="status">${notice}</p>
            <details><summary>资料存在哪儿</summary><p>项目根目录下的 .cache/workspace/knowledge。保存的是提取出的文字和出处。自动剪片会把匹配的摘录发给 DeepSeek。</p></details>
        </section>
        <form class="knowledge-search" onSubmit=${onSearchSubmit}>
            <label class="form-row">查找已存资料<input class="input" value=${query} aria-label="知识关键词"
                onInput=${(e) => { invalidateSearch(); setQuery(e.currentTarget.value); }} /></label>
            <button type="button" class="btn ghost" disabled=${searching} onClick=${() => { if (!searching) void runSearch(query); }}>${searching ? "正在查找…" : "查找"}</button>
        </form>
        <p class="note" role="status" aria-label="知识查找状态">${searchNote}</p>
        ${entries && entries.length > 0 && html`<ul class="facts knowledge-results" aria-label="知识搜索结果">
            ${entries.map((entry) => html`<li key=${entry.entryId} style=${{overflowWrap: "anywhere"}}>
                <strong>${entry.title}</strong>
                <div class="hint">${preview(entry.text, 300)}</div>
                <div class="hint">${sourceLine(entry)}</div>
                <div class="actions-row">
                    <button type="button" class="btn ghost" onClick=${() => openDetail(entry)}>查看全文</button>
                    <button type="button" class="btn ghost" disabled=${historyBusy} onClick=${() => void loadHistory(entry.entryId)}>历史</button>
                    ${compareButtons(entry)}
                    <button type="button" class="btn ghost" disabled=${saving} onClick=${() => beginEdit(entry)}>修改并保存新版本</button>
                </div>
            </li>`)}
        </ul>`}

        ${viewing && html`<div class="rules-result knowledge-detail" aria-label="知识全文详情" style=${{overflowWrap: "anywhere", whiteSpace: "pre-wrap"}}>
            <div class="field"><div class="k">标题</div><div class="v">${viewing.title}</div></div>
            <div class="field"><div class="k">正文</div><div class="v">${viewing.text}</div></div>
            <div class="field"><div class="k">来源</div><div class="v">${sourceLine(viewing)}</div></div>
            <${WebSourceDetails} source=${viewing.web} link=${true} />
            <div class="field"><div class="k">创建时间</div><div class="v">${viewing.createdAt || ""}</div></div>
            <div class="field"><div class="k">条目 ID</div><div class="v" style=${{overflowWrap: "anywhere"}}>${viewing.entryId}</div></div>
            <div class="actions-row">
                <button type="button" class="btn ghost" onClick=${() => void copyText(
                    [viewing.text, viewing.game + " · " + viewing.title + " " + sourceLine(viewing), "版本 " + viewing.entryId].join("\n"),
                    () => setCopyNote("已复制正文、出处和版本"), () => setCopyNote("复制失败，请手动选取正文及出处"))}>复制带出处的正文</button>
                <button type="button" class="btn ghost" onClick=${() => void copyText(viewing.text, () => setCopyNote("已复制正文"), () => setCopyNote("无法自动复制正文，请手动选择"))}>复制正文</button>
                <button type="button" class="btn ghost" onClick=${() => void copyText(viewing.entryId, () => setCopyNote("已复制条目 ID"), () => setCopyNote("无法自动复制条目 ID，请手动选择"))}>复制条目 ID</button>
                ${canEditSelected ? html`<button type="button" class="btn ghost" disabled=${saving} onClick=${() => beginEdit(viewing)}>修改并保存新版本</button>` : null}
            </div>
            <p class="note" role="status">${copyNote}</p>
        </div>`}

        ${historyNote && html`<p class="note" role="status" aria-label="知识历史状态">${historyNote}${historyOwner ? ` · 条目 ${historyOwner}` : ""}</p>`}
        ${history && history.length > 0 && html`<ul class="facts knowledge-history" aria-label="知识历史版本">
            ${history.map((entry, index) => html`<li key=${entry.entryId}>
                <button type="button" class="btn ghost" onClick=${() => openDetail(entry)}>查看版本 ${index + 1}</button>
                <span class="hint"> ${entry.title} · ${entry.entryId}</span>
                ${compareButtons(entry)}
            </li>`)}
        </ul>`}

        <details open=${!!(compareBefore||compareAfter)}><summary>对比历史版本</summary>
        <div class="field" aria-label="知识对比选择" style=${{overflowWrap: "anywhere"}}>
            <p class="hint">旧版：${compareBefore ? `${compareBefore.title} · ${compareBefore.entryId}` : "未选择"}</p>
            <p class="hint">新版：${compareAfter ? `${compareAfter.title} · ${compareAfter.entryId}` : "未选择"}</p>
            <button type="button" class="btn ghost" disabled=${!compareBefore || !compareAfter || comparing} onClick=${runComparison}>${comparing ? "正在对比…" : "对比所选版本"}</button>
            <p class="note" role="status" aria-label="知识对比状态">${compareNote}</p>
        </div>
        ${comparison && html`<${KnowledgeComparison} value=${comparison} onOpen=${openDetail} />`}

        </details>
        <details open=${detailsOpen} onToggle=${e=>setDetailsOpen(e.currentTarget.open)}><summary>手写资料或粘贴网址</summary>
        <form class="knowledge-form" onSubmit=${save}>
            <div class="k">${editingCurrent ? "修改并保存新版本" : "新增知识"}</div>
            <div class="actions-row" role="group" aria-label="知识输入模式">
                <label class="check"><input type="radio" name="knowledge-mode" checked=${mode === "text"} disabled=${saving}
                    onChange=${() => changeMode("text")} /> 文本</label>
                <label class="check"><input type="radio" name="knowledge-mode" checked=${mode === "file"} disabled=${saving || editingCurrent}
                    onChange=${() => changeMode("file")} /> 本地文件</label>
                <label class="check"><input type="radio" name="knowledge-mode" checked=${mode === "web"} disabled=${saving}
                    onChange=${() => changeMode("web")} /> 公开网页</label>
            </div>
            ${mode === "web" && html`<div class="field">
                <p class="hint">只读公开正文。页面需登录或脚本加载时，可直接改为手动摘录，或导入截图、PDF。请勿粘贴账号或登录凭证。</p>
                <label class="form-row">公开网页 URL<input class="input" value=${web.url} disabled=${saving} placeholder="https://"
                    onInput=${e => { web.reset(e.currentTarget.value); setFormError(""); }} /></label>
                <button type="button" class="btn ghost" disabled=${saving || web.busy || !web.url.trim()}
                    onClick=${() => { setFormError(""); void web.read(); }}>读取公开网页</button>
                ${httpsUrl(web.url) && html`<button type="button" class="btn ghost" disabled=${saving || web.busy}
                    onClick=${manualExcerpt}>改为手动摘录</button>`}
                ${web.busy && html`<p class="note" role="status">正在读取网页…</p>`}
                ${web.error && html`<p class="note warn" role="alert">${web.error}</p>`}
                <${WebSourceDetails} source=${web.preview} />
                ${web.preview?.truncated && html`<p class="hint">网页预览已截断，可摘录当前显示的部分。</p>`}
            </div>`}
            <label class="form-row">标题<input class="input" value=${title || (mode === "web" ? effectiveTitle : "")} disabled=${saving} aria-label="知识标题"
                onInput=${(e) => setTitle(e.currentTarget.value)} /></label>
            ${mode !== "file" && html`<label class="form-row">正文<textarea class="input" rows="5" ref=${excerptRef}
                    value=${mode === "web" ? web.text : text} disabled=${saving || (mode === "web" && !web.preview)} aria-label="知识正文"
                    onInput=${(e) => { (mode === "web" ? web.setText : setText)(e.currentTarget.value); setFormError(""); }}></textarea></label>
                    ${mode === "web" && web.preview && html`<p class="hint">可删去首尾或选中一段连续原文。自己的说明可写在单独条目中。</p>
                    <button type="button" class="btn ghost" disabled=${saving} onClick=${keepExcerpt}>只保留所选原文</button>`}`}
            <div hidden=${mode !== "file"}>
                <label class="form-row">本地文件<input key=${fileInputKey} ref=${fileInputRef} type="file" disabled=${saving || mode !== "file"} aria-label="知识本地文件"
                    accept=".txt,.md,.html,.htm,.png,.jpg,.jpeg,.bmp,.pdf"
                    onChange=${(e) => { setFile(e.currentTarget.files?.[0] || null); setFormError(""); }} /></label>
                    ${file && html`<p class="note">将上传：${file.name}（${file.size} 字节）</p>`}
            </div>
            <label class="form-row">来源类型<select class="select" value=${sourceKind} disabled=${saving} aria-label="知识来源类型"
                onChange=${(e) => setSourceKind(e.currentTarget.value)}>
                ${SOURCE_KINDS.map((row) => html`<option value=${row.value}>${row.label}</option>`)}
            </select></label>
            ${mode !== "web" && html`<label class="form-row">来源说明<input class="input" value=${sourceLabel} disabled=${saving} aria-label="知识来源说明"
                onInput=${(e) => setSourceLabel(e.currentTarget.value)} /></label>`}
            ${formError && html`<p class="note warn" role="alert">${formError}</p>`}
            <div class="actions-row">
                <button type="submit" class="btn" disabled=${saving || (mode === "web" && !web.preview)}>${saving ? "正在保存…" : editingCurrent ? "保存新版本" : "保存知识"}</button>
                ${editingCurrent && html`<button type="button" class="btn ghost" disabled=${saving} onClick=${cancelEdit}>取消修改</button>`}
            </div>
            <p class="note" role="status" aria-label="知识保存状态">${saveNote}</p>
        </form>

        </details>
        <details><summary>从文件夹批量导入</summary>
        <form class="knowledge-import" onSubmit=${runImport} aria-label="知识目录导入">
            <div class="k">目录批量导入</div>
            <p class="note">只读取这个文件夹里的文件，跳过子文件夹。</p>
            <label class="form-row">本机目录路径<input class="input" value=${importDir} disabled=${importing} aria-label="知识导入目录"
                onInput=${(e) => setImportDir(e.currentTarget.value)} /></label>
            <label class="form-row">来源类型<select class="select" value=${importKind} disabled=${importing} aria-label="知识导入来源类型"
                onChange=${(e) => setImportKind(e.currentTarget.value)}>
                ${SOURCE_KINDS.map((row) => html`<option value=${row.value}>${row.label}</option>`)}
            </select></label>
            <label class="form-row">来源说明<input class="input" value=${importLabel} disabled=${importing} aria-label="知识导入来源说明"
                onInput=${(e) => setImportLabel(e.currentTarget.value)} /></label>
            <label class="check"><input type="checkbox" checked=${includeMedia} disabled=${importing} aria-label="包含图片与PDF"
                onChange=${(e) => setIncludeMedia(e.currentTarget.checked)} /> 包含图片与PDF（includeMedia）</label>
            ${importError && html`<p class="note warn" role="alert">${importError}</p>`}
            <div class="actions-row">
                <button type="submit" class="btn" disabled=${importing}>${importing ? "本机导入中" : "导入目录"}</button>
                ${(importItems || []).some((row) => row.status === "failed") && html`<button type="button" class="btn ghost" disabled=${importing} onClick=${exportFailures}>导出失败清单</button>`}
            </div>
            <p class="note" role="status" aria-label="知识导入状态">${importNote}</p>
            ${importSummary && html`<p class="hint" aria-label="知识导入汇总">汇总：导入 ${importSummary.imported} / 跳过 ${importSummary.skipped} / 失败 ${importSummary.failed} / 候选 ${importSummary.considered}</p>`}
            ${importItems && html`<div class="actions-row" role="group" aria-label="导入结果筛选">
                <button type="button" class="btn ghost" onClick=${() => setImportFilter("all")}>全部</button>
                <button type="button" class="btn ghost" onClick=${() => setImportFilter("imported")}>导入</button>
                <button type="button" class="btn ghost" onClick=${() => setImportFilter("skipped")}>跳过</button>
                <button type="button" class="btn ghost" onClick=${() => setImportFilter("failed")}>失败</button>
            </div>
            <ul class="facts" aria-label="知识导入逐文件结果">
                ${filteredItems.map((row, index) => html`<li key=${`${row.file}-${index}`} style=${{overflowWrap: "anywhere"}}>
                    <strong>${row.file}</strong> · ${row.status}
                    ${row.title ? html`<div class="hint">标题：${row.title}</div>` : null}
                    ${row.entryId ? html`<div class="hint">ID：${row.entryId}</div>` : null}
                    ${row.reason ? html`<div class="hint">原因：${row.reason}</div>` : null}
                    ${row.status === "imported" && row.entryId ? html`<button type="button" class="btn ghost" onClick=${() => void (async () => {
                        try {
                            const data = await api("/api/knowledge", {entryId: row.entryId});
                            const entry = (data.history && data.history[0]) || data.entry || null;
                            if (entry) openDetail(entry);
                        } catch (error) {
                            setImportNote(`打开全文失败：${error.message}`);
                        }
                    })()}>打开全文</button>` : null}
                </li>`)}
            </ul>`}
        </form></details>
        </div>`}
    </details>`;
}
