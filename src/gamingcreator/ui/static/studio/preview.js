// Instant plan preview: play a plan's edit list straight from the source recordings,
// jumping between segments, so a plan can be watched before anything is rendered.
import "../source-clock.js";
import {useCallback, useLayoutEffect, useRef, useState} from "../vendor/hooks.module.js";

// Plan segments → playback items on an output clock (microseconds). Each item plays
// source [startUs, endUs) at `rate` (speed), taking outDurUs of output time.
export function timeline(segments, fps) {
    let out = 0;
    return segments.map((segment) => {
        const duration = segment.outputFrames * 1e6 / fps;
        const item = {...segment, rate: 1, endUs: segment.startUs + duration, outStartFrame: out, outFrames: segment.outputFrames, transitionFrames: 0, fps, outStartUs: out * 1e6 / fps, outDurUs: duration};
        out += segment.outputFrames;
        return item;
    });
}

// Output frames of an edited clip, the same integer rule the server uses.
export function clipFrames(clip, fps) {
    const {numerator, denominator} = clip.speed;
    return Number((BigInt(clip.endUs - clip.startUs) * BigInt(fps) * BigInt(denominator)) / (1000000n * BigInt(numerator)));
}

// Template positions are not evidence. Recompute them without mutating saved clips.
export function positionRole(planId, index, count, role) {
    if (planId === "live-cut") {
        const speech = role?.endsWith("优先保留原声") ? " · 优先保留原声" : "";
        return `实况${index + 1}${speech}`;
    }
    if (planId === "commentary-evidence" && role?.startsWith("解说 · ")) return role;
    if (planId === "commentary-segments" || planId === "commentary-evidence") {
        if (!index) return "开场";
        if (index === count - 1) return "结尾";
        return planId === "commentary-evidence" ? "解说画面" : `解说段${index}`;
    }
    if (planId === "guide-steps") return `第${index + 1}步`;
    return null;
}

// Editor clips → playback items on the integer export frame clock.
export function editTimeline(clips, fps, planId = "") {
    let out = 0, step = 0;
    return clips.map((clip, index) => {
        const frames = clipFrames(clip, fps);
        const duration = frames * 1e6 / fps;
        out -= clip.transitionIn?.frames || 0;
        const item = {...clip, rate: clip.speed.numerator / clip.speed.denominator, outStartFrame: out, outFrames: frames, transitionFrames: clip.transitionIn?.frames || 0, fps, outStartUs: out * 1e6 / fps, outDurUs: duration};
        const position = positionRole(planId, index, clips.length, clip.role);
        if (position) item.role = position;
        else if (clip.guideStep) {
            const proof = clip.guideStepEvidence;
            const label = proof && clip.startUs <= proof.startUs && proof.endUs <= clip.endUs ? proof.label : "";
            item.role = label ? `第${++step}步 · ${label}` : "原观察 · 当前区间未保留完整步骤依据";
        }
        out += frames;
        return item;
    });
}

export const joins = {crossfade:"交叉淡化",fadeblack:"淡黑",fadewhite:"淡白",wipeleft:"向左擦除",
    wiperight:"向右擦除",slideleft:"向左推移",slideright:"向右推移",circleopen:"圆形展开",
    dissolve:"颗粒溶解",hblur:"横向模糊",zoomin:"推近"};

