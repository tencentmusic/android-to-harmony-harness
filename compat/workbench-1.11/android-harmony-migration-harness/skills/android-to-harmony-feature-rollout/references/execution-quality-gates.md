# 大功能迁移执行质量门禁

实现或端到端模式在修改业务代码前读取本文件。它解决的不是 ArkTS 写法，而是“代码看起来做了、用户却无法使用”的交付偏差。

## 1. 任务语义表

先把用户原话拆成四类：

| 类型 | 示例 | 执行动作 |
| --- | --- | --- |
| 硬性约束 | “只要一个总开关，默认开” | 原样进入需求、方案、代码和验收 |
| 业务目标 | “把这个房型同步到鸿蒙” | 拆成端到端功能树 |
| 举例/假设 | “比如可能禁止送礼” | 作为搜索线索，用源码/录屏/协议证实 |
| 待确认问题 | “播放器是不是还不支持” | 检查真实 SDK/HAR；未知时标记阻断 |

出现“比如、可能、貌似、应该、我记得”时默认进入举例/假设，不把它转换成禁止或允许规则。用户明确说“无论旧端如何，本期必须……”时才是产品覆盖规则，并在材料中标明覆盖 Android。

## 2. 分支交付表

记录：

```text
target_branch:
target_head:
comparison_base / merge_base:
working_tree_before:
related_old_branch:
old_branch_is_ancestor:
actual_target_diff:
```

检查声称已完成的代码究竟位于哪个分支。旧分支、临时目录或未合入提交只能算参考；最终审查、构建和报告都以目标分支工作树为准。提交标题不能代替 diff 内容。

## 3. 证据矛盾表

每个冲突单独记录：

| 行为 | 用户描述 | Android 源码/协议 | 录屏/截图 | Harmony 现状 | 解释条件 | 结论 |
| --- | --- | --- | --- | --- | --- | --- |

优先寻找能同时解释证据的条件，例如服务端开关、登录态、主播/观众身份、房间玩法、横竖屏和接口返回。解释不了时保持待确认。录屏已经展示入口可见、面板打开或动作成功时，不能仅因后段未验收而把前段编码成禁止。

## 4. 可达链表

每个功能填写完整链：

| 功能 | 用户入口 | 展示条件 | API/消息 | 状态承接 | 最终动作 | 成功/失败反馈 | 清理/回流 | 状态 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |

状态只允许：

- `未开始`：没有目标代码。
- `骨架`：存在方法、常量、DTO 或注释，但路径不可达。
- `路径可达`：入口能走到真实动作，正常和失败态有承接。
- `降级可用`：路径可达，但结果能力低于 Android，UI 如实表达。
- `设备已验证`：在目标账号/房间/设备走通并留证据。
- `Android 等价`：直接证据证明关键状态与失败路径一致。

静态搜索至少回答：谁调用新增方法、谁读取新增策略字段、谁注册并消费新增 Socket 命令、谁使用 DTO、谁关闭异步请求和弹窗。零调用或零消费必须降为骨架。

Harness 中 `changes[].files` 必须是含 `path / locator(path#symbol) / sha256 / kind` 的文件 record，不能是
路径字符串。`modified` 必须真实处于当前比较基线 diff；`preexisting_reuse` 必须写复用依据。每个非延期
Parity 恰有一条 reachability record，七阶段 `entry`、`condition`、`data_or_message`、`coordinator`、
`final_action`、`feedback`、`cleanup` 都有说明和独立的当前文件哈希证明。

## 5. 异步身份与生命周期

房间、页面、账号或列表项可切换时，每次异步回调同时校验：

1. 请求代次仍是最新；
2. 返回的业务 ID 等于请求目标；
3. 当前选中项仍是该目标；
4. 页面/组件仍 active；
5. 总开关和权限上下文没有失效。

Socket 复用身份至少包含连接类型、业务房型和房间 ID；正在获取地址的 pending 连接也参与去重。切换目标时创建未解析的新缓存对象，不能继承上一目标的类型、开关、权限或收礼人。

## 6. 反证审查

