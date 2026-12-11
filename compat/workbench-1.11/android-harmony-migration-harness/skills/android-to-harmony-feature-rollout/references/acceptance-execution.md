# 连续验收执行合同

首次开始完整验收、恢复验收或处理验收缺陷时，先 `resume`，检查
`recovery.acceptance` 和 `recovery.continuation`。尚未启用执行预算时，通过下面的 configure
事件启用一次。维护、只读分析和历史任务状态检查不自动启用，不改写旧业务账本。

## 执行循环

1. 选择 `pending_actions` 中可执行的独立项。先检索通用设备步骤与项目已有能力，确认条件及
   必需观察，准备好取证后再触发动作。首次缺观察可归类 `evidence_missing`。
2. 为该场景记录 start，写明问题分类、假设、诊断策略、下一动作和费用预留。
3. 执行、诊断或修复，用 finish 保存发现与真实证据。候选修复仍需正式用例和门禁验证。
4. 调用 `resume`，按当前计划继续。用 commentary 报告进展，不以进度汇报结束可执行工作。
5. 全部剩余项暂挂时完成收尾记录，说明未通过项、原因与恢复条件。`blocked_with_gaps` 允许
   本轮结束，但不表示验收通过；用户明确要求停止收尾时才登记 `closed_with_gaps`。

模型负责诊断、修复和有依据的自检；引擎保存事实、计算预算、过滤计划。没有后台唤醒服务；
宿主退出后需再次恢复原 run。不得向用户声称对话结束后仍在执行。

## 事件入口

所有事件使用 `runtime --action acceptance --input EVENT.json --operation-id STABLE_ID`。
输入 JSON 是数据，使用文件工具写入，避免把业务文字拼成 shell。相同 ID 与相同原始输入幂等，
换内容需新 ID；同一问题固定使用原 scenario ID，通用故障使用 capabilities 中的 gate lane。
每个场景合并统计尝试，改问题名、切包、恢复对话都不重置次数。

```json
{"kind":"configure","policy":{"max_attempts":5,"max_no_progress":2,"issue_seconds":1800,"run_seconds":14400,"max_spend":0,"score_threshold":80}}
```

时间值是首版可配置默认值，不是实测最优值。configure 后策略冻结；结束本轮不重置预算。
计时覆盖已登记 attempt 的有效执行区间。`runtime pause/wait/resume` 自动追加 clock 事件，暂停、
外部等待及 phase=wait 不消耗执行预算；未结束且仍 active 的 attempt 持续计时。
`phase_seconds` 统计实际执行，`excluded_wait_seconds` 单列等待，不能把它当整次迁移耗时。
历史漏记暂停可追加 timing_reconciliation（issue_id、attempt_id、excluded_intervals 起止秒、
reason、evidence）；区间必须落在原 attempt 内，重叠区间只扣一次，原事件和预算保持不变。

正数 max_spend 必须附 `spend_authorization`（明确累计额度的用户原话引用）和
`authorization_evidence`（下述文件记录数组）。金额单位在同一 run 内一致；单次估价不等于
累计授权。默认零费用，达到费用上限仍可继续免费独立工作。超过原预估也要如实登记 actual spent。

```json
{"kind":"start","issue_id":"S-001","failure_kind":"product_bug","hypothesis":"透明浮层拦截底栏点击","strategy":"检查浮层命中与可见范围","next_action":"采集布局并定位点击处理器","phase":"diagnose","reserved_spend":0}
```

failure_kind 为 product_bug、evidence_missing、fixture_missing、tool_error、environment。
一次尝试是一轮有明确假设的诊断、修复或补证及验证，不是一个点击或工具调用；常规多步骤
观察放在同一次 attempt。失败后改策略再重试；两次无进展提前暂挂，最多五次。

```json
{"kind":"finish","issue_id":"S-001","attempt_id":"上面 start 的 operation-id","outcome":"candidate_fixed","progress":true,"finding":"命中范围修正，底栏点击产生预期响应，等待正式回归","spent":0,"evidence":[{"path":"/absolute/case/observation.json","sha256":"实际文件哈希"}]}
```

outcome 为 improved、unchanged、candidate_fixed、blocked、tool_failed、interrupted。
记录必须引用 artifact_root 内非空且哈希匹配的证据。finish 不会把业务用例写成 passed。
尚未 finish 时恢复，先检查实际结果并补 finish，不重新触发未知副作用；device-step 若中断，
finish 还必须用 `reconciled_step_ids` 明确列出已检查的未决操作。费用预留在完成核对前不会释放。

