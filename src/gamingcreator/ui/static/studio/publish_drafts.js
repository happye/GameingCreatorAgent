import {readSpec} from "./platform_specs.js";

const SCHEMA = "studio-publication-v1";
const ID = /^[0-9a-f]{32}$/;
const RECEIPT = /^[0-9a-f]{64}$/;
const MAX_DRAFT = 128 * 1024;
const key = (kind, identity) => `${SCHEMA}:${kind}:${JSON.stringify(identity)}`;

export function publicationDraftKey(project, pub) {
    if (!project || !pub || !ID.test(pub.renderJobId) || !RECEIPT.test(pub.expectedRenderReceiptSha256)) return null;
    const published = pub.publicationJobId != null || pub.publicationReceiptSha256 != null;
    if (published && (!ID.test(pub.publicationJobId) || !RECEIPT.test(pub.publicationReceiptSha256))) return null;
    return key("draft", [project, pub.renderJobId, pub.expectedRenderReceiptSha256,
        pub.publicationJobId ?? null, pub.publicationReceiptSha256 ?? null]);
}

function read(storageKey) {
    if (!storageKey) return null;
    try {
        const raw = localStorage.getItem(storageKey);
        if (!raw || raw.length > MAX_DRAFT) return null;
        const doc = JSON.parse(raw);
        return doc?.schema === SCHEMA ? doc.data : null;
    } catch { return null; }
}

function write(storageKey, data) {
    if (!storageKey) return undefined;
    try {
        const encoded = data === null ? null : JSON.stringify({schema: SCHEMA, data});
        if (encoded === null) localStorage.removeItem(storageKey);
        else {
            if (encoded.length > MAX_DRAFT) return undefined;
            localStorage.setItem(storageKey, encoded);
        }
        return encoded;
    } catch { return undefined; }
}

const hasText = (value, fields) => value && fields.every(field => typeof value[field] === "string");

function platformFields(draft, frames) {
    const text = Object.fromEntries(["duration", "content", "opening", "closing"]
        .filter(field => typeof draft?.[field] === "string").map(field => [field, draft[field]]));
    if (draft?.spec) text.spec = readSpec(draft.spec);
    const copy = draft?.publicationCopy;
    if (hasText(copy, ["title", "description", "tags"])) {
        text.publicationCopy = {title: copy.title, description: copy.description, tags: copy.tags};
    }
    const cut = draft?.themeCut;
    if (typeof cut?.theme === "string" && Array.isArray(cut.shots) && cut.shots.length
        && cut.shots.every(shot => shot && Number.isSafeInteger(shot.startFrame) && Number.isSafeInteger(shot.endFrame)
            && shot.startFrame >= 0 && shot.endFrame > shot.startFrame && shot.endFrame <= frames)) {
        text.themeCut = {theme: cut.theme, shots: cut.shots.map(({startFrame, endFrame}) => ({startFrame, endFrame}))};
    }
    return text;
}

export function readPublicationDraft(storageKey, frames, platforms) {
    const doc = read(storageKey);
    if (!doc) return null;
    const saved = doc.form;
    const form = hasText(saved, ["title", "description", "tags", "coverTitle"])
        && Number.isSafeInteger(saved.coverFrame) && saved.coverFrame >= 0 && saved.coverFrame < frames
        ? {title: saved.title, description: saved.description, tags: saved.tags, coverTitle: saved.coverTitle, coverFrame: saved.coverFrame}
        : null;
    const values = Object.fromEntries(platforms.flatMap(id => {
        const draft = platformFields(doc.values?.[id], frames);
        return Object.keys(draft).length ? [[id, draft]] : [];
    }));
    const selection = Array.isArray(doc.selection) ? [...new Set(doc.selection.filter(id => platforms.includes(id)))] : null;
    return {form, values, selection};
}

export function publicationDraftVersion(storageKey) {
    try { return localStorage.getItem(storageKey); } catch { return undefined; }
}

export function writePublicationDraft(storageKey, fields, expected) {
    if (!storageKey || publicationDraftVersion(storageKey) !== expected) return undefined;
    return write(storageKey, fields.form || Object.keys(fields.values).length || fields.selection ? fields : null);
}

export function lastPublicationJob(project, work, job) {
    const storageKey = key("open", [project, work || ""]);
    if (job) return write(storageKey, job);
    const saved = read(storageKey);
    return ID.test(saved?.id) && ["render", "publication"].includes(saved?.kind) ? saved : null;
}
