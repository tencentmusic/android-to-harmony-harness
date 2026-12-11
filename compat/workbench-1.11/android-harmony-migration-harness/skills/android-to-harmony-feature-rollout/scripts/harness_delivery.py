"""同期需求合同：固定来源、查证前置能力，并复用现有范围与 UI 门禁。"""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

VERSION = 1
SCHEMA_VERSION = 4
WORKFLOW = "feature_delivery"
SOURCE_KINDS = {"requirements", "design", "android_mr"}
COVERAGE = {"implemented", "partial", "not_implemented", "planned", "blocked", "unknown", "not_applicable", "deprecated"}
ACTIONS = {"reuse", "complete", "migrate", "adapt", "defer", "blocked"}


def enabled(manifest: dict) -> bool:
    return manifest.get("schema_version") == SCHEMA_VERSION


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def input_template() -> dict:
    return {"version": VERSION, "work_item_id": "", "revision": 1, "sources": []}


def scope_template() -> dict:
    return {"version": VERSION, "input_sha256": "", "requirements": [], "designs": [],
            "changes": [], "dependency_assessment": {"status": "pending", "evidence_ids": [], "basis": ""},
            "dependencies": []}


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _rows(value: Any, name: str) -> list[dict]:
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError(f"{name} 必须是对象数组")
    return value


def _ids(value: Any, *, empty: bool = False) -> set[str]:
    if (not isinstance(value, list) or any(not _text(item) for item in value)
            or len(set(value)) != len(value) or (not value and not empty)):
        raise ValueError("引用必须是唯一且非空的 ID 数组")
    return set(value)


def _index(rows: list[dict]) -> dict[str, dict]:
    result = {}
    for row in rows:
        if not _text(row.get("id")) or row["id"] in result:
            raise ValueError("记录 ID 必须非空且唯一")
        result[row["id"]] = row
    return result


def sources(manifest: dict) -> dict[str, dict]:
    value = manifest.get("delivery_input")
    if not isinstance(value, dict):
        raise ValueError("delivery_input 必须是对象")
    return _index(_rows(value.get("sources", []), "sources"))


def repository_snapshot(source: dict, manifest: dict) -> dict:
    """Each MR may bind its own Android repository; omitted means the legacy root."""
    snapshot = source.get("repository", manifest["android"])
    if not isinstance(snapshot, dict) or not all(_text(snapshot.get(k)) for k in
            ("root", "branch", "head", "worktree_fingerprint")):
        raise ValueError("MR repository 需要 root/branch/head/worktree_fingerprint 快照")
    if not Path(snapshot["root"]).is_absolute():
        raise ValueError("MR repository.root 必须是绝对路径")
    return snapshot


def repository_snapshots(manifest: dict) -> list[dict]:
    indexed = {str(Path(manifest["android"]["root"]).resolve()): manifest["android"]}
    for source in sources(manifest).values():
        if source.get("kind") != "android_mr":
            continue
        snapshot = repository_snapshot(source, manifest)
        key = str(Path(snapshot["root"]).resolve())
        if key in indexed and any(indexed[key].get(k) != snapshot.get(k) for k in
                ("branch", "head", "worktree_fingerprint")):
            raise ValueError("同一 Android 仓库的多个 MR 必须绑定一致的运行参考快照")
        indexed[key] = snapshot
    return list(indexed.values())


def evidence_root(source: dict, manifest: dict) -> str:
    path = Path(str(source.get("path", ""))).resolve()
    matches = [Path(s["root"]).resolve() for s in repository_snapshots(manifest)
               if Path(s["root"]).resolve() in path.parents]
    if not matches:
        raise ValueError("Android evidence 不属于已固定的任何来源仓库")
    return str(max(matches, key=lambda p: len(p.parts)))


def validate_current_repositories(manifest: dict, api: Any) -> list[tuple[str, str]]:
    """Current-state check is separate so frozen historical inputs remain readable."""
    issues = []
    try:
        primary = Path(manifest["android"]["root"]).resolve()
        for baseline in repository_snapshots(manifest):
            if Path(baseline["root"]).resolve() == primary:
                continue  # Main evaluator already validates the primary repository.
            current = api.repo_snapshot(baseline["root"], manifest["artifact_root"])
            if any(current.get(k) != baseline.get(k) for k in
                    ("root", "branch", "head", "worktree_fingerprint")):
                issues.append(("android_source_changed", f"Android 来源仓库已变化：{baseline['root']}"))
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
        issues.append(("android_repository_invalid", str(exc)))
    return issues


