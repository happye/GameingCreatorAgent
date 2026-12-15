# 本地检查工作台 API

## 明确JSON的连续实体精分析v5

准确detailProfile／profile=v5使用actor-detail-refinement-v5的独立promptHash／requestHash，沿用v4的schema-v2、4096输出token、temporal-scene-v1、actor-details-v2及matcher-v2。只新增明确JSON输出指示，不改旧v4提示词、canonical或wire输入；旧／新版本不能相互读取或重新标记。单候选inspect／match、项目match、已保存排名match和可选已有细节search-project均支持准确v5。缺精确结果仍unverified，无模型调用／上传／预留费用。

health新增detail-temporal-json-v1，现用共九项能力；页面“连续实体 v5（试验）”初始disabled，仅能力存在时启用，默认v2／inspect默认v1保持。当前v5无真实模型输出；v4两个真实请求HTTP400、用户核实零扣费，不称请求拒绝原因已定位。执行与提案边界见[本轮sprint](../archive/sprints/sprint-detail-temporal-json.md)。

## 可选已有细节检索（saved-detail-retrieval-v1）

`POST /api/search-project`在原五字段之外可明确增加`detailProfile`字符串v1–v5；缺省使用原基础语料，null／bool／latest拒绝。同源及正文边界保持；实际来源、准确基础版本与精request／payload先复核，再使用本地embedding。最多100不同来源／20,000视觉事件、8MiB细节语料，不自动分析／上传／预留费用。

响应和保存的`project-search-v1`可附`detailRetrieval`：当前saved-detail-text-v3，旧文字v1／v2仍可复核；profile／promptHash／settingsHash／sources／totalVisualEvents／publishedRefinements／indexedEvents／refinements／snapshotSha256保持。逐候选`detailSearchEvidence`为准确细节或null，属性含shotId／actorId（环境null）／partId／kind／value／observed／text／evidenceIds／startUs／endUs，原facts／time／evidence不改。BM25／E5／RRF相关排序不保证同主体／部件AND。

v2新增`semanticFacetCount`及`semanticFacets`，每项facetId／candidateId／runId／eventId／shotId／actorId／attributeIndexes／facts绑定准确原观察。按镜头／人物分组，环境独立；只含可索引observed固定文字，每个事件语义取最大值、RRF每分量只计一次。最多20,000组，每组含passage前缀≤8192字符，超限先于embedding拒绝。候选`semanticDetailFacetId`为实际胜出组或null，页面核验其原候选／属性身份后显示出处。health新增`saved-detail-actor-semantics-v1`区分后端能力；原`saved-detail-retrieval-v1`选项能力保留。

v3沿用准确facet合同，原描述不再追加合并的补充文字。BM25在原文档及独立组文档上计算后按原候选取最大，E5亦在原文档／独立组上取最大；RRF每事件每分量一次。候选新增`lexicalDetailFacetId`实际关键词胜出组或null，页面两种组分别校验／展示，可能是不同人物，不合为AND结论。health新增`saved-detail-grouped-ranking-v1`。复核按原version保留v1／v2投影，非法或外来词法／语义组均拒绝；无新请求字段、SQL写入或模型分析。BM25分数跨语料分布不可当概率或质量提升。

health能力启用“含已有细节”，旧后端隐藏选项；请求revision绑定准确profile。排名显示原profile与覆盖数，换profile不改旧排名，条件依据清除且需新明确搜索才能核对新版本。`match-search-details`遇此排名，按原投影version及profile重建完整语料，核对manifest、逐候选依据及实际语义组；变化报retrieval.detail_snapshot，v1不能默用v2。旧无索引排名走原合同。使用见[指南](../references/saved-detail-retrieval-guide.md)。

## 原搜索候选的条件依据（search-detail-query-v1）

`POST /api/match-search-details`严格接受`{project,searchId,searchSha256,profile,constraint}`，前四项字符串、constraint对象；沿64KiB／本机Host与Origin／唯一字段边界。读取已有联合搜索的result及原文件SHA回执，再核对规范内容摘要searchSha256、实际Completed来源和每个候选身份／顺序／区间／事实／证据，先全部验证再匹配。客户端候选或文件路径不接受；准确profile为v1–v5，正向AND沿query-v1。

响应`search-detail-query-v1`含原search全文、规范摘要、constraintJson、refinementProfile、原顺序matches（rank/runId/candidateId/eventId/status/availability/match）、四状态counts、snapshotId与请求project。视觉事件只读准确精结果，语音availability=transcript_only且match=null／status=unverified；最多100来源／100候选／8MiB，原排名分数与耗时保持。humanLabels及qualityGate为空，ordinarySearches/modelAnalysisCalls/paidRequestsSent/newReservations均0，不写SQL／搜索／侧车。health新capability启用页面入口；旧后端隐藏新按钮。

`POST /api/search-project`响应另加`searchSha256`，由原保存文档（不含响应的project与searchSha256）规范JSON计算；原文件字节SHA仍由receipt验证，二者不可混用。原保存协议不改变。

## 持久验收流程（benchmark-workflow-v1）

`/acceptance`及三份明确static资源加入白名单；首页仅在health声明`benchmark-workflow-v1`时显示入口。POST与GET均沿用本机Host／Origin约束，不提供任意路径读取。

`POST /api/benchmark-workflows {name}`创建本机流程（201）；`GET /api/benchmark-workflows`列出最多200个流程；`GET /api/benchmark-workflow?workflow=<32hex>`读取步骤、执行所有权和最新评分qualityGate。步骤状态running/finished/failed及只读覆盖interrupted，busy以实际OS锁为准，旧磁盘记录不是活进程。只对流程详情中的最后一次评分核对已登记报告的 SHA、版本与结论；报告缺失、已变、更晚评分未完成或未评分时顶层 qualityGate=null，不沿用上次结果。列表不加载各流程评分文件，qualityGate 始终为 null。历史尝试保留原值，paidRequestsSent=0。

