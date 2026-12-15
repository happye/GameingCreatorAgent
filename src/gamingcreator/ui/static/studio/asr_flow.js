// Pure request body and result fill for the existing word-level ASR job. No model download.

export function asrStartBody(projectId, runId, model, language) {
    return {projectId, runId, model, ...(language ? {language} : {})};
}

export function asrDraftFromJob(job) {
    const result = job && job.status === "finished" ? job.result : null;
    if (result && Object.hasOwn(result, "wordCount")
        && (!Number.isSafeInteger(result.wordCount) || result.wordCount <= 0)) return null;
    const runId = result ? result.runId : "";
    const resultHash = result ? result.resultHash : "";
    if (typeof runId !== "string" || !runId || typeof resultHash !== "string" || !/^[a-f0-9]{64}$/.test(resultHash)) {
        return null;
    }
    return {enabled: true, runId, resultHash};
}
