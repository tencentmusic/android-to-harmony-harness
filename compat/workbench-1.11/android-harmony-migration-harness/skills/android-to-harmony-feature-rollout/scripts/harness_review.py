"""Read-only review packages and recovery advice for the existing Harness gates.

This module creates no approvals, files, processes, or migration runs. Callers
persist candidates through record-evidence/record-parity and retain gate authority.
"""
from __future__ import annotations

import hashlib
import copy
import json
from datetime import datetime
from functools import wraps
from pathlib import Path
import runpy
from typing import Any


VERSION = 1
EFFECT_KINDS = {"device_capture", "historical_reference", "source_derived", "design_reference"}
SNAPSHOT_KEYS = ("root", "branch", "head", "worktree_fingerprint")


def _public(function: Any) -> Any:
    @wraps(function)
    def checked(*args: Any, **kwargs: Any) -> Any:
        try:
            return function(*args, **kwargs)
        except (KeyError, TypeError, AttributeError, OSError, RuntimeError) as exc:
            raise ValueError(f"Invalid review data: {exc}") from exc
    return checked


def template() -> dict[str, Any]:
    """Return an unapproved candidate; an empty package is persistable, not ready."""
    return {
        "version": VERSION, "id": "", "status": "pending",
        "android_snapshot": None, "input_refs": [], "evidence_ids": [],
        "effects": [], "open_questions": [], "presentation": None,
    }


def _object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _hash(value: Any) -> str:
    try:
        payload = json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Review data must be finite JSON: {exc}") from exc
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _snapshot(value: Any) -> dict[str, Any]:
    return {key: value.get(key) for key in SNAPSHOT_KEYS} if isinstance(value, dict) else {}


def _snapshot_matches(value: Any, baseline: Any) -> bool:
    if not isinstance(value, dict) or not isinstance(baseline, dict):
        return False
    return all(_text(value.get(key)) and value.get(key) == baseline.get(key)
               for key in ("branch", "head", "worktree_fingerprint")) and (
        not baseline.get("root") or value.get("root") == baseline.get("root")
    )


