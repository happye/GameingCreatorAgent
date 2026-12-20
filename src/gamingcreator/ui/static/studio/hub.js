// The overview shows the next creative task. Ctrl+K keeps direct navigation.
// Nothing here calls a model or writes project data; it only navigates to existing panels.
import {h} from "../vendor/preact.module.js";
import {useEffect, useLayoutEffect, useMemo, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api} from "./api.js";

const html = htm.bind(h);


// status: delivered (feature_list delivery_status) | ready (working module, not a product feature) | partial | cli (only the command line today; Codex plan UI-C*).
// go: {ws, focus, dialog, href, panel, text}. needs: what must be open first.
export const CAPABILITIES = [
    {id: "P001", stage: "素材准备", name: "导入本地录像", summary: "Windows 原生选片，多选导入 MP4/MKV/WebM，原片留在本机。", status: "delivered", go: {dialog: "import"}},
    {id: "P007", stage: "素材准备", name: "导入记录与续跑", summary: "查看批量准备进度，停止后按原任务继续。", status: "delivered", go: {dialog: "history"}},
    {id: "P011", stage: "素材准备", name: "生成流畅预览", related:["编辑代理"], summary: "为长录像批量生成轻量代理，预览更流畅。", status: "delivered", go: {ws: "assets", focus: ".proxy-batch-tools"}, also: {href: "/proxy-space", label: "管理预览文件"}},
    {id: "P010", stage: "素材准备", name: "镜头切换与黑场", summary: "本机检测原片的切换点和黑场，标在时间轴上。", status: "delivered", go: {ws: "assets", focus: ".shot-detect"}, needs: "先在素材箱选中一段录像"},
    {id: "M-RM", stage: "素材准备", name: "移除与恢复素材", summary: "从项目列表移除录像，原文件和分析保留，可随时恢复。", status: "ready", go: {ws: "assets", focus: ".recordings-list"}},
    {id: "C-INV", stage: "素材准备", name: "素材盘点与共用画面", summary: "盘点项目录像，并回看多段录像可能共用的画面。", status: "ready", go: {ws: "assets", panel: "bin", focus: ".source-inventory summary"}},
    {id: "P003", stage: "理解与检索", name: "分析素材（视觉模型）", summary: "抽帧核对费用、明确确认后发送；进度、账本和失败接续都可查看。", status: "delivered", go: {dialog: "analysis"}, needs: "先选中录像"},
    {id: "P052", related: ["P008"], stage: "理解与检索", name: "批量分析与复用", summary: "逐条确认，单条失败后继续下一条。重启可回看批次、查看账本和接续选项。", status: "partial", go: {dialog: "batch"}},
    {id: "P012", stage: "理解与检索", name: "本地语音识别", summary: "素材页选“对白原文”可逐句回听和入篮。导出页选择“烧入并导出 SRT”并启用逐词高亮预览可进行本机识别。", status: "delivered", go: {ws: "edit", tab: "export", focus: "[aria-label='逐词高亮预览']", fallback: ".subtitle-choice", tip: "启用逐词高亮预览后可选录像与本机识别模型。"}, needs: "先选择导出字幕中的“烧入并导出 SRT”，再启用逐词高亮预览。"},
    {id: "P009", stage: "理解与检索", name: "画面文字（OCR）", summary: "本机识别画面里的文字，按文字定位镜头。", status: "delivered", go: {ws: "assets", focus: ".frame-text button"}},
    {id: "P013", stage: "理解与检索", name: "语义时间线", summary: "按事件浏览整段录像，J/L 跳段，B 入篮。", status: "delivered", go: {ws: "assets", focus: "[aria-label='时间轴']"}, needs: "需要已分析的录像"},
    {id: "P014", stage: "理解与检索", name: "一句话找片段", summary: "关键词或一句话，在当前或全部录像里混合检索。切换到时间定位，按原片时间、片头片尾或事件前后找片。", status: "delivered", go: {ws: "assets", search: "sentence", focus: "[aria-label='搜索片段']"}},
    {id: "P017", stage: "理解与检索", name: "细节条件核对", summary: "按人物、持有物、动作前后关系核对已存证据。", status: "delivered", go: {ws: "assets", search: "detail", focus: "[aria-label='搜索方式']"}},
    {id: "P016", stage: "理解与检索", name: "多帧动作与证据", summary: "回放动作前后，逐帧对照语音和画面文字。", status: "delivered", go: {ws: "assets", panel: "insp", focus: ".action-review > summary", fallback: ".analysis-interval"}, needs: "请在时间轴点选有采样帧的分析片段。"},
    {id: "P024", stage: "理解与检索", name: "素材缺口", summary: "查看当前方案缺少的主题，带着主题去素材页找片。", status: "delivered", go: {ws: "edit", focus: ".gap-find, .plan-gap"}, needs: "当前没有可定位的方案缺口。先预览方案，查看缺少的主题。"},
    {id: "P018", stage: "理解与检索", name: "游戏知识库", summary: "导入 Wiki、补丁说明、截图或 PDF，按版本核对策划和旁白引用。", status: "delivered", go: {ws: "assets", focus: ".asset-knowledge [aria-label=知识库游戏名]"}, needs: "在素材页确认游戏名称即可管理资料"},
    {id: "C-STAT", stage: "理解与检索", name: "静态画面观察", summary: "导入本机观察包、核对选段证据，勾选特征在当前分析的一个或全部集合里找相似帧。可给单帧报价、授权发送或在本机恢复。", status: "delivered", go: {ws: "assets", panel: "insp", focus: ".saved-observations summary"}, also: {cli: "gamingcreator prepare-static-observation-generation"}, plan: "UI-C2"},
    {id: "P056", stage: "剪辑", name: "自动剪整片", related: ["策划", "导演", "整篇选镜"], summary: "按稿件和素材安排镜头", go: {ws:"edit", focus:"#direction-panel"}},
    {id: "P054", stage: "创作规划", name: "按稿找画面", summary: "导入定稿，按实测本机旁白时长逐句选片，缺画面可单独补找。", status: "delivered", go: {ws: "edit", focus: "#script-first"}},
    {id: "P019", stage: "创作规划", name: "一句话需求", summary: "一句话转成类型、时长、平台和受众，可再细调。", status: "partial", go: {ws: "edit", focus: "[aria-label='一句话需求']"}},
    {id: "P043", stage: "创作规划", name: "七种创作模式", summary: "玩法展示、活动投稿、攻略、解说、实况精剪、高光、广告。", status: "partial", go: {ws: "edit", focus: "[aria-label='类型']"}},
    {id: "P021", stage: "创作规划", name: "多套方案对比", summary: "逐套预览剪法和片源，有两套后可对照差异。", status: "delivered", go: {ws: "edit", focus: ".proposal-comparison", fallback: ".preview-proposal"}, needs: "先预览两套方案，才能对照差异。"},
    {id: "P-DYN", stage: "创作规划", name: "AI 动态策划", summary: "长素材先在本机筛候选，再由 AI 安排主题，预算内自动。", status: "partial", go: {ws: "edit", focus: "[aria-label='AI动态策划']", fallback: ".preview-proposal"}, needs: "先生成可用方案，再展开 AI 动态策划。"},
    {id: "P020", stage: "创作规划", name: "活动规则备忘", summary: "投稿备忘随方案保存，发布页可重开，旧条款继续可查。", status: "delivered", go: {ws: "edit", focus: ".campaign-notes"}, needs: "请先把类型选为活动投稿，再填写可选备忘"},
    {id: "M-MAN", stage: "创作规划", name: "手动选段直接剪辑", summary: "不分析也能标入出点、排序后直接出片。", status: "ready", go: {ws: "assets", focus: "#manual-selection, [aria-controls='manual-selection']"}, needs: "先选中录像"},
    {id: "F008", stage: "创作规划", name: "片段篮", summary: "把搜到或选中的片段放进篮里，只用篮里的片段生成方案。", status: "delivered", go: {ws: "assets", focus: ".basket"}},
    {id: "P027", stage: "剪辑制作", name: "镜头编辑", summary: "裁剪、换镜、调速、转场，拖动时间轴，随时撤销。", status: "delivered", go: {ws: "edit", tab: "shot", focus: "[aria-label='镜头编辑']"}, needs: "打开一个方案或剪辑版本"},
    {id: "P055", stage: "剪辑制作", name: "版本保护", summary: "保护指定镜头、顺序、旁白、字幕或图层；在创作助手按区间倒序或按时长排序，预览后确认。", status: "delivered", go: {ws: "edit", tab: "shot", focus: "#version-protection"}, needs: "打开一个可编辑方案或已保存版本"},
    {id: "P053", stage: "剪辑制作", name: "跨录像试剪", summary: "用两段录像核对三镜。已有 A/B/A 版本可在剪辑助手输入「保留开头旁白，中间缩短1秒」。", status: "partial", go: {ws: "assets", focus: "#crosscut-open"}, needs: "两段不同的已分析录像"},
    {id: "P041", stage: "剪辑制作", name: "一句话改时间线", summary: "「删掉第3个镜头」「前5秒太慢」，本机免费预览，确认后应用。", status: "delivered", go: {ws: "edit", mode: "local", focus: "[aria-label='一句话修改镜头']"}, needs: "打开一个方案"},
    {id: "P-AI", stage: "剪辑制作", name: "AI 换镜、插入与组合剪辑", summary: "按描述换镜或插入片段，预算内自动，应用前可预览。", status: "partial", go: {ws: "edit", mode: "ai", focus: "[aria-label='创作助手模式']"}, needs: "打开一个方案"},
    {id: "P028", stage: "剪辑制作", name: "导出成片 MP4", summary: "FFmpeg 本机渲染，带字幕、旁白和配乐。", status: "delivered", go: {ws: "edit", focus: ".export-movie"}, needs: "打开一个方案"},
    {id: "P033", stage: "剪辑制作", name: "专业剪辑软件交接", summary: "导出 FCPXML/OTIO 时间线，给 PR/达芬奇继续剪。", status: "partial", go: {ws: "edit", tab: "export", focus: "[aria-label='时间线下载状态']"}, needs: "打开一个方案"},
    {id: "M-VER", stage: "剪辑制作", name: "版本与草稿", summary: "保存版本、切页和刷新后恢复草稿。", status: "ready", go: {ws: "edit", tab: "export", focus: "[aria-label='版本保存状态']"}, needs: "打开一个方案"},
    {id: "P025", stage: "声音与字幕", name: "解说稿", summary: "AI 起草或导入 TXT/MD/DOCX/PDF 稿件，按段确认。", status: "delivered", go: {ws: "edit", tab: "sound", focus: "[aria-label='旁白稿来源']"}, needs: "打开一个方案"},
    {id: "P026", stage: "声音与字幕", name: "本机配音", summary: "免费本机声音合成，按镜头旁白可单独改。", status: "delivered", go: {ws: "edit", tab: "sound", focus: "[aria-label='待合成声音'], .local-voice", fallback: "[aria-label='旁白稿来源']"}, needs: "打开方案并准备旁白稿后选择本机声音。"},
    {id: "P029", stage: "声音与字幕", name: "字幕", summary: "按旁白生成字幕，单条修改并预览。", status: "partial", go: {ws: "edit", tab: "export", focus: ".subtitle-choice"}, needs: "打开一个方案"},
    {id: "P030", stage: "声音与字幕", name: "配乐与节拍", summary: "选本机音乐，按节拍对齐剪辑点。", status: "delivered", go: {ws: "edit", tab: "sound", focus: ".import-local-music"}, needs: "打开一个方案"},
    {id: "P031", stage: "发布分发", name: "封面、标题与文案", summary: "挑封面帧，AI 起草标题简介标签，预算内自动。", status: "delivered", go: {ws: "deliver", panel: "insp", focus: ".publication-title"}, needs: "先有一条成片"},
    {id: "P034", stage: "发布分发", name: "多平台规格与派生版本", summary: "B站、抖音、快手、小红书，一稿多平台按规格派生。", status: "delivered", go: {ws: "deliver", focus: "[aria-label='平台包']"}, needs: "先有一条成片"},
    {id: "P036", stage: "发布分发", name: "发布包与投稿前检查", summary: "七项 ZIP 包，校验后下载或保存到本机导出目录。", status: "delivered", go: {ws: "deliver", focus: "[aria-label='平台包状态'], [aria-label='平台包']"}, needs: "先有一条成片"},
    {id: "P042", stage: "发布分发", name: "发布成效反馈", summary: "登记播放与点击数据，下一次策划可引用。", status: "delivered", go: {ws: "deliver", focus: ".publication-feedback"}, needs: "先有发布包"},
    {id: "P038", stage: "发布分发", name: "审核与模拟发布", summary: "团队审核流与沙箱发布；真实平台发布需单独授权。", status: "partial", go: {ws: "deliver", focus: "[aria-label='发布包审核']"}, needs: "先在发布页选中已生成的平台包"},
    {id: "P015", stage: "质量与验收", name: "十槽检索验收", summary: "冻结查询、人工标注，核对前 10 名可用率。", status: "partial", go: {href: "/acceptance"}},
    {id: "M-TEN", stage: "质量与验收", name: "回看前 10 名", summary: "日常搜索结果按固定十槽回看并导出人工判断。", status: "partial", go: {ws: "assets", search: "sentence", focus: ".search-review, [aria-label='搜索片段']"}},
    {id: "M-COST", stage: "质量与验收", name: "分析费用记录", summary: "查看所选录像和项目的精分析账本，区分已知金额和未知费用。", status: "ready", go: {dialog: "analysis", costs: true}, needs: "先选中录像"},
    {id: "C-READY", stage: "质量与验收", name: "验收就绪与覆盖报告", summary: "关联分析后读取验收就绪汇总；覆盖缺口在素材页。", status: "partial", go: {href: "/acceptance"}, also: {cli: "gamingcreator acceptance-readiness"}},
    {id: "P050", stage: "账户与团队", name: "套餐与用量", summary: "本机用量、套餐功能和水印。", status: "partial", go: {panel: "usage"}},
    {id: "P051", stage: "账户与团队", name: "团队与品牌模板", summary: "成员、角色、品牌文案和配乐库。", status: "partial", go: {ws: "deliver", panel: "insp", focus: "[aria-label='团队与品牌']"}},
];


