# Migration Harness 共建接口

同期需求（Android MR＋需求＋设计）使用同一引擎的 schema4 扩展，先读 [feature-delivery.md](feature-delivery.md)。下文 Android 还原与必需原型约束用于存量流程；新流程按有类型基准执行同一阶段。

与外部 Android→HarmonyOS 工具、华为工具链或联合迁移平台接入时读取本文。当前 protocol v1 的目标是
让执行能力可替换、质量结论不可伪造：外部工具负责产出候选结果，Harness 负责校验收据并推导声明上限。

## 先做协议握手

调用无副作用命令：

```bash
python3 <feature-rollout-skill>/scripts/migration_harness.py capabilities
```

接入方至少检查：

- `protocol_version` 是双方明确支持的版本；
- 当前 `artifact_schema.current` 可被读取，目标档案版本分别位于 `artifact_schema.readable` 和
  `artifact_schema.writable`；
- 所需 command、phase 和 gate version 存在；
- `implementation_id` 确认是预期统一实现；不可仅按同名 protocol/schema 推断可互换；
- 当前为 `unified-harness-v2`，还需支持 `quality_contract.version=1` 与完整 `engine_files`；
- 视觉实现使用 Harness 公布的 metric policy，不由调用方覆盖阈值。
- `schemas`、`record_commands`、`journal`、`adapter_spi` 和 `package_set` 合同均存在。

握手失败时停止写入。保留原始输出作为联调记录，不通过忽略未知字段或仿造旧版本继续。

## 当前责任边界

| 外部执行方 | Harness |
| --- | --- |
| Android 发现、CodeGraph、截图/录屏采集 | 校验本地 Android HEAD、来源路径、哈希和 Evidence 关联 |
| 资源、ArkTS、路由和接口代码生成 | 校验比较基线、改动文件、symbol 和七段可达链 |
| 原型、素材和设备采集能力 | 锁定 state/组件/ROI；验证安装→前台→raw capture→受控派生图来源链 |
| Hvigor 与设备/合同执行能力 | 构建绑定四个引擎文件；逐 action/assertion 验证真实观察、fixture 和包 |
| 报告或看板展示 | `status/verify/finalize` 推导唯一阶段和声明上限 |

外部状态如“生成成功、编译成功、测试通过、视觉相似”都是候选事实。只有五份档案通过当前 Harness
重算后，才能映射成 `implemented/build_passed/device_smoke_passed/visual_parity_passed` 等阶段。

## protocol v1 可直接接入的动作

1. 用 `start` 固定 Feature ID、两端 Git、Profile、比较基线、入口和目标。
2. 外部发现结果由 Agent 查证后通过 `record-evidence` 写入 review_package，在当前任务展示给人工；
   真正 Scope 决定通过 `record-parity` 绑定包摘要、展示页与人工原文。Agent 推荐/事实确认不批准 Scope。
3. UI 原型只通过 `review-ui` 登记，不能直接把 `ui_review.status` 当审批接口；无 UI 时也先绑定人工 `not_applicable` 收据。
4. 当前 UI 审批门禁通过后，外部执行器才生成实现；随后通过 `record-change` 登记改动和七段证明并调用 `status`。
5. 构建只通过 `run-build` 执行并生成收据；protocol v1 不导入第三方“构建成功”文本。
6. 已授权安装时使用 `capture-screen --prepare-installation` 登记当前包会话，再默认 capture-screen
   抓取对应前台状态；`compare-visual` 验来源链、组件/ROI 并计算，`review-visual` 登记人工结论。
7. 设备与功能证据通过 `record-device/record-functional` 写入；Harness 负责原子替换、幂等、路径、哈希、
   源码快照、HAP 和 Acceptance 覆盖校验。多包工程用 `record-package-set` 绑定包集合。
   quality1 要求 canonical scenarios、真实 fixture、执行和逐动作观察；独立复核用现有
   `record-functional --section independent-review` 登记。静态检查不得冒充设备/功能通过。
   功能 case 使用唯一 ID 和显式 acceptance_ids，可多场景覆盖同一验收项；省略数组时兼容 ID 即
   Acceptance。contract_executed 可无 device_case_id，device_observed 必须关联同场景/验收项的
   设备 case，feature 总设备/视觉 Gate 不变。
8. 四份文档刷新后调用 `finalize`；只有返回 `delivery_ready` 才能对外声明等价或可交付。

## 五份档案的互操作主键

- `feature_id`：迁移 case 的稳定身份；
- Evidence ID：业务结论与 Android 来源；
- Parity ID：Android 行为到首期策略；
- Acceptance ID：范围、设备和功能验收；
- Change ID：实现改动；
- UI state ID / ROI ID：视觉状态与不可遮罩区域；
- Review package ID/digest：当前任务展示与人工 Scope 决定；
- Scenario / action / assertion / fixture ID：可执行行为、观察与独立复核；
- `run_id`、Git snapshot、SHA-256：一次运行及其新鲜度。

