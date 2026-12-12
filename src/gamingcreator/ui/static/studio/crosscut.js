import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {recordingRuns} from "./recordings.js";
import {ProjectDialog} from "./media-preparation.js";
import {useManualPlan} from "./manual-selection.js";

const html = htm.bind(h);
const example = "把攻击和采集交叉剪辑，第二段短2秒";
const seconds = us => (us / 1e6).toFixed(3);

function parseRequest(text) {
    if (/旁白|锁定|保留|字幕|配乐/.test(text)) throw Error("新建试剪无法保留已有旁白或锁定内容，请回原作品编辑。");
    if (/最后|首次|第一次|唯一|全部/.test(text)) throw Error("已有描述无法证明事件的先后或完整性，请去掉范围限定后核对候选。");
    const match = /^把([^，。和、]{1,24})和([^，。和、]{1,24})交叉剪(?:辑|在一起)?(?:，第[二2]段短([12一二两])秒)?[。！]?$/.exec(
        text.replace(/\s/g, "").replaceAll(",", "，"));
    if (!match) throw Error("请按示例写两个画面关键词，第二段可缩短 1 或 2 秒。");
    const terms = match.slice(1, 3).map(term => term.replace(/^[「“]|[」”]$/g, ""));
    if (terms.some(term => !term)) throw Error("请写出两个画面关键词。");
    const trim = match[3] ? ("1一".includes(match[3]) ? 1 : 2) : 0;
    return {terms, trim};
}

function candidate(project, run, view, term, duration, previous) {
    if (!client.matchesInspection(view, project, run)) throw Error("录像已变化，请刷新素材后重试。");
    const frames = new Map(view.evidence.filter(e => e.kind === "image").map(e => [e.id, e]));
    const min = run.sourceClock?.videoStartUs ?? 0;
    const max = Math.min(run.durationUs, run.sourceClock?.videoEndUs ?? run.durationUs);
    for (const event of view.timeline) {
        const fact = [...(event.displayFacts || event.observableFacts || []), ...(event.mechanicTags || [])]
            .find(line => line.toLowerCase().includes(term.toLowerCase()));
        if (!fact || !event.eventId || !Number.isSafeInteger(event.startUs) || !Number.isSafeInteger(event.endUs)
            || event.startUs < min || event.endUs > max || event.startUs >= event.endUs || duration > max - min) continue;
        const center = Math.floor((event.startUs + event.endUs) / 2);
        const startUs = Math.min(max - duration, Math.max(min, center - duration / 2));
        const endUs = startUs + duration;
        if (previous && (event.eventId === previous.eventId || startUs < previous.clip.endUs)) continue;
        const frame = event.evidenceIds?.map(id => frames.get(id)).find(row => row
            && Number.isSafeInteger(row.startUs) && row.startUs >= Math.max(startUs, event.startUs)
            && row.startUs <= event.endUs && row.startUs < endUs);
        if (!frame) continue;
        const clip = {runId: run.id, sourceSha256: run.sourceSha256, startUs, endUs};
        return {clip, fact, term, name: run.sourceName, eventId: event.eventId,
            thumb: client.evidenceUrl(project, run.id, frame.id), frameUs: frame.startUs};
    }
    return null;
}

async function verifyFrame(row, signal) {
    const response = await fetch(row.thumb, {signal});
    if (!response.ok) throw Error("采样帧不可用，请在素材页核对录像。");
    const frame = await createImageBitmap(await response.blob());
    frame.close();
    signal.throwIfAborted();
}

async function findShots(project, pair, text, signal, update) {
    const {terms, trim} = parseRequest(text);
    const views = [];
    const shots = [];
    for (const i of [0, 1, 0]) {
        const run = pair[i];
        update(shots, `正在查找第 ${shots.length + 1} 镜 · ${terms[i]}`);
        views[i] ??= await client.inspect(project, run.id, signal);
        signal.throwIfAborted();
        const duration = (i ? 3 - trim : 3) * 1e6;
        const shot = candidate(project, run, views[i], terms[i], duration, i ? null : shots[0]);
        if (!shot) throw Error(`录像 ${i ? "B" : "A"} 缺少${shots.length === 2 ? "另一段不重叠的" : ""}「${terms[i]}」画面或采样证据。请更换录像或关键词。`);
        await verifyFrame(shot, signal);
        shots.push(shot);
    }
    update(shots, `A → B → A · 共 ${9 - trim} 秒。${trim ? `第二镜从 3 秒缩短至 ${3 - trim} 秒。` : ""}请回看候选，确认画面含义。`);
}

