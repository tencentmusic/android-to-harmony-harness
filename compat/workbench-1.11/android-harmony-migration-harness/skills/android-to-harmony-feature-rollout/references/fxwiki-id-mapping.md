# feature-id 与 fxwiki capability 映射

| 标识 | 用途 | 命名 |
| --- | --- | --- |
| **feature-id** | Harness 目录名 `docs/migration-cases/<feature-id>/` | 可读、可带日期后缀；单次迁移案卷 |
| **capability** | fxwiki catalog / CodeGraph `get_feature_context` | 稳定 snake_case；全库唯一 canonical 包 |

## 规则

1. **一 capability 一 canonical 包**（fxwiki `page-schema.md`）。
2. **多 case → 一 capability**：同一能力多次迁移允许不同 `feature-id`，`fxwiki-bridge.json` 指向同一 `capability`。
3. **可选 1:1**：当 `feature-id == capability` 时，`fxwiki-bridge.json` 中 `feature_id_maps_to_capability: true`。
4. **禁止**用中文路径或临时目录名作为 `capability`。
5. Profile `project_id`（CodeGraph）与 wiki `capability` 语义对齐；不一致时在 bridge 或 evidence 中显式说明映射。

## 查重（引擎强制，禁止新建重复包）

`start` 读取 `catalog.json` 后，用 **feature_id / aliases / title / 完整 breadcrumb / 包路径** 做归一化匹配（去空白、下划线、连字符，NFKC）：

| 输入 | 命中已有功能时 |
| --- | --- |
| `--fxwiki-capability` 等于已有 `feature_id` | `bound`，复用 catalog 包路径 |
| 包路径等于已有 `canonical_readme` 等目录 | **改写**为该功能的 canonical `feature_id` + 包路径 |
| 包路径最后一段等于已有 **alias / title**（如「虚拟装扮」） | 同上，即使目录写在错误模块下也不新建第二包 |
| capability 指向 A、package 指向 B | **报错**，拒绝落第三包 |
| 同一 alias/title 挂在两个 `feature_id` 上 | **报错**（catalog 身份冲突） |

`binding_status`：

- `bound`：已复用 canonical 包（可能 `catalog_match.remapped=true`）
- `new_capability`：id / 别名 / 标题 / 路径都未命中，才允许新建
- `catalog_missing`：wiki 在但没有 `catalog.json`，不当成已有功能
- `missing`：未传 capability 与 package（wiki 存在时 `start`/`status` 警告，禁止落档）
