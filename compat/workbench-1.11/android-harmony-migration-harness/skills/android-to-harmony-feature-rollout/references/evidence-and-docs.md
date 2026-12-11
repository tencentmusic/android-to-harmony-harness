# 证据盘点与材料模板

只在进行范围盘点或生成迁移材料时读取本文件。

## 证据矩阵

为每个功能点维护一行：

| 功能点 | Android 入口/调用链 | Android 判断/参数 | Harmony 对应点 | 能力状态 | 可达链状态 | 首期策略 | 证据等级 | 本地 HEAD 复核 | 验收编号 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 示例：切换机位 | Fragment → controller | cameraId/rate/changeCamera | PlayerAdapter | 缺方法 | 降级路径可达 | 重开默认流 | 已确认 | Android HEAD + 文件位置 | MC-01 |

能力状态只用：`已支持`、`部分支持`、`未支持`、`未找到定义`。找不到时记录搜索目录、关键词和依赖版本。

另外维护证据矛盾表。用户举例、Android 源码、协议、录屏和 Harmony 现状不一致时，先查服务端开关、身份、玩法和状态条件；解释不了就标记待确认，不在实现中选一个“看起来合理”的版本。

## 业务证据闭包顺序

1. 用户给出的中心类、Fragment/Activity、静态缓存和判断函数。
2. 中心判断函数的全部引用。
3. 相关资源 ID、接口字段、Socket 命令、路由 URL 和埋点名。
4. 播放器或 SDK 的真实声明、接口和调用方。
5. 录屏中出现但代码搜索未闭环的元素。
6. Harmony 新增方法、策略字段、Socket 常量和 DTO 的所有读写/调用方，确认用户入口能够到达最终动作。

不要只读单个 Fragment。大功能边界通常散布在页面、播放器、Socket、支付、列表过滤和资源层。
具体 CodeGraph 工具顺序和预算只遵循基础 Skill 的 `references/android-codegraph.md`；这里不重复工具
合同。图谱命中先作为候选，关键结论写明是否已在当前本地 Android HEAD 复核。

## 四份核心材料交付合同

完整功能默认只交付下列四份核心材料；机器 JSON 和 UI 证据目录不计入数量。技术可行性核查内容必须
保留在技术方案中，独立可行性清单只能是用户明确要求的附录，不能替代任何核心角色。
四份文件都使用 Markdown，并在正文声明精确的 `Feature ID: <manifest.feature_id>`；文件标题与角色
必须匹配，不能拿任意非空文本凑数。

### 1. 迁移范围

- 逐字写入 `Android 入口: <manifest.android_entry>` 与 `Harmony 目标: <manifest.harmony_target>`
- 业务对象与中心判断条件
- 录屏/设计差异
- 功能树和明确非目标
- canonical `ui_scope`：每个 state 的 ID、Android timestamp、账号/房间、主题、frame Evidence ID、
  Acceptance ID 和 required ROI ID；直播态、节目单、切换中等证据状态不得漏项
- Android 模块职责与 Harmony 对应点
- 首期完整、降级、禁止、延期矩阵
- 阻断点与人工确认点
- 每条 Parity 的机器可核对行：`P-xxx: equivalent|degrade|forbid|defer`

### 2. 迁移需求说明

- 目标用户、入口和前置条件
- 端到端主流程
- 状态、权限、付费回流和失败处理
- 参数 key、类型、默认值和来源
- 远程总开关规则
- 完成标志和需求优先级
- 全部 Parity ID 与非延期 Acceptance ID

### 3. 鸿蒙技术方案

- 现状与可行性 Gate
- 模块职责和依赖方向
- `Model` → `ViewModel` → `View/Page` 数据流
- `接口`、`资源`、`路由`、`回流` 与 `构建` 落点
- 中心策略、状态机和并发一致性
- 播放器/SDK 适配及能力缺口
- Socket、生命周期、异常恢复
- 灰度、监控、构建和回滚
- 未决项及 Go/No-Go 条件
- `traceability-map.json.changes` 的每个 change id，以及每个 hashed `path#symbol` record 的 path、SHA-256、
  `modified/preexisting_reuse` 与复用依据