def validate_inputs(manifest: dict, api: Any) -> list[tuple[str, str]]:
    """从固定本地文件与 Git 对象验证来源；不执行联网或隐式修改基线。"""
    issues = []
    try:
        if manifest.get("workflow") != WORKFLOW or manifest.get("gate_versions", {}).get("feature_delivery") != VERSION:
            raise ValueError("schema 4 必须显式声明 feature_delivery 工作流与对应门禁版本")
        value = manifest.get("delivery_input")
        if not isinstance(value, dict) or value.get("version") != VERSION:
            raise ValueError("缺少 version=1 的 delivery_input")
        if not _text(value.get("work_item_id")) or type(value.get("revision")) is not int or value["revision"] < 1:
            raise ValueError("需求工作项与输入修订不能为空")
        indexed = sources(manifest)
        kinds = {row.get("kind") for row in indexed.values()}
        if not {"requirements", "android_mr"} <= kinds or not kinds <= SOURCE_KINDS:
            raise ValueError("输入需要需求文档与 Android MR；UI 设计在对应状态中检查")
        repository_snapshots(manifest)
        for source in indexed.values():
            sid = source["id"]
            if not all(_text(source.get(key)) for key in ("locator", "revision", "captured_at")):
                raise ValueError(f"{sid} 需要来源位置、版本与采集时间")
            valid, message = api.validate_file_record(source.get("artifact"), manifest["harmony"]["root"],
                                                       manifest["artifact_root"], manifest["artifact_root"])
            if not valid:
                raise ValueError(f"{sid} 来源归档无效：{message}")
            version_root = Path(manifest["artifact_root"]).resolve() / "inputs" / str(value["revision"])
            source_path = Path(source["artifact"]["path"])
            if not source_path.is_absolute() or version_root not in source_path.resolve().parents:
                raise ValueError(f"{sid} 原始来源必须使用绝对路径并归档到 inputs/{value['revision']}/")
            if source["kind"] == "design" and not _text(source.get("node_id")):
                raise ValueError(f"{sid} 设计导出需要固定 node_id")
            if source["kind"] == "android_mr":
                snapshot = repository_snapshot(source, manifest)
                root = Path(snapshot["root"]).resolve(strict=True)
                if Path(api.run_git(root, "rev-parse", "--show-toplevel")).resolve() != root:
                    raise ValueError(f"{sid} 的 repository.root 必须指向真实 Git 仓根")
                if api.run_git(root, "rev-parse", "--verify", f"{snapshot['head']}^{{commit}}") != snapshot["head"]:
                    raise ValueError(f"{sid} 的参考提交在所属仓库不可用")
                for key in ("base_commit", "head_commit", "start_commit"):
                    sha = source.get(key)
                    if not _text(sha) or len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha):
                        raise ValueError(f"{sid}/{key} 必须固定完整提交 SHA")
                    if api.run_git(root, "rev-parse", "--verify", f"{sha}^{{commit}}") != sha:
                        raise ValueError(f"{sid}/{key} 对应 Git 对象不可用")
                if not api.git_is_ancestor(root, source["base_commit"], source["head_commit"]):
                    raise ValueError(f"{sid} 的 MR base 不是 head 的祖先")
                metadata = json.loads(Path(source["artifact"]["path"]).read_text(encoding="utf-8"))
                if not isinstance(metadata, dict):
                    raise ValueError(f"{sid} 的 MR 元数据必须是对象")
                refs = metadata.get("diff_refs")
                # GitLab API v3 diff-version endpoint uses these original field names.
                if refs is None and all(key in metadata for key in (
                        "base_commit_sha", "head_commit_sha", "start_commit_sha")):
                    refs = {"base_sha": metadata["base_commit_sha"],
                            "head_sha": metadata["head_commit_sha"],
                            "start_sha": metadata["start_commit_sha"]}
                expected = {"base_sha": source["base_commit"], "head_sha": source["head_commit"],
                            "start_sha": source["start_commit"]}
                if refs != expected:
                    raise ValueError(f"{sid} 的 MR 元数据与固定 diff 提交不一致")
                if not _text(source.get("integration_basis")):
                    raise ValueError(f"{sid} 需要说明 MR 与 Android 运行参考提交的关系")
                if source.get("reference_commit") != snapshot["head"]:
                    raise ValueError(f"{sid} 的运行参考提交与当前 Android 基线不一致")
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError) as exc:
        issues.append(("delivery_inputs_invalid", str(exc)))
    return issues