缺外部条件时记录 `block`，提供 issue_id、reason、condition、evidence。条件实际改变后可
`reopen`，同样提供原因、条件与证据；解除外部等待和无进展连续计数，但保留累计尝试、费用和时间。
达到五次或时间预算不会因 reopen 解除。原问题及依赖项保持未通过，独立项继续。

## 共用设备步骤

`runtime --action device-step --input STEP.json --operation-id STABLE_ID` 复用 Harmony hdc
执行和采集能力。目标、包名、ability、hdc 路径来自项目配置，不硬编码维护者设备或账号。
先使用已有 `capture-screen --prepare-installation` 建立当前包的受控安装会话；安装仍沿用已有授权。

```json
{"issue_id":"S-001","attempt_id":"attempt-001","installation_session_id":"已有受控会话ID","device":{"hdc":"/absolute/sdk/hdc","target":"DEVICE_ID","bundle":"com.example.app","ability":"EntryAbility"},"action":{"kind":"text_tap","text":"目标Tab"},"effect":"navigation","timeout_seconds":30,"reserved_spend":0}
```

支持 observe、text_tap、tap、swipe、back、home、launch、wait_for_text；坐标动作使用 points
数组（tap 两个、swipe 四个整数），文字动作必须唯一匹配可见节点。优先按文字定位，动态页面
使用有超时的条件等待。action 数据不执行任意 shell 或保存的脚本。
瞬时加载/过渡状态使用 `capture_count:1..20`，在动作后立即连续采集，再获取完整 UI 树；
`transient_captures` 保留原图与时间，仍是候选证据，不冒充受控视觉验收收据。

observe/wait_for_text 使用 effect=read_only；页面导航 navigation；账号写操作 account_write，
公开发布 publish，删除 delete，消费 paid。写入/消费必须匹配 execution-plan 中的 authorization_id、
account_ref、target_ref 和 scenario；消费附 currency 及整数最小货币单位预留金额。
Agent 如实分类，所有步骤累计不得超过 run 授权与 attempt 预留。工具无法从按钮文字
自动判定商业副作用。相同 operation ID 不重放；未知执行结果需先核对，换 ID 不能作为恢复手段。

每步记录命令、进程、前后布局和截图、包与安装会话关联、耗时及失败现场。这是原始候选观察，
可选 log_tag 限定采集业务日志。一次修复可在同一 attempt 内构建并复测新包；步骤绑定当时的
当前包，保留 attempt 起始来源，旧操作 ID 不能冒充新包执行，也不会为复测额外增加修复次数。
不自动生成业务 PASS，也不替代 compare-visual 的受控截图来源链。Android 对照取证、提前
收集执行边界、缺数据替代见 [execution-preflight.md](execution-preflight.md)。
正式设备/功能结果仍通过 record-device/record-functional 登记，按原动作与断言合同验证。

## 模型自检评分

使用 kind=score，绑定 canonical `state_id`、业务 `region`、`rubric_version:1`、reviewer，
confidence 为 high/medium/low，functional_status 为 passed/failed/unverified，
critical_findings 列出关键问题。dimensions 必须有 layout（30）、content_resources（25）、
visual_style（25）、state_feedback（20），每项提供 score、具体 reason 和 evidence。
每轮先看当前证据再看历史分数；标明可观察差异、原因和下一次验证方式，不能为达到阈值反向给分。

80 分只作优化候选线。功能失败、关键问题或非高可信度时不会得到 candidate_meets_target；
即便候选达标，也不替代原视觉、人审、功能和交付门禁。评分不会停止必要修复或提升阶段。
源码/包或证据变动会标记评分不新鲜；动态背景可排除像素比对，但整体遮挡与触摸仍必须检查。

## 统一收尾

kind=closeout，每项都有 item、status（done/not_applicable/pending）、reason 和 evidence：

| item | 必须交代 |
| --- | --- |
| knowledge | 知识库更新结果及文件位置，或具体不适用原因 |
| normal_start | 正常启动入口和观察；done 时 debug_override 必须是 false |
| configuration | location、default_value、normal_entry；开关位置、默认值与入口 |
| git_delivery | branch、head、commit_status、merge_status；如实区分未提交、已提交、未合入 |
| acceptance_report | 报告、通过项、遗留项及恢复条件 |

收尾登记是交接证据，不授权自动提交、合入或发布。缺记录、pending、源码/包或证据失效均不能
delivery_ready。not_applicable 必须有依据；“没测到”应为 pending。用户明确直接结束时，
kind=close、disposition=closed_with_gaps、reason、evidence 保存实际决定；再继续时先登记
kind=resume、reason、evidence，再按原 runtime pause/wait 状态恢复。完整通过仍仅由 finalize 判定。
