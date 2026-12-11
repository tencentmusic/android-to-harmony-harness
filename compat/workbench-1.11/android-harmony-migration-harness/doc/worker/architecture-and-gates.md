# 旧协议架构、门禁与限制

本配套包面向工作台 1.11，协议为 `unified-harness-v2`。这是现有旧引擎的完整分发，
不包含独立阶段 Worker，也不接入内部共享 Worker 控制面。

| 检查 | 责任层与触发条件 | 失败结果与恢复 |
| --- | --- | --- |
| 协议握手 | 工作台启动任务前执行 capabilities，硬检查 implementation、命令、阶段、Schema、门禁版本和每个引擎 SHA256 | 不兼容即停止；改用完整配套包及其解释器后重试，不能跳过或伪造指纹 |
| 资料与范围 | Harness verify 根据双端源码、当前证据、范围和审核材料推导阶段 | 缺失或过期资料保留阻断；补齐事实并重新请求人工审核 |
| 人工批准 | 工作台持久化人的决定，由 Worker 调用 Harness 审核入口；Agent 工具不能写入 approved/passed | 当前材料与审批绑定不一致则重新展示审核，不能复制旧批准 |
| 编码与交付 | Harness 原有实现、接线、构建、设备、视觉与功能门禁保持不变 | 命令返回或合成测试通过不等于 delivery_ready；补齐真实证据 |
| 暂停与不确定操作 | Harness 日志、运行收据及工作台进程收据共同记录执行 | 先核对原进程和结果，再按 resume/恢复流程处理，不能盲目重放 |
| 任务格式 | 本包使用 manifest.json；根目录 1.8 包使用 migration-harness/1 与 harness-state.json | 两包不互转审批和证据，已有任务使用原包 |

工具权限、设备授权、超时与验收预算继续使用原引擎硬检查及
`capabilities.execution_preflight`、`capabilities.acceptance` 公布的值。
本修复不增加豁免或重试额度；规则指导不替代硬检查。
详细约束见 `skills/android-to-harmony-feature-rollout/references/execution-quality-gates.md`、
`runtime-reliability.md` 与 `acceptance-continuation.md`。

工作台 `test:harness-pair` 是跨仓合成回归，验证实际握手与分析档案门禁；
真实模型分析、构建与真机验收须另行执行并保留实际证据。
