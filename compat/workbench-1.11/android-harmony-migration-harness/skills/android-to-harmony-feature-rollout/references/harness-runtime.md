# Migration Harness 运行合同

同期需求（Android MR＋需求＋设计）使用同一引擎的 schema4 扩展，先读 [feature-delivery.md](feature-delivery.md)。下文 Android 还原与必需原型约束用于存量流程；新流程按有类型基准执行同一阶段。

完整功能、房型、聚合页面或长链路迁移使用本地 Harness。它是迁移流程的状态与质量门禁，不替代
Agent、项目 Profile、业务证据或人工产品决定。

用户提供资料后，按 [evidence-first-discovery.md](evidence-first-discovery.md) 在当前任务查证并展示
事实、效果与建议，人工审核后再继续。此约束不增加命令或修改输入/启动合同；只读查证和审核材料
不代表范围/UI 获批，后续阶段仍按下文门禁执行。
当前实现为 `unified-harness-v2`、`harness_quality_version=1`，仍为 26 个命令、12 个阶段。
主入口和 review/execution/visual provenance/runtime 四个 helper 是同一引擎的五个文件；`capabilities` 的
`quality_contract.engine_files` 公布各文件哈希，不是另一套调度器或平行迁移流程。

## 深模块 Interface

调用者使用以下公开动作；完整命令和兼容信息以 `capabilities` 为准：

```text
capabilities → 输出无副作用、带版本的机器可读接入合同
start  → 建立两端 Git 基线和结构化迁移档案
resume → 只读恢复，显示阶段、查证审核页和按影响重测建议
review-ui → 记录人工 UI 批准/拒绝/不适用决定，并绑定完整前置视觉证据
run-build → 在 Profile 指定的 Harmony 构建目录真实执行 Hvigor，并绑定日志与 ZIP 包
compare-visual → 逐状态由 Harness 计算两组全图与 ROI 视觉报告
review-visual → 人工看过三方图片和 Harness 报告后记录决定
status → 只读查看阶段、阻断、警告与当前源码快照
verify → 检查是否达到本次模式要求的最低阶段
finalize → 登记四份新鲜文档并计算是否达到 delivery_ready
record-context/record-evidence/record-parity/record-change/record-static/record-device/record-functional
  → 以 operation ID 原子写入事实
record-package-set → 登记同一源码快照下的 HAP/HSP/App 组合
adapter-validate/adapter-run → 校验并调用哈希绑定的外部执行器
adapter-capabilities/run-adapter → 获取并执行内置 HomeTrans 适配合同
capture-screen → 默认从有效安装会话截图；--prepare-installation 才显式安装并登记会话
```

外部工具接入前先握手，不需要 run 目录：

```bash
python3 <feature-rollout-skill>/scripts/migration_harness.py capabilities
```

输出固定包含 Harness protocol、当前及兼容 artifact schema、命令、阶段、别名、五份产物、策略枚举、
gate 版本、视觉指标策略和退出码。调用方按 `protocol_version` 协商，分别按
`artifact_schema.readable` 与 `artifact_schema.writable` 判断能否读取或写入档案；未知版本 fail closed，
不根据字段相似度猜测兼容。联合工具边界见
[co-build-interface.md](co-build-interface.md)。

同为 protocol v1/schema v3 不代表两个实现具有相同门禁。还需比较 `implementation_id`、命令与
`gate_versions`、`quality_contract.version` 和 `engine_files`；唯一源码、旧路径兼容和历史 run 边界见
[single-source.md](single-source.md)。

`schemas/` 发布 Draft 2020-12 合同。新写入优先使用 `record-*`，每次携带稳定 `--operation-id`；同一
operation、命令和 payload 重试返回既有提交，不重复写入。事件追加到 `harness-events.jsonl`。外部执行器
接入细节见 [adapter-spi.md](adapter-spi.md)。

`review-ui/run-build/compare-visual/review-visual/finalize` 也接受可选 `--operation-id`。平台接入时必须传；
同一已提交 operation 会重放既有 stdout/exit code，不再次执行审批登记、构建、比较或 Finalize。人工直接
调试可省略以保持旧调用兼容，但该次调用不具备跨进程幂等重放语义。

`run-adapter/capture-screen` 同样接受 `--operation-id`；省略时按命令参数生成稳定的自动 ID，HomeTrans
还把请求文件 SHA-256 纳入计算。两者始终使用本地 run 锁和 operation journal。同一请求已提交时重放
历史 stdout/exit code；只有 `started` 而没有终态时停止为 in-doubt，即使已经存在收据也不自动恢复提交
或重新执行。需要再次运行时先检查原执行结果与副作用，再选择新 operation ID 和新输出路径。
重放表示原操作结果，不能代替当前 `status/verify` 对源码、审批和构建回执新鲜度的重新校验。

CodeGraph 查询细节、证据覆盖、冲突、策略、可达链、构建快照和声明等级都隐藏在 Harness 产物与
验证器内。状态不接受手工提升；验证器根据产物和当前 Git 快照推导最高阶段。

## 责任边界

| 载体 | 唯一责任 |
| --- | --- |
| 仓库 `AGENTS.md` | 长期稳定的目录、构建、安全和协作约束 |
| 基础 Skill / Project Profile | 跨端迁移架构规则，以及某个项目的网络、路由、资源和构建事实 |
| Feature Rollout Skill | 需求恢复、证据裁决、实现与验收步骤 |
| Harness | 当前迁移 case 的快照、状态、结构化产物、门禁和恢复 |
| CodeGraph | Android 候选符号、调用关系和影响范围，不做产品裁决 |

