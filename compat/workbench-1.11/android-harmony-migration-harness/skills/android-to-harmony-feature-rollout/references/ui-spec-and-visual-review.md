# UI 规格、设计原型与实现视觉双 Gate

同期需求（Android MR＋需求＋设计）使用同一引擎的 schema4 扩展，先读 [feature-delivery.md](feature-delivery.md)。下文 Android 还原与必需原型约束用于存量流程；新流程按有类型基准执行同一阶段。

完整页面、可见业务分支或明显改变布局/视觉层级的迁移，在修改 ArkUI 业务代码前读取本文件。纯协议、
纯数据或无用户可见界面的迁移可以标记 `not_applicable`，但必须留下人工确认依据。
quality1 下同时读取 [visual-provenance-contract.md](visual-provenance-contract.md)：本文负责流程与
人工审核，该合同负责当前包截图来源链、组件/ROI 和可计算断言。26 个命令与原有阶段不变。

## 1. 先决定是否需要 UI Gate

以下任一成立时，`ui_review.status` 保持 `pending`，直到人工批准：

- 新增或重做完整页面、弹窗、半屏、列表区块或复杂状态页；
- Android 录屏、截图、Figma 或资源是迁移证据；
- 用户要求视觉还原、高保真、布局对齐或指出当前 UI 效果不佳；
- 实现会改变结构、间距、字号、颜色、圆角、阴影、图标或系统壳层关系。

只有功能没有任何用户可见 UI，或此次范围明确只迁协议/数据层时，才能记录 `not_applicable`。不能因为
缺截图、时间紧或视觉能力未接入而把 UI Gate 标成不适用。

在生成规格前，Scope 必须先把 `parity-matrix.json.ui_scope` 锁成 canonical state inventory。每个状态包含
稳定 ID、Android 帧时间戳、账号/房间、主题、Evidence ID、Acceptance ID 和 required ROI ID。直播间
至少主动核对直播态、节目单、切换中、切换成功/失败以及 Android 已证明的加载/空/错误态；是否纳入由
Android 证据决定，但一旦进入清单，后续 baseline、HTML、render、区域、视觉报告和人工验收必须逐项
精确覆盖，不能只做一张直播主态。

清单中每个状态的 `evidence_ids` 至少关联一条真实 frame source：`type` 为 `recording_frame` 或
`screenshot`，包含非空 locator、`artifact_root` 下可解码 PNG/JPEG 的绝对 path 与 SHA-256、匹配的
state_id 和完全相同的 Android timestamp。文字描述、未持久化的视频时间点、伪图片或只有 Evidence ID
没有 frame source 都不能进入 Scope Approval。
Scope 先经 [查证审核包](review-package-contract.md) 在当前任务展示并绑定人工范围决定；事实确认
不会提前批准 UI，源码推导原型与历史图不能冒充当前 Android 运行帧。

## 2. 视觉证据优先级

视觉几何与样式按以下顺序裁决：

1. 已确认与当前 Android 版本一致的 Figma/正式设计稿；
2. 可复现的 Android 运行截图或录屏关键帧；
3. Android 当前 HEAD 的布局代码、drawable、字体、颜色、尺寸与资源；
4. Harmony 目标工程已有同类页面、主题和公共组件；
5. `hmos-design-visual-mobile` 的通用 HarmonyOS Design Token。

业务显隐、交互、状态与条件仍按 Android 源码、协议、录屏和产品覆盖规则裁决，不能由视觉模板反推。
高优先级证据与运行态冲突时，先记录版本、开关、身份、屏幕或主题条件；解释不了就保持待确认。

## 3. Android UI 证据闭包

截图决定“运行时长什么样”，Android 渲染链解释“为什么出现、由谁控制、资源从哪里来”。两者缺一都
容易把动态状态、裁剪或占位资源误当成设计。对每个关键状态追踪：

Activity/Fragment/Controller → XML/ViewBinding/Compose/自定义 View → Adapter/ViewHolder/实际 renderer →
drawable/state-list/layer-list/vector/图片 → values(dimen/color/string/style) / font / asset

没有独立 Adapter/ViewHolder 时，在 Layout Spec 写清原因，同时让 renderer 角色指向实际承担渲染的
Controller、Compose 或自定义 View 文件；Harness 的五个角色
`controller / layout / renderer / resources_drawable / resources_values` 不能省略，也不能全部指向同一个
文件或一条笼统 Evidence。布局代码的全部引用、inflate/
binding 入口、Adapter itemType、显隐条件与资源覆盖也要核对。Android 已有真值时，Harmony Design
Token 只能补齐证据无法确定的部分，不能重排层级、替换图标或自由改写文案。