// This only orders destinations. The timeline preview validates against the actual open plan.
const SEARCH = /^(帮我|请|想要|我想)?(找|搜|查|哪里|哪段)|出现在哪|在哪一段/;
const EDIT = /删|移到|放到|挪到|剪掉|去掉|加速|放慢|慢放|倍速|半速|交换|转场|缩短|快放|剪到|剪成|短[\d半一二两三四五六七八九十]|换成候选|替换为候选|不要了|节奏太拖沓/;
export function routeText(text) {
    const value = text.trim();
    if (!value) return null;
    if (SEARCH.test(value)) return {kind: "search"};
    if (EDIT.test(value)) return {kind: "preview", label: "先试本机预览 · 确认后才修改"};
    return {kind: "choose", label: "请选择用途 · 只填入文字，不自动执行"};
}

function matches(cap, query) {
    const q = query.trim().toLowerCase();
    return !q || [cap.name, cap.summary, cap.stage, cap.id, ...(cap.related || [])].some(v => v.toLowerCase().includes(q));
}

// What waits for the user, derived only from data the shell already loaded.
export function attentionItems({project, runs, works, jobStatus}) {
    if (!project) return [{tone: "info", title: "还没有打开项目", detail: "新建项目并导入本机录像，或打开已有项目。", go: {dialog: "new"}, action: "新建项目"}];
    const items = [];
    for (const run of runs.filter(r => r.status === "failed")) {
        items.push({tone: "bad", title: `分析未完成：${run.sourceName || run.id.slice(0, 8)}`, detail: "先看哪些部分没分析完，再决定是否继续。", go: {dialog: "analysis", run}, action: "查看接续"});
    }
    const unanalyzed = runs.filter(r => r.preparedPreview && !r.completedEligible && r.status !== "failed");
    if (unanalyzed.length) items.push({tone: "info", title: `${unanalyzed.length} 段录像还没分析`, detail: "自动选镜要先分析画面。也可以直接去素材页手动剪。", go: {dialog: "batch"}, action: "批量分析"});
    for (const job of works.filter(j => ["failed", "interrupted", "cancelled"].includes(j.status)).slice(0, 6)) {
        const source = job.resumeFrom;
        const original = {publication: "发布信息", render: "成片", revision: "剪辑版本", plan: "方案"}[source?.kind];
        const detail = source && original ? `打开原${original} ${source.jobId.slice(0, 8)} 核对，不会自动重试。`
            : "没有可核对的原版本，请在作品任务中手动选择；不会自动重试。";
        items.push({tone: job.status === "failed" ? "bad" : "warn",
            title: `${job.name || "作品任务"} ${job.jobId.slice(0, 8)}：${jobStatus(job.status)}`,
            detail: [job.error?.message, detail].filter(Boolean).join(" "),
            go: source && original ? {recover: job.jobId} : null, action: "去处理"});
    }
    return items;
}

