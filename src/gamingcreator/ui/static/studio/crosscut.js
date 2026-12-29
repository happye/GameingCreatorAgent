import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {Coverage, coverageFor, partialRun} from "./basket.js";
import {supportedFact} from "./time-location.js";
import {groupRecordings} from "./recordings.js";
import {ProjectDialog} from "./media-preparation.js";
import {useManualPlan} from "./manual-selection.js";
import {beginTrial, checkTrial, identity, maxFrameChecks, openTrial, readTrial, restorePick, storeTrial} from "./crosscut_drafts.js";

const html = htm.bind(h);
const example = "把攻击和采集交叉剪辑，第二段短2秒";
const seconds = us => (us / 1e6).toFixed(3);

function parseRequest(text) {
    if (/旁白|锁定|保留|字幕|配乐/.test(text)) throw Error("新建试剪无法保留已有旁白或锁定内容，请回原作品编辑。");
    const match = /^把([^，。和、]{1,24})和([^，。和、]{1,24})交叉剪(?:辑|在一起)?(?:，第[二2]段短([12一二两])秒)?[。！]?$/.exec(
        text.replace(/\s/g, "").replaceAll(",", "，"));
    if (!match) throw Error("请按示例写两个画面关键词，第二段可缩短 1 或 2 秒。");
    const terms = match.slice(1, 3).map(term => term.replace(/^[「“]|[」”]$/g, ""));
    const ordinal = terms[1].match(/^(最后一次|第一次|首次)的?/);
    if (ordinal) terms[1] = terms[1].slice(ordinal[0].length);
    if (terms.some(term => /最后|首次|第一次|唯一|全部/.test(term))) {
        throw Error("仅支持在第二镜指定首次或最后一次，请调整需求。");
    }
    if (terms.some(term => !term)) throw Error("请写出两个画面关键词。");
    const trim = match[3] ? ("1一".includes(match[3]) ? 1 : 2) : 0;
    return {terms, trim, order: ordinal ? (ordinal[1] === "最后一次" ? "最晚" : "最早") : ""};
}

export function orderedEvents(timeline, order) {
    return order ? [...timeline].sort((a, b) =>
        (order === "最晚" ? -1 : 1) * (a.startUs - b.startUs || a.endUs - b.endUs)) : timeline;
}

export function* candidates(project, run, view, term, duration, previous, order, {allWitnesses = false, requireConsistent = false, trace} = {}) {
    const frames = new Map(view.evidence.filter(e => e.kind === "image").map(e => [e.id, e]));
    if (!run.sourceClock) return;
    const min = run.sourceClock.videoStartUs;
    const max = Math.min(run.durationUs, run.sourceClock?.videoEndUs ?? run.durationUs);
    for (const event of orderedEvents(view.timeline, order)) {
        if (trace) trace.checked++;
        const fact = supportedFact(event, term, requireConsistent, trace);
        if (!fact) continue;
        if (trace) trace.matches++;
        if (!event.eventId || !Number.isSafeInteger(event.startUs) || !Number.isSafeInteger(event.endUs)
            || event.startUs < min || event.endUs > max || event.startUs >= event.endUs || duration > max - min) {
            if (order) throw Error("指定时序的候选无法定位，请核对原片。");
            continue;
        }
        const center = Math.floor((event.startUs + event.endUs) / 2);
        const startUs = Math.min(max - duration, Math.max(min, center - Math.floor(duration / 2)));
        const endUs = startUs + duration;
        if (!globalThis.SourceClock.intervalReplayable(run.sourceClock, startUs, endUs)) {
            if (order) throw Error("指定时序的原片区间无法回看。");
            continue;
        }
        if (previous && (event.eventId === previous.eventId || startUs < previous.clip.endUs)) continue;
        // A single clip object belongs to exactly one event. Only crosscut may try
        // more than one of its own distinct image timestamps; script-first stays one per hit.
        if (trace) trace.replayable++;
        const clip = {runId: run.id, sourceSha256: run.sourceSha256, startUs, endUs};
        const seen = new Set();
        for (const id of event.evidenceIds || []) {
            const frame = frames.get(id);
            if (!frame || !Number.isSafeInteger(frame.startUs) || seen.has(frame.startUs)
                || frame.startUs < Math.max(startUs, event.startUs)
                || frame.startUs >= Math.min(event.endUs, endUs)) continue;
            seen.add(frame.startUs);
            if (trace) trace.witnesses++;
            yield {clip, fact, term, order, name: run.sourceName, eventId: event.eventId,
                thumb: client.evidenceUrl(project, run.id, frame.id), frameUs: frame.startUs, frameId: frame.id};
            if (!allWitnesses) break;
        }
        if (order && !seen.size) throw Error("找到的" + order + "匹配缺少可核对采样帧，请回原片检查。");
        if (order && allWitnesses) return; // Never fall through to another event for first/last.
    }
}