function ShotList({shots, review, disabled}) {
    return html`<ol>${shots.map(({clip, fact, term, name, thumb, frameUs}, i) => html`
        <li data-crosscut-shot=${i + 1}>
            <strong>${name} · ${seconds(clip.startUs)}–${seconds(clip.endUs)} 秒</strong>
            <div class="actions-row">
                <img src=${thumb} width="100" alt=${`${seconds(frameUs)} 秒采样帧`} />
                <button class="btn ghost" disabled=${disabled} onClick=${() => review(shots[i])}>回看第 ${i + 1} 镜</button>
            </div>
            <p class="hint">${term} · ${fact}</p>
        </li>`)}</ol>`;
}

export function Crosscut({project, game, runs, onShow, onOpen}) {
    const sources = recordingRuns(runs);
    const scope = JSON.stringify(sources.map(r => [r.id, r.sourceSha256, r.durationUs]));
    return html`<${Trial} key=${scope} project=${project} game=${game} sources=${sources} onShow=${onShow} onOpen=${onOpen} />`;
}

function Trial({project, game, sources, onShow, onOpen}) {
    const [open, setOpen] = useState(false);
    const [ids, setIds] = useState(sources.slice(0, 2).map(r => r.id));
    const [text, setText] = useState("");
    const [shots, setShots] = useState([]);
    const [status, setStatus] = useState("");
    const [busy, setBusy] = useState(false);
    const active = useRef(null);
    const plan = useManualPlan(project, game, shots.map(s => s.clip), job => { setOpen(false); onOpen(job); });
    useLayoutEffect(() => () => active.current?.abort(), []);
    const stop = () => {
        active.current?.abort();
        active.current = null;
        setBusy(false);
        setStatus("已停止查找，已核对的镜头可继续回看。");
    };
    const close = () => { if (busy) stop(); setOpen(false); };
    const reset = () => { setShots([]); setStatus(""); plan.clearMessage(); };
    const search = async () => {
        if (active.current || plan.busy) return;
        const controller = new AbortController();
        active.current = controller;
        setBusy(true); reset();
        try {
            await findShots(project, ids.map(id => sources.find(r => r.id === id)), text,
                controller.signal, (rows, message) => { setShots([...rows]); setStatus(message); });
        } catch (error) {
            if (!controller.signal.aborted) setStatus(error.message);
        } finally {
            if (active.current === controller) { active.current = null; setBusy(false); }
        }
    };
    const locked = busy || plan.busy;
    return html`<button class="btn ghost" id="crosscut-open" onClick=${() => setOpen(true)}>跨录像试剪</button>
        ${open && html`<${ProjectDialog} title="跨录像试剪" onClose=${close} closeDisabled=${plan.busy}>
            <p class="hint">本机按已有描述查找，免费。按 A、B、A 各取 3 秒，选用后新建独立方案，保留原声，旁白、字幕和配乐留空。</p>
            ${sources.length < 2 && html`<p>请先准备两段不同的已分析录像。</p>`}
            ${["录像 A", "录像 B"].map((name, i) => html`<label class="field">${name}
                <select class="input" aria-label=${name} value=${ids[i]} disabled=${locked}
                    onChange=${e => { reset(); setIds(ids.with(i, e.currentTarget.value)); }}>
                    ${sources.map(r => html`<option value=${r.id}>${r.sourceName}</option>`)}
                </select></label>`)}
            <label class="field">交叉剪辑需求<input class="input" disabled=${locked} value=${text}
                placeholder=${example} onInput=${e => { reset(); setText(e.currentTarget.value); }} /></label>
            <p class="hint">示例：${example}</p>
            ${ids.length === 2 && ids[0] === ids[1] && html`<p>请为 A 和 B 选择不同录像。</p>`}
            ${busy ? html`<button class="btn ghost" onClick=${stop}>停止查找</button>`
                : html`<button class="btn" disabled=${plan.busy || ids.length < 2 || ids[0] === ids[1] || !text.trim()} onClick=${search}>查找并试剪</button>`}
            <p role="status">${plan.message || status}</p>
            <${ShotList} shots=${shots} disabled=${plan.busy} review=${row => { close(); onShow(row.clip.runId, row.eventId, row.clip); }} />
            <button class="btn" disabled=${locked || shots.length !== 3} onClick=${plan.submit}>选用并打开剪辑</button>
        <//>`}`;
}
