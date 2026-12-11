---
name: android-to-harmony-feature-rollout
description: Use when migrating an existing Android feature or delivering a concurrent requirement to HarmonyOS from Android MRs, requirements and designs, including missing Harmony prerequisites. Also use for integration with the persistent Migration Harness. For business migration, bind Git/CodeGraph evidence, resolve conflicts, implement reachable paths, run the exact build, resume interrupted work, and report only verified capability. For tool integration, expose the versioned contract without starting a migration run. Do not use for Harmony-only bug fixes, branch reviews, or isolated one-file parity edits.
---

# Android 到 HarmonyOS 大功能分阶段迁移

把 Android 的完整业务分支迁到 HarmonyOS，并把能力缺口做成可恢复的分阶段实现。以“证据链”和“回滚链”为两条主线：每个迁移判断都能回到 Android 代码、录屏、接口或产品规则；每个高风险功能都有一个总开关、稳定降级和恢复路径。

Migration Harness 是共用的规则、模板与引擎；每个功能只创建自己的 run 档案，不复制引擎。维护、安装、
升级或发现同名副本时读取 [references/single-source.md](references/single-source.md)。
完整迁移在查证与方案阶段读取 [references/execution-preflight.md](references/execution-preflight.md)：
集中盘点设备、登录权限、数据、网络服务、构建签名、资源与验收条件；复用已有授权，提前约定真实
操作和 mock 边界。疑难交互、源码/运行冲突或多次无进展时，主动对已连接 Android 取证对照。
当前 `unified-harness-v2` 使用 quality contract 1；主脚本与 review/execution/visual provenance 三个
模块、runtime、delivery、acceptance、device 和 preflight 模块组成同一引擎。
protocol 1 保持 26 个命令和 12 个阶段；
存量使用 schema 3，同期需求使用 schema 4 与 feature_delivery 质量扩展。引擎升级不改历史 run，
旧收据需按新鲜度重新验证，不能替换记录的脚本或 `engine_files` 哈希。
维护版可显式兼容已审计的旧四模块完整指纹；未知指纹仍判 stale。工具说明变化本身不要求重构建，
兼容校验也不豁免原源码、包、日志、截图和执行证据的新鲜度。

## 共建与工具接入模式

用户要求评估、设计或联调外部迁移工具与 Harness 时，读取
[references/co-build-interface.md](references/co-build-interface.md)，执行 `capabilities` 获取机器合同。该模式
不路由业务项目、不执行 `start`、不修改 Android/Harmony 业务代码；只有用户另行指定试点功能时才转入
下面的业务迁移模式。实现外部执行器时还要读取
[references/adapter-spi.md](references/adapter-spi.md)，使用哈希绑定的 descriptor、标准 request/receipt 和
operation ID，不直接让外部工具提升 Harness 阶段。
接入 HomeTrans 时额外读取 [references/hometrans-adapter.md](references/hometrans-adapter.md)，使用
`adapter-capabilities / run-adapter`；它是同一引擎的可选执行器，不是另一套 Harness，也不默认启动。

## 同期需求接入

用户用 Android MR、需求文档与设计稿同步本次需求时，读取
[references/feature-delivery.md](references/feature-delivery.md)，采用同一引擎的 `feature_delivery`。
先查明完整 Android 行为及 Harmony 必要前置能力，将历史缺口与本次变化一起纳入原范围确认；
完整设计可直接成为 UI 基准。该文明确替换下文存量流程的 Android 帧、五角色渲染链与必需 HTML 原型要求，
其余项目路由、Scope 决定、真实构建、可达性、设备、功能和交付门禁共用，不增加阶段或审批轮次。
资料修订使用原 `record-context` 的版本化入口归档旧证据并恢复同一 run；具体参数由该文与 capabilities 定义。

## 业务迁移前置

以下要求只在盘点、实现或端到端的业务迁移模式执行。本 Skill 是 `android-to-harmony` 的增量流程；
先执行基础 Skill 的目标项目路由、项目 Profile、ArkTS/MVVM 门禁和真实构建要求，本 Skill 不替代这些
基础约束。

目标仓库已配置迁移 Profile 时，确认基础
`android-to-harmony` Skill 已路由并读取其唯一项目 Profile；本 Skill 不复制项目事实。实现或端到端
模式还要读取 [references/execution-quality-gates.md](references/execution-quality-gates.md)，在修改代码前
建立其中的基线、矛盾表和可达链。

## 先确定运行模式

根据用户动词选择唯一模式：

- **盘点**：用户只要求梳理、需求、方案或验收材料。只读分析，不修改业务代码。
- **实现**：用户要求修改、接入、同步或执行。先复核已有材料，然后修改代码并验证。
- **端到端**：用户同时要求材料和实现。完整执行本流程。

