# fxwiki 发布门槛（团队默认）

Harness **不会**因写入 wiki 自动提升阶段；wiki 更新是交付 side effect，仍须 `record-*` 与 `verify`。

## 策略枚举（`--wiki-publish-policy` / `fxwiki-bridge.json`）

### `scope_draft_and_delivery`（默认）

| 阶段 | 允许写入 fxwiki |
| --- | --- |
| `scope_approved` 后 | 可选：更新 README 路由；Harmony/Android code_map 标 `verification_status: partial` 或 `unverified` |
| `delivery_ready` + `finalize` 后 | 必填：按 generator spec 更新 `live_harmony.md` / `live_android.md`，revision 对齐 manifest 快照；可标 `verified` |

草稿可先落在 case 内 `fxwiki-draft/`，合入 fxwiki 仓前人工 MR。

**Greenfield**：catalog 无 capability 且无 Android code_map 时，draft/正式落档均须包含 **完整 package + 双端 code_map**，见 [fxwiki-greenfield-package.md](fxwiki-greenfield-package.md)。scope 阶段允许双端均为 `partial`/`unverified`；delivery 阶段不得只提交 `live_harmony.md`。

### `delivery_ready_only`

仅在 `delivery_ready` 且四文档新鲜时合入 fxwiki；scope 阶段只允许只读 wiki，不写 code_map。

## 权威分工

- 迁移是否完成：Harness `delivery_ready`。
- 日常查入口：fxwiki catalog + 本地 HEAD 复核。
- 代码漂移：code_map 标 `stale`；旧 Harness case 不自动升级 wiki 状态。