每个关键帧记录：录屏时间戳、源分辨率、密度、裁剪区域、状态/账号/房间、动态视频遮罩、元素边界和
截图文件。缺失资源进入资源清单，不使用文字、Unicode 字符或通用图标冒充。

## 4. UI 交付物

默认写入当前迁移 case，而不是视觉 Skill 自带的 `test-cases/page/`：

```text
docs/migration-cases/<feature-id>/ui/
├── LAYOUT_SPEC.md
├── prototypes/
│   ├── state-default-v1.html
│   └── state-error-v1.html
├── renders/
│   ├── state-default-v1.png
│   └── state-error-v1.png
├── baselines/
│   ├── android-default.png
│   └── android-error.png
├── visual-regions-v1.json
├── approvals/
│   └── ui-v1.txt
├── NOTES.md
└── REVIEW.md
```

已有 `code-to-spec` Skill 时，用它从 Android 源码、截图和录屏生成 `LAYOUT_SPEC.md`；没有时按下列合同
直接生成，不能跳过规格进入原型：

- 页面状态矩阵：loading、content、empty、error、权限/登录、弹窗、成功及业务特有状态；
- 自上而下区域、宽高、相对位置、嵌套树和滚动边界；
- 间距、字号/行高、图片/图标尺寸、圆角、颜色、阴影和交互态；
- 状态栏、标题栏、底栏、全局浮层是否属于范围；
- 安全区、键盘避让、字体缩放和目标屏宽；
- 每个关键规格的证据定位、单位换算与推断标记。
- 机器可核对字段：`required_states`、每帧 `frame_metadata`、`viewport`、`geometry`、动态 `masks`，
  以及五角色 Android 文件名。
- `required_states` 必须与已批准 `ui_scope.states[].id` 集合完全相同；每个状态的 Android 时间戳、
  账号/房间、主题和 required ROI ID 也必须逐字段相同。

`LAYOUT_SPEC.md` 必须包含 `element_source_map`：

| 状态/元素 | Android 帧与区域 | Java/Kotlin 显隐逻辑 | XML/Compose/View/Adapter | drawable/dimen/color/string/style/font/asset | 实测几何 | ArkUI 映射 | 置信度 |
| --- | --- | --- | --- | --- | --- | --- | --- |

每个关键区域、文本、图标、按钮和弹层行至少一行。没有完成该表时不能进入原型生成。

每个 required state 还要导出 HTML 的 PNG/JPEG render，并与 Android baseline 使用同一 viewport。
`visual-regions-v1.json` 使用 `schema_version=1`，每个状态精确包含：

```json
{
  "schema_version": 1,
  "states": {
    "live": {
      "viewport": {"width": 1080, "height": 2340, "density": 3.0},
      "frame_metadata": {
        "android_timestamp": "00:12.400",
        "account_or_room": "321频道房/测试账号",
        "theme": "light"
      },
      "required_rois": [
        {"id": "channel_header", "x": 24, "y": 110, "width": 420, "height": 112}
      ],
      "masks": [
        {"x": 0, "y": 0, "width": 1080, "height": 100, "reason": "系统状态栏动态内容"}
      ]
    }
  }
}
```

至少保留一个 canonical required ROI。直播动态视频、实时头像或人数允许使用大 mask，但所有 masks
合并后必须保留至少 viewport 5% 的可比 UI 区域；任一 canonical required ROI 都必须零遮罩。频道头、
节目单结构、切换状态、按钮和弹层等验收对象不能用 mask 规避。

上面的 regions JSON 只展示基础几何。quality1 还要在已审 `ui_scope.states[]` 填写 `components`，并
为每个 ROI 增加 `component_id/assertion_ids`。例如一个已从帧和源码确认的标题组件：

```json
{
  "components": [{
    "id": "channel_header", "bounds": {"x": 24, "y": 110, "width": 420, "height": 112},
    "source_locator": "res/layout/channel_header.xml#channel_title", "critical": true,
    "assertions": [{"id": "V-HEADER", "kind": "edge_match"}]
  }],
  "required_rois": [{
    "id": "channel_header", "x": 24, "y": 110, "width": 420, "height": 112,
    "component_id": "channel_header", "assertion_ids": ["V-HEADER"]
  }]
}
```