// Read-only usage funnel from saved records (GET /api/creation/feedback, creation_feedback.py). Loaded once per project.
function CreationFunnel({project}) {
    const [state, setState] = useState({data: null, error: ""});
    useEffect(() => {
        const controller = new AbortController();
        setState({data: null, error: ""});
        api("/api/creation/feedback", {projectId: project}, {signal: controller.signal})
            .then(data => setState({data, error: ""}))
            .catch(error => { if (!controller.signal.aborted) setState({data: null, error: error.message || "读取失败"}); });
        return () => controller.abort();
    }, [project]);
    const {data, error} = state;
    const funnel = data?.funnel || {};
    const count = value => Number.isFinite(value) ? value : "—";
    const steps = [["方案生成", data?.plansGenerated], ["选用", funnel.chosen], ["导出", funnel.rendered], ["已保存发布信息", funnel.published], ["发布包", funnel.packaged]];
    return html`<section class="hub-section" aria-label="创作记录">
        <h2>创作记录 <small>本项目</small></h2>
        ${error ? html`<p class="hint">创作记录暂时读取不了：${error}</p>` : !data ? html`<p class="hint">正在读取…</p>` : html`
            <div class="hub-stats" style=${{gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))"}}>
                ${steps.map(([label, value]) => html`<div class="stat" key=${label}><b>${count(value)}</b><span>${label}</span></div>`)}
            </div>
            <p class="hint">推荐采纳 ${count(data.recommendationAdopted)}/${count(data.recommendationOffered)} · 平均修改次数 ${data.averageRevisions ?? "—"}</p>`}
    </section>`;
}

