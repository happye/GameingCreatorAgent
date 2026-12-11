// Studio hub: one place that lists every capability with a working entry, what waits for the user,
// and a Ctrl+K palette that routes a sentence to the cheapest existing path (rule → search → AI).
// Nothing here calls a model or writes project data; it only navigates to existing panels.
import {h} from "../vendor/preact.module.js";
import {useEffect, useMemo, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api} from "./api.js";

const html = htm.bind(h);

export const STAGES = ["素材准备", "理解与检索", "创作规划", "剪辑制作", "声音与字幕", "发布分发", "质量与验收", "账户与团队"];

// status: delivered (feature_list delivery_status) | ready (working module, not a product feature) | partial | cli (only the command line today; Codex plan UI-C*).
// go: {ws, focus, dialog, href, panel, text}. needs: what must be open first.
export const CAPABILITIES = [
    {id: "P001", stage: "素材准备", name: "导入本地录像", summary: "Windows 原生选片，多选导入 MP4/MKV/WebM，原片留在本机。", status: "delivered", go: {dialog: "import"}},
    {id: "P007", stage: "素材准备", name: "导入记录与续跑", summary: "查看批量准备进度，停止后按原任务继续。", status: "delivered", go: {dialog: "history"}},
    {id: "P011", stage: "素材准备", name: "编辑代理", summary: "为长录像批量生成轻量代理，预览更流畅。", status: "delivered", go: {ws: "assets", focus: ".proxy-batch-tools"}, also: {href: "/proxy-space", label: "代理空间"}},
    {id: "P010", stage: "素材准备", name: "镜头切换与黑场", summary: "本机检测原片的切换点和黑场，标在时间轴上。", status: "delivered", go: {ws: "assets", focus: ".shot-detect"}, needs: "先在素材箱选中一段录像"},
    {id: "M-RM", stage: "素材准备", name: "移除与恢复素材", summary: "从项目列表移除录像，原文件和分析保留，可随时恢复。", status: "ready", go: {ws: "assets", focus: ".recordings-list"}},
    {id: "C-INV", stage: "素材准备", name: "素材盘点与共用画面", summary: "盘点本机录像并发现多段录像共用的画面。", status: "cli", cli: "gamingcreator inventory-sources", plan: "UI-C3"},
    {id: "P003", stage: "理解与检索", name: "分析素材（视觉模型）", summary: "抽帧核对费用、明确确认后发送；进度、账本和失败接续都可查看。", status: "delivered", go: {dialog: "analysis"}, needs: "先选中录像"},
    {id: "P008", stage: "理解与检索", name: "批量分析与复用", summary: "一次勾选多段，逐条确认；已有分析窗口本机复用，不重复付费。", status: "partial", go: {dialog: "batch"}},
    {id: "P012", stage: "理解与检索", name: "本地语音识别", summary: "本机 ASR 生成逐字稿，可按台词回看和入篮。", status: "delivered", go: {dialog: "analysis"}, needs: "先选中录像"},
    {id: "P009", stage: "理解与检索", name: "画面文字（OCR）", summary: "本机识别画面里的文字，按文字定位镜头。", status: "delivered", go: {ws: "assets", focus: ".frame-text button"}},
    {id: "P013", stage: "理解与检索", name: "语义时间线", summary: "按事件浏览整段录像，J/L 跳段，B 入篮。", status: "delivered", go: {ws: "assets", focus: "[aria-label='时间轴']"}, needs: "需要已分析的录像"},
    {id: "P014", stage: "理解与检索", name: "一句话找片段", summary: "关键词或一句话，在当前或全部录像里混合检索。", status: "delivered", go: {ws: "assets", focus: "[aria-label='搜索片段']"}},
    {id: "P017", stage: "理解与检索", name: "细节条件核对", summary: "按人物、持有物、动作前后关系核对已存证据。", status: "partial", go: {ws: "assets", focus: "[aria-label='搜索方式']"}},
    {id: "P016", stage: "理解与检索", name: "多帧动作与证据", summary: "检查器里看采样帧、证据时刻和事件描述。", status: "partial", go: {ws: "assets", focus: "[aria-label='检查器']"}, needs: "先在时间轴选中片段"},
    {id: "P024", stage: "理解与检索", name: "素材缺口", summary: "按项目列出缺少的玩法或主题，一键去找或补拍。", status: "partial", go: {ws: "assets", focus: ".gap-find, .media-bin-tools details"}},
    {id: "P018", stage: "理解与检索", name: "游戏知识库", summary: "导入 Wiki、补丁说明、截图或 PDF，起草旁白时引用。", status: "partial", go: {ws: "edit", focus: ".knowledge-panel"}, needs: "打开一个方案后在检查器「声音」页"},
    {id: "C-STAT", stage: "理解与检索", name: "静态画面观察", summary: "单帧观察的准备、发送、续跑和检索。", status: "cli", cli: "gamingcreator prepare-static-observation-generation", plan: "UI-C2"},
    {id: "P019", stage: "创作规划", name: "一句话需求", summary: "一句话转成类型、时长、平台和受众，可再细调。", status: "partial", go: {ws: "edit", focus: "[aria-label='需求与方案']"}},
    {id: "P043", stage: "创作规划", name: "七种创作模式", summary: "玩法展示、活动投稿、攻略、解说、实况精剪、高光、广告。", status: "partial", go: {ws: "edit", focus: "[aria-label='类型']"}},
    {id: "P021", stage: "创作规划", name: "多套方案对比", summary: "生成 1–3 套结构，最多四窗并排预览后再选用。", status: "partial", go: {ws: "edit", focus: "[aria-label='需求与方案']"}},
    {id: "P-DYN", stage: "创作规划", name: "AI 动态策划", summary: "长素材先在本机筛候选，再由 AI 安排主题，预算内自动。", status: "partial", go: {ws: "edit", focus: "[aria-label='AI动态策划']"}},
    {id: "P020", stage: "创作规划", name: "活动规则", summary: "登记活动规则备忘并检查投稿条件。", status: "partial", go: {ws: "edit", focus: ".rules-result, [aria-label='需求与方案']"}, also: {href: "/creation", label: "旧版规则解析"}},
    {id: "M-MAN", stage: "创作规划", name: "手动选段直接剪辑", summary: "不分析也能标入出点、排序后直接出片。", status: "ready", go: {ws: "assets", focus: "#manual-selection, [aria-controls='manual-selection']"}, needs: "先选中录像"},
    {id: "F008", stage: "创作规划", name: "片段篮", summary: "把搜到或选中的片段放进篮里，只用篮里的片段生成方案。", status: "delivered", go: {ws: "assets", focus: ".basket"}},
    {id: "P027", stage: "剪辑制作", name: "镜头编辑", summary: "裁剪、换镜、调速、转场，拖动时间轴，随时撤销。", status: "partial", go: {ws: "edit", focus: "[aria-label='镜头编辑']"}, needs: "打开一个方案或剪辑版本"},
    {id: "P041", stage: "剪辑制作", name: "一句话改时间线", summary: "「删掉第3个镜头」「前5秒太慢」，本机规则免费执行。", status: "partial", go: {ws: "edit", focus: "[aria-label='一句话修改镜头']"}, needs: "打开一个方案"},
    {id: "P-AI", stage: "剪辑制作", name: "AI 换镜、插入与组合剪辑", summary: "按描述换镜或插入片段，预算内自动，应用前可预览。", status: "partial", go: {ws: "edit", focus: "[aria-label='创作助手模式']"}, needs: "打开一个方案"},
    {id: "P028", stage: "剪辑制作", name: "导出成片 MP4", summary: "FFmpeg 本机渲染，带字幕、旁白和配乐。", status: "partial", go: {ws: "edit", focus: "[aria-label='导出状态']"}, needs: "打开一个方案"},
    {id: "P033", stage: "剪辑制作", name: "专业剪辑软件交接", summary: "导出 FCPXML/OTIO 时间线，给 PR/达芬奇继续剪。", status: "partial", go: {ws: "edit", focus: "[aria-label='时间线下载状态']"}, needs: "打开一个方案"},
    {id: "M-VER", stage: "剪辑制作", name: "版本与草稿", summary: "保存版本、切页和刷新后恢复草稿。", status: "ready", go: {ws: "edit", focus: "[aria-label='版本保存状态']"}, needs: "打开一个方案"},
    {id: "P025", stage: "声音与字幕", name: "解说稿", summary: "AI 起草或导入 TXT/MD/DOCX/PDF 稿件，按段确认。", status: "partial", go: {ws: "edit", focus: "[aria-label='旁白稿']"}, needs: "打开一个方案"},
    {id: "P026", stage: "声音与字幕", name: "本机配音", summary: "免费本机声音合成，按镜头旁白可单独改。", status: "partial", go: {ws: "edit", focus: "[aria-label='待合成声音'], [aria-label='选中镜头旁白']"}, needs: "打开一个方案"},
    {id: "P029", stage: "声音与字幕", name: "字幕", summary: "按旁白生成字幕，单条修改并预览。", status: "partial", go: {ws: "edit", focus: "[aria-label='字幕预览']"}, needs: "打开一个方案"},
    {id: "P030", stage: "声音与字幕", name: "配乐与节拍", summary: "选本机音乐，按节拍对齐剪辑点。", status: "partial", go: {ws: "edit", focus: "[aria-label='选择本机音乐']"}, needs: "打开一个方案"},
    {id: "P031", stage: "发布分发", name: "封面、标题与文案", summary: "挑封面帧，AI 起草标题简介标签，预算内自动。", status: "partial", go: {ws: "deliver", focus: "[aria-label='发布信息']"}, needs: "先有一条成片"},
    {id: "P034", stage: "发布分发", name: "多平台规格与派生版本", summary: "B站、抖音、快手、小红书，一稿多平台按规格派生。", status: "partial", go: {ws: "deliver", focus: "[aria-label='平台包']"}, needs: "先有一条成片"},
    {id: "P036", stage: "发布分发", name: "发布包与投稿前检查", summary: "七项 ZIP 包，校验后下载或保存到本机导出目录。", status: "partial", go: {ws: "deliver", focus: "[aria-label='平台包状态'], [aria-label='平台包']"}, needs: "先有一条成片"},
    {id: "P042", stage: "发布分发", name: "发布成效反馈", summary: "登记播放与点击数据，下一次策划可引用。", status: "partial", go: {ws: "deliver", focus: ".publication-feedback"}, needs: "先有发布包"},
    {id: "P038", stage: "发布分发", name: "审核与模拟发布", summary: "团队审核流与沙箱发布；真实平台发布需单独授权。", status: "partial", go: {ws: "deliver", focus: "[aria-label='发布包审核']"}},
    {id: "P015", stage: "质量与验收", name: "十槽检索验收", summary: "冻结查询、人工标注，核对前 10 名可用率。", status: "partial", go: {href: "/acceptance"}},
    {id: "M-TEN", stage: "质量与验收", name: "回看前 10 名", summary: "日常搜索结果按固定十槽回看并导出人工判断。", status: "partial", go: {ws: "assets", focus: ".search-review, [aria-label='搜索片段']"}},
    {id: "M-COST", stage: "质量与验收", name: "分析费用记录", summary: "每次付费分析的报价、实际费用和未知费用。", status: "ready", go: {dialog: "analysis"}, needs: "先选中录像"},
    {id: "C-READY", stage: "质量与验收", name: "验收就绪与覆盖报告", summary: "关联分析后读取验收就绪汇总；覆盖缺口在素材页。", status: "partial", go: {href: "/acceptance"}, also: {cli: "gamingcreator acceptance-readiness"}},
    {id: "P050", stage: "账户与团队", name: "套餐与用量", summary: "本机用量、套餐功能和水印。", status: "partial", go: {panel: "usage"}},
    {id: "P051", stage: "账户与团队", name: "团队与品牌模板", summary: "成员、角色、品牌文案和配乐库。", status: "partial", go: {ws: "deliver", focus: "[aria-label='团队与品牌']"}},
    {id: "P039", stage: "账户与团队", name: "Windows 便携版", summary: "构建便携包，干净机器安装后启动工作台。", status: "cli", cli: "scripts/build-app.ps1", plan: "J3"},
];