这是字段映射示例，components 属于 ui_scope，required_rois 属于对应 regions state，不能整体照搬。
Agent 应分别界定标题、子图片、按钮和重要边界，不用一个大卡片吞掉所有小元素。审批时核对每个关键
组件与来源完整；校验器不能自行发现故意漏列的组件，也不能证明 locator 的业务含义。
ROI 与对应组件须双向至少 80% 重叠、关键断言全覆盖、零遮罩、不同组件不复用近似相同 ROI，并保留
真实可见结构。12×9 空白区不能代表完整标题或列表，整屏 ROI 也不能代表单个标题。

`NOTES.md` 记录开关/身份/主题假设、未纳入壳层、占位资源和证据冲突。`REVIEW.md` 记录版本、展示给
审核人的材料、反馈与修改轮次；Harness 的 `parity-matrix.json.ui_review` 是机器门禁事实源。

## 5. 调用 hmos-design-visual-mobile

Layout Spec 完成后，调用 `hmos-design-visual-mobile` 生成高保真 HTML 原型。迁移任务必须在调用提示中
明确以下覆盖项：

- 输入是已恢复的 `LAYOUT_SPEC.md`、Android 关键帧和当前项目主题/组件证据；
- 输出目录是当前 case 的 `ui/prototypes/`，不写入已安装 Skill 的测试目录；
- 项目真实品牌色、主题资源和公共组件优先于通用 Harmony 品牌蓝；
- 复用目标工程已有状态栏、标题栏、底栏和导航壳；未纳入范围的壳层不重新设计；
- 业务结构与显隐以证据和 Layout Spec 为准，通用模板只补没有业务真值的视觉细节；
- 每个需要审核的关键状态独立可见，动态条件写入 `NOTES.md`。
- 每个 HTML 是完整文档，根状态节点写 `data-state-id="<required-state>"`，并从浏览器导出同 viewport
  PNG/JPEG 作为 prototype render。

HTML 是设计评审原型，不是 ArkTS 实现、真机截图或 Android 等价证据。原型不得修改业务 `.ets`，也
不能把占位资源、模拟数据或 CSS 特性直接声称为目标工程能力。

## 6. 设计原型人工审核与 Harness 记录

向用户或指定产品/设计/开发审核人展示 Layout Spec、原型和 `NOTES.md`。只有明确的人工批准可以写入
`approved`；执行前 Harness 必须已经解决证据冲突并达到 `scope_approved`。Agent 自审、静态审查、
构建通过或“没有反馈”都不算批准，也不能在实现记录出现后倒签批准。

批准前先把人工原话、工单或对话导出为 `artifact_root` 下持久文件；只在用户明确批准后执行下面命令。
命令绑定被审核文件和批准文件的 SHA-256：

```bash
python3 <feature-rollout-skill>/scripts/migration_harness.py review-ui \
  --run-dir <harness目录> \
  --decision approved \
  --reviewer '<审核人>' \
  --basis '<明确批准依据>' \
  --approval-reference '<对话/工单/审批ID>' \
  --approval-evidence <artifact_root下的ui-v1.txt> \
  --layout-spec <LAYOUT_SPEC.md> \
  --baseline live=<Android直播态关键帧> \
  --prototype live=<直播态HTML> \
  --prototype-render live=<直播态HTML渲染PNG> \
  --baseline program=<Android节目单关键帧> \
  --prototype program=<节目单HTML> \
  --prototype-render program=<节目单HTML渲染PNG> \
  --visual-regions <visual-regions-v1.json> \
  --android-source controller=<Android仓库内Activity/Fragment/Controller文件[:行号]> \
  --android-source layout=<Android仓库内XML/ViewBinding/Compose/自定义View文件[:行号]> \
  --android-source renderer=<Android仓库内Adapter/ViewHolder/实际渲染方法文件[:行号]> \
  --android-source resources_drawable=<Android仓库内drawable/图片资源文件> \
  --android-source resources_values=<Android仓库内values资源文件> \
  --android-source-evidence controller=<Evidence-ID> \
  --android-source-evidence layout=<Evidence-ID> \
  --android-source-evidence renderer=<Evidence-ID> \
  --android-source-evidence resources_drawable=<Evidence-ID> \
  --android-source-evidence resources_values=<Evidence-ID>
```