用户明确指定输出或范围时，以用户要求为准。优化 Harness 本身仍属于工具工作，不启动业务迁移。
收到用户提供的迁移资料后，先读取
[references/evidence-first-discovery.md](references/evidence-first-discovery.md)：在当前任务核查源码与
效果，展示查证结果和建议，交人工审核后再继续。资料输入方式、必填项和启动合同保持不变。
同时读取 [references/review-package-contract.md](references/review-package-contract.md)，由 Agent
用既有 `record-evidence/record-parity` 维护结构化审核包。`pending` 可保存但不进入 evidence_ready；
人工只需审业务决定，不填写机器 JSON。仅确认事实与批准 Scope、批准 UI 是不同决定。
用户本轮只要求资料查证、展示事实或纠正理解时，完成查证页和剩余缺口即可按当前可证明阶段交付，
即使仍是 `context_ready`、coverage/review_package 为 pending；不把取得 Scope 批准作为本轮完成条件。
无运行图就保留缺帧事实，不制造 frame 或请求额外审批来凑阶段。只有用户要求完整范围审定交付时，
分析模式的完成目标才是 `scope_approved`。

## 启动或恢复 Harness

确定模式并完成基础 Skill 的项目路由后，读取
[references/harness-runtime.md](references/harness-runtime.md)。Harmony 根目录存在 `fxwiki/` 时，在
`start` 之前还必须读取 [references/fxwiki-integration.md](references/fxwiki-integration.md)（解析
wikiRoot、catalog、`capability`、code_map 规范），并按需传入 `--fxwiki-capability` 与
`--fxwiki-package-relpath` 生成 `fxwiki-bridge.json`。Android 查证顺序见
[references/fxwiki-android-discovery.md](references/fxwiki-android-discovery.md)。落档 code_map 时若 catalog 与本功能均无 Android code_map，须按
[references/fxwiki-greenfield-package.md](references/fxwiki-greenfield-package.md) 新建 feature package 并补 **双端** code_map。先查找当前功能已有的 Harness 目录：

- 已有 `manifest.json` 时执行 `resume`，沿用同一个 run id、Git 基线、证据账本和决策；不要从头扫描或
  重复落代码。
- 没有时执行 `start`，在 CodeGraph、源码盘点或代码修改之前固定 Android/Harmony Git 快照、比较
  基线、入口、目标、Profile 和运行模式。
- 只读审计且用户未要求持久材料时，可把 run 放在任务临时目录；材料或实现任务放到目标工程约定的
  `docs/migration-cases/<feature-id>/harness` 或用户指定目录。