- 每个非延期 Parity 的七阶段 `entry`、`condition`、`data_or_message`、`coordinator`、`final_action`、
  `feedback`、`cleanup` 说明和 proof locator

### 4. 迁移验收用例

- 环境、账号、房间和依赖版本
- 开关开启/关闭
- 目标类型、普通类型和未知类型
- 主流程、权限、支付、切换和回流
- 禁止能力的 UI 与动作双重验证
- Socket、弱网、重连、滑动和生命周期
- 普通功能回归、稳定性和监控
- 证据要求、缺陷等级、准入和退出标准
- 每条用例的 `not_run / passed / failed / blocked_no_device` 实际执行结果
- 每个 Acceptance ID 的机器可核对行：`A-xxx: <实际状态>`
- `build / device / visual / functional: <实际状态>` 四条 Gate 结果
- 对应截图、视频、日志或对比报告
- `Build artifact SHA-256: <verification.build.artifact_sha256>` 和真实构建日志路径
- 每个 device case id 与证据路径
- 每个 visual state id、Harmony capture 与 Harness comparison report 路径
- visual states 对 canonical `ui_scope` 的精确覆盖，以及 v2 windowed SSIM/normalized MAE 结论
- 每个 functional case 的实际状态与证据路径
- 总体准入结论

只有用例设计而没有执行结果时，它仍是验收计划，不能支持 `delivery_ready`。

## 新鲜度与显式交付

Harness 的 `finalize` 只接受四个唯一角色：

`scope / requirements / technical_plan / acceptance_report`

每个角色记录绝对路径和 SHA-256；整体收据绑定完整 Manifest（目标、入口、目录、Profile、gate marker
和 artifact_root 均包含）、Android/Harmony 快照、证据/冲突、Scope/Parity、
可达链、构建、设备、视觉和功能收据。任一事实或文件变化都使 `four_documents_fresh=false`。所有
文档、设备截图和差异报告放入 Manifest 的 `artifact_root`，使验收材料更新不会污染源码构建指纹。

`finalize` 不只检查文件存在：四份正文必须达到上述角色合同并引用 JSON 中的精确入口、目标、策略、
ID、改动和证据。四份薄占位文档、把同一文件重复登记为多个角色、只写计划不写实际结果、路径在
`artifact_root` 外或内容与当前收据不一致都会失败。

UI state 的 Evidence ID 还必须能回到 `artifact_root` 下真实 PNG/JPEG frame source；文档应引用 state_id、
timestamp、path 和 SHA-256，而不是只写“见录屏”。构建证据应引用 `run-build` 的 canonical DevEco 工具
path/hash、`artifact_regenerated=true`、完整日志和本次新包 SHA-256，不能引用构建前已有包。

最终回复必须逐一给出四个可点击的绝对路径链接。“文档已生成”但未链接、路径不可读、文件为空、哈希
漂移或验收文档没有实际结果，都算未交付。

## 一致性复核

交付前逐项对齐：

- 类型值和中心判断是否一致。
- 开关 key、开关值、默认值和关闭行为是否一致。
- Android 参数是否原样进入技术方案和代码注释。
- 每个延期项是否有负责人、所需能力和放开条件。
- 每个需求是否有实现落点和验收编号。
- 文档声称“支持”的能力是否经过构建或业务验证。
- 文档描述的代码是否真实存在于当前目标分支的 `base...HEAD`，而不是历史或废弃分支。
- “已完成”功能是否至少达到路径可达；只有定义或常量时是否明确写成骨架。
- 技术方案是否包含“可行性核查”，而不是用第五份文件替代。
- 验收文档是否包含实际执行结果和证据，不只是待执行用例。
- 四个文档角色、路径和哈希是否通过 `finalize`，最终答复是否逐一链接。