export function HubWorkspace({project, projectName, runs, works, jobStatus, onGo}) {
    const items = attentionItems({project, runs, works, jobStatus});
    const analyzed = runs.filter(r => r.completedEligible).length;
    const prepared = runs.find(r => r.preparedPreview && !r.completedEligible && r.status !== "failed");
    const next = !project ? ["新建项目", "一个项目可以放多段录像，剪出不同的作品。", {dialog:"new"}]
        : analyzed ? ["自动剪整片", "选择录像，贴入稿件或写下要求。先看整条片的方案，想换哪一段再改。", {ws:"edit",focus:"#direction-panel"}]
        : prepared ? ["分析素材", "先确认要发给模型的画面和费用。分析后就能按内容选镜。", {dialog:"analysis",run:prepared}]
        : runs.length ? ["查看素材", "打开录像，查看分析进度或自己截取片段。", {ws:"assets",focus:".recordings-list"}]
        : ["添加素材", "先选一段本机录像。导入后可以自己剪，也能让工作台选镜。", {dialog:"import"}];
    return html`<main class="hub" aria-label="总览">
        <div class="hub-inner">
            <header class="hub-hero">
                <div><h1>${projectName || project?.split("/").pop() || "开始创作"}</h1>
                    <p>${next[1]}</p></div>
                <div class="actions-row">
                    <button class="btn" onClick=${()=>onGo(next[2])}>${next[0]}</button>
                    ${!project ? html`<button class="btn ghost" onClick=${()=>onGo({dialog:"open"})}>打开已有项目</button>`
                        : runs.length > 0 && html`<button class="btn ghost" onClick=${()=>onGo({dialog:"import"})}>添加素材</button>`}
                </div>
            </header>
            ${project && html`<section class="hub-stats" aria-label="项目概况">
                <button class="stat" onClick=${()=>onGo({ws:"assets",focus:".recordings-list"})}><b>${runs.length}</b><span>素材记录</span></button>
                <button class="stat" onClick=${()=>onGo({ws:"assets",focus:"[aria-label='搜索片段']"})}><b>${analyzed}</b><span>已分析 · 找片段</span></button>
                <button class="stat" onClick=${()=>onGo({ws:"edit"})}><b>剪辑</b><span>继续编辑作品</span></button>
                <button class="stat" onClick=${()=>onGo({ws:"deliver"})}><b>发布</b><span>做封面、下载平台包</span></button>
            </section>
            ${items.length > 0 && html`<section class="hub-section" aria-label="需要你处理">
                <h2>需要你处理</h2>
                <div class="inbox">${items.map((item, i) => html`<div key=${i} class=${`inbox-item ${item.tone}`}>
                    <span class=${`dot ${item.tone === "bad" ? "bad" : item.tone === "info" ? "" : "warn"}`}></span>
                    <div><strong>${item.title}</strong><p>${item.detail}</p></div>
                    ${item.go && html`<button class="btn ghost" type="button" onClick=${() => onGo(item.go)}>${item.action}</button>`}
                </div>`)}</div>
            </section>`}
            <${CreationFunnel} key=${project} project=${project} />
            `}
        </div>
    </main>`;
}