export class FrameDecodeError extends Error {}

export async function verifyFrame(row, signal, fingerprint = false) {
    const response = await fetch(row.thumb, {signal});
    if (!response.ok) throw Error("采样帧不可用，请在素材页核对录像。");
    const blob = await response.blob();
    try {
        const frame = await createImageBitmap(blob);
        frame.close();
    } catch (error) {
        signal.throwIfAborted();
        throw new FrameDecodeError("镜头采样帧无法解码，请检查原素材后重试。", {cause:error});
    }
    signal.throwIfAborted();
    if (fingerprint) {
        const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
        signal.throwIfAborted();
        return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2,"0")).join("");
    }
}

function failedLabel(index, shot) {
    return `第 ${index + 1} 镜 · ${shot.name} · ${seconds(shot.frameUs)} 秒采样帧无法核对`;
}

function retryMessage(label, shot, attempt) {
    if (attempt >= maxFrameChecks) throw Error(`${label}。本镜已达 ${maxFrameChecks} 次核对上限，已停止。`);
    if (shot.order) throw Error(`${label}。指定了${shot.order}匹配，已停止，不会另换时序。`);
    return `${label}。已停止，可手动改查下一候选（${attempt}/${maxFrameChecks}）。`;
}

// A new trial may repair a failed image within the exact event, never switch events on its own.
async function* findShots(project, pair, trial, signal, update, report, failed, persist) {
    const {terms, trim, order} = parseRequest(trial.text);
    persist();
    const views = [];
    const shots = [];
    let options;
    for (const i of [0, 1, 0]) {
        const run = pair[i];
        update(shots, `正在查找第 ${shots.length + 1} 镜 · ${terms[i]}`);
        if (!views[i]) {
            views[i] = await client.inspect(project, run.id, signal, !run.completedEligible);
            signal.throwIfAborted();
            if (!client.matchesInspection(views[i], project, run)) throw Error("录像已变化，请刷新素材后重试。");
            const coverage = coverageFor(run, views[i]);
            if (!run.completedEligible && !coverage) throw Error("部分分析的覆盖范围无法核对，请刷新或更换录像。");
            if (coverage) report(coverage);
        }
        const duration = (i ? 3 - trim : 3) * 1e6;
        const matches = candidates(project, run, views[i], terms[i], duration, i ? null : shots[0], i ? order : "", {allWitnesses: true});
        if (i && !order) options = matches;
        const step = trial.steps[shots.length];
        const saved = step.pick;
        let rejected;
        for (const pick of step.failed) {
            rejected = restorePick(matches, pick, i && order);
            failed(failedLabel(shots.length, rejected));
        }
        const retry = rejected && !saved && retryMessage(
            failedLabel(shots.length, rejected), rejected, step.failed.length);
        let shot = restorePick(matches, saved, i && order);
        if (retry && shot) {
            yield retry;
            signal.throwIfAborted();
        }
        if (!shot) throw Error(`录像 ${i ? "B" : "A"} 缺少${shots.length === 2 ? "另一段不重叠的" : ""}「${terms[i]}」画面或采样证据。请更换录像或关键词。`);
        for (;;) {
            step.pick = identity(shot);
            persist();
            try {
                await verifyFrame(shot, signal);
                break;
            } catch (error) {
                signal.throwIfAborted();
                const label = failedLabel(shots.length, shot);
                if (saved) throw Error(`${label}。原试剪已保留，未改用其他采样帧，请核对后重试。`);
                step.failed.push(step.pick);
                step.pick = null;
                persist();
                failed(label);
                const next = step.failed.length < maxFrameChecks ? matches.next().value : null;
                if (next && next.clip === shot.clip) {
                    shot = next;
                    update(shots, `正在核对第 ${shots.length + 1} 镜同一事件内的备用采样帧，未更换镜头…`);
                    continue;
                }
                const message = retryMessage(label, shot, step.failed.length);
                if (!next) throw Error(`${label}。没有其他可核对的候选，已停止。`);
                yield message;
                signal.throwIfAborted();
                shot = next;
                update(shots, `正在核对第 ${shots.length + 1} 镜的下一候选…`);
            }
        }
        shots.push(shot);
    }
    update(shots, `A → B → A · 共 ${9 - trim} 秒。${trim ? `第二镜从 3 秒缩短至 ${3 - trim} 秒。` : ""}请回看候选，确认画面含义。`);
    return options && {matches: options, pending: null};
}