接入方保留这些 ID，不自行生成语义相同的平行编号。更新来源事实时先更新 Evidence/Parity，再让所有
下游收据因哈希或快照变化而失效并重新执行。
新建 run 的 `manifest.json.harness_protocol_version` 记录创建它的协议版本；读取旧 run 时以
`schema_version` 和 `capabilities.artifact_schema.readable` 判定兼容。缺失协议字段的旧 run 只读兼容，
写入时必须由当前 Harness 升级到 `artifact_schema.writable`；未知协议版本直接拒绝，不能覆盖或猜测。
quality1 增量字段由 Agent 维护，不新增初始必填输入或审批轮次。自动发现失败的应用 bundle/可选设备
target 经核实后，用 `record-context --section application` 写入；省略 section 保持旧 code_intelligence
路由，record-functional 省略 section 保持旧 functional 路由。精确字段见 capabilities.record_sections。
结构合同允许 pending 记录；只读 status/resume 的审核页/recovery_plan 不自动执行测试、提升阶段或
新建 run。查证、执行、截图详细合同分别见 [审核包](review-package-contract.md)、
[执行证据](execution-evidence-contract.md)、[视觉来源链](visual-provenance-contract.md)。

## protocol v1 已提供的平台化接口

- `schemas/` 下的 Draft 2020-12 artifact、adapter 和 package-set 合同；
- 所有变更命令的 operation ID 幂等和 hash-chained append-only `harness-events.jsonl`；`record-*` 还提供
  原子写入与异常回滚；
- hash-bound local Adapter SPI，固定 request/receipt、超时、环境变量白名单和无 shell 调用；
- package-set schema-v1 与源码快照、ZIP、路径、SHA-256 漂移门禁。

Adapter 细节见 [adapter-spi.md](adapter-spi.md)。这些接口不改变责任边界：执行器产出候选事实，Harness
仍是阶段和交付声明的唯一裁判。

`run-adapter/capture-screen` 省略 `--operation-id` 时，会从命令参数派生自动 ID，HomeTrans 请求文件
SHA-256 也参与计算；平台仍宜提供自己的稳定 ID。两者使用本地 run 锁，已提交请求返回历史
stdout/exit code，started 无终态时停止为 in-doubt，即使已有收据也不会自动恢复提交或重跑。
这与通用 `adapter-run` 可校验已有 receipt 后恢复 commit 的路径不同。历史结果重放后，需要当前
`status/verify` 才能确认当前阶段和回执新鲜度。

HomeTrans 作为同一引擎的可选内置适配器保留 `adapter-capabilities --adapter hometrans` 与
`run-adapter --adapter hometrans` 兼容命令。真实九参数、鉴权和候选收据见
[hometrans-adapter.md](hometrans-adapter.md)。涉及实现、UI 或资源代码变动的 Adapter，执行前先验证
当前 UI 审批门禁；通用 SPI 不是绕开人工批准的入口。
capture-screen 的可选安装模式需要独立的实际设备安装授权，默认截图模式不隐式安装；输出分别是新
会话目录与新图片。compare-visual 的 `--capture-transform <JSON文件>` 只支持有来源链的 crop/resize，
不是可任意编辑或自行宣布通过的输入。`review-visual` 的 `approved` 仍要求自动 passed；
`accepted_with_differences` 需要真实人工接受证据、具体差异理由及同报告全部差异映射，保留自动
failed/unresolved。完整来源、包、截图、状态和业务执行检查不变。
旧收据只有在四模块完整指纹属于已审计兼容集合时才能继续校验；未知版本仍 stale，不改写历史哈希。
读取 `capabilities.quality_contract.receipt_compatibility` 和 `visual_acceptance` 了解维护版能力，
不能仅依据 protocol/schema 假设支持。原源码、包、日志和截图哈希仍需通过，工具文案变化不要求重构建。

## protocol v1 明确不承诺

- 没有远程执行 API 或 MCP Server；当前接口是本地 CLI、JSON Schema 和本地 Adapter。
- `record-*` 与通用 `adapter-run` 要求调用方传稳定 operation ID；其他审批/构建/比较/Finalize 命令
  只有显式传 ID 时提供跨进程幂等。`run-adapter/capture-screen` 可使用上述自动 ID；没有分布式锁
  或跨系统事务协调器。
- 外部执行器的业务副作用没有事务级 exactly-once；in-doubt 操作默认停止，不自动重放。
- 不自动提交、发布、上传或替用户作产品语义决定。

因此，联合平台可以先复用现有执行和验证能力，但不能把 protocol v1 描述成完整工作流服务器。

## 建议的联合演进顺序

1. 与华为/HomeTrans 对齐并冻结 Schema 兼容测试向量。
2. 实现双方真实 Adapter executable，确认能力名、输入 payload、认证和输出文件语义。
3. 与双方远程任务系统定义 in-doubt 查询、取消和补偿协议。
4. 在本地 CLI 之上增加 MCP/远程 API、身份认证和权限模型。
5. 在现有受控 package-set 安装/截图会话之上，与设备平台确认卸载、回滚和跨系统执行结果协议。

每一步都保留 `capabilities` 版本协商和 fail-closed 验证；新执行器不改变既有声明语义。
