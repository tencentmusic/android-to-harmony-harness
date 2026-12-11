# Workbench 1.11 配套 Harness

此目录提供 `unified-harness-v2` 旧协议的完整独立包，供公开工作台 1.11.3 使用。
源码基线为 `52251032e501ffc572fdc02b9aff51b6e0c756ad` 的 Harness 1.6.0；
本包版本为 1.6.1，使用通用项目配置并独立维护发布清单，不依赖该历史仓库。
工作台代码基线为 `b6d3ca378707893070394999a8e7ec65aad1d913`。

仓库根目录的 `android-harmony-migration-harness/` 是 1.8.0 新协议包，不能与工作台 1.11.3 混用。
两个包的任务格式、审批和证据不互转；已有任务继续使用创建它的包。

## 配置工作台

```bash
cd compat/workbench-1.11/android-harmony-migration-harness
python3 scripts/bootstrap.py
python3 scripts/harness.py capabilities
python3 scripts/selftest.py
```

Windows 将 `python3` 换成 `python`。在工作台 `.env` 中设置本配套包的绝对路径：

```dotenv
CLOUD_AGENT_HARNESS_ROOT="/absolute/path/to/android-to-harmony-harness/compat/workbench-1.11/android-harmony-migration-harness"
CLOUD_AGENT_HARNESS_PYTHON="/absolute/path/to/android-to-harmony-harness/compat/workbench-1.11/android-harmony-migration-harness/.venv/bin/python"
```

Windows 的解释器位于 `.venv/Scripts/python.exe`。重启工作台 Worker 后生效。
不要把新包 `scripts/harness.py` 改名成 `migration_harness.py`，也不要单独复制入口脚本。

## 验证与分发

在工作台运行 `npm run test:harness-pair`，通过真实工作台握手、引擎哈希校验和脱敏分析档案回归。
该回归不调用付费模型、不连接业务源码或设备，不代表真实模型、构建与设备验收通过。
配置工作台模型凭据后可执行 `npm run test:harness-pair -- --live`，验证真实模型读取脱敏源码并产出分析。
完整页面和业务项目流程仍需使用者配置项目路径后在转译台验证。

修改本目录后执行包内 `python3 scripts/refresh_release.py`、`python3 scripts/selftest.py`，
以及 `python3 -m unittest discover -s skills/android-to-harmony-feature-rollout/tests`。
`release-files.json` 固定整包文件哈希；不能只验证入口或只跑新协议包的自测。
使用 `python3 scripts/export_release.py --output /outside/package/harness-workbench-1.11.zip`
导出经过完整性检查的独立包。

旧引擎门禁、工具权限、超时与恢复边界见 [架构与门禁](android-harmony-migration-harness/doc/worker/architecture-and-gates.md)。