实现完成后进行一次独立反向检查：

- 对每条“必须隐藏”，搜索 Android 中显示它的分支，并解释为何当前条件不命中。
- 对每条“已支持”，从 UI 入口开始追踪，确认不是只存在未调用方法。
- 对每个 fallback，确认没有展示 Android 最终成功态。
- 对每个远程开关，确认入口、深链、列表/滑动和重连使用同一规则。
- 对每个 Socket 命令，确认房型、注册、解析、当前对象校验、动作和清理均存在。
- 对每份文档，确认它描述的是当前分支，而不是废弃分支或设计稿。

## 7. UI 规格与人工审核 Gate

只要本次范围包含 Page、View、Dialog、可见状态或布局/主题变化，就必须在改 ArkUI 前完成：

1. 在 Scope 中锁定 canonical `ui_scope`：每个 state 绑定 ID、Android timestamp、账号/房间、主题、
   Evidence/Acceptance ID 和 required ROI ID；直播态、节目单、切换中及其他 Android 已证明状态逐项盘点；
2. 每个 state 的 Evidence 至少绑定一条 `recording_frame`/`screenshot` source：`artifact_root` 下真实可解码
   PNG/JPEG、path/hash、state_id 和 timestamp 全部匹配；
3. 基于 Android 运行态与本地 HEAD 恢复五角色渲染链：`controller`、`layout`、`renderer`、
   `resources_drawable`、`resources_values`，每个真实文件绑定 Evidence ID；
4. 生成独立 `UI Layout Spec`、每个 required state 的版本化 HTML、同 viewport prototype render、Android
   baseline 与 schema-v1 visual regions（frame metadata、required ROI、有限 masks）；
5. 目标工程已有主题、换肤和公共壳层优先于视觉 Skill 的通用默认值；
6. 向人工审核人展示规格、HTML/render、Android baseline、区域、证据来源与假设；Agent 自审不能代替
   人工批准；
7. 将人工批准原文/工单/对话导出到 `artifact_root`，达到 `scope_approved` 后用 Harness `review-ui`
   绑定 `approval_reference`、批准文件、证据、Scope/Parity 和全部 UI 产物 SHA-256；
8. review 的 state、frame metadata 和 ROI ID 必须精确覆盖 canonical `ui_scope`；文件变化、审核拒绝或
   收据不完整时退回 `scope_approved`，修订后重新审核；未经明确批准不得修改
   ArkUI 页面代码，也不得在实现后倒签批准。

纯协议/纯数据且确实没有用户可见 UI 时，可以由人工记录 `not_applicable` 和依据。`pending` 不阻断
Analysis-Only 在 `scope_approved` 交付材料，但会阻断 Implementation/End-to-End 进入 UI 编码。
HTML 只是视觉合同，不是 ArkTS、真实 Hvigor 构建、设备截图或 Android 等价证据。

详细合同见 [ui-spec-and-visual-review.md](ui-spec-and-visual-review.md)。

## 8. 实现后视觉与交互 Gate

设计原型审批和 ArkUI 实现验收是两个不同事实：

- `ui_prototype_approved` 只允许开始编码；
- `visual_parity_passed` 需要 Android 基线、已批准 prototype render、Harmony 真机截图、Harness 两组
  全图/ROI 报告和持久人工决定；
- 原型批准、ArkUI 已编码和 Hvigor 构建都不能填充实现视觉状态。