def changed_paths(source: dict, manifest: dict, api: Any) -> set[str]:
    payload = api.run_git(Path(repository_snapshot(source, manifest)["root"]), "diff", "--name-only", "--no-renames", "-z",
                          source["base_commit"], source["head_commit"], "--", binary=True)
    return {p.decode("utf-8", errors="surrogateescape") for p in payload.split(b"\0") if p}


def validate_scope(manifest: dict, evidence: dict, parity: dict, api: Any) -> list[tuple[str, str]]:
    """必要依赖的处置必须进入同一 Parity/Acceptance 合同。"""
    issues = []
    try:
        value = parity.get("delivery_scope")
        if not isinstance(value, dict) or value.get("version") != VERSION:
            raise ValueError("请在范围确认中补齐 delivery_scope")
        if value.get("input_sha256") != digest(manifest.get("delivery_input")):
            raise ValueError("范围合同未绑定当前需求、设计与 MR 输入修订")
        indexed = sources(manifest)
        parity_items = _index(_rows(parity.get("items", []), "parity.items"))
        evidence_items = _index(_rows(evidence.get("items", []), "evidence.items"))
        owners = {aid: row for row in parity_items.values() for aid in _ids(row.get("acceptance_ids"))}
        required = {aid for aid, row in owners.items() if row.get("strategy") != "defer"}
        states = _index(_rows(parity.get("ui_scope", {}).get("states", []), "UI states"))

        def refs(row: dict, key: str, allowed: Any, *, empty: bool = False) -> set[str]:
            result = _ids(row.get(key), empty=empty)
            if not result <= set(allowed):
                raise ValueError(f"{row.get('id', row.get('path', '记录'))}/{key} 引用了不存在的对象")
            return result

        requirements = _rows(value.get("requirements"), "requirements")
        _index(requirements)
        used_sources, requirement_acceptance = set(), set()
        for row in requirements:
            sid = row.get("source_id")
            if sid not in indexed or indexed[sid]["kind"] != "requirements" or not _text(row.get("locator")):
                raise ValueError("每条需求需要固定原文来源与条款定位")
            used_sources.add(sid)
            aids = refs(row, "acceptance_ids", owners)
            requirement_acceptance.update(aids)
            if row.get("disposition") not in {"include", "defer"}:
                raise ValueError("需求条款必须纳入或明确延期")
            if row["disposition"] == "defer" and (aids & required or not _text(row.get("basis"))):
                raise ValueError("延期条款必须绑定延期验收项与原因")
            if row["disposition"] == "include" and not aids <= required:
                raise ValueError("纳入需求不能绑定已延期验收项")
        if not requirements or used_sources != {sid for sid, s in indexed.items() if s["kind"] == "requirements"}:
            raise ValueError("每份需求文档必须有条款处置与验收映射")

        designs = _rows(value.get("designs"), "designs")
        _index(designs)
        used_designs, included_design_states, excluded_designs = set(), set(), set()
        for row in designs:
            sid = row.get("source_id")
            if sid not in indexed or indexed[sid]["kind"] != "design" or not _text(row.get("locator")):
                raise ValueError("设计映射需要版本匹配的设计来源与节点定位")
            used_designs.add(sid)
            if row.get("disposition") == "include":
                for state_id in refs(row, "state_ids", states):
                    baseline = states[state_id].get("baseline", {})
                    source = indexed[sid]
                    if (baseline.get("kind") != "design_frame" or baseline.get("source_id") != sid
                            or baseline.get("node_id") != source.get("node_id")
                            or baseline.get("artifact") != source.get("artifact")):
                        raise ValueError(f"{sid}/{state_id} 纳入设计必须成为该状态的实际验收基准")
                    if (sid, state_id) in included_design_states:
                        raise ValueError(f"{sid}/{state_id} 设计状态映射重复")
                    included_design_states.add((sid, state_id))
            elif row.get("disposition") != "exclude" or not _text(row.get("basis")):
                raise ValueError("设计节点必须映射 UI 状态或说明排除原因")
            else:
                excluded_designs.add(sid)
        for state_id, state in states.items():
            baseline = state.get("baseline", {})
            if baseline.get("kind") == "design_frame":
                sid = baseline.get("source_id")
                if sid in excluded_designs or (sid, state_id) not in included_design_states:
                    raise ValueError(f"{state_id} 设计验收基准必须有一致的纳入映射，不能排除或遗漏")
        if used_designs != {sid for sid, s in indexed.items() if s["kind"] == "design"}:
            raise ValueError("存在未处置的设计来源")

        changes = _rows(value.get("changes"), "changes")
        seen_changes = set()
        for row in changes:
            key = (row.get("source_id"), row.get("path"))
            if key in seen_changes:
                raise ValueError("MR 文件不能重复归属")
            seen_changes.add(key)
            if row.get("disposition") == "include":
                refs(row, "parity_ids", parity_items)
            elif row.get("disposition") != "exclude" or not _text(row.get("basis")):
                raise ValueError("MR 改动必须有迁移归属或排除原因")
        expected_changes = {(sid, path) for sid, s in indexed.items() if s["kind"] == "android_mr"
                            for path in changed_paths(s, manifest, api)}
        if seen_changes != expected_changes:
            raise ValueError(f"MR 变更清单不完整或越界：缺少 {sorted(expected_changes - seen_changes)}，多出 {sorted(seen_changes - expected_changes)}")

        def has_android(ids: set[str]) -> bool:
            return any(source.get("type") == "android_source" for eid in ids
                       for source in evidence_items[eid].get("sources", []))

        def has_harmony(ids: set[str]) -> bool:
            for eid in ids:
                for source in evidence_items[eid].get("sources", []):
                    if source.get("type") == "harmony_source":
                        return True  # 源码与当前基线一致性由共享 Evidence 门禁核验。
                    if source.get("type") == "git" and _text(source.get("locator")):
                        valid, _ = api.validate_file_record(source, manifest["harmony"]["root"],
                                                            manifest["artifact_root"], manifest["artifact_root"])
                        if valid:
                            return True  # 查无实现也需要持久化目标分支检索报告。
            return False

        assessment = value.get("dependency_assessment", {})
        if assessment.get("status") != "complete" or not _text(assessment.get("basis")):
            raise ValueError("范围确认前必须完成前置能力查证，并说明调查边界")
        assessment_ids = refs(assessment, "evidence_ids", evidence_items)
        if not has_android(assessment_ids) or not has_harmony(assessment_ids):
            raise ValueError("前置能力调查需要两端证据；目标端查无实现也需保存分支检索报告")
        regression = {aid for scenario in parity.get("scenarios", []) if scenario.get("mandatory_regression") is True
                      for aid in scenario.get("acceptance_ids", [])}
        dependencies = _index(_rows(value.get("dependencies"), "dependencies"))
        prerequisite_acceptance = set()
        for dep in dependencies.values():
            if not all(_text(dep.get(key)) for key in ("behavior", "required_behavior", "basis")):
                raise ValueError(f"{dep['id']} 需要所需行为、使用条件及处置依据")
            consumers = refs(dep, "consumer_acceptance_ids", owners)
            refs(dep, "requires", dependencies, empty=True)
            refs(dep, "android_evidence_ids", evidence_items)
            if not any(s.get("type") == "android_source" for eid in dep["android_evidence_ids"]
                       for s in evidence_items[eid].get("sources", [])):
                raise ValueError(f"{dep['id']} 需要完整 Android 实现中的前置能力证据")
            coverage, action = dep.get("coverage_status"), dep.get("action")
            if coverage not in COVERAGE or action not in ACTIONS or type(dep.get("required")) is not bool:
                raise ValueError(f"{dep['id']} 的现状、处置或必要性分类无效")
            if coverage == "unknown":
                raise ValueError(f"{dep['id']} 尚未查明，不能进入范围确认")
            harmony_ids = refs(dep, "harmony_evidence_ids", evidence_items)
            if not has_harmony(harmony_ids):
                raise ValueError(f"{dep['id']} 缺少目标端源码或持久化分支检索证据")
            if not dep["required"] and action in {"defer", "blocked"} and not _text(dep.get("fallback_behavior")):
                raise ValueError(f"{dep['id']} 可选依赖缺少真实缺省行为")
            if action == "reuse":
                if coverage not in {"implemented", "partial"} or dep.get("required_behavior_available") is not True:
                    raise ValueError(f"{dep['id']} 复用必须证明本次所需行为可用")
                if not any(s.get("type") == "harmony_source" for eid in dep["harmony_evidence_ids"]
                           for s in evidence_items[eid].get("sources", [])):
                    raise ValueError(f"{dep['id']} 复用缺少目标分支源码证据")
                refs(dep, "regression_acceptance_ids", required & regression)
            elif action in {"complete", "migrate", "adapt"}:
                aids = refs(dep, "prerequisite_acceptance_ids", required)
                if aids & consumers:
                    raise ValueError(f"{dep['id']} 前置补齐需要独立验收项，不能用上层验收项自我证明")
                prerequisite_acceptance.update(aids)
        # requires 表达必要前置；子能力不能通过改为可选或挂无关消费者绕过上层目标。
        for dep in dependencies.values():
            for child_id in dep["requires"]:
                child = dependencies[child_id]
                if (child.get("required") is not True
                        or not set(dep["consumer_acceptance_ids"]) <= set(child["consumer_acceptance_ids"])):
                    raise ValueError(f"{dep['id']} 的必要二级前置 {child_id} 必须继承消费者且标记 required")
        # 依赖环先归并为一个能力组；未知二级依赖不能被跳过。
        visiting, visited = set(), set()
        def visit(did: str) -> None:
            if did in visiting:
                raise ValueError("前置依赖存在环，请先合并为可独立处置的能力组")
            if did in visited:
                return
            visiting.add(did)
            for child in dependencies[did]["requires"]:
                visit(child)
            visiting.remove(did)
            visited.add(did)
        for did in dependencies:
            visit(did)
        # 消费者记录影响范围；必要性只沿本次启用的路径传播。
        inherited = {did: set() for did in dependencies}
        for dep in dependencies.values():
            for child_id in dep["requires"]:
                inherited[child_id].update(dep["consumer_acceptance_ids"])
        active = {did: set() for did in dependencies}
        enabled_actions = {"reuse", "complete", "migrate", "adapt"}
        for did, dep in dependencies.items():
            consumers = set(dep["consumer_acceptance_ids"])
            inferred_direct = consumers - inherited[did]
            direct = (refs(dep, "direct_consumer_acceptance_ids", consumers, empty=True)
                      if "direct_consumer_acceptance_ids" in dep else inferred_direct)
            if not inferred_direct <= direct:
                raise ValueError(f"{did} 直接消费者不能遗漏未从父项继承的验收目标")
            if dep["required"] or dep["action"] in enabled_actions:
                active[did].update(direct & required)
        pending = [did for did, consumers in active.items() if consumers]
        while pending:
            did = pending.pop()
            if dependencies[did]["action"] not in enabled_actions:
                continue
            for child_id in dependencies[did]["requires"]:
                added = active[did] - active[child_id]
                if added:
                    active[child_id].update(added)
                    pending.append(child_id)
        for did, dep in dependencies.items():
            if active[did] and dep["action"] in {"defer", "blocked"}:
                raise ValueError(f"{did} 必要前置未纳入；启用路径的关联需求必须一并延期或补齐")
        if not required <= requirement_acceptance | prerequisite_acceptance | regression:
            raise ValueError("存在既无需求、也无前置补齐或回归归属的验收项")
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError) as exc:
        issues.append(("delivery_scope_invalid", str(exc)))
    return issues


