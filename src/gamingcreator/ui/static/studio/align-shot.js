// Keep the two pieces of the selected shot and the narration on their original clocks.
export function alignShot(plan,index,sourceSeconds,spokenSeconds) {
    const row=plan.rows[index],clip=row?.choice?.clip;
    if (!clip || !plan.local || plan.rows.length>=100 || plan.rows.some(r=>r.gap)
        || plan.effects?.some(e=>e.shot===index+1 || (e.shot===index+2 && e.transitionIn)))
        throw Error("请先补齐镜头、取消本镜动效和下镜淡化，并留出一个镜头位置。");
    const at=Math.round((sourceSeconds*1e6-clip.startUs)*30/1e6);
    const word=Math.round(spokenSeconds*30)-row.startFrame;
    if (![at,word].every(t=>Number.isSafeInteger(t) && t>=0 && t<row.frames))
        throw Error("动作和口播时间都要落在这一镜内。");
    // Split at a whole 100 ms so both pieces retain the exact frame count in microseconds.
    const split=3*Math.round(((at-word+row.frames)%row.frames)/3);
    if (Math.min(split,row.frames-split)<15) throw Error("切开后有一段不足半秒，请换一个剪点。");
    const boundary=clip.startUs+Math.round(split*1e6/30);
    function part(startUs,endUs,startFrame,frames,role) {
        const piece={...row,startFrame,frames,role,choice:{clip:{...clip,startUs,endUs}},
            why:"按动作位置拆分，保留原声时长。请检查接缝。",localMatch:false,repair:null};
        if (!(startUs<=row.witnessUs && row.witnessUs<endUs)) {
            delete piece.witnessUs;
            piece.fact="本段没有原事件的参考帧，请单独复看。";
        }
        return piece;
    }
    const rows=plan.rows.map(r=>({...r}));
    const first=row.frames-split;
    rows.splice(index,1,part(boundary,clip.endUs,row.startFrame,first,"对齐后 · 后半段"),
        part(clip.startUs,boundary,row.startFrame+first,split,"对齐后 · 前半段"));
    return {...plan,rows,review:null,aligned:true,
        effects:plan.effects?.map(e=>e.shot>index+1?{...e,shot:e.shot+1}:e)};
}