Harness 不把某次功能的房型、开关或 UI 结论自动写入全局 Rules、`AGENTS.md` 或 Skill。只有多次迁移
证明为长期项目事实，并经人工确认后，才提升到 Project Profile 或仓库规则；当前功能事实留在自己的
迁移档案中。

## 启动

选择一个持久目录，例如目标工程的 `docs/migration-cases/<feature-id>/harness`。不要使用会被系统
自动清理的临时目录承载正式迁移。执行：

```bash
python3 <feature-rollout-skill>/scripts/migration_harness.py start \
  --run-dir <绝对目录> \
  --artifact-root <本case的文档、截图、视频和报告根目录> \
  --feature-id <稳定功能ID> \
  --goal '<本次业务目标>' \
  --mode analysis|implementation|end-to-end \
  --profile <基础Skill路由得到的Profile> \
  --android-root <Android Git目录> \
  --harmony-root <Harmony Git目录> \
  --comparison-base <Harmony合理比较基线> \
  --android-entry <Android入口文件或符号> \
  --harmony-target <Harmony目标文件或目录> \
  --android-project-id <Profile中的CodeGraph project_id> \
  --fxwiki-capability <fxwiki capability snake_case> \
  --fxwiki-package-relpath wiki/features/<模块>/<功能>/ \
  --fxwiki-root <optional fxwiki root> \
  --wiki-publish-policy scope_draft_and_delivery
```

Harmony 仓含 `fxwiki/` 时，`start` 前应读 [fxwiki-integration.md](fxwiki-integration.md)；成功绑定后在
`artifact_root` 生成 `fxwiki-bridge.json`。Android 查证顺序见 [fxwiki-android-discovery.md](fxwiki-android-discovery.md)。

没有显式传 `--artifact-root` 且 run 目录名为 `harness` 时，默认使用其父目录。源码工作树指纹排除
这个固定目录，因此构建后写入截图、视频和验收报告不会使构建收据自我失效；业务源码不得放入该目录。
Harness 每次求值都会重新校验该边界：它不能等于、包含 Android/Harmony 仓库，不能位于 Android
仓库内；位于 Harmony 仓库内时路径必须经过 `migration-cases` 或 `.migration-cases`，且不能包含
`harmony_target`。构建产物副本、设备/功能证据、Harmony 截图、差异报告和四份文档都必须落在这个
专用目录内，手改 JSON 指向目录外不会通过。
没有配置远端 Android 索引时省略最后一项，Harness 直接记录本地 Adapter。`start` 遇到已有档案
会失败，改用 `resume`，防止覆盖上一次证据。
新模板自动记录 `harness_quality_version=1`，并尝试从目标项目 `AppScope/app.json5` 读取
`manifest.application.bundle_name`。发现失败不增加启动必填项；Agent 本地核实后可使用
`record-context --section application --input <application.json>` 补充 bundle_name 和可选 target。
设备取证时仍无法确定应用身份就阻断，不猜包名或把另一个前台 App 当作目标。

## 五个权威产物

| 产物 | 唯一责任 |
| --- | --- |
| `manifest.json` | 目标、模式、Profile、两端 Git 基线、比较基线和代码智能 Adapter |
| `evidence-ledger.json` | 检索、事实与矛盾，以及引用这些事实的 review_package |
| `parity-matrix.json` | 策略/Acceptance、canonical scenarios/UI scope、绑定审核包的 Scope 决定和 UI Review |
| `traceability-map.json` | 策略项到修改文件、完整可达链和骨架审计的映射 |
| `verification-report.json` | 静态/构建、安装/截图会话、设备/功能执行、视觉、独立复核和交付证据 |

JSON 是机器门禁的事实源；迁移范围、需求、技术方案和验收 Markdown 是它们面向人的投影。Markdown
与 JSON 冲突时先修正证据和矩阵，再同步文档，不直接改报告措辞掩盖状态。

`start` 生成可填写模板。保留字段和枚举，不另造同义状态；需要解释时填 `note`、`basis` 或
`evidence`。

跨工具写入不要直接覆盖档案，准备完整 JSON payload 后调用：

```bash
python3 <script> record-evidence --run-dir <目录> --operation-id <稳定ID> --input <evidence-ledger.json>
python3 <script> record-parity --run-dir <目录> --operation-id <稳定ID> --input <parity-matrix.json>
python3 <script> record-change --run-dir <目录> --operation-id <稳定ID> --input <traceability-map.json>
python3 <script> record-static --run-dir <目录> --operation-id <稳定ID> --input <static-receipt.json>
python3 <script> record-device --run-dir <目录> --operation-id <稳定ID> --input <device-receipt.json>
python3 <script> record-functional --run-dir <目录> --operation-id <稳定ID> --input <functional-receipt.json>
python3 <script> record-package-set --run-dir <目录> --operation-id <稳定ID> --input <package-set.json>
python3 <script> record-functional --run-dir <目录> --operation-id <新稳定ID> \
  --section independent-review --input <independent-review-section.json>
```

Evidence/Parity/Change 输入是完整 schema-v3 artifact；Context/Static/Device/Functional 输入是对应
section；Package Set 使用
schema-v1，必须恰有一个 primary，所有包位于 `artifact_root`、为真实 ZIP、绑定 SHA-256 与当前 Harmony
snapshot，并绑定当前通过的 `run-build` 收据；primary 必须就是该收据产生的包。写入后 Harness 立即重算
阶段；结构导致求值异常时回滚并记录 `rolled_back`。
`record-functional` 省略 section 仍写原 functional；`--section independent-review` 写
`verification.independent_review`（status/report 文件记录）。`record-context` 省略 section 仍写
code_intelligence；可选 application 写已核实应用身份。具体路由以 `capabilities.record_sections` 为准，
operation payload 包含 section，不能跨 section 复用同一 operation ID 当作同次提交。
Schema 只描述可保存的结构；pending 能保存，不代表 Gate 通过，路径、摘要、执行与新鲜度由 evaluate 校验。