设备与实现验收只使用 `not_run / passed / failed / blocked_no_device`。每次执行绑定当前 branch/HEAD、
`run-build` 构建产物 SHA-256、设备和系统、账号/房间、时间以及截图/视频/日志。每个状态先执行
`compare-visual`，由 Harness v2 使用 `masked-windowed-ssim+mae` 计算 `android_to_harmony`、
`prototype_to_harmony` 及 required ROI；全图与每个 ROI 都要求 SSIM ≥ 0.85、normalized MAE ≤ 0.12，
调用者不得自报分数、阈值、metric 或通过状态。直播动态区可以大 mask，但至少保留 5% 可比区域，
canonical ROI 零遮罩。把三张图、ROI/mask 和报告展示给人并保存批准文件后，才可
执行 `review-visual`。`approved` 仍严格要求自动报告 passed；人工已明确接受报告中的具体视觉差异时，
使用 `accepted_with_differences` 和具体 `--difference-reason`，绑定真实人证及全部差异 ID，保留
自动 failed/unresolved，人工接受模式为 `human_accepted_differences`。未获接受或人工拒绝仍为
`needs_rework`；实际缺陷回到实现。缺来源、截图、状态、业务执行或安全检查不能通过此模式豁免。
无设备时记录 `blocked_no_device` 并停在 `build_passed`。
每个视觉状态独立绑定 source snapshot、HAP 和设备环境；设备 case 覆盖 Acceptance ID，功能 case
再指向同一已通过设备 case。任何声称 passed 的收据若快照旧、证据越界、字段缺失或关联不完整，统一
进入 `needs_rework`，`no_open_blocker=false`。

`blocked_no_device` 仍必须是可执行计划：绑定当前源码与包 SHA-256，填写计划设备/系统/账号/房间/时间，
列出逐条 `not_run` case、覆盖的 Acceptance ID 和取证要求。它绝不等于设备验证、视觉通过、功能通过或
Android 等价。

详细三方比对合同见 [ui-spec-and-visual-review.md](ui-spec-and-visual-review.md)。

## 9. 四文档与 Delivery Ready Gate

固定四份核心材料为 `迁移范围.md`、`鸿蒙迁移需求说明.md`、`鸿蒙技术方案.md` 和
`迁移验收用例.md`。技术可行性核查合并进技术方案；验收文档同时包含设计用例、逐条执行状态、实际
证据和准入结论。Harness 记录四个唯一角色、绝对路径、SHA-256、事实哈希和当前源码快照。范围、实现、
构建、设备、视觉、功能或文档变化后收据立即 stale。
四份 Markdown 均声明精确 Feature ID，并通过内容合同：范围逐字引用 Manifest 的 Android 入口、
Harmony 目标和全部 Parity 策略；需求说明列出全部 Parity/Acceptance ID；技术方案包含
`Model / ViewModel / View/Page / 接口 / 资源 / 路由 / 回流 / 构建 / 可行性`、每个 change id 与真实
改动路径；验收报告按 Acceptance ID 和四个 Gate 写实际状态，并引用包 SHA-256、构建日志、设备 case/
证据、视觉 state/capture/report 与功能证据。任意非空占位文件、旧报告或未链接文件不能充当交付物。

`delivery_ready` 的计算式是：

```text
build_passed
&& required_device_cases_passed
&& visual_states_approved_or_non_ui
&& required_functional_cases_passed
&& four_documents_fresh
&& no_open_blocker
```

交付前核对：

- 目标分支和比较基线已固定，`base...HEAD` 已复核。
- 证据矩阵没有未解释却被编码成规则的冲突。
- 每项声称完成的能力至少达到“路径可达”。
- 普通路径、目标路径、总开关关闭路径和未知类型路径都有结果。
- 异步、Socket、缓存和播放器完成切换/退出/弱网检查。
- 使用用户指定或项目 Profile 中的真实构建命令成功构建。
- schema-v3 静态收据位于 `artifact_root`、绑定当前源码快照，checks 至少含 `reachability` 和
  `negative conclusions`。
- 真实构建由 Harness `run-build` 执行，并绑定完整日志、规范化 Hvigor argv 和真实 ZIP 包 SHA-256。
- `run-build` 只信任 canonical DevEco tools 路径并绑定工具哈希；先移走旧目标包，只接受本次
  assembleHap/Hsp/App 重新生成的包，旧包复用不能通过。
- 四份核心文档已刷新，并在最终答复中逐一给出可点击绝对路径。

有阻断可以结束本轮工作并如实报告当前 claim ceiling；但只有 `finalize` 推导出
`delivery_ready` 才允许“完成、可用、等价、可上线、已交付”等结论。构建通过时最多报告
`build_passed`，不能通过 `finalize`。
