"use strict";
(() => {
    const $ = (id) => document.getElementById(id);
    const state = {project: "", job: "", epoch: 0, view: 0, timer: null, selected: null, busy: false, editor: null, editing: false, dirty: false, intents: {}, publication: null};
    let musicTracks = [];
    let platformProfiles = [], packageProfile = null;
    let musicNotice = "正在读取本地曲库…";
    const defaultMix = () => ({bgm: null, sourceGainDb: 0, ducking: "off"});
    const labels = {pending: "等待开始", running: "正在处理", completed: "已完成", failed: "失败", interrupted: "已中断"};
    function node(tag, text) { const el = document.createElement(tag); el.textContent = text; return el; }
    function notice(message) { $("notice").textContent = message; }
    function humanTime(value) { const time = new Date(value); return Number.isNaN(time.getTime()) ? "时间未知" : time.toLocaleString("zh-CN", {hour12: false}); }
    function save() { try { localStorage.setItem("creation-workspace-v1", JSON.stringify({project: state.project, job: state.job})); } catch { /* Storage may be disabled. */ } }
    async function api(url, body) {
        const response = await fetch(url, body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {});
        const data = await response.json();
        if (!response.ok) {
            const failure = new Error(typeof data.error === "string" ? data.error : data.error?.message || data.message || `请求失败 (${response.status})`);
            failure.code = data.code;
            if (data.code === "creation.revision_conflict") failure.comparison = data.comparison;
            throw failure;
        }
        return data;
    }
    function requestId(kind, payload) {
        const key = JSON.stringify(payload);
        if (state.intents[kind]?.key !== key) {
            const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (v) => v.toString(16).padStart(2, "0")).join("");
            state.intents[kind] = {key, id};
        }
        return state.intents[kind].id;
    }
    function controls() {
        $("generate-package").disabled = state.busy || !packageProfile || !state.publication?.publicationJobId || !state.publication?.publicationReceiptSha256;
        $("save-publication").disabled = state.busy || !state.publication;
        $("use-cover-frame").disabled = state.busy || !state.publication;
        $("plan").disabled = state.busy || !state.project || !$("runs").querySelector("input:checked");
        $("render").disabled = state.busy || state.editing || state.dirty || !state.selected || !!transitionError(state.editor);
        $("save-revision").disabled = state.busy || state.editing || !state.editor || !state.editor.clips.length || !!transitionError(state.editor);
        // Say why a button is grey instead of leaving the user guessing.
        const problem = transitionError(state.editor);
        $("render-hint").textContent = !$("render").disabled ? "" : state.busy || state.editing ? "正在处理，请稍候…" : !state.selected ? "先在上面点“选择此方案”。" : state.dirty ? "镜头有未保存的修改：先点“保存新剪辑版本”，或撤销修改。" : problem ? `转场设置有问题：${problem}` : "";
        $("save-hint").textContent = !$("save-revision").disabled ? "" : !state.editor ? "选择方案后才能调整镜头。" : "";
        const checked = !!$("runs").querySelector("input:checked"), planned = !!$("plans").childElementCount;
        $("plans-empty").hidden = planned;
        const step = state.job && $("artifact").childElementCount ? 4 : state.selected ? 4 : planned ? 3 : checked ? 2 : 1;
        for (const link of document.querySelectorAll("#stepper a")) { const n = Number(link.dataset.step); link.classList.toggle("current", n === step); link.classList.toggle("done", n < step); }
    }
    function clearView() { closeReplacement(); $("package-form").hidden = true; $("package-result").hidden = true; $("package-downloads").replaceChildren(); $("package-preview").replaceChildren(); state.publication = null; $("publication-form").hidden = true; $("publication-cover").hidden = true; $("publication-cover").removeAttribute("src"); $("publication-downloads").replaceChildren(); state.selected = null; state.editor = null; $("audio-controls")?.remove(); $("narration-controls")?.remove(); $("command-controls")?.remove(); state.command = null; state.dirty = false; state.editing = false; $("editor-rows").replaceChildren(); $("ancestry").replaceChildren(); $("editor-summary").textContent = "选择方案或剪辑版本后可编辑镜头。"; $("plans").replaceChildren(); $("plan-compare")?.replaceChildren(); $("artifact").replaceChildren(); $("job-status").textContent = "尚未选择任务"; controls(); }
    function showPlans(job) {
        $("plans").replaceChildren(); state.selected = null;
        const plans = job.plans || [];
        if (plans.length) {
            const count = document.createElement("p");
            count.id = "plans-count";
            count.className = "hint";
            count.textContent = job.candidateCountReason
                ? `当前共 ${plans.length} 套方案。${job.candidateCountReason}`
                : `当前共 ${plans.length} 套方案。`;
            $("plans").append(count);
        }
        for (const plan of plans) {
            const card = node("article", ""); card.className = "plan-card";
            if (plan.mode) {
                card.classList.add("recommended");
                card.append(node("p", `推荐 · ${plan.modeLabel || "内容模式"}模板`));
                const honesty = node(
                    "p",
                    plan.honesty || "描述代理评分、非画面理解／未做人评／投放未验证"
                );
                honesty.className = "mode-honesty";
                honesty.dataset.role = "mode-honesty";
                card.append(honesty);
            }
            if (plan.localRenders) card.append(node("p", `你常用的结构 · 本项目已有 ${plan.localRenders} 个方案用它做成成片${plan.rankedByHistory ? "，所以排到了通用方案前面" : ""}`));
            const segments = plan.segments || [];
            const shots = shotCount(segments);
            const seconds = segments.reduce((sum, s) => sum + s.outputFrames, 0) / job.fps;
            // Choose first, details later: a card stays one screen tall however many segments it has.
            const select = node("button", "选择此方案"); select.type = "button"; select.className = "choose"; select.disabled = plan.ready !== true;
            select.addEventListener("click", () => {
                document.querySelectorAll(".plan-card").forEach((c) => c.classList.remove("selected")); card.classList.add("selected");
                void loadEditor(job.jobId, plan.id).then(() => $("editor").scrollIntoView({block: "start"}));
            });
            const meta = node("p", `${seconds.toFixed(1)} 秒 · 约 ${shots} 个镜头（平均 ${(seconds / Math.max(1, shots)).toFixed(1)} 秒）`); meta.className = "plan-meta";
            card.append(node("h3", plan.structure), meta, select, node("p", plan.ready ? "可直接生成视频，文字说明是草稿。" : "方案有缺口 · 不可选择"));
            const describe = (segment) => `${segment.role ? `【${segment.role}】` : ""}${(segment.startUs / 1e6).toFixed(1)} 秒起：${segment.scriptDraft || "无描述"}`;
            const preview = node("ul", ""); preview.className = "plan-preview";
            for (const segment of segments.slice(0, 3)) { const text = describe(segment); preview.append(node("li", text.length > 60 ? `${text.slice(0, 60)}…` : text)); }
            card.append(preview);
            const all = node("details", ""), list = node("ol", "");
            all.append(node("summary", `查看全部 ${segments.length} 段`));
            for (const segment of segments) list.append(node("li", `${describe(segment)}${Number.isFinite(segment.score?.total) ? ` · 评分 ${segment.score.total.toFixed(2)}（已测维度占权重 ${Math.round(segment.score.coverage * 100)}%）` : ""}`));
            all.append(list); card.append(all);
            for (const gap of plan.gaps || []) card.append(node("p", `缺口：${gap}`));
            for (const note of plan.advisories || []) { const item = node("p", `提醒：${note}`); item.className = "plan-advisory"; card.append(item); }
            $("plans").append(card);
        }
        fillCompare(job);
        controls();
    }

    const COMPARISON_EXPORT_NOTE = "只包含这次对照的差异和来源，不会写回报告、证据或偏好。";
    function exportSide(plan, metrics, reasons) {
        const side = {
            planId: plan && typeof plan.id === "string" && plan.id ? plan.id : null,
            metrics: metrics == null ? null : JSON.parse(JSON.stringify(metrics)),
            themeReasons: reasons == null ? null : JSON.parse(JSON.stringify(reasons)),
        };
        if (plan && typeof plan.contentSignature === "string" && plan.contentSignature) side.contentSignature = plan.contentSignature;
        return side;
    }
    function listComparisonSources(alignment, changes) {
        const sources = [];
        const seen = new Set();
        const add = (runId, sourceSha256, startUs, endUs) => {
            if (runId == null && sourceSha256 == null && startUs == null && endUs == null) return;
            const key = `${runId ?? ""}\0${sourceSha256 ?? ""}\0${startUs ?? ""}\0${endUs ?? ""}`;
            if (seen.has(key)) return;
            seen.add(key);
            const item = {};
            if (runId != null) item.runId = runId;
            if (sourceSha256 != null) item.sourceSha256 = sourceSha256;
            if (startUs != null) item.startUs = startUs;
            if (endUs != null) item.endUs = endUs;
            sources.push(item);
        };
        if (Array.isArray(changes)) {
            for (const row of changes) {
                if (!row || typeof row !== "object") continue;
                add(row.runId, row.sourceSha256, row.startUs, row.endUs);
            }
        }
        if (Array.isArray(alignment)) {
            for (const row of alignment) {
                if (!row || typeof row !== "object") continue;
                if (sources.some((item) => item.runId === row.runId && item.sourceSha256 === row.sourceSha256)) continue;
                add(row.runId, row.sourceSha256);
            }
        }
        return sources;
    }
    function comparisonExportDocument(pair) {
        if (!pair || typeof pair !== "object" || pair.readonly !== true || !("left" in pair) || !("right" in pair)) {
            throw new Error("只能下载已经打开的只读对照。");
        }
        const document = {
            schemaVersion: "plan-comparison-export-v1",
            readonly: true,
            note: COMPARISON_EXPORT_NOTE,
            left: exportSide(pair.left, pair.leftMetrics, pair.leftThemeReasons),
            right: exportSide(pair.right, pair.rightMetrics, pair.rightThemeReasons),
            sources: listComparisonSources(pair.sourceAlignment, pair.shotChanges),
            sourceAlignment: pair.sourceAlignment == null ? pair.sourceAlignment : JSON.parse(JSON.stringify(pair.sourceAlignment)),
            shotChanges: pair.shotChanges == null ? pair.shotChanges : JSON.parse(JSON.stringify(pair.shotChanges)),
        };
        if ("fps" in pair) document.fps = pair.fps;
        return document;
    }
    function comparisonExportFilename(pair) {
        const token = (value, fallback) => {
            const text = typeof value === "string" && value ? value : fallback;
            const cleaned = text.replace(/[^A-Za-z0-9._-]/g, "_");
            return cleaned || fallback;
        };
        return `plan-comparison-${token(pair && pair.left && pair.left.id, "left")}-${token(pair && pair.right && pair.right.id, "right")}.json`;
    }
    function downloadPlanComparison(pair) {
        const exported = comparisonExportDocument(pair);
        const url = URL.createObjectURL(new Blob([JSON.stringify(exported, null, 2) + "\n"], {type: "application/json;charset=utf-8"}));
        const link = document.createElement("a");
        link.href = url;
        link.download = comparisonExportFilename(pair);
        link.rel = "noopener";
        document.body.append(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        return true;
    }

    function fillCompare(job) {
        const root = $("plan-compare");
        if (!root) return;
        root.replaceChildren();
        root.dataset.compareJob = job && job.jobId ? job.jobId : "";
        const plans = job.plans || [];
        if (plans.length < 2) {
            if (plans.length) root.append(node("p", "至少还要有两套方案才能对照。"));
            return;
        }
        const hint = node("p", "对照两个已生成方案，只看差异，不会改当前已采用的方案，也不会评分或调用模型。");
        hint.className = "hint";
        const left = document.createElement("select"); left.id = "plan-compare-left";
        const right = document.createElement("select"); right.id = "plan-compare-right";
        for (const box of [left, right]) {
            box.append(new Option("请选择", ""));
            for (const plan of plans) box.append(new Option(plan.structure || plan.id, plan.id));
        }
        const open = node("button", "开始对照"); open.type = "button"; open.id = "plan-compare-open"; open.disabled = true;
        const view = document.createElement("div"); view.id = "plan-compare-view"; view.hidden = true;
        const refresh = () => { open.disabled = !left.value || !right.value || left.value === right.value; };
        left.addEventListener("change", refresh); right.addEventListener("change", refresh);
        open.addEventListener("click", () => {
            const adopted = state.selected;
            const a = plans.find((p) => p.id === left.value), b = plans.find((p) => p.id === right.value);
            if (!a || !b || a.id === b.id) return;
            view.hidden = false;
            view.dataset.readonly = "true";
            view.dataset.adopted = adopted || "";
            view.replaceChildren();
            const title = node("p", `当前已采用方案：${adopted || "尚未采用"}（对照不会改它）`);
            const colA = document.createElement("section"); colA.setAttribute("aria-label", "方案 A");
            colA.append(node("h3", a.structure || a.id), node("p", `${a.ready ? "可生成视频" : "有缺口"} · ${a.id}`));
            fillMetrics(colA, compareMetrics(a, job.fps));
            const colB = document.createElement("section"); colB.setAttribute("aria-label", "方案 B");
            colB.append(node("h3", b.structure || b.id), node("p", `${b.ready ? "可生成视频" : "有缺口"} · ${b.id}`));
            fillMetrics(colB, compareMetrics(b, job.fps));
            const close = node("button", "关闭对照"); close.type = "button"; close.id = "plan-compare-close";
            close.addEventListener("click", () => {
                const selected = state.selected;
                const dirty = state.dirty;
                view.hidden = true;
                view.replaceChildren();
                state.selected = selected;
                state.dirty = dirty;
            });
            view.append(title, colA, colB, close);
            const locateStatus = document.createElement("p");
            locateStatus.id = "plan-compare-locate-status";
            locateStatus.className = "note";
            view.insertBefore(locateStatus, close);
            fillAlignment(view, a, b, job.fps);
            fillShotChanges(view, a, b, job.fps);
            fillThemeReasons(view, a, b);
            const download = node("button", "下载对照 JSON");
            download.type = "button";
            download.id = "plan-compare-download";
            download.addEventListener("click", () => {
                const selected = state.selected;
                const dirty = state.dirty;
                const pair = {
                    schemaVersion: "plan-comparison-v1",
                    readonly: true,
                    left: a,
                    right: b,
                    leftMetrics: compareMetrics(a, job.fps),
                    rightMetrics: compareMetrics(b, job.fps),
                    sourceAlignment: alignSourceShots(a.segments, b.segments, job.fps),
                    shotChanges: classifyShotChanges(a.segments, b.segments, job.fps),
                    leftThemeReasons: listThemeReasons(a),
                    rightThemeReasons: listThemeReasons(b),
                };
                if (typeof job.fps === "number" && Number.isInteger(job.fps) && job.fps > 0) pair.fps = job.fps;
                downloadPlanComparison(pair);
                state.selected = selected;
                state.dirty = dirty;
            });
            view.insertBefore(download, close);
        });
        root.append(hint, left, right, open, view);
    }




    function gcd(a, b) {
        a = Math.abs(a); b = Math.abs(b);
        while (b) { const next = a % b; a = b; b = next; }
        return a || 1;
    }
    function formatExactUs(us) {
        const g = gcd(us, 1000000), n = us / g, d = 1000000 / g;
        return d === 1 ? `${us} 微秒（${n} 秒）` : `${us} 微秒（${n}/${d} 秒）`;
    }
    function formatExactSpeed(sourceUs, outputFrames, fps) {
        if (!(sourceUs > 0) || !(outputFrames > 0) || typeof fps !== "number" || !Number.isInteger(fps) || fps <= 0) return null;
        const numerator = sourceUs * fps, denominator = outputFrames * 1000000, g = gcd(numerator, denominator);
        const n = numerator / g, d = denominator / g;
        return d === 1 ? String(n) : `${n}/${d}`;
    }
    function trimSpeedMetrics(startUs, endUs, outputFrames, fps) {
        const sourceUs = startUs == null || endUs == null ? null : endUs - startUs;
        let outputUs = null;
        if (outputFrames != null && typeof fps === "number" && Number.isInteger(fps) && fps > 0) {
            const numerator = outputFrames * 1000000, g = gcd(numerator, fps), n = numerator / g, d = fps / g;
            outputUs = d === 1 ? n : `${n}/${d}`;
        }
        return {startUs, endUs, sourceUs, outputFrames, outputUs, speed: sourceUs == null || outputFrames == null ? null : formatExactSpeed(sourceUs, outputFrames, fps)};
    }
    function formatTrim(trim, side) {
        if (!trim) return `${side}：没有这段，无法比较裁剪和速度`;
        const source = (trim.startUs == null || trim.endUs == null) ? "原片起止未知" : `原片 ${formatExactUs(trim.startUs)} 到 ${formatExactUs(trim.endUs)}`;
        let output = "成片时长未知";
        if (trim.outputFrames != null) output = trim.outputUs == null ? `成片 ${trim.outputFrames} 帧` : `成片 ${trim.outputFrames} 帧（${typeof trim.outputUs === "number" ? formatExactUs(trim.outputUs) : trim.outputUs + " 微秒"}）`;
        const speed = trim.speed == null ? "速度未知" : `速度 ${trim.speed}（原片时长÷成片时长）`;
        return `${side}：${source} · ${output} · ${speed}`;
    }
    function classifyShotChanges(leftSegments, rightSegments, fps) {
        const list = (segments) => {
            if (!Array.isArray(segments)) return null;
            const shots = [];
            let cursor = 0;
            for (const segment of segments) {
                if (!segment || typeof segment !== "object") return null;
                const frames = (segment.outputFrames == null || !Number.isFinite(Number(segment.outputFrames))) ? null : Math.trunc(Number(segment.outputFrames));
                const sha = typeof segment.sourceSha256 === "string" && segment.sourceSha256 ? segment.sourceSha256 : null;
                const startUs = Number.isFinite(Number(segment.startUs)) ? Math.trunc(Number(segment.startUs)) : null;
                const endUs = Number.isFinite(Number(segment.endUs)) ? Math.trunc(Number(segment.endUs)) : null;
                const runId = segment.runId == null ? null : String(segment.runId);
                const identity = (sha && startUs != null && endUs != null) ? `${runId ?? ""}|${sha}|${startUs}|${endUs}` : null;
                const start = cursor;
                const end = (cursor == null || frames == null) ? null : cursor + frames;
                shots.push({identity, sha, runId, startUs, endUs, outputFrames: frames, shotIndex: shots.length + 1, startFrame: start, endFrame: end});
                if (frames == null) cursor = null;
                else if (cursor != null) cursor += frames;
            }
            return shots;
        };
        const leftShots = list(leftSegments), rightShots = list(rightSegments);
        if (leftShots == null || rightShots == null) return null;
        const rate = typeof fps === "number" && Number.isFinite(fps) && fps > 0 ? fps : null;
        const pos = (shot) => ({
            shotIndex: shot.shotIndex, startFrame: shot.startFrame, endFrame: shot.endFrame,
            startSeconds: shot.startFrame == null || rate == null ? null : shot.startFrame / rate,
            endSeconds: shot.endFrame == null || rate == null ? null : shot.endFrame / rate,
        });
        const statusFor = (identity, left, right) => {
            if (!identity || (!left && !right)) return "unknown";
            if (!left) return "added";
            if (!right) return "missing";
            if (left.shotIndex !== right.shotIndex) return "reordered";
            return "same";
        };
        const rowFor = (shot, left, right, status, rawLeft, rawRight) => ({
            runId: shot ? shot.runId : null, sourceSha256: shot ? shot.sha : null,
            startUs: shot ? shot.startUs : null, endUs: shot ? shot.endUs : null,
            status, left, right,
            leftTrim: rawLeft ? trimSpeedMetrics(rawLeft.startUs, rawLeft.endUs, rawLeft.outputFrames, fps) : null,
            rightTrim: rawRight ? trimSpeedMetrics(rawRight.startUs, rawRight.endUs, rawRight.outputFrames, fps) : null,
        });
        const used = new Set(), rows = [];
        for (const left of leftShots) {
            let match = -1;
            if (left.identity) match = rightShots.findIndex((right, index) => !used.has(index) && right.identity === left.identity);
            if (match >= 0) used.add(match);
            const right = match >= 0 ? rightShots[match] : null;
            rows.push(rowFor(left, pos(left), right ? pos(right) : null, statusFor(left.identity, left, right), left, right));
        }
        rightShots.forEach((right, index) => {
            if (!used.has(index)) rows.push(rowFor(right, null, pos(right), statusFor(right.identity, null, right), null, right));
        });
        return rows;
    }
    function changeLabel(status) {
        if (status === "added") return "方案 B 新增";
        if (status === "missing") return "方案 B 缺少";
        if (status === "reordered") return "换序";
        if (status === "unknown") return "无法判断增减，来源区间不完整";
        return "两边都有，顺序一致";
    }

    function listThemeReasons(plan) {
        const uses = [];
        const segments = plan && Array.isArray(plan.segments) ? plan.segments : [];
        segments.forEach((segment, index) => {
            if (!segment || !Array.isArray(segment.topicUses)) return;
            segment.topicUses.forEach((item) => {
                if (!item || typeof item !== "object") return;
                const topic = typeof item.topic === "string" && item.topic.trim() ? item.topic : null;
                const rationale = typeof item.rationale === "string" && item.rationale.trim() ? item.rationale : null;
                const observationQuote = typeof item.observationQuote === "string" && item.observationQuote.trim() ? item.observationQuote : null;
                if (!topic && !rationale && !observationQuote) return;
                uses.push({shotIndex: index + 1, topic, rationale, observationQuote});
            });
        });
        return {provided: uses.length > 0, uses};
    }
    function reasonField(label, value, missing) {
        return value ? label + "：" + value : label + "：" + missing;
    }

    function locatePreviewTarget(plan, position, fps) {
        if (!plan || typeof plan.id !== "string" || !plan.id || !position) return null;
        if (position.startFrame != null && typeof fps === "number" && fps > 0) {
            return {planId: plan.id, outStartUs: Math.round((position.startFrame / fps) * 1e6), startFrame: position.startFrame};
        }
        if (position.startSeconds != null && isFinite(position.startSeconds)) {
            return {planId: plan.id, outStartUs: Math.round(position.startSeconds * 1e6)};
        }
        return null;
    }
    function locateComparePreview(plan, position, fps) {
        const status = document.getElementById("plan-compare-locate-status");
        const write = (text) => { if (status) status.textContent = text; };
        if (state.busy || state.editing) {
            write("任务正在处理，完成后可定位预览");
            return;
        }
        const selected = state.selected;
        const dirty = state.dirty;
        const target = locatePreviewTarget(plan, position, fps);
        if (!target) {
            write("这一侧没有可定位的成片位置");
            return;
        }
        const video = $("artifact") && $("artifact").querySelector("video");
        const adoptedPlanId = selected && selected.planId;
        if (video && adoptedPlanId === plan.id && target.outStartUs != null) {
            video.currentTime = target.outStartUs / 1e6;
        }
        write("已定位到 " + (plan.structure || plan.id) + " 成片 " + (target.startFrame != null ? target.startFrame + " 帧" : target.outStartUs + " 微秒") + "。没有改当前已采用的方案，也没有改未保存的编辑。");
        if (state.selected !== selected || state.dirty !== dirty) {
            state.selected = selected;
            state.dirty = dirty;
        }
    }
    function appendLocateButtons(item, leftPlan, rightPlan, row, fps) {
        if (row.left) {
            const left = document.createElement("button");
            left.type = "button";
            left.className = "plan-compare-locate";
            left.dataset.side = "left";
            left.textContent = "定位方案 A 预览";
            left.disabled = !!(state.busy || state.editing);
            left.title = left.disabled ? "任务正在处理，完成后可定位预览" : left.textContent;
            left.addEventListener("click", () => locateComparePreview(leftPlan, row.left, fps));
            item.append(left);
        }
        if (row.right) {
            const right = document.createElement("button");
            right.type = "button";
            right.className = "plan-compare-locate";
            right.dataset.side = "right";
            right.textContent = "定位方案 B 预览";
            right.disabled = !!(state.busy || state.editing);
            right.title = right.disabled ? "任务正在处理，完成后可定位预览" : right.textContent;
            right.addEventListener("click", () => locateComparePreview(rightPlan, row.right, fps));
            item.append(right);
        }
    }

    function fillThemeReasons(view, leftPlan, rightPlan) {
        const existing = view.querySelector("#plan-compare-reasons");
        if (existing) existing.remove();
        const box = document.createElement("div");
        box.id = "plan-compare-reasons";
        const note = document.createElement("p");
        note.className = "note";
        note.textContent = "主题理由和引用的原始说明只展示方案里已经记下的内容。没有记录就标明未提供，不会按模板或规则补写成解释。";
        box.append(note);
        for (const pair of [["方案 A", listThemeReasons(leftPlan)], ["方案 B", listThemeReasons(rightPlan)]]) {
            const label = pair[0];
            const reasons = pair[1];
            const section = document.createElement("section");
            section.setAttribute("aria-label", "主题理由与原始说明（" + (label === "方案 A" ? "左侧" : "右侧") + "）");
            const heading = document.createElement("h3");
            heading.textContent = label;
            section.append(heading);
            if (!reasons.provided || !reasons.uses.length) {
                const missing = document.createElement("p");
                missing.className = "plan-compare-reason";
                missing.textContent = "未提供主题理由与原始说明";
                section.append(missing);
            } else {
                const list = document.createElement("ol");
                list.className = "plan-compare-reasons";
                for (const use of reasons.uses) {
                    const item = document.createElement("li");
                    item.className = "plan-compare-reason";
                    const head = document.createElement("p");
                    head.textContent = "镜头 " + use.shotIndex + (use.topic ? " · 主题 " + use.topic : " · 主题未提供");
                    const rationale = document.createElement("p");
                    rationale.textContent = reasonField("主题理由", use.rationale, "未提供");
                    const quote = document.createElement("blockquote");
                    quote.textContent = reasonField("引用的原始说明", use.observationQuote, "未提供");
                    item.append(head, rationale, quote);
                    list.append(item);
                }
                section.append(list);
            }
            box.append(section);
        }
        const close = view.querySelector("#plan-compare-close");
        if (close) view.insertBefore(box, close);
        else view.append(box);
    }

    function fillShotChanges(view, leftPlan, rightPlan, fps) {
        const existing = view.querySelector("#plan-compare-changes");
        if (existing) existing.remove();
        const rows = classifyShotChanges(leftPlan.segments, rightPlan.segments, fps);
        const box = document.createElement("div");
        box.id = "plan-compare-changes";
        if (rows == null) box.append(node("p", "两侧片段不完整，增减和换序未知。"));
        else if (!rows.length) box.append(node("p", "两侧都还没有镜头，没有可比较的增减。"));
        else {
            box.append(node("p", "新增、缺少和换序按素材的真实来源区间比较。相同素材的不同截取会分开看，不会把重复的镜头编号当成同一段。"));
            const list = document.createElement("ol");
            list.className = "plan-compare-changes";
            for (const row of rows) {
                const item = document.createElement("li");
                item.dataset.change = row.status;
                item.className = "plan-compare-change plan-compare-change-" + row.status;
                const interval = (!row.sourceSha256 || row.startUs == null || row.endUs == null)
                    ? "来源区间未知"
                    : `${row.runId ? `来源 ${row.sourceSha256}（分析 ${row.runId}）` : `来源 ${row.sourceSha256}`} · 原片 ${(row.startUs / 1e6).toFixed(1)}–${(row.endUs / 1e6).toFixed(1)} 秒`;
                item.append(node("strong", changeLabel(row.status)), node("p", interval), node("p", formatComparePosition("方案 A", row.left)), node("p", formatComparePosition("方案 B", row.right)), node("p", formatTrim(row.leftTrim, "方案 A")), node("p", formatTrim(row.rightTrim, "方案 B")));
                appendLocateButtons(item, leftPlan, rightPlan, row, fps);
                list.append(item);
            }
            box.append(list);
        }
        const close = view.querySelector("#plan-compare-close");
        view.insertBefore(box, close || null);
    }
    function alignSourceShots(leftSegments, rightSegments, fps) {
        const list = (segments) => {
            if (!Array.isArray(segments)) return null;
            const shots = [];
            let current = null, cursor = 0;
            for (const segment of segments) {
                if (!segment || typeof segment !== "object") return null;
                const frames = (segment.outputFrames == null || !Number.isFinite(Number(segment.outputFrames))) ? null : Math.trunc(Number(segment.outputFrames));
                const sha = typeof segment.sourceSha256 === "string" && segment.sourceSha256 ? segment.sourceSha256 : null;
                const runId = segment.runId == null ? null : String(segment.runId);
                const identity = sha ? (runId == null ? ":" + sha : runId + ":" + sha) : null;
                const startUs = Number(segment.startUs), prevEnd = current ? Number(current.last.endUs) : null;
                const contiguous = current && identity && identity === current.identity
                    && Number.isFinite(startUs) && Number.isFinite(prevEnd)
                    && startUs >= prevEnd && startUs - prevEnd <= 250000;
                if (!contiguous) {
                    current = {identity, sha, runId, startFrame: cursor, endFrame: (cursor == null || frames == null) ? null : cursor + frames, frames, last: segment};
                    shots.push(current);
                } else {
                    if (current.frames == null || frames == null) { current.frames = null; current.endFrame = null; }
                    else { current.frames += frames; if (current.endFrame != null) current.endFrame += frames; }
                    current.last = segment;
                }
                if (frames == null) cursor = null;
                else if (cursor != null) cursor += frames;
            }
            return shots.map((shot, index) => ({identity: shot.identity, sha: shot.sha, runId: shot.runId, shotIndex: index + 1, startFrame: shot.startFrame, endFrame: shot.endFrame}));
        };
        const leftShots = list(leftSegments), rightShots = list(rightSegments);
        if (leftShots == null || rightShots == null) return null;
        const rate = typeof fps === "number" && Number.isFinite(fps) && fps > 0 ? fps : null;
        const pos = (shot) => ({
            shotIndex: shot.shotIndex, startFrame: shot.startFrame, endFrame: shot.endFrame,
            startSeconds: shot.startFrame == null || rate == null ? null : shot.startFrame / rate,
            endSeconds: shot.endFrame == null || rate == null ? null : shot.endFrame / rate,
        });
        const rowFor = (shot, left, right, reason) => {
            const row = {runId: shot ? shot.runId : null, sourceSha256: shot ? shot.sha : null, left, right};
            if (reason) row.reason = reason;
            return row;
        };
        const group = (shots) => {
            const map = new Map();
            for (const shot of shots) {
                if (!shot.identity) continue;
                const bucket = map.get(shot.identity) || [];
                bucket.push(shot);
                map.set(shot.identity, bucket);
            }
            return map;
        };
        const leftGroups = group(leftShots), rightGroups = group(rightShots), seen = new Set(), rows = [];
        for (const left of leftShots) {
            if (!left.identity) { rows.push(rowFor(left, pos(left), null)); continue; }
            if (seen.has(left.identity)) continue;
            seen.add(left.identity);
            const leftGroup = leftGroups.get(left.identity) || [];
            const rightGroup = rightGroups.get(left.identity) || [];
            if (leftGroup.length && rightGroup.length && leftGroup.length !== rightGroup.length) {
                for (const shot of leftGroup) rows.push(rowFor(shot, pos(shot), null, "split"));
                for (const shot of rightGroup) rows.push(rowFor(shot, null, pos(shot), "split"));
            } else if (rightGroup.length) {
                leftGroup.forEach((shot, index) => rows.push(rowFor(shot, pos(shot), pos(rightGroup[index]))));
            } else {
                for (const shot of leftGroup) rows.push(rowFor(shot, pos(shot), null));
            }
        }
        for (const right of rightShots) {
            if (!right.identity) { rows.push(rowFor(right, null, pos(right))); continue; }
            if (seen.has(right.identity)) continue;
            seen.add(right.identity);
            for (const shot of (rightGroups.get(right.identity) || [right])) rows.push(rowFor(shot, null, pos(shot)));
        }
        return rows;
    }
    function formatComparePosition(side, position, reason) {
        if (!position) {
            if (reason === "split") return `${side}：同一来源在这一侧的切分不同，不是缺少这趟素材`;
            return `${side}：这一侧没有这个来源`;
        }
        const shot = `第 ${position.shotIndex} 镜`;
        if (position.startSeconds == null || position.endSeconds == null) {
            if (position.startFrame == null || position.endFrame == null) return `${side}：${shot} · 成片位置未知`;
            return `${side}：${shot} · 成片 ${position.startFrame}–${position.endFrame} 帧`;
        }
        return `${side}：${shot} · 成片 ${position.startSeconds.toFixed(1)}–${position.endSeconds.toFixed(1)} 秒（${position.startFrame}–${position.endFrame} 帧）`;
    }
    function fillAlignment(view, leftPlan, rightPlan, fps) {
        const existing = view.querySelector("#plan-compare-alignment");
        if (existing) existing.remove();
        const rows = alignSourceShots(leftPlan.segments, rightPlan.segments, fps);
        const box = document.createElement("div");
        box.id = "plan-compare-alignment";
        if (rows == null) box.append(node("p", "两侧片段不完整，来源对齐未知。"));
        else if (!rows.length) box.append(node("p", "两侧都还没有镜头，没有可对齐的来源。"));
        else {
            box.append(node("p", "按真实素材身份对齐相同来源，并标出各自在成片里的位置。不对角色或说明文字做猜测。"));
            const list = document.createElement("ol");
            list.className = "plan-compare-alignment";
            for (const row of rows) {
                const item = document.createElement("li");
                const title = node("strong", row.sourceSha256 ? (row.runId ? `来源 ${row.sourceSha256}（分析 ${row.runId}）` : `来源 ${row.sourceSha256}`) : "来源未知，无法按素材身份对齐");
                item.append(title, node("p", formatComparePosition("方案 A", row.left, row.reason)), node("p", formatComparePosition("方案 B", row.right, row.reason)));
                appendLocateButtons(item, leftPlan, rightPlan, row, fps);
                list.append(item);
            }
            box.append(list);
        }
        const close = view.querySelector("#plan-compare-close");
        view.insertBefore(box, close || null);
    }
    function compareMetrics(plan, fps) {
        if (!plan || !Array.isArray(plan.segments)) {
            const gaps = plan && Array.isArray(plan.gaps) ? plan.gaps.slice() : null;
            return {totalFrames: null, durationSeconds: null, shotCount: null, gaps};
        }
        let totalFrames = 0;
        for (const segment of plan.segments) {
            if (!segment || typeof segment !== "object" || segment.outputFrames == null || !Number.isFinite(Number(segment.outputFrames))) {
                totalFrames = null;
                break;
            }
            totalFrames += Math.trunc(Number(segment.outputFrames));
        }
        const rate = typeof fps === "number" && Number.isFinite(fps) && fps > 0 ? fps : null;
        return {
            totalFrames,
            durationSeconds: totalFrames == null || rate == null ? null : totalFrames / rate,
            shotCount: shotCount(plan.segments),
            gaps: Array.isArray(plan.gaps) ? plan.gaps.slice() : null,
        };
    }
    function fillMetrics(section, metrics) {
        const list = document.createElement("ul");
        list.className = "plan-compare-metrics";
        const items = [];
        if (metrics.durationSeconds == null) items.push(metrics.totalFrames == null ? "总长未知" : `总长未知（${metrics.totalFrames} 帧，缺帧率）`);
        else items.push(`总长 ${metrics.durationSeconds.toFixed(1)} 秒（${metrics.totalFrames} 帧）`);
        items.push(metrics.shotCount == null ? "镜头数未知" : `镜头数 ${metrics.shotCount}`);
        if (metrics.gaps == null) items.push("缺口未知");
        else if (!metrics.gaps.length) items.push("没有缺口");
        else for (const gap of metrics.gaps) items.push(`缺口：${gap}`);
        for (const item of items) list.append(node("li", item));
        section.append(list);
    }
    // Back-to-back segments of one source play as a single continuous shot.
    function shotCount(segments) {
        let shots = 0, previous = null;
        for (const s of segments) { if (!previous || s.sourceSha256 !== previous.sourceSha256 || s.startUs < previous.endUs || s.startUs - previous.endUs > 250000) shots += 1; previous = s; }
        return shots;
    }
    const kindLabel = (kind) => ({plan: "方案", revision: "剪辑版本", render: "视频", publication: "封面与文案", package: "平台预览包", narration: "旁白"}[kind] || kind);
    async function loadEditor(id, planId, revision = false) {
        closeReplacement();
        const epoch = state.epoch, view = ++state.view;
        state.selected = null; state.editor = null; state.editing = true; state.dirty = false; state.rowsOpen = false;
        $("editor-rows").replaceChildren(); $("ancestry").replaceChildren();
        $("editor-summary").textContent = "正在读取镜头…"; controls();
        try {
            const editor = await api(`/api/creation/jobs/${encodeURIComponent(id)}/edit?planId=${encodeURIComponent(planId)}`);
            if (epoch !== state.epoch || view !== state.view) return;
            if (editor.parentJobId !== id || editor.planId !== planId) throw new Error("剪辑版本不匹配。");
            editor.replacements = [];
            editor.bounds = Object.fromEntries(editor.clips.map((c) => [c.clipId, {startUs: c.startUs, endUs: c.endUs}]));
            editor.clips.forEach((clip) => { clip.speed = clip.speed || {numerator: 1, denominator: 1}; clip.transitionIn = clip.transitionIn || {type: "cut", frames: 0}; });
            editor.subtitleOverrides = editor.subtitleOverrides || [];
            editor.audioMix = editor.audioMix || defaultMix();
            state.job = id; save(); state.editor = editor;
            state.selected = revision ? {revisionJobId: id} : {planJobId: id, planId};
            showEditor();
        } catch (error) { if (epoch === state.epoch && view === state.view) notice(`镜头读取失败：${error.message}`); }
        finally { if (epoch === state.epoch && view === state.view) { state.editing = false; controls(); } }
    }
    function showAudio(editor) {
        let panel = $("audio-controls");
        if (!panel) { panel = node("section", ""); panel.id = "audio-controls"; $("editor-rows").before(panel); }
        panel.replaceChildren(node("h3", "配乐与音量"), node("p", musicNotice));
        const select = document.createElement("select"); select.id = "bgm-track";
        select.append(new Option("不用配乐", ""));
        for (const track of musicTracks) select.append(new Option(`${track.title} · ${{unknown: "权利未核实", user_declared: "用户已声明，权利未核实", test_only: "仅供测试"}[track.licenseStatus] || "权利未核实"}`, track.trackId));
        const mix = editor.audioMix;
        if (mix.bgm && !musicTracks.some((t) => t.trackId === mix.bgm.trackId)) select.append(new Option("已保存曲目（当前曲库不可用）", mix.bgm.trackId));
        select.value = mix.bgm?.trackId || "";
        const trackLabel = node("label", "本地配乐"); trackLabel.append(select); panel.append(trackLabel);
        function dirty() { state.dirty = true; $("editor-summary").textContent = "配乐或音量已修改，请保存新版本后生成视频。"; controls(); }
        for (const [id, title, value] of [["source-gain", "原声音量（dB，0 为原音量）", mix.sourceGainDb], ["bgm-gain", "配乐音量（dB）", mix.bgm?.gainDb ?? -12]]) {
            const label = node("label", title), input = document.createElement("input"); input.id = id; input.type = "number"; input.min = "-60"; input.max = "0"; input.step = "1"; input.value = value;
            input.addEventListener("input", () => { if (state.busy || state.editing) return; const gain = Number(input.value); if (!input.value || !Number.isFinite(gain) || gain < -60 || gain > 0) { input.setCustomValidity("请填写 -60 到 0 的音量。"); state.dirty = true; controls(); return; } input.setCustomValidity(""); if (id === "source-gain") mix.sourceGainDb = gain; else if (mix.bgm) mix.bgm.gainDb = gain; dirty(); });
            label.append(input); panel.append(label);
        }
        const duckLabel = node("label", "原声响起时压低配乐（依据原声能量，包含音效）"), duck = document.createElement("input"); duck.type = "checkbox"; duck.id = "bgm-ducking"; duck.checked = mix.ducking === "source-v1"; duckLabel.prepend(duck); panel.append(duckLabel);
        duck.addEventListener("change", () => { if (state.busy || state.editing) return; mix.ducking = duck.checked ? "source-v1" : "off"; dirty(); });
        select.addEventListener("change", () => { if (state.busy || state.editing) return; const track = musicTracks.find((t) => t.trackId === select.value); mix.bgm = track ? {trackId: track.trackId, trackReceiptSha256: track.trackReceiptSha256, gainDb: Number($("bgm-gain").value)} : null; dirty(); });
        const remove = node("button", "移除配乐"); remove.id = "remove-bgm"; remove.type = "button"; remove.addEventListener("click", () => { if (state.busy || state.editing) return; mix.bgm = null; select.value = ""; dirty(); }); panel.append(remove);
    }
    async function loadMusic() {
        try { const data = await api("/api/creation/music"); musicTracks = data.tracks; musicNotice = musicTracks.length ? "许可状态为登记声明，不代表权利已核实。" : "曲库暂无音乐。以后可用 scripts/register-music.ps1 登记本地音乐；现在可继续编辑。"; if (data.issues?.length) musicNotice += " 部分曲目暂不可用。"; }
        catch { musicNotice = "曲库暂不可用，可继续镜头与字幕编辑。"; }
        if (state.editor) showAudio(state.editor);
    }
    const narr = {voices: [], voiceId: "", notice: "正在读取本地声音…", license: "", text: "", job: null, asset: null, timer: null, draftFor: null, startFrame: 0, gainDb: 0, ducking: false, scriptNote: ""};
    const outputFrameCount = (editor) => editor.clips.reduce((n, c) => n + clipFrames(c, editor.fps) - c.transitionIn.frames, 0);
    function checkedAsset(asset) {
        if (!asset || !/^[a-f0-9]{32}$/.test(asset.assetJobId) || !/^[a-f0-9]{64}$/.test(asset.receiptSha256) || !Number.isSafeInteger(asset.sampleCount) || !Number.isSafeInteger(asset.sampleRate) || asset.sampleCount < 1 || asset.sampleRate < 1 || !Number.isFinite(asset.durationSeconds)) throw new Error("旁白信息无效。");
        const prefix = `/api/creation/jobs/${asset.assetJobId}/narration-files/`;
        for (const [value, name] of [[asset.audioUrl, "narration.wav"], [asset.textUrl, "narration.txt"]]) {
            const url = new URL(value, location.origin);
            if (url.origin !== location.origin || url.pathname !== prefix + name || url.search || url.hash) throw new Error("旁白地址无效。");
        }
        return asset;
    }
    const safeAsset = (asset) => { try { return asset ? checkedAsset(asset) : null; } catch { return null; } };
    function fitWarning(editor, asset, startFrame) {
        if (!asset) return "";
        const total = outputFrameCount(editor);
        if (startFrame >= total || asset.sampleCount * editor.fps > (total - startFrame) * asset.sampleRate) return `旁白长 ${asset.durationSeconds.toFixed(3)} 秒，起点后成片只剩 ${(Math.max(0, total - startFrame) / editor.fps).toFixed(3)} 秒；保存时服务器会拒绝，不会自动截断。请改短文字、调整起点或移除旁白。`;
        return "";
    }
    const refreshNarration = () => { if (state.editor) showNarration(state.editor); };
    function showNarration(editor) {
        if (narr.draftFor !== editor) {
            narr.draftFor = editor; narr.scriptNote = ""; const n = editor.narration;
            narr.startFrame = n ? n.startFrame : 0; narr.gainDb = n ? n.gainDb : 0; narr.ducking = n ? n.ducking === "narration-v1" : false;
        }
        const active = document.activeElement?.closest?.("#narration-controls") ? document.activeElement : null, focusId = active?.id, caret = active?.selectionStart;
        let panel = $("narration-controls");
        if (!panel) { panel = node("section", ""); panel.id = "narration-controls"; const anchor = $("audio-controls"); if (anchor) anchor.after(panel); else $("editor-rows").before(panel); }
        const fps = editor.fps, locked = () => state.busy || state.editing, job = narr.job;
        const running = Boolean(job && (job.submitting || ["pending", "running"].includes(job.status)));
        const candidate = safeAsset(narr.asset) || safeAsset(editor.narrationAsset), current = editor.narration ? safeAsset(editor.narrationAsset) : null;
        panel.replaceChildren(node("h3", "旁白（本地配音）"));
        const note = node("p", narr.voices.length ? "声音商用许可未核实：电脑里有这个声音，不代表可以商用。" : narr.notice); note.id = "narration-notice"; panel.append(note);
        const voice = document.createElement("select"); voice.id = "narration-voice"; voice.disabled = !narr.voices.length;
        // SAPI reports hex LCIDs; show common ones by name and keep the raw code otherwise.
        const languages = {"804": "中文（简体）", "404": "中文（繁体）", "409": "英语（美国）", "809": "英语（英国）", "411": "日语", "412": "韩语"};
        for (const v of narr.voices) voice.append(new Option(`${v.description} · ${voiceLanguages(v.language).map((code) => languages[code] || `语言 ${code}`).join("/")}`, v.voiceId));
        voice.value = narr.voiceId; voice.addEventListener("change", () => { narr.voiceId = voice.value; update(); });
        const voiceLabel = node("label", "本地声音"); voiceLabel.append(voice); panel.append(voiceLabel);
        const text = document.createElement("textarea"); text.id = "narration-text"; text.rows = 4; text.maxLength = 10000; text.value = narr.text;
        const count = node("p", ""); count.id = "narration-count";
        text.addEventListener("input", () => { narr.text = text.value; update(); });
        const textLabel = node("label", "旁白文字（1–10000 字，纯文本）"); textLabel.append(text); panel.append(textLabel, count);
        const draft = node("button", "按已保存镜头生成解说草稿"); draft.id = "narration-script"; draft.type = "button"; draft.disabled = running;
        const draftNote = node("p", narr.scriptNote || "草稿只用已保存的镜头描述和时长，离线模板生成，不调用模型；未保存的修改不计入。"); draftNote.id = "narration-script-note"; draftNote.setAttribute("role", "status");
        draft.addEventListener("click", () => { if (!locked()) void draftNarration(editor); });
        panel.append(draft, draftNote);
        const generate = node("button", "生成试听"); generate.id = "narration-generate"; generate.type = "button"; generate.addEventListener("click", () => { void generateNarration(); });
        const cancel = node("button", "取消生成"); cancel.id = "narration-cancel"; cancel.type = "button"; cancel.hidden = !running; cancel.addEventListener("click", () => { void cancelNarration(); });
        const status = node("p", ""); status.id = "narration-status"; status.setAttribute("role", "status");
        if (job) status.textContent = job.submitting ? "正在提交旁白任务…" : job.status === "completed" ? "旁白已生成，可试听。" : running ? `旁白${job.cancelRequested ? "正在取消" : "正在合成"}…` : `旁白未完成：${job.error || labels[job.status] || job.status}`;
        panel.append(generate, cancel, status);
        if (narr.asset && safeAsset(narr.asset)) {
            const asset = narr.asset, preview = node("div", ""); preview.id = "narration-preview";
            const audio = document.createElement("audio"); audio.id = "narration-audio"; audio.controls = true; audio.preload = "none"; audio.src = asset.audioUrl;
            const link = node("a", "下载旁白文本"); link.id = "narration-text-link"; link.href = asset.textUrl; link.download = "narration.txt";
            preview.append(node("p", `试听：${asset.voice?.description || "本地声音"} · 时长 ${asset.durationSeconds.toFixed(3)} 秒 · ${asset.sampleRate} Hz`), audio, link); panel.append(preview);
        }
        const now = node("div", ""); now.id = "narration-current";
        if (editor.narration && current) {
            const audio = document.createElement("audio"); audio.id = "narration-current-audio"; audio.controls = true; audio.preload = "none"; audio.src = current.audioUrl;
            const link = node("a", "下载已挂接旁白文本"); link.id = "narration-current-text"; link.href = current.textUrl; link.download = "narration.txt";
            now.append(node("p", `当前已挂接旁白：起点第 ${editor.narration.startFrame} 帧（${(editor.narration.startFrame / fps).toFixed(3)} 秒） · 音量 ${editor.narration.gainDb} dB · ${editor.narration.ducking === "narration-v1" ? "旁白时压低原声和配乐" : "不压低"} · 时长 ${current.durationSeconds.toFixed(3)} 秒`), audio, link);
        } else if (editor.narration) now.append(node("p", "已挂接旁白，但旁白信息无法读取；可移除后重新生成。"));
        else now.append(node("p", editor.narrationChanged ? "旁白将被移除，保存新版本后生效。" : "当前没有挂接旁白。"));
        panel.append(now);
        const startLabel = node("label", "旁白起点（成片秒数）"), start = document.createElement("input"); start.id = "narration-start"; start.type = "number"; start.min = "0"; start.step = "any"; start.required = true; start.value = String(Number((narr.startFrame / fps).toFixed(6))); startLabel.append(start);
        const frameText = node("p", ""); frameText.id = "narration-start-frame";
        const gainLabel = node("label", "旁白音量（dB，0 为原音量）"), gain = document.createElement("input"); gain.id = "narration-gain"; gain.type = "number"; gain.min = "-60"; gain.max = "0"; gain.step = "any"; gain.required = true; gain.value = String(narr.gainDb); gainLabel.append(gain);
        const duckLabel = node("label", "旁白时压低原声和配乐"), duck = document.createElement("input"); duck.id = "narration-ducking"; duck.type = "checkbox"; duck.checked = narr.ducking; duckLabel.prepend(duck);
        const fit = node("p", ""); fit.id = "narration-fit"; fit.setAttribute("role", "status");
        const attach = node("button", "挂接到剪辑"); attach.id = "narration-attach"; attach.type = "button";
        const remove = node("button", "移除旁白"); remove.id = "narration-remove"; remove.type = "button";
        panel.append(startLabel, frameText, gainLabel, duckLabel, fit, attach, remove);
        const valid = () => start.checkValidity() && gain.checkValidity();
        function update() {
            frameText.textContent = `起点对应成片第 ${narr.startFrame} 帧（${(narr.startFrame / fps).toFixed(3)} 秒，帧率 ${fps}）`;
            const length = [...text.value].length; count.textContent = `${length} / 10000 字`;
            generate.disabled = running || !state.project || !narr.voiceId || !text.value.trim() || length > 10000;
            attach.disabled = !candidate || !valid(); remove.disabled = !editor.narration;
            const warnings = [];
            if (editor.narration && current) warnings.push(["已挂接", current]);
            if (candidate && (!current || candidate.assetJobId !== current.assetJobId || candidate.receiptSha256 !== current.receiptSha256)) warnings.push(["待挂接", candidate]);
            fit.textContent = warnings.map(([name, asset]) => fitWarning(editor, asset, narr.startFrame) && `${name}：${fitWarning(editor, asset, narr.startFrame)}`).filter(Boolean).join("\n");
        }
        function changed(message) { editor.narrationChanged = true; state.dirty = true; $("editor-summary").textContent = message; controls(); }
        function mirror() {
            if (!editor.narration) return;
            editor.narration = {...editor.narration, startFrame: narr.startFrame, gainDb: narr.gainDb, ducking: narr.ducking ? "narration-v1" : "off"};
            changed("旁白设置已修改，请保存新版本后生成视频。"); update();
        }
        start.addEventListener("input", () => {
            if (locked()) return; start.setCustomValidity("");
            const frame = Math.round(Number(start.value) * fps);
            if (start.validity.valid && Number.isSafeInteger(frame) && frame >= 0) { narr.startFrame = frame; mirror(); }
            else { start.setCustomValidity("请填写不小于 0 的起点秒数。"); if (editor.narration) { state.dirty = true; controls(); } }
            update();
        });
        gain.addEventListener("input", () => {
            if (locked()) return; gain.setCustomValidity("");
            if (gain.validity.valid) { narr.gainDb = Number(gain.value); mirror(); }
            else { gain.setCustomValidity("请填写 -60 到 0 的音量。"); if (editor.narration) { state.dirty = true; controls(); } }
            update();
        });
        duck.addEventListener("change", () => { if (locked()) return; narr.ducking = duck.checked; mirror(); update(); });
        attach.addEventListener("click", () => {
            if (locked() || !candidate || !valid()) return;
            editor.narration = {assetJobId: candidate.assetJobId, receiptSha256: candidate.receiptSha256, startFrame: narr.startFrame, gainDb: narr.gainDb, ducking: narr.ducking ? "narration-v1" : "off"};
            editor.narrationAsset = candidate; changed("旁白已挂接，请保存新版本后生成视频。"); showNarration(editor);
        });
        remove.addEventListener("click", () => { if (locked() || !editor.narration) return; editor.narration = null; changed("旁白将被移除，请保存新版本后生成视频。"); showNarration(editor); });
        update();
        if (focusId && $(focusId)) { $(focusId).focus(); if (Number.isInteger(caret)) try { $(focusId).setSelectionRange(caret, caret); } catch { /* Number inputs have no caret. */ } }
    }
    function voiceLanguages(language) {
        if (typeof language !== "string") return [];
        return language.split(";").map(tag => tag.trim().toLowerCase())
            .map(tag => ["0804", "zh-cn"].includes(tag) ? "804" : tag);
    }
    async function loadVoices() {
        try {
            const data = await api("/api/creation/voices");
            if (!Array.isArray(data.voices) || data.voices.some((v) => typeof v.voiceId !== "string" || !v.voiceId)) throw new Error("声音列表无效。");
            // Older local-only responses predate the paid flag. This panel cannot confirm cloud charges.
            narr.voices = data.voices.filter(v => (v.paid === false || v.paid === undefined)
                && v.available !== false && !/^(cosyvoice|qwen-tts):/.test(v.voiceId));
            narr.license = data.licenseStatus;
            narr.voiceId = (narr.voices.find(v => v.voiceId === data.defaultVoiceId)
                || narr.voices.find(v => voiceLanguages(v.language).includes("804"))
                || narr.voices[0])?.voiceId || "";
            narr.notice = narr.voices.length ? "" : "此电脑没有可用的本地声音，可继续其他编辑。";
        } catch { narr.voices = []; narr.voiceId = ""; narr.notice = "本地声音不可用，可继续其他编辑"; }
        refreshNarration();
    }
    async function draftNarration(editor) {
        const epoch = state.epoch;
        try {
            const data = await api(`/api/creation/jobs/${encodeURIComponent(editor.parentJobId)}/narration-script?planId=${encodeURIComponent(editor.planId)}`);
            if (epoch !== state.epoch || state.editor !== editor) return;
            if (typeof data.text !== "string" || !data.text) { narr.scriptNote = "已保存镜头没有可用描述，无法生成草稿；可直接手写旁白。"; showNarration(editor); return; }
            narr.text = data.text;
            narr.scriptNote = `模板草稿，待人工核对：按约 ${data.charactersPerSecond} 字/秒估算朗读约 ${data.estimatedSeconds.toFixed(1)} 秒，成片 ${data.outputSeconds.toFixed(1)} 秒${data.omittedClips ? `；${data.omittedClips} 个镜头因时长或描述缺失未写入` : ""}${data.citations?.length ? `；引用知识：${data.citations.map((c) => `“${c.text}”${c.citation}`).join("；")}` : ""}。请修改后再生成试听。`;
        } catch (error) { if (epoch !== state.epoch) return; narr.scriptNote = `草稿生成失败：${error.message}`; }
        showNarration(editor);
    }
    async function generateNarration() {
        const text = narr.text, voiceId = narr.voiceId;
        if (!state.project || !voiceId || !text.trim() || [...text].length > 10000 || (narr.job && (narr.job.submitting || ["pending", "running"].includes(narr.job.status)))) return;
        const epoch = state.epoch, payload = {projectId: state.project, text, voiceId}, job = {jobId: "", status: "pending", submitting: true, error: "", cancelRequested: false};
        clearTimeout(narr.timer); narr.job = job; refreshNarration();
        try {
            const result = await api("/api/creation/narrations", {...payload, requestId: requestId("narration", payload)});
            if (epoch !== state.epoch || narr.job !== job) return;
            delete state.intents.narration; job.jobId = result.jobId; job.submitting = false; job.status = result.status || "pending"; refreshNarration(); pollNarration(job, epoch);
        } catch (error) { if (epoch === state.epoch && narr.job === job) { job.submitting = false; job.status = "failed"; job.error = error.message; refreshNarration(); } }
    }
    function pollNarration(job, epoch) {
        const tick = async () => {
            try {
                const data = await api(`/api/creation/jobs/${encodeURIComponent(job.jobId)}`);
                if (epoch !== state.epoch || narr.job !== job) return;
                if (data.kind !== "narration" || data.jobId !== job.jobId || data.projectId !== state.project) throw new Error("旁白任务不属于当前项目。");
                job.status = data.status; job.error = data.error ? data.error.message : "";
                if (data.status === "completed") { const asset = checkedAsset(data.narrationAsset); if (asset.assetJobId !== job.jobId) throw new Error("旁白信息与任务不匹配。"); narr.asset = asset; }
                else if (["pending", "running"].includes(data.status)) narr.timer = setTimeout(tick, 1000);
                refreshNarration();
            } catch (error) { if (epoch === state.epoch && narr.job === job) { job.status = "failed"; job.error = error.message; refreshNarration(); } }
        };
        clearTimeout(narr.timer); void tick();
    }
    async function cancelNarration() {
        const job = narr.job; if (!job?.jobId) return;
        try { await api("/api/creation/narration-cancel", {jobId: job.jobId}); job.cancelRequested = true; } catch (error) { job.error = error.message; notice(`取消失败：${error.message}`); }
        refreshNarration();
    }
    let replacementToken = 0, replacement = null;
    function closeReplacement() {
        replacementToken++; replacement = null;
        $("replacement-panel").hidden = true; $("confirm-replacement").disabled = true;
        const video = $("replacement-preview"); video.pause(); video.removeAttribute("src"); video.load(); video.ontimeupdate = null;
    }
    async function openReplacement(targetClipId) {
        if (state.busy || state.editing) return;
        closeReplacement(); const token = replacementToken, epoch = state.epoch, view = state.view, editor = state.editor;
        const current = () => token === replacementToken && epoch === state.epoch && view === state.view && editor === state.editor;
        $("replacement-panel").hidden = false; $("replacement-status").textContent = "正在读取根请求已选录像的事件…";
        $("replacement-candidates").replaceChildren();
        try {
            const data = await api(`/api/creation/jobs/${encodeURIComponent(editor.parentJobId)}/candidates?planId=${encodeURIComponent(editor.planId)}`);
            if (!current()) return;
            if (!/^[a-f0-9]{64}$/.test(data.candidateManifestSha256) || (editor.candidateManifestSha256 && editor.candidateManifestSha256 !== data.candidateManifestSha256)) throw new Error("候选清单身份不匹配，请重新读取版本。");
            replacement = {editor, targetClipId, data, candidate: null};
            for (const c of data.candidates) $("replacement-candidates").append(new Option(`${c.sourceName || "已选录像"} · ${(c.startUs / 1e6).toFixed(3)}–${(c.endUs / 1e6).toFixed(3)} 秒 · ${c.scriptDraft || "无描述"}${c.uncertainty ? ` · ${c.uncertainty}` : ""}`, c.candidateId));
            if (data.candidates.length) void previewReplacement();
            else $("replacement-status").textContent = "此根请求没有可替换事件。";
        } catch (error) { if (current()) $("replacement-status").textContent = error.message; }
    }
    async function previewReplacement() {
        const session = replacement; if (!session) return;
        const token = ++replacementToken, epoch = state.epoch, view = state.view;
        const current = () => token === replacementToken && epoch === state.epoch && view === state.view && session === replacement && session.editor === state.editor;
        const video = $("replacement-preview"); video.pause(); video.removeAttribute("src"); video.load(); video.ontimeupdate = null;
        $("confirm-replacement").disabled = true; session.candidate = null;
        const c = session.data.candidates.find((item) => item.candidateId === $("replacement-candidates").value);
        try {
            const url = new URL(c.previewUrl, location.origin), expected = `/api/creation/jobs/${encodeURIComponent(session.editor.parentJobId)}/candidate-video`;
            if (url.origin !== location.origin || url.pathname !== expected || url.hash || url.username || url.password || url.searchParams.size !== 3 || url.searchParams.get("planId") !== session.editor.planId || url.searchParams.get("candidateManifestSha256") !== session.data.candidateManifestSha256 || url.searchParams.get("candidateId") !== c.candidateId) throw new Error("候选预览地址身份不匹配。");
            const old = session.editor.clips.find((clip) => clip.clipId === session.targetClipId), fps = session.editor.fps;
            const frames = Math.min(clipFrames(old, fps), Math.floor((c.endUs - c.startUs) * fps / 1e6));
            if (frames < 1) throw new Error("候选不足一个输出帧。");
            const endUs = c.startUs + Math.ceil(frames * 1e6 / fps);
            session.candidate = {...c, endUs};
            const description = `${frames} 帧，比原镜头${frames >= clipFrames(old, fps) ? "增加" : "减少"} ${Math.abs(frames - clipFrames(old, fps))} 帧。旧手写字幕不移到新画面；两侧转场归直接切换；替换后速度为1x。`;
            $("replacement-status").textContent = description + "正在校验原片时钟…";
            $("confirm-replacement").disabled = state.busy;
            const result = await SourceClock.establish(SourceClock.clockCandidates(c), url.href, 10000);
            if (!current()) return;
            if (!result.established || !SourceClock.intervalReplayable(result.clock, c.startUs, endUs)) { $("replacement-status").textContent = description + "原片预览不可用；仍可明确选择并在成片中复核。"; return; }
            await SourceClock.prepare(video, url.href); if (!current()) return;
            const position = await SourceClock.settleExact(video, SourceClock.sourceUsToPlayerSeconds(result.clock, c.startUs), {timeoutMs: 10000, toleranceSeconds: result.clock.axisToleranceUs / 1e6, isCurrent: current});
            if (!current()) return;
            if (position === null) throw new Error("原片预览定位失败；可选择后复核成片。");
            const end = SourceClock.sourceUsToPlayerSeconds(result.clock, endUs);
            video.ontimeupdate = () => { if (!current() || video.currentTime >= end) video.pause(); };
            $("replacement-status").textContent = description + "原片时钟已核对。";
            await video.play(); if (!current()) video.pause();
        } catch (error) { if (current()) $("replacement-status").textContent = error.message; }
    }
    $("replacement-candidates").addEventListener("change", () => { void previewReplacement(); });
    $("confirm-replacement").addEventListener("click", () => {
        const session = replacement; if (!session?.candidate || session.editor !== state.editor || state.busy || state.editing) return;
        const editor = session.editor, index = editor.clips.findIndex((c) => c.clipId === session.targetClipId), c = session.candidate;
        if (index < 0) return;
        const clip = editor.clips[index];
        Object.assign(clip, {startUs: c.startUs, endUs: c.endUs, speed: {numerator: 1, denominator: 1}, transitionIn: {type: "cut", frames: 0}, scriptDraft: c.scriptDraft});
        clip.outputFrames = clipFrames(clip, editor.fps); editor.bounds[clip.clipId] = {startUs: c.startUs, endUs: c.endUs};
        if (editor.clips[index + 1]) editor.clips[index + 1].transitionIn = {type: "cut", frames: 0};
        editor.subtitleOverrides = editor.subtitleOverrides.filter((item) => item.clipId !== clip.clipId);
        editor.candidateManifestSha256 = session.data.candidateManifestSha256;
        editor.replacements.push({targetClipId: clip.clipId, candidateId: c.candidateId});
        closeReplacement(); state.dirty = true; showEditor(); controls(); notice("镜头已替换，请保存新版本后再编辑新镜头字幕、速度和两侧转场。");
    });
    const clipFrames = (clip, fps) => {
        if (![clip.startUs, clip.endUs, fps, clip.speed.numerator, clip.speed.denominator].every(Number.isSafeInteger)) return NaN;
        return Number(BigInt(clip.endUs - clip.startUs) * BigInt(fps) * BigInt(clip.speed.denominator) / (1000000n * BigInt(clip.speed.numerator)));
    };
    function transitionError(editor) {
        if (!editor) return "";
        for (let i = 0; i < editor.clips.length; i++) {
            const clip = editor.clips[i], t = clip.transitionIn;
            if (!t || !Number.isSafeInteger(t.frames) || (t.type === "cut" ? t.frames !== 0 : t.type !== "crossfade" || t.frames <= 0) || (i === 0 && (t.type !== "cut" || t.frames !== 0))) return "转场帧数须为正整数；直接切换和首镜头固定为 0 帧。";
            if (t.frames + (editor.clips[i + 1]?.transitionIn.frames || 0) >= clipFrames(clip, editor.fps)) return "每个镜头的入场与出场转场帧数之和必须小于镜头输出帧数，至少保留一帧独占，不能三重重叠。";
        }
        return "";
    }
    const commandRows = (editor) => editor.clips.map(({clipId, startUs, endUs, speed, transitionIn}) => ({clipId, startUs, endUs, speed, transitionIn}));
    function showCommand(editor) {
        let panel = $("command-controls");
        if (!panel) { panel = node("section", ""); panel.id = "command-controls"; $("editor-rows").before(panel); }
        const command = state.command && state.command.editor === editor ? state.command : (state.command = {editor, text: "", preview: null, snapshot: "", message: ""});
        panel.replaceChildren(node("h3", "一句话修改镜头"), node("p", "规则解析常见说法，不调用模型：前5秒太慢、删掉第3个镜头、第2个镜头慢放、把最后一个镜头移到最前、交换第1个和第2个、第4个镜头缩短到1.5秒、去掉转场、加交叉淡化。多句依次执行，后一句的镜头编号按前一句改完后的顺序；听不懂或做不到会整句拒绝。先预览，应用后保存新版本；祖先版本可撤销。"));
        const input = document.createElement("input"); input.id = "timeline-command"; input.type = "text"; input.maxLength = 500; input.value = command.text; input.placeholder = "例如：前5秒太慢，删掉最后一个镜头";
        const preview = node("button", "预览修改"), apply = node("button", "应用到编辑器"), status = node("p", command.message), list = node("ul", "");
        preview.id = "command-preview"; preview.type = "button"; apply.id = "command-apply"; apply.type = "button"; status.id = "command-status"; status.setAttribute("role", "status"); list.id = "command-changes";
        const label = node("label", "修改要求"); label.append(input);
        const stale = () => command.preview && command.snapshot !== JSON.stringify(commandRows(editor));
        if (command.preview) for (const change of command.preview.changes) list.append(node("li", change));
        apply.hidden = !command.preview; preview.disabled = !command.text.trim();
        input.addEventListener("input", () => { command.text = input.value; preview.disabled = !input.value.trim(); });
        input.addEventListener("keydown", (event) => { if (event.key === "Enter" && !preview.disabled) { event.preventDefault(); preview.click(); } });
        preview.addEventListener("click", async () => {
            if (state.busy || state.editing || !command.text.trim()) return;
            const epoch = state.epoch;
            try {
                const result = await api("/api/creation/timeline-commands", {text: command.text, fps: editor.fps, clips: commandRows(editor)});
                if (epoch !== state.epoch || state.editor !== editor) return;
                Object.assign(command, {preview: result, snapshot: JSON.stringify(commandRows(editor)), message: `预览：${result.beforeSeconds.toFixed(2)} → ${result.afterSeconds.toFixed(2)} 秒，尚未应用。`});
            } catch (error) { if (epoch !== state.epoch) return; Object.assign(command, {preview: null, message: `未修改：${error.message}`}); }
            showCommand(editor);
        });
        apply.addEventListener("click", () => {
            if (state.busy || state.editing || !command.preview) return;
            if (stale()) { Object.assign(command, {preview: null, message: "镜头在预览后又被修改，请重新预览。"}); showCommand(editor); return; }
            const byId = new Map(editor.clips.map((clip) => [clip.clipId, clip]));
            editor.clips = command.preview.clips.map((row) => { const clip = byId.get(row.clipId); Object.assign(clip, {startUs: row.startUs, endUs: row.endUs, speed: row.speed, transitionIn: row.transitionIn}); clip.outputFrames = clipFrames(clip, editor.fps); return clip; });
            const changes = command.preview.changes.length;
            Object.assign(command, {preview: null, text: "", message: `已应用 ${changes} 项修改，请检查后保存新剪辑版本。`});
            state.dirty = true; showEditor(); controls();
        });
        panel.append(label, preview, status, list, apply);
        const exportRow = node("p", "导出已保存版本的时间线（未在剪辑软件中实测导入）："); exportRow.id = "timeline-export";
        for (const [format, text] of [["fcpxml", "FCPXML"], ["otio", "OTIO"], ["xmeml", "Premiere XML"]]) {
            const link = node("a", text); link.href = `/api/creation/jobs/${encodeURIComponent(editor.parentJobId)}/timeline?planId=${encodeURIComponent(editor.planId)}&format=${format}`; link.download = ""; link.id = `timeline-${format}`;
            // The FCPXML sequence takes the frame size chosen for rendering at the moment of export.
            link.addEventListener("click", () => { const url = new URL(link.href, location.href); url.searchParams.set("size", $("size").value.replace(",", "x")); link.href = url.pathname + url.search; });
            exportRow.append(" ", link);
        }
        panel.append(exportRow);
    }
    function showEditor() {
        const editor = state.editor;
        showAudio(editor); showNarration(editor); showCommand(editor);
        $("editor-rows").replaceChildren(); $("ancestry").replaceChildren();
        const totalFrames = editor.clips.reduce((n, c) => n + clipFrames(c, editor.fps) - c.transitionIn.frames, 0);
        const totalSeconds = totalFrames / editor.fps;
        const error = transitionError(editor);
        const target = editor.targetDuration;
        const difference = Number.isFinite(target) ? ` · 原目标 ${target} 秒，实际${totalSeconds > target ? "超出" : "少于"} ${Math.abs(totalSeconds - target).toFixed(3)} 秒（允许手动编辑，原需求不变）` : "";
        $("editor-summary").textContent = `${editor.clips.length} 个镜头 · ${totalSeconds.toFixed(3)} 秒 · ${totalFrames} 帧（扣除转场重叠）${difference}${state.dirty ? " · 有未保存修改，请保存新版本后生成视频" : " · 已保存"}`;
        if (error) $("editor-summary").textContent += ` · ${error}`;
        // A long clip list is folded by default: most people render without per-clip edits.
        let toggle = $("rows-toggle");
        if (!toggle) {
            toggle = node("button", ""); toggle.id = "rows-toggle"; toggle.type = "button"; toggle.className = "secondary";
            toggle.addEventListener("click", () => { state.rowsOpen = !state.rowsOpen; showEditor(); });
            $("editor-rows").before(toggle);
        }
        const folded = editor.clips.length > 12 && !state.rowsOpen;
        toggle.hidden = editor.clips.length <= 12;
        toggle.textContent = folded ? `逐个调整 ${editor.clips.length} 个镜头（可选）` : "收起镜头列表";
        $("editor-rows").hidden = folded;
        let startFrame = 0;
        editor.clips.forEach((clip, index) => {
            if (index) startFrame -= clip.transitionIn.frames;
            const clipStart = startFrame;
            startFrame += clipFrames(clip, editor.fps);
            const row = node("article", ""); row.dataset.clipId = clip.clipId; row.className = "clip-row";
            const step = /^第\d+步$/, role = step.test(clip.role || "") ? `第${editor.clips.slice(0, index + 1).filter((c) => step.test(c.role || "")).length}步` : clip.role;
            row.append(node("h3", `镜头 ${index + 1}${role ? ` · ${role}` : ""}`), node("p", clip.scriptDraft || "无描述"));
            const original = editor.bounds[clip.clipId];
            for (const field of ["start", "end"]) {
                const label = node("label", field === "start" ? "入点（原录像秒数）" : "出点（原录像秒数）");
                const input = document.createElement("input"); input.type = "number"; input.step = "0.000001"; input.min = original.startUs / 1e6; input.max = original.endUs / 1e6;
                input.dataset.field = field; input.value = String((field === "start" ? clip.startUs : clip.endUs) / 1e6);
                input.addEventListener("change", () => {
                    if (state.busy || state.editing) return;
                    const startUs = Math.round(Number(row.querySelector('[data-field="start"]').value) * 1e6);
                    const endUs = Math.round(Number(row.querySelector('[data-field="end"]').value) * 1e6);
                    const frames = clipFrames({...clip, startUs, endUs}, editor.fps);
                    if (!Number.isSafeInteger(startUs) || !Number.isSafeInteger(endUs) || startUs < original.startUs || endUs > original.endUs || frames < 1) { notice("入点和出点需在父版本范围内，并至少保留一帧。"); showEditor(); return; }
                    clip.startUs = startUs; clip.outputFrames = frames; clip.endUs = endUs;
                    state.dirty = true; showEditor(); controls();
                });
                label.append(input); row.append(label);
            }
            const speedLabel = node("label", "播放速度"), speed = document.createElement("select");
            speed.dataset.field = "speed"; speed.disabled = state.busy || editor.replacements.some((r) => r.targetClipId === clip.clipId);
            for (const value of ["0.5", "1", "2"]) speed.append(new Option(`${value}x`, value));
            speed.value = String(clip.speed.numerator / clip.speed.denominator);
            speed.addEventListener("change", () => {
                if (state.busy || state.editing) return;
                const selected = {"0.5": {numerator: 1, denominator: 2}, "1": {numerator: 1, denominator: 1}, "2": {numerator: 2, denominator: 1}}[speed.value];
                const frames = clipFrames({...clip, speed: selected}, editor.fps);
                if (frames < 1) { notice("此速度下不足一输出帧，请保留更长的源片段。"); showEditor(); return; }
                clip.speed = selected; clip.outputFrames = frames;
                state.dirty = true; showEditor(); controls();
            });
            speedLabel.append(speed); row.append(speedLabel);
            const transitionLabel = node("label", "与上一镜头连接"), transition = document.createElement("select");
            transition.dataset.field = "transition"; transition.append(new Option("直接切换", "cut"), new Option("交叉淡化", "crossfade"));
            const replacementConnection = editor.replacements.some((r) => r.targetClipId === clip.clipId || r.targetClipId === editor.clips[index - 1]?.clipId);
            transition.value = clip.transitionIn.type; transition.disabled = index === 0 || state.busy || replacementConnection;
            const framesLabel = node("label", "转场帧数"), frames = document.createElement("input");
            frames.type = "number"; frames.step = "1"; frames.min = "1"; frames.dataset.field = "transition-frames";
            frames.value = String(clip.transitionIn.frames); frames.disabled = index === 0 || transition.value === "cut" || state.busy || replacementConnection;
            transition.addEventListener("change", () => {
                if (state.busy || state.editing || index === 0) return;
                clip.transitionIn = {type: transition.value, frames: transition.value === "cut" ? 0 : 1};
                state.dirty = true; showEditor(); controls();
            });
            frames.addEventListener("change", () => {
                if (state.busy || state.editing || index === 0) return;
                clip.transitionIn.frames = frames.value === "" ? NaN : Number(frames.value);
                state.dirty = true; showEditor(); controls();
            });
            transitionLabel.append(transition); framesLabel.append(frames); row.append(transitionLabel, framesLabel);
            row.append(node("p", `输出起点 ${clipStart} 帧 · ${(clipStart / editor.fps).toFixed(3)} 秒`));
            row.append(node("p", `输出 ${clip.outputFrames} 帧 · ${(clip.outputFrames / editor.fps).toFixed(3)} 秒；源出点 ${(clip.endUs / 1e6).toFixed(6)} 秒保持不变。舍弃尾部不足一输出帧的余量。`));
            const override = editor.subtitleOverrides.find((item) => item.clipId === clip.clipId);
            const subtitleLabel = node("label", "手写字幕（替换该镜头语音字幕）");
            const toggle = document.createElement("input"); toggle.type = "checkbox"; toggle.dataset.field = "subtitle-override"; toggle.checked = Boolean(override);
            toggle.disabled = state.busy || editor.replacements.some((r) => r.targetClipId === clip.clipId); subtitleLabel.prepend(toggle);
            const subtitle = document.createElement("textarea"); subtitle.dataset.field = "subtitle-text"; subtitle.maxLength = 2000; subtitle.rows = 3;
            subtitle.setAttribute("aria-label", `镜头 ${index + 1} 手写字幕`); subtitle.value = override?.text || ""; subtitle.disabled = !override || state.busy;
            const source = node("p", ""); source.className = "subtitle-source";
            function updateSubtitle() {
                if (state.busy || state.editing) return;
                editor.subtitleOverrides = editor.subtitleOverrides.filter((item) => item.clipId !== clip.clipId);
                if (toggle.checked) editor.subtitleOverrides.push({clipId: clip.clipId, text: subtitle.value});
                subtitle.disabled = !toggle.checked; state.dirty = true;
                $("editor-summary").textContent = "有未保存的字幕修改，请保存新版本后生成视频。";
                describeSource(); controls();
            }
            function describeSource() { source.textContent = toggle.checked ? (subtitle.value ? "字幕来源：你的手写文字，覆盖整个镜头。" : "已勾选但文字为空：此镜头不显示字幕。") : "字幕来源：此分析版本已有语音；无语音则无字幕。画面描述不会自动用作字幕。"; }
            toggle.addEventListener("change", updateSubtitle); subtitle.addEventListener("input", updateSubtitle); describeSource();
            row.append(subtitleLabel, subtitle, source);

            const replace = node("button", "选择其他事件替换"); replace.type = "button"; replace.dataset.action = "replace";
            replace.disabled = state.busy || editor.replacements.some((r) => r.targetClipId === clip.clipId);
            replace.addEventListener("click", () => { void openReplacement(clip.clipId); }); row.append(replace);
            for (const [action, text] of [["up", "上移"], ["down", "下移"], ["delete", "删除镜头"]]) {
                const button = node("button", text); button.type = "button"; button.dataset.action = action;
                button.disabled = state.busy || (action === "up" && index === 0) || (action === "down" && index === editor.clips.length - 1) || (action === "delete" && editor.clips.length === 1);
                button.addEventListener("click", () => {
                    if (state.busy || state.editing) return;
                    closeReplacement();
                    const predecessors = new Map(editor.clips.map((c, i) => [c.clipId, editor.clips[i - 1]?.clipId]));
                    if (action === "delete") editor.clips.splice(index, 1);
                    else { const next = index + (action === "up" ? -1 : 1); [editor.clips[index], editor.clips[next]] = [editor.clips[next], editor.clips[index]]; }
                    editor.clips.forEach((c, i) => { if (i === 0 || predecessors.get(c.clipId) !== editor.clips[i - 1]?.clipId) c.transitionIn = {type: "cut", frames: 0}; });
                    state.dirty = true; showEditor(); controls();
                }); row.append(button);
            }
            $("editor-rows").append(row);
        });
        for (const ancestor of editor.ancestry || []) {
            const button = node("button", `选择祖先${kindLabel(ancestor.kind)}（撤销到此版本）`); button.type = "button"; button.dataset.jobId = ancestor.jobId;
            button.addEventListener("click", () => { void loadEditor(ancestor.jobId, ancestor.planId, ancestor.kind === "revision"); }); $("ancestry").append(button);
        }
    }
    function showArtifact(artifact, renderId = state.job) {
        const video = document.createElement("video"); video.controls = true; video.preload = "metadata";
        const download = node("a", artifact.sizeBytes ? `下载 MP4（${(artifact.sizeBytes / 1048576).toFixed(2)} MB）` : "下载 MP4");
        // Only serve artifacts through the workspace's job media endpoint.
        const prefix = `/api/creation/jobs/${encodeURIComponent(renderId)}/video`;
        for (const value of [artifact.previewUrl, artifact.downloadUrl]) {
            const url = new URL(value, location.origin);
            if (url.origin !== location.origin || url.pathname !== prefix) throw new Error("成片地址无效，请刷新任务。");
        }
        video.src = artifact.previewUrl; download.href = artifact.downloadUrl; download.download = "video.mp4";
        $("artifact").append(video, download);
        if (artifact.watermark) $("artifact").append(node("p", `成片右上角带“${artifact.watermark}”水印（Free 套餐，生成时确定）。`));
        if (artifact.subtitleUrl) {
            const url = new URL(artifact.subtitleUrl, location.origin);
            if (url.origin !== location.origin || url.pathname !== `/api/creation/jobs/${encodeURIComponent(renderId)}/subtitles` || url.search || url.hash) throw new Error("字幕地址无效，请刷新任务。");
            const link = node("a", "下载 SRT 字幕"); link.id = "download-subtitles"; link.href = artifact.subtitleUrl; link.download = "subtitles.srt";
            const burned = artifact.subtitleBurnedCueCount;
            const note = Number.isInteger(burned) ? `SRT ${artifact.subtitleCueCount} 条 · ${burned > 0 ? `已烧入视频 ${burned} 段` : "视频无烧入字幕"}`
                : artifact.subtitleCueCount === 0 ? "字幕 0 条：SRT 为空。"
                : `字幕 ${artifact.subtitleCueCount} 条 · ${artifact.subtitleMode === "burn" ? "已烧入视频" : "独立导出"}`;
            $("artifact").append(node("p", note), link);
        }
        if (artifact.narrationTextUrl) {
            const url = new URL(artifact.narrationTextUrl, location.origin);
            if (url.origin !== location.origin || url.pathname !== `/api/creation/jobs/${encodeURIComponent(renderId)}/narration-text` || url.search || url.hash) throw new Error("旁白文本地址无效，请刷新任务。");
            const link = node("a", "下载旁白文本"); link.id = "download-narration-text"; link.href = artifact.narrationTextUrl; link.download = "narration.txt";
            $("artifact").append(link);
        }
    }
    const platformNames = {bilibili: "B站", douyin: "抖音", kuaishou: "快手", xiaohongshu: "小红书"};
    const packageFields = [
        ["video-width", "视频宽度", "video", "width"], ["video-height", "视频高度", "video", "height"],
        ["video-fit", "视频画面适配", "video", "fit"], ["cover-width", "封面宽度", "cover", "width"],
        ["cover-height", "封面高度", "cover", "height"], ["cover-fit", "封面画面适配", "cover", "fit"],
        ["max-bytes", "最大文件字节数（留空不配置）", "limits", "maxBytes"],
        ["min-duration-ms", "最短毫秒数（留空不配置）", "limits", "minDurationMs"],
        ["max-duration-ms", "最长毫秒数（留空不配置）", "limits", "maxDurationMs"],
        ["title-max-chars", "标题最多字数（留空不配置）", "limits", "titleMaxChars"],
        ["description-max-chars", "简介最多字数（留空不配置）", "limits", "descriptionMaxChars"],
        ["tag-max-count", "最多标签数（留空不配置）", "limits", "tagMaxCount"],
        ["required-tags", "必需标签（每行一个，留空不配置）", "limits", "requiredTags"]
    ];
    function fillProfile(profile) {
        packageProfile = structuredClone(profile);
        const select = $("package-platform");
        if (!Array.from(select.options).some((o) => o.value === profile.Platform)) select.append(new Option(platformNames[profile.Platform] || profile.Platform, profile.Platform));
        select.value = profile.Platform;
        $("package-version").textContent = `本地配置版本：${profile.RuleVersion} · ${profile.UpdatedAt}`;
        $("package-fields").replaceChildren();
        for (const [id, title, group, key] of packageFields) {
            const label = node("label", title), input = document.createElement(key === "fit" ? "select" : key === "requiredTags" ? "textarea" : "input");
            input.id = id;
            if (key === "fit") { input.append(new Option("完整画面（补边）", "pad"), new Option("填满画面（裁切）", "crop")); }
            else if (key !== "requiredTags") { input.type = "number"; input.step = "1"; input.min = group === "limits" ? "0" : "2"; input.required = group !== "limits"; }
            input.value = key === "requiredTags" ? profile.Fields[group][key].join("\n") : profile.Fields[group][key] ?? "";
            label.append(input); $("package-fields").append(label);
        }
        controls();
    }
    async function loadProfiles() {
        try {
            const data = await api("/api/creation/platform-profiles"); platformProfiles = data.profiles;
            $("package-platform").replaceChildren();
            for (const profile of platformProfiles) $("package-platform").append(new Option(platformNames[profile.Platform] || profile.Platform, profile.Platform));
            if (!packageProfile && platformProfiles.length) fillProfile(platformProfiles[0]);
            else if (packageProfile) $("package-platform").value = packageProfile.Platform;
            $("package-profile-notice").textContent = platformProfiles.length ? "本地预设可修改；修改后生成独立版本，原包保留。" : "平台预设暂不可用，已有创作功能仍可使用。";
        } catch { $("package-profile-notice").textContent = "平台预设暂不可用，已有创作功能仍可使用。"; }
    }
    function localSimulation(id, data) {
        const initial = "沙箱发布（本机模拟，不上传）";
        const publish = node("button", "正在读取模拟记录…"), trace = node("p", ""), note = node("p", "");
        publish.type = "button"; publish.id = "sandbox-publish";
        trace.id = "sandbox-trace"; trace.setAttribute("role", "status");
        note.setAttribute("role", "alert");
        const names = {submitted: "已提交", processing: "处理中", published: "已发布（模拟）"};
        const unavailable = data.localChecks !== "pass" || data.publicationEligibility === "blocked";
        let saved = null, needsRead = true;
        const update = async () => {
            if (publish.disabled) return;
            publish.disabled = true; note.textContent = "";
            try {
                let record;
                if (needsRead) {
                    const {records} = await api(`/api/creation/publish?packageJobId=${encodeURIComponent(id)}`);
                    record = records.at(-1);
                    if (!record && saved) throw Error("此前的模拟记录不可用，请核对平台包。");
                } else {
                    record = saved
                        ? await api(`/api/creation/publish/${encodeURIComponent(saved.publishId)}/advance`,
                            {packageJobId: id, expectedState: saved.state})
                        : await api("/api/creation/publish", {packageJobId: id, target: "sandbox"});
                }
                if (record && (record.packageJobId !== id || record.target !== "sandbox" || record.simulation !== true))
                    throw Error("模拟记录与当前平台包不一致。");
                trace.textContent = record ? `${record.note} 模拟编号 ${record.remoteId}：${record.events.map((e) => `${names[e.state]} ${e.at.slice(11, 19)}`).join(" → ")}` : "";
                saved = record;
                needsRead = false;
                publish.textContent = !record ? initial : record.state === "published" ? "本机模拟已完成"
                    : record.schemaVersion !== "sandbox-publish-v2" || !record.archiveSha256
                        ? "旧模拟记录，仅可查看" : "推进一步（本机模拟）";
            } catch (error) {
                needsRead = true;
                publish.textContent = "重新读取模拟记录";
                note.textContent = `未确认模拟结果：${error.message}`;
            } finally {
                publish.disabled = !needsRead && (unavailable || (!!saved && (saved.state === "published"
                    || saved.schemaVersion !== "sandbox-publish-v2" || !saved.archiveSha256)));
            }
        };
        publish.addEventListener("click", update);
        $("package-downloads").append(reviewControls(id), publish, trace, note);
        void update();
    }
    function showPackage(data, id) {
        fillProfile(data.profile); $("package-result").hidden = false;
        const watermarkNote = data.watermark ? "含 Free 水印；" : "";
        $("package-status").textContent = `生成：${data.generationStatus === "completed" ? "成功，文件可下载" : "尚未完成"}；${watermarkNote}本地限值：${({pass: "通过", fail: "未通过", unknown: "未知"})[data.localChecks] || "未知"}；发布资格：${data.publicationEligibility === "blocked" ? "受阻（仅供测试音乐或其他限制）" : "未核实"}。官方规则、素材权利和真人质量尚未核实。`;
        const validation = data.validation || {}, statuses = {pass: "通过", fail: "未通过", unknown: "未知", not_configured: "未配置"};
        const checkNames = {audioCodecs: "AAC 音轨", width: "视频宽度", height: "视频高度", codec: "编码", pixelFormat: "像素格式", frames: "帧数", fps: "帧率", maxBytes: "文件大小上限", minDurationMs: "最短时长", maxDurationMs: "最长时长", titleMaxChars: "标题字数", descriptionMaxChars: "简介字数", tagMaxCount: "标签数量", requiredTags: "必需标签"};
        const lines = Object.entries(validation.checks || {}).map(([key, status]) => `${checkNames[key] || key}：${statuses[status] || "未知"}`);
        lines.push(`官方规则：${statuses[validation.platformRules] || "未知"}；素材权利：${statuses[validation.sourceRights] || "未知"}；真人质量：${statuses[validation.humanQuality] || "未知"}`);
        $("package-validation").textContent = lines.join("；");
        $("package-downloads").replaceChildren(); $("package-preview").replaceChildren();
        const prefix = `/api/creation/jobs/${encodeURIComponent(id)}/package-files/`;
        for (const file of ["video.mp4", "cover.png", "title.txt", "description.txt", "tags.json", "platform.json", "validation.json", "package.zip"]) {
            const url = prefix + file;
            const parsed = new URL(url, location.origin);
            if (parsed.origin !== location.origin || parsed.pathname !== url || parsed.search || parsed.hash) throw new Error("预览包地址无效。");
            const link = node("a", `下载 ${file}`); link.href = url; link.download = file; link.dataset.file = file; $("package-downloads").append(link);
            if (file === "package.zip") {
                localSimulation(id, data);
            }
            if (file === "video.mp4" || file === "cover.png") { const media = document.createElement(file === "video.mp4" ? "video" : "img"); media.src = url; if (file === "video.mp4") { media.controls = true; media.preload = "metadata"; } else media.alt = "平台预览包封面"; $("package-preview").append(media); }
        }
    }
    async function loadPublication(id, kind, epoch, view) {
        const data = await api(`/api/creation/jobs/${encodeURIComponent(id)}/publication`);
        if (epoch !== state.epoch || view !== state.view) return;
        const rate = data.fps;
        const fps = typeof rate === "number" ? rate : (Number.isSafeInteger(rate?.numerator) && rate.numerator > 0 && Number.isSafeInteger(rate?.denominator) && rate.denominator > 0 ? rate.numerator / rate.denominator : NaN);
        if (!/^[a-f0-9]{32}$/.test(data.renderJobId) || (kind === "render" && data.renderJobId !== id) || !Number.isSafeInteger(data.frames) || data.frames < 1 || !Number.isFinite(fps) || fps <= 0) throw new Error("成片信息无效。");
        const video = new URL(data.videoUrl, location.origin);
        if (video.origin !== location.origin || video.pathname !== `/api/creation/jobs/${data.renderJobId}/video` || video.search || video.hash) throw new Error("成片地址无效。");
        if (kind === "publication") showArtifact({previewUrl: data.videoUrl, downloadUrl: data.videoUrl, sizeBytes: 0}, data.renderJobId);
        state.publication = {...data, fps};
        $("package-form").hidden = !(kind === "publication" && data.publicationJobId && data.publicationReceiptSha256);
        $("cover-frame").max = data.frames - 1; $("cover-frame").value = data.coverFrame;
        $("publication-title").value = data.title; $("publication-description").value = data.description; $("publication-tags").value = data.tags.join(", ");
        $("publication-form").hidden = false;
        if (kind === "publication") {
            const prefix = `/api/creation/jobs/${encodeURIComponent(id)}/publication-files/`;
            $("publication-cover").src = prefix + "cover.png"; $("publication-cover").hidden = false;
            for (const file of ["cover.png", "title.txt", "description.txt", "tags.json", "publication.json"]) {
                const link = node("a", `下载 ${file}`); link.href = prefix + file; link.download = file; link.dataset.file = file; $("publication-downloads").append(link);
            }
        }
        controls();
    }
    async function openJob(id) {
        clearTimeout(state.timer); const epoch = state.epoch, view = ++state.view;
        state.job = id; save(); clearView();
        async function poll() {
            try {
                const job = await api(`/api/creation/jobs/${encodeURIComponent(id)}`);
                if (epoch !== state.epoch || view !== state.view) return;
                if (job.projectId !== state.project || job.jobId !== id) throw new Error("任务不属于当前项目。");
                $("job-status").textContent = `${kindLabel(job.kind)} · ${labels[job.status] || job.status}${job.error ? `：${job.error.message}（${job.error.code}）` : ""}`;
                if (job.status === "completed") {
                    if (job.kind === "package") {
                        const data = job.package || await api(`/api/creation/jobs/${encodeURIComponent(id)}/package`);
                        if (epoch !== state.epoch || view !== state.view) return;
                        if (data.publicationJobId) await loadPublication(data.publicationJobId, "publication", epoch, view);
                        if (epoch !== state.epoch || view !== state.view) return;
                        showPackage(data, id);
                    }
                    else if (job.kind === "narration") { narr.asset = checkedAsset(job.narrationAsset); notice("旁白已读取。选择方案或剪辑版本后，可在“旁白”面板挂接。"); }
                    else if (job.kind === "plan") showPlans(job);
                    else if (job.kind === "revision") { const editor = job.editor || await api(`/api/creation/jobs/${encodeURIComponent(id)}/edit?planId=${encodeURIComponent(job.planId || "")}`); if (epoch !== state.epoch || view !== state.view) return; await loadEditor(id, editor.planId, true); }
                    else if (["render", "publication"].includes(job.kind)) {
                        if (job.kind === "render" && job.artifact) showArtifact(job.artifact);
                        await loadPublication(id, job.kind, epoch, view);
                    }
                    void history(epoch);
                }
                else if (["pending", "running"].includes(job.status)) state.timer = setTimeout(poll, 1000);
            } catch (error) { if (epoch === state.epoch && view === state.view) notice(`任务回查失败：${error.message}。可从历史重新打开。`); }
        }
        await poll();
    }
    // Show what was just opened where it appears, not somewhere far above the click.
    function reveal(kind) {
        const target = kind === "plan" ? $("step-plans") : kind === "revision" ? $("editor") : $("step-result");
        target.scrollIntoView({block: "start"});
    }
    async function history(epoch = state.epoch) {
        const project = state.project; if (!project) return;
        try {
            const data = await api(`/api/creation/jobs?projectId=${encodeURIComponent(project)}`);
            if (epoch !== state.epoch) return;
            $("history").replaceChildren();
            // Grouped by kind, finished videos first; each group shows its newest few until expanded.
            const filter = $("history-kind").value, jobs = data.jobs.slice(0, 100);
            for (const kind of ["render", "plan", "revision", "publication", "package", "narration"]) {
                if (filter !== "all" && filter !== kind) continue;
                const group = jobs.filter((job) => job.kind === kind); if (!group.length) continue;
                $("history").append(node("h3", `${kindLabel(kind)}（${group.length}）`));
                const limit = filter === "all" ? 8 : group.length, buttons = [];
                group.forEach((job, index) => {
                    const button = node("button", `${kindLabel(job.kind)} · ${labels[job.status] || job.status} · ${humanTime(job.createdAt)}${job.error ? ` · ${job.error.message}` : ""}`);
                    button.type = "button"; button.hidden = index >= limit;
                    button.addEventListener("click", () => { void openJob(job.jobId).then(() => reveal(job.kind)); });
                    buttons.push(button); $("history").append(button);
                });
                if (group.length > limit) {
                    const more = node("button", `显示更早的 ${group.length - limit} 项`); more.type = "button"; more.className = "more";
                    more.addEventListener("click", () => { buttons.forEach((b) => { b.hidden = false; }); more.remove(); }); $("history").append(more);
                }
            }
            if (!data.jobs.length) $("history").append(node("p", "此项目暂无创作任务。"));
        } catch (error) { if (epoch === state.epoch) notice(error.message); }
    }
    async function projectChanged(restoreJob = "") {
        const epoch = ++state.epoch; ++state.view; clearTimeout(state.timer);
        state.project = $("project").value; state.job = restoreJob; state.intents = {}; state.busy = false; clearTimeout(narr.timer); narr.job = null; narr.asset = null; save(); clearView(); $("runs").replaceChildren(); $("history").replaceChildren();
        if (team.reload) void team.reload();
        if (!state.project) return;
        notice("正在读取可用素材…");
        try {
            const data = await api(`/api/runs?project=${encodeURIComponent(state.project)}`);
            if (epoch !== state.epoch) return;
            for (const run of data.runs.filter((r) => r.completedEligible === true)) {
                const label = node("label", ""), check = document.createElement("input"); check.type = "checkbox"; check.value = run.id; check.addEventListener("change", controls);
                label.append(check, document.createTextNode(`${run.sourceName} · 版本 ${run.id.slice(0, 8)}`)); $("runs").append(label);
            }
            restoreRuns();
            notice($("runs").childElementCount ? "请选择素材，填写需求后生成方案。" : "此项目没有已完成分析的录像，暂不能生成方案。"); controls();
            void history(epoch); if (restoreJob && epoch === state.epoch) await openJob(restoreJob);
        } catch (error) { if (epoch === state.epoch) notice(error.message); }
    }
    async function submit(kind, payload) {
        if (state.busy) return;
        const epoch = state.epoch, view = state.view; state.busy = true; controls(); notice("正在提交任务…");
        try {
            const path = `/api/creation/${{plan: "plans", revision: "revisions", render: "renders", publication: "publications", package: "packages"}[kind]}`;
            const {revisionGuard, ...edits} = payload;
            const confirmed = revisionGuard || state.branch?.edits === JSON.stringify(edits);
            let result;
            if (kind === "revision" && confirmed) {
                state.branch = {edits: JSON.stringify(edits)};
                const {submitRevision} = await import("/assets/studio/api.js");
                result = await submitRevision(edits, revisionGuard);
                result.clearBranch?.();
                state.branch = null;
            } else result = await api(path, {...payload, requestId: requestId(kind, payload)});
            if (epoch !== state.epoch || view !== state.view) return;
            delete state.intents[kind]; notice("任务已保存，可刷新页面继续查看。"); await openJob(result.jobId); void history(epoch);
        } catch (error) {
            if (epoch !== state.epoch || view !== state.view) return;
            const other = error.comparison;
            if (kind === "revision" && other && other.parentJobId === payload.parentJobId && other.planId === payload.planId) {
                const diff = other.differences.join("、") || "提交内容一致";
                if (confirm(`同一方案已有 ${other.savedClips} 镜的版本，当前草稿 ${other.draftClips} 镜。${diff}。另存为独立版本吗？`)) {
                    state.busy = false;
                    await submit(kind, {...payload, revisionGuard: other.revisionGuard});
                } else notice("当前修改已保留，可继续编辑。");
            } else notice(`${error.message}。再次提交相同内容会复用请求，不重复创建任务。`);
        }
        finally { if (epoch === state.epoch) { state.busy = false; if (state.editor) showEditor(); controls(); } }
    }
    $("package-platform").addEventListener("change", () => { const profile = platformProfiles.find((p) => p.Platform === $("package-platform").value); if (profile) fillProfile(profile); });
    $("package-form").addEventListener("submit", (event) => {
        event.preventDefault(); const publication = state.publication; if (!publication?.publicationJobId || !publication.publicationReceiptSha256 || !packageProfile) return;
        const profile = structuredClone(packageProfile);
        for (const [id, , group, key] of packageFields) {
            const value = $(id).value;
            profile.Fields[group][key] = key === "fit" ? value : key === "requiredTags" ? [...new Set(value.split(/\n/).map((s) => s.trim()).filter(Boolean))] : value === "" ? null : Number(value);
        }
        if (JSON.stringify(profile.Fields) !== JSON.stringify(packageProfile.Fields)) { profile.RuleVersion = packageProfile.RuleVersion + "-edited-" + requestId("profile", profile.Fields).slice(0, 8); state.intents.profile.updatedAt ||= new Date().toISOString(); profile.UpdatedAt = state.intents.profile.updatedAt; }
        void submit("package", {publicationJobId: publication.publicationJobId, expectedPublicationReceiptSha256: publication.publicationReceiptSha256, profile});
    });
    $("use-cover-frame").addEventListener("click", () => {
        const video = $("artifact").querySelector("video"), data = state.publication;
        if (!data || !video || state.busy) return;
        $("cover-frame").value = Math.min(data.frames - 1, Math.max(0, Math.floor(video.currentTime * data.fps)));
    });
    $("publication-tags").addEventListener("input", () => $("publication-tags").setCustomValidity(""));
    $("publication-form").addEventListener("submit", (event) => {
        event.preventDefault(); const data = state.publication; if (!data) return;
        const tagText = $("publication-tags").value;
        const tags = tagText === data.tags.join(", ") ? [...data.tags] : [...new Set(tagText.split(/[,，\n]/).map((s) => s.trim()).filter(Boolean))];
        if (tags.length > 20 || tags.some((tag) => tag.length > 50)) { $("publication-tags").setCustomValidity("最多20项，每项最多50字。"); $("publication-tags").reportValidity(); return; }
        const coverFrame = Number($("cover-frame").value);
        if (!Number.isSafeInteger(coverFrame) || coverFrame < 0 || coverFrame >= data.frames) return;
        void submit("publication", {renderJobId: data.renderJobId, expectedRenderReceiptSha256: data.expectedRenderReceiptSha256, coverFrame, title: $("publication-title").value, description: $("publication-description").value, tags});
    });
    (function knowledgePanel() {
        const form = $("brief"); if (!form) return;
        const panel = node("section", ""); panel.id = "knowledge-panel";
        panel.append(node("h3", "游戏知识（本机）"), node("p", "按“游戏”字段查找本机知识条目；每条带来源，修改会生成新版本、旧版本保留。不联网、不调用模型。"));
        const query = document.createElement("input"); query.id = "knowledge-query"; query.placeholder = "关键词，如 技能 新英雄";
        const find = node("button", "查找知识"); find.id = "knowledge-find"; find.type = "button";
        const list = node("div", ""); list.id = "knowledge-list";
        const title = document.createElement("input"); title.id = "knowledge-title"; title.placeholder = "条目标题"; title.maxLength = 100;
        const text = document.createElement("textarea"); text.id = "knowledge-text"; text.rows = 3; text.maxLength = 20000; text.placeholder = "条目内容（或选择文件）";
        const file = document.createElement("input"); file.id = "knowledge-file"; file.type = "file"; file.accept = ".txt,.md,.html,.htm,.png,.jpg,.jpeg,.bmp,.pdf";
        const kind = document.createElement("select"); kind.id = "knowledge-kind"; for (const [value, label] of [["official", "官方说明"], ["wiki", "Wiki/攻略站"], ["user", "用户资料"]]) kind.append(new Option(label, value));
        const label = document.createElement("input"); label.id = "knowledge-source"; label.placeholder = "来源说明，如 官网11月公告"; label.maxLength = 200;
        const save = node("button", "保存条目"), status = node("p", ""); save.id = "knowledge-save"; save.type = "button"; status.id = "knowledge-status"; status.setAttribute("role", "status");
        const queryLabel = node("label", "查找"); queryLabel.append(query);
        const dir = document.createElement("input"); dir.id = "knowledge-directory"; dir.placeholder = "本机文件夹路径，批量导入 txt／md";
        const includeMedia = document.createElement("input"); includeMedia.id = "knowledge-include-media"; includeMedia.type = "checkbox";
        const includeLabel = node("label", "同时导入截图／PDF（本机 OCR，可能有错字）"); includeLabel.prepend(includeMedia);
        const importDir = node("button", "从目录导入"); importDir.id = "knowledge-import-dir"; importDir.type = "button";
        const addBox = node("details", ""); addBox.append(node("summary", "新增知识条目"), title, text, file, kind, label, save, node("p", "或从本机目录批量导入（不联网）："), dir, includeLabel, importDir);
        panel.append(queryLabel, find, list, addBox, status); $("more-tools").append(panel);
        const game = () => form.elements.game.value.trim();
        async function refresh() {
            if (!game()) { status.textContent = "请先在需求里填写游戏名。"; return; }
            try {
                const data = await api(`/api/knowledge?game=${encodeURIComponent(game())}&q=${encodeURIComponent(query.value)}`);
                list.replaceChildren();
                if (!data.entries.length) list.append(node("p", "没有找到条目。"));
                for (const entry of data.entries) {
                    const item = node("article", ""); item.className = "knowledge-entry";
                    const insert = node("button", "插入到旁白"); insert.type = "button";
                    insert.addEventListener("click", () => {
                        const sentence = `${entry.text.slice(0, 120)}${entry.citation}`;
                        narr.text = narr.text ? `${narr.text}\n${sentence}` : sentence;
                        if (state.editor) showNarration(state.editor);
                        status.textContent = state.editor ? "已加入旁白文字，请核对后生成试听。" : "已加入旁白草稿；打开剪辑版本后可在旁白面板看到。";
                    });
                    item.append(node("strong", entry.title), node("p", entry.text.slice(0, 300)), node("small", entry.citation), insert);
                    list.append(item);
                }
                status.textContent = `找到 ${data.entries.length} 条。`;
            } catch (error) { status.textContent = `查找失败：${error.message}`; }
        }
        find.addEventListener("click", () => { void refresh(); });
        save.addEventListener("click", async () => {
            if (!game()) { status.textContent = "请先在需求里填写游戏名。"; return; }
            const body = {game: game(), title: title.value, sourceKind: kind.value, sourceLabel: label.value};
            try {
                if (file.files?.length) {
                    const bytes = new Uint8Array(await file.files[0].arrayBuffer()); let binary = ""; for (let i = 0; i < bytes.length; i += 32768) binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
                    Object.assign(body, {fileName: file.files[0].name, dataBase64: btoa(binary)});
                } else body.text = text.value;
                const entry = await api("/api/knowledge", body);
                status.textContent = `已保存“${entry.title}”。`; title.value = ""; text.value = ""; file.value = "";
                await refresh();
            } catch (error) { status.textContent = `保存失败：${error.message}`; }
        });
        importDir.addEventListener("click", async () => {
            if (!game()) { status.textContent = "请先在需求里填写游戏名。"; return; }
            if (!dir.value.trim()) { status.textContent = "请填写本机文件夹路径。"; return; }
            importDir.disabled = true;
            try {
                const report = await api("/api/knowledge-import", {
                    game: game(),
                    directory: dir.value.trim(),
                    sourceKind: kind.value,
                    sourceLabel: label.value,
                    includeMedia: includeMedia.checked,
                });
                if (!report || report.schemaVersion !== "knowledge-directory-import-v1" || !report.summary) {
                    throw new Error("目录导入结果格式不正确。");
                }
                const s = report.summary;
                status.textContent = `目录导入完成：成功 ${s.imported} · 跳过 ${s.skipped} · 失败 ${s.failed}（共扫描 ${s.considered} 个文件，不联网）。`;
                await refresh();
            } catch (error) { status.textContent = `目录导入失败：${error.message}`; }
            finally { importDir.disabled = false; }
        });
    })();
    const team = {value: null};
    (function teamPanel() {
        const history = $("history"); if (!history) return;
        const panel = node("section", ""); panel.id = "team-panel";
        const note = node("p", "操作人姓名由本人填写，不是登录账号；团队按当前项目分别保存。"); note.id = "team-honesty";
        const members = document.createElement("textarea"); members.id = "team-members"; members.rows = 3; members.placeholder = "每行 名字:角色（owner 负责人 / editor 编辑 / reviewer 审核 / viewer 只读）";
        const required = document.createElement("input"); required.id = "team-required"; required.placeholder = "必须出现的品牌词，逗号分隔";
        const forbidden = document.createElement("input"); forbidden.id = "team-forbidden"; forbidden.placeholder = "禁用词，逗号分隔";
        const reviewLabel = node("label", "发布前必须审核通过"), review = document.createElement("input"); review.type = "checkbox"; review.id = "team-review"; reviewLabel.prepend(review);
        const actor = document.createElement("input"); actor.id = "team-actor"; actor.placeholder = "你的名字（自报，须为负责人）";
        const save = node("button", "保存本项目团队"), status = node("p", ""); save.id = "team-save"; save.type = "button"; status.id = "team-status"; status.setAttribute("role", "status");
        const exports = node("p", "审计导出："); exports.id = "team-audit-exports";
        const jsonLink = node("a", "JSON"); jsonLink.id = "team-audit-json"; jsonLink.download = "";
        const csvLink = node("a", "CSV"); csvLink.id = "team-audit-csv"; csvLink.download = "";
        exports.append(" ", jsonLink, " · ", csvLink);
        const details = node("details", ""); details.append(node("summary", "团队与审核（本机按项目；无账号登录）"), note, members, required, forbidden, reviewLabel, actor, save, status, exports);
        panel.append(details); $("more-tools").append(panel);
        const list = (text) => text.split(/[,，\n]/).map((s) => s.trim()).filter(Boolean);
        let revision, conflict = false;
        const fill = ({team: value, revisionSha256}) => {
            team.value = value; revision = revisionSha256; conflict = false;
            save.textContent = "保存本项目团队";
            if (!value) {
                members.value = required.value = forbidden.value = ""; review.checked = false;
                status.textContent = "本项目尚未设置团队；不设置则不启用审核。"; return;
            }
            members.value = value.members.map((m) => `${m.name}:${m.role}`).join("\n"); required.value = value.brandTerms.required.join("，"); forbidden.value = value.brandTerms.forbidden.join("，"); review.checked = value.reviewRequired;
            status.textContent = `本项目团队 ${value.members.length} 人；${value.reviewRequired ? "发布前需审核" : "未要求审核"}。`; };
        const refreshExports = () => {
            if (!state.project) { jsonLink.removeAttribute("href"); csvLink.removeAttribute("href"); return; }
            const base = `/api/enterprise/audit?projectId=${encodeURIComponent(state.project)}`;
            jsonLink.href = `${base}&format=json`; csvLink.href = `${base}&format=csv`;
        };
        const load = async (compare = false) => {
            refreshExports();
            const projectId = state.project;
            save.disabled = true;
            if (!projectId) { fill({team:null}); status.textContent = "请先选择项目再设置团队。"; return; }
            try {
                const current = await api(`/api/enterprise/team?projectId=${encodeURIComponent(projectId)}`);
                if (projectId !== state.project) return;
                const note = compare ? ` 上次未保存：${members.value}；必需词：${required.value}；禁用词：${forbidden.value}；${review.checked ? "需审核" : "无需审核"}。请核对后手动修改。` : "";
                fill(current); status.textContent += note;
                save.disabled = false;
            } catch (error) {
                status.textContent = `团队设置暂不可用：${error.message}`;
                save.disabled = !compare;
            }
        };
        team.reload = load;
        void load();
        save.addEventListener("click", async () => {
            if (conflict) return load(true);
            const projectId = state.project;
            if (!projectId) { status.textContent = "请先选择项目。"; return; }
            const parsed = members.value.split("\n").map((line) => line.trim()).filter(Boolean).map((line) => { const [name, role] = line.split(/[:：]/).map((s) => s.trim()); return {name, role}; });
            try {
                const current = await api("/api/enterprise/team", {projectId, expectedTeamSha256: revision, actor: actor.value.trim(), team: {members: parsed, brandTerms: {required: list(required.value), forbidden: list(forbidden.value)}, reviewRequired: review.checked}});
                if (projectId !== state.project) return;
                fill(current); status.textContent += " 已保存。";
                refreshExports();
            } catch (error) {
                if (projectId !== state.project) return;
                if (error.code === "enterprise.team_conflict") {
                    conflict = true; save.textContent = "重新读取团队设置";
                }
                status.textContent = `保存失败：${error.message}`;
            }
        });
    })();
    function reviewControls(id) {
        const box = node("div", ""); box.id = "review-box";
        if (!team.value) return box;
        const who = document.createElement("select"); who.id = "review-actor"; for (const m of team.value.members) who.append(new Option(`${m.name}（${m.role}）`, m.name));
        const comment = document.createElement("input"); comment.id = "review-comment"; comment.placeholder = "审核意见（驳回必填；姓名自报）";
        const trace = node("p", ""); trace.id = "review-trace"; trace.setAttribute("role", "status");
        const history = node("details", ""); history.id = "review-history"; const summary = node("summary", "展开审核历史"); const list = node("ol", ""); list.id = "review-history-list"; history.append(summary, list);
        const honesty = node("p", "审核操作人姓名自报，不是登录账号。"); honesty.id = "review-honesty";
        const show = (record) => {
            if (!record) { trace.textContent = "尚未提交审核。"; list.replaceChildren(); summary.textContent = "展开审核历史（暂无）"; return; }
            const names = {unbound: "旧审核仅供查阅，请重新提交审核", pending: "审核中", approved: "已通过", rejected: "已驳回"};
            const last = record.events[record.events.length - 1];
            trace.textContent = `审核状态：${names[record.state]}；最近：${last.actor}${({submit: "提交", approve: "通过", reject: "驳回"})[last.action]}${last.comment ? `（${last.comment}）` : ""}`;
            list.replaceChildren();
            for (const event of [...(record.legacyEvents || []), ...record.events]) {
                const item = node("li", `${record.legacyEvents?.includes(event) ? "旧审核（仅查阅） · " : ""}${event.at || ""} · ${event.actor}（${event.role}）· ${({submit: "提交", approve: "通过", reject: "驳回"})[event.action] || event.action}${event.comment ? ` · ${event.comment}` : ""}${(event.brandIssues || []).length ? ` · 品牌词：${event.brandIssues.join("；")}` : ""}`);
                list.append(item);
            }
            summary.textContent = `展开审核历史（${list.children.length} 步）`;
        };
        let reviewToken = null;
        const load = async () => {
            const data = await api(`/api/enterprise/review?packageJobId=${encodeURIComponent(id)}`);
            show(data.review);
            reviewToken = data.reviewToken;
        };
        const failed = error => { trace.textContent = `未能核对审核状态：${error.message}。请刷新后核对。`; };
        box.append(node("strong", "发布包审核"), honesty, who, comment);
        for (const [action, text] of [["submit", "提交审核"], ["approve", "通过"], ["reject", "驳回"]]) {
            const button = node("button", text); button.type = "button"; button.id = `review-${action}`;
            button.addEventListener("click", async () => {
                if (!reviewToken) { trace.textContent = "请先刷新并核对审核状态。"; return; }
                const token = reviewToken; reviewToken = null;
                try {
                    await api("/api/enterprise/review", {packageJobId: id, actor: who.value, action, comment: comment.value, reviewToken: token});
                    await load();
                } catch (error) { failed(error); }
            });
            box.append(button);
        }
        const refresh = node("button", "刷新审核状态"); refresh.type = "button";
        refresh.addEventListener("click", () => { reviewToken = null; load().catch(failed); });
        box.append(refresh, trace, history);
        load().catch(failed);
        return box;
    }

    (function planPanel() {
        const history = $("history"); if (!history) return;
        const panel = node("section", ""); panel.id = "plan-panel";
        const select = document.createElement("select"); select.id = "plan-select";
        const info = node("p", "正在读取套餐…"); info.id = "plan-info"; info.setAttribute("role", "status");
        const label = node("label", "套餐（本地评估，不涉及付费）"); label.append(select);
        panel.append(node("h3", "套餐与用量"), label, info); $("more-tools").append(panel);
        const render = (data) => {
            select.replaceChildren(...Object.entries(data.plans).map(([value, text]) => new Option(text, value))); select.value = data.plan;
            const features = Object.entries(data.features).map(([key, on]) => `${data.featureLabels[key]}${on ? "✓" : "✗"}`).join("、");
            const prepLimit = data.monthlyPreparationMinutes;
            const prepUsed = data.preparationMinutesThisMonth ?? 0;
            const prepText = prepLimit === null || prepLimit === undefined
                ? `准备录像 ${prepUsed} 分钟（不限）`
                : `准备录像 ${prepUsed} / ${prepLimit} 分钟`;
            info.textContent = `本月成片 ${data.rendersThisMonth}${data.monthlyRenders === null ? "（不限）" : ` / ${data.monthlyRenders}`}；${prepText}；功能：${features}${data.watermark ? `；新成片右上角带“${data.watermark}”水印` : ""}。未接入任何支付。`;
        };
        select.addEventListener("change", async () => { try { render(await api("/api/entitlement", {plan: select.value})); } catch (error) { info.textContent = `切换失败：${error.message}`; } });
        api("/api/entitlement").then(render).catch(() => { info.textContent = "套餐信息暂不可用。"; });
    })();
    (function feedbackPanel() {
        const history = $("history"); if (!history) return;
        const panel = node("section", ""); panel.id = "feedback-panel";
        const show = node("button", "查看创作反馈"); show.id = "feedback-show"; show.type = "button";
        const result = node("div", ""); result.id = "feedback-result";
        panel.append(node("h3", "创作反馈（本机统计）"), node("p", "根据本项目已保存的任务统计：推荐方案是否被采用、常见修改、走到成片和发布包的比例。只读本机记录，不上传。"), show, result);
        $("more-tools").append(panel);
        show.addEventListener("click", async () => {
            if (!state.project) { result.textContent = "请先选择项目。"; return; }
            show.disabled = true; result.textContent = "正在统计…";
            try {
                const data = await api(`/api/creation/feedback?projectId=${encodeURIComponent(state.project)}`);
                const f = data.funnel, edits = Object.entries(data.editKinds).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${k} ${n}`).join("、") || "暂无";
                result.replaceChildren(
                    node("p", `生成方案 ${data.plansGenerated} 次；选用方案 ${data.chains} 个，其中提供推荐的 ${data.recommendationOffered} 个里采用推荐 ${data.recommendationAdopted} 个。`),
                    node("p", `平均每个方案保存修改版本 ${data.averageRevisions ?? 0} 次；常见修改：${edits}。`),
                    node("p", `选用 ${f.chosen} → 出成片 ${f.rendered} → 封面文案 ${f.published} → 发布包 ${f.packaged}。`));
                if (data.structureFeedback?.requested) result.append(node("p", `显式结构偏好请求 ${data.structureFeedback.requested} 次，排序生效 ${data.structureFeedback.applied} 次。`));
            } catch (error) { result.textContent = `统计失败：${error.message}`; }
            finally { show.disabled = false; }
        });
    })();
    (function rulesPanel() {
        const form = $("brief"); if (!form) return;
        const panel = node("section", ""); panel.id = "rules-panel";
        panel.append(node("h3", "活动规则（可选）"), node("p", "粘贴活动规则文字，或选择本地 txt/md/html/截图/PDF（≤10MB）。只在本机提取，不联网、不调用模型；每项结果都标出原文行，请核对后再填入需求。"));
        const text = document.createElement("textarea"); text.id = "rules-text"; text.rows = 4; text.maxLength = 200000; text.placeholder = "例如：活动时间：2026年11月1日-11月30日；视频时长不少于30秒；带上话题 #代号Atom新版本#";
        const file = document.createElement("input"); file.id = "rules-file"; file.type = "file"; file.accept = ".txt,.md,.html,.htm,.png,.jpg,.jpeg,.bmp,.pdf";
        const parse = node("button", "解析规则"), apply = node("button", "填入需求"), status = node("p", ""), result = node("div", "");
        parse.id = "rules-parse"; parse.type = "button"; apply.id = "rules-apply"; apply.type = "button"; apply.hidden = true; status.id = "rules-status"; status.setAttribute("role", "status"); result.id = "rules-result";
        const label = node("label", "规则文字"); label.append(text); const fileLabel = node("label", "或选择文件"); fileLabel.append(file);
        panel.append(label, fileLabel, parse, status, result, apply); $("rules-details").append(panel);
        let parsed = null;
        const names = {name: "活动名称", period: "活动时间（无则用投稿时间）", platforms: "平台", minDurationSeconds: "最短时长", maxDurationSeconds: "最长时长", orientation: "画面方向", requiredTopics: "必带话题", forbidden: "禁止事项"};
        const show = (field, value) => field === "period" ? `${value.start} 至 ${value.end}` : field === "orientation" ? (value === "vertical" ? "竖屏" : "横屏") : /Seconds$/.test(field) ? `${value} 秒` : String(value);
        parse.addEventListener("click", async () => {
            parse.disabled = true; status.textContent = "正在本机提取…"; result.replaceChildren(); apply.hidden = true; parsed = null;
            try {
                let body;
                if (file.files?.length) {
                    const chosen = file.files[0]; if (chosen.size > 10 * 1024 * 1024) throw new Error("文件超过10MB。");
                    const bytes = new Uint8Array(await chosen.arrayBuffer()); let binary = ""; for (let i = 0; i < bytes.length; i += 32768) binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
                    body = {fileName: chosen.name, dataBase64: btoa(binary)};
                } else if (text.value.trim()) body = {text: text.value};
                else throw new Error("请粘贴规则文字或选择文件。");
                parsed = await api("/api/creation/activity-rules", body);
                status.textContent = `识别到 ${parsed.knownFields}/${parsed.totalFields} 项（来源：${{pasted: "粘贴文字", text: "文本文件", html: "网页文件", image: "截图OCR", pdf: "PDF逐页OCR"}[parsed.source.sourceKind] || parsed.source.sourceKind}${parsed.source.pagesRead ? `，读取 ${parsed.source.pagesRead}/${parsed.source.pages} 页` : ""}）。未识别的项保持空白；行号指提取出的文字（截图/PDF为识别结果），请对照原件核对。`;
                for (const [field, label] of Object.entries(names)) {
                    const value = parsed.fields[field], row = node("div", ""); row.className = "rules-field";
                    if (value === null) { row.append(node("strong", `${label}：`), node("span", "未识别")); result.append(row); continue; }
                    const items = Array.isArray(value) ? value : [value];
                    row.append(node("strong", `${label}：`));
                    const list = node("ul", ""); for (const item of items) list.append(node("li", `${show(field, item.value)}　〔第${item.line}行：${item.text}〕`)); row.append(list); result.append(row);
                }
                apply.hidden = false;
            } catch (error) { status.textContent = `未能解析：${error.message}`; }
            finally { parse.disabled = false; }
        });
        apply.addEventListener("click", () => {
            if (!parsed) return; const f = parsed.fields, changes = [];
            form.elements.contentType.value = "campaign"; changes.push("内容类型=活动投稿");
            const platform = f.platforms?.map((p) => p.value).find((v) => [...form.elements.platforms.options].some((o) => o.value === v));
            if (platform) { form.elements.platforms.value = platform; changes.push(`平台=${form.elements.platforms.selectedOptions[0].textContent}`); }
            const duration = form.elements.targetDuration; let seconds = Number(duration.value) || 30;
            if (f.minDurationSeconds) seconds = Math.max(seconds, Math.ceil(f.minDurationSeconds.value));
            if (f.maxDurationSeconds) seconds = Math.min(seconds, Math.floor(f.maxDurationSeconds.value));
            if (f.minDurationSeconds || f.maxDurationSeconds) { duration.value = String(seconds); changes.push(`目标秒数=${seconds}`); }
            if (f.requiredTopics) { const topics = form.elements.mandatoryTopics, current = topics.value.split(/[,，\n]/).map((s) => s.trim()).filter(Boolean); topics.value = [...new Set([...current, ...f.requiredTopics.map((t) => t.value)])].join("\n"); changes.push(`必须主题+${f.requiredTopics.length}`); }
            if (f.name && !form.elements.objective.value.trim()) { form.elements.objective.value = `${f.name.value} 活动投稿`; changes.push("创作目标"); }
            status.textContent = `已填入：${changes.join("、")}。禁止事项与画面方向请人工对照（竖屏可在成片尺寸选择）。`;
        });
    })();
    $("brief").addEventListener("submit", (event) => {
        event.preventDefault(); const brief = Object.fromEntries(new FormData(event.target));
        for (const key of ["platforms", "mandatoryTopics", "exclude"]) brief[key] = [...new Set(brief[key].split(/[,，\n]/).map((s) => s.trim()).filter(Boolean))];
        brief.targetDuration = Number(brief.targetDuration);
        void submit("plan", {projectId: state.project, runIds: Array.from($("runs").querySelectorAll("input:checked"), (c) => c.value), brief, fps: Number($("fps").value)});
    });
    $("render-form").addEventListener("submit", (event) => { event.preventDefault(); if (!state.selected || state.dirty || transitionError(state.editor)) return; const [width, height] = $("size").value.split(",").map(Number); void submit("render", {...state.selected, width, height, subtitleMode: $("subtitles").value}); });
    $("save-revision").addEventListener("click", () => {
        if (!state.editor || state.editing || transitionError(state.editor)) return;
        const editor = state.editor;
        if (Array.from([...($("audio-controls")?.querySelectorAll("input") || []), ...(editor.narrationChanged && editor.narration ? $("narration-controls")?.querySelectorAll("input") || [] : [])]).some((input) => !input.reportValidity())) return;
        const replacementFields = editor.candidateManifestSha256 ? {candidateManifestSha256: editor.candidateManifestSha256, replacements: editor.replacements.filter((r) => editor.clips.some((c) => c.clipId === r.targetClipId))} : {};
        void submit("revision", {...replacementFields, parentJobId: editor.parentJobId, planId: editor.planId, expectedParentReceiptSha256: editor.expectedParentReceiptSha256, clips: editor.clips.map(({clipId, startUs, endUs, speed, transitionIn}) => ({clipId, startUs, endUs, speed, transitionIn})), audioMix: editor.audioMix, ...(editor.narrationChanged ? {narration: editor.narration ?? null} : {}), subtitleOverrides: editor.subtitleOverrides.filter((item) => editor.clips.some((clip) => clip.clipId === item.clipId))});
    });
    $("project").addEventListener("change", () => { void projectChanged(); }); $("refresh").addEventListener("click", () => { void history(); if (state.job) void openJob(state.job); });
    $("history-kind").addEventListener("change", () => { void history(); });
    // Drafts: what was typed survives a refresh, a crash or a shutdown until "清空草稿".
    const DRAFT = "creation-draft-v1";
    const draftFields = () => [...$("brief").elements].filter((el) => el.name || el.id === "fps");
    function readDraft() { try { return JSON.parse(localStorage.getItem(DRAFT) || "null"); } catch { return null; } }
    function saveDraft() {
        const fields = {}; for (const el of draftFields()) fields[el.name || el.id] = el.value;
        const draft = {project: state.project, runs: Array.from($("runs").querySelectorAll("input:checked"), (c) => c.value), fields, size: $("size").value, subtitles: $("subtitles").value};
        try { localStorage.setItem(DRAFT, JSON.stringify(draft)); $("draft-status").textContent = "草稿已自动保存"; } catch { $("draft-status").textContent = "浏览器不允许保存草稿，刷新会丢失"; }
    }
    function restoreFields(draft) {
        if (!draft) return;
        for (const el of draftFields()) { const value = draft.fields?.[el.name || el.id]; if (typeof value === "string") el.value = value; }
        for (const [id, value] of [["size", draft.size], ["subtitles", draft.subtitles]]) if (typeof value === "string" && [...$(id).options].some((o) => o.value === value)) $(id).value = value;
        $("draft-status").textContent = "已恢复上次的草稿";
    }
    function restoreRuns() {
        const draft = readDraft(); if (!draft || draft.project !== state.project) return;
        for (const check of $("runs").querySelectorAll("input")) if (draft.runs?.includes(check.value)) check.checked = true;
    }
    for (const id of ["brief", "runs"]) { $(id).addEventListener("input", saveDraft); $(id).addEventListener("change", saveDraft); }
    for (const id of ["size", "subtitles"]) $(id).addEventListener("change", saveDraft);
    $("clear-draft").addEventListener("click", () => {
        try { localStorage.removeItem(DRAFT); } catch { /* Storage may be disabled. */ }
        $("brief").reset(); for (const check of $("runs").querySelectorAll("input:checked")) check.checked = false;
        $("draft-status").textContent = "草稿已清空"; controls();
    });
    restoreFields(readDraft());
    void (async () => {
        try {
            let saved = {}; try { saved = JSON.parse(localStorage.getItem("creation-workspace-v1") || "{}"); } catch { /* Ignore an invalid saved selection. */ }
            void loadMusic(); void loadVoices(); void loadProfiles();
            const data = await api("/api/projects");
            for (const project of data.projects) { const option = node("option", project.name || project.path); option.value = project.path; $("project").append(option); }
            $("project").value = data.projects.some((p) => p.path === saved.project) ? saved.project : (data.projects[0]?.path || "");
            await projectChanged($("project").value === saved.project ? saved.job : "");
            if (!data.projects.length) notice("尚未发现已有项目，请先在素材工作台准备素材。");
        } catch (error) { notice(`无法读取项目：${error.message}`); }
    })();
})();