// Use a verified ASR word clock and a separately observed source frame.
// Keep the old tail if the new recording ends before this sentence does.
export function applyEvidence(plan,runs,record) {
    const {asset,rows}=plan;
    if (!plan.local || plan.aligned || record?.schemaVersion!==1 ||
        asset.receiptSha256!==record.receipt || asset.assetJobId!==record.job)
        throw Error("证据与本次录音不一致，请用这份录音重新核对。");
    const {start,end,term,anchorUs,sha}=record;
    const sources=runs.filter(r=>r.sourceSha256===sha && r.completedEligible && !r.removed);
    const index=rows.findIndex(r=>r.startFrame<=Math.round(start*30) && Math.round(end*30)<=r.startFrame+r.frames);
    const row=rows[index];
    if (sources.length!==1 || !Number.isSafeInteger(anchorUs) || !Number.isFinite(start) ||
        !Number.isFinite(end) || end<=start || !term || !row?.line.includes(term) || rows.some(r=>r.gap))
        throw Error("没有可绑定的完整词音和原片。");
    if (plan.effects?.some(e=>e.shot===index+1 || (e.shot===index+2 && e.transitionIn)))
        throw Error("请先取消本镜动效和下镜淡化。");
    const run=sources[0], clock=run.sourceClock;
    const offset=Math.round((start+end)*15)-row.startFrame;
    const startUs=anchorUs-Math.round(offset*1e6/30);
    const room=Math.floor((Math.min(run.durationUs,clock.videoEndUs)-startUs)*30/1e6);
    let frames=Math.min(row.frames,room);
    if (frames<row.frames) frames=3*Math.floor(Math.min(frames,row.frames-15)/3);
    if (startUs<clock.videoStartUs || frames<15 || frames+row.startFrame<end*30 ||
        (frames<row.frames && rows.length>=100)) throw Error("原片可用时长不足以覆盖词音。");
    const evidenceLine=record.spokenLine ? row.line.trim() : row.line.trim().replace(/^看这里，/u,"").replace(/[。！!]+$/u,"");
    const resultStart=record.resultStart??record.healthStart,resultEnd=record.resultEnd??record.healthEnd;
    if (record.reading && (evidenceLine!==(record.spokenLine||record.reading) ||
        (record.spokenLine && !(resultStart>=end && resultEnd>resultStart &&
            resultEnd*30<=row.startFrame+frames)) ||
        !Number.isSafeInteger(record.previousUs) || record.previousUs<startUs || record.previousUs>=anchorUs ||
        !Number.isSafeInteger(record.followingUs) || record.followingUs<=anchorUs ||
        record.followingUs>=startUs+Math.ceil(frames*1e6/30)))
        throw Error("数值与口播不符，或剪点没有保留前后读数。");
    const next=rows.map(r=>({...r}));
    const clip={runId:run.id,sourceSha256:sha,startUs,endUs:startUs+Math.ceil(frames*1e6/30)};
    const picked={...row,frames,url:run.videoUrl,choice:{clip},sourceClock:clock,name:run.sourceName,
        witnessUs:anchorUs,role:"原图复查",localMatch:false,repair:"按词音对齐「"+term+"」",
        fact:"本机模型复查「"+(record.reading||term)+"」，需核实画面与前后动作。",why:"原片和配音按识别时刻对齐。",
        event:null,eventId:null,primary:null,lostCue:null};
    if (record.cropPng && record.spokenLine)
        picked.resultInset={fieldKind:record.fieldKind,image:record.image,png:record.cropPng,startFrame:row.startFrame+offset,
            endFrame:Math.min(row.startFrame+frames,Math.ceil(resultEnd*30)+6)};
    const split=frames!==row.frames;
    next[index]=picked;
    if (split) {
        const old=row.choice.clip;
        next.splice(index+1,0,{...row,startFrame:row.startFrame+frames,frames:row.frames-frames,
            choice:{clip:{...old,startUs:old.startUs+frames*1e6/30}},
            localMatch:false,witnessUs:null,role:"保留原镜收尾",fact:"保留原镜后段，需检查接缝。",
            repair:null,why:"新原片已到片尾。",event:null,eventId:null,primary:null,lostCue:null});
    }
    return {...plan,rows:next,aligned:true,review:null,original:plan,
        effects:plan.effects?.map(e=>split && e.shot>index+1?{...e,shot:e.shot+1}:e)};
}

// Resolve against the untouched narration timeline. A split cannot renumber earlier shots.
export function batchEvidence(plan,runs,records) {
    if (plan.aligned) throw Error("请先撤销上次对齐。");
    const groups=new Map(), skipped=new Set();
    for (const record of records) {
        if (record.job!==plan.asset.assetJobId || record.receipt!==plan.asset.receiptSha256) continue;
        if (record.schemaVersion===2)
            for (const gap of record.gaps) skipped.add("第 "+gap.sentence+" 句 · "+gap.label+" · "+gap.reason);
        const targets=record.schemaVersion===2 ? record.targets : record.schemaVersion===1 ? [record] : [];
        for (const target of targets) {
            if (!runs.some(r=>r.sourceSha256===target.sha)) continue;
            const i=plan.rows.findIndex(r=>r.startFrame<=Math.round(target.start*30)
                && Math.round(target.end*30)<=r.startFrame+r.frames);
            if (i<0 || (target.sentence!=null && target.sentence!==i+1)) {
                skipped.add(target.term+" · 词音跨镜或位置已变");continue;
            }
            const key=JSON.stringify([target.sha,target.anchorUs,target.term,target.start,target.end]);
            if (!groups.has(i)) groups.set(i,new Map());
            if (!groups.get(i).has(key) || target.cropPng)
                groups.get(i).set(key,{...target,job:record.job,receipt:record.receipt,schemaVersion:1});
        }
    }
    let next=plan;
    const applied=[];
    for (const [i,group] of [...groups].sort(([a],[b])=>b-a)) {
        const prefix="第 "+(i+1)+" 句 · ";
        if (group.size!==1) {skipped.add(prefix+"有多个候选，请核实");continue;}
        const target=group.values().next().value;
        try {
            next=applyEvidence({...next,aligned:false,original:undefined},runs,target);
            applied.unshift(prefix+target.term);
        } catch(error) {
            skipped.add(prefix+error.message);
        }
    }
    if (!applied.length) throw Error([...skipped].join(" / ") || "当前录音和原片没有可用的复查记录。");
    return {...next,original:plan,applied,skipped:[...skipped]};
}
