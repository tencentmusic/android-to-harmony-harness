# 查证审核包与恢复建议

同期需求（Android MR＋需求＋设计）使用同一引擎的 schema4 扩展，先读 [feature-delivery.md](feature-delivery.md)。下文 Android 还原与必需原型约束用于存量流程；新流程按有类型基准执行同一阶段。

收到用户的迁移信息、已有资料或恢复指令后读取本合同。Agent 负责查源码、组织证据、生成并展示审核页、
维护 JSON；人工审核业务事实、范围取舍和必要权限。沿用原输入和阶段，不要求人填写本合同的机器字段。
工具维护任务使用合成测试数据，真实业务档案保持原有授权边界。

## Agent 执行顺序

1. 沿用现有 run 与用户资料，在当前任务查证。将实际结论保存为既有 Evidence 项，调查未决问题时记录
   已查范围、查询、候选、结果和剩余缺口。完成标准：每个拟采用的 Scope Evidence ID 都能回查。
2. 用 `record-evidence` 保存 `review_package` 候选。`pending` 可以保存，但 `status` 不会将未就绪审核包
   视为 evidence_ready；Agent 继续补证据和审核材料。
3. 包内容完整后设为 `ready`。由 `status/resume` 调用 `render_review_package` 展示查证页；将实际展示页
   保存在 artifact_root，并记录当前任务的展示引用、时间、包摘要和文件哈希。完成标准：人工在本任务中
   看到了事实、效果、尚需决定的事项，以及建议与下一步；仅保存文件路径不足以代表已经展示。
4. 人工明确批准既有 Scope 时，Agent 用 `record-parity` 记录对应范围、审核包、展示页和批准原文。
   仅确认事实时维持 Scope 待批准。审核包已满足该阶段时复用同一次明确决定，不另加审批轮次。
5. 每次变更后用 `status/resume` 重新校验。它同时给出复用候选、失效原因和重测建议。独立的后续 UI、
   实现视觉与交付要求仍按原阶段执行，审核包自身不会创建新的 Gate 或运行执行器。

## 数据位置

`evidence-ledger.json.review_package` 使用 `harness_review.template()` 生成的模板：

```json
{
  "version": 1,
  "id": "",
  "status": "pending",
  "android_snapshot": null,
  "input_refs": [],
  "evidence_ids": [],
  "effects": [],
  "open_questions": [],
  "presentation": null
}
```

`ready` 需要稳定 ID、与 manifest.android 相同的 root/branch/HEAD/工作树指纹、至少一个输入引用和
至少一个有效 Evidence ID。Scope 引用的 Evidence 必须全部包含在此包中；包不复制另一套事实正文。

`input_refs` 每项为 `{kind, reference, artifact?}`；kind 使用 `user_input`、`source_entry` 或
`provided_material`，reference 指向实际用户信息、源码入口或既有材料。可选 artifact 是绝对路径与
SHA-256 文件记录，限当前 Android/Harmony/artifact roots。

`effects` 每项包含 `id`、`kind`、`description`、`evidence_ids`、`artifact`。文件必须位于 artifact_root，
存在、非空且哈希匹配。kind 的含义：

- `device_capture`：展示时声明为当前运行采集，还需 `platform: android|harmony` 及匹配该平台基线的
  `source_snapshot`。该分类不会代替质量模块对安装包、设备会话及截图来源链的验证。
- `historical_reference`：历史或版本未核对材料，供人理解，不冒充当前源码/包的运行证明。
- `source_derived`：源码推导原型，明确显示“非真机截图”，不代替 Android 运行帧或后续视觉审批。

没有效果图时如实展示缺口。Agent 可继续源码查证并提供明确标注的推导材料；是否满足后续 UI 状态
清单，由既有 UI Gate 判断。

`open_questions` 保留问题及调查记录：

```json
{
  "id": "Q-1",
  "question": "仍需业务决定的具体问题",
  "status": "open",
  "blocks_scope": true,
  "investigation": {
    "searched_paths": ["已经检查的模块或文件"],
    "queries": ["实际使用的关键词或符号"],
    "candidates": [],
    "findings": "已有证据支持的调查结果",
    "remaining_gap": "源码无法裁决的剩余缺口"
  }
}
```

