# 单一 Migration Harness

## 引擎与任务实例

所有 Android→Harmony 业务功能共用一个 Feature Rollout Skill、一个 `migration_harness.py` CLI 和同一套
模板/门禁。每个 `feature_id` 使用独立 `run_dir`、两端 Git 快照、证据、审批与结果；任务之间不共用
审批，也不为每个功能复制或修改引擎。HomeTrans 是可选执行器，不是第二套 Harness。
`unified-harness-v2` 的 quality1 合同由主入口与 `harness_review.py`、`harness_execution.py`、
`harness_visual_provenance.py`、`harness_runtime.py`、`harness_delivery.py`、`harness_acceptance.py`、
`harness_device.py`、`harness_preflight.py` 八个内部模块组成，共九个 engine_files。
protocol1 保持 26 个命令和 12 个阶段；存量 schema3、同期需求 schema4。更新和分发全部引擎文件必须作为同一版本。

## 本机维护入口

版本与协作源码以 `androidtoharmonyharness` 仓库为准。遵守仓库 COMMIT-AND-DEPLOY.md：本地功能
分支修改并自测，经 MR 合入 master 后由使用方 pull/安装。个人技能目录是运行入口，不是发布源。
维护只修改仓库内团队包，不在业务迁移会话中补丁式修改全局已安装引擎。

发现本机 `.agents`、旧 `.codex` 入口或历史维护目录与仓库不同，先比完整模块和测试；按功能选择
吸收并回归，不直接覆盖安装，也不把未知版本加入兼容白名单。当前改动纳入了已使用的验收与设备
模块；本机其他未入仓变动（例如 scope 重绑定）需单独审计，不能宣称所有本机版本已等价。

维护使用仓库 tests、scripts/selftest.py 和 scripts/refresh_release.py；旧任务用 status/resume 只读检查。`capabilities` 提供
`implementation_id`，调用者还需检查 `commands`、`gate_versions`、quality_contract 和 engine_files，
不能仅依据 protocol/schema。JSON Schema 允许保存 pending；运行时对当前证据和新鲜度作最终判定。

## 旧任务兼容边界

- 只更换引擎入口，不改业务任务的 `manifest.json`、证据、审批、构建或验收档案。
- 旧 schema 仍按公开 readable 集合读取。缺少统一版要求的执行策略、行为/交互合同或门禁标记时，
  会报告阻断；先展示缺口，补齐真实证据并按原审批流程处理，不自动填 `approved/passed`。
- 旧构建与视觉收据绑定了当时的 Harness 脚本 SHA-256，新版还绑定完整 engine_files。
  维护版可在审计和回归测试后显式兼容已审计的旧四/五模块完整指纹；必须整组精确匹配，未知版本仍判 stale。
  UI 批准继续绑定所审证据与范围并重验组件合同；已兼容引擎只复用仍有效的收据，不改变原始自动
  报告或任何旧收据哈希。工具文案变化不应触发业务重构建，不能用当前哈希替换旧值冒充重建。
  原源码、包、日志和截图哈希仍逐一校验；来源链变化仍按各自合同失效，兼容不是跨包复用许可。
- 有效且未受影响的业务决定仍可作为历史依据，不重复问已查清的问题；正式 Gate 仍按当前材料重算。
- quality1 的审核包、场景/fixture/执行、组件/截图来源链缺失时如实阻断。已有显式升级动作可以补
  模板，不能仅填 quality marker、修改 digest 或改旧收据哈希来制造真实证据；status/resume 不写历史。
- 不用“功能合并”来合并不同 feature 的 run，也不在维护引擎时启动 HomeTrans、构建或设备操作。
- 通过 `capabilities.quality_contract.receipt_compatibility` 获取受审计的兼容集合。只匹配单个入口
  哈希、混合新旧 helper、缺失 engine_files 或按业务 case 添加例外均不能获得兼容。
- 验收续行与按影响复测见 [acceptance-continuation.md](acceptance-continuation.md)。维护测试使用
  离线合成输入；不能把测试生成的通过报告写进业务 run。status/resume 只读，不是后台调度器。

## 回退

部署前保留实际存在的当前安装与工程工具包入口备份。回退时恢复整份匹配版本，包括九个引擎文件、
文档和 Schema，而不是混用旧文档和新脚本。
备份与安装收据由 scripts/install.py 保存于安装目录的 `.local/install-receipt.json`；备份不放回任何技能扫描根，除非用户明确
选择回退。回退也不能使原本失效的业务收据自动通过。

Runtime 维护版仍审计兼容上述旧四模块版本；当前版本的新构建要求 runner2 的进程与前后输入证明。
未决操作与暂停/等待由核心直接检查，见 [runtime-reliability.md](runtime-reliability.md)。

## Codex 团队分发

完整团队包包含三项技能：基础迁移 `android-to-harmony`、本 Feature Rollout 和 UI 设计
`hmos-design-visual-mobile`，以及字体/图标/模板、依赖安装、项目路径配置和环境诊断。
同事按照包根 README 选择解压即用或安装；个人项目映射保存于安装目录 `.local/projects.json`，不使用维护者路径。

维护者使用 scripts/refresh_release.py 更新发布校验清单与能力合同，之后执行全量测试和 selftest。
source-provenance.json 保留原始导出来源，并单列仓库维护事实；发布校验清单反映当前实际字节。
不要在同事安装的目录直接开发引擎或改写历史收据。

默认通过包内 scripts/install.py 安装三项技能；同事不需要本机维护工具或单独下载基础/UI技能。
包保留插件 manifest，已有团队插件市场可按自身流程分发；直接技能安装和插件安装只选一种，
避免同名入口重复。包内不包含宿主生命周期回调或后台唤醒。

维护者使用 Git 仓库；团队接收者使用固定版本包，两个角色的路径不能混用。
构建工具、SDK、业务源码和设备账号按同事本机配置。doctor 检查通过不代表业务验收通过。


## Windows 与便携运行

团队包 1.5.0 的 `START_HERE.md` 提供按路径加载入口；不注册时直接从包根运行 `scripts/harness.py`。
`install.py --register-only` 保留当前解压目录；Windows 使用三个轻量 Skill 转发入口，无需目录符号链接，
引擎与资源仍由这份版本包提供。移动后重新注册并重建不可搬移的虚拟环境，旧业务档案继续保留原路径证据。
平台工具链、验证边界及原生自检见包根 WINDOWS.md。维护者的单一源码更新工具仍在 macOS 使用，
不作为 Windows 接收者安装入口。可选 HomeTrans 平台支持独立核验。