health的`benchmark-bind-options-v1`启用第五步版本选择。`GET /api/benchmark-bind-options?workflow=<32hex>&project=<已有artifacts项目>&partition=development|test`只接受这三个参数，在已完成冻结下只读SQLite任务元数据；最多5000个任务，仅返回所选分区且被查询引用的冻结来源、同SHA任务的状态／模型／prompt／配置身份与时长资格。未完成／时长不符／重复物理来源禁选；不读原片或证据内容，不恢复任务或搜索，`mediaIntegrityVerified=false`、`qualityGate=null`、`paidRequestsSent=0`。返回freezeAttempt／freezeSha256，已有同项目、用途及freeze的成功binding投影previousSelection；没有自动选择最新版本。

选择页面的bind fields沿用project／partition／inputText，另带`freezeSha256`；服务器持有流程OS锁后核对当前freeze，不符时在创建尝试之前拒绝。旧三字段映射仍兼容，实际绑定沿原CLI完整核对源和证据。切用途／项目／流程清空尚未保存选择并取消请求；页面只在身份一致时显示候选，旧后台能力缺失时保留原映射表入口。

`POST /api/benchmark-step {workflow,action,fields,expectedLastAttempt}`以202开始单一步骤。expectedLastAttempt 传用户当前看到的最后一次尝试编号（含失败、中断；仅空流程可省略或传空串）。流程写锁内比较，不符则 400，不生成新尝试；重新读取并核对后才能再次提交；同流程同时执行拒绝，失败／中断后显式重试产生新目录。action及exact fields：register `{inputText}`（空串可从空草稿开始）、references `{inputText}`（绝对来源plan）、references-import `{inputText}`（原记录）、freeze `{}`、bind `{project,inputText,partition}`（当前artifacts项目／来源到Completed任务JSON／development或test）、ranking `{mode}`（lexical/semantic/hybrid）、review `{}`、score `{inputText}`（候选记录）。外层正文仅此接口最多8MiB，其余POST仍64KiB；各JSON内容沿用旧1–4MiB合同，拒绝重复／额外字段和非字符串fields。有后续完成成果时拒绝改写早期步骤，新来源／查询需新建流程。

`GET|HEAD /api/benchmark-file?workflow&attempt&file`只提供已完成步骤登记文件，SHA和链接检查；JSON下载及动态表单，后者从原context/template渲染，hash-only inline CSP、connect-none及同源媒体。`GET|HEAD /api/benchmark-source?workflow&attempt&source`只提供该context来源，SHA由VerifiedMediaCache核验并复用Range／HEAD边界；不能用path代替身份。不提供未完成输出、输入路径或任意HTML。来源改变为409，资料不符为400，不补造结果。

每步request/status/output保存在专用流程目录，状态原子更新、公开入口回执保持；读取不自动修复历史。ranking复用原benchmark明确本地检索并追加SQL记录，0/6都保留报告；score复用固定排名计分，未通过或未验证exit6也作为已完成并保留报告。执行完成不升级独立声明、人工参考或F006验收。参见[用户步骤](../references/benchmark-workspace-guide.md)。

2026-10-04 基础功能实现合同。现有 CLI 和 F006 验收不变；页面只绑定 `127.0.0.1`，Windows使用独占端口防止旧/新进程同时监听。

2026-10-06页面新增临时前后各1秒回看，使用已有注册源视频URL与当前有效区间；首尾截至media.durationUs，页面显示实际播放范围。原区间／候选／证据／片段篮导出与diagnostics v2不变，无新HTTP字段／端点，不额外检索或分析。

## 文件归属

root：`ui/server.py`、`ui/service.py`、新 `ui/media.py`、HTTP行为测试和共享文档。

页面 worker：新 `ui/static/index.html`、`app.js`、`style.css` 和自己的 sprint。不得改后端/依赖/公共交接；静态页面无需安装 Node 或其他包。

## GET 接口

2026-10-07新增`POST /api/search-project`，原必需JSON字段`{project,runs,query,mode,top}`，可选准确`detailProfile`见上文。runs为1–100不同Completed ID，query为1–4096字符，mode为lexical／semantic／hybrid、top为整数1–100。沿原POST的64KiB／单Content-Length／同源／去重字段边界，项目真实路径位于仓库；所有来源先复核，同源SHA／media重复在embedding前拒绝，不能部分排名。响应复用CLI完整`project-search-v1`并加请求的project表示；每次独立保存result／SHA receipt，不写旧retrieval_runs、不调用分析／费用。`GET /api/runs`额外提供mediaId与sourceSha256，帮助显式选择版本。

前端把联合结果与当前inspect视图分开，验证请求范围、每条原来源／全局rank／media／SHA／区间后接受；候选点击先空查询inspect原run并复核媒体、时长与configHash，原注册媒体URL校验保持。当前源candidates投影只取同run联合行，使音频fallback也可在原篮子核验；detailRefinement取来源事件已有结果。联合诊断隐藏，结果下载保留完整原排名；篮／JSON／CSV仍按run独立、源时间排序。原单搜索与旧诊断合同保持。abort／revision／controller身份防迟到结果，取消页面等待不能撤销已经完成的本地记录。

2026-10-06，`GET /api/inspect` 增加 `retrievalDiagnostics`：空查询或非completed运行时为null；非空搜索成功后为`retrieval-diagnostics-v2`（取代v1，增加登记证据摘要）。失败沿原HTTP错误路径返回，没有“成功零命中”诊断。字段绑定project/run、mediaId/mediaSha256/durationUs、configHash、retrievalVersion、原query/mode/requestedTopK；slots固定十位按已返回候选顺序保留position和原rank，candidate含ID／event／原区间／证据／事实／排序分数。缺位为missing，已见过同eventId（无event时同candidateId）为known_duplicate并引用首次位置。不同ID仍须人工核对独立性；不从十一位补位。returnedCount、missingCount、knownDuplicateCount、limitedByRequestedTopK和abstentionReason保留诊断上下文，humanGrade／humanLabels／usefulRate／qualityGate均为null。无新路由或持久化合同，非空搜索仍保存原有retrieval记录；弹窗及JSON下载使用已有响应并重验当前上下文。