## CodeGraph 记录

实际查询遵循基础 Skill 的 `references/android-codegraph.md`。先在 `manifest.json` 将 Android
`status` 更新为 `available` 或 `unavailable`，填写 `status_checked_at`。当前 MCP status 不暴露
revision，因此保持：

```json
{
  "index_revision": null,
  "revision_verified": false,
  "critical_claims_require_local_confirmation": true
}
```

每次远端调用按顺序追加到 `evidence-ledger.json.retrieval.queries`，至少记录：

```json
{
  "seq": 1,
  "tool": "kb_codegraph_status",
  "project_id": "kugou-live",
  "module_rel": null,
  "query": "",
  "limit": 20,
  "truncated": false,
  "accepted": false,
  "question": "确认当前可用索引模块"
}
```

Harness 检查 status 在前、L2 在 L3 前、调用预算、`project_id` 一致和截断结果未被接受。图谱命中
进入关键结论时，在同一证据项增加 `android_source` 或 `git` source，证明已在当前本地 HEAD
回读；只有 `codegraph` source 会被门禁拦住。
除 `kb_codegraph_status` 外，每个远端查询还必须说明 `reason` 并关联先前记录的 `local_attempt_ids`；
本地检索记录的字段约束见 [execution-contracts.md](execution-contracts.md)。

## 证据与范围门禁

`evidence-ledger.json.coverage` 的八个领域（包括 `interaction_and_gesture_semantics`）必须逐项填为：

- `complete`：关联至少一个 evidence id；
- `not_applicable`：写清为什么不适用；
- `pending`：尚未完成，不能进入下一阶段。

每条 evidence item 至少包含 `id`、`claim`、`confidence`、`sources`。会改变展示、权限、付费、
参数、路由、Socket、播放器或最终动作的结论标为 `critical=true`。禁止行为还要标记直接证据
`direct=true`，否则 `strategy=forbid` 不能通过。

矛盾无法被开关、身份、状态、版本或产品覆盖规则解释时，在 conflicts 中保持未解决；Harness 返回
`needs_decision`，实现不能开始。产品确认后记录依据和证据，不能只把 status 改成 resolved。

`parity-matrix.json` 每项都要关联存在的 evidence id 和 acceptance id。按
[review-package-contract.md](review-package-contract.md) 生成 `evidence.review_package`，引用输入、
源端 snapshot、Scope Evidence、效果文件与调查过的未决问题。pending 可保存但不满足 evidence_ready。
先在当前任务展示 ready 包，保存 presentation 记录，再用 `record-parity` 记录真实人工 Scope 决定。
批准绑定包 ID/digest、items/Acceptance/ui_scope、展示页和人工原文。仅确认事实、Agent 推荐或用户未
回复都不是 Scope 批准。无关检索笔记、fixture 准备或实现文件哈希不单独重开业务批准。

`parity.scenarios` 是原子场景唯一来源；每个非 defer Acceptance 有对应前置条件、动作、断言和 fixture。
结构与执行文件读 [execution-evidence-contract.md](execution-evidence-contract.md)。ready fixture 标签
不能替代实际内容与哈希。此合同加强已有 evidence/scope/device/functional 检查，不新增阶段或审批轮次。

schema-v3 的静态验证也不是一句文本：`verification-report.json.static.evidence` 必须是
`artifact_root` 下的非空文件 record（绝对路径、SHA-256），`source_snapshot` 必须匹配当前 Harmony
源码指纹，`checks` 至少包含唯一的 `reachability` 和 `negative conclusions`。缺文件、证据越界、
快照漂移或只写 `status=passed` 都不能进入构建通过阶段。
当 `ui_scope.status=required` 时，`checks` 还必须包含 `ui interaction boundaries`，并有实际交互边界
核查证据；内容区点击、外侧点击与返回等合同见 [execution-contracts.md](execution-contracts.md)。

## UI 规格与人工 Review 门禁

新建 run 的五份档案统一使用 `schema_version=3`，并启用 `ui_review=2`、
`post_implementation_visual=1`、`visual_comparison_policy=2`、`delivery=1`、`change_scope=1`、
`interaction_contract=1` 与 `execution_discipline=1` gate marker。
行为、交互、改动范围和本地检索合同见 [execution-contracts.md](execution-contracts.md)。

Scope Approval 之前先把 `parity-matrix.json.ui_scope` 写成 canonical Android state inventory：

下面仅展示 inventory 基础字段，不能直接作为完整提交。每个 state 还必须填写 `components` 与
`interaction_contract`
（surface_kind、content_tap、outside_tap、back_or_escape、primary_actions），字段填写与校验规则
见 [execution-contracts.md](execution-contracts.md)。组件 bounds、source_locator、critical/assertions 与
ROI 的 component_id/assertion_ids 按 [visual-provenance-contract.md](visual-provenance-contract.md) 填写。