// A workspace that needs a project says so and offers the two ways in, instead of a spinner that never ends.
export function NoProject({area, onNew, onOpen}) {
    return html`<div class="no-project" role="region" aria-label=${`${area}：尚未打开项目`}>
        <div class="first-run">
            <strong>${area}需要先打开一个项目</strong>
            <p>项目把本机录像、分析结果和作品放在一起。新建项目会导入录像；已有项目可以直接打开继续。</p>
            <div class="cap-actions"><button type="button" class="btn" onClick=${onNew}>新建项目</button>
                <button type="button" class="btn ghost" onClick=${onOpen}>打开已有项目</button></div>
        </div>
    </div>`;
}

export function CommandPalette({project, onClose, onGo}) {
    const [query, setQuery] = useState("");
    const [index, setIndex] = useState(0);
    const input = useRef(null);
    useEffect(() => { input.current?.focus(); }, []);
    const route = routeText(query);
    const [info, setInfo] = useState(null);
    const entries = useMemo(() => {
        const text = query.trim(), q = text.toLowerCase();
        const exact = cap => [cap.id, cap.name, ...(cap.related || [])].some(v => v.toLowerCase() === q);
        const caps = CAPABILITIES.filter(cap => cap.go && cap.go.href !== "/acceptance" && matches(cap, query))
            .sort((a, b) => Number(exact(b)) - Number(exact(a))).slice(0, 12)
            .map(cap => ({key: cap.id, title: cap.name, hint: cap.needs || cap.stage, go: cap.go, cap}));
        const dialogue = text.match(/^找对白[：: ]*(.*)$/);
        if (dialogue) return [{key: "dialogue", title: "在素材中查找对白", hint: "只查询已存转录",
            go: {ws: "assets", search: "dialogue", text: dialogue[1], focus: "[aria-label='搜索片段']"}}, ...caps];
        if (!route) return caps;
        const local = {key: "assist", title: "预览本机剪辑指令", hint: route.kind === "preview" ? route.label : "在当前方案中核对能否执行 · 免费",
            go: {ws: "edit", mode: "local", focus: "[aria-label='一句话修改镜头']", text, target: "assistant"}};
        const search = {key: "search", title: "按内容找片段", hint: "本机找片 · 填入后再搜索",
            go: {ws: "assets", search: "sentence", focus: "[aria-label='搜索片段']", text}};
        const ai = {key: "ai", title: "填入 AI 创作对话", hint: "仅填入 · 提交对话可能收费",
            go: {ws: "edit", mode: "ai", focus: "[aria-label='创作对话需求']", text, target: "reasoning"}};
        const actions = route.kind === "search" ? [search, local, ai] : [local, search, ai];
        const lookup = caps.some(({cap}) => exact(cap) || cap.name.toLowerCase().includes(q));
        return lookup ? [...caps, ...actions] : [...actions, ...caps];
    }, [query]);
    const choose = entry => {
        if (!entry) return;
        if (!project && entry.go?.text) { setInfo({needsProject: true}); return; }
        onClose(); onGo(entry.go, entry.cap);
    };
    const onKey = event => {
        if (event.isComposing || event.keyCode === 229) return;
        if (event.key === "Escape") { event.preventDefault(); onClose(); }
        else if (event.key === "ArrowDown") { event.preventDefault(); setIndex(i => Math.min(entries.length - 1, i + 1)); }
        else if (event.key === "ArrowUp") { event.preventDefault(); setIndex(i => Math.max(0, i - 1)); }
        else if (event.key === "Enter") { event.preventDefault(); choose(entries[index]); }
    };
    return html`<div class="palette-backdrop" onClick=${e => { if (e.target === e.currentTarget) onClose(); }}>
        <div class="palette" role="dialog" aria-modal="true" aria-label="搜索功能或输入指令">
            <input ref=${input} value=${query} placeholder="搜索功能，或输入一句话：删掉第3个镜头 / 找二段跳接空中攻击"
                aria-label="命令输入" onInput=${e => { setQuery(e.currentTarget.value); setIndex(0); setInfo(null); }} onKeyDown=${onKey} />
            ${info?.needsProject ? html`<div class="palette-route" role="status">请先打开项目，当前文字尚未发送。
                <button class="btn ghost" onClick=${() => { onClose(); onGo({dialog: "open"}); }}>打开已有项目</button>
                <button class="btn ghost" onClick=${() => { onClose(); onGo({dialog: "new"}); }}>新建项目</button></div>`
                : route && html`<div class="palette-route">${entries[index]?.cap ? "打开功能或查看使用条件" : route.kind === "choose" ? route.label : "只填入文字，不自动执行"}</div>`}
            <ul role="listbox">${entries.map((entry, i) => html`<li key=${entry.key}>
                <button type="button" role="option" aria-selected=${i === index} onMouseMove=${event => { if (event.movementX || event.movementY) setIndex(i); }} onClick=${() => choose(entry)}>
                    <span>${entry.title}<small>${entry.hint}</small></span>
                </button></li>`)}</ul>
            <div class="palette-foot"><span><kbd>↑</kbd> <kbd>↓</kbd> 选择</span><span><kbd>Enter</kbd> 打开</span><span><kbd>Esc</kbd> 关闭</span></div>
        </div>
    </div>`;
}