v2每个非空candidate增加`evidenceSummary`，纯投影已登记且属于同media／duration／候选区间的引用。包含status、registeredImageCount／registeredAudioCount、distinctImageSourceTimeCount／distinctImageContentCount、firstImageSourceUs／lastImageSourceUs／imageSpanUs、按源时间列出的imageFrames（evidenceId／sourceUs／sha256）。同ID去重，图片源点须在半开区间内，音频须相交；未知ID／注册ID冲突／外源或时钟不符／类型不符时status=unavailable，计数和时刻为空，不发布部分计数。其余status为registered_single_frame／registered_same_instant／registered_repeated_content／registered_multi_frame／registered_audio_only。这些仅表示登记输入，actionUnderstandingVerified始终null；不同图片不证明动作、主体或镜头连续性，单张不提供动作过程对照。不得把全窗口送图数作为某候选引用图数；无文件读取、哈希重算或额外模型请求，下载不含本地路径。v1历史文件不作当前响应，不改变检索版本／排名／源事实／人评。

- `/api/health` → `{application:"gamingcreator-workspace",apiVersion:1,capabilities:["media-preparation-v1"],repository,pid,parentPid}`；GET/HEAD，不访问模型或项目数据库，no-store。启动器用仓库真实路径与进程身份判断ready/复用，不能仅凭端口打开认作本服务。新准备入口初始隐藏，仅确认服务声明支持后显示；旧健康响应没有capabilities时保留原工作台流程。
- `/api/projects` → `{projects:[{path,name}]}`；path为仓库内相对路径，发现 `artifacts/` 下现有数据库。
- `/api/runs?project=...` → `{runs:[{id,status,sourceName,durationUs,errorCode,analysisKind,analysisProfile}]}`；analysisKind为temporal或frame_observations，analysisProfile为detailed/temporal/frame_observations，来自固定prompt配置。
- `/api/tasks?project=...&limit=100&offset=0[&run=...]` → material-tasks-v1，GET/HEAD，limit 1–200、offset 0–1000000；单项run不接受非零offset。包含project原请求表示、total/offset/limit/hasMore/ordering/snapshotOnly及tasks；页面每页20条。task包含runId/runStatus/phase/phaseLabel、sourceName/durationUs/sourceSha256/configHash/errorCode、图片／音频／事件／转录数量、原configuration、stages、progress、cost与continuationBlockers。phase为preparation_incomplete/media_prepared/analysis_incomplete/completed；progress分开统计requiredCompleted/requiredTotal与completedVisionWindows，media完成后提供plannedWindows/plannedUploadFrames/coverageFits。cost.scope=base_analysis，Decimal字符串记录knownCny、unknownReservationCny、committedCny/remainingCny；旧记录预留不完整时后三者为null，knownUnknownReservationCny只表示可识别的部分，billingConfirmed=false。精分析费用仍独立读取。requiresRetryConfirmation保留未提交远端调用的显式重试要求。接口不返回源绝对路径或nextCommand；nextAction仅为提示，不执行。只读单事务metadata快照不hash媒体、不恢复run、不构造Provider／账本或追加搜索。integrityCheck=not_requested、humanQualityGate=null；Host/Origin和仓库边界与既有GET一致。
- `/api/inspect?project=...&run=...&query=...&mode=hybrid&top=10` → 下面的视图；query为空只刷新时间轴，不执行搜索。检索模式 lexical/semantic/hybrid、top 1..100。
- `/api/media?project=...&run=...` → run已登记的原视频，GET/HEAD和单段HTTP Range。
- `/api/evidence?project=...&run=...&id=...` → 当前run已登记的图片或WAV，GET/HEAD。
- `/assets/app.js`、`/assets/style.css` → 固定静态资源；`/` → index.html。

项目目录和数据库真实路径都必须位于当前仓库。已注册原视频可保留在原本的本地路径。媒体只通过run/evidence身份映射，不接受任意文件路径。inspect生成的URL保留请求的project表示（例如仓库相对路径），前端核对项目/run身份后才加载。应用错误使用有效HTTP状态，JSON包含 `code,message,exitCode,runId`；请求/访问边界错误至少有code/message。检查/查询不调用远端API。

## 多素材离线准备接口

`POST /api/prepare-media-batch`严格接受新批次`{project,paths,profile,maxCostCny,timeoutSeconds}`或原批次`{project,resume,timeoutSeconds}`，202返回`media-preparation-job-v1`，包括jobId／project原请求表示／batchId（首次登记前可null）、status／live／cancellationRequested、最近已保存progress／result／error和UTC时间。paths为1–100个不同本地路径，网页相对路径以仓库为起点，不接受URL或UNC；目标是当前仓库artifacts真实子目录，不要求初次已有DB。profile仅frames／temporal／detailed，maxCostCny为有限正数Decimal字符串，timeoutSeconds为1–86400有限数。原批次须核对冻结输入／配置，不接受路径、方案或限额覆盖；首次DB创建前恢复暂拒绝（TD013）。

`GET /api/media-preparation?project=...&job=...`读取实际注册工作，错项目／job为404；`POST /api/cancel-media-preparation`严格`{project,job}`，请求协程取消，返回200不冒称已停止。单服务一次只一个活线程，冲突409；最多保留100注册任务。线程实际状态与磁盘state分开，关闭浏览器不取消工作，关闭服务请求取消并保留状态，无重启自动执行。

`GET /api/media-batches?project=...&limit=20&offset=0`返回`media-preparation-catalog-v1`、project／total／offset／limit／batches／activeJob；limit 1–100、offset 0–1000000。只读原批次文件，无法核对的目录保留readable=false／提示，不隐式执行。activeJob仅真实活线程；保存的处理中state不是live证明。POST沿用同源／单Content-Length／64KiB／去重字段限制。progress在CLI原状态成功保存之后通知，不改变锁、固定runId、媒体身份、账本或原CLI stderr（无回调时保持）。modelInvocations与newReservations为0；本地准备不调用模型、上传或分析。