五类 locator 必须能解析到当前 Android 仓库内的真实文件；Harness 保存绝对路径和 SHA-256，并要求
每类都关联 `evidence-ledger.json` 中存在、source path/hash 与之相符的 Evidence ID。没有独立 Adapter 时，renderer 指向真正承担
渲染的方法所在文件，不能写一个不可核验的 `N/A`。审核拒绝时记录 `--decision rejected` 和具体原因，
修订文件、使用新版本名并重新审核。实现、接线、构建或设备收据一旦出现，`review-ui` 不再允许更换或
追认批准；范围变化时应在开工前重新审批，开工后则新建/重置明确的迁移 run。纯逻辑功能经人工
确认后使用 `--decision not_applicable`，在 `--basis` 写明没有用户可见 UI 的证据；仍必须传
`--approval-reference` 和位于 `artifact_root` 的 `--approval-evidence`。

Android locator 可以使用 `path/File.java#L120-L168` 或 `path/File.java:120-168` 精确到行；一旦携带行号，
Harness 会读取当前文件校验起止行、顺序和文件总行数，越界 locator 不是有效证据。

决定同时绑定当时实际采用的证据、Scope/Parity、Layout Spec、HTML、prototype render、Android baseline、
visual regions、五角色源码和人工批准文件。范围、证据或已批准文件发生变化时，
Harness 哈希校验自动使批准失效；必须重新展示并批准。不能手工改哈希来延续旧批准。
构建与视觉报告绑定完整引擎文件身份；UI 批准绑定所审证据/范围并按当前组件合同校验。
升级导致的 stale 不会改写历史批准。无关调查笔记不会单独重开批准，
但被 UI 使用的 Evidence 或已批准对象变化仍会失效。

`review-ui` 的 required state 集合必须与 canonical `ui_scope` 精确相等。每个 visual-regions state 的
`frame_metadata` 必须等于 Scope 锁定的 Android 时间戳、账号/房间和主题，required ROI ID 集合也必须
相等；多一个模拟态、少一个节目单/切换中状态或把两个状态合并都会拒绝批准。

这一步只生成 `ui_prototype_approved`，它表示“允许按该规格编码”。原型批准不等于实现后视觉通过。
`pending`、`rejected` 或证据不完整时不得修改 ArkUI 页面代码；实现后不能倒签或替换这份批准。

## 7. ArkUI 实现与三方视觉验收

审核通过后，ArkUI 实现以批准的 Layout Spec 为规格，以目标工程组件/API 为落地事实：

- 把 HTML 结构映射为 ArkUI 组件，不复制 DOM/CSS；
- 复用项目主题、导航、Dialog、资源与 V1/V2/MVVM 基线；
- 每个 Layout 状态都映射到 ViewModel 状态和可达链；
- 实现后用 Harness `run-build` 执行项目真实 Hvigor argv；在已有明确安装授权下，通过下面安装会话
  将当前包放到目标设备，再获取全部已批准状态的截图。

```bash
python3 <script> capture-screen --run-dir <harness目录> --prepare-installation \
  --hdc <hdc绝对路径> --target <已授权设备ID> --output <artifact_root下的新会话目录>
```

安装模式不要求 state-id，不启动/导航 App。它绑定当前 build 或完整 package-set、安装日志和 bundle
检查。成功后按授权进入目标状态；默认 capture-screen 只截图，不安装：

```bash
python3 <script> capture-screen --run-dir <harness目录> --state-id live \
  --hdc <hdc绝对路径> --target <同一设备ID> --output <artifact_root下的新原图.png>
```

默认取该设备最新会话，可用 `--installation-session-id` 显式选择；失效或被新安装取代的会话不能
使用。采集前后均要确认目标 bundle 在前台，记录同一 hdc/target、源码/包、时间、raw image 与独立
receipt。没有既有受控安装时拒绝截图，而不是擅自重装。未知设备 dump 格式保持阻塞；离线 mock
不证明真实设备格式兼容。两个模式都遵循运行合同的 operation journal/in-doubt 边界。

每个状态的实现验收输入固定为：

1. `android_baseline`：设计原型审批时绑定的 Android 关键帧；
2. `approved_prototype` 与 `prototype_render`：同一审批收据中的 HTML 和同 viewport 渲染图；
3. `harmony_device_capture`：来自当前 build/package-set 的有效安装/采集会话，或可重算的受控派生图；
4. `automatic_check`：Harness 根据批准的 visual regions 生成的两组全图与 ROI 报告；
5. `human_review`：审核人对该状态的明确 `approved/accepted_with_differences/rejected` 决定。

