// A recording is identified by its source bytes; analysis attempts remain separate versions.
export function groupRecordings(runs) {
    const groups = new Map();
    for (const run of runs) {
        const key = run.sourceSha256 || run.mediaId || run.id;
        if (!groups.has(key)) groups.set(key, {key, runs: []});
        groups.get(key).runs.push(run);
    }
    return [...groups.values()];
}

// The bulk shortcut should never schedule two models for the same recording.
export function pendingRecordings(runs) {
    return groupRecordings(runs).flatMap(({runs: versions})=>{
        if (versions.some(r=>r.completedEligible)) return [];
        const pending=versions.filter(r=>r.preparedPreview);
        // Same-model tasks can have distinct samples and separate reuse offers.
        if (new Set(pending.map(r=>r.analysisModel)).size<2) return pending;
        return [pending.find(r=>r.status==="pending") || pending[0]];
    });
}

export function recordingRuns(runs, selectedId) {
    const selected = new Set(Array.isArray(selectedId) ? selectedId : [selectedId]);
    return groupRecordings(runs).map((group) => group.runs.find((r) => selected.has(r.id) && r.completedEligible)
        || group.runs.find((r) => r.completedEligible)).filter(Boolean);
}

// A cut is an editable choice around an observation, never a change to model evidence.
export function clipSelection(event, durationUs) {
    if (event.analysisStartUs !== undefined) return event;
    const selection = {...event, analysisStartUs: event.startUs, analysisEndUs: event.endUs, sourceDurationUs: durationUs};
    if (!Number.isSafeInteger(durationUs) || durationUs <= 0 || event.endUs - event.startUs >= 3000000) return selection;
    const width = Math.min(3000000, durationUs), middle = Math.floor((event.startUs + event.endUs) / 2);
    selection.startUs = Math.min(Math.max(0, middle - Math.floor(width / 2)), durationUs - width);
    selection.endUs = selection.startUs + width;
    return selection;
}


export function availableVersions(runs) {
    const key = row => row.sourceSha256 && row.analysisKey ? row.sourceSha256 + "/" + row.analysisKey : row.id;
    const seen = new Set(runs.filter(r=>!r.removed && r.completedEligible).map(key));
    return runs.filter(r=>{
        if (r.removed || !r.preparedPreview || r.status!=="pending") return true;
        if (seen.has(key(r))) return false;
        seen.add(key(r));
        return true;
    });
}
