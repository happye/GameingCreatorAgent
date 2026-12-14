"use strict";

(() => {
    const context = source.context;
    let record = structuredClone(source.template);
    let queryIndex = 0;
    let revision = 0;
    let loadGeneration = 0;
    let validationToken = 0;
    let activeGeneration = -1;
    // Bounded re-validation of the visible axis after the player was busy or moved during a
    // probe. Interaction or the probe target itself is never treated as axis evidence.
    const AXIS_RETRY_DELAYS_MS = [1500, 2500];
    const byId = (id) => document.getElementById(id);
    const video = byId("source-video");
    const REASONS = {
        seek_unavailable: "浏览器没有给出可定位的原片时间范围",
        seek_incomplete: "浏览器的原片定位没有完成",
        duration_unavailable: "浏览器没有读到可用的原片时长",
        duration_mismatch: "浏览器读到的原片时长与保存的原片时长不一致",
        duration_changed: "浏览器读到的原片时长发生了意外变化",
        axis_unavailable: "浏览器没有返回可核对的播放位置",
        axis_unstable: "浏览器播放位置在核对过程中发生了变化",
        axis_mismatch: "浏览器播放起点与保存的原片起点不一致",
        media_unavailable: "浏览器不能读取这段原片",
        source_mismatch: "浏览器实际载入的原片与当前查询的原片不同",
        observation_invalid: "浏览器返回的原片时间信息不完整",
        clock_unavailable: "这段原片没有可核对的浏览器时钟",
    };
    const EMPTY_SESSION = () => ({ generation: loadGeneration, url: null, headerDuration: null, status: "pending", clock: null, reason: null, axisAttempts: 0, axisReason: null, seeked: false });
    let session = EMPTY_SESSION();
    // A main query needs at least this many independent usable references (freeze rule).
    const MAIN_MINIMUM = 10;
    // Keyboard frame step: the context does not carry a frame rate, so one 30 fps frame.
    const FRAME_STEP_SECONDS = 1 / 30;
    const PLAYBACK_RATES = [0.25, 0.5, 1, 1.5, 2];
    // The interval the reviewer was warned about; adding it again confirms the overlap.
    let acknowledgedOverlap = null;
    const canonical = (value) => {
        if (Array.isArray(value)) return value.map(canonical);
        if (value && typeof value === "object") return Object.fromEntries(Object.keys(value).sort().map((key) => [key, canonical(value[key])]));
        return value;
    };
    const equal = (left, right) => JSON.stringify(canonical(left)) === JSON.stringify(canonical(right));
    function fixed(plan) {
        const result = structuredClone(plan);
        delete result.labelVersion; delete result.humanReferences;
        result.queries.forEach((query) => { delete query.referenceEvents; });
        return result;
    }
    function notify(message) { byId("status").textContent = message; }
    function edited(materialChange = false) {
        const human = record.plan.humanReferences;
        const revoked = materialChange && (human.confirmed || human.reviewed);
        if (revoked) {
            human.confirmed = human.reviewed = false;
            byId("confirmed").checked = byId("reviewed").checked = false;
        }
        revision += 1;
        showPending();
        drafts.save();
        notify(revoked ? "标注内容已改变，原确认和复核已撤销，请重新核对后再勾选。" : "标注已修改，请下载保存。");
    }
    function text(value) { return typeof value === "string" && value.trim() && value.length <= 16384; }
    function selectedMedia(index = queryIndex) { return context.media.find((row) => row.id === record.plan.queries[index].sourceId); }
    function seconds(microseconds) { return (microseconds / 1000000).toFixed(6); }
    function timeInput(value) {
        const parts = /^(\d+)(?:\.(\d{1,6}))?$/.exec(value.trim());
        if (!parts) throw new Error("源时间请填写非负秒数，最多六位小数。");
        const valueUs = Number(parts[1]) * 1000000 + Number((parts[2] || "").padEnd(6, "0"));
        if (!Number.isSafeInteger(valueUs)) throw new Error("源时间超出允许范围。");
        return valueUs;
    }
    function planBytes(plan) {
        // Python canonical_json adds a space for each colon and comma, then one LF.
        // Count separators structurally, never inside the reviewer's free text.
        let extra = 1;
        const compact = JSON.stringify(plan, (_, value) => {
            if (value && typeof value === "object") {
                const n = Object.keys(value).length;
                extra += Math.max(0, n - 1) + (Array.isArray(value) ? 0 : n);
            }
            return value;
        });
        return new TextEncoder().encode(compact).length + extra;
    }
    function validate(value) {
        if (!value || typeof value !== "object" || Array.isArray(value)
            || !equal(Object.keys(value).sort(), ["contextSha256", "plan", "schemaVersion"])
            || value.schemaVersion !== source.template.schemaVersion || value.contextSha256 !== source.template.contextSha256
            || !equal(fixed(value.plan), fixed(context.plan))) throw new Error("记录不属于这份原片、事前查询和来源声明。");
        if (value.plan.labelVersion !== null && !text(value.plan.labelVersion)) throw new Error("人工参考版本无效。");
        const human = value.plan.humanReferences;
        if (!human || !equal(Object.keys(human).sort(), ["annotators", "confirmed", "reviewed"])
            || typeof human.confirmed !== "boolean" || typeof human.reviewed !== "boolean"
            || !Array.isArray(human.annotators) || human.annotators.some((name) => !text(name))
            || (human.confirmed && (!human.annotators.length || value.plan.labelVersion === null))) throw new Error("确认人工参考前请填写人和参考版本。");
        const names = human.annotators.map(name => name.trim());
        if (new Set(names).size !== names.length || names.some(name => /[\r\n]/.test(name)))
            throw new Error("填写人不能重复，且每行只填一人。");
        for (const query of value.plan.queries) {
            if (!Array.isArray(query.referenceEvents) || query.referenceEvents.length > 10000
                || (query.kind === "negative" && query.referenceEvents.length)) throw new Error("查询参考事件无效。");
            const media = context.media.find((row) => row.id === query.sourceId);
            const identifiers = new Set(); const groups = new Set();
            for (const event of query.referenceEvents) {
                // One action is one reference event: freezing rejects a group shared by two names.
                if (event && groups.has(event.independenceGroup)) throw new Error(`动作归组“${event.independenceGroup}”已由另一个事件名称使用：同一个动作请用同一个事件名称登记，不同动作请换一个归组。`);
                if (event) groups.add(event.independenceGroup);
                if (!event || !equal(Object.keys(event).sort(), ["humanEventId", "independenceGroup", "reason", "usableRanges"])
                    || !text(event.humanEventId) || !text(event.independenceGroup) || !text(event.reason)
                    || identifiers.has(event.humanEventId) || !Array.isArray(event.usableRanges) || !event.usableRanges.length) throw new Error("请填写不同的真实事件名称、动作归组、可用区间和理由。");
                identifiers.add(event.humanEventId);
                const intervals = new Set();
                for (const interval of event.usableRanges) {
                    const key = `${interval.startUs}:${interval.endUs}`;
                    if (!equal(Object.keys(interval).sort(), ["endUs", "startUs"])
                        || !Number.isSafeInteger(interval.startUs) || !Number.isSafeInteger(interval.endUs)
                        || interval.startUs < 0 || interval.startUs >= interval.endUs || interval.endUs > media.durationUs
                        || intervals.has(key)) throw new Error("可用区间须位于原录像内，不能重复或倒置。");
                    intervals.add(key);
                }
            }
        }
        if (planBytes(value.plan) > 1048576) throw new Error("参考计划超过1MiB。");
        return value;
    }
    function readMetadata() {
        record.plan.labelVersion = byId("label-version").value.trim() || null;
        record.plan.humanReferences = { confirmed: byId("confirmed").checked, reviewed: byId("reviewed").checked,
            annotators: byId("annotators").value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean) };
    }
    function fillMetadata() {
        byId("label-version").value = record.plan.labelVersion || "";
        byId("annotators").value = record.plan.humanReferences.annotators.join("\n");
        byId("confirmed").checked = record.plan.humanReferences.confirmed;
        byId("reviewed").checked = record.plan.humanReferences.reviewed;
    }
    function unavailableText(state) {
        const reason = state.status === "pending"
            ? (state.reason === "axis_unconfirmed"
                ? "原片播放起点尚未确认，正在等待播放器空闲后重新核对"
                : "正在核对原片浏览器时钟")
            : REASONS[state.reason] || "浏览器时间无法核对为规范源时间";
        return `${reason}；请手填规范源时间并打开本机原片核对。`;
    }
    function resetSession() {
        loadGeneration += 1;
        session = EMPTY_SESSION();
    }
    function markUnavailable(reason) {
        session = { ...session, status: "unavailable", clock: null, reason };
        renderClockState();
    }
    function deferAxis(generation, token, axisReason) {
        // No acceptable axis evidence yet: keep the page pending/manual and retry a bounded
        // number of times only while the player is idle. Interaction is never proof.
        const attempts = (session.axisAttempts || 0) + 1;
        session = { ...session, status: "pending", clock: null, reason: "axis_unconfirmed", axisAttempts: attempts, axisReason };
        renderClockState();
        if (attempts > AXIS_RETRY_DELAYS_MS.length) { markUnavailable(axisReason); return; }
        const delay = AXIS_RETRY_DELAYS_MS[attempts - 1];
        setTimeout(() => {
            if (generation !== loadGeneration || token !== validationToken) return;
            if (session.status !== "pending" || session.reason !== "axis_unconfirmed") return;
            if (video.seeking) { deferAxis(generation, token, axisReason); return; }
            void validateVisibleClock(generation);
        }, delay);
    }
    function renderClockState() {
        const media = selectedMedia();
        const link = byId("open-source");
        link.href = media.videoUrl;
        const ready = session.status === "ready" && session.clock && session.generation === loadGeneration && session.url === media.videoUrl;
        if (ready) {
            const clock = session.clock;
            link.hidden = true;
            byId("capture-start").disabled = byId("capture-end").disabled = false;
            renderCoverage();
            byId("clock-state").textContent = clock.videoStartUs > 0
                ? `已把浏览器播放位置换算为规范源时间；原片开头 ${(clock.videoStartUs / 1000000).toFixed(3)} 秒没有画面，该段不能标记。`
                : "已把浏览器播放位置换算为规范源时间；可用“用当前位置标记”，保存前请核对完整动作与区间。";
        } else {
            link.hidden = false;
            byId("capture-start").disabled = byId("capture-end").disabled = true;
            byId("clock-state").textContent = unavailableText(session);
            renderCoverage();
        }
    }
    async function validateVisibleClock(generation) {
        if (generation !== loadGeneration || activeGeneration === generation) return;
        const token = ++validationToken;
        const media = selectedMedia();
        const url = video.currentSrc;
        if (!url || url !== media.videoUrl) {
            // The element has not selected the query's media yet, or it selected another file.
            if (url && url !== media.videoUrl) markUnavailable("source_mismatch");
            return;
        }
        if (session.status === "ready" && session.generation === generation && session.url === url) return;
        if (session.headerDuration === null) return; // Wait for the current load's metadata.
        const candidates = SourceClock.clockCandidates(media);
        if (!candidates.length) { markUnavailable("clock_unavailable"); return; }
        activeGeneration = generation;
        try {
            // The mapping is re-established for every visible load generation, never cached
            // by URL: the probe element is created fresh from the current `currentSrc`.
            const verdict = await SourceClock.establish(candidates, url);
            if (token !== validationToken || generation !== loadGeneration) return;
            if (!verdict.established) { markUnavailable(verdict.reason); return; }
            const clock = verdict.clock;
            if (Math.abs(session.headerDuration * 1000000 - clock.durationUs) > clock.durationToleranceUs) {
                markUnavailable("duration_mismatch");
                return;
            }
            if (video.readyState < 1 || !(video.videoWidth > 0)) { markUnavailable("duration_unavailable"); return; }
            // Confirm the axis on the element the reviewer is actually using. Only the probed
            // origin is evidence; the probe target and any user interaction are not. The first
            // attempt runs only while the player is still untouched at its initial position; a
            // bounded retry may probe an idle player and restores its position afterwards.
            const retrying = (session.axisAttempts || 0) > 0;
            const idle = !video.seeking;
            // A nonzero-PTS MP4 can initially report its old header duration as
            // currentTime, below the measured origin. That has no canonical position
            // to restore; valid user positions still take the strict restore path.
            const beforeOrigin = video.currentTime >= 0
                && video.currentTime * 1000000 < clock.originUs - clock.axisToleranceUs;
            const atStart = idle && (Math.abs(video.currentTime) <= 0.000001 || beforeOrigin);
            if (!atStart && !(retrying && idle && Number.isFinite(video.currentTime))) {
                deferAxis(generation, token, "axis_mismatch");
                return;
            }
            const restoreTo = atStart ? null : video.currentTime;
            // The axis probe may be woken by a late event from a media that has already been
            // switched or reloaded. Every await below must still belong to the same validation
            // before anything (especially the restore write) is applied to the visible player.
            const sameVisibleMedia = () => token === validationToken
                && generation === loadGeneration
                && video.currentSrc === url;
            const axis = await SourceClock.settle(video, 0.000001);
            if (!sameVisibleMedia()) return;
            if (restoreTo !== null) {
                const restored = await SourceClock.settleExact(video, restoreTo, {toleranceSeconds: clock.axisToleranceUs / 1000000, isCurrent: sameVisibleMedia});
                if (!sameVisibleMedia()) return;
                if (restored === null) { markUnavailable("seek_incomplete"); return; }
            }
            if (axis === null) { deferAxis(generation, token, "seek_incomplete"); return; }
            if (Math.abs(axis * 1000000 - clock.originUs) > clock.axisToleranceUs) {
                deferAxis(generation, token, "axis_mismatch");
                return;
            }
            session = { ...session, generation, url, status: "ready", clock, reason: null, axisAttempts: 0, axisReason: null };
            renderClockState();
        } finally {
            if (activeGeneration === generation) activeGeneration = -1;
        }
    }
    function referenceProgress(query) {
        const count = query.referenceEvents.length;
        if (query.kind === "main") {
            const missing = Math.max(0, MAIN_MINIMUM - count);
            return `主查询：已登记 ${count}/${MAIN_MINIMUM} 个真实事件${missing ? `，还差 ${missing} 个` : "，已达到数量下限"}（只计数；是否独立可用仍由你判断，冻结时再核对）`;
        }
        if (query.kind === "negative") return "负例：不登记可用事件";
        const sparseHint = count > 9 ? "，超过9个，冻结时会被拒绝" : count ? "" : "，冻结时至少需要1个";
        return `少例：已登记 ${count} 个真实事件（少例须1–9个${sparseHint}），单独评估`;
    }
    function playerReady(media) {
        return session.status === "ready" && session.clock && session.generation === loadGeneration && session.url === media.videoUrl;
    }
    function renderCoverage() {
        // Every interval already registered on this recording, across all queries: this
        // query's in colour, other queries' in grey. Display only; the record is unchanged.
        const strip = byId("coverage"); strip.replaceChildren();
        const media = selectedMedia(); const current = record.plan.queries[queryIndex];
        const ready = playerReady(media);
        let total = 0;
        for (const query of record.plan.queries) {
            if (query.sourceId !== current.sourceId) continue;
            for (const event of query.referenceEvents) {
                for (const interval of event.usableRanges) {
                    const block = document.createElement("button"); block.type = "button";
                    block.className = query === current ? "coverage-block current" : "coverage-block";
                    block.tabIndex = -1; // a mouse aid; keyboard users keep one path to the fields
                    block.style.left = `${(100 * interval.startUs / media.durationUs).toFixed(4)}%`;
                    block.style.width = `max(3px, ${(100 * (interval.endUs - interval.startUs) / media.durationUs).toFixed(4)}%)`;
                    const label = `${query === current ? "" : `其他查询“${query.text}” · `}${event.humanEventId}：${seconds(interval.startUs)}–${seconds(interval.endUs)} 秒`;
                    block.title = ready ? `${label}（点击跳到起点）` : `${label}（原片时钟核对后可点击跳转）`;
                    block.setAttribute("aria-label", block.title);
                    block.disabled = !ready;
                    block.addEventListener("click", () => {
                        if (!playerReady(selectedMedia())) return notify(unavailableText(session));
                        const position = SourceClock.sourceUsToPlayerSeconds(session.clock, interval.startUs);
                        if (position !== null) video.currentTime = position;
                    });
                    strip.append(block); total += 1;
                }
            }
        }
        byId("coverage-note").textContent = total
            ? `这段原片上已登记 ${total} 个区间（彩色＝当前查询，灰色＝同一原片的其他查询）。`
            : "这段原片上还没有登记区间。";
    }
    function overlappingReference(query, eventId, interval) {
        for (const event of query.referenceEvents) {
            if (event.humanEventId === eventId) continue;
            const hit = event.usableRanges.find((row) => interval.startUs < row.endUs && row.startUs < interval.endUs);
            if (hit) return { event, hit };
        }
        return null;
    }
    function editRange(eventIndex, rangeIndex) {
        const query = record.plan.queries[queryIndex];
        const item = query.referenceEvents[eventIndex], original = item.usableRanges[rangeIndex];
        const dialog = byId("range-editor");
        const start = byId("range-start"), end = byId("range-end"), note = byId("range-note");
        byId("range-name").textContent = `${query.text} · ${item.humanEventId} · 第 ${rangeIndex + 1} 段`;
        start.value = seconds(original.startUs);
        end.value = seconds(original.endUs);
        note.textContent = "只更正这一段的起止时间。保存更改后，请重新确认和复核。";
        byId("range-save").onclick = () => {
            try {
                if (record.plan.queries[queryIndex] !== query || item.usableRanges[rangeIndex] !== original)
                    throw new Error("标注已变化。请取消并重新选择区间。");
                const interval = {startUs: timeInput(start.value), endUs: timeInput(end.value)};
                if (equal(interval, original)) { dialog.close(); return; }
                const proposed = structuredClone(record);
                proposed.plan.queries[queryIndex].referenceEvents[eventIndex].usableRanges[rangeIndex] = interval;
                validate(proposed);
                const overlap = overlappingReference(query, item.humanEventId, interval);
                if (overlap && !confirm(`更正后与“${overlap.event.humanEventId}”的 ${seconds(overlap.hit.startUs)}–${seconds(overlap.hit.endUs)} 秒重叠。确认是不同动作并保存？`)) return;
                // Keep an unregistered input intact; only follow the exact old interval.
                const [a, b, name, group, reason] = fields[queryIndex].map(value => value.trim());
                if (name === item.humanEventId && group === item.independenceGroup && reason === item.reason
                    && !pending(queryIndex) && timeInput(a) === original.startUs && timeInput(b) === original.endUs) {
                    fields[queryIndex][0] = seconds(interval.startUs);
                    fields[queryIndex][1] = seconds(interval.endUs);
                    fillFields();
                }
                record = proposed;
                acknowledgedOverlap = null;
                edited(true);
                renderReferences();
                dialog.close();
            } catch (error) { note.textContent = error.message; }
        };
        dialog.showModal();
    }
    function renderReferences() {
        const query = record.plan.queries[queryIndex];
        byId("reference-summary").textContent = referenceProgress(query);
        renderCoverage();
        const list = byId("reference-list"); list.replaceChildren();
        for (const [eventIndex, event] of query.referenceEvents.entries()) {
            const card = document.createElement("article"); card.className = "slot";
            const title = document.createElement("h3"); title.textContent = event.humanEventId;
            const ranges = document.createElement("p"); ranges.textContent = `${event.usableRanges.map((row) => `${seconds(row.startUs)}–${seconds(row.endUs)} 秒`).join("；")} · 动作归组：${event.independenceGroup}`;
            const reason = document.createElement("p"); reason.textContent = event.reason;
            const remove = document.createElement("button"); remove.type = "button"; remove.textContent = "删除这个参考";
            remove.addEventListener("click", () => { query.referenceEvents = query.referenceEvents.filter((row) => row !== event); acknowledgedOverlap = null; edited(true); renderReferences(); });
            card.append(title, ranges, reason);
            event.usableRanges.forEach((_, index) => {
                const edit = document.createElement("button");
                edit.type = "button"; edit.textContent = `更正第 ${index + 1} 段`;
                edit.addEventListener("click", () => editRange(eventIndex, index));
                card.append(edit);
            });
            card.append(remove); list.append(card);
        }
    }
    const fieldIds = ["start-seconds", "end-seconds", "event-id", "event-group", "reason"];
    const emptyFields = () => record.plan.queries.map(() => fieldIds.map(() => ""));
    let fields = emptyFields();
    function pending(index) {
        const [start, end, name, group, reason] = fields[index].map(value => value.trim());
        if (!start && !end && !name && !group && !reason) return false;
        try {
            const a = timeInput(start), b = timeInput(end);
            return !record.plan.queries[index].referenceEvents.some(event =>
                event.humanEventId === name && event.independenceGroup === group && event.reason === reason
                && event.usableRanges.some(range => range.startUs === a && range.endUs === b));
        } catch { return true; }
    }
    function showPending() {
        const indices = [];
        for (let i = 0; i < fields.length; i++) {
            const option = byId("query-select").options[i];
            if (!option) continue;
            const incomplete = pending(i);
            if (incomplete) indices.push(i + 1);
            const label = (incomplete ? "待登记 · " : "") + option.dataset.label;
            if (option.textContent !== label) option.textContent = label;
        }
        const note = indices.length ? `第 ${indices.join("、")} 题有未登记的输入，下载只包含已登记区间。` : "";
        byId("pending-reference").textContent = note;
        return note;
    }
    function fillFields() {
        fieldIds.forEach((id, i) => { byId(id).value = fields[queryIndex][i]; });
        acknowledgedOverlap = null;
        showPending();
    }
    function fieldEdited() {
        fields[queryIndex] = fieldIds.map(id => byId(id).value);
        acknowledgedOverlap = null;
        revision++;
        showPending();
        drafts.save();
    }
    function restoreReferenceDraft(draft) {
        const proposed = structuredClone(source.template);
        if (!Number.isInteger(draft.index) || !proposed.plan.queries[draft.index]
            || typeof draft.label !== "string" || typeof draft.names !== "string"
            || !Array.isArray(draft.events) || draft.events.length !== proposed.plan.queries.length
            || !Array.isArray(draft.fields) || draft.fields.length !== proposed.plan.queries.length
            || !draft.fields.every(row => Array.isArray(row) && row.length === fieldIds.length
                && row.every(value => typeof value === "string"))) throw new Error("草稿中的查询或输入不完整。");
        proposed.plan.queries.forEach((query, i) => { query.referenceEvents = draft.events[i]; });
        proposed.plan.humanReferences = {confirmed: false, reviewed: false, annotators: []};
        proposed.plan.labelVersion = null;
        record = validate(proposed);
        fields = draft.fields;
        fillMetadata();
        byId("label-version").value = draft.label;
        byId("annotators").value = draft.names;
        readMetadata();
        byId("query-select").value = String(draft.index);
        switchQuery();
        notify("本机草稿已恢复。请核对待登记区间和原片时间，再确认、复核和下载。");
    }
    const drafts = attachLocalDraft({
        draftKey: "gc-references-v1:" + source.draftId, id: source.draftId,
        dirty: () => revision > 1,
        snapshot: () => ({
            index: queryIndex, fields, label: byId("label-version").value, names: byId("annotators").value,
            events: record.plan.queries.map(query => query.referenceEvents)
        }),
        restore: restoreReferenceDraft
    });
    function switchQuery() {
        queryIndex = Number(byId("query-select").value); revision += 1;
        video.pause();
        resetSession();
        const query = record.plan.queries[queryIndex]; const media = selectedMedia();
        video.src = media.videoUrl;
        byId("query-info").textContent = `${query.text} · ${media.path.split(/[\\/]/).pop()} · ${seconds(media.durationUs)} 秒`;
        byId("add-reference").disabled = query.kind === "negative";
        fillFields();
        acknowledgedOverlap = null;
        renderClockState();
        renderReferences();
        void validateVisibleClock(loadGeneration);
    }
    video.addEventListener("loadstart", () => {
        resetSession();
        renderClockState();
        void validateVisibleClock(loadGeneration);
    });
    video.addEventListener("loadedmetadata", () => {
        if (!Number.isFinite(video.duration) || video.duration <= 0) { markUnavailable("duration_unavailable"); return; }
        if (session.headerDuration === null) session.headerDuration = video.duration;
        if (video.currentSrc) session.url = video.currentSrc;
        renderClockState();
        void validateVisibleClock(loadGeneration);
    });
    video.addEventListener("seeked", () => {
        if (session.generation === loadGeneration) session.seeked = true;
    });
    video.addEventListener("emptied", () => {
        resetSession();
        renderClockState();
    });
    video.addEventListener("durationchange", () => {
        if (session.status !== "ready" || !session.clock) return;
        // Only the measured bounded non-zero-PTS growth after a seek may stay ready; any
        // shrink, non-finite value or unexpected growth revokes the capability.
        const verdict = SourceClock.durationChangeVerdict(session.clock, video.duration, session.seeked);
        if (verdict !== null) markUnavailable(verdict);
    });
    video.addEventListener("ratechange", () => { byId("playback-rate").textContent = String(video.playbackRate); });
    video.addEventListener("error", () => {
        markUnavailable("media_unavailable");
        notify("原片无法播放；请检查原文件和浏览器编码支持，已填标注保留。");
    });
    for (const [index, query] of record.plan.queries.entries()) {
        const option = document.createElement("option"); option.value = String(index); option.textContent = `${query.text} · ${selectedMedia(index).path.split(/[\\/]/).pop()}`; option.dataset.label = option.textContent; byId("query-select").append(option);
    }
    byId("query-select").addEventListener("change", () => { switchQuery(); drafts.save(); });
    for (const id of ["label-version", "annotators", "confirmed", "reviewed"]) byId(id).addEventListener("input", () => {
        const {labelVersion, humanReferences} = record.plan;
        readMetadata();
        edited(labelVersion !== record.plan.labelVersion
            || !equal(humanReferences.annotators, record.plan.humanReferences.annotators));
    });
    for (const id of fieldIds) byId(id).addEventListener("input", fieldEdited);
    byId("clear-fields").onclick = () => {
        fields[queryIndex] = fieldIds.map(() => "");
        fillFields(); fieldEdited();
        notify("已清空当前输入，已登记的区间仍保留。");
    };
    for (const [button, field] of [["capture-start", "start-seconds"], ["capture-end", "end-seconds"]]) byId(button).addEventListener("click", () => {
        const media = selectedMedia();
        if (session.status !== "ready" || !session.clock || session.generation !== loadGeneration || session.url !== media.videoUrl) return notify(unavailableText(session));
        if (video.seeking || video.readyState < 2 || video.currentSrc !== media.videoUrl || !Number.isFinite(video.currentTime)) return notify("浏览器仍在定位原片，请等定位完成后再标记，或手填规范源时间。");
        // The duration is rechecked at capture time as well, so a change that arrived without a
        // usable event can never be turned into a canonical source value.
        const verdict = SourceClock.durationChangeVerdict(session.clock, video.duration, session.seeked);
        if (verdict !== null) { markUnavailable(verdict); return notify(unavailableText(session)); }
        const sourcePosition = SourceClock.captureSourceUs(session.clock, video.currentTime);
        if (sourcePosition === null) return notify("当前位置没有可核对的原片画面，请移到有画面的位置，或手填规范源时间。");
        byId(field).value = seconds(sourcePosition); fieldEdited(); notify("已把当前位置换算为规范源时间；保存前请核对完整动作与区间。");
    });
    byId("add-reference").addEventListener("click", () => {
        try {
            readMetadata();
            const proposed = structuredClone(record); const query = proposed.plan.queries[queryIndex];
            const eventId = byId("event-id").value.trim(); const group = byId("event-group").value.trim(); const reason = byId("reason").value.trim();
            const interval = { startUs: timeInput(byId("start-seconds").value), endUs: timeInput(byId("end-seconds").value) };
            // Overlap with another event's range is often the same action named twice: warn
            // once, and register only when the same interval is added again.
            const overlap = overlappingReference(query, eventId, interval);
            const overlapKey = overlap && JSON.stringify([queryIndex, eventId, interval.startUs, interval.endUs, overlap.event.humanEventId, overlap.hit.startUs, overlap.hit.endUs]);
            if (overlap && acknowledgedOverlap !== overlapKey) {
                acknowledgedOverlap = overlapKey;
                return notify(`这个区间与“${overlap.event.humanEventId}”的 ${seconds(overlap.hit.startUs)}–${seconds(overlap.hit.endUs)} 秒重叠。同一个动作请用同一个事件名称；如果确认是不同动作，再点一次“登记这个可用区间”。`);
            }
            acknowledgedOverlap = null;
            const existing = query.referenceEvents.find((row) => row.humanEventId === eventId);
            if (existing) {
                if (existing.independenceGroup !== group) throw new Error("同一真实事件请保持原动作归组。");
                existing.usableRanges.push(interval); existing.reason = reason;
            } else query.referenceEvents.push({ humanEventId: eventId, independenceGroup: group, usableRanges: [interval], reason });
            record = validate(proposed); edited(true); renderReferences();
        } catch (error) { notify(error.message); }
    });
    const NON_TEXT_INPUTS = new Set(["checkbox", "radio", "file", "button", "submit", "reset", "range", "color"]);
    function typing(target) {
        if (!(target instanceof HTMLElement)) return false;
        if (target.isContentEditable || target.tagName === "TEXTAREA" || target.tagName === "SELECT") return true;
        return target.tagName === "INPUT" && !NON_TEXT_INPUTS.has(target.type);
    }
    document.addEventListener("keydown", (event) => {
        if (byId("range-editor").open || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || typing(event.target)) return;
        const key = event.key.toLowerCase();
        if (key === "i" || key === "o") {
            // The buttons carry every clock guard; a disabled button means no verified clock.
            const button = byId(key === "i" ? "capture-start" : "capture-end");
            if (button.disabled) notify(unavailableText(session)); else button.click();
        } else if (key === "," || key === ".") {
            if (!Number.isFinite(video.currentTime) || video.readyState < 1) return;
            video.pause();
            video.currentTime = Math.max(0, video.currentTime + (key === "," ? -FRAME_STEP_SECONDS : FRAME_STEP_SECONDS));
        } else if (key === "[" || key === "]") {
            const slower = key === "[";
            const next = slower
                ? [...PLAYBACK_RATES].reverse().find((rate) => rate < video.playbackRate) ?? PLAYBACK_RATES[0]
                : PLAYBACK_RATES.find((rate) => rate > video.playbackRate) ?? PLAYBACK_RATES.at(-1);
            // The default rate survives a query switch, which reloads the player.
            video.defaultPlaybackRate = next;
            video.playbackRate = next;
        } else return;
        event.preventDefault();
    });
    byId("download-record").addEventListener("click", () => {
        try {
            readMetadata(); validate(record);
            const data = new Blob([JSON.stringify(record) + "\n"], { type: "application/json" });
            if (data.size > 1049600) throw new Error("标注记录过大，无法重新载入。");
            const url = URL.createObjectURL(data);
            const link = document.createElement("a"); link.href = url; link.download = "原片标注记录.json"; document.body.append(link); link.click(); link.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1000); notify("已下载标注记录；计划仍待核对和冻结，验收尚未通过。" + showPending());
        } catch (error) { notify(error.message); }
    });
    byId("load-record").addEventListener("change", async () => {
        const file = byId("load-record").files[0]; const expectedRevision = revision;
        if (!file) return;
        try {
            if (file.size > 1049600) throw new Error("标注记录过大。");
            const proposed = validate(strictJson((await file.text()).replace(/^\uFEFF/, "")));
            if (byId("range-editor").open || revision !== expectedRevision || byId("load-record").files[0] !== file) return notify("载入期间标注已变化，保留当前内容；请重新选择记录。");
            const human = record.plan.humanReferences;
            const filled = record.plan.labelVersion || human.annotators.length || human.confirmed || human.reviewed
                || record.plan.queries.some(query => query.referenceEvents.length);
            if ((fields.some((_, i) => pending(i)) || (filled && !equal(record, proposed)))
                && !confirm("载入会替换已有标注、人员和复核状态，并清空未登记的输入，继续吗？")) {
                return notify("已取消载入，保留当前输入。");
            }
            drafts.pause(); record = proposed; revision += 1; fields = emptyFields(); fillFields(); fillMetadata(); renderReferences(); notify("已有标注已载入；请继续核对原片并下载保存。");
        } catch (error) { notify(`${error.message} 当前标注保持。`); }
        finally { if (byId("load-record").files[0] === file) byId("load-record").value = ""; }
    });
    fillMetadata(); switchQuery();
})();