const STATUS_LABEL = {delivered: ["已交付", "ok"], ready: ["可用", "ok"], partial: ["可用 · 待验收", "warn"], cli: ["仅命令行", "bad"]};

// Route preview for free text, mirroring the runtime's order: rules first, then local search, then AI.
const RULE = /(第\s*[\d一二两三四五六七八九十]+\s*(个|段)?(镜头|片段)?|最后一(个|段)|整体|全部镜头|所有镜头|前\s*[\d一二两三]+\s*秒|开头|结尾|片尾|片头).*(删|去掉|剪|慢|快|加速|减速|倍速|移|挪|放到|交换|对调|缩短|转场|淡化|原速)|(去掉|加上?)(交叉)?(淡化|转场)/;
const SEARCH = /(找|搜|哪里|哪段|片段|画面|镜头里|出现|打出|释放)/;
export function routeText(text) {
    const value = text.trim();
    if (!value) return null;
    if (RULE.test(value)) return {kind: "rule", label: "本机规则 · 免费 · 不调用模型", target: "assistant"};
    if (SEARCH.test(value)) return {kind: "search", label: "本机检索 · 免费", target: "search"};
    return {kind: "ai", label: "AI 创作助手 · 预算内自动，超出会先问你", target: "assistant"};
}

function matches(cap, query) {
    const q = query.trim().toLowerCase();
    return !q || [cap.name, cap.summary, cap.stage, cap.id].some(v => v.toLowerCase().includes(q));
}