```json
{
  "ui_scope": {
    "status": "required",
    "basis": "Android录屏、源码和协议共同锁定",
    "states": [
      {
        "id": "live",
        "android_timestamp": "00:12.400",
        "account_or_room": "321频道房/测试账号",
        "theme": "light",
        "evidence_ids": ["E-UI-LIVE"],
        "acceptance_ids": ["A-UI-LIVE"],
        "required_roi_ids": ["channel_header", "anchor_card", "top_actions"]
      },
      {
        "id": "program_schedule",
        "android_timestamp": "00:20.100",
        "account_or_room": "321频道房/测试账号",
        "theme": "light",
        "evidence_ids": ["E-UI-PROGRAM"],
        "acceptance_ids": ["A-UI-PROGRAM"],
        "required_roi_ids": ["schedule_header", "schedule_rows"]
      },
      {
        "id": "switching",
        "android_timestamp": "00:31.700",
        "account_or_room": "321频道房/测试账号",
        "theme": "light",
        "evidence_ids": ["E-UI-SWITCH"],
        "acceptance_ids": ["A-UI-SWITCH"],
        "required_roi_ids": ["switch_progress", "current_program"]
      }
    ]
  }
}
```

每个 ID 唯一，Evidence/Acceptance 必须存在且每个状态至少各一个，ROI ID 非空且唯一。直播态、节目单、
切换中只是常见必查状态；最终集合以当前 Android 证据为准，还要纳入被证明的切换成功/失败、加载、空、
错误等状态。确实无 UI 时写 `status=not_applicable`、依据和空 states。Scope 一旦批准，后续 Review 和
Visual 必须精确覆盖该集合，不能悄悄删状态、添模拟态或把多个状态合成一张图。

每个 state 的 `evidence_ids` 至少命中一条 evidence item，其 sources 中含真实 Android 帧：

```json
{
  "type": "recording_frame",
  "locator": "386c...mp4@00:12.400",
  "path": "/abs/artifact_root/ui/frames/live-00-12-400.png",
  "sha256": "<PNG文件SHA-256>",
  "state_id": "live",
  "timestamp": "00:12.400"
}
```

`type` 也可为 `screenshot`；path 必须位于 `artifact_root` 且是完整可解码 PNG/JPEG，SHA-256 必须匹配，
state_id/timestamp 分别与 inventory 的 id/android_timestamp 完全相同。只写 Evidence ID 或文本时间点不算
frame evidence。

`parity-matrix.json.ui_review`
同时保存 Android UI 渲染链、required state 和批准文件：

```json
{
  "ui_review": {
    "status": "pending",
    "reviewer_kind": "",
    "reviewer": "",
    "basis": "",
    "reviewed_at": null,
    "approval_reference": "",
    "approval_evidence": null,
    "scope_sha256": "",
    "artifacts": [],
    "android_sources": [],
    "required_states": [],
    "visual_regions": null
  }
}
```

有用户可见 UI 时，先按 `ui-spec-and-visual-review.md` 追
`Fragment/Activity → XML/Compose/View → Adapter/ViewHolder/实际 renderer → drawable → values`，
再生成 Layout Spec、HTML 与可解码的原型渲染图。长期审批材料位于 Harmony 仓库或当前 case，不接受
临时目录。每个 required state 都绑定 Android 基线、HTML、同 viewport 的 PNG/JPEG render 和区域定义；
五角色 Android 源必须各自链接本地 Evidence ID：

```bash
python3 <script> review-ui \
  --run-dir <目录> \
  --decision approved \
  --reviewer '<审核人>' \
  --basis '<批准依据>' \
  --approval-reference '<对话/工单/审批ID>' \
  --approval-evidence <artifact_root下的批准原文或导出文件> \
  --layout-spec <LAYOUT_SPEC.md> \
  --baseline live=<Android直播态截图> \
  --prototype live=<直播态HTML> \
  --prototype-render live=<直播态HTML渲染PNG> \
  --visual-regions <visual-regions-v1.json> \
  --android-source controller=<Android仓库内Fragment或Controller文件[:行号]> \
  --android-source layout=<Android仓库内XML/Compose/View文件[:行号]> \
  --android-source renderer=<Android仓库内Adapter/ViewHolder/渲染方法文件[:行号]> \
  --android-source resources_drawable=<Android仓库内drawable或图片资源> \
  --android-source resources_values=<Android仓库内values XML> \
  --android-source-evidence controller=<Evidence-ID> \
  --android-source-evidence layout=<Evidence-ID> \
  --android-source-evidence renderer=<Evidence-ID> \
  --android-source-evidence resources_drawable=<Evidence-ID> \
  --android-source-evidence resources_values=<Evidence-ID>
```

`review-ui` 只在证据冲突已解决且范围达到 `scope_approved` 后接受决定。命令记录
`reviewer_kind=human`，持久化 `approval_reference` 和批准证据文件 record，计算证据与 Scope/Parity 的
`scope_sha256`，并绑定 Layout Spec、Android 基线、HTML、prototype render、visual regions 的
SHA-256。Layout Spec 至少包含 `required_states / frame_metadata / viewport / geometry / masks`、填充过的
`element_source_map`，并点名五角色文件。HTML 必须是完整文档且带匹配的 `data-state-id`；基线和 render
必须是可解码、尺寸匹配的 PNG/JPEG。visual regions schema-v1 必须逐状态包含 viewport、frame metadata、
至少一个不可遮罩 ROI 和有原因的 masks。直播动态视频可以使用大 mask，但所有 mask 后必须保留至少
viewport 的 5% 可比区域，canonical required ROI 必须零遮罩。五角色 source 各绑定当前 Android 文件
绝对路径、SHA-256 和可回查的 Evidence ID。角色缺失/重复、
required state 不成对、批准证据缺失、范围/文件变化都会使批准失效。该收据只产生
`ui_prototype_approved`，不能代替实现后视觉验收。
quality1 还要求关键组件断言覆盖、ROI 与组件双向至少 80% 重叠、不复用近乎相同区域冒充不同组件，
以及非平坦空白的关键样本。必须先人工核对组件清单完整；这些校验不能发现故意漏列的元素。
Android locator 可用 `#L120-L168` 或 `:120-168` 定位；Harness 会按当前文件总行数校验起止行、顺序与
边界，越界行号会使 source/evidence 无效。
任何 implemented/接线/构建/设备/功能记录出现后，命令拒绝重新批准或替换 UI 收据，杜绝事后追认。
Review 的 required state 集合还必须与 `ui_scope.states[].id` 精确相等；每个 visual-regions state 的
`frame_metadata` 逐字段等于 Scope 中的 Android 时间戳、账号/房间、主题，required ROI ID 集合也完全
相同。Scope 锁定的节目单或切换中状态不能省略。

