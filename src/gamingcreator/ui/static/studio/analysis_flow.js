// Pure request and jump decisions for the in-page analysis card. No network.

export function analysisStartBody(project, runId, cap, consent) {
    return {project, runId, confirmedMaxCny: cap, consent: consent === true};
}

export function analysisJumpRun(job) {
    const runId = job && job.status === "finished" && job.result ? job.result.runId : "";
    if (job?.result?.status !== "completed" || typeof runId !== "string" || !runId) return "";
    return runId;
}
