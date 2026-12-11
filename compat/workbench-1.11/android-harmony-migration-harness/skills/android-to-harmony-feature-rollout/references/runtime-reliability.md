# 有界执行、轻量进度与核心恢复

完整迁移的首次执行、恢复或工具故障使用本页。只读分析与 Harness 维护按用户当前请求结束，不自动开始完整业务验收。

## 执行顺序

1. 对已有业务 run 执行 `resume --run-dir <run>`，读取当前证据、required_current_package_scenario_ids 和 next；同源同包的有效执行直接复用。
2. 状态保存在 run 的 `.harness-runtime/state.json`，无需宿主任务绑定。普通 `resume` 只读恢复计划，不清除暂停/等待；只有明确继续或等待条件已查证满足后才执行 `runtime --action resume`。旧版保存的暂停/等待可只读兼容，新状态仅按 run 保存。
3. 普通进度查看用 `status --quick`。它只读已保存的验证投影与实时构建进度，不验证源码/外部证据，固定返回 authoritative=false、verified=false，不能据此宣称完成。需要判断当前门禁时执行严格的 `resume` 或 `verify`。`verify/finalize` 保存派生 checkpoint；五份业务 JSON 仍是事实来源。
4. 构建用 `run-build`，默认总时限 1800 秒、无输出时限 600 秒，可通过 `--timeout-seconds` 和 `--idle-timeout-seconds` 根据实际工程调整；参数放在最后的 `--command` 之前。日志直接落盘，`status --quick` 或 `runtime inspect` 可查看 PID、心跳、日志路径与运行时间。
5. 用 `render-docs --run-dir <run> --output-dir <四文档目录>` 同步事实区，再核对人工说明并执行 `finalize`。已存在的人工说明保留在 `harness:facts` 标记之外。该命令不审批、不执行测试，也不把账本 pending 改成 passed。

完成标准：最终交付仍需要完整、当前的 `delivery_ready`。轻量查询和 runtime 状态不能提升任何 Gate。

## 故障与恢复

- 构建超时、无输出超时和编译失败分别保存原因；中断会终止该构建自己的进程组并保留日志。构建开始与结束的源码快照不一致时，记录 source_changed_during_build，产物不进入有效包收据。
- run 的写锁最多等待 5 秒，超时报告 run_busy；用只读进度核对正在运行的操作，避免重复启动构建。
- 使用稳定 operation_id 重试已完成操作。命令完成收据已写入、journal commit 尚未追加时，重试会校验引擎、请求和账本，重新检查当前事实后恢复提交，不重新执行 delegate。只有 started 而没有完整可核验结果时保持 in doubt，先 `runtime --action inspect` 查看日志和现有收据。
- 核对确认未决操作应放弃时，先在 artifact_root 保存核对记录（实际进程/副作用、已有输出与后续处理），再执行 `runtime --run-dir <run> --action abandon-operation --operation-id <原ID> --reason <依据> --evidence <核对记录> --reviewed-by <实际核对者>`。它将原操作记为 failed 并保存记录哈希，不执行命令、不更改五份账本、不授予通过；未知副作用仍未查清时不能使用。随后 resume 重算，并补记真实源码/设备变化；如果需要重试，明确新 operation_id。完整 outcome 的操作优先走原 ID 恢复提交。
- 最后一条 journal 记录被截断时，先保留现场。`runtime --action repair-journal` 仅处理末尾无换行且 JSON 不完整的记录，先备份完整原文件并验证前缀哈希链，再修复尾部；完整记录的哈希错误、前缀损坏继续拒绝。
- 调度状态使用独立小锁，pause/wait 不等构建写锁；普通状态与结项检查若发现运行中或未提交操作，必须先核对原操作，不能用旧的完成结果结项。同一 finalize operation_id 的重放也重新核对当前事实。
- 用户暂停时保存 `runtime --action pause --reason <实际暂停要求>`。没有其他独立可执行工作且需要真实业务决定或外部条件时保存 `runtime --action wait --reason <准确原因> --condition <可恢复条件>`。这些是调度事实，不是通过收据；条件未满足时不自行恢复。用户明确继续或条件已被查证满足后执行 `runtime --action resume`。

源码改变后的影响建议与新包执行要求分别列出。当前版本不继承跨包执行：required_current_package_scenario_ids 是必须取得当前包执行的清单。不能把“只影响一项”表述成“最终只需执行一项”，也不能修改旧收据哈希。未知影响仍扩大回归。

## 核心负责决策，Agent 负责执行

普通 `status/resume/verify/finalize` 读取相同的运行事实：未决 journal 操作、暂停/等待状态、质量门禁和逐项工作计划。读检查遇到写锁时立即返回 run_busy，避免读取写入一半的账本。合法写操作内部核验只排除自己的未提交事件，其他未决操作仍阻断。

一项失败时按逐项依赖继续独立工作，失败项保留诊断。只有全部可执行工作已处理、确实需要外部条件时才保存等待；不能为了停止而把任意失败标为全局等待。暂停/等待不改变质量证据，恢复状态也不授予通过。

本包不注册宿主生命周期回调，也不提供后台唤醒。Agent 在当前对话内按下一步持续执行；应用退出、对话停止或机器关闭后，下一次执行从明确的 run 路径读取保存状态，不重新开始整轮验收。不要把核心恢复能力描述为能够强制宿主继续对话。

## UI 测试可行性

在 `review-ui` 之前执行 `visual-preflight --run-dir <run> --visual-regions <json> --baseline STATE=PNG --prototype-render STATE=PNG`，为每个状态重复提供图片。检查状态、帧、viewport、遮罩、ROI、组件覆盖与可执行断言。2px ROI 和缺少比较器的断言会明确要求修复；这项预检不追溯改写已经批准的历史视觉结果。

动态内容优先准备可控 fixture；ROI、遮罩与人工可接受差异按既有视觉合同审定。不得为提速遮掉关键 UI 或修改自动分数。