页面生命周期／用户步骤见[准备指南](../references/media-preparation-workspace-guide.md)。准备结果和下载保持原`media-batch-result-v1`，只说明媒体已准备／等待另行分析，不证明F006质量。

## 已确认的内容分析续跑

`POST /api/analyze`只接受`{project,runId,confirmedMaxCny,consent:true}`。`consent`必须是JSON真值，`confirmedMaxCny`必须与该任务已保存的上限字符串完全一致。服务先只读核对任务：阶段为素材已保存或分析未完成、`nextAction`为analyze、没有continuationBlockers、不要求`--retry-uncertain`。通过后才在后台线程调用既有`analyze --resume`（`allow_reanalysis`为假），202返回`analysis-job-v1`。缺同意、上限不一致、任务还不能续跑或已完成，都不调用模型。同一项目同时只跑一个；再提交为409。视频路径取自已保存任务，请求体不能改路径、配置或上限。

`GET /api/analyze?project=&job=`读这一次任务；`GET /api/analyze?project=&run=`读该录像最近一次页面任务，没有则404。响应含status（queued/running/cancelling/finished/failed/cancelled）、live、cancellationRequested、result、error，以及当时的只读task快照（进度、覆盖缺口摘要）。`POST /api/analyze-cancel`严格`{project,job}`，请求取消正在跑的任务，200不表示已经停稳。关掉页面不自动取消，也不会在读取时自动开始。完成后由页面刷新`/api/runs`，已完成运行变为可检索。覆盖缺口仍只展示原因，不代选保留、补窗或暂缓。

`GET /api/asr-models`只读仓库里钉住的本机识别模型名称，并报告权重文件是否已经在磁盘上。不下载、不写模型目录。Studio用它配合既有`POST/GET /api/asr-words`和`POST /api/asr-words-cancel`；成功后才把这次结果的runId和resultHash填进逐词高亮，不从目录里挑最新文件。

## inspect 视图

保留已有 `artifact,runId,runStatus,timeline,candidates,abstentionReason,ordering`。

`analysisKind/analysisProfile`与runs同义。V5/V6为“细节动作（试验）”，v3/v4为“连续动作（试验）”，旧run为“画面观察”。初次打开优先Completed detailed，其次Completed temporal；显式选择或刷新保持所选run。标签表示管线身份，不表示F006通过。

- `media:{id,name,durationUs,sha256,videoUrl}`。
- timeline行保留 `eventId,startUs,endUs,startTimecode,endTimecode,observableFacts,evidenceIds`，新增 `mechanicTags`。
- candidate行保留 `rank,eventId,candidateId,startUs,endUs,startTimecode,endTimecode,observableFacts,evidenceIds,score,scoreKind`。
- timeline/candidate新增 `displayFacts`（旧别名中性投影）与 `uncertainty`（关联事件原值）；顶层 `factsProjectionVersion=legacy-frame-alias-neutral-v1`。界面显示/筛选用displayFacts，并独立展示待核对信息；observableFacts保留原值用于保存、身份校验，不把uncertainty作为肯定检索事实。
- `evidence:[{id,kind,startUs,endUs,url}]`，图片start=end，音频为源区间。
- `transcripts:[{startUs,endUs,text,uncertainty}]`。
- `stages:[{id,status,errorCode}]`。
- `cost:{knownCny,unknownAttempts,status}`；knownCny是已知部分的Decimal字符串，未知项单独计数，缺DeepSeek价格版本或unverified记录不得算零/已知金额，估价不是账单。
- `retrievalVersion`、`configHash`、`query`、`mode`，用于导出来源追踪。

2026-10-06版本选择：`/api/inspect`可选`detailProfile=v1|v2|v3|v4|v5`，API默认v1保持旧合同，页面默认v2并显式选择版本，未知值为400/input.detail_profile。顶层`detailRefinementProfile:{version:"actor-detail-inspection-v1",profile,settingsHash,schemaVersion,promptVersion,promptHash,provider,requestedModel}`使用固定RefinementSettings与所选独立身份：v1为冻结骨架、v2独立Provider、v3嵌套部件Provider。精确key缺失返回unverified，不借用其他版本；不接受任意路径、不扫描mtime、不自动解析自由查询约束。v3只有离线合同验证，没有新真实模型输出。

timeline/candidate行新增 `detailRefinement:{status:"unverified",availability,requestHash,detail}`。availability为 `missing`（该冻结key未发布结果）、`reused`（完整校验后复用）、`unsupported`（无视觉事件或旧数据缺合同兼容的版本/身份）、`run_incomplete`。非事件音频候选requestHash为null。detail缺失为null；复用时为actor-details-v1规范主体结构并增加计算出的unassignedEvidenceIds，保留镜头、主体、部件、observed/uncertain、原候选区间与支持源帧，不覆盖observableFacts或rank。没有typed QueryConstraint时status始终unverified，reused不等于full或人工认可。

读取先重验Completed timeline/source/evidence，再按计算出的requestHash检查不可变request、base prompt、schema、canonical payload/hash和来源；reused增加`payloadHash`供页面比对匹配内容。损坏/错身份/未知版本/越界路径或符号链接为明确409/refinement错误，不退成空详情；每JSON最多1MiB。缺侧车不建目录，刷新不写侧车、不预留预算、不实例化Provider。非空查询仍可追加原检索记录。`cost`继续表示base run账本，精分析费用由独立接口读取；只读复用不产生新推理费用。

## 明确条件与费用接口

`POST /api/match-project-details`接受JSON `{project,runs,profile,constraint,limit,offset,status,snapshot}`（所有字段必填；页面使用20／0／all／null作为首请求值），沿64KiB正文与本机Host／Origin／唯一字段边界。runs为1–100个不同Completed任务，同源SHA／media重复拒绝；profile显式v1–v5，constraint沿原query-v1正向AND。全部事件核验并核对准确已保存结果，再按status（all/full/partial/no_match/unverified）筛选分页；20,000事件或8MiB页超限明确拒绝，limit为1–50、offset为0–20,000、snapshot可为64位小写SHA。不写SQL／搜索／侧车、不调用模型或预算。