无候选时保留空 candidates 和实际 findings。解决后使用 `status: resolved` 及非空 `resolution`，保留
原调查记录；审核页只提出仍为 open 且阻塞当前 Scope 的问题。`blocks_scope` 默认 true；仍阻塞 Scope 的问题未解决时，
已有批准字段不会使 Scope 通过。只陈列当前需要决定的事项，不要求人重复解释已确认内容。

## 展示与人工决定的绑定

`package_digest(evidence, parity, manifest)` 绑定 run/feature、Android 基线、包输入与效果、所引 Evidence、
未决事项、Scope items（含 Acceptance）、UI scope 及 scenarios 的业务语义。

摘要不包含 presentation、包 pending/ready 标记、无关检索笔记、未被引用的 Evidence，也不包含 scenarios
的 fixture 执行就绪状态与 source_files 实现哈希。测试准备和实现后的文件变化由质量/恢复合同处理，
不会单独要求重新审批业务范围；改变 actions、assertions 或范围仍使摘要变化。

实际展示后，`presentation` 记录：

```json
{
  "thread_reference": "实际展示所在任务与消息引用",
  "presented_at": "实际展示时间",
  "package_sha256": "package_digest的结果",
  "artifact": {"path": "/absolute/artifact_root/review-page.md", "sha256": "页面文件哈希"}
}
```

展示页可包含内容摘要；presentation 不进入自己的内容摘要，避免循环哈希。Scope 批准另绑定该页记录。
只有获得真实人工 Scope 批准后，在原 `parity-matrix.json.scope_approval` 中补充：

- 原有 `status: approved`、`basis`、`approved_at`。
- `decision_scope: scope`、`reviewer_kind: human`、`reviewer`。
- `approval_reference` 与 `approval_evidence: {path, sha256}`，引用并保留实际人工决定原文。
- `review_package_id`、`review_package_sha256`，对应当前审核对象。
- `presented_artifact`，精确等于 presentation.artifact。

事实确认使用 `decision_scope: facts` 且 Scope 保持待批准。Agent 推荐、自审、没有回复都不生成 Scope
批准。源文件、所审结论、Scope/Acceptance/UI 状态或展示页变化后，旧绑定不能代表对新对象的批准。
文件哈希只校验原文和对象未变化；调用者仍负责真实消息来源，JSON 字段本身不能证明外部用户身份。

## 恢复与按影响重测

`recovery_plan` 只读返回建议，不改 run、收据或阶段：

- `reusable` / `invalidated`：原收据复用候选与失效原因；最终阶段仍以完整 evaluate 为准。
- `changed_file_acceptance`：由 traceability 的 Parity 映射及唯一的 `parity.scenarios[].source_files`
  推导文件到 Acceptance 的关系。
- `retest.acceptance_ids` / `scenario_ids`：受影响项，加上场景的 mandatory_regression。
- `retest.blocked_fixtures`：使用 `harness_execution.fixture_readiness` 校验，不能仅凭 fixture.status
  自报 ready。缺 fixture 不触发执行，也不变成 PASS。
- `independent_review`：使用执行模块的独立复核验证器，绑定当前场景、执行结果和源码；本模块不复制
  reviewer/implementer 身份规则。
- `lineage`：保留原 run_id；源基线或目标分支发生变化时建议明确复核基线/谱系，不自动创建平行 run。

调用者可提供 `current_snapshots.harmony.changed_files`，路径使用 Harmony 根下的相对路径或绝对路径，
代表本次待评估差异。快照漂移但缺少完整变更清单、存在无法映射的新文件或非法映射时，
`unknown_impact: true` 并保守列出全部非 defer Acceptance。`unmapped_acceptance_ids` 明示缺场景映射的项。
历史操作 stdout 重放仍需重新运行 status/verify 判断当前新鲜度。

模块公开函数只使用标准库，可由 runpy 加载。格式错误抛出 ValueError；有效 JSON 的缺口返回
`[(code, message)]`。审核包及恢复建议不执行 Git、设备、模型、安装、构建或迁移命令。
