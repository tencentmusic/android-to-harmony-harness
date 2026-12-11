# 同期需求：需求、设计与 Android MR

用户提供 Android 合入 MR、需求文档、设计稿，要求 Harmony 同步本次需求时读取。若只要求评估流程或维护工具，继续工具工作，不启动业务 run。

共用现有阶段和五份档案。`workflow=feature_delivery` 使用 artifact schema 4、核心 quality1 加 `feature_delivery=1` 扩展；存量默认使用 schema 3。通过 `capabilities.workflows` 核对能力。项目 profile 与运行 mode 沿用原值。

## 1. 固定资料，再开始查证

用户给出需求、设计、MR 和目标项目即可；Agent 维护机读材料。先按基础技能路由到真实项目，查找同一需求已有 run 并恢复。新需求使用原 `start` 参数，加 `--workflow feature_delivery`；可用 `--input <JSON>` 同时登记资料，也可先创建空模板，再通过原 `record-context --section delivery-input` 登记。

按 `schemas/delivery-input.schema.json` 准备：

- `version: 1`、稳定 `work_item_id`、`revision: 1`。
- `sources[]` 每项有唯一 `id`、`kind`、`locator`、`revision`、`captured_at` 与 `artifact: {path, sha256}`。
- 需求 `kind=requirements`：保存完整版本快照，在后续条款中记录章节定位。
- 设计 `kind=design`：保存明确版本与 `node_id` 的原始导出图。一个 UI 状态采用一个可定位的导出基准；多图使用多个来源记录。保持原始来源，生成预览另行分类。
- MR `kind=android_mr`：保存 `base_commit/head_commit/start_commit` 完整 SHA、`reference_commit` 和 `integration_basis`。原始元数据须原样归档，包含对应 `diff_refs: {base_sha, head_sha, start_sha}`；旧版 GitLab API v3 的 diff-version 原生字段 `base_commit_sha/head_commit_sha/start_commit_sha` 也可使用，三项必须与登记的完整 SHA 一致。每个 MR 可提供 `repository: {root, branch, head, worktree_fingerprint}`，其 `reference_commit` 与该仓 `head` 一致；省略时沿用 `manifest.android`，兼容原单仓格式。分别查证 merge/squash 结果与原 diff 的关系。

所有原始归档使用绝对路径，位于 `artifact_root/inputs/<revision>/`；核心校验该目录边界。在线资料由可用连接器/浏览器获取；导出的本地文件也可作为输入。核心不自动联网或操作远程 MR；它根据固定 Git 对象计算完整变更清单，检查原始文件与元数据的一致性。MR 和 Android 来源仓库均不限制数量，目标仍为一个 Harmony App。逐 MR 在所属真实 Git 仓根验证对象并计算完整 diff；同仓多个 MR 固定同一运行快照。`status/resume` 逐仓检查源码漂移，额外来源仓库变化同样使当前证据失效。

采集期间检查资料版本是否漂移，处理分页、截断、重命名与删除。无法取得固定完整内容时保持缺口。MR URL 和分支名仅用于定位，提交与文件哈希固定本次输入。

完成标准：需求、MR 和适用设计均有可核验来源；`status` 不再报告 `delivery_inputs_invalid`。无 UI 需求可以没有设计输入。

## 2. 查证本次变化与鸿蒙前置能力

分别从需求条款、设计状态、MR 变更恢复本次目标，查证三方冲突，形成原有 review package。新设计效果使用 `kind=design_reference`、`source_id` 和与输入完全相同的 `artifact`；界面须明确标注设计参考。Android 源码依旧固定到实际版本，按基础技能的本地/CodeGraph 顺序查证。

逐验收目标恢复“用户入口 → 条件 → 数据 → 协调 → 动作 → 结果 → 退出重进”。读取 MR 未改动的前置实现；向上检查入口、容器和状态，向下检查协议、资源、SDK、回调和必要二级依赖。知识库用于定位，当前 Harmony 分支的证据决定能力是否可用。

本次实现集合是完成目标所需能力扣除当前 Harmony 已满足要求的能力；回归单独记录。按行为及使用条件判断，不因同名方法或整个 Feature 的覆盖标签判定可复用。查到证据充分、当前已满足要求的能力时停止展开；预算用完则保留 unknown 和待查路径。

在 `parity-matrix.json.delivery_scope` 维护 `scope_template()` 对应合同：