响应`project-detail-query-v1`绑定project、scopeId、snapshotId、constraintJson、refinementProfile；sources含run／media／sourceSHA／configHash／pipelineVersion／durationUs／eventCount。counts覆盖全部事件；results仅本页，保留来源、原eventId／区间／证据／显示事实和原match报告，order为source-run-time。totalEvents／totalSelected／offset／limit／hasNext明确分页；humanLabels／qualityGate为null，普通搜索／模型／付费／预留计数为0。snapshot涵盖全部核对报告，不限本页或当前筛选；旧snapshot不一致报input.project_detail_snapshot，请重新核对。新health能力`project-detail-query-v1`才启用页面入口，旧后台无此能力时保留旧流程。

`POST /api/draft-detail-query`仅接受JSON `{text}`，使用与match相同的本机Host/Origin、64KiB正文及唯一字段检查；text必须为字符串且不超过2048 Unicode code points。返回独立`actor-detail-query-draft-v1`：`originalText,status,spanOffsetUnit, constraint,spans,unparsed`，偏移单位为`unicode-code-point`，spans原文拼接严格等于originalText。ready表示有限正向同主体语法完全解析；未知文字为needs_review；否定、OR、多主体关系、时序或条件超限为unsupported且constraint=null，不将原句降级为肯定AND。纯Application解析不读取项目、数据库、文件或Provider；无预算/侧车写入。

页面生成后只填入可编辑条件，不自动匹配。未处理要求展示原文和原因，必须明确勾选仅核对当前条件后才能做子集匹配，结果继续显示原描述尚有未核对要求。任何草稿匹配均仅针对当前可编辑清单；编辑/生成/关闭/切run/profile取消旧响应，不按JavaScript UTF-16切分服务器片段。手动条件入口继续保留，自由检索候选不自动按草稿过滤。

`POST /api/match-details`仅接受JSON `{project,run,event,profile,constraint}`，constraint为query-v1显式正向AND清单，字段版本见detail-query.example.json；请求正文最多64KiB，拒绝重复字段、额外字段、非JSON、Transfer-Encoding或重复Content-Length。只接受本机Host/Origin，读取有界body后拒绝外部Origin，避免Windows未读正文导致TCPreset。Completed及event归属校验后，调用`match_refinement(save=False)`，缺结构返回unverified，损坏报错；不会保存match、预留预算或实例化Provider。

`inspect.detailQueryOptions`从冻结词表给出kind/value标签、query/schema/vocabulary版本和条件上限。页面弹窗允许显式AND/部件组，显示满足、缺失、不确定、冲突和支持帧；requestHash、payloadHash、run/event/profile须同时对应当前片段。编辑、关闭、切run/profile或刷新会取消迟到请求并清理旧显示。full仅指结构条件有共同支持，humanLabels/qualityGate仍null；自由检索结果不自动按typed约束过滤。

`GET /api/detail-cost-history?project=...&run=...`先只读确认run已登记（允许失败/进行中），再返回`detail-refinement-cost-history-v1`的summary、sharedCommitment、attempts、totalAttemptCount/attemptsTruncated。金额为Decimal字符串，已知估价与unknown预留分列；sharedCommitment只统计本项目全部run/budget精分析，基础分析与其他项目不包含。最多200条attempt展示/1MiB响应，摘要覆盖全部；planned丢ledger和result未settle仍保留unknown，legacy缺metadata为null。坏账本/路径报409，不创建目录/锁、不恢复/结算/发布、不返回原响应/提示词。页面只在点击费用入口后读取。

## 页面行为与导出

按原方案§12提供素材/视频/查询三个区域和下方时间轴。事件/候选可点击seek并播放到end自动暂停；证据图可查看源帧。文本全部用textContent等安全DOM API，不插入模型HTML。

2026-10-07左侧“查看素材任务”打开分页清单，显示保存阶段、原采样／模型配置、基础已知估价与未知预留、原上限和继续处理提示。“打开此任务”沿原run选择／空查询inspect路径核对并查看已有资料，不开始分析；非Completed任务仍禁用搜索。清单的running仅为保存状态，不表示进程活着。刷新、分页、关闭及切项目通过请求取消与版本／project／offset身份校验隔离迟到响应，失败显示未读取，不作成功空列表；所有保存文本用textContent。

查询结果按rank保留，时间轴按源时间；时间轴文本/标签筛选不更改候选排名。页面可选择片段，按 project+run 隔离，localStorage只保存选中候选，不写密钥。片段篮显示、保存和JSON/CSV统一按startUs、endUs、稳定身份升序，保留每片原rank/查询来源。切换run清空旧显示；同run重绘保留列表scrollTop，改变时间轴筛选回到列表开头。

选中片段时证据页显示主体详情未验证原因，复用结构可展开按镜头/主体/部件查看属性及支持帧，uncertain明确标待核对。所有模型描述用textContent；详情从当前检查视图读取，不写入localStorage篮子或schema1 JSON/CSV导出，旧篮子仍按rawfacts/区间/证据验证。点击、打开、刷新、搜索均不发精分析请求。

导出仅用户已选区间的JSON/CSV，不渲染MP4。JSON含schemaVersion=1、project/run/media身份、retrievalVersion、query/mode、selectedClips（微秒、timecode、原证据、事实、rank/score）。导出前重新匹配当前run的事件或候选，拒绝过期区间；不得把选中状态当人工有用度或humanLabels.confirmed。

2026-10-05导出仍schemaVersion=1，增加factsProjectionVersion；selectedClips.observableFacts仅在身份校验后复制为显示投影，增加uncertainty，CSV相应增加两列。localStorage和原数据库事实不重写，旧篮子恢复时重新从当前事件取得显示/不确定性；改写rawfacts冒充投影会被拒。技术evidenceIds仍完整保留。

普通CLI与benchmark的持久化search JSON同样带factsProjectionVersion、displayFacts、事件原uncertainty和清理后的displayUncertainty；run-demo表格使用投影并显示待核对列。原observableFacts和CandidateClip身份不改，uncertainty不加入正面索引，audio-only候选目前无事件不确定性映射。

