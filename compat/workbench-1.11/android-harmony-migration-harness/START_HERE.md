# Workbench 配套包入口

当前包版本 1.6.1，使用 `unified-harness-v2` 旧协议。
开始任务先读取 `skills/android-to-harmony/SKILL.md`、
`skills/android-to-harmony-feature-rollout/SKILL.md`；涉及 UI 时读取
`skills/hmos-design-visual-mobile/SKILL.md`。相对路径以本包为根。

通过 `python scripts/harness.py` 调用本包。工作台直接调用本包旧引擎入口并校验完整模块指纹。
项目与模型配置由宿主提供；没有具体业务请求时仅检查环境，不创建迁移任务。
不能把合成回归、Agent 自报完成或 CLI 成功作为业务审批、构建或设备验收通过。
