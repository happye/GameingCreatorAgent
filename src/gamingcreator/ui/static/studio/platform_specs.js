// Local export overrides belong to one publication draft, never to the preset on disk.
import {h} from "../vendor/preact.module.js";
import htm from "../vendor/htm.module.js";

const html = htm.bind(h);
const fields = [
    ["video", "width", "视频宽度"], ["video", "height", "视频高度"], ["video", "fit", "视频适配"],
    ["cover", "width", "封面宽度"], ["cover", "height", "封面高度"], ["cover", "fit", "封面适配"],
    ["limits", "maxBytes", "最大文件字节数"], ["limits", "minDurationMs", "最短时长（毫秒）"],
    ["limits", "maxDurationMs", "最长时长（毫秒）"], ["limits", "titleMaxChars", "标题最多字数"],
    ["limits", "descriptionMaxChars", "简介最多字数"], ["limits", "tagMaxCount", "最多标签数"],
    ["limits", "requiredTags", "必需标签（每行一个）"],
];
const defaults = profile => Object.fromEntries(fields.map(([group, key]) => {
    const value = profile.Fields[group]?.[key];
    return [group + "." + key, Array.isArray(value) ? value.join("\n") : String(value ?? "")];
}));
const identity = profile => JSON.stringify([profile.Platform, profile.RuleVersion, profile.UpdatedAt, defaults(profile)]);

// Only accept known fields and types. Keep incomplete inputs so users can correct them after reload.
export function readSpec(spec) {
    if (!spec) return null;
    if (typeof spec.base !== "string" || typeof spec.id !== "string" || !/^[a-f0-9]{32}$/.test(spec.id)
        || typeof spec.updated !== "string" || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/.test(spec.updated)
        || !fields.every(([group, key]) => typeof spec.values?.[group + "." + key] === "string")) return {invalid: true};
    return {base: spec.base, id: spec.id, updated: spec.updated,
        values: Object.fromEntries(fields.map(([g, k]) => [g + "." + k, spec.values[g + "." + k]]))};
}

export function configureSpec(profile, draft) {
    if (!draft) return {profile};
    const spec = readSpec(draft);
    const fail = error => ({profile, error});
    if (spec.invalid || spec.base !== identity(profile)) return fail("规格草稿已损坏或本机预设已变，请恢复预设后重新核对。");
    const next = structuredClone(profile);
    for (const [group, key, label] of fields) {
        const raw = spec.values[group + "." + key].trim();
        let value;
        if (key === "requiredTags") {
            value = raw.split("\n").map(t => t.trim()).filter(Boolean);
            if (value.length > 100 || value.some(t => [...t].length > 200 || /\p{Cs}/u.test(t))) {
                return fail("必需标签最多 100 个，每个最多 200 字。");
            }
        } else if (key === "fit") {
            if (!["pad", "crop"].includes(raw)) return fail(label + "须选择补边或裁切。");
            value = raw;
        } else if (group === "limits") {
            if (raw && (!/^\d+$/.test(raw) || Number(raw) > 1e12)) return fail(label + "请填 0 到 1000000000000 的整数或留空。");
            value = raw ? Number(raw) : null;
        } else {
            value = Number(raw);
            if (!/^\d+$/.test(raw) || value < 16 || value > 3840 || value % 2) return fail(label + "请填 16 到 3840 的偶数。");
        }
        next.Fields[group][key] = value;
    }
    const {minDurationMs, maxDurationMs} = next.Fields.limits;
    if (minDurationMs != null && maxDurationMs != null && minDurationMs > maxDurationMs) return fail("最短时长不能超过最长时长。");
    if (JSON.stringify(next.Fields) === JSON.stringify(profile.Fields)) return {profile};
    next.RuleVersion = profile.RuleVersion.slice(0, 160) + "-edited-" + spec.id;
    next.UpdatedAt = spec.updated;
    return {profile: next};
}

export function PlatformSpecEditor({name, preset, profile, draft, disabled, onChange}) {
    if (!preset.Fields?.video || !preset.Fields?.cover || !preset.Fields?.limits) return null;
    const initial = defaults(preset);
    const stale = !!draft && draft.base !== identity(preset);
    const values = draft?.values || initial;
    const change = (key, value) => {
        const next = {...values, [key]: value};
        onChange(Object.keys(initial).every(k => next[k] === initial[k]) ? null :
            {base: identity(preset), id: crypto.randomUUID().replaceAll("-", ""), updated: new Date().toISOString(), values: next});
    };
    return html`<details>
        <summary>${name} 导出规格</summary>
        <p class="hint">${preset.Source?.label} · ${profile.RuleVersion} · ${profile.UpdatedAt} · ${preset.Fields.video.codec} / ${preset.Fields.video.pixelFormat}</p>
        <p class="hint">仅此发布版本的草稿。修改后生成独立配置，旧包不变。尺寸用偶数像素；限值留空表示未配置，0 是实际限制。</p>
        <fieldset disabled=${disabled || stale} class="actions-row">
        ${fields.map(([group, key, label]) => {
            const field = group + "." + key;
            const update = e => change(field, e.currentTarget.value);
            return html`<label class="form-row" key=${field}>${name} ${label}
                ${key === "fit" ? html`<select class="select" aria-label=${name + " " + label} value=${values[field]} onChange=${update}>
                    <option value="pad">完整画面（补边）</option><option value="crop">填满画面（裁切）</option></select>`
                : key === "requiredTags" ? html`<textarea class="input" rows="2" placeholder="未配置" value=${values[field]} onInput=${update}></textarea>`
                : html`<input class="input" inputmode="numeric" maxlength="16" placeholder=${group === "limits" ? "未配置" : "必填"}
                    value=${values[field]} onInput=${update} />`}
            </label>`;
        })}
        </fieldset>
        <button type="button" class="btn ghost" disabled=${disabled || !draft} onClick=${() => onChange(null)}>恢复${name}预设</button>
    </details>`;
}