def validate_baseline(state: dict, manifest: dict, evidence: dict, api: Any) -> list[tuple[str, str]]:
    try:
        baseline = state.get("baseline", {})
        kind = baseline.get("kind")
        valid, message = api.validate_file_record(baseline.get("artifact"), manifest["harmony"]["root"],
                                                  manifest["artifact_root"], manifest["artifact_root"])
        if not valid:
            raise ValueError(message)
        api.image_dimensions(Path(baseline["artifact"]["path"]))
        if kind == "design_frame":
            source = sources(manifest).get(baseline.get("source_id"), {})
            if (source.get("kind") != "design" or baseline.get("artifact") != source.get("artifact")
                    or not _text(baseline.get("node_id")) or baseline.get("node_id") != source.get("node_id")):
                raise ValueError("设计基准必须绑定已固定设计来源的原始导出图与节点")
        elif kind == "android_capture":
            if not _text(state.get("android_timestamp")):
                raise ValueError("Android 运行基准必须记录帧时间")
            items = _index(_rows(evidence.get("items", []), "evidence.items"))
            bound = [source for eid in _ids(state.get("evidence_ids")) if eid in items
                     for source in items[eid].get("sources", [])
                     if source.get("type") in {"screenshot", "recording_frame"}
                     and source.get("state_id") == state.get("id")
                     and source.get("timestamp") == state.get("android_timestamp")
                     and source.get("path") == baseline["artifact"]["path"]
                     and source.get("sha256") == baseline["artifact"]["sha256"]]
            if not bound:
                raise ValueError("旧状态基准缺少与当前状态匹配的 Android 运行证据")
        else:
            raise ValueError("UI 基准必须显式分类为 design_frame 或 android_capture")
        if not _text(state.get("reference_id")):
            raise ValueError("UI 状态需要稳定的 reference_id 标识其设计或 Android 帧")
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError) as exc:
        return [("delivery_ui_baseline_invalid", f"{state.get('id')}: {exc}")]
    return []


