// Local listening notes. Only an explicit editor action turns a note into a subtitle.
import {h} from "../vendor/preact.module.js";
import {useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";

const html = htm.bind(h);
const keyFor = (project, id, hash) => "studio-dialogue-v1:" + JSON.stringify([project, id, hash]);
const valid = text => typeof text === "string" && text.trim() && [...text].length <= 2000
    && !text.includes("-->") && !/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(text);

function read(key) {
    const notes = JSON.parse(localStorage.getItem(key) || "{}");
    if (!notes || typeof notes !== "object" || Array.isArray(notes)) throw Error();
    return notes;
}

export function dialogueRows(project, run, rows) {
    const key = keyFor(project, run.id, run.sourceSha256);
    let notes;
    try { notes = read(key); } catch { notes = {}; }
    return rows.map(row => {
        const slot = row.startUs + ":" + row.endUs;
        const note = notes[slot];
        const corrected = note?.original === row.text && valid(note?.text) ? note.text : "";
        return {...row, dialogue: {key, slot, original: row.text, corrected}};
    });
}

export function clipCorrection(project, clip) {
    if (!project || !clip.runId || !clip.sourceSha256) return "";
    try {
        const notes = read(keyFor(project, clip.runId, clip.sourceSha256));
        // Manual plans use complete 30fps frames. Do not match a nearby or trimmed line.
        const matches = Object.values(notes).filter(note => {
            if (!valid(note?.text) || note.startUs !== clip.startUs || !Number.isSafeInteger(note.endUs)) return false;
            const frames = Math.floor((note.endUs - note.startUs) * 30 / 1e6);
            return note.endUs === clip.endUs || note.startUs + Math.ceil(frames * 1e6 / 30) === clip.endUs;
        });
        return matches.length === 1 ? matches[0].text : "";
    } catch { return ""; }
}

export function DialogueEdit({anchor, onSaved}) {
    const {key, slot, original, corrected} = anchor.dialogue;
    const [draft, setDraft] = useState(null);
    const [error, setError] = useState("");
    const save = text => {
        if (text !== null && !valid(text)) {
            setError("请填写 1–2000 字有效字幕，不含时间箭头或控制字符。");
            return;
        }
        try {
            const notes = read(key);
            if ((notes[slot]?.text || "") !== corrected || (notes[slot] && notes[slot].original !== original)) {
                setError("这句的保存记录已变化，请保留输入并重新查询。");
                return;
            }
            if (text && text !== original) notes[slot] = {original, text, startUs: anchor.startUs, endUs: anchor.endUs};
            else delete notes[slot];
            if (Object.keys(notes).length) localStorage.setItem(key, JSON.stringify(notes));
            else localStorage.removeItem(key);
        } catch { setError("本机浏览器未能保存，输入已保留，请复制后重试。"); return; }
        setError(""); setDraft(null);
        onSaved(text === original ? "" : text || "");
    };
    return html`<div class="field">
        ${draft === null ? html`<button class="btn ghost" type="button"
            onClick=${() => setDraft(corrected || original)}>${corrected ? "修改校对稿" : "校对这句"}</button>`
        : html`<p class="hint">识别原文 · ${original}</p>
            <textarea class="input" rows="2" aria-label="校对后的对白" value=${draft}
                onInput=${e => setDraft(e.currentTarget.value)}></textarea>
            <div class="actions-row">
                <button class="btn" type="button" onClick=${() => save(draft.trim())}>保存校对</button>
                ${corrected && html`<button class="btn ghost" type="button" onClick=${() => save(null)}>恢复识别原文</button>`}
                <button class="btn ghost" type="button" onClick=${() => {setDraft(null); setError("");}}>取消</button>
            </div>
            ${error && html`<p role="alert">${error}</p>`}`}
    </div>`;
}