纯协议、纯数据或确实没有用户可见 UI 的功能，经人工确认后记录：

```bash
python3 <script> review-ui \
  --run-dir <目录> \
  --decision not_applicable \
  --reviewer '<审核人>' \
  --basis '<无 UI 的范围与证据>' \
  --approval-reference '<对话/工单/审批ID>' \
  --approval-evidence <artifact_root下的批准原文或导出文件>
```

`pending` 时阶段最高停在 `scope_approved`；`rejected`、缺收据、路径非法或哈希漂移是 blocker。
门禁未通过时出现实现记录触发 `ui_review_bypassed`。v1/v2 旧 run 可以只读恢复并显示
`legacy_delivery_gate_not_enforced`，但不能取得 `delivery_ready`；执行新 Review/Finalize 时五份
档案统一升级到 v3，混合升级可重试，其他 schema 或非 UI blocker 保持 fail-closed。

## 实现后视觉门禁

需要 Harness 自动取图时，在有效 `run-build` 后先确认设备与包集合。只有已有明确设备安装授权，
才执行安装模式；`--output` 是 artifact_root 下的新会话目录，此模式无需 state-id，不截图、不导航：

```bash
python3 <script> capture-screen --run-dir <目录> --prepare-installation \
  --hdc <hdc绝对路径> --target <已授权设备ID> --output <artifact_root下的新安装会话目录>
```

它安装当前 build 或已登记完整 package-set，保存安装日志、bundle 检查与源码/包绑定。
成功之后按授权导航到已批准状态，再执行默认截图模式；默认模式不会安装应用：

```bash
python3 <script> capture-screen --run-dir <目录> --state-id <canonical状态ID> \
  --hdc <hdc绝对路径> --target <已连接设备ID> --output <artifact_root下的新图片路径>
```

可用 `--installation-session-id` 选定已有会话，省略时选当前目标最后一条；过期、失败或被同设备新安装
取代的会话不通过。默认截图保留原图和独立收据，核对采集前后前台 bundle、同一 target/hdc、时间顺序、
当前源码及 build/package-set。安装模式使旧设备与独立复核等下游结果失效；截图使旧视觉、功能和交付
结果失效。详见 [visual-provenance-contract.md](visual-provenance-contract.md)。这是本地证据完整性校验，
不是对能够伪造全部日志的执行器作硬件身份认证。
平台可在上述命令中加入稳定 `--operation-id`；省略时使用自动 ID。同参数重试会返回历史采集结果，
不会重新截图；需要新画面时必须使用新的输出路径，并在显式提供 ID 时更换该 ID。

有 UI 时，设备冒烟通过后按 required state 执行严格的两步流程。第一步由 Harness 读取前置审批时锁定的
Android baseline、prototype render、visual regions，再读取同状态、登记于 captures 的 Harmony 原始截图。
任意旧图加当前 HAP 哈希不具备来源链，比较前即拒绝：

```bash
python3 <script> compare-visual \
  --run-dir <目录> \
  --state-id live \
  --harmony-capture <artifact_root下的Harmony真机截图> \
  --comparison-report <artifact_root下尚不存在的visual-live-v1.json>
```

确需 viewport 归一化时，加 `--capture-transform <operations.json>`。JSON 是 1–4 个 crop/resize
操作的数组，例如 `[{"op":"resize","width":1080,"height":2340,"resample":"lanczos"}]`；crop 使用
`op/x/y/width/height`。原始输入仍需登记会话，派生 PNG 与操作链从原图可重算，不能用裁剪遮掉验收
对象或通过手改图片绕过已批准 viewport/组件。输出名称由 comparison report 派生为 `.normalized.png`。

报告固定包含 `android_to_harmony` 与 `prototype_to_harmony` 两组 `masked-windowed-ssim+mae`，每组同时
校验未遮罩全图和全部 canonical required ROI。策略 v2 要求每个全图/ROI 的 windowed SSIM ≥ 0.85 且
normalized MAE ≤ 0.12；调用者没有分数、阈值、metric 或
自动状态参数；不能提交自制 JSON、自报高分或把阈值降为零。报告绑定三张图片、HAP/HSP、设备环境、
viewport、masks、工具版本与脚本及 `engine_files` SHA-256，后续会重算并逐字段核对。quality1 的
`component_checks` 还计算 pixel_match/edge_match/presence；OCR、业务文案含义、交互等不支持的断言
保持 unresolved，不能因全图高分或自报 passed 而通过。presence 仅证明可见变化，不证明语义身份。
过窄 ROI（例如 2px）无法计算 windowed SSIM 时，保留 unresolved 和具体原因，完整报告仍生成；
不伪造分数、不忽略该项，其余可计算项仍保留真实结果。

把 Android 基线、原型 render、Harmony capture、ROI/mask 和完整报告展示给人工；保存批准原文后，
第二步只消费 `compare-visual` 生成的同一不可变文件。自动 passed 时使用严格批准：

