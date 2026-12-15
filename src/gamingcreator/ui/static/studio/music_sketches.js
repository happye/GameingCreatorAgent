// Offline, original practice loops. Preview the very bytes that can later be registered;
// never use the importer's rights checkbox or give this component a timeline mutator.
import {h} from "../vendor/preact.module.js";
import {useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";
import {api} from "./api.js";

const html = htm.bind(h);
const RATE = 48000;
const SKETCHES = [
    {title: "晚风 · 96 BPM（本机试音）", bpm: 96,
        // Bass and close upper voicings, in MIDI semitones.
        chords: [[41, 57, 60, 64], [40, 55, 59, 62], [38, 53, 57, 60], [43, 55, 59, 64]]},
    {title: "跃迁 · 120 BPM（本机试音）", bpm: 120,
        chords: [[38, 57, 62, 65], [34, 58, 62, 65], [41, 57, 60, 65], [36, 55, 60, 64]]},
];

// Short attack and release on every note, including both sides of the loop seam.
function note(kind, midi, length) {
    const samples = new Float32Array(length);
    const hz = 440 * 2 ** ((midi - 69) / 12);
    const attack = kind === "pad" ? 0.1 : 0.003;
    const decay = {pad: 0.6, bass: 2, bell: 6, kick: 15, hat: 51, snare: 23}[kind];
    let seed = 859;
    for (let i = 0; i < length; ++i) {
        const t = i / RATE;
        const phase = 2 * Math.PI * hz * t;
        let signal;
        if (kind === "kick") {
            signal = Math.sin(2 * Math.PI * (53 * t + 4 * (1 - Math.exp(-42 * t))));
        } else if (kind === "hat" || kind === "snare") {
            seed = Math.imul(seed, 1664525) + 1013904223 | 0;
            signal = seed / 2147483648;
            if (kind === "snare") signal += 0.5 * Math.sin(phase);
        } else {
            signal = Math.sin(phase) + 0.23 * Math.sin(phase * 2);
            if (kind === "bell") signal += 0.18 * Math.sin(phase * 3.01);
        }
        samples[i] = signal * Math.exp(-decay * t)
            * Math.min(1, t / attack, (length - 1 - i) / (RATE * 0.055));
    }
    return samples;
}

function wav(mix) {
    const bytes = new ArrayBuffer(44 + 2 * mix.length);
    const data = new DataView(bytes);
    const tag = (at, text) => [...text].forEach((c, i) => data.setUint8(at + i, c.charCodeAt(0)));
    tag(0, "RIFF");
    data.setUint32(4, bytes.byteLength - 8, true);
    tag(8, "WAVEfmt ");
    data.setUint32(16, 16, true);
    data.setUint16(20, 1, true);
    data.setUint16(22, 1, true);
    data.setUint32(24, RATE, true);
    data.setUint32(28, 2 * RATE, true);
    data.setUint16(32, 2, true);
    data.setUint16(34, 16, true);
    tag(36, "data");
    data.setUint32(40, bytes.byteLength - 44, true);
    for (let i = 0; i < mix.length; ++i) {
        data.setInt16(44 + 2 * i, Math.round(29500 * Math.tanh(mix[i])), true);
    }
    return bytes;
}

async function compose({bpm, chords}, current) {
    const step = RATE * 30 / bpm; // eighth notes, exact samples for both tempos
    const mix = new Float32Array(step * 8 * 16);
    const cache = new Map();
    const play = (kind, midi, at, steps, gain) => {
        const key = [kind, midi, steps].join(":");
        if (!cache.has(key)) cache.set(key, note(kind, midi, step * steps));
        const wave = cache.get(key);
        const start = at * step;
        for (let i = 0; i < wave.length; ++i) mix[start + i] += wave[i] * gain;
    };
    const fast = bpm === 120;
    for (let bar = 0; bar < 16; ++bar) {
        // Yield between bars so that leaving the inspector can cancel the work.
        await new Promise(resolve => setTimeout(resolve, 0));
        if (!current()) return null;
        const start = bar * 8, section = Math.floor(bar / 4);
        const [root, ...voicing] = chords[bar % 4];
        const arp = section % 2 ? [1, 2, 0, 2, 1, 0, 2, 1] : [0, 1, 2, 1, 0, 2, 1, 2];
        for (const pitch of voicing) play("pad", pitch, start, 8, 0.067);
        play("bass", root, start, 3, 0.25);
        play("bass", root + (section === 2 ? 7 : 0), start + 4, 2, 0.2);
        if (fast || bar % 2) play("bass", root + 12, start + 7, 1, 0.13);
        for (let i = 0; i < 8; ++i) {
            const at = start + i;
            if (fast || i % 2 === 0 || (i === 7 && bar % 4 === 3)) {
                play("bell", voicing[arp[i]] + (section === 2 || i === 4 ? 12 : 0),
                    at, fast || i === 7 ? 1 : 2, i % 2 ? 0.085 : 0.15);
            }
            if (i % (fast ? 2 : 4) === 0) play("kick", 0, at, 1, fast ? 0.43 : 0.31);
            if (i % 4 === 2 && (fast || section)) play("snare", 55, at, 1, 0.12);
            if (i % 2 && (fast || bar % 4 !== 0)) play("hat", 0, at, 1, i % 4 === 1 ? 0.092 : 0.062);
        }
    }
    return wav(mix);
}

export function scoreForSpeech(asset) {
    const letters = [...asset.text.replace(/[^\p{L}\p{N}]/gu, "")].length;
    // A dense script gets the less busy bed. This is only a pacing heuristic.
    return SKETCHES[letters * asset.sampleRate / asset.sampleCount >= 4 ? 0 : 1];
}

export async function prepareSketch(song, current) {
    const bytes = await compose(song, current);
    if (!bytes || !current()) return null;
    const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    return {bytes, sha: [...hash].map(n => n.toString(16).padStart(2, "0")).join("")};
}

export function registeredSketch(tracks, preview) {
    return preview && tracks.find(row => row.mediaSha256 === preview.sha && row.licenseStatus === "unknown");
}

export async function registerSketch(song, preview, readBase64, check) {
    const dataBase64 = await readBase64(new Blob([preview.bytes], {type: "audio/wav"}));
    check();
    const track = await api("/api/creation/music", {}, {body: {
        fileName: `studio-synth-v1-${song.bpm}.wav`, title: song.title, dataBase64, licenseStatus: "unknown",
    }});
    if (track.mediaSha256 !== preview.sha || track.licenseStatus !== "unknown") {
        throw new Error("曲库回执与试听内容不一致，请核对曲库。");
    }
    return track;
}

export function useAudition(enabled) {
    const active = useRef(null);
    const [phase, setPhase] = useState("");
    const [preview, setPreview] = useState(null);
    const [error, setError] = useState("");
    const close = () => {
        const ctx = active.current;
        active.current = null;
        if (ctx && ctx.state !== "closed") void ctx.close();
    };
    const stop = () => { close(); setPhase(""); };
    const reset = () => { stop(); setPreview(null); setError(""); };
    useLayoutEffect(() => {
        if (!enabled) stop();
        const hide = () => { if (document.hidden) stop(); };
        document.addEventListener("visibilitychange", hide);
        return () => { document.removeEventListener("visibilitychange", hide); close(); };
    }, [enabled]);
    const listen = async (song, prepared = null) => {
        if (!enabled || active.current) return;
        setError("");
        setPhase("合成中…");
        let ctx;
        const current = () => active.current === ctx;
        try {
            ctx = new AudioContext({sampleRate: RATE});
            active.current = ctx;
            await ctx.resume();
            if (!current()) return;
            const rendered = prepared || preview || await prepareSketch(song, current);
            if (!rendered || !current()) return;
            const source = ctx.createBufferSource();
            source.buffer = await ctx.decodeAudioData(rendered.bytes.slice(0));
            if (!current()) return;
            source.connect(ctx.destination);
            source.onended = () => { if (current()) stop(); };
            source.start();
            setPreview(rendered);
            setPhase("正在试听");
        } catch (reason) {
            if (!ctx || current()) {
                reset();
                setError(`本机试听失败：${reason.message}`);
            }
        }
    };
    return {phase, preview, error, listen, stop, reset};
}

export function MusicSketches({music, disabled, readBase64}) {
    const [song, setSong] = useState(SKETCHES[0]);
    const [open, setOpen] = useState(false);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState("");
    const pending = useRef(false);
    const {phase, preview, error: audioError, listen, stop, reset} = useAudition(open && !disabled);
    const existing = registeredSketch(music.tracks, preview);
    const blocked = !preview || !!existing || disabled || saving || music.refreshing || !!music.error;
    const add = async () => {
        if (blocked || pending.current) return;
        pending.current = true;
        stop();
        setSaving(true);
        setError("");
        try {
            const track = await registerSketch(song, preview, readBase64, () => {});
            await music.reload(track);
        } catch (reason) {
            setError(`登记未确认：${reason.message}`);
            await music.reload();
        } finally {
            pending.current = false;
            setSaving(false);
        }
    };
    return html`<details class="group" onToggle=${e => setOpen(e.currentTarget.open)}>
        <summary>本机合成试音</summary>
        <p class="hint">只在本机合成，不收费。仅供内部试音，授权未知。登记后各项目共享，不自动配乐。</p>
        <label class="form-row">试音曲目<select class="select" value=${song.bpm} disabled=${saving}
            onChange=${e => {
                reset(); setError("");
                setSong(SKETCHES.find(item => String(item.bpm) === e.currentTarget.value));
            }}>
            ${SKETCHES.map(item => html`<option value=${item.bpm}>${item.title} · ${3840 / item.bpm} 秒</option>`)}
        </select></label>
        <div class="actions-row">
            <button type="button" class="btn ghost" disabled=${disabled || saving || !open}
                onClick=${phase ? stop : () => listen(song)}>${phase ? "停止试听" : "生成并试听"}</button>
            <button type="button" class="btn" disabled=${blocked} onClick=${add}>加入本机曲库</button>
        </div>
        ${phase && html`<p class="hint" role="status">${phase}</p>`}
        ${saving ? html`<p class="hint" role="status">正在登记…</p>`
            : existing && html`<p class="hint" role="status">本机曲库已有「${existing.title}」。要使用，请在上方「配乐」中手动选择。</p>`}
        ${(error || audioError || music.error) && html`<p class="note warn" role="alert">${error || audioError || music.error}</p>`}
    </details>`;
}
