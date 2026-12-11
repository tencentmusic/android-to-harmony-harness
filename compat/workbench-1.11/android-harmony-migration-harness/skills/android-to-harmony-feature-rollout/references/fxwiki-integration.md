# fxwiki 与 Migration Harness 对接

Harmony monorepo 通常在根目录包含 `fxwiki/`。Harness 交付档案落在 `docs/migration-cases/<feature-id>/`；fxwiki 承接长期双端 code_map。

## start 之前（强制）

1. 解析 wikiRoot：`--fxwiki-root` 或 `FXWIKI_ROOT`，否则 `<harmony-root>/fxwiki`（须存在 `android_wiki/index.md`）。
2. 读 `android_wiki/wiki/indexes/manifest/catalog.json`，按 [fxwiki-id-mapping.md](fxwiki-id-mapping.md) 做 **feature_id / 别名 / 标题 / 包路径** 查重；命中则复用 canonical 包，禁止新建重复包。
3. 读 fxwiki 规范（不复制进 Harness 仓）：
   - fxwiki `.agents/skills/fxwiki/references/common/code-map-schema.md`
   - `page-schema.md`、`feature-writing-profiles.md`
4. 加载直播架构导览：`wiki/features/工程规范与基础能力/直播代码架构/code_map/live_harmony.md`

## start 参数

与 Git 基线一并传入：

```bash
python scripts/harness.py start \
  ... \
  --fxwiki-capability live_room_rank \
  --fxwiki-package-relpath wiki/features/直播间/榜单/ \
  --wiki-publish-policy scope_draft_and_delivery
```

- `--fxwiki-capability` 与 `--fxwiki-package-relpath` **必须成对**；只传一个会失败。capability 为 snake_case；中文名走包路径/别名匹配，引擎会改写到 catalog 主键。
- `--fxwiki-package-relpath`：vault 相对路径，必须以 `wiki/features/` 开头。
- `--fxwiki-root`：覆盖默认的 `FXWIKI_ROOT` / `harmony-root/fxwiki`。
- `--wiki-publish-policy`：`delivery_ready_only` 或 `scope_draft_and_delivery`（默认）。
- wiki 存在但未绑定时，`start`/`status` 出现 `fxwiki_unbound`，禁止落档。

成功后在 `artifact_root` 写入 `fxwiki-bridge.json`，并在 `manifest.code_intelligence.fxwiki` 记录绑定。

## 产物分区

| 位置 | 内容 |
| --- | --- |
| `docs/migration-cases/<feature-id>/harness/` | 五份 JSON、事件日志 |
| 同级 artifact_root | 四文档、UI、证据、`fxwiki-bridge.json`、可选 `fxwiki-draft/` |
| `fxwiki/android_wiki/wiki/features/...` | 正式 README、implementation、code_map |

不要把 Harness JSON 拷进 fxwiki。

## Android 查证顺序

见 [fxwiki-android-discovery.md](fxwiki-android-discovery.md) 与基础 Skill `references/android-codegraph.md`。

默认 `mcp_policy` / `retrieval.policy`：`wiki_first_then_codegraph_then_targeted_local`。

## 发布 fxwiki code_map

见 [fxwiki-codemap-generator-spec.md](fxwiki-codemap-generator-spec.md) 与 [fxwiki-publish-policy.md](fxwiki-publish-policy.md)。

**catalog 无此 capability、且无现成 Android `code_map/live_android.md` 时**：按 [fxwiki-greenfield-package.md](fxwiki-greenfield-package.md) **新建 feature package**，并同时补齐 **Android + Harmony** 双端 code_map（及 README / implementation），不能只落鸿蒙一侧。

## feature-id 与 capability

见 [fxwiki-id-mapping.md](fxwiki-id-mapping.md)。
