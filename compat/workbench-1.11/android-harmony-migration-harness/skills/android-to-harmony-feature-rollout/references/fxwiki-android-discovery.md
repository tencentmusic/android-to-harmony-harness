# Android 查证：fxwiki → CodeGraph → 定点本地

与 `manifest.execution_policy.mcp_policy` 默认策略 `wiki_first_then_codegraph_then_targeted_local` 一致。

## 顺序

```text
1. fxwiki：catalog + 本 capability 的 code_map/live_android.md（local_attempt.tool = wiki_read）
2. 缺口：kb-mcp-for-codegraph / Profile 中的 kb-mcp-for-zc（status → search/explore → callers/callees/impact）
3. Android 仓：仅对 wiki/图谱给出的路径或 FQN 做 read / 小范围 rg / git 复核
4. 反证（无调用方/无实现）：在记录已查 wiki+图谱锚点后，才允许扩模块或全范围 rg
```

## 禁止

- 任务一开始在 Android 工程无范围全局 `rg` 或关键词扫全仓。
- 无 `reason` 与 `local_attempt_ids` 的 CodeGraph 查询（Harness 门禁会拦）。
- 把 wiki 或图谱候选当作 Harmony 已实现。

## evidence-ledger 记录

`retrieval.local_attempts` 示例：

```json
{
  "id": "WIKI-001",
  "tool": "wiki_read",
  "question": "Resolve Android entry FQN for capability live_room_rank",
  "result": "Read wiki/features/直播间/榜单/code_map/live_android.md#主链路 FQN"
}
```

绑定 fxwiki（`binding_status` 为 `bound` / `new_capability` / `catalog_missing`）且使用 CodeGraph 时，**必须**有 `wiki_read`，并且**第一条**非 `kb_codegraph_status` 的图谱查询的 `local_attempt_ids` 必须包含该 `wiki_read` 的 id。仅事后补一条未关联的 `wiki_read` 不能过门禁。

定点 Android 读使用 `tool`: `source_read` / `rg` / `git`，并链接到后续 `kb_codegraph_*` 的 `local_attempt_ids`。