// Keep the video as the audio/seek source. Use a canvas only for local pixel effects.
function paintCamera(slot, item, out) {
    if(slot.lens) slot.lens.hidden=true;
    const camera=item?.camera, v=slot.video;
    if(!camera || v.readyState<2) return;
    const n=Math.floor((out-item.outStartUs)*item.fps/1e6+1e-6);
    const {kind,start,end}=camera;
    if(n<start || n>=end) return;
    const t=(n-start)/Math.max(1,end-start-1), x=camera.x/100, y=camera.y/100;
    const clamp=(v,max)=>Math.min(max,Math.max(0,v));
    if(!["magnify","isolate"].includes(kind)) {
        const scale=1+.22*(kind==="push"?t:kind==="pull"?1-t:1);
        const cx=kind==="pan"?(x<.5?.59:.41)*(1-t)+Math.min(.59,Math.max(.41,x))*t:x;
        const offset=q=>(scale-1)/2-clamp(q*scale-.5,scale-1);
        v.style.transform+=" translate("+100*offset(cx)+"%,"+100*offset(y)+"%) scale("+scale+")";
        return;
    }
    if(!slot.lens) {
        slot.lens=document.createElement("canvas");
        v.after(slot.lens);
    }
    const panel=slot.lens, w=v.clientWidth,h=v.clientHeight;
    if(!w||!h||!v.videoWidth) return;
    panel.hidden=false;
    if(panel.width!==w) panel.width=w;
    if(panel.height!==h) panel.height=h;
    panel.style.cssText=v.style.cssText;
    Object.assign(panel.style,{position:"absolute",left:v.offsetLeft+"px",top:v.offsetTop+"px",pointerEvents:"none"});
    v.style.opacity="0";
    const ctx=panel.getContext("2d"), ratio=Math.min(w/v.videoWidth,h/v.videoHeight);
    const dw=v.videoWidth*ratio,dh=v.videoHeight*ratio,size=camera.size/100;
    const draw=()=>ctx.drawImage(v,(w-dw)/2,(h-dh)/2,dw,dh);
    ctx.save();
    ctx.fillStyle="black";ctx.fillRect(0,0,w,h);
    if(kind==="isolate")ctx.filter="blur(8px)";
    draw();ctx.filter="none";
    ctx.beginPath();ctx.rect(w*clamp(x-size/2,1-size),h*clamp(y-size/2,1-size),w*size,h*size);ctx.clip();
    if(kind==="magnify"){ctx.translate(-.7*x*w,-.7*y*h);ctx.scale(1.7,1.7);}
    draw();ctx.restore();
}

function paintJoin(video, type, t, top) {
    const style=video.style;
    style.clipPath=style.transform=style.filter=style.maskImage="";
    if (!type || type==="crossfade") return;
    style.opacity="1";
    const dir=type.endsWith("left") ? -1 : 1;
    if (type.startsWith("slide")) style.transform="translateX("+(100*dir*(top?t-1:t))+"%)";
    if (type==="fadeblack" || type==="fadewhite") {
        style.opacity=(t>=.5)===Boolean(top)?"1":"0";
        const a=Math.abs(2*t-1);
        style.filter=type==="fadeblack"?"brightness("+a+")":"contrast("+a+") brightness("+(2-a)+")";
    }
    if (type==="hblur" || type==="zoomin") {
        if(top) style.opacity=String(t);
        style.filter=type==="hblur"?"blur("+Math.sin(t*Math.PI)*12+"px)":"";
        if (!top && type==="zoomin") style.transform="scale("+(1+t)+")";
    }
    if (!top) return;
    const edge=(1-t)*100+"%";
    if(type.startsWith("wipe")) style.clipPath=dir<0?"inset(0 0 0 "+edge+")":"inset(0 "+edge+" 0 0)";
    if(type==="circleopen") style.clipPath="circle("+71*t+"% at center)";
    if(type==="dissolve") {
        const grain=document.createElement("canvas");
        grain.width=grain.height=64;
        const ctx=grain.getContext("2d");
        for(let i=0;i<4096;i++) if ((Math.sin(i*123.456)*10000%1+1)%1<t) ctx.fillRect(i%64,i>>6,1,1);
        style.maskImage="url("+grain.toDataURL()+")";
    }
}

// Source targets and linear dissolve weights share one output clock.
export function compositionAt(items, outUs) {
    const active = items.flatMap((item, index) => outUs >= item.outStartUs
        && outUs < item.outStartUs + item.outDurUs ? [{index, item}] : []);
    const incoming = active[1]?.item;
    const overlap = incoming ? incoming.transitionFrames * 1e6 / incoming.fps : 0;
    const progress = overlap ? Math.min(1, Math.max(0, (outUs - incoming.outStartUs) / overlap)) : 0;
    return active.map(({index, item}, layer) => ({index,
        sourceUs: (item.sourceClock?.originUs || 0) + item.startUs
            + (outUs - item.outStartUs) * (item.rate || 1),
        gain: incoming ? (layer ? progress : 1 - progress) : 1,
        opacity: layer ? progress : 1, layer
    }));
}

// Back-to-back segments of one source play as one continuous shot.
export function shots(items) {
    const groups = [];
    for (const item of items) {
        const last = groups.at(-1), tail = last?.items.at(-1);
        const continuous = tail && tail.runId === item.runId && Math.abs(item.startUs - (tail.startUs + tail.outDurUs)) <= 250000;
        if (continuous) { last.items.push(item); last.outDurUs += item.outDurUs; }
        else groups.push({outStartUs: item.outStartUs, outDurUs: item.outDurUs, items: [item]});
    }
    return groups;
}