function useAlternates(active, shots, setShots, setBusy, setStatus, resetConsent) {
    const [options, setOptions] = useState(null);
    const [history, setHistory] = useState([]);
    const [redo, setRedo] = useState([]);
    const reset = () => { setHistory([]); setRedo([]); setOptions(null); };
    const apply = (row, prior, note) => {
        resetConsent();
        setHistory(prior);
        setShots([shots[0], row, shots[2]]);
        setStatus(note + "，首尾镜头和总时长不变。");
    };
    const undo = () => {
        setRedo([shots[1], ...redo]);
        apply(history.at(-1), history.slice(0, -1), "已撤销换镜");
    };
    const change = async () => {
        if (active.current) return;
        if (redo.length) {
            setRedo(redo.slice(1));
            apply(redo[0], [...history, shots[1]], "已替换第二镜");
            return;
        }
        if (!options) return;
        const controller = new AbortController();
        active.current = controller;
        setBusy(true);
        setStatus("正在核对第二镜的备选采样帧…");
        try {
            while (true) {
                const row = options.pending || options.matches.next().value;
                if (!row) break;
                if ([...history, shots[1]].some(previous => previous.eventId === row.eventId
                    || (row.clip.startUs < previous.clip.endUs && previous.clip.startUs < row.clip.endUs))) continue;
                options.pending = row;
                await verifyFrame(row, controller.signal);
                controller.signal.throwIfAborted();
                options.pending = null;
                apply(row, [...history, shots[1]], "已替换第二镜");
                return;
            }
            setOptions(null);
            setStatus("没有更多不重叠的匹配，已保留当前第二镜。");
        } catch (error) {
            if (!controller.signal.aborted) {
                options.pending = null;
                setStatus(error.message + " 已保留当前第二镜。");
            }
        } finally {
            if (active.current === controller) { active.current = null; setBusy(false); }
        }
    };
    return {reset, setOptions, change: options || redo.length ? change : null, undo: history.length ? undo : null};
}

function ShotList({shots, review, disabled, alternate}) {
    return html`<ol>${shots.map(({clip, fact, term, name, thumb, frameUs, order}, i) => html`
        <li data-crosscut-shot=${i + 1}>
            <strong>${name} · ${seconds(clip.startUs)}–${seconds(clip.endUs)} 秒</strong>
            <div class="actions-row">
                <img src=${thumb} width="100" alt=${`${seconds(frameUs)} 秒采样帧`} />
                <button class="btn ghost" disabled=${disabled} onClick=${() => review(shots[i])}>回看第 ${i + 1} 镜</button>
                ${i === 1 && alternate.change && html`<button class="btn ghost" disabled=${disabled} onClick=${alternate.change}>换一个第二镜</button>`}
                ${i === 1 && alternate.undo && html`<button class="btn ghost" disabled=${disabled} onClick=${alternate.undo}>撤销换镜</button>`}
            </div>
            <p class="hint">${order && "已找到的" + order + "匹配 · "}${term} · ${fact}</p>
        </li>`)}</ol>`;
}

export function Crosscut({project, game, runs, onShow, onRange, onOpen}) {
    const sources = groupRecordings(runs).map(group => group.runs.find(r => r.completedEligible)
        || group.runs.find(partialRun)).filter(Boolean);
    const scope = JSON.stringify([project, game, sources.map(r => [r.id, r.sourceSha256, r.durationUs, r.completedEligible])]);
    return html`<${Trial} key=${scope} project=${project} game=${game} sources=${sources} onRange=${onRange} onShow=${onShow} onOpen=${onOpen} />`;
}

