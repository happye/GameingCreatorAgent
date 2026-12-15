(() => {
    "use strict";
    const steps = [
        {id:"register", title:"1 · 登记录像和事前查询", help:"可从空表单开始，或选择已保存的登记草稿；也可选择素材盘点报告，只自动列出录像编号和路径，并在每段旁显示盘点证据（不代填录制组和用途）。完整计划导出前请明确用途和是否看过模型结果。", file:"登记草稿、没有人工判断的旧计划或素材盘点报告（可选）", button:"打开登记表单"},
        {id:"references", title:"2 · 看原片，登记人工参考", help:"选择登记表单导出的计划，也可从已有人工参考的计划开始。可在标注页保存本机草稿。续填请打开原来的标注页。下载的记录只含已登记区间。", file:"待核对计划", button:"核对原片并打开标注页"},
        {id:"references-import", title:"3 · 保存并核对原片标注", help:"选择标注页下载的记录。再次核对原片身份和来源声明，生成待冻结计划；未确认的参考保持未确认。", file:"原片标注记录", button:"核对标注记录"},
        {id:"freeze", title:"4 · 冻结来源、查询与参考", help:"保存事前资料和实际原片身份。默认在本机自动盘点登记的录像，核对不同文件是否共用画面（不花钱）；也可改为上传已有报告。两者都没有会记录为阻断。准备不足时说明缺什么；冻结成功不会自动证明数据独立或验收通过。", file:"或上传已有素材盘点报告（可选，与自动盘点二选一）", button:"冻结已核对计划"},
        {id:"bind", title:"5 · 关联已完成的分析", help:"选择已有项目和本次用途，读取冻结录像对应的分析版本，再逐段明确选择。只读核对已有结果，不会开始视频分析。", file:"已有来源与任务对应表（可选）", button:"关联已完成分析"},
        {id:"ranking", title:"6 · 明确生成一次检索报告", help:"只在点击后按冻结查询搜索已有结果，保存原十位排名。混合与语义方式使用已有本机模型；不发送视觉分析，不付费。", button:"生成这次固定检索报告"},
        {id:"review", title:"7 · 回看固定十位，填写判断", help:"打开候选评审页，可保存本机草稿，再打开同一次评审继续填写。缺位与重复不补位，可用评分必须对应事前参考。下载判断后回到这里计分。", button:"打开固定候选评审页"},
        {id:"score", title:"8 · 对原排名计分", help:"选择评审页下载的记录，按原排名计分，不再搜索。未判定仍未判定；未通过或未验证时报告照常保留。", file:"候选判断记录", button:"核对记录并计算原排名"}
    ];
    const required = {"references-import":"references", freeze:"references-import", bind:"freeze", ranking:"bind", review:"ranking", score:"review"};
    const states = {running:"正在执行", finished:"资料已保存", failed:"本次失败，资料已保留", interrupted:"执行已中断，资料已保留"};
    const byId = id => document.getElementById(id);
    let current = null, revision = 0, controller = null, timer = null;
    let pickerAvailable = false, readinessAvailable = false, cancelPicker = null, projectCatalog = null;
    const bindStates = new WeakMap();
    const text = (tag, value, className) => {const node=document.createElement(tag); node.textContent=value; if(className) node.className=className; return node;};
    function status(message) {byId("status").textContent=message;}
    function resetRequest() {revision+=1; controller?.abort(); cancelPicker?.(); controller=new AbortController(); clearTimeout(timer); return {version:revision, signal:controller.signal};}
    async function request(path, options={}) {
        const response=await fetch(path,{...options,headers:{"Content-Type":"application/json"}});
        const value=await response.json(); if(!response.ok) throw new Error(value.message || "读取失败，请保留资料后检查。"); return value;
    }
    function fileUrl(row, name) {return "/api/benchmark-file?"+new URLSearchParams({workflow:current.id,attempt:row.attemptId,file:name});}
    function appendLinks(parent,row) {
        const names=Object.keys(row.files || {}).filter(name => name.endsWith(".html") || ["draft.json","benchmark-plan.json","benchmark.json","freeze.json","source-inventory.json","record-template.json","benchmark-report.json","benchmark-fixed-report.json","reference-record.json","review-record.json"].includes(name));
        const labels={"edit.html":"打开登记表单","review.html":row.action==="references"?"打开原片标注页":"打开候选评审页","benchmark-fixed-report.json":"查看原排名评分报告","record-template.json":"下载空记录模板","draft.json":"下载登记草稿","benchmark-plan.json":"下载待冻结计划","freeze.json":"查看冻结资料","source-inventory.json":"查看素材盘点报告","benchmark.json":"查看关联资料","benchmark-report.json":"查看固定检索报告","reference-record.json":"下载核对后的标注","review-record.json":"下载核对后的判断"};
        const links=text("div","","links"); for(const name of names){const link=text("a",labels[name] || name); link.href=fileUrl(row,name); if(name.endsWith(".html")){link.target="_blank";link.rel="noopener";}else{link.download=name;} links.append(link);} parent.append(links);
    }
    function showOverall(gate) {
        const quality=gate===true?"本报告检索质量达到门槛":gate===false?"本报告未达到质量门槛":"检索质量尚未验证";
        byId("overall").textContent=(current.busy?"有一步正在执行。":"可以继续以下步骤。")+" · "+quality+" · 验收就绪只是资格汇总，不等于已验收或 F006 通过。";
    }
    const milliseconds=value=>Number.isFinite(value) && value>=0 ? value+" 毫秒" : "未记录";
    function showFixedEvidence(item,query) {
        item.append(text("p",`原报告可用率：${rates(query.usefulRateAt10)}`),
            text("p",`原检索耗时：${milliseconds(query.elapsedMs)}；计分耗时：${milliseconds(query.scoringElapsedMs)}`));
        if(query.status==="failed") {
            item.append(text("p","原查询失败，槽位与漏检未知，不能当作未返回结果。","state"));
            return;
        }
        const valid=value=>Number.isInteger(value) && value>=0 && value<=10;
        const count=value=>valid(value)?value:"未知";
        const errors=query.timecodeErrors || {};
        item.append(text("p",`空槽：${count(query.missingSlots)}；重复：${count(query.duplicateSlots)}；未判：${count(query.unjudgedSlots)}；越界：${count(errors.outOfBoundsSlots)}`));
        const us=value=>Number.isFinite(value) && value>=0 ? value+" 微秒" : "未知";
        item.append(text("p",`时间码绝对误差（中位数 / P90）· 起点：${us(errors.startMedianUs)} / ${us(errors.startP90Us)}；终点：${us(errors.endMedianUs)} / ${us(errors.endP90Us)}`));
        if(query.status!=="scored") {
            item.append(text("p","人工判断未完成，不计算漏检或差额。","state"));
            return;
        }
        if(query.kind==="negative") {
            const returned=query.negativeReturnedAny;
            item.append(text("p","负例是否返回候选："+(returned===true?"是":returned===false?"否":"未知")+"；不套用主查询门槛。"));
            return;
        }
        const useful=query.usefulIndependentEvents;
        const known=valid(useful) && valid(query.returnedTop10) && useful<=query.returnedTop10
            && query.usefulRateAt10===useful/10;
        const target=known && query.mainMetricPassed===(useful>=7)
            ? (useful>=7?"已达到本题 7/10":"距本题 7/10 还差 "+(7-useful)+" 个") : "本题差额未知";
        item.append(text("p","独立可用事件："+(known?useful+"/10":"未知")+"；"+
            (query.kind==="main"?target:"少例不套用主查询门槛。")));
        const missing=query.missingHumanEventIds;
        if(!Array.isArray(missing) || !missing.every(id=>typeof id==="string" && id.length)) {
            item.append(text("p","漏检参考事件：未知"));
        } else {
            item.append(text("p",`漏检参考事件：${missing.length} 个`+(missing.length?" · "+missing.join("、"):"")));
        }
    }
    const rates=value=>value===null?"尚未验证":`${Number((value * 100).toFixed(2))}%`;
    async function showResult(card,row) {
        const workflow=current.id, attempt=row.attemptId;
        const fixed=row.action==="score", name=fixed?"benchmark-fixed-report.json":"benchmark-report.json";
        const sha=row.files?.[name], holder=text("div","正在读取已保存的结果摘要…","result-summary");
        holder.style.overflowWrap="anywhere";card.append(holder);
        const active=()=>current?.id===workflow && holder.isConnected
            && current.attempts.some(item=>item.attemptId===attempt && item.files?.[name]===sha);
        try {
            if(!sha) throw new Error("报告未登记");
            const report=await request(fileUrl(row,name));
            if(!active()) return;
            const rate=value=>value===null || (typeof value==="number" && Number.isFinite(value) && value>=0 && value<=1);
            const count=value=>value===null || (Number.isInteger(value) && value>=0 && value<=10);
            const statuses={scored:"已评分",unverified_labels:"人工判断未完成",failed:"查询失败"};
            const kinds={main:"主查询",sparse:"少例查询",negative:"负例查询"};
            if(report.schemaVersion!==1 || !Array.isArray(report.queries)
                || report.queries.some(query=>!query || typeof query.text!=="string" || typeof query.queryId!=="string"
                    || !Object.hasOwn(kinds,query.kind) || !Object.hasOwn(statuses,query.status) || !count(query.returnedTop10)
                    || (fixed && !rate(query.usefulRateAt10)))) throw new Error("报告结构无法识别");
            if(fixed && (report.qualityGate!==current.qualityGate || report.scoring?.schemaVersion!=="benchmark-fixed-scoring-v1"
                || !rate(report.mainMacroUsefulRateAt10) || !rate(report.mainMinimumUsefulRateAt10)
                || !((report.qualityGate===true && report.qualityStatus==="passed")
                    || (report.qualityGate===false && report.qualityStatus==="failed")
                    || (report.qualityGate===null && report.qualityStatus==="unverified")))) throw new Error("评分结构无法识别");
            holder.replaceChildren(text("h4",fixed?"原排名评分结果":"原十位排名已保存"),
                text("p","只读已有报告文件，没有重跑检索。","state"));
            if(fixed) {
                showOverall(report.qualityGate);
                const labels={passed:"通过",failed:"未通过",unverified:"未验证"};
                const independent=report.humanLabels?.independentTestSet;
                holder.append(text("p",independent===true?"已标记独立测试集":independent===false?"不具备独立测试资格":"独立测试资格未知","state"),
                    text("p",`本报告质量状态：${labels[report.qualityStatus]}`),
                    text("p","固定十位，空槽和重复不补位。漏检按事前参考事件统计，不等于空槽数。","state"),
                    text("p","整份报告人工选片耗时："+milliseconds(report.humanSelectionTimeMs)),
                    text("p",`主查询平均可用率：${rates(report.mainMacroUsefulRateAt10)}；最低可用率：${rates(report.mainMinimumUsefulRateAt10)}`));
            } else holder.append(text("p","下一步：打开第7步候选评审页，回看原片并填写人工判断。返回槽位只表示检索结果数量。"));
            for(const query of report.queries) {
                const item=document.createElement("details");item.append(text("summary",`${query.queryId} · ${query.text} · ${kinds[query.kind]}`),
                    text("p",`返回槽位：${query.returnedTop10===null?"返回数量未知":query.returnedTop10+"/10"}；${statuses[query.status]}`));
                if(fixed) showFixedEvidence(item,query);
                holder.append(item);
            }
        } catch {
            if(active()) holder.replaceChildren(text("p","结果摘要暂不可读；请使用原文件链接查看已保存资料。","state"));
        }
    }
    const inventorySources={auto:"自动盘点（本机生成，未上传）",provided:"上传的盘点报告"};
    const inventoryStates={compared:"已比较",notComparable:"有效画面不足，未比较",failed:"盘点时读取失败",absent:"报告中没有此录像"};
    const preparationBlockers={
        recording_group_missing:"有录像还没填录制组：请在登记表里为每段录像填写它来自哪次原始录制。",
        test_results_already_viewed:"测试用录像已经看过模型结果：它不能再当独立测试，请改为开发用途或换一段没看过结果的录像。",
        recording_group_crosses_partitions:"同一录制组同时出现在开发和测试里：同一次录制只能放在一边。",
        same_content_crosses_partitions:"同一个文件（字节相同）同时用于开发和测试：请只保留在一边。",
        same_content_registered_twice:"同一个文件（字节相同）登记了两次：请删掉重复的那一条，只保留一份。",
        same_content_has_different_recording_groups:"同一个文件被填成了不同录制组：请改成同一组。",
        representative_recordings_below_ten:"独立录制组不足10个：正式验收需要10–20段来自不同原始录制的代表录像。",
        test_reference_events_incomplete:"测试查询的事前参考事件不够：主查询至少需要10个不同可用事件，少例查询1–9个。",
        query_family_crosses_partitions:"同一类查询同时出现在开发和测试里：请只放在一边。",
        test_main_query_missing:"测试部分还没有主查询：至少需要一个主查询并标好事前参考。",
        test_source_has_no_query:"有测试录像没有任何查询：请为它登记查询，或移出测试部分。",
        human_references_unconfirmed:"人工参考还没确认：请在标注页核对后勾选确认。",
        source_inventory_missing:"没有素材盘点：请勾选“冻结时自动盘点”后重新冻结。",
        source_inventory_incomplete:"有录像不在盘点里或读取失败：请检查文件后重新冻结（自动盘点会重新读取）。",
        source_inventory_not_comparable:"有录像画面信息不足无法比对（例如全黑、只有声音）：请换成有游戏画面的录像。",
        shared_footage_has_different_recording_groups:"有两段录像检测到共用画面，却填成了不同录制组：请看上方共用画面提示，确认同源后改成同一组再冻结。",
        shared_footage_crosses_partitions:"有共用画面的两段录像分别放在开发和测试里：请放到同一边。"
    };
    async function showInventory(card,row) {
        const identity=current.id, holder=text("div","","inventory"); card.append(holder);
        try {
            const frozen=await request(fileUrl(row,"freeze.json"));
            if(current?.id!==identity || !holder.isConnected) return;
            if(frozen.schemaVersion==="benchmark-freeze-v1"){holder.append(text("p","旧版冻结：未核对素材盘点，不能据此判断不同文件是否共用画面。","state"));return;}
            const inventory=frozen.sourceInventory;
            if(!inventory){holder.append(text("p","盘点报告来源：未提供","state"),text("p","未提供素材盘点报告，已记录阻断；没有报告不等于素材独立。","failed"));return;}
            holder.append(text("p","盘点报告来源："+(inventorySources[row.inventorySource] || "来源未记录"),"state"));
            const table=document.createElement("table"), head=table.createTHead().insertRow();table.style.width="100%";table.style.tableLayout="fixed";table.style.overflowWrap="anywhere";
            for(const name of ["录像","盘点结果","盘点编号"]) head.append(text("th",name));
            const body=table.createTBody();
            for(const source of inventory.sources){const line=body.insertRow();line.insertCell().textContent=source.id;line.insertCell().textContent=inventoryStates[source.status] || "状态无法识别";line.insertCell().textContent=source.inventorySourceIds.join("、") || "—";}
            holder.append(text("p","素材盘点覆盖情况（只是共用画面证据，分组仍由你决定）：","state"),table);
            if(!inventory.sharedFootage.length) holder.append(text("p","未发现共用画面证据（无证据，不等于独立）。","state"));
            for(const pair of inventory.sharedFootage) holder.append(text("p",`${pair.sourceA} 与 ${pair.sourceB} 疑似共用画面${pair.mirrored===true?"（左右镜像）":""}：偏移 ${pair.offsetSeconds>=0?"+":""}${Number(pair.offsetSeconds).toFixed(1)} 秒，${pair.matchedVotes}/${pair.comparedVotes} 票，log10 概率 ${Number(pair.log10CorrectedPValue).toFixed(1)}。`,"state"));
            if(inventory.unplannedSourceEvidenceCount) holder.append(text("p",`另有 ${inventory.unplannedSourceEvidenceCount} 处证据涉及未登记的来源。`,"state"));
            const blockers=Array.isArray(frozen.preparation?.blockers)?frozen.preparation.blockers:[];
            if(blockers.length){holder.append(text("p","当前阻断（需要处理后重新冻结）：","failed"));const list=document.createElement("ul");for(const code of blockers) list.append(text("li",(preparationBlockers[code] || "其他准备条件未满足。")+"（"+code+"）","failed"));holder.append(list);}
            const notes=document.createElement("ul"); for(const note of inventory.limitations) notes.append(text("li",note)); holder.append(notes);
        } catch(error) {if(holder.isConnected)holder.append(text("p","素材盘点覆盖情况读取失败："+error.message,"failed"));}
    }
    function inputLabel(form,label,id,type="text") {const wrapper=text("label",label), input=document.createElement("input");input.id=id;input.type=type; if(type==="file") input.accept=".json,application/json"; wrapper.append(input);form.append(wrapper);return input;}
    function selectLabel(form,label,id,values) {const wrapper=text("label",label),select=document.createElement("select");select.id=id;for(const [value,labelText] of values){const option=text("option",labelText);option.value=value;select.append(option);} wrapper.append(select);form.append(wrapper);return select;}

    function assertReadinessInert(payload) {
        if (payload.schemaVersion !== "acceptance-readiness-v1" || payload.snapshotOnly !== true
            || payload.formalAcceptancePassed !== false || payload.humanEvalPassed !== false
            || payload.coverageGapsCleared !== false || payload.qualityGate === true
            || !payload.featureClaims || payload.featureClaims.F006 !== false
            || payload.featureClaims.F009 !== false || payload.featureClaims.F010 !== false
            || typeof payload.formalAcceptanceStatus !== "string"
            || payload.formalAcceptanceStatus === "passed"
            || !payload.inertContract
            || payload.inertContract.schemaVersion !== "acceptance-readiness-inert-v1"
            || payload.inertContract.snapshotOnlyRequired !== true) {
            throw new Error("验收就绪来源无效或含通过声明，已拒绝展示。");
        }
    }
    const readinessLabels={
        no_runs:"项目里还没有分析任务",
        no_searchable_run:"还没有可检索的已完成分析",
        coverage_gap_present:"有分析保留了覆盖缺口（部分窗口被拒），这些任务不能用于验收",
        incomplete_runs_present:"有分析尚未完成，未完成的任务不能关联",
        human_labels_required:"还需要人工事前参考和候选评分",
        freeze_and_bind_required:"还需要冻结评测计划并关联已完成分析",
        feature_claims_remain_false:"检索质量（F006）和理解改进（F009／F010）尚未通过，这里不会标记为通过",
        partial_task_snapshot:"只读到部分任务，结论可能不完整",
        A_or_B_or_D_coverage_gap:"有覆盖缺口的任务（见列出的任务编号）如何处理：A保留缺口／B另立补窗费用提案／D暂缓"
    };
    const readinessText=(code)=>(readinessLabels[code] || "其他条件未满足")+"（"+code+"）";
    function fillBindReadiness(panel, statusNode, payload) {
        assertReadinessInert(payload);
        panel.replaceChildren();
        const title = text("p", payload.formalAcceptanceStatusLabel || payload.formalAcceptanceStatus, "bind-readiness-title");
        statusNode.textContent = "已汇总验收就绪（只读）；不等于检索质量通过或 F006 通过。";
        panel.append(statusNode, title);
        const counts = payload.counts || {};
        panel.append(text("p",
            `可检索 ${counts.searchableRuns ?? "—"} · 覆盖缺口 ${counts.coverageGapRuns ?? "—"} · 未完成 ${counts.incompleteRuns ?? "—"}`,
            "state"));
        const blockers = Array.isArray(payload.projectBlockers) ? payload.projectBlockers : [];
        if (blockers.length) {
            panel.append(text("p", "阻断：" + blockers.map(readinessText).join("；"), "state"));
        }
        const note = text("p",
            payload.notes || "本汇总不能代替人工评分，也不宣称验收通过。",
            "bind-readiness-note");
        panel.append(note);
        if (Array.isArray(payload.userDecisionsPending) && payload.userDecisionsPending.length) {
            panel.append(text("p", "仍待你决定：" + payload.userDecisionsPending.map(readinessText).join("；") + "（不代选 A／B／D）。", "state"));
        }
        panel.append(text("p", "formalAcceptancePassed=false · humanEvalPassed=false · F006/F009/F010=false", "state"));
    }

    function installPicker(form, completed, locked) {
        const identifier=current.id, freeze=completed.freeze, project=form.querySelector("#bind-project"), partition=form.querySelector("#bind-partition");
        const holder=text("div",""), message=text("p","先明确选择项目和用途，再读取可关联的分析。","state");
        message.id="bind-options-status";
        const read=text("button","读取可关联的分析");read.id="read-bind-options";read.type="button";
        const legacy=form.querySelector("input[type=file]");
        const details=document.createElement("details"); details.append(text("summary","使用已有对应表（可选）"),legacy.parentElement);
        const readiness=text("div","");readiness.id="bind-readiness";readiness.className="bind-readiness";const readinessStatus=text("p","填写项目并读取分析时，会同时汇总验收就绪（只读，不宣称通过）。","state");readinessStatus.id="bind-readiness-status";readiness.append(readinessStatus);form.append(read,message,readiness,holder,details);
        const state={options:null,generation:0,controller:null};bindStates.set(form,state);
        function invalidate() {state.generation+=1;state.controller?.abort();state.options=null;holder.replaceChildren();read.disabled=Boolean(locked);message.textContent="选择已变更，请重新读取并明确选择任务。";if(readiness){readiness.replaceChildren();readiness.append(readinessStatus);readinessStatus.textContent="选择已变更，就绪汇总已清空；请重新读取。";}}
        cancelPicker=invalidate;
        for(const node of [project,partition]) node.addEventListener("input",invalidate);
        const list=document.createElement("datalist");list.id="bind-projects";project.setAttribute("list",list.id);form.append(list);
        projectCatalog ||= request("/api/projects").catch(()=>null);
        void projectCatalog.then(value=>{if(!form.isConnected || current?.id!==identifier || !value)return;for(const row of value.projects){const option=text("option",row.name);option.value=row.path;list.append(option);}});
        if(completed.bind?.project) project.value=completed.bind.project;
        read.addEventListener("click",()=>void (async()=>{
            invalidate(); const generation=state.generation, identity={workflow:identifier,project:project.value.trim(),partition:partition.value};
            if(!identity.project || !identity.partition){message.textContent="请先选择已有项目和本次用途。";return;}
            state.controller=new AbortController(); read.disabled=true;message.textContent="正在读取已保存任务；不会开始分析。";
            try {
                const value=await request("/api/benchmark-bind-options?"+new URLSearchParams(identity),{signal:state.controller.signal});
                if(generation!==state.generation || current?.id!==identifier || !form.isConnected)return;
                if(value.schemaVersion!=="benchmark-bind-options-v1" || value.workflow!==identifier || value.project!==identity.project || value.partition!==identity.partition || value.freezeAttempt!==freeze?.attemptId || value.freezeSha256!==freeze?.files["freeze.json"])throw new Error("读取的来源或冻结资料不符，请重新读取。");
                state.options=value;
                for(const source of value.sources){
                    const wrapper=text("label",`${source.sourceName} · ${source.sourceId}`),select=document.createElement("select");
                    select.className="run-pick";select.dataset.source=source.sourceId;
                    const empty=text("option","请明确选择分析版本");empty.value="";select.append(empty);
                    for(const candidate of source.candidates){const option=text("option",`${candidate.analysisLabel} · ${candidate.model} · ${candidate.runId}${candidate.reason?" · "+candidate.reason:""}`);option.value=candidate.runId;option.disabled=!candidate.selectable;select.append(option);}
                    const previous=value.previousSelection[source.sourceId]; if(source.candidates.some(row=>row.runId===previous && row.selectable))select.value=previous;
                    wrapper.append(select);holder.append(wrapper,text("p",`录制归组：${source.recordingGroup || "尚未确认"} · ${source.modelResultsViewed?"已看过模型结果":"声明未看过模型结果"}`,"state"));
                    if(!source.candidates.some(row=>row.selectable)){const gapOnly=source.candidates.length>0&&source.candidates.every(row=>row.errorCode==="analysis.coverage_gap"||(typeof row.reason==="string"&&row.reason.includes("覆盖缺口")));holder.append(text("p",gapOnly?"这段录像的分析保留覆盖缺口，未获完整资格，不能关联做正式验收。":"这段录像暂无可关联的已完成分析，请保留原任务并按已有流程处理。","failed"));}
                }
                message.textContent="已按保存的原片身份列出任务；选择后关联时会核对实际录像和证据。"+(Object.keys(value.previousSelection).length?" 已恢复上次明确选择。":" 不会自动选择最新版本。");if(readinessAvailable){try{const ready=await request("/api/acceptance-readiness?"+new URLSearchParams({project:identity.project}),{signal:state.controller.signal});if(generation!==state.generation || current?.id!==identifier || !form.isConnected)return;if(ready.project!==identity.project)throw new Error("验收就绪项目不符，请重新读取。");fillBindReadiness(readiness,readinessStatus,ready);}catch(readyError){if(generation===state.generation){readiness.replaceChildren();readiness.append(readinessStatus);readinessStatus.textContent="验收就绪未读取："+readyError.message+"（不影响上方关联列表；不能据此判断已通过）。";}}}else{readinessStatus.textContent="当前工作台未提供验收就绪接口；关联仍可用。不宣称验收通过。";}
            }catch(error){if(generation===state.generation){state.options=null;holder.replaceChildren();message.textContent=error.message;}}
            finally{if(generation===state.generation)read.disabled=Boolean(locked);}
        })());
    }
    function render(value) {
        cancelPicker?.();cancelPicker=null;
        current=value; byId("current").hidden=false;byId("current-name").textContent=value.name;
        byId("location").textContent="本机保存位置：artifacts/benchmark-workflows/"+value.id;
        // Never flash the cached flag before the report itself is readable.
        showOverall(null);
        const completed=Object.fromEntries(value.attempts.filter(row=>row.status==="finished").map(row=>[row.action,row]));
        byId("steps").replaceChildren();
        for(const [index,step] of steps.entries()) {
            const card=text("div","","step"), form=document.createElement("form");card.dataset.step=step.id;
            const latest=value.attempts.findLast(row=>row.action===step.id); card.append(text("h3",step.title),text("p",step.help));
            card.append(text("p",latest?states[latest.status] || "状态无法识别":"尚未执行","state"));
            const locked=value.busy || (required[step.id] && !completed[required[step.id]]) || steps.slice(index+1).some(next=>completed[next.id]);
            if(step.file) inputLabel(form,step.file,"input-"+step.id,"file");
            if(step.id==="freeze") {
                const file=form.querySelector("input[type=file]"), wrapper=text("label","冻结时自动盘点登记的录像（本机，不花钱，较长素材需几分钟）"), box=document.createElement("input");
                box.type="checkbox";box.id="auto-inventory";box.checked=true;wrapper.prepend(box);form.append(wrapper);
                file.addEventListener("change",()=>{if(file.files.length)box.checked=false;});
                box.addEventListener("change",()=>{if(box.checked)file.value="";});
            }
            if(step.id==="bind") {inputLabel(form,"选择或填写已有项目（例如 artifacts/demo-phase0）","bind-project");selectLabel(form,"本次用途","bind-partition",[["","请明确选择"],["development","开发练习"],["test","独立验收测试"]]);if(pickerAvailable)installPicker(form,completed,locked);}
            if(step.id==="ranking") selectLabel(form,"检索方式","ranking-mode",[["hybrid","混合检索"],["lexical","词法检索"],["semantic","语义检索"]]);
            const button=text("button",step.button);button.type="submit";form.append(button);
            for(const input of form.querySelectorAll("input,select,button")) input.disabled=Boolean(locked);
            form.addEventListener("submit",event=>{event.preventDefault();void submit(step,form);});card.append(form);
            if(latest?.error) card.append(text("p",latest.error,"failed"));
            if(completed[step.id]) appendLinks(card,completed[step.id]);
            if(step.id==="freeze" && completed.freeze) void showInventory(card,completed.freeze);
            byId("steps").append(card);
            if(step.id==="score" && completed.score && latest!==completed.score) {
                const history=text("div","","result-summary");
                history.append(text("h4","上次评分仅供历史查阅"),text("p","本次评分未完成，不沿用旧结果。","state"));
                card.append(history);
            } else if(["ranking","score"].includes(step.id) && completed[step.id]) void showResult(card,completed[step.id]);
        }
        byId("history").replaceChildren();for(const row of [...value.attempts].reverse()){const card=text("div","","record");card.append(text("p",`${steps.find(step=>step.id===row.action)?.title || row.action} · ${states[row.status]} · ${row.startedAt}`),text("p",`${row.attemptId} · ${row.elapsedMs==null?"耗时尚未保存":(row.elapsedMs/1000).toFixed(2)+"秒"}`)); if(row.error)card.append(text("p",row.error,"failed")); if(row.status==="finished")appendLinks(card,row);byId("history").append(card);}
        if(value.busy) timer=setTimeout(()=>void load(value.id,true),1000);
    }
    async function submit(step,form) {
        if(!current) return;
        // A new references page has a new identity, so records saved on the old page no longer import here.
        if(step.id==="references" && current.attempts.some(row=>row.action==="references" && row.status==="finished")
            && !confirm("重新核对会生成一个新的原片标注页。已在旧标注页下载的记录只能配旧页面包导入，不能导入新页面。\n\n只是想继续标注的话，请取消，并点上方“打开原片标注页”，用“继续已有标注”载入记录。\n\n确定要重新生成标注页吗？")) return;
        const identity=current.id, guard=revision, fields={}; let activeRevision=guard;
        const expectedLastAttempt=current.attempts.at(-1)?.attemptId ?? "";
        form.querySelector(".submit-error")?.remove();
        for(const node of form.querySelectorAll("input,select,button")) node.disabled=true;
        try {
            if(step.file) {const file=form.querySelector("input[type=file]").files[0];if(!file && step.id!=="register" && step.id!=="freeze" && !(step.id==="bind" && pickerAvailable))throw new Error("请先选择本步骤所需的JSON文件。");if(file && file.size>4194304)throw new Error("资料最多4MiB，请保留原文件并检查。");fields.inputText=file?await file.text():"";if(step.id==="freeze" && !file && form.querySelector("#auto-inventory").checked)fields.autoInventory="true";}
            if(guard!==revision || current?.id!==identity) return;
            if(step.id==="bind"){
                fields.project=byId("bind-project").value.trim();fields.partition=byId("bind-partition").value;
                if(pickerAvailable){
                    const frozen=current.attempts.findLast(row=>row.action==="freeze" && row.status==="finished");fields.freezeSha256=frozen?.files["freeze.json"];
                    if(!fields.inputText){const options=bindStates.get(form)?.options;
                        if(!options || options.project!==fields.project || options.partition!==fields.partition || options.freezeSha256!==fields.freezeSha256)throw new Error("请先读取当前来源，再明确选择每段录像的分析版本。");
                        const picks=[...form.querySelectorAll(".run-pick")].map(node=>[node.dataset.source,node.value]);
                        if(picks.length!==options.sources.length || picks.some(([,value])=>!value))throw new Error("请明确选择每段录像的已完成分析；没有默认版本。");
                        if(new Set(picks.map(([,value])=>value)).size!==picks.length)throw new Error("同一分析任务不能重复用于两段来源。");
                        fields.inputText=JSON.stringify(Object.fromEntries(picks));
                    }
                }
            }
            if(step.id==="ranking") fields.mode=byId("ranking-mode").value;
            const token=resetRequest(); activeRevision=token.version; status("正在提交这一步；输入及结果将保存在本机。");
            const value=await request("/api/benchmark-step",{method:"POST",body:JSON.stringify({workflow:identity,action:step.id,fields,expectedLastAttempt}),signal:token.signal});
            if(token.version!==revision || value.id!==identity) return;render(value);status("已提交。页面刷新或离开不会重新执行。");
        } catch(error) {
            if(activeRevision!==revision || current?.id!==identity || !form.isConnected) return;
            status(error.message);
            const warning=text("p",error.message,"failed submit-error");
            warning.setAttribute("role","alert");form.append(warning);
            for(const node of form.querySelectorAll("input,select,button")) node.disabled=false;
        }
    }
    async function load(identifier,poll=false) {
        const token=resetRequest();
        try {const value=await request("/api/benchmark-workflow?"+new URLSearchParams({workflow:identifier}),{signal:token.signal});if(token.version!==revision || value.id!==identifier)return;
            // Polls keep file selections intact while work runs; replace only when status changes.
            if(!poll || JSON.stringify(value)!==JSON.stringify(current)) render(value);else if(value.busy)timer=setTimeout(()=>void load(identifier,true),1000);
            status(value.busy?"正在执行，可以离开后回来继续。":"已读取保存进度。表单中的修改仍需下载后提交。");
        }catch(error){if(token.version===revision){status(error.message);if(poll)timer=setTimeout(()=>void load(identifier,true),2000);}}
    }
    async function catalog(selected="") {
        const token=resetRequest();
        try {const data=await request("/api/benchmark-workflows",{signal:token.signal});if(token.version!==revision)return;
            const select=byId("workflow-select");select.replaceChildren();const empty=text("option","请选择");empty.value="";select.append(empty);
            for(const row of data.workflows){const option=text("option",row.name+" · "+row.createdAt);option.value=row.id;select.append(option);}
            if(selected && data.workflows.some(row=>row.id===selected)){select.value=selected;await load(selected);}else status(data.workflows.length?"请选择已保存流程，或新建流程。":"还没有保存的验收流程，可以从登记开始。");
        }catch(error){if(token.version===revision)status(error.message);}
    }
    byId("create-form").addEventListener("submit",event=>{event.preventDefault();void (async()=>{const token=resetRequest();byId("create-workflow").disabled=true;try{const value=await request("/api/benchmark-workflows",{method:"POST",body:JSON.stringify({name:byId("workflow-name").value}),signal:token.signal});if(token.version!==revision)return;location.hash=value.id;await catalog(value.id);}catch(error){if(token.version===revision)status(error.message);}finally{byId("create-workflow").disabled=false;}})();});
    byId("workflow-select").addEventListener("change",()=>{const id=byId("workflow-select").value;resetRequest();current=null;byId("current").hidden=true;location.hash=id;if(id)void load(id);});
    byId("refresh").addEventListener("click",()=>void catalog(current?.id || location.hash.slice(1)));
    void (async()=>{try{const health=await request("/api/health");pickerAvailable=health.application==="gamingcreator-workspace" && health.capabilities?.includes("benchmark-bind-options-v1");readinessAvailable=health.application==="gamingcreator-workspace" && health.capabilities?.includes("acceptance-readiness-v1");}catch{/* Existing saved-file binding remains available. */} await catalog(location.hash.slice(1));})();
})();
