# 落档 code_map：fxwiki 无包、无 Android code_map 时

当**落档**（合入 fxwiki 或写入 `fxwiki-draft/` 准备 MR）时，若同时满足：

1. **catalog** 中不存在目标 `capability`（`manifest.code_intelligence.fxwiki.binding_status` 为 `new_capability`，或 `start` 前查 catalog 无命中）；
2. **不存在**可复用的 `wiki/features/.../code_map/live_android.md`（无 canonical 包、无旧页可更新）；

则不能只改 Harmony 一侧，必须 **新建完整 feature package，并补齐 Android + Harmony 双端 code_map**（以及 package 要求的共用页）。

## 判定顺序（落档前必做）

```text
读 catalog.json → capability 是否存在？
  → 否：greenfield
  → 是：读 wiki_paths.code_map_android 文件是否存在且属于该 capability？
       → 否：视为 greenfield（缺 Android 侧，仍须补 live_android.md）
       → 是：仅更新已有双端 code_map / implementation（增量落档）
```

`binding_status: missing` 且未传 `--fxwiki-capability` 时，**禁止落档**；先完成 `start` 绑定或人工指定 capability 与 `package_relpath`。

`start` 会按 catalog 的 feature_id / **aliases** / title / 包路径查重；命中已有功能时改写到 canonical 包，**不得**再新建目录。`catalog_missing` 表示 wiki 在但没有索引，不能当成「已有功能」。

## 必须创建的文件（greenfield）

路径根为 `--fxwiki-package-relpath`（vault 相对，如 `wiki/features/直播间/新功能/`）。遵守 fxwiki `page-schema.md`、`code-map-schema.md`。

| 文件 | 要求 |
| --- | --- |
| `README.md` | 若父模块 README 无法路由到本 capability，则创建；含 `applies_to`、路由表指向 `#主链路 FQN` |
| `implementation.md` | 跨端共用业务事实（场景、URL、开关、结果）；**不写**端侧 FQN |
| `code_map/live_android.md` | 从 CodeGraph + **定点 Android HEAD 复核**恢复；`applies_to` 含 `kugou_live.android`（按需 `kugou_music.android`） |
| `code_map/live_harmony.md` | 从迁移实现、`harmony_target`、traceability 与验收证据恢复；`applies_to` 含 `kugou_live.harmony` |

可选：`playbook.md`（运维/联调）；scope 阶段可不建，delivery 按需补。

## Android 侧无 wiki 时如何补 live_android.md

无既有 code_map **不能**开局全仓 rg。顺序见 [fxwiki-android-discovery.md](fxwiki-android-discovery.md)：

1. `record-evidence` 中 `wiki_read` 记录「catalog/package 均不存在」；
2. CodeGraph（`kb_codegraph_*`）+ `manifest.android_entry` 锚点；
3. 定点 `source_read` / 小范围 `rg` / `git` 填 **主链路 FQN** 与 **关键调用链**；
4. 负面结论（无实现）仍须反证搜索，并在 Android code_map 中如实写 `not_found` 或 `unverified`。

Harmony 迁移已完成但 Android 行为以源码为准：**Android code_map 与 Harmony code_map 同批落档**，避免 catalog 只有半端。

## 与 Harness 阶段的关系

| 阶段 | greenfield 允许的动作 |
| --- | --- |
| `scope_approved` | 在 `fxwiki-draft/` 生成 package 骨架 + 双端 code_map 草稿；`verification_status: partial` / `unverified` |
| `delivery_ready` | 合入 fxwiki 仓正式路径；revision 对齐 manifest 双端 HEAD；运行 `build_wiki_indexes.py` |
| 仅 `implemented` 未验收 | 可更新 draft，**不建议**改 catalog 正式页为 `verified` |

## bridge 记录（建议）

落档完成后更新 `fxwiki-bridge.json`：

- `wiki_paths` 指向实际四文件；
- 可选在 case 的 `materials/fxwiki-greenfield.json` 留痕：`{ "created_package": true, "created_files": [...] }`（非 Harness 门禁字段，便于 MR 说明）。

## 禁止

- 只新增 `live_harmony.md` 而不建 Android code_map（除非 parity 明确 Android 无观众端实现且 evidence 已 `not_applicable`）。
- 用 Harness `feature-id` 目录名直接当 capability 而不查 catalog。
- 未跑 index 构建就声明「已入知识库」。
