# 执行前依赖与自主续行

完整迁移在查证和方案阶段读取本页；恢复任务时沿用原 run 的计划、授权和有效证据。
目标是让 Agent 完成所有已授权且可执行的工作。真实外部条件只阻塞依赖它的场景，工具错误由 Agent
先修复。方案阶段一次展示具体账号操作、数据替代和无法自动解决的条件；不在每个点击前重复确认。

## 方案阶段集中盘点

用 `runtime --action execution-plan --input PLAN.json --operation-id ID` 保存计划。完整字段见
[execution-plan.schema.json](../schemas/execution-plan.schema.json)，真实用户原话作为 artifact_root 内
哈希绑定的 evidence；计划本身不代表用户批准。已有本会话授权可直接登记，不要求再签一份确认。
口令、验证码、token、银行卡等秘密留在设备或本机凭据系统，计划只保存账号别名和凭据位置引用。

| 依赖 | 先自行完成 | 替代和真正需要人工的边界 |
| --- | --- | --- |
| Android/Harmony 连接、前台与息屏 | 枚举设备、选择明确 serial、检查安装版本、前台和采集能力；在允许范围内唤醒、导航 | 密码锁、USB 首次授权只能本人处理；继续离线合同测试、实现、构建和文档 |
| 登录、身份、系统权限 | 复用当前会话，查真实权限分支和账号角色；普通授权对话按已确认用途处理 | 短信、扫码、人脸、实名认证只挂起对应项；游客/空态真机加隔离 mock 验证其余状态 |
| 内容、分页、开关、本人/客态、特殊卡片 | 查接口与已连接 Android 的真实条件，建立可复现数据条件 | 无样本、账号空数据、不可造失败时生成 synthetic fixture；正常空态仍须验证 |
| 写入、发布、删除、消费 | 方案中列明账号别名、目标对象、操作类别、恢复动作、累计金额和币种 | 沿用授权；未授权/超额度时优先 mock；发送结果不明先查询结果，避免重复写入或扣费 |
| 网络、接口、服务端灰度、直播时间窗口 | 检查配置和实际响应，按新证据改变诊断策略，记录有界尝试 | 契约/状态可 mock；真实协议兼容与线上结算仍标注未验证，不能把 mock 当真实服务成功 |
| SDK、HAR、依赖、签名、资源、工具链 | 按项目配置发现工具，修正路径/缓存/编译问题，复用已有合法签名和资源 | 必须本人取得的证书/权限只阻塞相关构建；推进源码、资源和离线验证 |
| 工具异常、截图窗口、证据绑定 | 修复解析/路径/登记，先复用有效截图和执行收据；预检查完成后才触发瞬时状态 | 源码/包未变仅重做失败步骤；变更后按影响重测及 mandatory_regression，不改旧证据哈希 |
| Scope、UI、最终差异审核 | 提供具体可审结果，集中列出所有已知决定；复用仍有效的原决定 | 初始方案不预先接受未来未知差异；确有新增业务决定时一次展示，继续其他独立工作 |

每个 dependency 使用稳定 ID，列出 `scenario_ids`、实际状态、原因和恢复条件；`repairable`
写明具体 `recovery_action`，执行后递增 attempts，默认最多 2 次、上限 3 次。次数用于防止无变化
重复操作，不意味着尝试两次后就把问题交给用户：先改变策略、查 Android、使用允许替代，再汇总真实缺口。
重试耗尽后调度 `revise_dependency_strategy`，由 Agent 检查证据并选择替代；只有查明确需外部条件，
才登记 human/unavailable 和可判断的 condition。保留累计尝试记录。证书等公共依赖同时填写
`blocked_actions`（如 `["complete_build"]`），挂起受影响的公共任务，继续静态检查等独立项。
仅缺 Android adb 不代表 Harmony 构建受阻，按实际依赖填写，避免扩大挂起范围。
执行计划覆盖全部 canonical scenario。更新依赖状态不改变已批准的业务合同；业务范围变更仍走原门禁。

## 鸿蒙调试设备准备