// Hand off only to mounted panels. A missing receiver cannot consume another project's text later.
function sendPrefill(target, text) {
    const event = new CustomEvent("gc:prefill", {cancelable: true, detail: {target, text}});
    return !window.dispatchEvent(event);
}
export function usePrefill(target, apply) {
    const latest = useRef(apply);
    latest.current = apply;
    useLayoutEffect(() => {
        const listener = event => {
            if (event.defaultPrevented || event.detail.target !== target) return;
            if (latest.current(event.detail.text) !== false) event.preventDefault();
        };
        window.addEventListener("gc:prefill", listener);
        return () => window.removeEventListener("gc:prefill", listener);
    }, [target]);
}

function focusTarget(root, selector) {
    const found = [...root.querySelectorAll(selector)].find(el => !el.closest("[hidden]"));
    if (!found) return false;
    for (let el = found; el && el !== root; el = el.parentElement) {
        if (el.tagName === "DETAILS") el.open = true;
    }
    if (!found.getClientRects().length || found.matches(":disabled")) return false;
    const controls = "input, select, textarea, button, a, summary, [tabindex]";
    const control = found.matches(controls) ? found : [...found.querySelectorAll(controls)]
        .find(el => el.getClientRects().length && !el.matches(":disabled"));
    found.scrollIntoView({block: "center"});
    if (!control) found.tabIndex = -1;
    (control || found).focus({preventScroll: true});
    found.animate?.([{boxShadow: "0 0 0 3px rgba(139,124,255,.75)"}, {boxShadow: "0 0 0 3px transparent"}], {duration: 1400});
    return true;
}

