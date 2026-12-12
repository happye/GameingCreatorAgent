import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api} from "./api.js";

const html = htm.bind(h);
const attempted = new Set();

async function readAuthorization(file, quote) {
    if (!file?.size || file.size > 65536) throw new Error("请选择非空且不超过 64 KiB 的独立授权 JSON。");
    let authorizationJson, auth;
    try {
        authorizationJson = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true}).decode(await file.arrayBuffer());
        auth = JSON.parse(authorizationJson);
    } catch { throw new Error("无法读取授权，请使用 UTF-8 JSON。"); }
    const amount = auth?.maxCostCny;
    if (auth?.proposalHash !== quote.proposalHash || auth.allowModel !== true || auth.currency !== "CNY"
        || auth.maxRequests !== 1 || auth.maxInputFrames !== 1 || typeof amount !== "string"
        || !/^(?:0|[1-9]\d?)(?:\.\d{0,7}[1-9])?$/.test(amount)
        || !(Number(amount) > 0 && Number(amount) <= 10 && Number(amount) >= Number(quote.reservationCny))) {
        throw new Error("请核对提案哈希、模型许可、人民币授权上限及单次单帧限制。");
    }
    return {authorizationJson, confirmedMaxCny: amount};
}

function Quote({quote, busy, authorization, onFile, confirmed, onConfirm, send}) {
    const locked = attempted.has(quote.proposalHash);
    return html`<div class="field" style="overflow-wrap:anywhere">
        <p>${quote.provider} · ${quote.model} · 预留 ¥${quote.reservationCny} · 价格版本 ${quote.priceVersion}</p>
        <details><summary>核对发送内容</summary>
            <p>服务地址 ${quote.endpoint}</p><p>参数 ${JSON.stringify(quote.parameters)}</p>
            <p>图像 SHA-256 ${quote.imageSha256}</p><p>提案哈希 ${quote.proposalHash}</p>
        </details>
        <a download=${"proposal-" + quote.proposalHash + ".json"}
            href=${"data:application/json;charset=utf-8," + encodeURIComponent(quote.proposalJson)}>下载提案</a>
        <p class="hint">提案含本机路径，请保密。核对提案后，由协作者按你的明确许可保存独立授权文件。中断后重选原帧、集合与授权即可在本机恢复。</p>
        <input type="file" aria-label="选择独立授权 JSON" accept=".json,application/json"
            style="max-width:100%" disabled=${busy} onChange=${e => onFile(e.target.files[0])} />
        ${authorization && html`<p>授权上限 ¥${authorization.confirmedMaxCny} · 1 次请求 · 1 帧</p>`}
        ${!locked && html`<label><input type="checkbox" checked=${confirmed} disabled=${busy || !authorization}
            onChange=${e => onConfirm(e.target.checked)} />确认向模型发送这一帧并承担费用</label>
            <button class="btn" type="button" disabled=${busy || !authorization || !confirmed}
                onClick=${() => send("dispatch")}>发送一次</button>`}
        <button class="btn ghost" type="button" disabled=${busy || !authorization}
            onClick=${() => send("resume")}>仅本机恢复</button>
        <p class="hint">已发送或结果不明时，使用原授权恢复，不再请求模型。</p>
    </div>`;
}

function resultText(data) {
    if (data.status === "nothing_to_resume") return "未查到发送记录。本次请求模型 0 次，可核对授权后重新确认。";
    const cost = data.unknownCost || data.knownCostCny == null
        ? `费用未知，仍预留 ¥${data.reservationCny}`
        : (data.chargeStatus === "confirmed" ? "已确认费用" : "账本已知金额（含估算）") + " ¥" + data.knownCostCny;
    const status = {published: "观察已保存，请核对实际画面", no_observations: "已保存，本帧未识别到主体",
        unknown: "未能确认发送结果，保留原请求", failed: "生成失败", cancelled: "已取消"};
    return [status[data.status] || "尚未确认保存", `本次请求模型 ${data.providerRequestsSent} 次`, cost,
        !data.published && data.nextAction,
        data.overAuthorizationLimit && "费用超过授权上限，请核查账单"].filter(Boolean).join(" · ");
}

