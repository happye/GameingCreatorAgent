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
