// A moving solid fill should cover part of two nearby frames. Ignore bars,
// near-white flashes and static game overlays.
function fillSize(pixels,r,g,b) {
    let size=0;
    for (let i=0;i<pixels.length;i+=3) {
        if (Math.abs(pixels[i]-r)<=10 && Math.abs(pixels[i+1]-g)<=10 && Math.abs(pixels[i+2]-b)<=10) size++;
    }
    return size/(pixels.length/3);
}

function* fills(frame) {
    for (let i=0;i<frame.length;i+=3) {
        const r=frame[i],g=frame[i+1],b=frame[i+2];
        if (Math.max(r,g,b)-Math.min(r,g,b)<18 || Math.max(r,g,b)<85) continue;
        const area=fillSize(frame,r,g,b);
        if (area<.22 || area>.9) continue;
        yield [r,g,b];
    }
}

export function movingFill(samples) {
    for (const frame of samples) {
        for (const [r,g,b] of fills(frame)) {
            const sizes=samples.map(p=>fillSize(p,r,g,b));
            if (sizes.filter(x=>x>=.06).length>=2 && Math.max(...sizes)-Math.min(...sizes)>.15) return true;
        }
    }
    return false;
}

// Sample the *cut*, including handles outside the annotated event, without uploading frames.
export async function checkFrames(rows,signal,cache=new Map()) {
    const canvas=document.createElement("canvas");
    canvas.width=16; canvas.height=9;
    const ctx=canvas.getContext("2d",{willReadFrequently:true});
    const videos=new Map(),seen=[];
    const issues=[];
    try {
        for (const [i,row] of rows.entries()) {
            if (!row.choice) continue;
            const {startUs,endUs}=row.choice.clip;
            const key=[row.url,startUs,endUs].join("|");
            if (cache.has(key)) {
                seen[i]=cache.get(key);
                continue;
            }
            let video=videos.get(row.url);
            if (!video) {
                video=document.createElement("video");
                videos.set(row.url,video);
                await SourceClock.prepare(video,new URL(row.url,location.href).href);
            }
            const read=async us=>{
                signal.throwIfAborted();
                const seconds=SourceClock.sourceUsToPlayerSeconds(row.sourceClock,Math.round(us));
                const at=await SourceClock.settle(video,seconds);
                if (at==null || Math.abs(at-seconds)>.08) throw Error("第 "+(i+1)+" 镜无法定位，请检查原片。");
                ctx.drawImage(video,0,0,16,9);
                return ctx.getImageData(0,0,16,9).data.filter((_,j)=>j%4!==3);
            };
            const times=[.15,.5,.85].map(t=>startUs+(endUs-startUs)*t);
            const samples=[];
            for (const us of times) samples.push(await read(us));
            let wipe=false;
            if ((endUs-startUs)*.35<=250000) {
                wipe=movingFill(samples);
            } else {
                // Confirm colour movement locally, never across distant scenes.
                for (const [k,frame] of samples.entries()) {
                    if (fills(frame).next().done) continue;
                    const t=times[k],delta=Math.min(180000,t-startUs,endUs-t-1);
                    wipe=movingFill([await read(t-delta),frame,await read(t+delta)]);
                    if (wipe) break;
                }
            }
            seen[i]={samples,wipe};
            cache.set(key,seen[i]);
        }
        for (let i=0;i<rows.length;i++) {
            const {samples,wipe}=seen[i]||{};
            if (!samples) { issues.push("无画面");continue; }
            const black=samples.filter(p=>p.every(x=>x<18)).length;
            const white=samples.filter(p=>p.every(x=>x>242)).length;
            const same=seen.findIndex((prev,j)=>j<i && prev && samples.every((a,k)=>
                a.reduce((sum,x,j)=>sum+Math.abs(x-prev.samples[k][j]),0)/a.length<6));
            // Water, flash effects and actual wipes can all trigger this cue.
            // Keep a scoped note without suppressing duplicate/blank-frame checks.
            const row=rows[i],clip=row.choice.clip;
            row.fillReview=wipe?{sha:clip.sourceSha256,start:clip.startUs,end:clip.endUs}:null;
            issues.push(black>=2?"黑场":white>=2?"白屏":same>=0?"与第 "+(same+1)+" 镜近似":"");
        }
        return issues;
    } finally {
        videos.forEach(v=>{v.removeAttribute("src");v.load();});
    }
}