def reference_records(ui_scope: dict) -> dict[str, dict]:
    return {state["id"]: {**state["baseline"]["artifact"], "role": "reference_baseline", "state_id": state["id"],
                           "reference_kind": state["baseline"]["kind"], "reference_id": state["reference_id"]}
            for state in ui_scope.get("states", [])}


def prepare_ui(args: Any, manifest: dict, parity: dict, api: Any) -> dict:
    """直接审查锁定设计；原型仅为可选辅助材料。"""
    if not args.layout_spec or not args.visual_regions:
        raise ValueError("UI 基线确认需要布局规格与逐状态 visual_regions")
    if args.baseline or args.android_source or args.android_source_evidence:
        raise ValueError("同期需求从已审 ui_scope.baseline 读取来源，请勿混用存量基准参数")
    refs = reference_records(parity["ui_scope"])
    root, artifact_root = manifest["harmony"]["root"], manifest["artifact_root"]
    artifacts = [api.case_artifact_record("layout_spec", args.layout_spec, root, artifact_root),
                 api.case_artifact_record("visual_regions", args.visual_regions, root, artifact_root), *refs.values()]
    prototypes = api.parse_state_paths(args.prototype, "--prototype")
    renders = api.parse_state_paths(args.prototype_render, "--prototype-render")
    if set(prototypes) != set(renders) or not set(prototypes) <= set(refs):
        raise ValueError("可选原型与渲染图必须成对，且属于已锁定 UI 状态")
    for sid in prototypes:
        api.validate_prototype_artifact(Path(prototypes[sid]), sid)
        for role, path in (("prototype", prototypes[sid]), ("prototype_render", renders[sid])):
            record = api.case_artifact_record(role, path, root, artifact_root)
            artifacts.append({**record, "state_id": sid})
    api.validate_layout_spec(Path(args.layout_spec), sorted(refs))
    regions = api.load_visual_regions(Path(args.visual_regions), sorted(refs), refs,
                                      {sid: {"path": path} for sid, path in renders.items()}, reference_mode=True)
    return {"artifacts": artifacts, "android_sources": [], "required_states": sorted(refs),
            "visual_regions": regions, "baseline_contract_version": VERSION}