function waitMedia(video, signal, complete, message) {
    if (signal.aborted) return Promise.reject(new DOMException("Cancelled", "AbortError"));
    if (complete()) return Promise.resolve();
    const expected = video.getAttribute("src") || "";
    const matches = () => {
        const now = video.getAttribute("src") || "";
        if (now !== expected) return false;
        if (!video.currentSrc) return true;
        try { return new URL(video.currentSrc, location.href).href === new URL(expected, location.href).href; }
        catch { return true; }
    };
    return new Promise((resolve, reject) => {
        const events = ["loadedmetadata", "seeked", "canplay", "loadeddata", "progress", "durationchange"];
        const cleanup = () => {
            clearTimeout(timer);
            events.forEach(name => video.removeEventListener(name, check));
            video.removeEventListener("error", fail); signal.removeEventListener("abort", abort);
        };
        const check = () => { if (complete()) { cleanup(); resolve(); } };
        const fail = () => {
            if (!matches()) return;
            cleanup();
            const reason = globalThis.SourceClock?.proxyLoadReason?.(video) || "proxy_http_failed";
            reject(Object.assign(new Error(message), {proxyFailReason: reason, mediaError: video.error}));
        };
        const abort = () => { cleanup(); reject(new DOMException("Cancelled", "AbortError")); };
        const timer = setTimeout(fail, 8000);
        events.forEach(name => video.addEventListener(name, check));
        video.addEventListener("error", fail); signal.addEventListener("abort", abort);
    });
}

function mediaReady(video, signal, metadata = false, target = null) {
    return waitMedia(video, signal, () => metadata ? video.readyState >= 1
        : !video.seeking && video.readyState >= 3
            && (target === null || Math.abs(video.currentTime - target) <= .015),
    "素材无法定位到所选片段，请导出成片后观看");
}

function seekableTarget(video, signal, target) {
    if (Number.isFinite(video.duration) && target > video.duration) {
        return Promise.reject(new Error("所选片段超出素材可播放范围，请导出成片后观看"));
    }
    return waitMedia(video, signal, () => {
        for (let index = 0; index < video.seekable.length; index++) {
            if (video.seekable.start(index) <= target && video.seekable.end(index) >= target) return true;
        }
        return false;
    }, "素材无法读取所选片段，请导出成片后观看");
}