function CapabilityCard({cap, onGo}) {
    const [label, tone] = STATUS_LABEL[cap.status];
    return html`<article class="cap" data-capability=${cap.id}>
        <div class="cap-head"><strong>${cap.name}</strong><span class=${`badge ${tone}`}>${label}</span></div>
        <p>${cap.summary}${cap.needs ? html`<br /><small>前提：${cap.needs}</small>` : null}</p>
        <div class="cap-actions">
            ${cap.go && html`<button class="btn ghost" type="button" onClick=${() => onGo(cap.go, cap)}>打开</button>`}
            ${cap.also?.href && html`<a class="link" href=${cap.also.href}>${cap.also.label}</a>`}
            ${(cap.cli || cap.also?.cli) && html`<code class="cap-cli" title="命令行入口">${cap.cli || cap.also.cli}</code>`}
            ${cap.plan && html`<span class="cap-id">接入计划 ${cap.plan}</span>`}
            <span class="cap-id" style=${{marginLeft: "auto"}}>${cap.id}</span>
        </div>
    </article>`;
}

// What waits for the user, derived only from data the shell already loaded.
export function attentionItems({project, runs, works, jobStatus}) {
    if (!project) return [{tone: "info", title: "还没有打开项目", detail: "新建项目并导入本机录像，或打开已有项目。", go: {dialog: "new"}, action: "新建项目"}];
    const items = [];
    for (const run of runs.filter(r => r.status === "failed")) {
        items.push({tone: "bad", title: `分析未完成：${run.sourceName || run.id.slice(0, 8)}`, detail: "已保存的窗口和账本保留；可查看接续报价，确认后才会再发送。", go: {dialog: "analysis", run}, action: "查看接续"});
    }
    const unanalyzed = runs.filter(r => r.preparedPreview && !r.completedEligible && r.status !== "failed");
    if (unanalyzed.length) items.push({tone: "info", title: `${unanalyzed.length} 段录像还没分析`, detail: "可以直接手动选段剪辑；需要按内容搜索时，批量确认费用后分析。", go: {dialog: "batch"}, action: "批量分析"});
    for (const job of works.filter(j => ["failed", "interrupted", "cancelled"].includes(j.status)).slice(0, 6)) {
        items.push({tone: job.status === "failed" ? "bad" : "warn", title: `${job.name || "作品任务"}：${jobStatus(job.status)}`, detail: job.error?.message || "原记录保留，可重新打开后继续。", go: {ws: ["publication", "package"].includes(job.kind) ? "deliver" : "edit"}, action: "去处理"});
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
    const steps = [["方案生成", data?.plansGenerated], ["选用", funnel.chosen], ["导出", funnel.rendered], ["发布包", funnel.packaged], ["已发布", funnel.published]];
    return html`<section class="hub-section" aria-label="创作漏斗">
        <h2>创作漏斗 <small>来自本机已保存的创作记录</small></h2>
        ${error ? html`<p class="hint">创作漏斗暂时读取不了：${error}</p>` : !data ? html`<p class="hint">正在读取…</p>` : html`
            <div class="hub-stats" style=${{gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))"}}>
                ${steps.map(([label, value]) => html`<div class="stat" key=${label}><b>${count(value)}</b><span>${label}</span></div>`)}
            </div>
            <p class="hint">推荐采纳 ${count(data.recommendationAdopted)}/${count(data.recommendationOffered)} · 平均修改次数 ${data.averageRevisions ?? "—"}</p>`}
    </section>`;
}

export function HubWorkspace({project, projectName, runs, works, jobStatus, onGo}) {
    const [query, setQuery] = useState("");
    const [stage, setStage] = useState("");
    const items = attentionItems({project, runs, works, jobStatus});
    const analyzed = runs.filter(r => r.completedEligible).length;
    const shown = CAPABILITIES.filter(cap => matches(cap, query) && (!stage || cap.stage === stage));
    const cliOnly = CAPABILITIES.filter(cap => cap.status === "cli").length;
    return html`<main class="hub" aria-label="总览">
        <div class="hub-inner">
            <header class="hub-hero">
                <div><h1>${projectName || "Gaming Creator 工作台"}</h1>
                    <p>从本机录像到可发布成片：先处理下面需要你的事项，或在「全部功能」里直接打开任何一项。按 <kbd>Ctrl</kbd> <kbd>K</kbd> 可随时搜索功能或输入一句话指令。</p></div>
                <input class="input hub-search" type="search" placeholder="搜索功能，例如：字幕、发布包、缺口" aria-label="搜索功能"
                    value=${query} onInput=${e => setQuery(e.currentTarget.value)} />
            </header>
            <section class="hub-stats" aria-label="项目概况">
                <div class="stat"><b>${runs.length}</b><span>录像 · ${analyzed} 段已分析</span></div>
                <div class="stat"><b>${works.filter(j => j.status === "completed").length}</b><span>已完成的作品任务</span></div>
                <div class=${`stat${items.length ? " attention" : ""}`}><b>${items.length}</b><span>需要你处理</span></div>
                <div class="stat"><b>${CAPABILITIES.length - cliOnly}/${CAPABILITIES.length}</b><span>功能已在工作台可点开</span></div>
            </section>
            <section class="hub-section" aria-label="需要你处理">
                <h2>需要你处理 <small>只列出等你决定或可以继续的事</small></h2>
                ${items.length ? html`<div class="inbox">${items.map((item, i) => html`<div key=${i} class=${`inbox-item ${item.tone}`}>
                    <span class=${`dot ${item.tone === "bad" ? "bad" : item.tone === "info" ? "" : "warn"}`}></span>
                    <div><strong>${item.title}</strong><p>${item.detail}</p></div>
                    <button class="btn ghost" type="button" onClick=${() => onGo(item.go)}>${item.action}</button>
                </div>`)}</div>` : html`<p class="inbox-empty">没有需要你处理的事项。</p>`}
            </section>
            ${project ? html`<${CreationFunnel} key=${project} project=${project} />` : null}
            <section class="hub-section" aria-label="全部功能">
                <h2>全部功能 <small>${shown.length} 项</small></h2>
                <div class="tabs" role="tablist" aria-label="按阶段筛选" style=${{marginBottom: "12px", width: "max-content", maxWidth: "100%", overflowX: "auto"}}>
                    <button role="tab" aria-selected=${!stage} onClick=${() => setStage("")}>全部</button>
                    ${STAGES.map(name => html`<button role="tab" aria-selected=${stage === name} onClick=${() => setStage(name)}>${name}</button>`)}
                </div>
                ${STAGES.filter(name => !stage || name === stage).map(name => {
                    const caps = shown.filter(cap => cap.stage === name);
                    return caps.length ? html`<div key=${name} style=${{marginBottom: "20px"}}>
                        <div class="section-label" style=${{paddingInline: 0}}>${name}</div>
                        <div class="cap-grid">${caps.map(cap => html`<${CapabilityCard} key=${cap.id} cap=${cap} onGo=${onGo} />`)}</div>
                    </div>` : null;
                })}
                ${!shown.length && html`<p class="inbox-empty">没有匹配「${query}」的功能。可以按 Ctrl K 把这句话交给创作助手。</p>`}
            </section>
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

export function CommandPalette({onClose, onGo}) {
    const [query, setQuery] = useState("");
    const [index, setIndex] = useState(0);
    const input = useRef(null);
    useEffect(() => { input.current?.focus(); }, []);
    const route = routeText(query);
    const entries = useMemo(() => {
        const text = query.trim();
        const caps = CAPABILITIES.filter(cap => matches(cap, query)).slice(0, 12)
            .map(cap => ({key: cap.id, title: cap.name, hint: `${cap.stage} · ${STATUS_LABEL[cap.status][0]}`, go: cap.go || {}, cap}));
        const sentences = [];
        if (route) {
            if (route.target === "assistant") sentences.push({key: "assist", title: `交给剪辑助手：${text}`, hint: route.label,
                go: {ws: "edit", focus: route.kind === "ai" ? "[aria-label='创作对话需求'], [aria-label='一句话修改镜头']" : "[aria-label='一句话修改镜头']",
                    text, target: route.kind === "ai" ? "assistant-ai" : "assistant", needs: "打开一个方案后可用"}});
            sentences.push({key: "search", title: `按内容找片段：${text}`, hint: "本机检索 · 免费", go: {ws: "assets", focus: "[aria-label='搜索片段']", text, target: "search"}});
        }
        // A short word that names a feature ("字幕") is a lookup; a sentence or a rule command goes to the assistant first.
        const lookup = route?.kind === "ai" && text.length <= 6 && caps.some(entry => entry.cap.name.includes(text));
        return lookup ? [...caps, ...sentences] : [...sentences, ...caps];
    }, [query]);
    const choose = entry => { if (entry) { onClose(); onGo(entry.go, entry.cap); } };
    const onKey = event => {
        if (event.key === "Escape") { event.preventDefault(); onClose(); }
        else if (event.key === "ArrowDown") { event.preventDefault(); setIndex(i => Math.min(entries.length - 1, i + 1)); }
        else if (event.key === "ArrowUp") { event.preventDefault(); setIndex(i => Math.max(0, i - 1)); }
        else if (event.key === "Enter") { event.preventDefault(); choose(entries[index]); }
    };
    return html`<div class="palette-backdrop" onClick=${e => { if (e.target === e.currentTarget) onClose(); }}>
        <div class="palette" role="dialog" aria-modal="true" aria-label="搜索功能或输入指令">
            <input ref=${input} value=${query} placeholder="搜索功能，或输入一句话：删掉第3个镜头 / 找二段跳接空中攻击"
                aria-label="命令输入" onInput=${e => { setQuery(e.currentTarget.value); setIndex(0); }} onKeyDown=${onKey} />
            ${route && html`<div class="palette-route"><span class=${`badge ${route.kind === "ai" ? "warn" : "ok"}`}>路由</span>${route.label}</div>`}
            <ul role="listbox">${entries.map((entry, i) => html`<li key=${entry.key}>
                <button type="button" role="option" aria-selected=${i === index} onMouseEnter=${() => setIndex(i)} onClick=${() => choose(entry)}>
                    <span>${entry.title}<small>${entry.hint}</small></span>${entry.cap?.status === "cli" ? html`<span class="badge bad">仅命令行</span>` : null}
                </button></li>`)}</ul>
            <div class="palette-foot"><span><kbd>↑</kbd> <kbd>↓</kbd> 选择</span><span><kbd>Enter</kbd> 打开</span><span><kbd>Esc</kbd> 关闭</span></div>
        </div>
    </div>`;
}

// Focus the first matching element once its workspace is visible; flash it so the eye lands there.
export function focusTarget(selector, attempts = 20) {
    const found = selector && [...document.querySelectorAll(selector)].find(el => el.offsetParent !== null || el.getClientRects().length);
    if (!found) {
        if (attempts > 0) setTimeout(() => focusTarget(selector, attempts - 1), 80);
        return false;
    }
    found.scrollIntoView({block: "center", behavior: "smooth"});
    const focusable = found.matches("input, select, textarea, button, a, [tabindex]") ? found : found.querySelector("input, select, textarea, button, a, [tabindex]");
    focusable?.focus({preventScroll: true});
    found.animate?.([{boxShadow: "0 0 0 3px rgba(139,124,255,.75)"}, {boxShadow: "0 0 0 3px rgba(139,124,255,0)"}], {duration: 1400, easing: "ease-out"});
    return true;
}

// Hand text from the palette to a panel that may mount later (the edit dock needs an open plan).
let pendingPrefill = null;
export function sendPrefill(target, text) {
    pendingPrefill = {target, text, at: Date.now()};
    window.dispatchEvent(new CustomEvent("gc:prefill", {detail: pendingPrefill}));
}
export function usePrefill(target, apply) {
    const latest = useRef(apply);
    latest.current = apply;
    useEffect(() => {
        const take = detail => {
            if (detail?.target !== target || Date.now() - detail.at > 15000) return;
            pendingPrefill = null;
            latest.current(detail.text);
        };
        take(pendingPrefill);
        const listener = event => take(event.detail);
        window.addEventListener("gc:prefill", listener);
        return () => window.removeEventListener("gc:prefill", listener);
    }, [target]);
}