def _record_errors(record: Any, manifest: dict[str, Any], *, artifact_only: bool = True,
                   runtime_file: bool = False) -> list[str]:
    if not isinstance(record, dict) or not _text(record.get("path")) or not _text(record.get("sha256")):
        return ["file record needs path and sha256"]
    raw = Path(record["path"]).expanduser()
    if not raw.is_absolute():
        return ["file record path must be absolute"]
    try:
        path = raw.resolve(strict=True)
        roots = [manifest.get("artifact_root")]
        if not artifact_only:
            roots += [manifest.get(side, {}).get("root") for side in ("android", "harmony")
                      if isinstance(manifest.get(side), dict)]
        if not artifact_only and manifest.get("schema_version") == 4:
            roots += [source.get("repository", {}).get("root")
                      for source in manifest.get("delivery_input", {}).get("sources", [])
                      if isinstance(source, dict) and source.get("kind") == "android_mr"
                      and isinstance(source.get("repository"), dict)]
        allowed = [Path(value).expanduser().resolve(strict=True) for value in roots if _text(value)]
        if not runtime_file and (not allowed or not any(root in path.parents for root in allowed)):
            return ["file record is outside its allowed migration roots"]
        if not path.is_file() or path.stat().st_size == 0:
            return ["file record must identify a non-empty regular file"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != record["sha256"]:
            return ["file record sha256 is stale"]
    except (OSError, RuntimeError, ValueError) as exc:
        return [f"file record cannot be read: {exc}"]
    return []


def _ids(value: Any) -> bool:
    return isinstance(value, list) and all(_text(item) for item in value) and len(value) == len(set(value))


def _items(evidence: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["id"]: item for item in evidence.get("items", [])
            if isinstance(item, dict) and _text(item.get("id"))}


def scenario_contract(scenario: dict[str, Any]) -> dict[str, Any]:
    return {key: scenario.get(key) for key in (
        "id", "parity_ids", "acceptance_ids", "source_evidence_ids", "preconditions",
        "actions", "assertions", "required_execution_kind", "mandatory_regression",
    )}


def reviewed_scenario_contracts(parity: dict[str, Any], manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Keep the original approval binding while auditing explicit test exclusions.

    Exclusions reduce tests only, never claim that excluded actions were executed.
    The unchanged original contract remains bound by the human scope digest.
    """
    current = [scenario_contract(s) for s in parity.get("scenarios", []) if isinstance(s, dict)]
    records = parity.get("test_exclusions", [])
    if not isinstance(records, list):
        raise ValueError("test_exclusions must be an array of human decision records")
    seen: set[str] = set()
    for ref in records:
        errors = _record_errors(ref, manifest)
        if errors:
            raise ValueError("Test exclusion record: " + "; ".join(errors))
        decision = _object(json.loads(Path(ref["path"]).read_text(encoding="utf-8")), "test exclusion")
        sid = decision.get("scenario_id")
        if (decision.get("schema_version") != 1 or decision.get("record_type") != "harness_test_exclusion"
                or decision.get("run_id") != manifest.get("run_id") or not _text(sid) or sid in seen
                or decision.get("reviewer_kind") != "human"
                or any(not _text(decision.get(key)) for key in ("reviewer", "basis", "approval_reference", "approved_at"))):
            raise ValueError("Test exclusion requires a unique scenario and explicit human decision for this run")
        if datetime.fromisoformat(decision["approved_at"].replace("Z", "+00:00")).tzinfo is None:
            raise ValueError("Test exclusion approval timestamp needs a timezone")
        errors = _record_errors(decision.get("approval_evidence"), manifest)
        if errors:
            raise ValueError("Test exclusion human evidence: " + "; ".join(errors))
        seen.add(sid)
        matches = [index for index, scenario in enumerate(current) if scenario["id"] == sid]
        if len(matches) != 1:
            raise ValueError("Test exclusion refers to an unknown or duplicate scenario")
        original = _object(decision.get("original_contract"), "original scenario contract")
        if original != scenario_contract(original) or original.get("id") != sid:
            raise ValueError("Test exclusion original contract is incomplete or belongs to another scenario")
        removed = decision.get("excluded_action_ids")
        actions, assertions = original.get("actions"), original.get("assertions")
        if not _ids(removed) or not removed or not isinstance(actions, list) or not isinstance(assertions, list):
            raise ValueError("Test exclusion needs explicit actions and their original assertions")
        known = {action["id"] for action in actions}
        if not set(removed) < known:
            raise ValueError("Test exclusion must leave at least one original action and cannot name unknown actions")
        reduced = {**original, "actions": [a for a in actions if a["id"] not in removed],
                   "assertions": [a for a in assertions if a["action_id"] not in removed]}
        if not reduced["assertions"] or reduced != current[matches[0]]:
            raise ValueError("Test exclusion cannot alter remaining actions, assertions, prerequisites or scope")
        current[matches[0]] = original
    return current


def test_exclusion_predecessor_hashes(parity: dict[str, Any], manifest: dict[str, Any]) -> list[str]:
    """Reuse code review only when the entire prior ledger differs in approved tests.

    Fixture preparation for the excluded scenario is runtime evidence, not source.
    Other ledger fields, source snapshots and review inputs remain hash-bound.
    """
    try:
        originals = {s["id"]: s for s in reviewed_scenario_contracts(parity, manifest)}
        refs = parity.get("test_exclusions", [])
        if not refs:
            return []
        decisions = [json.loads(Path(ref["path"]).read_text(encoding="utf-8")) for ref in refs]
        prior_ref = decisions[0].get("previous_parity")
        if _record_errors(prior_ref, manifest) or any(d.get("previous_parity") != prior_ref for d in decisions):
            return []
        prior = json.loads(Path(prior_ref["path"]).read_text(encoding="utf-8"))
        if prior.get("test_exclusions"):
            return []
        restored = copy.deepcopy(parity)
        restored.pop("test_exclusions", None)
        prior.pop("test_exclusions", None)
        previous = {s["id"]: s for s in prior["scenarios"]}
        affected = {d["scenario_id"] for d in decisions}
        for scenario in restored["scenarios"]:
            if scenario["id"] not in affected:
                continue
            old = previous[scenario["id"]]
            if scenario_contract(old) != originals[scenario["id"]]:
                return []
            for key, value in originals[scenario["id"]].items():
                if key in old:
                    scenario[key] = value
                else:
                    scenario.pop(key, None)
            if "fixture" in old:
                scenario["fixture"] = old["fixture"]
            else:
                scenario.pop("fixture", None)
        return [prior_ref["sha256"]] if restored == prior else []
    except (ValueError, KeyError, TypeError, OSError, AttributeError):
        return []


@_public
def package_digest(evidence: dict[str, Any], parity: dict[str, Any], manifest: dict[str, Any]) -> str:
    """Bind only reviewed facts and the proposed scope, excluding unrelated notes.

    Presentation is separately bound to this digest, avoiding a self-hashing page.
    Scope approval/UI approval are not inputs to their own approval object.
    """
    evidence = _object(evidence, "evidence")
    parity = _object(parity, "parity")
    manifest = _object(manifest, "manifest")
    package = _object(evidence.get("review_package"), "review_package")
    refs = package.get("evidence_ids", [])
    if not _ids(refs):
        raise ValueError("review_package.evidence_ids must be unique strings")
    indexed = _items(evidence)
    if any(ref not in indexed for ref in refs):
        raise ValueError("review_package refers to missing evidence")
    selected = {key: package.get(key) for key in (
        "version", "id", "input_refs", "evidence_ids", "effects", "open_questions"
    )}
    selected["android_snapshot"] = _snapshot(package.get("android_snapshot"))
    scope_items = parity.get("items", [])
    if not isinstance(scope_items, list):
        raise ValueError("parity.items must be an array")
    return _hash({
        "version": VERSION, "run_id": manifest.get("run_id"),
        "feature_id": manifest.get("feature_id"),
        "android_snapshot": _snapshot(manifest.get("android")),
        "package": selected,
        "evidence": [indexed[ref] for ref in sorted(refs)],
        "scope_items": scope_items, "ui_scope": parity.get("ui_scope", {}),
        **({"delivery_input": manifest.get("delivery_input"), "delivery_scope": parity.get("delivery_scope")}
           if manifest.get("schema_version") == 4 else {}),
        "scenario_contracts": reviewed_scenario_contracts(parity, manifest),
    })


@_public
def validate_package(evidence: dict[str, Any], parity: dict[str, Any], manifest: dict[str, Any]) -> list[tuple[str, str]]:
    evidence = _object(evidence, "evidence")
    parity = _object(parity, "parity")
    manifest = _object(manifest, "manifest")
    package = evidence.get("review_package")
    if not isinstance(package, dict):
        return [("review_package_missing", "Generate and present the review package in this task")]
    issues: list[tuple[str, str]] = []

    def issue(code: str, message: str) -> None:
        issues.append((code, message))

    ready = package.get("status") == "ready"
    if package.get("status") not in {"pending", "ready"}:
        issue("review_package_status", "Package status must be pending or ready, never an approval")
    if not ready:
        issue("review_package_pending", "Continue read-only discovery and prepare the package before advancing evidence")
    if package.get("version") != VERSION or type(package.get("version")) is not int:
        issue("review_package_version", f"Package version must be {VERSION}")
    if ready and not _text(package.get("id")):
        issue("review_package_id", "A ready package needs a stable id")
    baseline = package.get("android_snapshot")
    if (ready or baseline is not None) and not _snapshot_matches(baseline, manifest.get("android")):
        issue("review_package_source_stale", "Reviewed Android snapshot differs from the run baseline")
    refs = package.get("evidence_ids", [])
    if not _ids(refs) or (ready and not refs):
        issue("review_package_evidence", "Use a non-empty, unique evidence ID list for a ready package")
        refs = []
    indexed = _items(evidence)
    if set(refs) - set(indexed):
        issue("review_package_evidence", "Package references unknown evidence IDs")
    scope_refs = {ref for item in parity.get("items", []) if isinstance(item, dict)
                  for ref in item.get("evidence_ids", []) if isinstance(ref, str)}
    if ready and not scope_refs <= set(refs):
        issue("review_package_scope_unreviewed", "Every evidence ID used by the proposed scope must be in the package")
    inputs = package.get("input_refs", [])
    if not isinstance(inputs, list) or (ready and not inputs):
        issue("review_package_inputs", "Record the supplied user information and material references")
        inputs = []
    for item in inputs:
        if not isinstance(item, dict) or item.get("kind") not in {"user_input", "source_entry", "provided_material"} or not _text(item.get("reference")):
            issue("review_package_inputs", "Each input needs a known kind and concrete reference")
        elif item.get("artifact") is not None:
            for error in _record_errors(item["artifact"], manifest, artifact_only=False):
                issue("review_package_input_file", error)
    effects = package.get("effects", [])
    if not isinstance(effects, list):
        issue("review_package_effect", "effects must be an array")
        effects = []
    effect_ids: set[str] = set()
    for effect in effects:
        if not isinstance(effect, dict):
            issue("review_package_effect", "Each effect must be an object")
            continue
        effect_id = effect.get("id")
        if not _text(effect_id) or effect_id in effect_ids:
            issue("review_package_effect", "Effect IDs must be non-empty and unique")
        elif isinstance(effect_id, str):
            effect_ids.add(effect_id)
        if effect.get("kind") not in EFFECT_KINDS or not _text(effect.get("description")):
            issue("review_package_effect_kind", "Classify effects as device_capture, historical_reference, or source_derived with a description")
        effect_refs = effect.get("evidence_ids", [])
        if not _ids(effect_refs) or not effect_refs or not set(effect_refs) <= set(refs):
            issue("review_package_effect_evidence", "Each effect must link reviewed evidence IDs")
        for error in _record_errors(effect.get("artifact"), manifest):
            issue("review_package_effect_file", error)
        if effect.get("kind") == "design_reference":
            inputs = manifest.get("delivery_input")
            inputs = inputs if isinstance(inputs, dict) else {}
            designs = {row.get("id"): row for row in inputs.get("sources", [])
                       if isinstance(row, dict) and row.get("kind") == "design"}
            source = designs.get(effect.get("source_id"), {})
            if manifest.get("schema_version") != 4 or source.get("artifact") != effect.get("artifact") or not source:
                issue("review_design_source", "设计展示必须绑定本次固定版本的设计来源")
        if effect.get("kind") == "device_capture":
            platform = effect.get("platform")
            if platform not in {"android", "harmony"} or not _snapshot_matches(effect.get("source_snapshot"), manifest.get(str(platform))):
                issue("review_package_effect_source", "A capture described as current needs a matching platform snapshot; otherwise classify it as a historical reference")
    questions = package.get("open_questions", [])
    if not isinstance(questions, list):
        issue("review_package_question", "open_questions must be an array")
        questions = []
    question_ids: set[str] = set()
    for question in questions:
        if not isinstance(question, dict):
            issue("review_package_question", "Each question must be an object")
            continue
        question_id = question.get("id")
        if not _text(question_id) or question_id in question_ids:
            issue("review_package_question", "Question IDs must be non-empty and unique")
        elif isinstance(question_id, str):
            question_ids.add(question_id)
        if not _text(question.get("question")) or question.get("status") not in {"open", "resolved"}:
            issue("review_package_question", "Questions need concrete text and open/resolved status")
        investigation = question.get("investigation", {})
        if not isinstance(investigation, dict) or not all((
            _ids(investigation.get("searched_paths")) and bool(investigation.get("searched_paths")),
            _ids(investigation.get("queries")) and bool(investigation.get("queries")),
            isinstance(investigation.get("candidates"), list),
            _text(investigation.get("findings")), _text(investigation.get("remaining_gap")),
        )):
            issue("review_package_question_investigation", "Record searched paths, queries, candidates, findings, and the remaining gap before asking a human")
        if type(question.get("blocks_scope", True)) is not bool:
            issue("review_package_question", "blocks_scope must be a boolean")
        if question.get("status") == "resolved" and not _text(question.get("resolution")):
            issue("review_package_question_resolution", "Resolved questions retain their concrete resolution")
    presentation = package.get("presentation")
    if presentation is not None:
        if not isinstance(presentation, dict) or not all(_text(presentation.get(key)) for key in ("thread_reference", "presented_at", "package_sha256")):
            issue("review_package_presentation", "Presentation needs the current task reference, time, and package digest")
        else:
            for error in _record_errors(presentation.get("artifact"), manifest):
                issue("review_package_presentation", error)
            try:
                if presentation["package_sha256"] != package_digest(evidence, parity, manifest):
                    issue("review_package_presentation_stale", "The displayed package no longer matches current facts or proposed scope")
            except ValueError as exc:
                issue("review_package_digest", str(exc))
    return issues


@_public
def validate_scope_approval(evidence: dict[str, Any], parity: dict[str, Any], manifest: dict[str, Any]) -> list[tuple[str, str]]:
    issues = validate_package(evidence, parity, manifest)
    approval = _object(parity, "parity").get("scope_approval", {})
    if not isinstance(approval, dict) or approval.get("status") != "approved":
        return issues + [("review_scope_pending", "Present the current package and retain the existing pending scope decision")]
    if approval.get("decision_scope") != "scope" or approval.get("reviewer_kind") != "human" or not all(_text(approval.get(key)) for key in ("reviewer", "basis", "approval_reference", "approved_at")):
        issues.append(("review_scope_human_required", "Recommendations, self-review, silence, and facts-only acknowledgements do not approve scope"))
    package = evidence.get("review_package", {})
    presentation = package.get("presentation") if isinstance(package, dict) else None
    if not isinstance(presentation, dict):
        issues.append(("review_scope_not_presented", "Bind the package actually shown in the current task"))
    try:
        digest = package_digest(evidence, parity, manifest)
        if approval.get("review_package_sha256") != digest or approval.get("review_package_id") != package.get("id"):
            issues.append(("review_scope_package_stale", "Scope approval must bind the exact current package ID and digest"))
    except ValueError as exc:
        issues.append(("review_scope_package_stale", str(exc)))
    for error in _record_errors(approval.get("approval_evidence"), manifest):
        issues.append(("review_scope_approval_evidence", error))
    if isinstance(presentation, dict) and approval.get("presented_artifact") != presentation.get("artifact"):
        issues.append(("review_scope_presented_artifact", "Approval must bind the exact presented artifact record"))
    for question in package.get("open_questions", []) if isinstance(package, dict) else []:
        if isinstance(question, dict) and question.get("status") == "open" and question.get("blocks_scope", True):
            issues.append(("review_scope_question_open", f"Resolve scope decision {question.get('id', '')}: {question.get('question', '')}"))
    return issues


@_public
def render_review_package(evidence: dict[str, Any], parity: dict[str, Any], manifest: dict[str, Any]) -> str:
    """Render the same bound facts for the current task; never infer an approval."""
    evidence = _object(evidence, "evidence")
    parity = _object(parity, "parity")
    manifest = _object(manifest, "manifest")
    package = evidence.get("review_package")
    if not isinstance(package, dict):
        return "# 查证审核包\n\n尚未生成。Agent 继续查证和准备材料；无需用户代填机器字段。\n"
    try:
        digest = package_digest(evidence, parity, manifest)
    except ValueError:
        digest = "待补齐有效证据引用"
    lines = ["# 查证审核包", "", f"功能：{manifest.get('feature_id', '')}",
             f"包：{package.get('id', '')} · {package.get('status', 'pending')}",
             f"内容摘要：{digest}", "", "## 已确认事实与适用条件", ""]
    indexed = _items(evidence)
    for ref in package.get("evidence_ids", []):
        item = indexed.get(str(ref), {})
        lines.append(f"- {ref}：{item.get('claim', '待补证据')}（{item.get('confidence', '待确认')}）")
        conditions = item.get("conditions")
        if conditions:
            lines.append("  适用条件：" + ("；".join(str(value) for value in conditions) if isinstance(conditions, list) else str(conditions)))
        for source in item.get("sources", []):
            if isinstance(source, dict):
                label = source.get("locator", source.get("type", "来源"))
                path = source.get("path")
                lines.append(f"  来源：[{label}](<{path}>)" if _text(path) else f"  来源：{label}")
    lines += ["", "## 证据与效果", ""]
    labels = {"design_reference": "本次设计基准，非运行截图", "device_capture": "运行采集（包身份另由采集合同校验）", "historical_reference": "历史或版本未核对参考", "source_derived": "源码推导原型，非真机截图"}
    for effect in package.get("effects", []):
        if isinstance(effect, dict):
            path = effect.get("artifact", {}).get("path", "") if isinstance(effect.get("artifact"), dict) else ""
            lines.append(f"- {effect.get('id', '')}：{labels.get(effect.get('kind'), '待分类')}；{effect.get('description', '')}")
            if path:
                lines.append(f"  ![审核效果](<{path}>)" if Path(path).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"} else f"  [查看材料](<{path}>)")
    if not package.get("effects"):
        lines.append("当前没有运行效果材料；源码结论与尚缺的效果证据分别说明。")
    lines += ["", "## 仍需人工决定", ""]
    open_questions = [q for q in package.get("open_questions", []) if isinstance(q, dict) and q.get("status") == "open" and q.get("blocks_scope", True)]
    for question in open_questions:
        investigation = question.get("investigation", {})
        lines += [f"- {question.get('id', '')}：{question.get('question', '')}",
                  f"  已查：{investigation.get('findings', '')}；缺口：{investigation.get('remaining_gap', '')}"]
    if not open_questions:
        lines.append("没有新的未决问题；已解决事项沿用其记录，不重复要求解释。")
    lines += ["", "## 建议与批准后下一步", ""]
    for item in parity.get("items", []):
        if isinstance(item, dict):
            lines.append(f"- {item.get('id', '')}：{item.get('behavior', '')}；建议 {item.get('strategy', '待定')}；{item.get('basis', item.get('harmony_current', ''))}")
    lines.append("请审核上述业务事实与范围决定。Agent 负责维护结构化包；仅确认事实不会批准 Scope，Scope 批准也不会提前批准后续 UI 或视觉 Gate。")
    return "\n".join(lines) + "\n"


def _execution_api() -> dict[str, Any]:
    path = Path(__file__).with_name("harness_execution.py")
    return runpy.run_path(str(path)) if path.is_file() else {}


def _nested_records(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        records = [value] if "path" in value and "sha256" in value else []
        return records + [r for child in value.values() for r in _nested_records(child)]
    if isinstance(value, list):
        return [r for child in value for r in _nested_records(child)]
    return []


def _source_path(value: Any, manifest: dict[str, Any]) -> str:
    if isinstance(value, dict):
        value = value.get("path")
    if not _text(value):
        raise ValueError("Changed source paths must be non-empty strings")
    root = Path(str(manifest.get("harmony", {}).get("root", ""))).expanduser().resolve()
    raw = Path(value).expanduser()
    path = (raw if raw.is_absolute() else root / raw).resolve()
    if root not in path.parents:
        raise ValueError("Changed path is outside the Harmony source root")
    return str(path)


def _receipt_file_errors(section: dict[str, Any], manifest: dict[str, Any]) -> list[str]:
    """Check runtime identities without treating installed tools as case artifacts.

    The sole exception is build runner_receipt.tool_files: these are local
    executable identities, often under /Applications or a runtime cache. They
    still require exact nonempty file hashes. Evidence/approval paths retain
    their normal migration-root restrictions. Nothing is executed here.
    """
    runner = section.get("runner_receipt", {})
    tools = runner.get("tool_files", []) if isinstance(runner, dict) else []
    tool_ids = {id(record) for record in tools if isinstance(record, dict)} if isinstance(tools, list) else set()
    return [error for record in _nested_records(section)
            for error in _record_errors(record, manifest, artifact_only=False,
                                         runtime_file=id(record) in tool_ids)]


def _current_executions(scenarios: list[dict[str, Any]], verification: dict[str, Any],
                        manifest: dict[str, Any], current: dict[str, Any],
                        api: dict[str, Any]) -> list[dict[str, Any]]:
    """Classify existing observations, independently of aggregate gate status.

    A valid device execution can be reused to record its missing functional
    linkage. Old-package executions are historical only; advisory impact
    selection cannot turn them into current-package evidence.
    """
    validate = api.get("validate_case")
    if not callable(validate):
        return []
    build = verification.get("build", {})
    functionals = verification.get("functional", {}).get("cases", [])
    devices = verification.get("device", {}).get("cases", [])
    functionals = [c for c in functionals if isinstance(c, dict)] if isinstance(functionals, list) else []
    devices = [c for c in devices if isinstance(c, dict)] if isinstance(devices, list) else []
    result = []
    for scenario in scenarios:
        sid = scenario.get("id")
        valid_devices = []
        issues = []
        attempts = [c for c in [*devices, *functionals] if c.get("scenario_id") == sid
                    and c.get("status") in {"passed", "failed", "rejected"}]
        diagnosis = False
        for attempt in attempts:
            record = attempt.get("execution")
            # Unreadable evidence needs diagnosis, never blind command replay.
            if _record_errors(record, manifest):
                diagnosis = True
                continue
            try:
                raw = json.loads(Path(record["path"]).read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    raise ValueError("Execution must be an object")
                if (_snapshot_matches(raw.get("source_snapshot"), current)
                        and raw.get("hap_sha256") == build.get("artifact_sha256")):
                    diagnosis = True
            except (OSError, ValueError):
                diagnosis = True
        for case in devices:
            if case.get("scenario_id") != sid:
                continue
            errors = validate(case, scenarios, manifest, build, current, "device")
            if case.get("status") == "passed" and not errors:
                valid_devices.append(case)
            else:
                issues.extend(errors or [("case_not_passed", str(case.get("id")))])
        valid_functionals = []
        for case in functionals:
            if case.get("scenario_id") != sid:
                continue
            errors = validate(case, scenarios, manifest, build, current, "functional")
            if case.get("status") != "passed":
                errors = [*errors, ("case_not_passed", str(case.get("id")))]
            if case.get("execution_kind") == "device_observed" and not any(
                    device.get("id") == case.get("device_case_id") and
                    device.get("execution") == case.get("execution") for device in valid_devices):
                errors = [*errors, ("device_link_not_current", str(case.get("id"))) ]
            if not errors:
                valid_functionals.append(case)
            else:
                issues.extend(errors)
        status = "reusable" if valid_functionals else "record_functional" if valid_devices else "needs_execution"
        result.append({"scenario_id": sid, "acceptance_ids": scenario.get("acceptance_ids", []),
                       "status": status,
                       "needs_diagnosis": status == "needs_execution" and diagnosis,
                       "execution_blockers": ["device_unavailable"] if status == "needs_execution"
                           and scenario.get("required_execution_kind") == "device_observed"
                           and verification.get("device", {}).get("status") == "blocked_no_device" else [],
                       "functional_case_ids": [c["id"] for c in valid_functionals],
                       "device_case_ids": [c["id"] for c in valid_devices],
                       "issues": issues if status == "needs_execution" else []})
    return result



def _scenario_schedule(parity: dict[str, Any], executions: list[dict[str, Any]],
                       selected: list[str], fixtures: list[dict[str, Any]],
                       shared_blockers: list[str]) -> dict[str, Any]:
    """Advisory scheduling only: dependencies cannot grant or waive acceptance.

    A dependency denotes required verified predecessor behavior, not a shared
    page or device. Ordinary entry/reset preconditions still apply to each run.
    """
    scenarios = {s["id"]: s for s in parity.get("scenarios", []) if isinstance(s, dict) and _text(s.get("id"))}
    states = {s["scenario_id"]: s for s in executions}
    fixture_ids = {s["scenario_id"] for s in fixtures}
    deps, invalid = {}, set()
    for sid, scenario in scenarios.items():
        values = scenario.get("depends_on_scenario_ids", [])
        if not _ids(values) or any(d not in scenarios or d == sid for d in values):
            invalid.add(sid)
            deps[sid] = []
        else:
            deps[sid] = values
    # Remove acyclic nodes; survivors are cycles or depend on an invalid graph.
    remaining = set(scenarios)
    while True:
        roots = {sid for sid in remaining if sid not in invalid and not set(deps[sid]) & remaining}
        if not roots:
            break
        remaining -= roots
    complete = {sid for sid, state in states.items() if state["status"] in {"reusable", "record_functional"}}
    ready, diagnosis, blocked = [], [], []
    for sid in sorted(set(selected)):
        reasons = list(shared_blockers) + states.get(sid, {}).get("execution_blockers", [])
        if sid in fixture_ids:
            reasons.append("fixture_not_ready")
        if sid not in scenarios or sid in remaining:
            reasons.append("dependency_graph_invalid")
        unmet = sorted(set(deps.get(sid, [])) - complete)
        if unmet:
            reasons.append("predecessor_not_verified")
        if reasons:
            blocked.append({"scenario_id": sid, "reasons": reasons, "depends_on_scenario_ids": unmet})
        elif states.get(sid, {}).get("needs_diagnosis"):
            diagnosis.append(sid)
        else:
            ready.append(sid)
    return {"ready_scenario_ids": ready,
            "diagnosis_scenario_ids": diagnosis, "blocked_scenarios": blocked,
            "precondition_policy": "verify_actual_entry_and_shared_environment_before_each_execution"}


def _continuation(reusable: list[dict[str, Any]], invalidated: list[dict[str, Any]],
                  executions: list[dict[str, Any]], parity: dict[str, Any],
                  evidence: dict[str, Any], independent_issues: list[Any],
                  selected_scenarios: list[str], blocked_fixtures: list[dict[str, Any]],
                  gate_state: dict[str, Any] | None) -> dict[str, Any]:
    """Expose agent-owned work; only explicit current gates authorize stopping.

    This is a list of intentions, never a queue of saved shell/device commands.
    Resuming callers re-evaluate it, then use the public operation journal before
    deciding whether any side effect actually needs to run.
    """
    gates = gate_state if isinstance(gate_state, dict) else {}
    pending: list[dict[str, Any]] = []
    def add(action: str, owner: str = "agent", **details: Any) -> None:
        pending.append({"action": action, "owner": owner, **details})
    invalid = {item["item"] for item in invalidated}
    if "review_package" in invalid:
        add("repair_or_prepare_review_package")
    elif "scope_approval" in invalid:
        # Stale/corrupt receipt inputs are repair work, not a demand for another
        # approval. A ready presentation without a prior decision needs a user.
        approval = parity.get("scope_approval", {})
        if isinstance(approval, dict) and approval.get("status") == "approved":
            add("reconcile_existing_scope_approval")
        else:
            add("request_scope_decision", "user")
    if gates.get("scope_approved") and not gates.get("ui_prototype_approved"):
        add("prepare_or_reconcile_ui_review")
    for gate, action in (("implemented", "complete_implementation"), ("wired", "complete_reachability")):
        if gates.get(gate) is False:
            add(action)
    for category, action in (("static", "complete_static_checks"), ("build", "complete_build")):
        if category in invalid or (category == "build" and gates.get("build_passed") is False):
            add(action)
    missing = sorted(set(selected_scenarios))
    shared = sorted(invalid & {"review_package", "scope_approval", "static", "build"})
    shared += [g for g in ("scope_approved", "ui_prototype_approved", "implemented", "wired", "build_passed")
               if gates.get(g) is False]
    schedule = _scenario_schedule(parity, executions, missing, blocked_fixtures, shared)
    if schedule["ready_scenario_ids"]:
        add("execute_required_scenarios", scenario_ids=schedule["ready_scenario_ids"])
    recordable = [item["scenario_id"] for item in executions if item["status"] == "record_functional"]
    if recordable:
        add("record_functional_from_current_device_evidence", scenario_ids=recordable)
    device_blocked = [item["scenario_id"] for item in schedule["blocked_scenarios"]
                      if "device_unavailable" in item["reasons"]]
    if device_blocked:
        add("restore_device_environment", scenario_ids=device_blocked,
            retry_policy="inspect_connection_and_availability; wait_only_after_independent_work_is_exhausted")
    if schedule["diagnosis_scenario_ids"]:
        add("diagnose_failed_scenarios", scenario_ids=schedule["diagnosis_scenario_ids"],
            retry_policy="inspect_failure_and_change_inputs_or_strategy_before_retry")
    fixture_ids = sorted({item["scenario_id"] for item in blocked_fixtures})
    if fixture_ids:
        add("prepare_or_repair_fixtures", scenario_ids=fixture_ids)
    graph_ids = [item["scenario_id"] for item in schedule["blocked_scenarios"]
                 if "dependency_graph_invalid" in item["reasons"]]
    if graph_ids:
        add("repair_scenario_dependencies", scenario_ids=graph_ids)
    if "device" in invalid and not missing:
        add("reconcile_device_receipt")
    if "visual" in invalid:
        add("complete_visual_comparison_or_record_existing_decision")
    if independent_issues:
        add("complete_independent_review")
    if "functional" in invalid and not missing and not recordable:
        add("reconcile_functional_receipt")
    if "delivery" in invalid or gates.get("four_documents_fresh") is False:
        add("refresh_delivery_documents_and_finalize")
    blocked_actions = [{"action": "execute_required_scenarios", "owner": "agent",
                        "scenario_ids": [item["scenario_id"]], "reasons": item["reasons"],
                        "depends_on_scenario_ids": item["depends_on_scenario_ids"]}
                       for item in schedule["blocked_scenarios"]]
    if any(item["action"] == "request_scope_decision" for item in pending):
        # Downstream implementation/execution is not authorized by a pending
        # scope decision. The current review package is already concrete.
        blocked_actions += [item for item in pending if item["owner"] == "agent"]
        pending = [item for item in pending if item["owner"] == "user"]
    if gates.get("delivery_ready") is True:
        blocked_actions = []
        status, reason, pending = "done", "authoritative_delivery_gate_passed", []
    elif any(item["owner"] == "agent" for item in pending):
        status, reason = "must_continue", None
    elif any(item["owner"] == "user" for item in pending):
        status, reason = "needs_user", "specific_unresolved_human_decision"
    else:
        # No guessed completion or external blockage from a generic tool error.
        status, reason = "must_continue", None
        add("evaluate_current_gates")
    return {"status": status, "can_end_turn": status in {"done", "needs_user", "external_block"},
            "stop_reason": reason,
            "scenario_schedule": schedule,
            "completed_items": [item["item"] for item in reusable],
            "reusable_scenario_ids": [item["scenario_id"] for item in executions if item["status"] == "reusable"],
            "pending_actions": pending,
            "blocked_actions": blocked_actions,
            "next_action": next((item for item in pending if item["owner"] == "agent"), pending[0] if pending else None),
            "resume_policy": "reconcile_current_ledgers_and_operation_journal_before_side_effects",
            "replay_saved_commands": False,
            "approval_policy": "reuse_bound_human_decisions; repair_agent_owned_evidence_without_reasking"}


@_public
def recovery_plan(manifest: dict[str, Any], evidence: dict[str, Any], parity: dict[str, Any],
                  traceability: dict[str, Any], verification: dict[str, Any],
                  current_snapshots: dict[str, Any], blockers: list[Any], *,
                  gate_state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read-only continuation advice; only unknown source impact selects all.

    Impact selection and current-package evidence validity are separate. Advice
    cannot waive a gate, replay an interrupted command, or approve anything.
    """
    for label, value in (("manifest", manifest), ("evidence", evidence), ("parity", parity),
                         ("traceability", traceability), ("verification", verification),
                         ("current_snapshots", current_snapshots)):
        _object(value, label)
    current = current_snapshots.get("harmony", {})
    required = sorted({ref for item in parity.get("items", []) if isinstance(item, dict) and item.get("strategy") != "defer"
                       for ref in item.get("acceptance_ids", []) if _text(ref)})
    scenario_values = parity.get("scenarios", [])
    scenarios = [s for s in scenario_values if isinstance(s, dict) and set(s.get("acceptance_ids", [])) & set(required)] if isinstance(scenario_values, list) else []
    mappings: dict[str, set[str]] = {}
    known_records: list[dict[str, Any]] = []
    parity_acceptance = {item.get("id"): set(item.get("acceptance_ids", [])) for item in parity.get("items", []) if isinstance(item, dict)}
    mapping_invalid = False
    for change in traceability.get("changes", []):
        if not isinstance(change, dict):
            continue
        ids = set().union(*(parity_acceptance.get(ref, set()) for ref in change.get("parity_ids", [])))
        for record in change.get("files", []):
            try:
                path = _source_path(record, manifest)
                mappings.setdefault(path, set()).update(ids & set(required))
                if isinstance(record, dict):
                    known_records.append(record)
            except ValueError:
                mapping_invalid = True
    for scenario in scenarios:
        ids = set(scenario.get("acceptance_ids", [])) & set(required)
        for record in scenario.get("source_files", []):
            try:
                path = _source_path(record, manifest)
                mappings.setdefault(path, set()).update(ids)
                if isinstance(record, dict):
                    known_records.append(record)
            except ValueError:
                mapping_invalid = True
    previous = verification.get("build", {}).get("source_snapshot") if isinstance(verification.get("build"), dict) else None
    source_drift = bool(previous) and not _snapshot_matches(previous, current)
    detected: set[str] = set()
    # Scenario source hashes can intentionally retain a pre-implementation impact
    # baseline. They must not repeatedly invalidate executions of a current build.
    if source_drift or not previous:
        for record in known_records:
            if _record_errors(record, manifest, artifact_only=False):
                try:
                    detected.add(_source_path(record, manifest))
                except ValueError:
                    mapping_invalid = True
    explicit = current.get("changed_files") if isinstance(current, dict) else None
    if isinstance(explicit, list) and (source_drift or not previous):
        for value in explicit:
            try:
                path = _source_path(value, manifest)
                artifact_root = Path(str(manifest.get("artifact_root", ""))).expanduser().resolve()
                if artifact_root not in Path(path).parents:
                    detected.add(path)
            except ValueError:
                mapping_invalid = True
    unknown = (source_drift or not previous) and (mapping_invalid or any(not mappings.get(path) for path in detected) or (source_drift and not isinstance(explicit, list)))
    code_values = {item.get("code", "") if isinstance(item, dict) else str(item[0]) if isinstance(item, (list, tuple)) and item else str(item)
                   for item in blockers}
    reusable: list[dict[str, Any]] = []
    invalidated: list[dict[str, Any]] = []
    for category in ("static", "build", "device", "visual", "functional", "delivery"):
        section = verification.get(category, {})
        complete = isinstance(section, dict) and (section.get("status") in {"passed", "not_applicable"} or (category == "delivery" and section.get("prepared_at")))
        reasons = []
        if not complete:
            reasons.append("missing_or_not_passed")
        if complete and not (category == "visual" and section.get("status") == "not_applicable") and not _snapshot_matches(section.get("source_snapshot"), current):
            reasons.append("source_snapshot_stale_or_missing")
        if complete and _receipt_file_errors(section, manifest):
            reasons.append("evidence_file_stale_or_missing")
        if any(code.startswith(category + "_") for code in code_values):
            reasons.append("current_gate_blocker")
        target = invalidated if reasons else reusable
        target.append({"item": category, "reasons": reasons or ["existing_receipt_inputs_unchanged"]})
    package_issues = validate_package(evidence, parity, manifest)
    if not _snapshot_matches(manifest.get("android"), current_snapshots.get("android")):
        package_issues.append(("review_package_current_source_changed", "Current Android source differs from the reviewed baseline"))
    (invalidated if package_issues else reusable).append({"item": "review_package", "reasons": [code for code, _ in package_issues] or ["reviewed_inputs_unchanged"]})
    approval_issues = validate_scope_approval(evidence, parity, manifest)
    if package_issues:
        approval_issues += package_issues
    (invalidated if approval_issues else reusable).append({"item": "scope_approval", "reasons": sorted({code for code, _ in approval_issues}) or ["human_decision_and_reviewed_scope_unchanged"]})
    api = _execution_api()
    executions = _current_executions(scenarios, verification, manifest, current, api)
    affected = set().union(*(mappings.get(path, set()) for path in detected)) if detected else set()
    execution_needed = {item["scenario_id"] for item in executions if item["status"] == "needs_execution"}
    # Missing reviews/visual receipts do not invalidate valid per-case execution.
    # On source drift, retain precise impact advice; report all stale bindings
    # separately instead of pretending unaffected old-package receipts are fresh.
    if unknown:
        affected.update(required)
    elif not source_drift:
        if executions:
            affected.update(ref for item in executions if item["status"] == "needs_execution" for ref in item["acceptance_ids"])
        elif not callable(api.get("validate_case")) and verification.get("functional", {}).get("status") != "passed":
            affected.update(required)
    if affected or source_drift:
        affected.update(ref for s in scenarios if s.get("mandatory_regression") is True for ref in s.get("acceptance_ids", []) if ref in required)
    blocked_fixtures: list[dict[str, Any]] = []
    selected_scenarios: list[str] = []
    for scenario in scenarios:
        if not set(scenario.get("acceptance_ids", [])) & affected:
            continue
        if (not source_drift and not unknown and executions and
                scenario.get("id") not in execution_needed):
            # Several atomic scenarios may share one acceptance ID; a missing
            # execution does not require replaying its valid sibling scenario.
            continue
        selected_scenarios.append(str(scenario.get("id", "")))
        readiness = api.get("fixture_readiness")
        fixture_issues = readiness(scenario, manifest) if callable(readiness) else [("fixture_validator_unavailable", "Fixture readiness could not be verified")]
        if fixture_issues:
            blocked_fixtures.append({"scenario_id": scenario.get("id"), "acceptance_ids": scenario.get("acceptance_ids", []), "issues": fixture_issues})
    independent = api.get("validate_independent_review")
    independent_issues = independent(verification, parity, manifest, current) if callable(independent) else [("independent_review_unavailable", "Independent review validator is unavailable")]
    android_same = _snapshot_matches(manifest.get("android"), current_snapshots.get("android"))
    harmony_same_branch = isinstance(current, dict) and current.get("branch") == manifest.get("harmony", {}).get("branch")
    continuation = _continuation(reusable, invalidated, executions, parity, evidence,
                                 independent_issues, selected_scenarios, blocked_fixtures, gate_state)
    if source_drift and execution_needed - set(selected_scenarios):
        continuation["pending_actions"].append({"action": "resolve_current_package_execution_bindings", "owner": "agent",
            "scenario_ids": sorted(execution_needed - set(selected_scenarios)),
            "reason": "Unchanged behavior impact does not make an old-package execution current; retain evidence and satisfy the existing gate contract."})
    return {
        "version": VERSION, "advisory": True, "does_not_advance_gates": True,
        "run_id": manifest.get("run_id"), "reuse_run_id": bool(manifest.get("run_id")),
        "reusable": reusable, "invalidated": invalidated,
        "changed_file_acceptance": [{"path": path, "acceptance_ids": sorted(mappings.get(path, set()))} for path in sorted(detected)],
        "retest": {"unknown_impact": unknown, "acceptance_ids": sorted(affected), "scenario_ids": sorted(set(selected_scenarios)), "blocked_fixtures": blocked_fixtures,
                   "unmapped_acceptance_ids": sorted(affected - {ref for s in scenarios for ref in s.get("acceptance_ids", [])}),
                   "unaffected_acceptance_ids": sorted(set(required) - affected),
                   "current_execution_scenario_ids": [item["scenario_id"] for item in executions if item["status"] == "reusable"],
                   "execution_rebind_required_scenario_ids": sorted(execution_needed) if source_drift else [],
                   "impact_is_not_execution_revalidation": True,
                   "required_current_package_scenario_ids": sorted(execution_needed),
                   "cross_build_execution_inheritance": "unsupported; retain old receipts and execute required current-package cases"},
        "executions": executions,
        "continuation": continuation,
        "lineage": {"action": "continue_existing_run" if android_same and harmony_same_branch else "review_rebaseline_or_explicit_child_run", "parent_run_id": manifest.get("run_id"), "automatic_new_run": False},
        "independent_review": {"status": "passed" if not independent_issues else "not_verified", "issues": independent_issues},
    }