```bash
python3 <script> review-visual \
  --run-dir <目录> \
  --state-id live \
  --decision approved \
  --reviewer '<审核人>' \
  --basis '<三方图片与ROI审核结论>' \
  --approval-reference '<对话/工单/审批ID>' \
  --approval-evidence <artifact_root下的批准原文或导出文件> \
  --comparison-report <compare-visual刚生成的visual-live-v1.json>
```

每条状态最终收据记录并校验以下核心字段（非完整提交模板；来源链和 component_checks 由引擎生成）：

```json
{
  "id": "live",
  "status": "passed",
  "source_snapshot": {"branch": "...", "head": "...", "worktree_fingerprint": "..."},
  "hap_sha256": "...",
  "device_environment_sha256": "...",
  "android_baseline": {"path": "...", "sha256": "..."},
  "approved_prototype": {"path": "...", "sha256": "..."},
  "prototype_render": {"path": "...", "sha256": "..."},
  "harmony_device_capture": {"path": "...", "sha256": "..."},
  "automatic_check": {
    "status": "passed",
    "metric_policy_version": 2,
    "comparisons": [
      {
        "pair": "android_to_harmony",
        "metric": "masked-windowed-ssim+mae",
        "score": 0.91,
        "threshold": 0.85,
        "normalized_mae": 0.07,
        "maximum_normalized_mae": 0.12,
        "status": "passed",
        "required_rois": []
      },
      {
        "pair": "prototype_to_harmony",
        "metric": "masked-windowed-ssim+mae",
        "score": 0.89,
        "threshold": 0.85,
        "normalized_mae": 0.09,
        "maximum_normalized_mae": 0.12,
        "status": "passed",
        "required_rois": []
      }
    ],
    "evidence": {"path": "...", "sha256": "..."}
  },
  "human_review": {
    "decision": "approved",
    "reviewer_kind": "human",
    "approval_reference": "...",
    "approval_evidence": {"path": "...", "sha256": "..."}
  }
}
```

Android baseline、HTML 与 prototype render 必须与前置审批哈希一致；capture、报告和人工审批文件必须
位于 `artifact_root`。每个状态独立绑定当前 source snapshot、`run-build` 包和设备环境，任一旧状态都会
使整组 visual receipt stale。未生成有效报告时不能进入人工复核；自动指标 failed/unresolved 可在完整
证据上使用下述差异接纳决定，不能改写自动结果。任一状态集合必须精确等于 canonical `ui_scope`；
只验证直播主态而遗漏节目单、切换中等已锁定状态不能通过。
任一状态缺失或拒绝，phase 保留在已证明层，
`workflow_status=needs_rework`；无设备时为 `blocked_no_device`。原型批准不等于实现后视觉通过。

### 有真实人工证据的视觉差异接纳

`review-visual --decision approved` 仍严格要求自动报告 passed。人工在查看完整三方图片和报告后
明确接受具体视觉差异时，可以使用：

```bash
python3 <script> review-visual \
  --run-dir <目录> \
  --state-id live \
  --decision accepted_with_differences \
  --difference-reason '<该状态的具体差异、接受理由及报告条目>' \
  --reviewer '<实际审核人>' \
  --basis '<已展示材料与实际人工结论>' \
  --approval-reference '<实际对话/工单/审批ID>' \
  --approval-evidence <artifact_root下的真实批准原文> \
  --comparison-report <同一份不可变的Harness报告>
```

状态收据为 passed，`acceptance_mode=human_accepted_differences`；原 `automatic_check` 和报告继续
保存 failed/unresolved 及真实分数。Harness 从报告生成完整 `accepted_difference_ids`，将
`comparison_evidence` 绑定原报告路径与哈希。缺具体理由、缺真实人证、差异映射不完整或报告被改动均
不能通过。接纳只针对已展示的视觉差异，不豁免来源、包、日志、截图、所有必需状态、业务执行或安全
功能。用户已接受本次完整材料时继续使用同一批准证据，不要求重复审批；原型许可不代替实现视觉接受。
详情见 [ui-spec-and-visual-review.md](ui-spec-and-visual-review.md)。

## 实现与可达门禁

非延期 parity item 都要映射到 `traceability-map.json.changes`。change id 全局唯一，`status=implemented`，
每个 `files` 元素不是路径字符串，而是当前 Harmony 文件的 hashed `path#symbol` record：

```json
{
  "id": "C-CHANNEL-HEADER",
  "status": "implemented",
  "parity_ids": ["P-CHANNEL-HEADER"],
  "files": [
    {
      "kind": "modified",
      "path": "/abs/harmony/src/main/ets/ChannelHeader.ets",
      "locator": "src/main/ets/ChannelHeader.ets#ChannelHeader",
      "sha256": "<当前文件SHA-256>"
    },
    {
      "kind": "preexisting_reuse",
      "path": "/abs/harmony/src/main/ets/RoomRouter.ets",
      "locator": "src/main/ets/RoomRouter.ets#openChannelRoom",
      "sha256": "<当前文件SHA-256>",
      "basis": "目标分支已有并由本次可达链真实复用"
    }
  ]
}
```

`path` 必须位于 Harmony 源码树且不在 `artifact_root`；`locator` 必须使用 `path#symbol`，symbol 在文件中
真实存在，SHA-256 匹配当前内容。change record 只接受 `.ets/.ts`；`kind=modified` 的文件必须真实出现在
comparison base/current worktree diff，`preexisting_reuse` 必须写依据。旧分支文件、任意字符串或仅有路径
均不能证明实现。

每个非延期 parity id 恰有一条 reachability record，且七阶段同时填写说明与独立证明：

```text
entry → condition → data_or_message → coordinator → final_action → feedback → cleanup
```