export function ObservationGeneration({images, timecode, project, run, busy, onBusy, onRefresh}) {
    const [image, setImage] = useState(images[0]);
    const [collectionId, setCollection] = useState("frame-" + image?.startUs);
    const [quote, setQuote] = useState(null);
    const [authorization, setAuthorization] = useState(null);
    const [confirmed, setConfirmed] = useState(false);
    const [message, setMessage] = useState("");
    const active = useRef(true);
    const pending = useRef(false);
    useLayoutEffect(() => () => { active.current = false; }, []);
    if (!image) return html`<p class="hint">这段没有可用于单帧观察的登记图，请选择带有图像证据的片段。</p>`;
    const reset = () => {
        setQuote(null);
        setAuthorization(null);
        setConfirmed(false);
        setMessage("");
    };
    const send = async (action, file) => {
        if (!active.current || pending.current || busy) return;
        const dispatch = action === "dispatch";
        if (dispatch && (!confirmed || !authorization || attempted.has(quote.proposalHash))) return;
        pending.current = true;
        onBusy(true);
        if (action === "prepare") reset();
        else setConfirmed(false);
        setMessage(dispatch ? "正在发送，请勿重复操作。" : "正在本机核对…");
        try {
            if (action === "read") {
                setAuthorization(null);
                const auth = await readAuthorization(file, quote);
                if (active.current) { setAuthorization(auth); setMessage(""); }
                return;
            }
            const body = {action, project, run: run.id, evidenceId: image.id, collectionId};
            if (action !== "prepare") Object.assign(body, authorization, {proposalHash: quote.proposalHash});
            if (dispatch) { attempted.add(quote.proposalHash); body.confirmed = true; }
            const data = await api("/api/studio/observation-generation", {}, {body});
            if (!active.current) return;
            if (data?.runId !== run.id || data.mediaId !== run.mediaId || data.collectionId !== collectionId
                || data.evidenceId !== image.id || !data.proposalHash || (action === "prepare"
                    ? data.sourceTimeUs !== image.startUs : data.proposalHash !== quote.proposalHash)) {
                throw new Error("返回结果与当前录像、证据图或提案不符。");
            }
            if (action === "prepare") { setQuote(data); setMessage(""); return; }
            if (action === "resume" && data.status === "nothing_to_resume" && data.attemptStatus === "none") {
                attempted.delete(data.proposalHash);
            } else attempted.add(data.proposalHash);
            setMessage(resultText(data));
            if (data.published) await onRefresh(image.startUs);
        } catch (error) {
            if (active.current) setMessage(error.message + (dispatch ? " 请仅在本机恢复，勿重复发送。" : ""));
        } finally {
            pending.current = false;
            if (active.current) onBusy(false);
        }
    };
    return html`<details>
        <summary>生成单帧静态观察</summary>
        <label class="field">全片登记图（选段优先）<select class="input" disabled=${busy} value=${image.id} onChange=${e => {
            const next = images.find(item => item.id === e.target.value);
            reset(); setImage(next); setCollection("frame-" + next.startUs);
        }}>${images.map(item => html`<option value=${item.id}>${timecode(item.startUs)} · ${item.id}</option>`)}</select></label>
        <img src=${image.src} alt=${"登记图 " + timecode(image.startUs)} loading="lazy" style="max-width:100%" />
        <label class="field">观察集合 ID<input class="input" disabled=${busy} value=${collectionId}
            onInput=${e => { reset(); setCollection(e.target.value); }} /></label>
        <button type="button" class="btn ghost" disabled=${busy || !collectionId.trim() || !!quote}
            onClick=${() => send("prepare")}>本机报价</button>
        ${quote && html`<${Quote} quote=${quote} busy=${busy} authorization=${authorization} onFile=${file => send("read", file)}
            confirmed=${confirmed} onConfirm=${setConfirmed} send=${send} />`}
        ${message && html`<p role="status" class="hint">${message}</p>`}
    </details>`;
}