每个状态收据独立绑定当前 Harmony source snapshot、被测 HAP/HSP SHA-256 和设备环境哈希，不能用最后
一次状态复审把其他旧状态“带新”。设备收据还要绑定 HAP/HSP SHA-256、设备型号、系统版本、账号/房间和时间。自动比对用于暴露缺元素、
标题截断、错误资源、层级、间距、字号和颜色差异，不能代替人工判断。人工可在完整证据上接纳明确
视觉差异，但不能将低于阈值的自动分数改成通过。动态视频、头像或实时人数按已批准遮罩或控件区域
比较；未遮罩内容差异继续显示在报告中，不为追求通过临时修改已批准区域。

每个状态先执行 `compare-visual`。`--comparison-report` 是尚不存在的输出路径，不是 Agent 准备好的结果：

```bash
python3 <feature-rollout-skill>/scripts/migration_harness.py compare-visual \
  --run-dir <harness目录> \
  --state-id live \
  --harmony-capture <artifact_root下的Harmony真机截图> \
  --comparison-report <artifact_root下尚不存在的live-visual-v1.json>
```

若原始 viewport 确需对齐，传 `--capture-transform <operations.json>`，文件为 1–4 个 crop/resize
操作数组。例：`[{"op":"crop","x":0,"y":100,"width":1080,"height":2240}]`；resize 明确提供
width/height/resample（nearest、bilinear、bicubic、lanczos）。输入仍是登记的 raw capture；引擎生成
`.normalized.png` 并绑定 capture_id 和操作链，验收从原图重算 SHA。不能把任意图片手工贴当前 HAP
hash，或导入已失去原图来源的截图。归一化后的图仍须精确匹配已审 viewport、状态与组件。

Harness 视觉策略 v2 固定输出 `android_to_harmony` 和 `prototype_to_harmony` 两组结果；每组包含未遮罩
全图和全部 required ROI，并同时通过 windowed SSIM 与 normalized MAE。以下仅为指标子集示意，
完整报告还包含来源绑定、engine_files 和 component_checks，不能手写示例当作通过收据：
所有检查都满足策略时 Harness 才生成核心结论 `{"status":"passed"}`；该字段是计算输出，不是调用参数。

```json
{
  "schema_version": 1,
  "state_id": "live",
  "metric_policy_version": 2,
  "status": "passed",
  "comparisons": [
    {
      "pair": "android_to_harmony",
      "metric": "masked-windowed-ssim+mae",
      "score": 0.91,
      "threshold": 0.85,
      "normalized_mae": 0.07,
      "maximum_normalized_mae": 0.12,
      "status": "passed",
      "required_rois": [
        {
          "id": "channel_header",
          "score": 0.89,
          "threshold": 0.85,
          "normalized_mae": 0.08,
          "maximum_normalized_mae": 0.12,
          "status": "passed"
        }
      ]
    },
    {
      "pair": "prototype_to_harmony",
      "metric": "masked-windowed-ssim+mae",
      "score": 0.88,
      "threshold": 0.85,
      "normalized_mae": 0.09,
      "maximum_normalized_mae": 0.12,
      "status": "passed",
      "required_rois": [
        {
          "id": "channel_header",
          "score": 0.87,
          "threshold": 0.85,
          "normalized_mae": 0.10,
          "maximum_normalized_mae": 0.12,
          "status": "passed"
        }
      ]
    }
  ]
}
```

v2 自动通过要求每个全图和 ROI 都满足 windowed SSIM ≥ 0.85 且 normalized MAE ≤ 0.12；任一指标
失败仍输出自动失败。小于 SSIM 最小窗口的区域（例如 2px 宽 ROI）输出 unresolved 及无法计算的原因，
不抛弃完整报告，也不伪造 SSIM 分数。其余可计算项仍保留真实结果。
阈值来自 Harness 的版本化视觉策略，调用者不能传 `--score`、`--threshold`、`--metric` 或
`--automatic-result`。自制 JSON、把阈值改为零、复用其他 state 报告、`NaN`/`Inf` 或修改报告都会在
重算、输入哈希和不可变 record 校验时失败。