开始实现或恢复设备调试时，先按 [设备准备](references/execution-preflight.md#鸿蒙调试设备准备)
对选定鸿蒙手机执行 `runtime --action device-prepare`，将息屏时间临时设为两小时并回读确认。
专门的自动息屏/锁屏验收使用 `screen_timeout_policy=preserve`，按该场景设置真实条件。

`capabilities / start / resume / record-* / adapter-* / run-adapter / review-ui / run-build / capture-screen /
compare-visual / review-visual / status / verify / finalize` 是 Harness 的外部接口。五个 JSON 产物是本次功能唯一的机器可读
迁移档案；Markdown 需求、方案和报告从这些事实同步。每完成一次证据、范围、实现、可达性或构建
更新，就运行 `status --quick` 查看派生进度；判断当前 Gate 用严格 `resume/verify`，结合逐项计划选择当前可执行的 `next` 行动继续。`verify --minimum build_passed` 只做中间构建检查；
完整功能交付必须执行 `finalize` 并得到 `delivery_ready`。失败时如实报告当前阶段和阻断，不能手工提升
状态。
`status/resume` 同时展示查证页、可复用/失效项和按变更文件映射 Acceptance 的重测建议。沿用原 run_id，
未知影响保守回归全部 required 项；缺 fixture 记阻塞，不自造 PASS，也不自动新建业务 run。
验收、恢复中断或用户反馈“太久、反复测试、怎么停了”时，读取
[references/acceptance-continuation.md](references/acceptance-continuation.md) 和
[references/acceptance-execution.md](references/acceptance-execution.md)。先复用有效证据，再处理
`recovery_plan` 的逐项建议；`continuation.can_end_turn=false` 时继续可执行工作，不把进度汇报作为
最终答复。只有当前请求完成、用户明确暂停或确实需要用户/外部输入时才结束；工具技术错误先自行修复。
`status/resume` 只读，不会后台运行或自行唤醒已经结束的对话。
一项验收失败或缺条件时，先执行已授权且前置条件满足的独立项；只暂停该项及真实依赖项。
失败记录保留，条件和策略未变时不反复重跑同项；处理完可执行项再诊断修复。共享登录、安装包或设备
状态失效时先恢复受影响的共同前提。这个流程由核心直接判定，不要求绑定宿主任务 ID。
构建超时、实时进度与中断恢复见 [references/runtime-reliability.md](references/runtime-reliability.md)。
普通 `status/resume/verify/finalize` 同时核对未决操作和 run 的暂停/等待状态；按明确的 run 路径恢复。
维护与局部分析任务按当前请求结束。

与外部迁移工具、华为工具链或联合平台讨论接入时，读取
[references/co-build-interface.md](references/co-build-interface.md)。先执行 `capabilities` 完成协议握手，
再按现有动作和五份档案接入；外部工具的“成功”只作为候选结果，最终阶段仍由 Harness 重算。

## 八道执行门禁

1. **语义门禁**：区分用户的硬性约束、业务目标、举例/猜测和待验证问题。“比如禁止送礼”表示调查方向，不自动等于“隐藏礼物”。
2. **基线门禁**：记录当前分支、HEAD、合理基线、工作树和相关历史分支。只以目标分支实际 diff 为交付事实；另一个分支做过的代码不算当前实现。
3. **证据门禁**：禁止和保留都需要直接证据。源码、协议与可复现录屏冲突时建立矛盾项，查到能解释差异的开关、状态或产品规则后再编码。
4. **原型门禁**：Scope 先锁定 canonical `ui_scope` 状态清单；有用户可见 UI 时，再恢复 Android UI 五角色证据链、Layout Spec、每个状态的 HTML、原型渲染图、Android 基线和视觉区域，精确覆盖清单后展示给人明确批准并保存批准证据；这是编码许可，不是实现验收。未经批准不得修改 ArkUI 页面代码。
5. **可达门禁**：每项能力都要贯通“用户入口 → 条件/策略 → 数据/API → 协调层 → SDK/动作 → 结果/失败态”。只有方法、常量或 DTO 而无调用方时，状态只能是“骨架”。
6. **实现视觉门禁**：编码后由 Harness `compare-visual` 逐状态计算 Android→Harmony、原型→Harmony 两组全图与 ROI 结果；把三张图和报告展示给人工后才能 `review-visual`。原型批准不等于实现后视觉通过。自动通过用 `approved`；已获真实人工接受的具体视觉差异用 `accepted_with_differences`，保留原始失败或 unresolved。缺证据、未获接受或人工拒绝仍为 `needs_rework`。
7. **交付物门禁**：固定四份核心 Markdown 必须声明精确 Feature ID、角色标题、Acceptance ID 与实际 Gate/用例结果，且哈希新鲜；文件存在但内容不匹配或最终答复未逐一链接，仍视为未交付。
8. **声明门禁**：严格区分“已编码、路径可达、构建通过、设备冒烟、视觉对齐、功能对齐、交付就绪”。只有 `delivery_ready` 才能声明迁移完成、可交付或 Android 等价。

## 步骤 1：建立事实与分支基线

1. 记录用户提供的 Android 源项目、Harmony 目标项目、功能入口、中心判断条件、录屏/设计稿、
   测试房间或账号，按原有输入流程核查；资料中的假设与未知项先由 Agent 查证，不直接退回给用户解释。
2. 在目标仓库记录 `git status`、当前分支、HEAD、用户期望基线和 `merge-base`；检查声称“已做”的提交或历史分支是否真是当前 HEAD 祖先，并审查 `base...HEAD` 的实际变更。
3. 把用户输入标记为：**硬性约束**、**业务目标**、**举例/假设**、**待确认问题**。硬性约束直接执行；举例/假设进入证据矩阵，不直接写成策略。
4. 已知中心判断类或静态缓存时反查引用；未知时从功能文案、资源 ID、接口、路由或候选文件找到锚点，
   再追踪入口、页面、接口、播放器、Socket、路由、权限、礼物/支付、资源和埋点。CodeGraph 的顺序、
   预算与本地复核仍遵循基础 `android-to-harmony/references/android-codegraph.md`。
5. 在 Harmony 中找到对应页面和依赖，读取真实 HAR/SDK 声明或源码，确认能力是否存在。方法名相似不等于能力可用。
6. 对录屏逐状态比对：入口、默认态、加载态、成功态、空态、错误态、权限态、付费回流、切换态、退出与重进。录屏中成功打开或执行过的动作，是“存在”的直接证据。
7. 给每项结论标注证据等级：
   - **已确认**：代码、接口定义、资源或可复现录屏直接证明。
   - **推断**：多份证据一致但没有唯一权威定义。
   - **待确认**：产品语义、服务端配置、账号权限或缺失依赖无法在本地闭环。

完成标准：已查结论可回到实际分支和证据，冲突与未知项附已查范围、结果和剩余缺口；在当前任务展示
一页查证结果，不用举例或技术缺口替代业务规则。仅资料查证/事实审核请求可在当前可证阶段结束本轮，
缺运行图或未完成 coverage 时如实保持 pending；无需为交付查证结果取得 Scope 批准。继续完整范围
审定时才补齐至 `evidence_ready`，再按步骤 2 请求该范围所需的明确决定。批准前不进入业务实现或
后续执行阶段。

需要系统化盘点时，读取 [references/evidence-and-docs.md](references/evidence-and-docs.md)。

## 步骤 2：锁定首期边界

把功能分为四类：

| 分类 | 处理方式 |
| --- | --- |
| 必须等价 | 首期完整迁移，并覆盖正常与失败路径 |
| 可以降级 | 使用 Harmony 当前稳定能力，保留未来恢复接缝 |
| 必须禁止（需直接证据） | Android 源码、协议、可复现录屏或产品规则明确禁止时，UI 不展示且动作入口再次拦截 |
| 明确延期 | 写入缺口、负责人、所需方法和放开条件 |

默认迁移原则：

- 普通业务路径保持原行为，新增逻辑只在中心判断命中时生效。
- 未知类型沿用原“不支持”策略；不能因为新增一种类型就放行全部非零或未知类型。
- 复杂功能只设置一个远程总开关。除非用户明确要求，不拆小功能开关。
- 总开关默认值、开启值、关闭值和关闭后的行为全部写清。大功能默认开启仅在用户明确采用该策略时使用。
- 先按可观察行为拆分复合能力。例如礼物至少拆为入口、打开面板、选择对象、选择礼物、发送扣费、ACK、连送和特效；付费至少拆为入口、鉴权、打开收银台、可信成功回调和恢复。
- “没有验收到最终成功”只能把对应末端行为标为待确认，不能反向推导入口或前置行为必须禁止。录屏已证明可见/可打开的入口，不得因 Harmony 后段依赖未闭环而机械隐藏。
- Harmony 当前缺少依赖时，分别判断前置行为能否真实工作：能工作则保留并在能力边界降级；点击后必然失败且无可用前置价值时，才按证据和产品规则隐藏或禁用。
- 服务端开关、用户身份、房间玩法和当前状态可能解释录屏差异；找到条件前，把“这次没出现”标成观察结果，不写成永久隐藏规则。

完成标准：形成可执行的首期矩阵，普通路径、目标路径、开关关闭路径和未知路径都有唯一结果；范围依据已记录，Harness 达到 `scope_approved`。
在本任务展示当前审核包后，Scope 批准绑定其 digest、items/Acceptance/ui_scope 和人工原文文件；
推荐、事实确认或沉默不批准 Scope。补无关调查笔记、fixture 就绪状态或实现文件哈希不重开业务批准。

范围批准同时锁定 `parity-matrix.json.ui_scope`。有 UI 时使用 `status=required` 并列出 Android 证据恢复的
canonical state inventory；每个状态绑定稳定 ID、Android 帧时间戳、账号/房间、主题、Evidence ID、
Acceptance ID 和 required ROI ID。直播迁移不得只写“默认态”：Android 已证明的直播态、节目单、切换中、
切换成功/失败、加载/空/错误等状态必须逐一纳入；没有证据支持的状态不猜测。确实无 UI 时使用
`status=not_applicable`、完整依据和空 states。UI Review、实现后视觉和验收必须精确覆盖该清单，不能后补、
漏项或合并状态。

每个 UI state 的 `evidence_ids` 至少有一项真正绑定 `recording_frame` 或 `screenshot` source：可解码的
PNG/JPEG 位于 `artifact_root`，source 记录包含 locator、绝对 path、SHA-256、相同 state_id 和相同
Android timestamp。只写 Evidence ID、视频文件名或文字描述不能锁定状态。Android 源码 locator 使用
`#Lx-Ly` 或 `:x-y` 时，行号必须真实落在当前文件范围内。
每个状态还要声明组件 bounds、source_locator、关键断言及 ROI 对应关系；规则见
[references/visual-provenance-contract.md](references/visual-provenance-contract.md)。不能把关键标题、图标
或列表的 ROI 缩成一个空白小块。业务行为拆为唯一的 `parity.scenarios` 原子场景，按
[references/execution-evidence-contract.md](references/execution-evidence-contract.md) 关联动作、断言与 fixture。

## 步骤 3：生成迁移材料

端到端模式先生成材料，再改代码；已有材料则核对差异并增量更新。固定四份核心材料是：

1. `迁移范围.md`：Android 功能树、Harmony 现状、首期边界和阻断点。
2. `鸿蒙迁移需求说明.md`：业务规则、状态、参数、优先级、非目标和完成标志。
3. `鸿蒙技术方案.md`：包含技术可行性核查、模块职责、数据流、策略、状态机、降级、灰度和构建方案。
4. `迁移验收用例.md`：包含用例设计、逐条执行状态、实际证据和总体准入结论。

有用户可见 UI 时，额外生成 `ui/LAYOUT_SPEC.md`、关键状态原型、`ui/NOTES.md` 和 `ui/REVIEW.md`；
具体证据优先级、`hmos-design-visual-mobile` 调用约束与审核收据见
[references/ui-spec-and-visual-review.md](references/ui-spec-and-visual-review.md)。

原有执行纪律、改动范围、Android 行为与 UI 交互合同见
[references/execution-contracts.md](references/execution-contracts.md)。按 `start` 模板填写、按 `status`
结果续行；合并安装不会替旧任务补写产品决定或追认审批。

只有用户明确要求时才额外生成“技术可行性核查清单”附录；它不替代四份核心材料，也不计入
`finalize` 的四文档收据。

每份材料都写明 Android 证据路径、Harmony 目标路径、已确认/推断/待确认项。播放器和外部能力缺口必须进入技术方案和验收用例，不能只留在代码注释里。
四份正文都写 `Feature ID: <manifest.feature_id>`；需求说明列出全部非延期 Acceptance ID，验收报告
按 ID 以及 build/device/visual/functional 四个 Gate 写实际状态。

完成标准：材料之间术语、房型/类型值、开关、参数、首期边界和延期项一致；每个需求至少对应一个实现落点和一个验收点。

## 步骤 3A：UI 规格、原型与人工批准

功能含页面、弹窗、半屏或可见状态变化时，在修改 ArkUI 前读取
[references/ui-spec-and-visual-review.md](references/ui-spec-and-visual-review.md)：

1. 从版本匹配的设计稿、Android 运行截图/录屏和完整渲染链恢复 `LAYOUT_SPEC.md`：至少追到
   Activity/Fragment/Controller → XML/ViewBinding/Compose/自定义 View → Adapter/ViewHolder/实际渲染方法
   → drawable/dimen/color/string/style/font/asset。每类绑定 Android 仓库内真实文件、SHA-256 和 Evidence
   ID；没有独立 Adapter 时指向真正承担渲染的方法文件，不能用不可核验的 `N/A` 占位。
2. 五个 Harness 角色必须齐全：`controller / layout / renderer / resources_drawable / resources_values`；
   每个角色都绑定本地 Android HEAD 的真实文件记录和对应 Evidence ID，不能用一个文件或一个 Evidence
   ID 冒充整条渲染链。
3. 调用 `hmos-design-visual-mobile`，以当前项目品牌、主题和公共壳层约束生成每个 required state 的
   HTML 原型，并导出同 viewport 的 PNG/JPEG 原型渲染图；同时准备 Android 基线图和
   `visual-regions` schema-v1 JSON；frame metadata 与 Scope 中的时间戳/账号或房间/主题完全相同，ROI ID
   与 Scope 完全一致。直播动态视频允许大 mask，但至少保留 viewport 的 5% 可比区域，canonical
   required ROI 必须零遮罩。
4. 把 Layout Spec、HTML、原型渲染图、Android 基线、区域定义、来源与假设展示给人工审核人；按反馈
   版本化修订，并把批准原文/工单/对话导出为 `artifact_root` 下的持久文件。
5. 只有明确批准后才执行 Harness `review-ui --decision approved`，用 `--approval-reference` 与
   `--approval-evidence` 绑定人工决定，并绑定上述全部文件、五角色渲染链、Scope/Parity 与 SHA-256。
6. 无用户可见 UI 的功能也要由人工记录 `not_applicable`、批准引用和持久证据，不能静默绕过。
7. 出现任何实现、接线、构建或设备/功能收据后不得重新执行 UI 批准来追认或替换基线；需要改范围时
   新建/明确重置迁移 run，并使所有下游收据失效。

完成标准：Harness 的 `parity-matrix.json.ui_review` 为 `approved` 或有完整收据的 `not_applicable`，
绑定文件仍存在且哈希一致。`pending`、`rejected` 或文件变化时停在材料阶段，不修改 UI 业务代码。

## 步骤 4：设计可恢复的实现接缝

优先建立深模块，避免在多个 View 中复制判断：

- `FeatureConfig`：常量、远程开关内存态、中心判断和进入策略。
- `FeaturePolicy`：允许、禁止、降级、延期能力的纯规则。
- `FeaturePlayerAdapter` 或 `FeatureSdkAdapter`：Android 正确语义、Harmony 能力缺口、当前降级。
- `FeatureSocketDispatcher`：只解析和分类消息，页面负责执行 UI 或播放动作。
- ViewModel：承接异步状态、权限回流和业务协调；View 只渲染并转发意图。

总开关接入要求：

1. key 在一处定义；解析规则与默认值在一处定义。
2. App 配置刷新和重置流程都同步到业务模块可读取的内存态。
3. 入口、滑动列表和深链进房共享同一中心策略。
4. 关闭开关后恢复迁移前的安全行为，不改变普通功能。

完成标准：所有目标功能判断都依赖中心配置/策略；搜索业务常量时，不出现散落的魔法值和互相矛盾的判断。

同时为每个“已实现”功能填写可达链。以下情况不能算完成：

- 新方法全仓只有定义、没有调用方。
- 只新增 Socket 命令常量，没有注册、分发和动作消费。
- 只新增接口/DTO，没有用户入口、状态承接或错误态。
- 只隐藏 UI，没有最终动作 guard；或只 guard 动作，却把 Android 可用入口错误隐藏。
- fallback 只重拉默认数据，却更新目标选中态或提示目标切换成功。

## 步骤 5：实现能力缺口兼容层

当 Harmony 播放器、SDK 或宿主 API 不完善时，读取 [references/compatibility-pattern.md](references/compatibility-pattern.md)，严格使用“双轨注释”模式：

1. 注释保留 Android 的正确方法、真实调用顺序和完整参数。
2. 紧邻写 `TODO <负责人>：<Harmony 需要提供的方法与入参/回调语义>`。
3. 正确 Harmony 调用以注释形式放在 TODO 下，便于能力到位后直接放开。
4. 当前可运行的 Harmony 降级实现保持启用，并在注释中标明“能力到位后注释此段”。
5. UI 不伪装成功：降级能力不能完成的状态，展示真实可用状态或明确禁用。
6. 不把“依赖未到位”自动归类为业务禁止；业务是否允许由 Android/协议/录屏/产品证据决定，技术缺口只决定当前实现或降级方式。

负责人与方法要求优先使用用户给出的原文。用户没有给负责人时写 `TODO 待确认负责人`，不要猜姓名。

完成标准：未来接入者只需放开正确调用、注释降级段即可切换；Android 参数没有遗失，失败/回调语义明确。

## 步骤 6：按风险顺序落代码

有用户可见 UI 时，先确认步骤 3A 已通过；ArkUI 只能消费已批准的 Layout Spec 和原型版本。HTML 只作
设计证据，不能直接当作 ArkTS、设备效果或可达性证明。

按以下顺序实现，每步完成后搜索一次所有入口：

1. 总开关及运行态同步。
2. 中心类型常量、判断和策略矩阵。
3. 入口、滑房、深链和不支持房型分支。
4. 数据模型、接口参数和 Socket 上下文。
5. 经直接证据确认的禁止功能才做双层防护：隐藏入口 + 动作 guard。
6. 播放器/SDK 适配层和降级实现。
7. ViewModel 状态与页面渲染。
8. 日志、埋点和异常回收。
9. 文档与验收矩阵回填。

所有异步链同时绑定业务身份和生命周期：至少校验请求代次、目标 ID、当前选中项和页面 active 状态。Socket 连接复用要把业务类型/房型纳入连接身份；切换对象时清空未解析缓存，旧回调不能覆盖新对象。

一次迁移只改目标功能和必要共享接缝。保留工作区已有改动；共享模块 API 变化必须检查所有消费者。

完成标准：实现覆盖所有入口，普通功能不受影响，目标功能在开关开启/关闭下行为明确，延期能力的代码和
文档都可追踪；每个 change 使用带 SHA-256 的 `path#symbol` 文件 record，`modified` 必须真实出现在当前
比较基线 diff，复用旧实现只能标 `preexisting_reuse` 并写依据。每个非延期 parity item 恰有一条可达记录，
`entry / condition / data_or_message / coordinator / final_action / feedback / cleanup` 七阶段各自包含说明和
当前文件哈希证明，不能用一条自由文本或一个文件替代七段证据。

## 步骤 6A：实现后视觉与交互复核

有用户可见 UI 时，构建之后必须在目标设备复现每个已批准状态，并读取
[references/ui-spec-and-visual-review.md](references/ui-spec-and-visual-review.md)：

1. 固定 Android 基线与已批准原型。获得设备安装授权后，用 `capture-screen --prepare-installation`
   安装当前 build/package-set 并保留会话；导航到已批准状态，再用默认 `capture-screen` 抓图。
   截图需绑定该安装会话、包/源码、设备、时间和采集前后前台 bundle；默认截图不安装、不导航。
2. 先执行 Harness `compare-visual`。Harness 按视觉策略 v2 直接生成 Android→Harmony、原型→Harmony
   两组 `masked-windowed-ssim+mae` 全图与每个 required ROI 的报告，同时要求 windowed SSIM ≥ 0.85、
   normalized MAE ≤ 0.12；Agent 不得传入或修改指标、分数、阈值或通过状态。
   quality1 还校验关键组件覆盖与可计算断言。crop/resize 只通过 `--capture-transform` 记录操作链，
   不导入来源不明或人工处理后失去原图绑定的图片。OCR/交互等不支持的断言保持 unresolved。
3. 把 Android 基线、原型渲染图、Harmony 真机截图、ROI/mask 和 Harness 报告展示给人工逐状态审核。
   `review-visual --decision approved` 仍严格要求自动报告 passed 和持久人工证据。若人工已接受报告中
   的具体视觉差异，使用 `--decision accepted_with_differences --difference-reason '<具体差异/理由>'`
   及同一份真实批准证据。自动报告保留 failed/unresolved；人工接受收据为 passed，
   `acceptance_mode=human_accepted_differences`，绑定该报告全部差异 ID。不得将原型批准解释为
   实现验收，已获本次视觉接受后也不重复索要批准。
4. 任一状态缺截图、自动差异尚未获人工接受或人工拒绝时记录 `needs_rework`。实际 UI 缺陷回到 ArkUI
   修复；过窄 ROI 等无法计算项保留 unresolved 和原因，不抛弃整个报告、不伪造分数。无设备记录
   带环境、精确用例、Acceptance ID 和取证要求的 `blocked_no_device` 计划，停在 `build_passed`。
5. 无 UI 功能使用步骤 3A 的人工 `not_applicable` 收据，Harness 同步形成实现视觉不适用收据。
6. 每个状态独立绑定当前源码快照、`run-build` 产生的 HAP/HSP 与设备环境；报告由 Harness 重算并校验
   输入哈希、工具版本、两组比较、ROI、mask 和固定策略。视觉 states 必须精确覆盖 canonical `ui_scope`
   清单，不能只验直播主态、复审一个状态后沿用其他旧状态，或遗漏节目单/切换中等已锁定状态。
   人工接受只处理已展示的视觉差异，不能豁免来源、包、截图、必需状态、业务执行或安全功能检查。

完成标准：有 UI 时达到 `visual_parity_passed`；原型批准、HTML 可渲染、ArkUI 已编码和 Hvigor 构建
均不能代替这一阶段。

## 步骤 7：验证与交付

至少执行：

1. 静态搜索：类型值、开关 key、禁止功能入口、TODO 负责人、Android 正确调用、降级调用。
2. 真实目标构建：把项目实际 DevEco/Hvigor argv 交给 Harness `run-build` 真执行。可执行文件以及 Node
   模式的 `hvigorw.js` 必须解析到 canonical DevEco Studio tools 目录并绑定工具 SHA-256；任务必须是
   `assembleHap/assembleHsp/assembleApp` 且显式带 mode、product、buildMode。Harness 先把旧目标包移开，
   只接受本次命令重新生成的 ZIP 格式 `.hap/.hsp/.app`，再复制到 `artifact_root` 并绑定完整日志、argv、
   exit code、源码快照、工具和包哈希。Profile 的编译目录不是 Harmony Git 根时，`run-build` 必须显式
   传入该工程内目录作为 `--cwd`，并校验其 `build-profile.json5` 与 `hvigorfile.ts`；不得因为 Harness
   默认 cwd 而误构建同仓库的另一个 App。不接受 PATH 中同名脚本、旧包复用、手写
   `build.status=passed` 或 TypeScript 单文件检查替代。
3. 验收矩阵：开关开/关、目标类型、普通类型、未知类型、弱网/重连、切换/退出、受限功能、依赖能力未到位。
4. 回归检查：普通页面、礼物/支付、滑房、Socket、播放器生命周期和共享模块消费者。
5. 可达性审计：从每个录屏入口真实走到动作端；搜索零调用方法、零消费者命令和只写未读的策略字段。
6. 反证复核：针对每条“禁止”和“已支持”结论，主动寻找一份相反证据并解释；解释不了就降级为待确认。
7. 分支复核：重新查看 `base...HEAD`，确认最终构建的就是包含这些改动的分支，文档没有描述别的废弃分支。
8. 静态收据：schema-v3 的 `verification.static.evidence` 必须是 `artifact_root` 下的新鲜文件 record，
   `source_snapshot` 匹配当前 Harmony 指纹，`checks` 至少包含 `reachability` 和
   `negative conclusions`。
9. 设备冒烟：状态只使用 `not_run / passed / failed / blocked_no_device`，并绑定构建产物 SHA-256、
   branch/HEAD、设备与系统、账号/房间、时间以及截图/视频/日志；设备 cases 的 `acceptance_ids` 覆盖
   全部 device_observed 场景的验收项，并逐场景覆盖；功能层还需覆盖 contract_executed 场景。
10. 实现视觉：有 UI 时执行步骤 6A 的三方逐状态对比；无设备不能跳过，也不能称设备验证或 Android
    等价。
11. 功能对齐：全部非延期 acceptance id 覆盖正常、失败、切换、退出与重进，并绑定当前源码快照、
    相同 HAP 与执行环境。case 可用唯一 `FC-001` 加 `acceptance_ids=[A-001]`，同一 Acceptance 可覆盖
    多个场景；省略 acceptance_ids 时兼容 id 本身就是 Acceptance。device_observed 必须关联同场景、
    同验收项的 `device_case_id`；contract_executed 可不关联，但不免除功能总体的设备/视觉 Gate。
    设备和功能 cases 还必须关联 canonical scenario、可用 fixture、真实执行文件和逐 action/assertion
    结构化观察。静态搜索或正则命中只能用于静态审计，不能充当设备/功能执行通过。独立复核须由不同
    reviewer 检查绑定的当前执行及完整断言，缺观察或缺数据不能用 false_positive 核销；见执行证据合同。
12. 四文档刷新：将真实 Android 入口、Harmony 目标、范围策略、改动文件、构建包/日志、设备、视觉和
    功能证据回填四份核心材料。
13. 执行 `finalize`：只登记精确四个角色；正文必须引用真实范围、Acceptance/Parity、改动和证据，
    只有所有 Gate、内容合同和哈希新鲜度都通过才产生 `delivery_ready`。
14. 已绑定 fxwiki 时，按 [references/fxwiki-publish-policy.md](references/fxwiki-publish-policy.md)
    落档双端 code_map；catalog/别名/路径已有功能必须复用，不得新建重复包。greenfield 见
    [references/fxwiki-greenfield-package.md](references/fxwiki-greenfield-package.md)。合入后运行
    fxwiki `build_wiki_indexes.py`。写入 wiki **不会**自动升阶段。

`delivery_ready = build_passed && device_smoke_passed && visual_parity_passed &&
functional_parity_passed && four_documents_fresh && no_open_blocker`。无 UI 时视觉项由完整人工不适用收据
满足，不能静默跳过。

把静态、构建、设备和等价证据回填 Harness，再生成最终报告。最终报告只陈述有证据的结果：

- 已完成的代码和材料。
- 构建/测试命令及结果。
- 当前降级和准确恢复步骤。
- 未验证项、外部依赖和人工验收点。
- 四份核心材料各自的绝对路径链接，以及改动文件的绝对路径链接。

报告能力状态时使用 Harness 推导的阶段链：
`scope_approved → ui_prototype_approved → implemented → wired → build_passed →
device_smoke_passed → visual_parity_passed → functional_parity_passed → delivery_ready`。
缺少后一层证据时停在当前层。`build_passed` 不能通过 `finalize`；只有 `delivery_ready` 才能声明迁移
完成、Android 等价或可交付。

完成标准：完整范围审定的分析交付以 `verify` 达到 `scope_approved` 为目标；仅查证/事实审核的本轮
交付按用户要求给出查证页、当前阶段和缺口即可，不为了满足默认 verify 目标追索 Scope 批准。
UI Gate 可以明确停在 `pending`，但不得因此进入实现。实现/端到端模式若本轮因环境阻断，可以停在可证明阶段并明确
报告；但默认 `verify`/`finalize` 目标为 `delivery_ready`。无设备时标记 `blocked_no_device`，
视觉或功能失败时标记 `needs_rework`，不得把“代码存在、原型获批或构建通过”报告成业务已验证、
视觉等价或迁移完成。

## Live 房方案的可复用默认值

仅在用户明确说“按现在 Live 房方案”且未另行指定时采用：

需要理解该方案为何建立这些门禁时，读取 [references/live-room-postmortem.md](references/live-room-postmortem.md)。复盘中的 Live 业务事实不能迁移为其他功能默认值。

- 单一总开关，`1` 开、`0` 关、默认开；key 由具体功能命名，不能复用 `hm_kugou_live_enable`。
- 开关关闭时回到迁移前的不支持/安全路径。
- 经 Android 源码、协议、可复现录屏或产品规则确认的禁止类能力，同时隐藏 UI 和 guard 动作；口头推断或“未录到成功态”不够成为禁止证据。
- 播放器缺口保留 Android 正确方法与参数；只有确认 `stop + start/reopen` 不绕过权限且不会伪造目标结果时，才把它作为当前稳定降级。
- TODO 格式沿用 `TODO 江全海：需要什么方法`，但负责人以用户对当前功能的指定为准。
- 只设置总开关，不为多机位、VIP、礼物等子能力新增远程开关；列举这些能力只说明开关粒度，不代表它们默认禁止，其显示和可用性必须重新从当前功能证据确定。

这些是发布策略默认值，不是跨业务事实。具体类型值、参数、URL、权限和禁用范围仍需从当前功能的 Android 证据重新确认。