## 已登记的人工描述反馈

2026-10-06，inspect 在有已校验 detail 的 refinement 行增加可选 `descriptionFeedback`；不存在项目内 `detail-description-feedback` 命名空间时为 null。固定只读文件为 `feedback.json` 与 `reports/<pilotReportSha256>.json`，普通有界文件，沿用侧车的链接/目录逃逸保护。命名空间已存在但文件缺失、损坏、重复或来源不一致时返回409/`detail_feedback.damaged`，不会无声当作没有反馈。

反馈 schema 为 `detail-pilot-human-feedback-v1`，仅接受 `actor-description` 和 `direct-project-user-feedback`。报告原始字节 SHA 必须正确，其 `actor-detail-pilot-report-v1` 候选记录还须与反馈的 case/run/event/request、已完成 attempt 的 request/payload 相同；报告 payload 文本的 SHA、run/event 和明确 shot/actor 目标也须一致。随后对当前 CandidateDetail 重新计算 payloadHash，只投影同一 request/payload 下的目标；更换结果或版本不继承旧反馈。读取不写反馈、模型结果、基础事件、排名或费用，没有网页写反馈接口。

返回 envelope 为 `actor-description-feedback-inspection-v1`，含 scope、status reviewed/unreviewed、runId/eventId/requestHash/refinementPayloadHash、pilotReportSha256、recordedOn、phase0QualityGate=null，和 reviews 的 caseId/shotId/actorId/verdict/scope/source/statement/recordedOn。未明确评判的主体仍为 unreviewed。页面在主体描述和条件匹配旁用普通文字显示确认/判错及原话；不覆盖原模型描述、不把描述反馈扩展成结构属性、动作或检索验收，也不修改 full/partial 等程序判断。旧审核报告与反馈以原始字节独立登记，仍不进Git。

## 连续实体精分析v4

显式detailProfile=v4读取新schema-v2身份和4096输出token设置；页面默认v2、inspect默认v1继续保留。reused详情为actor-details-v2，增加temporalScene（temporal-scene-v1）：注册evidence、实体classification/observations/parts、相邻帧transitions、owners、environment和notes。返回前完整校验scene与确定性shots投影一致；unknown实体或关系不得通过遗漏变成no_match。匹配结果使用actor-detail-matcher-v2，保存文件名也按此版本隔离。缺该精确key为unverified，不借用v2/v3或发送模型请求。页面提供分类、遮挡、持有、切镜依据与注册帧回看；不确定实体的属性明确待核对，所有文本用textContent。真实v4识别效果尚未验证，原模型结果和基础账本保持。

## Studio文字创作对话（main已实现）

`GET /api/creation/reasoning/config` 不接受query，返回 `available/provider/requestedModel`，不暴露Key。`available`表示启动进程有 `DEEPSEEK_API_KEY`，不保证账号可用或质量通过。改环境变量后需从配置它的终端重启新服务。

`POST /api/creation/reasoning` 使用JSON与现有同源保护；以下字段必须精确匹配，值均为非空字符串：

| action | 其余字段 | 行为 |
| --- | --- | --- |
| prepare | jobId, planId, instruction | 从已保存版本准备文字快照及报价，不调用模型 |
| execute | preparedHash, snapshotFingerprint, confirmedMaxCny | 金额为有限十进制字符串；显式确认后至多发送一次 |
| result | preparedHash | 读取既有结果，不重发 |
| validate | preparedHash, jobId, planId, expectedParentReceiptSha256 | 重检父身份与修订约束，返回最小clips，不保存版本 |

prepare返回准备身份、请求身份、实际 `payloadPreview={system,user}` 和费用上限；没有路径或媒体。execute返回completed/failed/cancelled等状态、提案或澄清、实际调用metadata与billing。未知费用保留reservedCny；不把缺usage写成零。已成功请求可恢复结果，失败/中断/未知不自动重试；新一次发送须重新准备并明确确认。validate后的clips经既有修订API保存，不能把前端预览当已保存。

新COMPLETED Provider返回在应用验证前，先以不可覆盖receipt保存本机`attempt/provider-output/output.json`（creation-reasoning-provider-output-v1、preparedHash、output），结果附`providerOutputSha256`。读取引用须核文件hash/schema/身份，不接受损坏材料；旧无引用结果兼容。应用异常只增加受控`failureStage`（provider/persist_output/validate_proposal/compile_plan），不返回异常文本或未验证原文；保存失败保留调用metadata与账本并停止采用。无最终result的已存输出仅可经Python `read_provider_output`离线检查，不自动恢复成功或重发；HTTP不新增原始输出入口。见[TD026合同](../exec-plans/sprint-paid-output-evidence.md)。

工作分支对含已保存独立图层的新prepare使用 `creation-reasoning-overlays-prompt-v1` / `creation-reasoning-overlays-v1` 配对。新snapshot显式绑定Chain的overlays及去重公开资产，模型只得到图层id/文字/几何/输出帧/尺寸。旧prepared严格按原持久版本重建请求，恢复不会升级或重发。无图层仍用旧协议。

新response在原字段外精确增加`overlayEdit`：kind为`overlay_edit_proposal`时该值为`{overlayId,endFrame,fadeOutFrames}`，仅修改一个已有图层的结束/淡出，clips/questions为空且citations只列该图层；其他kind须为null。不接受新资产、路径、回执或修改源logo。validate重检父身份、asset绑定和实际输出帧，返回可信clips及完整`overlays={schemaVersion,items}`；图层预览不落盘，明确应用后再走已有revision保存。v4候选manifest、音频和其他图层继承。

### 动态策划（main已实现，模型质量待验）

接口增加 `prepare_plan {jobId}` 与 `adopt_plan {preparedHash}`，其余execute/result复用上述机制。准备读取已完成plan任务的原始需求和候选篮子；结果 `planPreview={fps,plans}` 展示顺序、时长和素材不足，去除sourcePath。采用生成普通plan job，不再调用模型，重复采用复用同任务；注册和执行都核对原需求/源身份。Studio接入及完整verify已通过（2026-11-07：4874通过/7跳过）；模型调用均fake，真实AI创作质量尚未验收。

