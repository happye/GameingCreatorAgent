// Read campaign requirements already saved on existing projects.
import {h} from "../vendor/preact.module.js";
import htm from "../vendor/htm.module.js";

const html = htm.bind(h);
const dateRange = value => `${value.start} 至 ${value.end}`;

export const campaignTags = (rules, tags) => rules ? [...new Set([
    ...(rules?.fields?.requiredTopics || []).map(item => item.value), ...tags,
])].slice(0, 20) : tags;

export function CampaignMemo({notes}) {
    if (!notes) return null;
    return html`<details class="group" open aria-label="方案活动备忘">
        <summary>活动备忘 · 投稿前人工核对</summary>
        <p style=${{whiteSpace: "pre-wrap", overflowWrap: "anywhere"}}>${notes}</p>
        <p class="hint">随本方案保存，不作为发布文案或自动审核结论。</p>
    </details>`;
}

export function CampaignChecks({rules, media, tags, platforms, platformNames, title, basis, invalid = false}) {
    if (!rules?.fields) return null;
    if (invalid || ![media?.width, media?.height, media?.frames, media?.fps?.numerator, media?.fps?.denominator]
        .every(value => Number.isSafeInteger(value) && value > 0)) {
        return html`<details class="group campaign-checks" aria-label=${title} open>
            <summary>${title} · 暂无法核对</summary>
            <p class="hint">${invalid ? "请先修正本平台的规格、选段或文案。" : "未能核对画幅或时长，请检查对应的成片信息。"}</p>
        </details>`;
    }
    const {name, period, forbidden, orientation, minDurationSeconds, maxDurationSeconds, requiredTopics, platforms: requiredPlatforms} = rules.fields;
    const seconds = media.frames * media.fps.denominator / media.fps.numerator;
    const normalize = text => text.normalize("NFKC").replace(/^#+|#+$/g, "").trim().toLowerCase();
    const tagSet = new Set(tags.map(normalize));
    const rows = [
        ...(orientation ? [["画幅", orientation, orientation.value === (media.width < media.height ? "vertical" : media.width > media.height ? "horizontal" : "square")]] : []),
        ...(minDurationSeconds ? [["最短时长", minDurationSeconds, seconds >= minDurationSeconds.value]] : []),
        ...(maxDurationSeconds ? [["最长时长", maxDurationSeconds, seconds <= maxDurationSeconds.value]] : []),
        ...(requiredTopics || []).map(item => [`标签 #${item.value}`, item, tagSet.has(normalize(item.value))]),
    ];
    if (requiredPlatforms?.length) {
        const allowed = requiredPlatforms.map(item => item.value);
        const platformTitle = allowed.map(key => platformNames[key] || key).join("、");
        rows.push([`投稿平台 ${platformTitle}`, requiredPlatforms[0], platforms.length > 0 && platforms.every(key => allowed.includes(key))]);
    }
    const manual = [
        ...(period ? [[`活动日期 ${dateRange(period.value)}`, period]] : []),
        ...(forbidden || []).map(item => [`禁止事项 ${item.value}`, item]),
    ];
    const status = rows.some(([, , ok]) => !ok) ? " · 有待核对"
        : manual.length ? " · 待人工核对" : rows.length ? " · 已匹配" : "";
    const citation = item => html`<div class="hint">第${item.line}行 ${item.text}</div>`;
    return html`<details class="group campaign-checks" aria-label=${title} open><summary>${title}${status}</summary>
        <p class="hint">${basis} · ${media.width}×${media.height} · ${seconds.toFixed(3)} 秒（${media.frames} 帧）。仅核对已记录条件，不代表具备活动资格。</p>
        <ul class="facts">
            ${name && html`<li>活动 ${name.value}${citation(name)}</li>`}
            ${rows.map(([label, item, ok]) => html`<li>${label} · ${ok ? "符合" : "待调整"}${citation(item)}</li>`)}
            ${manual.map(([label, item]) => html`<li>${label} · 待人工核对${citation(item)}</li>`)}
        </ul>
    </details>`;
}
