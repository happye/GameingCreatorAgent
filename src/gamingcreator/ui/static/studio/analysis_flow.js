// Pure request and jump decisions for the in-page analysis card. No network.

export function analysisStartBody(project, runId, cap, consent) {
    return {project, runId, confirmedMaxCny: cap, consent: consent === true};
}

export function analysisJumpRun(job) {
    const runId = job && job.status === "finished" && job.result ? job.result.runId : "";
    if (job?.result?.status !== "completed" || typeof runId !== "string" || !runId) return "";
    return runId;
}

// The task snapshot uses str(Decimal); preserve that exact string for POST.
// Bound the exponent before expanding powers of ten, including for corrupt input.
export function analysisCap(cap) {
    if (typeof cap !== "string" || cap.length > 64 || cap.trim() !== cap) return null;
    const match = /^\+?(\d+(?:\.\d*)?|\.\d+)(?:e([+-]?\d+))?$/i.exec(cap);
    // Preserve the previous finite, positive range check, never use the
    // approximate number for addition, rounding, display or submission.
    if (!match || !Number.isFinite(Number(cap)) || Number(cap) <= 0) return null;
    const [whole, fraction = ""] = match[1].split(".");
    const exponent = Number(match[2] || 0);
    if (!Number.isSafeInteger(exponent) || Math.abs(exponent) > 400) return null;
    const units = BigInt(whole + fraction);
    const scale = fraction.length - exponent;
    return {units, scale};
}

export function analysisQuoteTotal(caps) {
    const decimal = caps.map(analysisCap);
    if (!decimal.length || decimal.some(item => !item)) throw Error("分析费用上限无效，请重新核对。");
    const scale = Math.max(2, ...decimal.map(item => item.scale));
    const total = decimal.reduce((sum, item) => sum + item.units * 10n ** BigInt(scale - item.scale), 0n);
    const digits = total.toString().padStart(scale + 1, "0");
    const whole = BigInt(digits.slice(0, -scale)).toLocaleString("zh-CN");
    const fraction = digits.slice(-scale).replace(/0+$/, "").padEnd(2, "0");
    return whole + "." + fraction;
}
