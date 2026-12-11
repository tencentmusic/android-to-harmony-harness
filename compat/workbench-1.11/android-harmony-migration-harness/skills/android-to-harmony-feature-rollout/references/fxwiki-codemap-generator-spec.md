# Harness → fxwiki 双端 code_map 字段映射

生成器须遵守 fxwiki `code-map-schema.md`；本表仅定义 Harness 事实源。

## 输入（delivery 合入时读）

| Harness | 用途 |
| --- | --- |
| `manifest.android` / `harmony.head` | 各端 `revision`、`核验基线` |
| `manifest.android_entry` / `harmony_target` | 入口行路径；FQN 须本地复核后填入 |
| `traceability.reachability` | `## 关键调用链`（因果跳点） |
| `traceability.changes[].files` | `## 主链路 FQN` 表路径列 |
| `parity.items[].strategy` | `implementation.md` 中 defer/degrade；端侧 FQN 不进 implementation 顶层 |
| `verification.device` / `functional` | `verification_method` 含 `harness_device` / `harness_functional` |
| `fxwiki-bridge.json` | 目标 `wiki_paths` |

## Greenfield（无 wiki 包、无 Android code_map）

落档前按 [fxwiki-greenfield-package.md](fxwiki-greenfield-package.md) 判断。若 greenfield，生成器输出为**新建**而非 patch：

- `README.md`、`implementation.md`（模板见 fxwiki `page-schema.md`）
- **新建** `code_map/live_android.md` 与 `code_map/live_harmony.md`（Android 证据来自 CodeGraph + 定点复核，不能只写 Harmony）

`fxwiki-bridge.json` 中 `wiki_paths` 指向上述新建路径；合入后 `binding_status` 由 `new_capability` 变为 catalog 可检索。

## 输出（增量 / greenfield 共用）

- 更新或**新建** `code_map/live_android.md`、`code_map/live_harmony.md` frontmatter 与正文。
- `verification_status`：`delivery_ready` 且功能门禁通过 → `verified`；仅 scope 草稿 → `partial`。
- 合入后运行 fxwiki `build_wiki_indexes.py` 刷新 catalog / symbols。

## 合入后

更新 `fxwiki-bridge.json` 的 `harness.last_verified_phase` 与 `snapshots`；在 code_map `related` 中引用 migration case 路径（团队约定 vault 或 README 一行说明）。