开始执行实现任务或恢复设备调试时，选择明确的 hdc 与 target，先调用
`runtime --action device-prepare --input DEVICE.json --operation-id ID`。输入为
`{"device":{"hdc":"/absolute/sdk/hdc","target":"HARMONY_SERIAL"}}`。该入口不依赖构建完成；
只读盘点、status/resume 和用户暂停时不修改设备。多设备时使用本次明确选定的调试手机。

准备流程读取 `hidumper -s PowerManagerService -a -s`，记录原 Timeout/OverrideTimeout；
需要调整时执行 `power-shell timeout -o 7200000`，然后回读确认生效，单位毫秒。
受控安装前和首次 device-step 也会兜底准备，同一安装会话复用收据。每次开始新的调试批次、
手机重启或手动改过息屏设置后，使用新的 preparation operation ID 重新检查；同一 ID 不重复执行。
每条设备命令最多等待 5 秒，读取失败时保留原设置；设置或回读失败记录 warning，继续独立工作。
设置成功只表示自动息屏超时为两小时，不代表已解锁，也不能阻止电源键或安全策略锁屏。

自动息屏、锁屏、播放器生命周期等需要特定超时的验收，在所有相关 device-step 请求中传
`"screen_timeout_policy":"preserve"`，由该场景显式布置超时并验证真实锁屏行为。
完成专门场景后用新的 device-prepare 恢复两小时调试设置。调试结束需要恢复原设置时，依据
准备收据：原 OverrideTimeout 非负则用 `power-shell timeout -o 原值`，否则用
`power-shell timeout -r` 恢复系统默认；不要把调试准备记成锁屏测试通过。

## 缺账号和空数据

在 Scope 确认前拆开证据层级：协议、列表状态、游标、去重、失败回滚为 `contract_executed`；
点击命中、枚举控件、ArkUI 渲染、原生播放器和生命周期为 `device_observed`。不要先把所有场景
承诺成真机，再在验收末尾临时更换方法。

Agent 根据源码/接口构造 fixture JSON：`schema_version:1`、`record_type:harness_fixture`、
`fixture_id`、`status:ready`、`synthetic:true`、`data`。数据覆盖成功、空、分页、重复、错误、身份及
必要的内容类型。执行计划场景行保存 `mock_fixture:{path,sha256}` 和 `mock_boundary`。
然后调用 `runtime --action prepare-fixtures --input REQUEST.json --operation-id ID`，请求为
`{"scenario_ids":["S-DATA-PAGE","S-DATA-FAILURE"]}`。只更新 fixture 引用与就绪状态，保留原断言、
required_execution_kind、历史失败和审批。准备 fixture 不是测试通过，随后必须运行实际生产 VM/
Repository，并登记 typed execution/observation。

隔离 mock 不请求真实写入接口，不注入发布包、不修改生产返回值来制造成功。它不需要账号登录或
消费授权。原生界面仍在设备上验证；若要给原生 UI 注入测试数据，使用工程明确隔离的测试入口或
测试构建，记录 synthetic 来源。设备场景另附 `injection_recipe` 文件记录，JSON 包含
`test_only:true`、`release_injection:false`、具体 steps 与 cleanup 字符串数组，并绑定
`production_smoke_scenario_id`：它必须是无注入的独立 device_observed、mandatory_regression 场景。
prepare-fixtures 准备这些数据，设备执行器按项目 recipe 注入并实际观察，随后清理、执行正常启动
验收。它不会把设备场景改成合同 mock，也不会直接运行 recipe 中的文字。没有原生证据时保留缺口。

关注动态示例：游客空态和列表切换用真机；无内容时的分页、本人菜单、发送 ACK、失败回滚用
隔离 mock。礼物按钮必须逐个点击并检查显示值→输入值→请求值，不能用直接设置数量代替；
播放器验证切 Tab、刷新同 ID、进房返回、前后台和旧实例回调。后台 10 秒不等于密码锁屏验证。

## 疑难点触发 Android 真机对照

当源码/录屏与实现冲突、点击区域或菜单枚举不清、播放器/生命周期难复现，或同一问题反复无进展：
先检查已连接 Android，写一个明确问题和最小操作序列，在同账号条件、同业务状态下采集前后图、
UI 树及版本。来源端实际行为和 Harmony 观察并列，查清条件再修改，不让用户替 Agent 手测。