- `input_sha256` 使用 `harness_delivery.digest(manifest.delivery_input)`；与当前固定输入绑定。
- `requirements[]`：唯一条款 `id`、`source_id`、原文 `locator`、`acceptance_ids`、`disposition=include|defer`，延期写 `basis`。
- `designs[]`：唯一映射 `id`、`source_id`、节点 `locator`、`disposition=include|exclude`；纳入时给 `state_ids`，排除时给 `basis`。
- `changes[]`：每项 `source_id`、仓库相对 `path`、`disposition=include|exclude`；纳入时给 `parity_ids`，排除时给 `basis`。核心要求精确覆盖每个 MR 的真实 Git diff 文件；重命名以旧路径删除、新路径新增覆盖。还需人工可读地解释关键变更块，文件映射不能替代语义查证。
- `dependency_assessment`：`status=complete`、调查 `evidence_ids`、边界与结论 `basis`。没有额外依赖也要有两端真实查证依据；目标端查无实现须保存分支、检索路径、命令与结论的报告。
- `dependencies[]`：如下表。只记录本次需要的前置能力，保持其与正式知识库行为 ID 的对应关系。

| 字段 | 含义 |
| --- | --- |
| `id`、`behavior`、`required_behavior` | 前置能力、所需行为和使用条件 |
| `consumer_acceptance_ids` | 直接及经父能力间接依赖此能力的验收目标，表示完整影响范围 |
| `direct_consumer_acceptance_ids` | 不经过父能力的直接消费者；省略时按完整消费者扣除父项消费者推导。若同一验收既经父能力又直接使用此能力，必须显式列出；不得遗漏未继承的消费者 |
| `requires` | 该能力必需的其他前置 ID；子项标记 required 并继承本项 consumer_acceptance_ids，环先合并为一个能力组 |
| `required` | 是否为必要依赖；可选必须有实际业务依据 |
| `android_evidence_ids` | 完整 Android 实现的来源证据，含 android_source |
| `harmony_evidence_ids` | 目标端 harmony_source，或 type=git 且包含 locator/path/sha256 的当前分支检索报告（归档至 artifact_root） |
| `coverage_status` | 沿用 implemented、partial、not_implemented、planned、blocked、unknown、not_applicable、deprecated |
| `action`、`basis` | 本次 reuse、complete、migrate、adapt、defer、blocked 及理由 |
| `required_behavior_available`、`regression_acceptance_ids` | 复用时证明本次所需行为可用，并关联 mandatory_regression=true 的 Scenario 验收项 |
| `prerequisite_acceptance_ids` | 补齐/迁移/适配的独立验收项，进入原 Parity 和 Scenario |
| `fallback_behavior` | 可选能力延期或受阻时的真实缺省行为 |

覆盖现状与本次处置分开。例如整体 partial，但本次需要的行为已完整实现，可以有据复用；unknown 需要继续核查。必要性沿本次启用的依赖路径判断。可选增强有真实缺省行为并延期时，其独占的必要二级依赖可随之延期；必要主路径、已选择实现的可选路径，或其他启用路径共享的依赖仍须满足。`requires` 子项仍标记 required 并继承消费者；不能为绕过检查把必要子项改为可选。必要依赖在启用路径被延期时，其依赖目标必须同时延期或调整方案。

例如送礼动画可选且延期、缺省行为是直接显示发送结果，动画独占 SDK 可随动画延期；若发送本身也直接需要该 SDK，在 SDK 的 `direct_consumer_acceptance_ids` 显式写入发送验收项，此时必须补齐 SDK。未知现状、依赖环、缺失引用仍阻断范围确认。Mock 和固定成功返回只用于开发验证，不证明生产能力已具备。

完成标准：每条必要需求和前置缺口都有处置及验收归属，设计和 MR 无未归属项。把范围说明、查证结果和待决事项一次展示，再沿用原 Scope 决定流程。核心的 `delivery_scope_invalid` 在原范围阶段阻断，不新增阶段或审批轮次。

## 3. 在同一 UI 阶段确认基准

`ui_scope.states` 覆盖新需求状态与前置补齐所需的旧状态。保留原状态 ID、Acceptance、主题、使用账号/场景、交互合同、组件和 ROI；每个状态增加：

```json
{
  "reference_id": "DESIGN-1/v3/12:1",
  "baseline": {
    "kind": "design_frame",
    "source_id": "DESIGN-1",
    "node_id": "12:1",
    "artifact": {"path": "/本次产物目录/inputs/1/design.png", "sha256": "原始导出图的SHA256"}
  }
}
```