def validate_ui(review: dict, ui_scope: dict, root: str, artifact_root: str, api: Any) -> list[tuple[str, str]]:
    issues = []
    try:
        refs = reference_records(ui_scope)
        artifacts = _rows(review.get("artifacts"), "UI artifacts")
        if review.get("baseline_contract_version") != VERSION:
            raise ValueError("缺少 UI 基准合同版本")
        if set(review.get("required_states", [])) != set(refs) or len(review.get("required_states", [])) != len(refs):
            raise ValueError("UI 审核必须精确覆盖全部状态，含前置补齐页面")
        allowed = {"layout_spec", "visual_regions", "reference_baseline", "prototype", "prototype_render"}
        seen = set()
        for row in artifacts:
            key = (row.get("role"), row.get("state_id"))
            if row.get("role") not in allowed or key in seen:
                raise ValueError("UI 产物角色无效或重复")
            seen.add(key)
            valid, message = api.validate_file_record(row, root, artifact_root, artifact_root)
            if not valid:
                raise ValueError(message)
        for role in ("layout_spec", "visual_regions"):
            if sum(row.get("role") == role for row in artifacts) != 1:
                raise ValueError(f"需要唯一 {role}")
        actual = api.approved_ui_state_records(review, "reference_baseline")
        if actual != refs:
            raise ValueError("审核基准与已审范围中的原始设计/Android 来源不一致")
        layouts = [row for row in artifacts if row["role"] == "layout_spec"]
        region_file = next(row for row in artifacts if row["role"] == "visual_regions")
        prototypes = api.approved_ui_state_records(review, "prototype")
        renders = api.approved_ui_state_records(review, "prototype_render")
        if set(prototypes) != set(renders) or not set(prototypes) <= set(refs):
            raise ValueError("可选原型必须与渲染状态配对")
        for sid, row in prototypes.items():
            api.validate_prototype_artifact(Path(row["path"]), sid)
        api.validate_layout_spec(Path(layouts[0]["path"]), sorted(refs))
        regions = api.load_visual_regions(Path(region_file["path"]), sorted(refs), refs, renders, reference_mode=True)
        if regions != review.get("visual_regions"):
            raise ValueError("UI 区域规格与审核收据不一致")
        for state in ui_scope["states"]:
            sid = state["id"]
            region = regions["states"][sid]
            if region["frame_metadata"] != {key: state.get(key) for key in ("reference_id", "account_or_room", "theme")}:
                raise ValueError(f"{sid} 的状态环境与基准不一致")
            if {r["id"] for r in region["required_rois"]} != set(state["required_roi_ids"]):
                raise ValueError(f"{sid} 关键区域未精确覆盖")
            issues.extend(api.contract("visual_provenance").validate_components(region, state, refs[sid]["path"]))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError) as exc:
        issues.append(("ui_review_delivery_invalid", str(exc)))
    return issues