`runtime --action android-reference --input PROBE.json --operation-id ID` 支持 observe/tap/swipe/
back/launch。不依赖 Harmony 已构建，可用于首次需求查证。显式选择 adb、serial、package；多设备
不默认使用第一台。request 必填 question、expected、state_id、account_state、device、action、effect。
这些是观察目标，不是写入业务通过结论。

```json
{
  "question":"礼物快捷数量是否为100，点击后输入值是否同步",
  "expected":"按钮显示100，输入框为100",
  "state_id":"dynamic-gift", "account_state":"沿用当前账号，未消费",
  "device":{"adb":"/absolute/sdk/adb","target":"ANDROID_SERIAL","package":"com.example.app"},
  "action":{"kind":"tap","points":[120,420]},
  "effect":"navigation", "timeout_seconds":30, "capture_count":3
}
```

截图 burst 在操作后立即执行，包信息和 UI 树采集不插在操作和首帧之间。真机版本信息不能证明
它由当前源码构建，因此默认 `source_build_equivalence:unverified`；记录并解释源码、开关与运行
差异，不能直接覆盖源码事实。截图和 hierarchy 用于候选查证，经核对后通过 record-evidence
引用；Android 观察不替代 Harmony 验收，也不提升任何 Gate。

将待处理探针写入计划的 `android_probes`（id、scenario_ids、trigger、request），resume 会给出
`collect_android_reference`。相同 operation ID 返回原收据，不重新点击；动作后超时保存 in_doubt。
先观察并查清结果，再用同入口提交 `reconcile_operation_id`、finding、evidence，追加核对记录；
原操作不改成成功、费用预留不自动返还。只读观察仍可执行。
探针错误先诊断；确认确需本人或外部条件后，更新该 probe 的 status=blocked、reason 和
resolution_evidence，继续其他独立工作。查明问题后用 resolved 和真实结论证据收尾；变更
操作序列需新的 operation ID，不能复用旧收据冒充新观察。
采集 completed 或未决动作已核对后，进入 `analyze_android_reference`，比较原图、源码与 Harmony，
用 resolved 和结论证据完成探针。采集完成本身不代表问题已解决。未完成探针挂起关联场景及依赖
这些场景的后续执行，其他独立场景继续；失败收据保持原状，核对记录推进分析而非重复点击。

## 执行与结束

每批后严格 resume：先核对未决动作，再处理准备、修复、Android 探针及独立场景。工具错误
不直接转成需要用户输入；用户问进度不改变当前完整迁移目标。机器返回可执行项时用 commentary
汇报并继续，只有本次目标完成、明确暂停，或独立工作做完且只剩本人/外部条件才结束。
`runtime wait` 检查全部可执行任务，包括构建、静态检查、诊断、收据核对和收尾；存在其中任一项
即拒绝全局等待。用户明确 pause 始终优先。计划附件丢失或合同变化时进入 `repair_execution_plan`，
恢复原证据或追加有效修订；继续不依赖该计划的工作。验收中已挂起的问题保留预算与条件约束，
取得新证据后按验收 reopen 流程恢复，不由预检自动重启。

真正等待前集中列出剩余条件、已完成的独立工作、恢复入口和未验证边界。密码锁、OTP、人脸、
尚未授权的新业务影响、明确预算上限或用户暂停仍可能中断对应操作。CLI 没有后台唤醒能力；
宿主退出或会话结束后保留运行状态，下一次调用 resume 重新核对并续行，不承诺自动唤醒。

计划存在 runtime sidecar，版本历史追加保存。它调度工作、不执行保存的 shell、不授予新权限，
也不替代现有门禁。旧 run 可只读检查，无计划时给出补齐建议，不因升级重问所有批准。
最终报告读取 `recovery.verification_boundary`，分别列出设备/合同场景、未验证项、视觉自动结果、
人工差异结论和 Git 状态。保留历史报告，并在交付入口明确最新报告，避免历史“当前状态”误导。
