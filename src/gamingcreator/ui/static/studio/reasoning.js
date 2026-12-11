// Text-model proposals: prepared locally, sent within the monthly AI budget (2026-11-11) or
// explicitly confirmed past it, previewed, then validated.
import {h} from "../vendor/preact.module.js";
import {useEffect, useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import * as client from "./api.js";
import {usePrefill} from "./hub.js";

import {clipFrames} from "./preview.js";

const html = htm.bind(h);
export function overlayProposalItems(editing, patch) {
    if (!patch || Object.keys(patch).sort().join() !== "endFrame,fadeOutFrames,overlayId") throw new Error("图层建议格式无效");
    const item = editing.overlays.find((row) => row.overlayId === patch.overlayId);
    const total = editing.clips.reduce((n, row) => n + clipFrames(row, editing.editor.fps) - (row.transitionIn?.frames || 0), 0);
    if (!item || !editing.overlayAssets.some((a) => a.assetId === item.assetId && a.assetReceiptSha256 === item.assetReceiptSha256)
        || !Number.isSafeInteger(patch.endFrame) || patch.endFrame <= item.startFrame || patch.endFrame > total
        || !Number.isSafeInteger(patch.fadeOutFrames) || patch.fadeOutFrames < 0
        || item.fadeInFrames + patch.fadeOutFrames > patch.endFrame - item.startFrame) throw new Error("图层建议超出当前图层范围");
    return editing.overlays.map((row) => row === item ? {...row, endFrame: patch.endFrame, fadeOutFrames: patch.fadeOutFrames} : row);
}
const noop = () => {};
const empty = () => ({quote: null, result: null, busy: "", message: "", confirmed: false, sent: false});
const post = (body) => client.api("/api/creation/reasoning", {}, {body});
const STORE = "studio-reasoning-attempts-v1";
const DRAFTS = "studio-reasoning-drafts-v1";
const progress = {
    prepare: "正在本机整理需求和核算费用，尚未发送。",
    execute: "已提交请求，正在等候建议。停止等待无法撤回已发送的请求，仍可能计费。",
    result: "正在读取已保存的结果，不会重新调用模型。",
    validate: "正在核对当前版本，尚未应用。",
};
function drafts() {
    try {
        const rows = JSON.parse(sessionStorage.getItem(DRAFTS) || "[]");
        return Array.isArray(rows) ? rows.filter(row => typeof row?.text === "string") : [];
    } catch { return []; }
}
function keepDraft(scope, text, preparedHash = null) {
    try {
        const rows = drafts().filter(row => row.scope !== scope);
        if (text) rows.unshift({scope, text, preparedHash});
        sessionStorage.setItem(DRAFTS, JSON.stringify(rows.slice(0, 20)));
        return true;
    } catch { return false; }
}
const parentKey = (editing) => JSON.stringify([editing.project, editing.base?.jobId, editing.base?.planId, editing.editor?.expectedParentReceiptSha256]);
const attempts = () => { try { const data = JSON.parse(localStorage.getItem(STORE) || "[]"); return Array.isArray(data) ? data : []; } catch { return []; } };
const sameScope = (row, identity, mode, target) => row.parentKey === identity
    && row.mode === mode && (row.targetClipId || null) === target;
function remember(editing, quote, text, targetClipId, mode) {
    const saved = {parentKey: parentKey(editing), text, targetClipId, mode, pending: true, at: new Date().toISOString(), quote: Object.fromEntries(["preparedHash", "snapshotFingerprint", "maxCostCny", "requestedModel", "priceVersion"].map((k) => [k, quote[k]]))};
    const rows = attempts();
    if (rows.some(row => row.pending && sameScope(row, saved.parentKey, mode, targetClipId) && row.text.trim() === text.trim())) {
        throw new Error("这条需求已提交，请先读取原请求的结果。");
    }
    const retained = rows.filter(row => row.quote.preparedHash !== quote.preparedHash)
        .filter((row, i) => i < 19 || row.pending);
    try { localStorage.setItem(STORE, JSON.stringify([saved, ...retained])); return true; }
    catch { return false; }
}
function markRead(hash) {
    try {
        const rows = attempts().map(row => row.quote.preparedHash === hash ? {...row, pending: false} : row);
        localStorage.setItem(STORE, JSON.stringify(rows));
    } catch { /* Keep blocking duplicate submissions if the browser cannot update history. */ }
}

function useReasoning(editing, text, onPreview, onOverlayPreview, mode, targetClipId) {
    const [state, setState] = useState(empty);
    const [available, setAvailable] = useState(false);
    const key = JSON.stringify([mode, targetClipId, editing.insertions, editing.project, editing.base, editing.editor?.expectedParentReceiptSha256, editing.status, editing.dirty, editing.rows(), editing.subtitleOverrides, editing.overlays, editing.audio, editing.replacements, editing.editEpoch, text]);
    const live = useRef({key, generation: 0, mounted: true});
    if (live.current.key !== key) { live.current.key = key; live.current.generation += 1; }
    const generation = live.current.generation;
    useLayoutEffect(() => { setState(empty()); onPreview(null); onOverlayPreview(null); }, [key]);
    useLayoutEffect(() => () => { live.current.mounted = false; onPreview(null); onOverlayPreview(null); }, []);
    useEffect(() => {
        let active = true;
        client.api("/api/creation/reasoning/config").then((data) => { if (active) setAvailable(data.available === true); }).catch(() => {});
        return () => { active = false; };
    }, []);
    const valid = () => live.current.mounted && live.current.generation === generation;
    const update = (patch) => { if (valid()) setState((s) => ({...s, ...patch})); };
    const stop = (saved) => {
        if (!valid() || !state.busy) return;
        live.current.generation += 1;
        onPreview(null); onOverlayPreview(null);
        const message = state.busy === "prepare" ? "已取消准备，未发送。" : state.busy === "validate"
            ? "已取消应用，时间线未改动。" : "已停止等待。请求可能已计费，请读取本次结果，无需重发。";
        setState({...empty(), quote: state.sent ? state.quote : null, sent: state.sent,
            message: message + (saved === null ? "旧记录缺少模式信息，请从原记录读取。" :
                saved ? "需求草稿已保留在当前标签页。" : "浏览器无法保存草稿，请在离开前复制需求。")});
    };
    return {...state, available, valid, update, key, stop};
}

function useReasoningPreview(editing, flow, follow, onPreview, onOverlayPreview) {
    const [snapshot, setSnapshot] = useState(null);
    const result = flow.result, response = result?.proposal?.response;
    const kind = (result?.mixed || result?.insertion || result?.replacement || response)?.kind;
    const placement = ["narration", "overlays"].filter(key => follow?.[key]);
    const recoverable = result?.status === "failed" && result.providerOutputSha256 && (
        (placement.length && result.failureStage === "validate_timeline" && kind === "mixed_edit")
        || (placement.includes("overlays") && result.failureStage === "validate_proposal" && result.purpose === "edit"));
    const usable = recoverable || (result?.status === "completed"
        && ["mixed_edit", "insertion", "replacement", "edit_proposal", "overlay_edit_proposal"].includes(kind));
    const key = JSON.stringify([flow.key, placement]);
    const current = snapshot && snapshot.result === result && snapshot.key === key ? snapshot : null;
    const validate = async () => {
        const data = await post({action: "validate", preparedHash: result.preparedHash,
            jobId: editing.base.jobId, planId: editing.base.planId,
            expectedParentReceiptSha256: editing.editor.expectedParentReceiptSha256,
            ...(placement.length ? {followShots: placement} : {})});
        if (kind === "overlay_edit_proposal") {
            const expected = overlayProposalItems(editing, response.overlayEdit), items = data.overlays?.items;
            if (!Array.isArray(items) || items.length !== expected.length || expected.some((item, i) =>
                Object.keys(item).length !== Object.keys(items[i]).length || Object.entries(item).some(([k, v]) => items[i][k] !== v))) throw new Error("图层验证结果与预览不一致");
        }
        return data;
    };
    useEffect(() => {
        if (!usable || editing.status !== "ready" || editing.dirty) return;
        let live = true;
        const keep = (value) => { if (live && flow.valid()) setSnapshot({key, result, ...value}); };
        void validate().then(data => keep({data})).catch(error => keep({problem: error.message}));
        return () => { live = false; };
    }, [key, result, !!usable]);
    const projection = current?.data;
    useLayoutEffect(() => {
        onPreview(kind === "overlay_edit_proposal" ? null : projection?.clips || null, projection);
        onOverlayPreview(kind === "overlay_edit_proposal" ? projection?.overlays?.items || null : null);
    }, [kind, projection, onPreview, onOverlayPreview]);
    return {projection, problem: current?.problem, validate};
}

function reasoningActions(flow, editing, text, onPreview, onOverlayPreview, mode, preview, targetClipId) {
    const identity = {jobId: editing.base?.jobId, planId: editing.base?.planId, ...(targetClipId ? {targetClipId} : {})};
    const ready = editing.status === "ready" && !editing.dirty && (mode !== "scoped-replacement" || !!targetClipId);
    const show = (data, hash) => {
        if (!flow.valid()) return;
        if (data.preparedHash !== hash) throw new Error("返回的建议与原请求不符，请重新读取记录。");
        if (["completed", "failed"].includes(data.status)) markRead(hash);
        const selection = data.mixed || data.insertion || data.replacement;
        const response = data.proposal?.response;
        const message = data.failureStage === "validate_timeline"
            ? "先前建议未通过时间线校验，可尝试启用随原镜移动。"
            : selection?.message || response?.message || "调用未产生可用建议；失败或未知费用不会自动重试。";
        flow.update({result: data, message});
    };
    const run = async (kind, task) => {
        flow.update({busy: kind, message: ""});
        try { await task(); } catch (error) { flow.update({message: `${error.message}${kind === "execute" ? "。结果可能尚未取回，请读取本次结果，勿重复付费。" : ""}`}); }
        finally { flow.update({busy: ""}); }
    };
    return {
        prepare: () => ready && text.trim() && !(flow.sent && !flow.result) && run("prepare", async () => {
            flow.update({...empty(), busy: "prepare"});
            const action = {mixed: "prepare_mixed", insertion: "prepare_insertion", replacement: "prepare_replacement", "scoped-replacement": "prepare_scoped_replacement"}[mode] || "prepare";
            const quote = await post({action, ...identity, instruction: text.trim()});
            if (!flow.valid()) return;
            flow.update({quote, result: null, confirmed: false, sent: false});
            if (!quote.budget?.eligible || !flow.available) return;
            if (!remember(editing, quote, text, targetClipId, mode)) throw new Error("无法保存本次结果的恢复入口，已阻止发送。请允许浏览器本地存储后再试");
            flow.update({sent: true, busy: "execute"});
            let result;
            try { result = await post({action: "execute_budget", preparedHash: quote.preparedHash, snapshotFingerprint: quote.snapshotFingerprint}); }
            catch (error) {
                // A refusal (4xx) happens before anything is sent: fall back to explicit confirmation.
                if (error.status >= 400 && error.status < 500) { markRead(quote.preparedHash); flow.update({sent: false}); throw new Error(`${error.message}（本次未发送）`); }
                throw new Error(`${error.message}。结果可能尚未取回，请读取本次结果，不会重复付费。`);
            }
            show(result, quote.preparedHash);
        }),
        execute: () => {
            if (!ready || !flow.quote || !flow.confirmed || flow.sent || !flow.available) return;
            return run("execute", async () => {
                if (!remember(editing, flow.quote, text, targetClipId, mode)) throw new Error("无法保存本次结果的恢复入口，已阻止发送。请允许浏览器本地存储后再试");
                flow.update({sent: true, confirmed: false});
                show(await post({action: "execute", preparedHash: flow.quote.preparedHash, snapshotFingerprint: flow.quote.snapshotFingerprint, confirmedMaxCny: flow.quote.maxCostCny}), flow.quote.preparedHash);
            });
        },
        recover: () => flow.quote && run("result", async () => show(await post({action: "result", preparedHash: flow.quote.preparedHash}), flow.quote.preparedHash)),
        restore: (saved) => ready && saved.parentKey === parentKey(editing) && run("result", async () => {
            flow.update({quote: saved.quote, result: null, sent: true, confirmed: false});
            show(await post({action: "result", preparedHash: saved.quote.preparedHash}), saved.quote.preparedHash);
        }),
        apply: () => ready && preview.projection && run("validate", async () => {
            const data = await preview.validate();
            if (!flow.valid()) return;
            onPreview(null); onOverlayPreview(null); editing.ops.applyProposal(data, editing.editEpoch);
        }),
        discard: () => { flow.update(empty()); onPreview(null); onOverlayPreview(null); },
    };
}

function mixedActionLabels(proposal, projection, original, fps) {
    const steps = proposal.actions || [{action: "replace", ...proposal.replacement}, proposal.edit];
    let insertionIndex = 0;
    return steps.map(step => {
        if (step.action === "insert_after") {
            const identity = projection.insertions?.[insertionIndex++]?.newClipId;
            const clip = projection.clips.find(c => c.clipId === identity);
            return `在原第 ${step.after.slice(1)} 镜之后插入 ${step.durationMs / 1000} 秒：${clip?.scriptDraft || "候选镜头"}`;
        }
        const shot = Number(step.target.slice(1));
        if (step.action === "set_speed") return `原第 ${shot} 镜设为 ${step.speed} 播放`;
        if (step.action === "move_before" || step.action === "move_after") {
            return `将原第 ${shot} 镜移到原第 ${step.anchor.slice(1)} 镜${step.action === "move_after" ? "之后" : "之前"}`;
        }
        if (step.action === "replace") {
            const clip = projection.clips.find(c => c.clipId === original[shot - 1]?.clipId);
            return `替换原第 ${shot} 镜：${clip?.scriptDraft || "候选镜头"}`;
        }
        if (step.action === "delete") return `删除原第 ${shot} 镜`;
        if (["creation-mixed-edit-v3", "creation-mixed-edit-v4"].includes(proposal.schemaVersion)) {
            const clip = projection.clips.find(c => c.clipId === original[shot - 1]?.clipId);
            if (clip) return `裁短原第 ${shot} 镜，最终时长 ${(clipFrames(clip, fps) / fps).toFixed(2)} 秒`;
        }
        return `原第 ${shot} 镜保留开头 ${step.keepMs / 1000} 秒`;
    });
}

export function ReasoningDock({editing, onPreview, onOverlayPreview = noop, mode = "edit", follow}) {
    const [text, setText] = useState("");
    usePrefill("reasoning", setText);
    useLayoutEffect(() => setText(""), [editing.project, editing.base?.jobId, editing.base?.planId]);
    const [restoring, setRestoring] = useState(null);
    const scoped = mode === "scoped-replacement";
    const targetIndex = scoped ? editing.clips.findIndex(clip => clip.clipId === editing.selectedId) : -1;
    const targetClipId = targetIndex >= 0 ? editing.clips[targetIndex].clipId : null;
    const flow = useReasoning(editing, text, onPreview, onOverlayPreview, mode, targetClipId);
    const preview = useReasoningPreview(editing, flow, follow, onPreview, onOverlayPreview);
    const actions = reasoningActions(flow, editing, text, onPreview, onOverlayPreview, mode, preview, targetClipId);
    const ready = editing.status === "ready" && !editing.dirty && (!scoped || !!targetClipId);
    const identity = parentKey(editing);
    const scope = JSON.stringify([identity, mode, targetClipId]);
    const savedDraft = drafts().find(row => row.scope === scope);
    const [draftError, setDraftError] = useState("");
    const clearDraft = () => {
        const cleared = keepDraft(scope, "");
        setDraftError(cleared ? "" : "浏览器无法清除草稿。");
        if (cleared) flow.update({});
    };
    useEffect(() => {
        if (!restoring || text !== restoring.text) return;
        setRestoring(null);
        if (restoring.parentKey === identity && (restoring.targetClipId || null) === targetClipId) void actions.restore(restoring);
    }, [restoring, text, identity, targetClipId]);
    const history = attempts().filter((a) => sameScope(a, identity, mode, targetClipId)
        || (!a.mode && a.parentKey === identity && (a.targetClipId || null) === targetClipId));
    const pending = history.find(a => a.pending && a.text.trim() === text.trim());
    const savedAttempt = savedDraft?.preparedHash && history.find(a =>
        a.mode === mode && a.quote.preparedHash === savedDraft.preparedHash && a.text === savedDraft.text);
    const pendingDraft = savedDraft?.preparedHash && savedDraft.text.trim() === text.trim() && !flow.result;
    const canSubmit = ready && text.trim() && !flow.busy && !pending && !pendingDraft && !(flow.sent && !flow.result);
    const legacy = flow.sent && history.some(a => !a.mode && a.quote.preparedHash === flow.quote?.preparedHash);
    const stop = () => flow.stop(legacy ? null : keepDraft(scope, text, flow.sent ? flow.quote?.preparedHash : null));
    const response = flow.result?.proposal?.response;
    const mixed = flow.result?.mixed;
    const projection = preview.projection;
    return html`<section class="dock reasoning" aria-label="AI创作对话">
        ${scoped && html`<p class="hint" aria-label="换镜头范围">${targetClipId
            ? `只替换当前第 ${targetIndex + 1} 段，保持时长和其他段落。`
            : "先在时间轴上选择要替换的镜头。"} 换镜后请核对原旁白和字幕。</p>`}
        <form class="reasoning-input" onSubmit=${(e) => { e.preventDefault(); if (canSubmit) void actions.prepare(); }}>
            <strong>AI创作对话</strong><input class="input" aria-label="创作对话需求" value=${text} disabled=${!ready || !!flow.busy}
                placeholder="描述想改变的节奏或镜头；不清楚时会先询问" onInput=${(e) => setText(e.currentTarget.value)} />
            <button class="btn ghost" disabled=${!canSubmit}>交给 AI</button>
        </form>
        ${pending && !flow.sent && !flow.busy && pending !== savedAttempt && html`<div class="actions-row">
            <span class="hint">这条需求已提交，结果尚未核对。清除草稿不会撤回请求。</span>
            <button type="button" class="btn ghost" disabled=${!ready}
                onClick=${() => { setText(pending.text); setRestoring(pending); }}>读取原请求结果（不重发）</button>
        </div>`}
        ${flow.busy && html`<div class="actions-row">
            <span role="status">${progress[flow.busy]}</span>
            <button type="button" class="btn ghost" onClick=${stop}>
                ${legacy ? "停止并保留原记录" : flow.busy === "prepare" ? "取消准备并保留草稿" : flow.busy === "validate" ? "取消应用并保留草稿" : "停止等待并保留草稿"}
            </button>
        </div>`}
        ${savedDraft && !flow.busy && html`<div class="actions-row">
            <span class="hint">本页草稿（关闭标签页后失效）· ${savedDraft.text.slice(0, 45)}</span>
            ${savedAttempt && !flow.sent && html`<button type="button" class="btn ghost" disabled=${!ready}
                onClick=${() => { setText(savedAttempt.text); setRestoring(savedAttempt); }}>读取草稿对应结果（不重发）</button>`}
            ${savedDraft.preparedHash && !savedAttempt && html`<span class="hint">原请求可能已计费，本机恢复记录不可用。请先核对账单。</span>`}
            ${!savedAttempt && savedDraft.text !== text && html`<button type="button" class="btn ghost" disabled=${!ready}
                onClick=${() => setText(savedDraft.text)}>填回草稿</button>`}
            <button type="button" class="btn ghost" onClick=${clearDraft}>清除草稿</button>
        </div>`}
        ${draftError && html`<p role="status">${draftError}</p>`}
        <p class="hint">${!ready ? "请先保存当前镜头和声音修改，再请求模型建议。" : "仅发送已保存镜头的文字和时间；模型没有观看画面。旁白仍用免费本机语音。"}
            ${mode === "insertion" ? " 插入会延长画面。" : mode === "replacement" ? " 可在一句需求里指定多个镜头，整组预览、应用与撤销。" : mode === "mixed" ? " 可组合变速、换序、换镜、插入和删裁。镜头编号按改动前的顺序。" : ""}
            ${!flow.available ? " 文本模型尚未配置 DEEPSEEK_API_KEY，不能发送；可先查看请求。" : ""}</p>
        ${history.length ? html`<details class="reasoning-history"><summary>已确认请求的结果记录（${history.length}）</summary>
            ${history.map((saved) => html`<div class="actions-row"><span>${!saved.mode ? "旧记录 · 模式未知 · " : saved.pending ? "待核对 · " : ""}${saved.at} · ${saved.text.slice(0, 50)}</span>
                <button type="button" class="btn ghost" disabled=${!ready || !!flow.busy} onClick=${() => { setText(saved.text); setRestoring(saved); }}>读取已确认结果（不调用模型）</button></div>`)}
            <p class="hint">切换模式或修改镜头不会清除已发送记录；回到对应的已保存版本后可恢复。未完成或失败的请求不会自动重发。</p>
        </details>` : null}
        ${flow.quote && html`<div class="reasoning-quote">
            <p aria-label="AI预算">DeepSeek 文本模型 · ${client.budgetText(flow.quote.budget)}${flow.quote.budget && !flow.quote.budget.eligible ? `${flow.quote.budget.reason}；确认后按完整上下文上限 ¥${flow.quote.maxCostCny} 预留。` : ""}</p>
            <details><summary>查看将发送的文字</summary><pre>${flow.quote.payloadPreview ? JSON.stringify(flow.quote.payloadPreview, null, 2) : JSON.stringify({instruction: text, clips: editing.clips.map((c) => ({clipId: c.clipId, startUs: c.startUs, endUs: c.endUs, scriptDraft: c.scriptDraft}))}, null, 2)}</pre></details>
            ${!flow.sent && html`<label class="check"><input type="checkbox" aria-label="同意本次文字发送和费用上限" checked=${flow.confirmed} disabled=${!!flow.busy}
                onChange=${(e) => flow.update({confirmed: e.currentTarget.checked})} />我同意发送以上文字，并确认本次费用上限。</label>
                <button type="button" class="btn" disabled=${!ready || !flow.confirmed || !flow.available || !!flow.busy} onClick=${actions.execute}>确认本次调用（最高 ¥${flow.quote.maxCostCny}）</button>`}
            ${flow.sent && !flow.result && html`<button type="button" class="btn ghost" disabled=${!!flow.busy} onClick=${actions.recover}>读取本次结果（不重新调用）</button>`}
        </div>`}
        ${flow.message && (flow.result?.status !== "failed" || !projection) && html`<p class="reasoning-message" role="status">${flow.message}</p>`}
        ${preview.problem && html`<p class="reasoning-message" role="status">${preview.problem}</p>`}
        ${flow.result?.billing && html`<p class="hint" aria-label="本次文本模型费用">${flow.result.billing.unresolvedAttempts || flow.result.billing.knownCostCny === null
            ? `实际费用未知，仍保留 ¥${flow.result.billing.reservedCny} 的费用占用；不会自动重试。`
            : `${flow.result.metadata?.usage?.cost_status === "confirmed" ? "已确认费用" : "按价目估算费用"} ¥${flow.result.billing.knownCostCny}，以提供方账单为准。`}</p>`}
        ${response?.questions?.length ? html`<ul>${response.questions.map((q) => html`<li>${q}</li>`)}</ul>` : null}
        ${mixed?.kind === "mixed_edit" && projection && html`<div>
            <ul>${mixedActionLabels(mixed, projection, editing.clips, editing.editor.fps).map(label => html`<li>${label}</li>`)}</ul>
            <button type="button" class="btn" disabled=${!ready || !!flow.busy} onClick=${actions.apply}>应用AI组合剪辑</button>
        </div>`}
        ${flow.result?.replacement?.kind === "replacement" && projection && html`<div>
            <p>将替换 ${projection.replacements.length} 个镜头，尚未应用。</p>
            <ul>${projection.replacements.map(op => {
                const index = editing.clips.findIndex(c => c.clipId === op.targetClipId);
                const clip = projection.clips.find(c => c.clipId === op.targetClipId);
                return html`<li>第 ${index + 1} 段 → 原片 ${(clip.startUs / 1e6).toFixed(2)}–${(clip.endUs / 1e6).toFixed(2)} 秒：${clip.scriptDraft || "无描述"}</li>`;
            })}</ul><button type="button" class="btn" disabled=${!ready || !!flow.busy} onClick=${actions.apply}>应用AI换镜头</button></div>`}
        ${flow.result?.insertion?.kind === "insertion" && projection && html`<div class="actions-row"><span>插入画面建议尚未应用。</span><button type="button" class="btn" disabled=${!ready || !!flow.busy} onClick=${actions.apply}>应用AI插入镜头</button></div>`}
        ${response?.kind === "edit_proposal" && projection && html`<div class="actions-row"><span>改动预览：${flow.result.proposal.before_seconds.toFixed(1)} → ${flow.result.proposal.after_seconds.toFixed(1)} 秒；尚未应用。</span>
            <button type="button" class="btn" disabled=${!ready || !!flow.busy} onClick=${actions.apply}>应用AI建议</button></div>`}
        ${response?.kind === "overlay_edit_proposal" && projection && html`<div class="actions-row"><span>图层预览：结束 ${(editing.overlays.find((o) => o.overlayId === response.overlayEdit.overlayId)?.endFrame / editing.editor.fps).toFixed(2)} → ${(response.overlayEdit.endFrame / editing.editor.fps).toFixed(2)} 秒；淡出 ${(editing.overlays.find((o) => o.overlayId === response.overlayEdit.overlayId)?.fadeOutFrames / editing.editor.fps).toFixed(2)} → ${(response.overlayEdit.fadeOutFrames / editing.editor.fps).toFixed(2)} 秒；尚未应用。</span>
            <button type="button" class="btn" disabled=${!ready || !!flow.busy} onClick=${actions.apply}>应用AI建议</button></div>`}
        ${!response && flow.result?.purpose === "edit" && projection && html`<div class="actions-row"><span>已按随原镜移动重新校验，尚未应用。</span><button type="button" class="btn" disabled=${!ready || !!flow.busy} onClick=${actions.apply}>应用AI建议</button></div>`}
        ${flow.quote && html`<button type="button" class="btn ghost" disabled=${!!flow.busy} onClick=${actions.discard}>关闭本次建议</button>`}
    </section>`;
}
