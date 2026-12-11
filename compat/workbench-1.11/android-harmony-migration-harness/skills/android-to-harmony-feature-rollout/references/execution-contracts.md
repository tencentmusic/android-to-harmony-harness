# 执行与行为契约

统一引擎同时保留记录/Adapter 能力和严格迁移门禁。命令、字段及门禁版本以当前
`capabilities` 和 `start` 生成的 JSON 模板为准；不能只补版本标记就宣称通过。
当前 `unified-harness-v2` 的 `harness_quality_version=1` 加强原有证据验证，不新增命令、阶段、初始
必填项或人工审批轮次。Agent 维护模板和引用，人审业务决定。

## 执行纪律

`manifest.execution_policy` 使用：

- `mode: "strict"`
- `status_heartbeat: "after_each_evidence_scope_or_code_batch"`
- `mcp_policy: "wiki_first_then_codegraph_then_targeted_local"`（存量 run 可读 `local_first_then_targeted_remote`）
- `max_changed_files`：默认 80，允许 1–10000 的整数。

Agent 在每批证据、范围或代码工作后更新进展；策略字段本身不是实际执行心跳的证据。
Android 查证：先 fxwiki catalog/code_map（`wiki_read`），再 CodeGraph，最后在 Android 仓定点确认；
禁止开局全仓 rg。详见 `references/fxwiki-android-discovery.md`。

`evidence-ledger.json` 的 `retrieval.policy` 与 `mcp_policy` 对齐（wiki-first 或 legacy local-first）。
`local_attempts` 每项记录唯一 `id`、`tool`（`wiki_read` / `rg` / `git` / `source_read`）、`question` 和
`result`，记录真实调查，不能编造。
远程查询继续遵守既有预算、索引新鲜度及分层检索要求，详见
[运行时契约](harness-runtime.md)。

## Android 行为与 UI 交互

非延期 parity 项的 `behavior_contract` 必须逐项填写非空字符串数组：

- `preconditions`、`inputs`
- `state_transitions`、`side_effects`
- `failure_and_retry`、`exit_and_reentry`

这些是从 Android 代码和真实证据确认的行为，不是凭名称推测。若某项确实不适用，
明确写出不适用的原因。调查结果仍先在当前任务提交人工审核，遵循
[先取证再确认](evidence-first-discovery.md)，不能把填完字段当成人工批准。

每个 UI 状态的 `interaction_contract` 包含：

- `surface_kind`：`page` / `dialog` / `sheet` / `overlay` / `embedded`。
- 非空文字 `content_tap`、`outside_tap`、`back_or_escape`。
- 非空数组 `primary_actions`。

它约束点击、返回及弹层等交互，而不只是静态截图相似。保留原有编码前 UI 审批和实现后三方视觉审核。

## 原子场景与执行证明

填充唯一的 `parity.scenarios`，将以上行为拆成入口/前置条件、actions、assertions、Acceptance、
执行类型及 fixture。详细字段、执行文件、结构化观察与独立复核读
[execution-evidence-contract.md](execution-evidence-contract.md)，不要另建平行场景编号。
fixture 可先 missing/blocked；执行前必须有内容、身份、路径和哈希有效的真实 fixture，ready 标签不够。

`record-static` 保留静态审计；`record-device/record-functional` 消费绑定场景的执行记录。正则找到方法、
源文件改名成日志或自报 assertion passed 不能成为设备/功能通过。独立复核要求不同实现者/审核者、
当前执行与断言的完整绑定；未访问路径、缺数据和缺观察保持阻塞，不以 false_positive 代替验证。
功能 case 可用唯一 `id=FC-001` 与 `acceptance_ids=["A-001"]`，允许同一验收项覆盖多个场景；省略
acceptance_ids 时兼容 case.id 就是验收 ID。device_observed 关联同场景/验收项的 device_case_id；
contract_executed 可省略它，但 feature 总体设备和视觉 Gate 不变。

## 查证与恢复

按 [review-package-contract.md](review-package-contract.md) 先在当前任务展示审核包，再记录人工 Scope
决定；确认事实不会批准 UI 或交付。`status/resume` 的 recovery_plan 按变更文件→Acceptance/场景列出
重测与 fixture 阻塞，unknown impact 时保守回归全部 required 项，加上 mandatory_regression。
它不执行测试、不提升阶段、不新建 run；完整 evaluate 仍是最终裁判。
按 [acceptance-continuation.md](acceptance-continuation.md) 消费逐项复测建议和 `continuation`：
`can_end_turn=false` 时继续执行已授权的下一步。用户问进度时简短回应后继续；可自行修复的工具错误
先修复，不能把它当作需要用户手测或停止的理由。恢复先复用有效证据，不默认全量重跑。
源码变更仍需新构建，并在新包上按影响验证；逐项建议不能豁免当前包要求，也不能改写旧执行 snapshot。

## 变更范围

`traceability-map.json` 的映射必须覆盖全部实际变更文件。需要排除时，在
`change_scope.excluded_paths` 记录真实变更路径、`basis`、
`reviewer_kind: "human"` 和 `approval_reference`，不得静默漏掉文件。

超过 `max_changed_files` 时，`change_scope.large_change_approval` 需有
`reviewer_kind: "human"`、`reviewer`、`basis`、`approval_reference`，以及有效的
`approval_evidence` 文件和哈希。提高预算或填写审批字段不代替真实人工授权。

## 旧任务

安装和只读查询不重写旧任务。现有显式升级命令可以补模板，但不会生成批准或通过证据；
缺少上述契约时应明确阻断。旧构建收据仍校验引擎脚本 SHA，新收据还绑定完整 `engine_files`；
视觉报告同样绑定引擎身份；UI 批准绑定所审证据/范围并重新校验组件合同。已审计的旧四模块完整
指纹可显式兼容，未知版本仍 stale；不改旧收据哈希，工具文案变化不要求重构建。原源码、包、日志、
截图和执行绑定仍按当前合同校验，兼容不能让已失效的业务证据通过。
兼容与维护边界见 [单一来源](single-source.md)。