本机知识接入保持原 action/确认协议。prepare 响应新增 `knowledge`，命中时实际请求使用 `plan-snapshot-v2` / `plan-proposal-v2` 及匹配 prompt；无资料保持 v1。资料最多三条，每条400字连续原文，含 entryId/title/source/createdAt。v2 每个 plan 的 `knowledgeUses` 为 `{entryId,structureQuote}` 数组；未知ID、重复对、非该策划结构原文的 quote 拒绝。预览/保存结果由编译层补可信资料原文与出处。quote后恢复使用冻结 request.user，不重查知识库；旧v1 prepared记录继续可读。技术验收与未验边界见[知识合同](../exec-plans/sprint-game-knowledge.md)。

## 本机知识版本对比

`GET /api/knowledge?before=<entryId>&after=<entryId>`与旧`game/q`搜索、`entryId`历史查询分开匹配。仅两个条目均存在且game按既有casefold规则相同时接受，否则400。返回`{schemaVersion:"game-knowledge-comparison-v1",before,after,sameText,rows}`，两侧为完整原记录附可信citation；rows按原文顺序含`{kind:"equal"|"removed"|"added",text}`，text保留原行结束符。对比方向由参数决定，正文相同不代表出处相同。只读标准库行对照，不写知识/费用/任务，不调用模型。见[版本对比合同](../exec-plans/sprint-knowledge-version-compare.md)。

## Studio派生源时钟与音频模块

工作区health新增`runtimeIdentity={version:"workspace-runtime-v1",packageRoot,sha256}`：包根和源码摘要在create_server启动时固定，后续磁盘JS/Py变更不会让旧进程的health假装更新。启动器在mutex内独立计算预期，保留原application/apiVersion/PID/repository及owned-helper检查，并比较实际包目录/摘要。旧服务缺字段或身份不匹配时不复用、不停止，提示改用空闲`-Port`。这是本机源码兼容性检查，不是签名或原子部署。

`/api/runs`各run与`/api/inspect`的media现在提供派生`sourceClock`（browser-source-clock-v1或null）；它不修改原run/evidence身份。实际映射按共享source-clock.js校准，未知不承诺精确片段寻址。已校准video_late选段仍在canonical终点停播。

静态`/assets/studio/audio-preview-graph.js`与`audio-ducking-processor.js`由同源路由提供，AudioWorklet在本地浏览器运行，不调用云端、不新增付费API。依赖浏览器AudioContext/AudioWorklet与用户播放手势；不可用时明确提示，仍可保存/导出。

## 定时叠加资产（main技术已接，未完整交付P028）

`POST /api/creation/overlay-assets` 只接受 `{"kind":"text","text":"标题"}` 或 `{"kind":"image","fileName":"logo.png","dataBase64":"..."}`，不接受query/路径/额外字段。PNG原字节≤8MiB，HTTP JSON上限11MiB，预校验尺寸/像素预算后实际解码；拒绝APNG。返回assetId/assetReceiptSha256/kind/width/height/imageUrl，text资产另带原text。固定字体透明PNG由本机FFmpeg生成，无云调用。

GET imageUrl为 `/api/creation/overlay-assets/<id>/image?receipt=<sha>`，只允许receipt query；核验回执与PNG后沿用回执spriteSha256按image/png同源范围服务，读取前更换字节会拒绝。原图片/文字sprite永久存artifacts/overlay-assets，不按cache清理；客户端不可把asset receipt用于不同kind/text。

工作分支的revision请求可额外携带`overlays={schemaVersion:"creation-overlays-v1",items:[...]}`：省略继承、空items清除。保存及读回逐层核对assetId/assetReceiptSha256/kind/text和解码预算，按实际输出frames检查endFrame；剪短越界明确拒绝，不自动截断。editor有非空图层时返回overlays和overlayAssets（公开图片URL/尺寸，无本地路径）；旧无图层版本响应保持。旧EDL/v4 candidate manifest不改，overlays只进已受whole-file hash保护的revision metadata。渲染按整数输出帧及RGB几何合成图片，位于safe-area之后、字幕/角标/水印之前，PNG输入追加在全部音乐/旁白输入后；渲染前后重验资产，render回执绑定完整overlays快照。

Studio检查器的“叠加”页支持登记文字/PNG、调整开始结束/淡入淡出秒（换算输出整数帧）、位置/宽度百分比及图层顺序。修改后“保存版本”保存完整快照，删除最后一层显式清除；撤销恢复当前已保存版本。文字修改需“更新文字”生成对应sprite。画布随导出横竖屏尺寸适配，预览与导出复用同一透明sprite；图层按列表从底到顶、`[startFrame,endFrame)`显示。已有录像中烘焙的logo不能当作独立图层修改。越界或淡化时长非法会显示原因并禁用保存/导出，登记未完成时亦禁用。Studio接入仍在工作分支验证，整批全量/最终审查前不计交付。

## Studio AI候选换镜头与插入

已采用的原始AI短方案可经reasoning提交`{action:"complete_plan_duration",jobId,planId}`。目标时长从可信brief读取，不接受客户端指定新来源/时长；返回普通plan任务的jobId/kind/status。派生request绑定完整父请求、父job/plan和回执SHA，保存及重开重建对照；原方案/模型结果不改。响应同普通plan，可直接进入后续revision/render。此动作不经过模型execute或费用账本；素材不足保留frameGap，模板/递归补时拒绝。见[补时合同](../exec-plans/sprint-ai-plan-duration.md)。

换镜头入口仍为reasoning的`prepare_replacement`，新请求使用`creation-replacement-v2`结果：`{schemaVersion,kind,selections:[{target,candidate}],message}`，S/C均为冻结别名，kind保持replacement/clarification/unsupported。新prompt-v3提示重复区间关系；旧v1/v2已准备请求按原消息/hash恢复。validate一次返回完整clips和多条replacements，复用原revision保存、草稿恢复接口；整组应用与撤销。参见[多镜头合同](../exec-plans/sprint-ai-multi-replacement.md)。

