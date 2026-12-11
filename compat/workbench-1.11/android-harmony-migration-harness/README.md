# Workbench 配套 Harness 1.6.1

这是工作台 1.11 的旧协议独立包，包含完整三项技能、引擎、Schema、资源、测试与安装脚本。
项目代码使用 [MIT](LICENSE)，第三方材料见 [NOTICE.md](NOTICE.md)。

Python 3.9–3.12、Git；在本目录执行：

```bash
python3 scripts/bootstrap.py
python3 scripts/harness.py capabilities
python3 scripts/selftest.py
```

Windows 使用 `python`，详见 [WINDOWS.md](WINDOWS.md)。已有匹配依赖的 Python 可跳过 bootstrap。
`capabilities` 应返回 `implementation_id=unified-harness-v2`、`protocol_version=1`，
完整引擎指纹位于 `quality_contract.engine_files`。核心入口为
`skills/android-to-harmony-feature-rollout/scripts/migration_harness.py`；`scripts/harness.py` 只是包内启动器。

工作台的 `CLOUD_AGENT_HARNESS_ROOT` 必须指向本目录，Python 指向本目录 `.venv` 中的解释器。
首次业务任务读取 [START_HERE.md](START_HERE.md)。项目路径通过
`scripts/configure.py --project interactive-demo --harmony-root <路径> --android-root <路径>`
写入 `.local/projects.json`，按实际项目选择和补充 Profile。

安装到固定目录可使用 `scripts/install.py`；只需要工作台调用时无需注册全局 Skill。
发布维护在本仓修复分支进行，刷新 `scripts/refresh_release.py` 后执行自测与工作台跨仓回归。
`scripts/export_release.py --output <包外ZIP路径>` 只导出 `release-files.json` 中的文件。

旧任务使用 `manifest.json`、证据和审批档案；不读取或转换新协议 `harness-state.json`。
自测只验证合成项目，不授予业务交付通过。门禁与恢复边界见
[架构与门禁](doc/worker/architecture-and-gates.md)。