class PlanPlayback {
    constructor(videos, items, urlFor, publish, disabled) {
        Object.assign(this, {items, urlFor, publish, disabled, error: disabled, run: 0, live: false, out: 0, proxyHttpFailed: new Set(), proxyFailReason: ""});
        this.slots = videos.map(video => {
            video.dataset.previewSlot = "";
            video.style.opacity = "0";
            return {video, index: -1, ready: false, loading: false, run: -1};
        });
        this.total = items.length ? items.at(-1).outStartUs + items.at(-1).outDurUs : 0;
        this.listeners = [];
        for (const slot of this.slots) for (const name of ["waiting", "seeking", "canplay", "seeked", "playing", "timeupdate"]) {
            const fn = () => this.event(slot, name);
            slot.video.addEventListener(name, fn);
            this.listeners.push(() => slot.video.removeEventListener(name, fn));
        }
    }
    state(buffering = false) { if (this.disposed) return; this.publish({outUs: this.out, totalUs: this.total, playing: this.live, buffering, error: this.error || "", proxyHttpFallback: this.proxyHttpFailed.size > 0, proxyFailReason: this.proxyFailReason || ""}); }
    active() {
        return compositionAt(this.items, this.out).map(part => part.index);
    }
    previewOriginalUrl(url) {
        if (!url) return url;
        try {
            const parsed = new URL(url, location.href);
            if (parsed.searchParams.get("proxy") !== "1") return url;
            parsed.searchParams.delete("proxy");
            return parsed.pathname + parsed.search + parsed.hash;
        } catch { return url; }
    }
    async prepare(slot, index, run, allowProxy = true) {
        slot.pending?.abort();
        const controller = new AbortController(); slot.pending = controller;
        slot.index = index; slot.ready = false; slot.loading = true; slot.error = ""; slot.run = run;
        const video = slot.video, item = this.items[index];
        const offered = this.urlFor(item.runId);
        const blocked = !allowProxy || this.proxyHttpFailed.has(item.runId);
        const src = blocked ? this.previewOriginalUrl(offered) : offered;
        video.pause(); video.style.opacity = "0";
        video.studioAudioGraph ? video.studioAudioGraph.slot(video, 0) : video.volume = 0;
        if (video.getAttribute("src") !== src) { video.src = src; video.load(); }
        try {
            await mediaReady(video, controller.signal, true);
            if (run !== this.run) return;
            video.playbackRate = item.rate || 1;
            const target = ((item.sourceClock?.originUs || 0) + item.startUs
                + Math.max(0, this.out - item.outStartUs) * (item.rate || 1)) / 1e6;
            if (target > 0) await seekableTarget(video, controller.signal, target);
            if (run !== this.run) return;
            if (Math.abs(video.currentTime - target) > .015) video.currentTime = target;
            await mediaReady(video, controller.signal, false, target);
            if (run === this.run) { slot.ready = true; slot.loading = false; if (this.live) { this.paint(); this.resume(); } }
        } catch (error) {
            if (run !== this.run || error.name === "AbortError") throw error;
            const usedProxy = typeof src === "string" && src.includes("proxy=1");
            if (usedProxy && !this.proxyHttpFailed.has(item.runId)) {
                this.proxyHttpFailed.add(item.runId);
                this.proxyFailReason = error.proxyFailReason || "proxy_http_failed";
                return this.prepare(slot, index, run, false);
            }
            if (!usedProxy && error.mediaError && globalThis.SourceClock?.playbackErrorText) {
                throw new Error(SourceClock.playbackErrorText(error.mediaError));
            }
            throw error;
        }
    }
    stop() {
        this.slots[0].video.studioAudioGraph?.reset();
        this.run++; this.live = false; cancelAnimationFrame(this.frame);
        this.slots.forEach(slot => {
            slot.lens?.remove(); slot.lens=null;
            slot.pending?.abort(); slot.video.pause();
            slot.index = -1; slot.ready = false; slot.loading = false; slot.run = -1; slot.error = "";
        });
        this.state();
    }
    dispose() { this.disposed = true; this.stop(); this.listeners.forEach(remove => remove()); }
    async seek(target, play = false) {
        if (this.disabled || !this.items.length) return;
        this.stop(); this.error = ""; const run = this.run;
        this.slots.forEach(slot => {
            slot.video.style.opacity = "0"; slot.video.dataset.previewGain = "0"; slot.video.studioAudioGraph ? slot.video.studioAudioGraph.slot(slot.video, 0) : slot.video.volume = 0;
        });
        this.out = Math.max(0, Math.min(target, this.total - 1)); this.state(true);
        try {
            await Promise.all(this.active().map((index, n) => this.prepare(this.slots[n], index, run)));
            if (run !== this.run) return;
            this.live = play; this.paint(); this.state();
            if (play) { this.resume(); this.loop(); }
            this.preload();
        } catch (error) { if (run === this.run) this.fail(error.message); }
    }
    fail(message) { this.error = message; this.stop(); }
    preload() {
        const active = this.active(), next = Math.max(...active) + 1;
        if (!this.items[next] || this.slots.some(slot => slot.index === next && slot.run === this.run && (slot.loading || slot.ready))) return;
        const slot = this.slots.find(candidate => !active.includes(candidate.index));
        if (!slot) return;
        const run = this.run;
        void this.prepare(slot, next, run).catch(error => {
            if (run !== this.run || error.name === "AbortError") return;
            slot.error = error.message; slot.loading = false;
            if (this.active().includes(slot.index)) this.fail(slot.error);
        });
    }
    event(slot, name) {
        if (slot.loading || !this.active().includes(slot.index)) return;
        if (name === "waiting" || name === "seeking") {
            slot.ready = false; this.slots.forEach(other => other.video.pause());
            this.slots[0].video.studioAudioGraph?.enable(false);
            if (this.live) this.state(true);
        } else if (["canplay", "seeked", "playing"].includes(name)) {
            if (!slot.video.seeking && slot.video.readyState >= 3) slot.ready = true;
            if (this.live) this.resume();
        } else this.tick();
    }
    resume() {
        const required = this.active().map(index => this.slots.find(slot => slot.index === index));
        const failed = required.find(slot => slot?.error);
        if (failed) { this.fail(failed.error); return false; }
        if (required.some(slot => !slot?.ready)) {
            this.slots[0].video.studioAudioGraph?.enable(false);
            this.slots.forEach(slot => slot.video.pause()); this.state(true); return false;
        }
        this.slots[0].video.studioAudioGraph?.enable(this.live);
        this.state();
        const run = this.run;
        for (const slot of required) if (slot.video.paused) {
            void slot.video.play().catch(error => {
                if (run !== this.run || !this.live || error.name === "AbortError") return;
                this.fail(error.message || "素材无法播放");
            });
        }
        return true;
    }
    paint() {
        const composition = compositionAt(this.items, this.out);
        for (const slot of this.slots) {
            const part = composition.find(part => part.index === slot.index);
            slot.video.style.opacity = String(part?.opacity || 0);
            const join=composition[1];
            paintJoin(slot.video,part && join && this.items[join.index].transitionIn?.type,join?.gain,part?.layer);
            slot.video.style.zIndex = String(part ? part.layer + 2 : 1);
            paintCamera(slot,part && this.items[part.index],this.out);
            slot.video.dataset.previewGain = String(part?.gain || 0);
            if (slot.video.studioAudioGraph) slot.video.studioAudioGraph.slot(slot.video, part?.gain || 0);
            else slot.video.volume = part ? Math.min(1, Number(slot.video.dataset.sourceLevel ?? 1) * part.gain) : 0;
            if (!part) slot.video.pause();
        }
    }
    alignRequired() {
        for (const part of compositionAt(this.items, this.out)) {
            const slot = this.slots.find(slot => slot.index === part.index);
            if (!slot?.ready) continue;
            const tolerance = (this.items[part.index].rate || 1) / (this.items[part.index].fps || 30);
            if (Math.abs(slot.video.currentTime - part.sourceUs / 1e6) <= tolerance) continue;
            slot.ready = false; slot.video.currentTime = part.sourceUs / 1e6;
        }
    }
    tick() {
        if (!this.live) return;
        const indices = this.active(), master = this.slots.find(slot => slot.index === indices[0]);
        if (!master?.ready || !this.resume()) return;
        const item = this.items[master.index];
        const proposed = item.outStartUs + (master.video.currentTime * 1e6
            - (item.sourceClock?.originUs || 0) - item.startUs) / (item.rate || 1);
        const boundary = this.items[master.index + 1]?.outStartUs;
        if (boundary !== undefined && proposed >= boundary && !indices.includes(master.index + 1)) {
            this.out = boundary;
            if (!this.resume()) { if (!this.live) return; this.slots.forEach(slot => slot.video.pause()); this.state(true); return; }
        } else this.out = Math.max(this.out, proposed);
        if (this.out >= this.total) { this.out = this.total; this.stop(); return; }
        this.alignRequired(); this.paint();
        if (!this.resume()) return;
        this.state(); this.preload();
    }
    loop() { this.frame = requestAnimationFrame(() => { this.tick(); if (this.live) this.loop(); }); }
}