AI插入沿用`POST /api/creation/reasoning`：`action=prepare_insertion`携带jobId/planId/instruction，随后按原预算发送、result只读恢复及validate步骤。返回独立`insertion`结果；可信投影含clips/bounds/insertions/candidateManifestSha256等修订字段。单条insertions为`{afterClipId,candidateId,startUs,endUs,newClipId}`，新ID由服务端根据父回执和候选范围生成，不接受模型源路径。保存调用原`POST /api/creation/revisions`，v5后继普通编辑传insertions空数组；草稿恢复同样条件传入该字段。旧请求省略insertions保持旧合同。参见[插入合同](../exec-plans/sprint-ai-clip-insertion.md)。

## Studio 草稿字幕预览

`POST /api/creation/subtitle-preview` 的body必填`projectId,parentJobId,planId,expectedParentReceiptSha256,clips,subtitleMode`；可选`subtitleOverrides,candidateManifestSha256,replacements,insertions`，其余body字段拒绝。clips沿既有修订格式，v4替换须携带匹配manifest及replacements；v5插入或其后继还须带insertions（普通后继为空数组）。模式为`none|sidecar|burn`，返回`{mode,cues:[{startUs,endUs,text,lifted}]}`，时间为成片半开微秒区间。

请求核父链、项目、方案、回执及替换身份，复用修订校验与实际导出的转录选择。sidecar按SRT毫秒向下取整，burn再按ASS百分秒分段，重叠时早镜头抬高；字幕安全字符与导出一致。只返回内存结果，不创建任务/修订或写转录/账本；旁白依赖也采用无恢复只读校验，非completed直接拒绝。没有转录则自动字幕为空，none返回空cue。Studio按有效草稿防抖查询并在换项目/父版本/模式时立即隐旧cue，不在播放、拖动或选镜头时发新请求。内容/时机可预览，字体排版以导出为准。

## Studio 发布版本的平台包任务

持久批量入口：`POST /api/creation/package-batches` 严格body为`{requestId,projectId,publicationJobId,expectedPublicationReceiptSha256,profiles}`，1–4个不同平台，完整profile冻结。`GET`同路径严格query为projectId/publicationJobId，返回`{batches,errors}`；单批`GET /api/creation/package-batches/{batchId}?projectId=…`。`POST /{batchId}/resume`或`/cancel`仅body`{projectId}`。写操作返回batch快照（batchId/status/items，含profile/jobId/status/attempt/history/error）；相同requestId/内容返回同批，内容冲突拒绝。取消仅停止后续提交，当前包继续收尾。重启后需显式resume；中断子任务保留旧ID并新建attempt，成功包不重建，普通失败不自动重试。沿原单包权限与结果校验，既有API保持。见[持久队列合同](../exec-plans/sprint-package-batches.md)。

`GET /api/creation/jobs/{publicationId}/packages?projectId=…` 返回`{publicationJobId,publicationReceiptSha256,jobs}`。每行含`jobId,status,createdAt,updatedAt,error,parentJobId,parentReceiptSha256,profile,platform`，保留旧失败/中断尝试，不受项目任务目录最近100条截断。核父项目、publication/render完成状态、原request规范摘要与receipt整文件hash；列表不hash所有完成视频，详情/下载继续完整产物核验。匹配未终结任务沿既有get恢复中断；不新提交任务或转码。

Studio批量沿既有单包POST逐项submit/settle，相同profile已完成则保留，运行中先等待；刷新仅恢复已提交任务。作用域绑定项目/pub/回执/profile；scoped package发送前把请求身份放入sessionStorage，网络结果不明及刷新复用原requestId。仅该意图绑定job已确认failed/interrupted才允许新意图；旧失败行不证明新发送已终结。存储不可用提交前报intent.storage，默认unscoped接口兼容。每次提交仍走原OS锁、幂等和套餐权限，不自动更换套餐或发布。

## Studio AI旁白与本机剪辑草稿恢复

`POST /api/creation/reasoning`新增精确body`{action:"prepare_narration",jobId,planId}`。准备已保存版本的纯文字快照，沿用`execute_budget`/显式超额`execute`及`result`。有效结果为`purpose:"narration"`与兼容`creation-narration-script-v1`的`script`，有逐句镜头引文、冻结知识出处及字数预算；调用没有观看画面。Studio先预览，用户点“填入旁白稿”才采用。无模型、超预算或输出不合规可用离线模板，丢响应只读恢复，不自动重付。

`POST /api/creation/draft-restore-preview`严格接受`projectId,parentJobId,planId,expectedParentReceiptSha256,clips,subtitleOverrides,audioMix,narration`八字段。clips用既有修订白名单；旁白/曲目仅以ID及期望回执引用，`narration:null`表示移除。服务端按已核父链和恢复后输出帧验证镜头、字幕、混音、继承图层与真实音频适配；父v4的manifest由可信父链取得，不接受新替换。返回`{subtitleOverrides,audioMix,narration,narrationAsset}`，素材URL由服务端生成。校验失败拒绝整份投影，不写任务、回执、音频、账本或转录。浏览器仅显式恢复v2调用，失败保留现场和原快照；v1沿原镜头恢复路径，不自动迁写。

## Studio专业时间线与XMEML旁白

沿用`GET /api/creation/jobs/{jobId}/timeline?planId=…&format=fcpxml|otio|xmeml&size=1280x720`及原套餐门禁。时间线GET以只读父链/旁白资产验证，不触发任务恢复、合成或新媒体。XMEML额外引用已保存旁白WAV，写独立音轨及真实采样率/位深/声道，按start_frame与ceil(sample_count*fps/sample_rate)确定输出范围；无旁白保持原字节。此为独立干声交接，不表示已映射混音/闪避/淡化或BGM。Studio只下载保存基线，拒未保存草稿/助手预览/忙碌；先处理HTTP错误，成功才保存明确文件名，身份变化拒迟到下载。真实编辑器导入仍待验证。