`design_frame` 的 source_id、artifact 和 node_id 必须精确等于对应设计输入，并与 `delivery_scope.designs` 双向对应：每条 include 映射中的每个状态实际使用该设计，且每个设计基准状态均有 include 映射。排除的设计不能作为验收基准。一个状态不能纳入两张图却只验收其中一张；多节点画面应取得完整原始导出帧，或按可独立验收的状态拆分。同一原始设计可以明确映射到多个状态。旧页面没有设计时，使用 `kind=android_capture`，绑定真实截图/录屏帧 Evidence、同状态及 `android_timestamp`。两类状态均提供 `reference_id`；设计状态不制造 Android 时间戳。

原 `review-ui` 的审核人、展示和批准证据要求不变。同期需求通过 `--layout-spec`、`--visual-regions` 审查已锁定基准，不再传存量流程的 `--baseline/--android-source`。区域文件的 `frame_metadata` 使用 `reference_id/account_or_room/theme`，逐状态与范围一致。基准原图尺寸必须匹配锁定 viewport；规格包含尺寸、字体、图标、资源、关键组件及来源映射。

完整设计直接作为基准。存在缺失交互或适配差异时，可提供成对的 `--prototype STATE=PATH`、`--prototype-render STATE=PATH`，仅覆盖需要补充的状态。原型为辅助比较来源，不能替换原始设计或 Android 运行证据。修改目标产品规格时先修订范围中的来源与状态。

可在审核前调用原 `visual-preflight --run-dir <run> --visual-regions <JSON>` 检查可测性；同期需求自动读取已锁定基准，原型渲染可选。

完成标准：原 `ui_prototype_approved` 阶段在该工作流显示为“UI 基线已确认”，审核产物与所有 canonical states 精确一致。无 UI 仍通过原明确不适用决定生成收据。

## 4. 实现和验收继续原流程

同一 run 内先补齐必要历史能力，再接新增行为；所有前置验收项使用原 Parity、七段可达证明和真实 Scenario。前置还未就绪时推进已授权的独立工作；依赖它的路径不能声明 wired。其他分支已完成的能力需先实际进入当前目标分支，才能重新核验并复用。

有 UI 时继续运行 `run-build`、设备冒烟、`compare-visual` 和 `review-visual`。同期需求的比较报告明确记录 `reference_kind/reference_id`，计算锁定基准→Harmony；有辅助原型时额外计算原型→Harmony。使用固定栅格比较策略及组件断言，保留原始失败/差异报告；真实设备截图仍必须有安装包、设备会话与采集来源链。自动检查通过或人工接受具体视觉差异，都不豁免功能执行。

四份核心文档角色和 `finalize` 接口沿用原合同，内容包含工作项、来源版本、本次需求、前置补齐与回归。`delivery_ready` 表示这些已审范围可交付；`android_equivalent` 在新工作流中拒绝使用。

## 5. 输入变化和中断恢复

资料无变化时沿用原 `resume/status`；它们只读。首次登记使用：

```text
record-context --run-dir <run> --section delivery-input --input <固定资料JSON> --operation-id <稳定ID>
```

同一需求修订保留 `work_item_id`，使 `revision` 递增 1；在新的 `inputs/<revision>/` 保存完整来源集，未变材料也复制原始字节，保留旧目录。修订前核心核验旧来源哈希；已经原位覆盖时须先恢复旧归档，不能用新哈希冒充历史。之后执行：

```text
record-context --run-dir <run> --section delivery-input --input <新版本JSON> --operation-id <新稳定ID> --invalidate-downstream
```

该操作将旧五份档案保存在 `artifact_root/input-revisions/`，保留 run_id、原实施比较基线和业务源码，记录当前两端快照，清空已失效的当前审核/实现/执行收据并重新查证。旧实现可以按当前事实重新登记；历史通过结果保留在归档中。首版采用整份合同保守失效，不声称已支持跨包 PASS 继承或自动沿用修订前批准。

修订写入中断时用相同 operation ID 和相同输入恢复事务；核心在再次写入任何当前档案前，校验归档哈希、每份档案是否仍处于该事务前态/后态，以及前态与后态引用的两版原始资料。原始文件缺失或哈希改变时保留未决事务；恢复原始字节后再用同一 ID 重试，不刷新历史哈希。其他改动造成歧义时报告未决，先处理恢复问题。重复已提交操作不会再次重置档案。

完成标准：严格 `resume/verify` 显示当前修订的真实阶段；继续按原阶段补齐证据和必要决定。独立新需求创建独立工作项，正式知识库仍在对应端实际发版后更新。