export function usePlanPlayer(videoRef, items, urlFor, secondRef, disabled = "", active = true) {
    const [state, setState] = useState({outUs: 0, totalUs: 0, playing: false, buffering: false});
    const engine = useRef(null);
    const keepRef = useRef(null);
    const itemsRef = useRef(items);
    useLayoutEffect(() => {
        if (!active) {
            if (keepRef.current) keepRef.current.live = false;
            return;
        }
        const first = videoRef.current;
        if (!first) return;
        const second = secondRef?.current || first.cloneNode(false);
        if (!secondRef) first.after(second);
        const keep = keepRef.current && itemsRef.current === items ? keepRef.current : null;
        itemsRef.current = items;
        const player = new PlanPlayback([first, second], items, urlFor, setState, disabled);
        engine.current = player;
        if (keep) void player.seek(keep.out, keep.live);
        else player.state();
        return () => {
            keepRef.current = {out: player.out, live: player.live};
            player.dispose();
            engine.current = null;
            if (!secondRef) second.remove();
        };
    }, [items, urlFor, disabled, active]);
    const seek = useCallback((target, play = false) => engine.current?.seek(target, play), []);
    const stop = useCallback(() => engine.current?.stop(), []);
    const toggle = useCallback(() => {
        const player = engine.current;
        if (player?.live) player.stop();
        else if (player) void player.seek(player.out >= player.total - 50000 ? 0 : player.out, true);
    }, []);
    return {...state, seek, stop, toggle};
}