def review_summary(manifest: dict, parity: dict) -> str:
    rows = ["\n同期需求与前置补齐：", f"- 工作项：{manifest.get('delivery_input', {}).get('work_item_id', '待补齐')}"]
    for dep in parity.get("delivery_scope", {}).get("dependencies", []):
        if isinstance(dep, dict):
            rows.append(f"- {dep.get('id')}: {dep.get('behavior')}；现状={dep.get('coverage_status')}；"
                        f"处置={dep.get('action')}；关联验收={dep.get('consumer_acceptance_ids', [])}")
    rows.append("- 交付声明仅覆盖本次需求、前置补齐与约定回归。")
    return "\n".join(rows)


def record_inputs(args: Any, api: Any) -> int:
    """复用 record-context 的幂等日志，保存可恢复的五档案修订事务。"""
    run_dir = Path(args.run_dir).expanduser().resolve(strict=True)
    candidate = api.read_json(Path(args.input).expanduser().resolve(strict=True))
    invalidation = getattr(args, "invalidate_downstream", False)
    operation_id = str(args.operation_id).strip()
    if not operation_id:
        raise ValueError("资料登记需要非空 operation ID")
    payload_sha = digest({"candidate": candidate, "invalidate_downstream": invalidation})
    with api.locked_run(run_dir):
        current = {key: api.read_json(run_dir / name) for key, name in api.ARTIFACTS.items()}
        manifest = current["manifest"]
        if not enabled(manifest):
            raise ValueError("delivery-input 仅用于已创建的 schema 4 同期需求 run")
        api.assert_writable_run(manifest, current.values())
        if any(value.get("schema_version") != SCHEMA_VERSION for value in current.values()):
            raise ValueError("同期需求五份档案必须保持同一 schema 4")
        api.require_current_gate_contract(manifest)
        events = api.operation_events(api.read_journal(run_dir), operation_id)
        for event in events:
            if (event.get("command") != "record-context" or event.get("target") != "manifest.delivery_input"
                    or event.get("payload_sha256") != payload_sha):
                raise ValueError("该 operation ID 已被不同资料或动作使用")
        if any(event.get("status") == "committed" for event in events):
            print(json.dumps({"status": "already_committed", "operation_id": operation_id, "idempotent": True}))
            return 0
        api.assert_execution_allowed(run_dir, operation_id)
        started = next((event for event in reversed(events) if event.get("status") == "started"), None)
        if started is None:
            if not isinstance(candidate, dict):
                raise ValueError("资料输入必须为对象")
            prior = manifest.get("delivery_input", {})
            populated = bool(prior.get("sources"))
            if populated:
                for source in sources(manifest).values():
                    valid, message = api.validate_file_record(source.get("artifact"), manifest["harmony"]["root"],
                                                               manifest["artifact_root"], manifest["artifact_root"])
                    if not valid:
                        raise ValueError(f"历史输入 {source['id']} 已改变，先恢复原始归档再登记新版本：{message}")
                if not invalidation:
                    raise ValueError("来源修订需要 --invalidate-downstream，归档旧证据后重新查证范围与 UI")
                if (candidate.get("work_item_id") != prior.get("work_item_id")
                        or candidate.get("revision") != prior.get("revision", 0) + 1):
                    raise ValueError("同一工作项修订需保留身份并使 revision 递增 1")
            elif candidate.get("revision") != 1:
                raise ValueError("首次资料登记使用 revision=1")
            updated_manifest = json.loads(json.dumps(manifest))
            updated_manifest["delivery_input"] = candidate
            if populated:
                updated_manifest["android"] = api.repo_snapshot(manifest["android"]["root"], manifest["artifact_root"])
                updated_manifest["harmony"] = api.repo_snapshot(manifest["harmony"]["root"], manifest["artifact_root"])
            issues = validate_inputs(updated_manifest, api)
            if issues:
                raise ValueError("; ".join(message for _, message in issues))
            artifact_root = Path(manifest["artifact_root"]).resolve(strict=True)
            archive_parent = artifact_root / "input-revisions"
            if archive_parent.is_symlink() or artifact_root not in archive_parent.resolve().parents:
                raise ValueError("资料修订归档目录不得通过软链离开 artifact_root")
            archive = archive_parent / uuid.uuid4().hex
            archive.mkdir(parents=True, exist_ok=False)
            after = {"manifest": updated_manifest}
            for key, factory in (("evidence", api.evidence_template), ("parity", api.parity_template),
                                 ("traceability", api.traceability_template), ("verification", api.verification_template)):
                after[key] = factory() if populated else json.loads(json.dumps(current[key]))
                after[key]["schema_version"] = SCHEMA_VERSION
            if populated:
                after["parity"]["delivery_scope"] = scope_template()
                after["manifest"].setdefault("delivery_history", []).append({
                    "revision": prior["revision"], "input_sha256": digest(prior), "archive": str(archive / "before")})
            transaction = {"before": {}, "after": {}}
            for label, artifacts in (("before", current), ("after", after)):
                for key, value in artifacts.items():
                    path = archive / label / api.ARTIFACTS[key]
                    api.atomic_json_write(path, value)
                    transaction[label][key] = {"path": str(path), "sha256": api.file_sha256(path)}
            transaction_path = archive / "transaction.json"
            api.atomic_json_write(transaction_path, transaction)
            transaction_record = {"path": str(transaction_path), "sha256": api.file_sha256(transaction_path)}
            started = api.append_journal_event(run_dir, {
                "operation_id": operation_id, "command": "record-context", "target": "manifest.delivery_input",
                "status": "started", "payload_sha256": payload_sha, "transaction": transaction_record})
        valid, message = api.validate_file_record(started.get("transaction"), manifest["harmony"]["root"],
                                                   manifest["artifact_root"], manifest["artifact_root"])
        if not valid:
            raise ValueError(f"资料修订事务不可恢复：{message}")
        transaction = api.read_json(Path(started["transaction"]["path"]))
        prepared, original = {}, {}
        for key, filename in api.ARTIFACTS.items():
            records = [transaction[label][key] for label in ("before", "after")]
            for record in records:
                valid, message = api.validate_file_record(record, manifest["harmony"]["root"],
                                                           manifest["artifact_root"], manifest["artifact_root"])
                if not valid:
                    raise ValueError(f"资料修订归档已改变：{message}")
            # 比较规范化内容，允许历史文件缩进不同；只接受该事务的前态或后态。
            before, after = (api.read_json(Path(record["path"])) for record in records)
            if digest(current[key]) not in {digest(before), digest(after)}:
                raise ValueError(f"资料修订处于未决状态且 {filename} 被其他动作修改，请先恢复事务")
            prepared[key], original[key] = after, before
        # 每次恢复均重新核验两版原始资料；JSON 归档哈希不能证明其引用的文件仍完整。
        for label, input_manifest in (("历史输入", original["manifest"]), ("待提交输入", prepared["manifest"])):
            if label == "历史输入" and not input_manifest.get("delivery_input", {}).get("sources"):
                continue  # 首次登记的空模板没有历史来源。
            issues = validate_inputs(input_manifest, api)
            if issues:
                raise ValueError(f"{label} 原始归档不可用，恢复原始资料后用相同 operation ID 重试："
                                 + "; ".join(message for _, message in issues))
        for key, value in prepared.items():
            api.atomic_json_write(run_dir / api.ARTIFACTS[key], value)
        result = api.evaluate_operation(run_dir, operation_id)
        api.append_journal_event(run_dir, {
            "operation_id": operation_id, "command": "record-context", "target": "manifest.delivery_input",
            "status": "committed", "payload_sha256": payload_sha, "transaction": started["transaction"],
            "after_sha256": digest(candidate)})
        print(json.dumps({"status": "committed", "operation_id": operation_id, "run_id": prepared["manifest"]["run_id"],
                          "revision": candidate["revision"], "phase": result.phase,
                          "archive": str(Path(started["transaction"]["path"]).parent)}, ensure_ascii=False))
        return 0