function samePlan(a, b) {
    return !!a?.id && !!a.planId && ["project", "workId", "id", "planId"].every(k => a[k] === b?.[k]);
}

export function useHubNavigation(project, workspace, editorLocation) {
    const [hint, setHint] = useState("");
    useLayoutEffect(() => setHint(""), [workspace, project]);
    useEffect(() => {
        if (!hint) return;
        const timeout = setTimeout(() => setHint(""), 8000);
        return () => clearTimeout(timeout);
    }, [hint]);
    const [request, setRequest] = useState(null);
    const [draft, setDraft] = useState(null);
    const navigate = target => {
        setHint("");
        if (target.target) setDraft(null);
        setRequest({...target, project, origin: editorLocation.current});
    };
    useLayoutEffect(() => { setDraft(null); setRequest(null); }, [project]);
    useLayoutEffect(() => {
        if (!request) return;
        if (project !== request.project || workspace !== request.ws) { setRequest(null); return; }
        const root = document.querySelector(`[data-workspace="${workspace}"]:not([hidden])`);
        let timer, attempts = 0, prepared = false;
        const attempt = () => {
            const retry = () => {
                if (++attempts < 20) { timer = setTimeout(attempt, 80); return; }
                if (request.target) setDraft({...request, problem: "当前模式暂不可用，请先处理预览或选择可编辑的方案。"});
                else {
                    setHint(request.needs || "当前内容尚未就绪，请先选择录像或方案。");
                    if (request.fallback && focusTarget(root, request.fallback)) return setRequest(null);
                    if (request.focus === ".campaign-notes") focusTarget(root, "[aria-label='类型']");
                    else if (workspace === "deliver") focusTarget(root, "[aria-label='成片列表']");
                    else if (workspace === "edit") focusTarget(root, "[aria-label='一句话需求']");
                }
                setRequest(null);
            };
            if (request.target && !samePlan(request.origin, editorLocation.current)) {
                setDraft(request); setRequest(null); return;
            }
            if (!prepared) {
                if (request.search && !sendPrefill("search", request)) return retry();
                if (request.tab && !sendPrefill("inspector", request.tab)) return retry();
                if (request.mode && !sendPrefill("mode", request.mode)) return retry();
                prepared = true;
                timer = setTimeout(attempt, 0); return;
            }
            if (!focusTarget(root, request.focus)) return retry();
            if (request.target && !sendPrefill(request.target, request.text)) return retry();
            setHint(request.tip || "");
            setRequest(null);
        };
        if (root) attempt();
        return () => clearTimeout(timer);
    }, [request, project, workspace]);
    const notice = draft?.project === project && workspace === "edit" && html`
        <div class="hub-draft" role="status">
            <span>待填入${draft.mode === "ai" ? " AI 对话" : "本机指令"} · ${draft.problem || "打开可编辑方案后，再确认填入。"}${draft.mode === "ai" ? "手动方案仅支持本机指令。" : ""}</span>
            <strong>${draft.text}</strong>
            <button class="btn ghost" onClick=${() => editorLocation.current?.planId ? navigate(draft) : setDraft({...draft, problem: "还没选择方案。请从左侧打开或生成一个方案。"})}>填入当前方案</button>
            <button class="btn ghost" onClick=${() => setDraft(null)}>取消预填</button>
        </div>`;
    return {navigate, notice, hint};
}