// Closed ranges of valid start times for a half-open source cut. Leave one
// frame at either edge of detected black to allow for output clock rounding.
export function cleanRanges(item,min,max,duration) {
    let spans=item.imageUs.map(us=>[Math.max(min,us-duration+1),Math.min(max,us)]).filter(([a,b])=>a<=b);
    for (const {startUs,endUs} of item.blackIntervals||[]) {
        if (endUs+33334<=min || startUs-33334>=max+duration) continue;
        spans=spans.flatMap(([a,b])=>[[a,Math.min(b,startUs-33334-duration)],
            [Math.max(a,endUs+33334),b]]).filter(([a,b])=>a<=b);
    }
    return spans;
}

function totals(rows,issues) {
    return {gaps:rows.filter(r=>r.gap).length,bad:issues.filter(Boolean).length,
        repeated:rows.reduce((s,r)=>s+(r.repeatUs||0),0)/1e6};
}

// Reconsider each beat against all the others, including future shots. Only allow
// events approved by the second reader. Keep the exact narration clock.
export function refine(rows,candidates,issues,repeat,reserve,repairOnly=false,avoid=[]) {
    const result=rows.map(r=>({...r}));
    for (let pass=0;pass<4;pass++) {
        let changed=false;
        for (let step=0;step<rows.length;step++) {
            const i=pass%2?step:rows.length-1-step;
            const r=result[i];
            if (!r.choice || (repairOnly && !issues[i])) continue;
            const used=new Map(), near=new Map(), exact=new Set();
            result.forEach((other,j)=>{
                if (j===i || !other.choice) return;
                const c=other.choice.clip;
                reserve(used,c);
                if (Math.abs(i-j)<=2) reserve(near,c);
                exact.add([c.sourceSha256,c.startUs,c.endUs].join("/"));
            });
            const duration=r.choice.clip.endUs-r.choice.clip.startUs;
            const primary=r.primary||r.event;
            let best;
            for (const [rank,id] of [primary,...(r.alternatives||[])].entries()) {
                const {event,run,fact,url}=candidates[id-1];
                const {sourceSha256,sourceClock}=run;
                const span=Math.min(duration,event.endUs-event.startUs);
                const witness=Math.min(span,Math.max(333333,Math.round(span*.55)));
                const min=Math.max(sourceClock.videoStartUs,event.startUs+witness-duration);
                const max=Math.min(run.durationUs-duration,sourceClock.videoEndUs-duration,event.endUs-witness);
                if (min>max) continue;
                const center=Math.round((event.startUs+event.endUs-duration)/2);
                const edges=[used,near].flatMap(map=>(map.get(sourceSha256)||[]).flatMap(([a,b])=>[a-duration,b,a,b-duration]));
                const spans=cleanRanges(candidates[id-1],min,max,duration);
                const bounds=spans.flat();
                for (const x of [center,min,max,event.startUs,event.endUs-duration,r.choice.clip.startUs,...edges,...bounds]) {
                    const startUs=Math.max(min,Math.min(max,x)),endUs=startUs+duration;
                    if (!spans.some(([a,b])=>startUs>=a && startUs<=b)) continue;
                    if (exact.has([sourceSha256,startUs,endUs].join("/"))) continue;
                    if (avoid.some(plan=>{
                        const old=plan[i].choice.clip;
                        return old.sourceSha256===sourceSha256 && Math.abs(old.startUs-startUs)<Math.min(500000,duration/3);
                    })) continue;
                    const clip={sourceSha256,runId:run.id,startUs,endUs};
                    const coverage=Math.min(endUs,event.endUs)-Math.max(startUs,event.startUs);
                    const cost=repeat(used,clip)+.65*repeat(near,clip)+.45*(span-coverage)
                        +rank*(r.supporting ? duration*.16 : Math.min(180000,duration*.04))+.02*Math.abs(center-startUs)
                        +(issues[i] && rows[i].event===id ? 3*duration : 0);
                    if (!best || cost<best.cost) best={cost,clip,id,event,run,fact,url};
                }
            }
            if (!best || (best.id===r.event && best.clip.startUs===r.choice.clip.startUs)) continue;
            changed=true;
            const {id,clip,event,run,fact,url}=best;
            Object.assign(r,{event:id,primary:id===primary?undefined:primary,eventId:event.eventId,
                choice:{clip},name:run.sourceName,url,fact,sourceClock:run.sourceClock,why:"复查后选用第 "+id+" 段。"+fact});
        }
        if (!changed) break;
    }
    return result;
}

export function compareCuts(before,after,first,last) {
    const a=totals(before,first), b=totals(after,last);
    const changes=after.flatMap((r,i)=>{
        const old=before[i];
        return old.event===r.event && old.choice?.clip.startUs===r.choice?.clip.startUs?[]:
            [{shot:i+1,from:old.event,to:r.event,problem:first[i],reason:r.why}];
    });
    return {before:a,after:b,changes,issues:last};
}