`proof` 必须是键恰好等于上述七阶段的对象；每个值都包含 `path / locator(path#symbol) / sha256`，绑定
当前 Harmony 源码或资源，symbol 必须存在。某一步确实不适用时，阶段说明写 `N/A: <业务原因>`，但仍要
提供证明该判断的 locator record，不能留空或让七阶段共用一条笼统文本。`skeleton_audit` 只有在零调用
方法、零消费者命令和只写未读字段全部核销后才能标为 passed。

构建通过不会替代可达性：即使 `verification-report.json.build.status=passed`，前面的策略或调用链未闭环，
最高仍停在 `implemented` 或 `wired` 之前。

## 构建与声明门禁

只把 Project Profile 或用户明确给出的 canonical DevEco/Hvigor argv 交给 `run-build`；不要先在外部构建
再手写收据。Profile 的编译目录不是仓库根时，必须显式传 `--cwd`。该目录必须位于 Manifest 的 Harmony
根内，并同时包含 `build-profile.json5` 与 `hvigorfile.ts`；省略时才默认使用 Harmony 根。`--command`
必须放最后：

```bash
python3 <script> run-build \
  --run-dir <目录> \
  --artifact <Harmony仓库内Hvigor输出的.hap/.hsp/.app> \
  --artifact-copy <artifact_root下尚不存在的持久包路径> \
  --log <artifact_root下尚不存在的完整构建日志> \
  --cwd <Profile指定的Harmony构建目录> \
  --command <Profile中的hvigorw或node hvigorw.js> <真实参数...>
```

Harness 只信任解析到 `/Applications/DevEco-Studio.app/Contents/tools` 内的真实 `hvigorw`，或同目录下
Node 与 `hvigorw.js` 的直接组合；两种模式都把每个工具文件绝对路径和 SHA-256 写入收据并在验收时重算。
不接受 PATH 中同名 wrapper、仓库脚本或未知 DevEco 副本。argv 必须包含 `assembleHap`、`assembleHsp`
或 `assembleApp`，显式声明 `--mode`、`-p product=...` 和 `-p buildMode=...`。

执行前 Harness 会把 `--artifact` 指向的旧目标移到唯一备份位置，再运行规范化 argv。只有本次 Hvigor
重新创建目标包且退出码为 0，才写 `artifact_regenerated=true`；随后验证源输出与持久副本都是 ZIP 格式
`.hap/.hsp/.app`，复制到 `artifact_root` 并绑定包 SHA-256，最后删除旧备份。构建失败或未生成目标时恢复
旧文件但收据不通过，不能把旧包冒充本次产物。收据同时绑定 exit code、完整 stdout/stderr、执行时间、
Harness 脚本与完整 `engine_files` SHA-256、工具哈希与 cwd。源码在构建后变化会使
`source_snapshot` 失配，旧构建凭证自动失效。

设备状态只使用 `not_run / passed / failed / blocked_no_device`。通过收据绑定当前源码快照、构建
产物 SHA-256、设备型号、系统版本、账号/房间、时间，以及每个 case 的持久证据文件。每个设备 case
用 `acceptance_ids` 关联验收项，合集必须覆盖全部 device_observed 场景的 Acceptance，且每个场景分别执行。
功能层还需覆盖 contract_executed 场景。功能收据再绑定同一 HAP、
设备环境哈希；device_observed 功能 case 用 `device_case_id` 指向同 scenario、覆盖自身 Acceptance
的已通过设备 case。contract_executed 功能 case 可省略该关联，但 feature 总体设备/视觉 Gate 仍保留。
一个笼统的 comparison 文件或任意文本不能提升状态。
功能 case 使用唯一 id，例如 `FC-001`，并显式 `acceptance_ids=["A-001"]`；同一 Acceptance 可由不同
场景的多个 case 覆盖。省略 acceptance_ids 时兼容 case.id 就是 Acceptance ID，不能因复用验收 ID
而省略首次/缓存、成功/失败等独立场景。
quality1 的 case 还绑定 scenario_id/execution_kind 与真实 `harness_execution` 文件；验证器逐动作读取
带 session/device/time 绑定的 `harness_action_observation`，计算声明的断言，而非接受 passed 标签或
源码正则命中。功能通过还需 `verification.independent_review` 对当前执行、case 和断言完整覆盖，
implementer/reviewer 不同；缺 fixture/观察或未访问路径不能以 false_positive 核销。使用
`record-functional --section independent-review` 记录该 section，详细字段见执行证据合同。

没有可用设备时只能记录 `blocked_no_device`，并保留可执行计划：当前源码快照、待安装包 SHA-256、
计划设备/系统/账号/房间/时间，以及逐条 `status=not_run` 的 device case、覆盖的 Acceptance ID 和所需
截图/视频/日志。空 cases 或笼统“以后测”不构成合法阻断收据。该状态仍停在 `build_passed`；不得表述为
设备验证、视觉通过、功能对齐或 Android 等价。

Harness 推导阶段与声明上限：

```text
initialized → context_ready → evidence_ready → scope_approved
  → ui_prototype_approved → implemented → wired → build_passed
  → device_smoke_passed → visual_parity_passed
  → functional_parity_passed → delivery_ready
```

`delivery_ready` 还要求 `verification-report.json.delivery` 恰好包含四个新鲜角色：
`scope / requirements / technical_plan / acceptance_report`。技术方案正文包含可行性核查；验收报告
包含“执行结果”和标准状态枚举。四份均为 Markdown，包含精确 `Feature ID: <feature-id>` 及对应中文
标题。范围文档逐字引用 Manifest 的 Android 入口、Harmony 目标和每条 Parity 策略；需求说明列出全部
Parity/Acceptance ID；技术方案点名 `Model`、`ViewModel`、`View/Page`、`接口`、`资源`、`路由`、
`回流`、`构建`、`可行性`、每个 change id 和实际改动路径；验收报告逐条写 `A-xxx: <actual-status>`、
`build/device/visual/functional: <actual-status>`，并引用包 SHA-256、构建日志、device case/证据、视觉
state/capture/report 和功能证据。文件路径、SHA-256、完整 Manifest/事实哈希或源码快照任一漂移都会使
文档失效；四个占位文件不能通过 `finalize`。

