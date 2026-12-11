# HomeTrans Adapter

本 Adapter 把华为/SMAT HomeTrans 作为本地候选实现执行器接入 Migration Harness。HomeTrans 负责生成、
构建修复、代码检视和可选真机自测；Harness 仍负责证据、范围、UI 审批、可达性、可信 Hvigor 构建、
设备、视觉、功能和交付 Gate。HomeTrans 的退出码、报告或 `pipeline-manifest.md` 不会直接提升 Harness 阶段。

## 已核实的上游合同

核实基线：`https://gitcode.com/SMAT/HomeTrans`，commit
`53f6e5df9edcbf8cf7fbec2129f91f8f6012c6f4`，npm package `@buaa_smat/hometrans@0.1.20`。

安装与初始化命令：

```bash
npm install -g @buaa_smat/hometrans
ht init
ht --version
```

`ht`/`hometrans` 本身只有安装配置类命令；完整转换由编辑器 Skill `hmos-convert-pipeline` 执行。Codex
驱动使用固定 argv 的 `codex exec`，Adapter 不接受任意 shell command。

HomeTrans 完整转换的九个位置参数按上游顺序固定为：

1. `android_project_dir`
2. `harmony_project_dir`
3. `spec_file_path`
4. `assets_output_path`
5. `test_case_path`
6. `pre_test_case_path`
7. `max_rounds_review`
8. `max_rounds_test`
9. `skip_test`

Adapter 总是展开为完整九参数调用，避免传入后部可选参数时发生位置错位。

## 鉴权

执行驱动先调用 `codex login status`，只记录是否就绪与登录方式，不读取或保存 Codex token。

`skip_test=false` 时，HomeTrans 的视觉/设备 Agent 需要：

- `HOMETRANS_MODEL_API_KEY`
- `HOMETRANS_MODEL_NAME`
- `HOMETRANS_MODEL_BASE_URL`

解析顺序是当前进程环境变量，然后是 `~/.hometrans/config.json` 的 `env` 对象。收据只保存每个字段的
`ready/missing` 和来源；API key 本身永不写入 request、command、log 或 receipt。持久日志落盘前还会按
已解析密钥做二次脱敏。`skip_test=true` 时这三个字段不要求存在。

## 请求文件

请求必须位于当前 run 的 `manifest.artifact_root` 下，schema v1 示例：

```json
{
  "schema_version": 1,
  "adapter": "hometrans",
  "action": "convert-pipeline",
  "inputs": {
    "android_project_dir": "/absolute/android/project",
    "harmony_project_dir": "/absolute/harmony/project",
    "spec_file_path": "/absolute/migration-cases/feature/鸿蒙迁移需求说明.md",
    "assets_output_path": "/absolute/migration-cases/feature/hometrans/run-001",
    "test_case_path": "/absolute/migration-cases/feature/test_case.md",
    "pre_test_case_path": "/absolute/migration-cases/feature/pre_test_case.md",
    "max_rounds_review": 2,
    "max_rounds_test": 2,
    "skip_test": false
  },
  "driver": {
    "kind": "codex",
    "timeout_seconds": 14400
  }
}
```

`assets_output_path` 省略时，Harness 在 `artifact_root/hometrans/<随机UUID>/` 创建唯一目录；这个 UUID
不是 operation ID，应从命令输出或收据的 `output_dir` 读取实际路径。
`test_case_path` 和 `pre_test_case_path` 省略时，分别展开为输出目录中的 `test_case.md` 和
`pre_test_case.md`，保持 HomeTrans 原生默认语义。未知字段、相对路径、越界路径和非空复用输出目录均
fail closed。

## 调用

先完成 Harness 握手：

```bash
python3 migration_harness.py capabilities
python3 migration_harness.py adapter-capabilities --adapter hometrans
```

`convert-pipeline` 会修改 Harmony 源码，因此当前 run 至少必须达到 `ui_prototype_approved`；无 UI 功能也
必须先有人工 `not_applicable` 收据。执行：

```bash
python3 migration_harness.py run-adapter \
  --run-dir /absolute/migration-cases/feature/harness \
  --adapter hometrans \
  --operation-id feature-hometrans-001 \
  --request /absolute/migration-cases/feature/hometrans-request.json \
  --receipt receipts/hometrans-run-001.json \
  --log logs/hometrans-run-001.jsonl
```

退出码 `0` 表示外部执行器正常结束；`5` 表示 Adapter 已运行但失败或超时。两者都只表示候选执行结果。
每份收据固定写入 `candidate_only: true`，不会把外部成功投影成 Harness Gate。
收据绑定 request/Skill/log/关键输出哈希、执行前后源码快照、既有与新增脏路径、鉴权就绪状态和 Harness
执行前后阶段，并以哈希记录登记到 `verification-report.json.external_executions`。HomeTrans 产出的包只进入
候选 outputs；正式构建 Gate 仍必须调用 Harness `run-build`。

`--operation-id` 可省略；此时 Harness 使用命令参数与请求文件 SHA-256 派生稳定自动 ID。命令始终
持有当前 run 的本地锁并追加 `harness-events.jsonl`。同一已提交请求重放历史 stdout/exit code，不会
再次调用 HomeTrans；若显式复用 ID 但请求内容变化，则拒绝执行。返回的历史成功结果不代表当前
门禁仍然通过，应再执行 `status/verify` 校验当前源码与回执。

## 安全与恢复

- Adapter 不自动执行全局 npm 安装或 `ht init`，缺失时返回可操作错误。
- 子进程使用 argv 调用，不经过 shell；request 不能注入 executable、环境变量或任意参数。
- Android、Harmony、spec、测试文件和输出均受 manifest 根目录约束。
- 收据与日志必须使用新版本路径，已有文件不会覆盖。
- journal 只有 `started` 没有终态时，停止为 in-doubt；即使已有 receipt，也不会像通用
  `adapter-run` 那样自动恢复 commit。先检查原执行、持久收据和实际代码改动，确需再次执行时才
  使用新的 operation ID、receipt/log 和输出目录。已有失败终态也不会自动重跑。
- 运行前已有脏文件会单独列入 `preexisting_dirty_paths`；执行后仍需人工/Harness 将真实改动映射到
  `traceability-map.json`，未记账改动继续阻断阶段提升。