function Trial({project, game, sources, onShow, onRange, onOpen}) {
    const [reports, setReports] = useState([]);
    const [accepted, setAccepted] = useState(false);
    const [paused, setPaused] = useState(null);
    const [failedFrames, setFailedFrames] = useState([]);
    const [open, setOpen] = useState(false);
    const [ids, setIds] = useState(sources.slice(0, 2).map(r => r.id));
    const [text, setText] = useState("");
    const [shots, setShots] = useState([]);
    const [status, setStatus] = useState("");
    const [busy, setBusy] = useState(false);
    const active = useRef(null);
    const trial = useRef(null);
    const [slot] = useState(() => openTrial(project, game));
    const [pending, setPending] = useState(slot.raw != null);
    const [restored, setRestored] = useState(false);
    const [warning, setWarning] = useState(slot.warning || "");
    const persist = () => setWarning(storeTrial(slot, trial.current));
    const changed = () => {
        const conflict = checkTrial(slot);
        if (conflict) setWarning(conflict);
        return !!conflict;
    };
    const plan = useManualPlan(project, game, shots.map(s => s.clip), job => {
        trial.current = null;
        persist();
        reset();
        setRestored(false);
        setText("");
        setOpen(false);
        onOpen(job);
    });
    useLayoutEffect(() => () => active.current?.abort(), []);
    const alternate = useAlternates(active, shots, rows => {
        trial.current.steps[1].pick = identity(rows[1]);
        persist();
        setShots(rows);
    }, setBusy, setStatus, () => {
        setAccepted(false);
        plan.clearMessage();
    });
    const stop = () => {
        active.current?.abort();
        active.current = null;
        setBusy(false);
        setStatus("已停止查找，已核对的镜头可继续回看。");
    };
    const close = () => { if (busy) stop(); setOpen(false); };
    const reset = () => {
        paused?.controller.abort(); setPaused(null); setFailedFrames([]);
        alternate.reset(); setReports([]); setAccepted(false); setShots([]); setStatus(""); plan.clearMessage();
    };
    const discard = () => {
        if (changed() || !confirm("丢弃本浏览器中的试剪草稿？已保存的方案不会被更改。")) return;
        const error = storeTrial(slot, null);
        setWarning(error);
        if (error) return;
        trial.current = null;
        setPending(false);
        setRestored(false);
        setText("");
        reset();
    };
    const search = async (resume = null, restore = false) => {
        if (active.current || plan.busy || changed()) return;
        const controller = resume?.controller || new AbortController();
        if (controller.signal.aborted) return;
        active.current = controller;
        setBusy(true);
        if (resume) setPaused(null);
        else reset();
        try {
            let pair = ids.map(id => sources.find(r => r.id === id));
            if (restore) {
                const saved = readTrial(slot, sources);
                parseRequest(saved.trial.text);
                pair = saved.pair;
                trial.current = saved.trial;
                setIds(pair.map(r => r.id));
                setText(saved.trial.text);
                setPending(false);
                setRestored(true);
            } else if (!resume) {
                if (pending) return;
                trial.current = beginTrial(pair, text);
                setRestored(false);
            }
            const iterator = resume?.iterator || findShots(project, pair, trial.current,
                controller.signal, (rows, message) => { setShots([...rows]); setStatus(message); },
                report => setReports(items => [...items, report]),
                label => setFailedFrames(items => [...items, label]), persist);
            const step = await iterator.next();
            if (controller.signal.aborted) return;
            if (step.done) alternate.setOptions(step.value);
            else { setPaused({controller, iterator}); setStatus(step.value); }
        } catch (error) {
            if (!controller.signal.aborted) setStatus(error.message);
        } finally {
            if (active.current === controller) { active.current = null; setBusy(false); }
        }
    };
    const locked = busy || plan.busy;
    const ordered = shots.some(row => row.order);
    const needsConsent = restored || ordered || reports.length > 0 || failedFrames.length > 0;
    const sameShots = trial.current?.steps.every(({pick, failed}) =>
        failed.every(row => pick && row.eventId === pick.eventId
            && row.startUs === pick.startUs && row.endUs === pick.endUs));
    const review = row => {
        close();
        const run = sources.find(item => item.id === row.clip.runId);
        if (!run.completedEligible) onRange(run, {...row.clip, origin: "部分分析"});
        else onShow(row.clip.runId, row.eventId, row.clip);
    };
    return html`<button class="btn ghost" id="crosscut-open" onClick=${() => setOpen(true)}>跨录像试剪</button>
        ${open && html`<${ProjectDialog} title="跨录像试剪" onClose=${close} closeDisabled=${plan.busy}>
            <p class="hint">本机按已有描述查找，免费。新试剪遇坏帧只自动复查同一镜头内的其他采样帧，每镜最多核对 3 次。按 A、B、A 各取 3 秒，选用后新建独立方案，保留原声，旁白、字幕和配乐留空。</p>
            ${warning && html`<p role="alert">${warning}</p>`}
            ${pending ? html`<div class="actions-row">
                <p>本浏览器有未完成的试剪。恢复时重新核对原录像和采样帧，不沿用确认，不自动提交。</p>
                <button class="btn" disabled=${locked} onClick=${() => search(null, true)}>恢复并重新核对</button>
                <button class="btn ghost" disabled=${locked} onClick=${discard}>丢弃试剪草稿</button>
            </div>` : html`<p class="hint">本浏览器保留上次试剪需求、候选位置及失败次数，选用成功后清除。</p>`}
            ${sources.length < 2 && html`<p>请先准备两段不同的已分析录像。</p>`}
            ${["录像 A", "录像 B"].map((name, i) => html`<label class="field">${name}
                <select class="input" aria-label=${name} value=${ids[i]} disabled=${locked || pending}
                    onChange=${e => { reset(); setIds(ids.with(i, e.currentTarget.value)); }}>
                    ${sources.map(r => html`<option value=${r.id}>${r.sourceName}${r.completedEligible ? "" : "（部分分析）"}</option>`)}
                </select></label>`)}
            <label class="field">交叉剪辑需求<input class="input" maxlength="512" disabled=${locked || pending} value=${text}
                placeholder=${example} onInput=${e => { reset(); setText(e.currentTarget.value); }} /></label>
            <p class="hint">示例：${example}。第二镜可写「最后一次采集」或「首次采集」，按已存描述的原片时间查找。</p>
            ${ids.length === 2 && ids[0] === ids[1] && html`<p>请为 A 和 B 选择不同录像。</p>`}
            ${busy ? html`<button class="btn ghost" onClick=${stop}>停止查找</button>`
                : html`<button class="btn" disabled=${pending || plan.busy || ids.length < 2 || ids[0] === ids[1] || !text.trim()} onClick=${() => search()}>查找并试剪</button>`}
            <p role="status">${plan.message || status}</p>
            ${paused && html`<button class="btn ghost" disabled=${locked} onClick=${() => search(paused)}>换下一候选再核对</button>`}
            ${failedFrames.length > 0 && html`<ul class="facts" aria-label="未通过的采样帧">
                ${failedFrames.map(label => html`<li>${label}</li>`)}
            </ul>`}
            <${Coverage} reports=${reports} onRange=${(run, range) => { close(); onRange(run, range); }} disabled=${plan.busy} />
            <${ShotList} shots=${shots} alternate=${alternate} disabled=${locked} review=${review} />
            ${needsConsent && shots.length === 3 && html`<label class="field">
                <input type="checkbox" checked=${accepted} disabled=${locked}
                    onChange=${e => setAccepted(e.currentTarget.checked)} />
                仅采用已有证据中的候选${ordered ? "，无法证明是全片首次或最后一次" : reports.length ? "，未核验窗口可能另有匹配" : ""}
                ${failedFrames.length > 0 && (sameShots ? "，已核对同一镜头的备用采样帧，区间未改" : "，已核对跳过坏帧后的替代镜头")}
                ${restored && "，已重新核对恢复的镜头"}
            </label>`}
            <button class="btn" disabled=${locked || shots.length !== 3 || (needsConsent && !accepted)} onClick=${() => !changed() && plan.submit()}>选用并打开剪辑</button>
        <//>`}`;
}

// A saved A/B/A trial is only a proposal. Joining it to an existing edit
// never starts a fresh search or advances past a failed frame.
export async function recheckTrial(project, game, runs, signal) {
    const slot = openTrial(project, game);
    if (slot.warning || !slot.raw) throw Error("请先在素材页完成跨录像试剪，保留草稿，不要选用新方案。");
    const sources = groupRecordings(runs).map(group => group.runs.find(run => run.completedEligible)).filter(Boolean);
    const {pair, trial} = readTrial(slot, sources);
    if (trial.steps.some(step => !step.pick)) throw Error("请先在素材页完成三镜核对。");
    let shots = [], skipped = 0;
    const checks = findShots(project, pair, trial, signal, rows => { shots = [...rows]; },
        () => { throw Error("只支持分析完整的录像。"); }, () => { skipped++; }, () => {});
    const result = await checks.next();
    signal.throwIfAborted();
    if (!result.done || shots.length !== 3) {
        await checks.return();
        throw Error("原试剪采样帧未通过复核，请回素材页检查，不会自动换镜。");
    }
    return {slot, shots, skipped};
}
