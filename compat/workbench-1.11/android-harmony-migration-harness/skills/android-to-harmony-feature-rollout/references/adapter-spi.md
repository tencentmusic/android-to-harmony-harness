# Migration Harness Adapter SPI

外部项目分析、资源转换、UI/代码生成、构建和设备测试工具接入时读取本文。Adapter protocol v1 是本地
进程合同；Harness 固定请求、执行边界和收据，但不信任 Adapter 自报的迁移阶段。

## Descriptor

Descriptor 必须通过 `schemas/adapter-descriptor.schema.json`，可执行文件使用绝对路径和当前 SHA-256：

```json
{
  "adapter_protocol_version": 1,
  "id": "huawei.example-adapter",
  "version": "1.0.0",
  "capabilities": ["android-discovery", "code-generation"],
  "executable": {
    "path": "/absolute/path/to/adapter",
    "sha256": "<64 lowercase hex>"
  },
  "environment_allowlist": ["HUAWEI_ADAPTER_TOKEN"]
}
```

`environment_allowlist` 是显式秘密边界。Harness 默认只传 `PATH/LANG/LC_ALL/TMPDIR`；Adapter 需要的
认证变量必须在 Descriptor 中逐项声明，不继承其余进程环境。

先验证：

```bash
python3 <script> adapter-validate --descriptor <adapter.json>
```

## Invocation

调用方提供稳定 operation ID、能力、payload、全新 receipt 与 log 路径：

```bash
python3 <script> adapter-run \
  --run-dir <harness目录> \
  --descriptor <adapter.json> \
  --operation-id <稳定ID> \
  --capability android-discovery \
  --input <payload.json> \
  --output <artifact_root下的新receipt.json> \
  --log <artifact_root下的新adapter.log> \
  --timeout-seconds 1800
```

Harness 不经过 shell，固定执行：

```text
<executable> --harness-adapter-request <request.json> --harness-adapter-output <receipt.json>
```

Request 由 Harness 生成并包含 `adapter_protocol_version/operation_id/run_id/feature_id/capability/payload`。
Adapter 不解析 Harness 其他内部文件来猜测任务。

代码生成、资源转换与 UI 对齐等实现型 capability 必须在当前 run 已通过 UI 审批后执行；无 UI 时也要
有有效人工 `not_applicable` 收据。发现类能力只用于用户授权的查证，不能借其名称执行未获准的业务改动。

## Receipt

Adapter 退出 0 前写入满足 `schemas/adapter-receipt.schema.json` 的 receipt：

```json
{
  "adapter_protocol_version": 1,
  "operation_id": "feature-x-discovery-001",
  "run_id": "<manifest.run_id>",
  "adapter_id": "huawei.example-adapter",
  "adapter_version": "1.0.0",
  "capability": "android-discovery",
  "status": "succeeded",
  "outputs": [
    {
      "path": "/absolute/path/to/persistent-output.json",
      "sha256": "<64 lowercase hex>",
      "media_type": "application/json"
    }
  ]
}
```

Harness 校验 Descriptor、request、receipt 身份一致，输出只能位于 Android/Harmony/artifact roots，且
文件和 SHA-256 新鲜。Adapter 成功只证明这次 work unit 有合法输出；再用 `record-*` 把候选事实写入
权威档案，`status/verify` 才能推导阶段。

## 幂等与恢复

同一 `operation_id + adapter descriptor + request + output/log + timeout` 已提交时直接返回既有结果。
已记录 `failed` 终态时，重试仍返回退出码 `5`，不会再次执行，也不能用候选 `succeeded` receipt 推翻已知失败。
Adapter 开始后进程中断，如果 receipt 已完整产生，重试会校验并恢复 commit；没有有效 receipt 时标记
in-doubt 并停止，Harness 不自动再次执行可能具有外部副作用的工具。调用方调查后使用新的 operation ID，
或由 Adapter/平台提供可证明的原 operation receipt。

这个合同提供本地进程级可审计幂等，不等于跨设备、服务端或发布系统的事务级 exactly-once。