quality1 额外逐组件计算 pixel_match、edge_match 或 presence。pixel_match 最大 normalized MAE
为 0.12，edge_match 最大相对边缘差为 0.10，可声明更严格值；presence 只检测至少保留一半基线像素
变化，不能证明图标/文案身份。OCR、文字语义、交互及不支持种类保持 unresolved，不能改写自动
字段为 passed。真实人工视觉复核可接纳已展示的具体视觉差异，但不能宣称工具计算出了语义或交互
结论。标题消失、子图片缺失和多余标题栏应使用独立组件反例验证，不能宣称是通用
语义 UI 检测器。交互还需 [逐动作执行证据](execution-evidence-contract.md)，静态相似不代表功能通过。

把 Android baseline、prototype render、Harmony capture、每个 ROI/mask 和完整报告展示给人工，
把批准原文保存到 `artifact_root`。自动报告 passed 且人工同意时使用严格批准：

当前构建与安装、截图来源经校验后，即使功能场景仍因真实 fixture 待执行，也可先审核已取得的视觉状态。
这只结算对应视觉状态；设备和功能门禁以及最终交付仍各自要求真实执行证据。

```bash
python3 <feature-rollout-skill>/scripts/migration_harness.py review-visual \
  --run-dir <harness目录> \
  --state-id live \
  --decision approved \
  --reviewer '<审核人>' \
  --basis '<三方图片和ROI审核结论>' \
  --approval-reference '<对话/工单/审批ID>' \
  --approval-evidence <artifact_root下的visual-live-v1.txt> \
  --comparison-report <compare-visual生成的live-visual-v1.json>
```

`--decision approved` 仍严格要求自动报告 passed。若自动报告 failed 或包含 unresolved，人工在看到
上述材料后明确接受这些视觉差异，使用单独的差异接纳决定；例如真实动态封面不同、平台文字绘制差异，
或过窄 ROI 的指标无法计算。先解释每个差异，不将缺图、缺状态或功能未测包装成视觉差异。

```bash
python3 <feature-rollout-skill>/scripts/migration_harness.py review-visual \
  --run-dir <harness目录> \
  --state-id live \
  --decision accepted_with_differences \
  --difference-reason '<该状态的实际差异、人工接受理由及对应报告条目>' \
  --reviewer '<实际审核人>' \
  --basis '<已展示的三方图片、ROI与报告，以及实际人工结论>' \
  --approval-reference '<实际对话/工单/审批ID>' \
  --approval-evidence <artifact_root下的真实批准原文> \
  --comparison-report <同一份不可变的Harness报告>
```

Harness 自动提取报告全部未通过项为 `accepted_difference_ids`，包含两组全图/ROI 和组件断言，
并将 `comparison_evidence` 绑定到同一报告的路径与哈希；Agent 不能自选子集或手写通过分数。
人工接受收据为 passed，`acceptance_mode=human_accepted_differences`；自动报告及其 failed/unresolved、
分数和阈值保持不变。用户已在当前材料上明确接受后，复用同一份持久批准证据逐状态登记，不重复审批；
仅原型批准、Agent 自审或没有覆盖所展示差异的用户发言都不满足实现视觉接纳。

两种决定都只消费该 state 的现有 Harness 报告，并重验源码快照、完整包、设备环境、三张图片、区域、
全部必需状态及人工证据。截图、报告和批准文件必须位于 `artifact_root`。visual states 必须与
canonical `ui_scope` 精确相等；任一 required state 缺失（包括节目单、切换中等）、输入失效、差异
尚未获明确人工接受或人工拒绝，仍为 `needs_rework`。接纳不豁免业务执行、缺失数据、安全功能或独立
复核。有 UI 的功能不能把实现视觉验收写成 `not_applicable`。最终报告须区分自动对比通过和人工接纳差异。

没有设备时不得生成 Harmony capture 或伪造报告。设备收据使用 `blocked_no_device`，绑定当前源码与
包 SHA-256，并列出计划设备/系统/账号/房间、逐条 `not_run` device case、覆盖的 Acceptance ID 和
截图/视频/日志要求；此时 claim ceiling 是 `build_passed`，不能称设备验证、视觉等价或 Android 等价。

构建通过只证明编译打包。没有设备截图与交互证据时，最终状态最多为“构建通过”；没有 Android/Harmony
逐状态对比证据时，不声明视觉等价或 Android 等价。

完成标准：设计原型 Gate 和实现视觉 Gate 分别有收据；所有 required state 达到
`visual_parity_passed`，实现只消费批准版本，后续代码/设备验证没有越级声明。
