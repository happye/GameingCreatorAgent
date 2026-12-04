import {h} from "../vendor/preact.module.js";
import {useEffect, useRef, useState} from "../vendor/hooks.module.js";
import htm from "../vendor/htm.module.js";

const html = htm.bind(h);
const TILE = 88;

function videoEvent(video, name, signal) {
    if (signal.aborted) return Promise.resolve(false);
    return new Promise(resolve => {
        const finish = (event) => {
            clearTimeout(timeout);
            video.removeEventListener(name, finish);
            video.removeEventListener("error", finish);
            signal.removeEventListener("abort", finish);
            resolve(event?.type === name);
        };
        const timeout = setTimeout(finish, 8000);
        video.addEventListener(name, finish);
        video.addEventListener("error", finish);
        signal.addEventListener("abort", finish);
    });
}

async function sampleFrames({src, clock, duration, count, indices, signal, receive}) {
    const video = document.createElement("video");
    video.muted = true;
    video.preload = "auto";
    const canvas = document.createElement("canvas");
    canvas.width = 144;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    try {
        const loaded = videoEvent(video, "loadeddata", signal);
        video.src = src;
        if (!(await loaded) || !video.videoWidth || !video.videoHeight) return;
        canvas.height = Math.min(144, Math.max(1, Math.round(canvas.width * video.videoHeight / video.videoWidth)));
        for (const index of indices) {
            if (signal.aborted) return;
            const start = Math.max(clock.videoStartUs, Math.round(index * duration / count));
            const end = Math.min(clock.videoEndUs, Math.round((index + 1) * duration / count));
            if (start >= end) continue;
            const sample = Math.floor((start + end) / 2);
            const position = SourceClock.sourceUsToPlayerSeconds(clock, sample);
            if (position === null) continue;
            if (Math.abs(video.currentTime - position) > 0.0001) {
                const seeked = videoEvent(video, "seeked", signal);
                video.currentTime = position;
                if (!(await seeked)) return;
            }
            if (signal.aborted) return;
            ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
            receive(index, canvas.toDataURL("image/jpeg", 0.72));
        }
    } finally {
        video.removeAttribute("src");
        video.load();
    }
}

export function SourceFilmstrip({src, clock, duration, width, viewportWidth, scrollLeft, timecode, seekReady, onSeek}) {
    const count = Math.max(1, Math.ceil(width / TILE));
    const first = Math.min(count - 1, Math.max(0, Math.floor(scrollLeft / width * count) - 1));
    const last = Math.min(count - 1, Math.ceil((scrollLeft + viewportWidth) / width * count));
    const cache = useRef({count, frames: {}});
    if (cache.current.count !== count) cache.current = {count, frames: {}};
    const [, refresh] = useState(0);
    const [unavailable, setUnavailable] = useState(false);
    useEffect(() => {
        if (!src || !clock || !duration) return;
        const frames = cache.current.frames;
        const indices = Array.from({length: last - first + 1}, (_, i) => i + first).filter(index => !frames[index]);
        if (!indices.length) return;
        const abort = new AbortController();
        setUnavailable(false);
        void sampleFrames({src, clock, duration, count, indices, signal: abort.signal, receive(index, url) {
            frames[index] = url;
            refresh(value => value + 1);
        }}).catch(() => {}).finally(() => {
            if (!abort.signal.aborted && indices.some(index => !frames[index] && (index + 1) * duration / count > clock.videoStartUs
                && index * duration / count < clock.videoEndUs)) setUnavailable(true);
        });
        return () => abort.abort();
    }, [src, clock, duration, count, first, last]);
    return html`<div class="source-filmstrip" role="group" aria-label="整段原片预览">
        <div class="source-track-label">原片预览${unavailable ? " · 部分缩略图暂不可用，仍可点击定位" : ""}</div>
        <div class="source-filmstrip-images" style=${{gridTemplateColumns: `repeat(${count}, minmax(0, 1fr))`}}>
            ${Array.from({length: count}, (_, index) => {
                const start = Math.round(index * duration / count), end = Math.round((index + 1) * duration / count);
                const url = cache.current.frames[index];
                const playable = clock && end > clock.videoStartUs && start < clock.videoEndUs;
                return html`<button type="button" key=${index} disabled=${!seekReady || !playable}
                    data-start-us=${start} data-end-us=${end} aria-label=${`原片 ${timecode(start)} 至 ${timecode(end)}`}
                    onClick=${e => {
                        const rect = e.currentTarget.getBoundingClientRect();
                        const fraction = e.detail ? (e.clientX - rect.left) / rect.width : 0.5;
                        onSeek(Math.max(clock.videoStartUs, Math.min(clock.videoEndUs - 1, Math.round(start + fraction * (end - start)))));
                    }}>${url ? html`<img alt="" src=${url} />` : null}<span>${timecode(start).slice(0, 5)}</span></button>`;
            })}
        </div>
    </div>`;
}