默认 `verify` 最低要求：分析模式为 `scope_approved`；实现/端到端模式为 `delivery_ready`。中间
检查可以显式使用 `verify --minimum build_passed`，它只证明构建 Gate，不改变最终声明上限。
这是完整阶段验收的默认门槛，不强迫每次只读查证达到该阶段。用户本轮仅要资料查证/事实审核时，
用 status/resume 展示当前证据和缺口即可，context_ready 或 pending 可以是合法本轮落点；不以取得
范围批准为本轮完成条件，也不把这个局部完成报告为迁移完成或范围已审定。

```bash
python3 <script> resume --run-dir <目录>
python3 <script> status --run-dir <目录> --json
python3 <script> verify --run-dir <目录> --minimum build_passed
python3 <script> finalize --run-dir <目录> \
  --prepared-by '<交付人>' \
  --basis '<四文档已按最终事实刷新>' \
  --scope <迁移范围.md> \
  --requirements <鸿蒙迁移需求说明.md> \
  --technical-plan <鸿蒙技术方案.md> \
  --acceptance-report <迁移验收用例.md>
```

`verify` / `finalize` 退出码：`0` 达标；`2` 产物有效但证据未闭环、无设备或
`needs_rework`；`3` 档案、schema、路径或 Git 快照非法。`finalize` 成功输出四个绝对文档路径，
最终答复直接逐一链接。只有 `delivery_ready` 才允许“迁移完成、可交付、Android 等价”。

## 恢复与漂移

`capabilities.quality_contract.receipt_compatibility` 公布已审计的旧四模块完整指纹。只有整组精确
匹配且入口 script_sha256 与该组一致时，才允许使用原收据继续执行当前校验；未知版本、缺模块或
混合指纹仍为 stale。原源码、包、日志、截图哈希及所有来源绑定继续校验，旧收据和自动报告哈希
保持不变。工具文案变化本身不要求业务重构建；这不允许跨包复用或让失效业务证据通过。

验收续行、状态汇报和避免重复执行的操作说明见
[acceptance-continuation.md](acceptance-continuation.md)。`recovery_plan` 的逐项建议用于安排下一步，
`continuation.can_end_turn=false` 时应继续已授权且可执行的工作；不能只报告未完成就结束对话。
`status/resume` 仍为只读，不是后台调度器，不能自行唤醒已经结束的对话。

`status/resume` 的 `review_package` 是人可读查证页；`recovery_plan` 返回可复用/失效项、变更文件到
Acceptance 的映射、重测场景、缺 fixture 阻塞和独立复核结果。建议不执行测试也不提升 Gate；最终以
完整 evaluate 为准。变更无法完整识别或映射时 `unknown_impact=true`，重测全部非 defer Acceptance，
不猜测最小回归集。沿用 run_id；源端基线或目标分支改变只建议明确复核基线/谱系，不自动创建平行 run。
完整变更清单可由前次 clean build 快照与当前 Git 差异推导；前次 build 为 dirty 且没有受控文件历史
时，不能从现有工作区臆测精确 delta，保持 unknown 并回归全部 required 项。

- Android branch、HEAD 或 worktree 改变：旧业务证据失去基线，先重建/更新档案并复核关键结论。
- Harmony 分支改变或 HEAD 不再继承启动基线：旧计划与范围可能失效，先重新确认比较基线。同一分支
  HEAD 正常前进只产生警告；实现期的未提交工作树变化也是正常的，但构建、设备、视觉、功能和文档
  凭证都必须绑定当前指纹。
- 远端图谱不可用：记录 `unavailable`，使用本地 Adapter；这不是停止迁移的理由。
- 外部播放器、支付、账号或服务端能力未到位：在 parity 中 `defer`，在材料和验收中保留恢复条件；
  不能伪造设备或等价凭证。

当前脚本是本地可执行门禁和断点档案，不是自动提交、发布或后台调度平台。它不创建分支、不提交代码、
不越过用户确认；执行项目动作必须由任务授权：`run-build` 在经过校验的 Harmony 根或 Profile
构建目录运行用户/Profile 给出的 Hvigor argv；`adapter-run` 调用哈希绑定的外部 Adapter；`run-adapter`
调用内置 HomeTrans；`capture-screen` 默认读取已有受控安装会话的画面，只有显式且已授权的
`--prepare-installation` 模式才安装当前包。执行器成功始终只代表候选结果。
`resume` 是只读恢复与下一步推导。`start/record-*/adapter-run` 自动写 append-only operation
journal；UI Review、构建、视觉和 Finalize 在传入 `--operation-id` 时使用同一日志和幂等重放。外部副作用
不宣称事务级 exactly-once。`run-adapter/capture-screen` 无论是否显式传 ID 都写 journal。
通用 `adapter-run` 的中断操作可在校验已有有效 receipt 后恢复 commit；缺少有效 receipt 时停止。
HomeTrans `run-adapter` 与 `capture-screen` 的 started 操作若没有 journal 终态，一律停止为 in-doubt，
不自动根据已有文件恢复 commit。以上恢复路径都不会自动重跑外部执行。

构建 runner2、轻量查询、run 状态与核心恢复 见 [runtime-reliability.md](runtime-reliability.md)。新增命令和选项以 capabilities/--help 为准。
