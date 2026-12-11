"""Read-only validation of atomic scenarios and typed execution evidence.

This module verifies recorded artifacts; it never launches an executor or turns
fixture examples into claims about a real application or device.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

Issue = tuple[str, str]
EXECUTION_KINDS = {"device_observed", "contract_executed"}
OBSERVATION_KINDS = {"ui_snapshot", "network_exchange", "consumer_event", "contract_result"}
ASSERTION_TYPES = {"equals", "not_equals", "contains", "count_equals", "distinct_count", "exists", "json_valid", "subset"}


def template() -> dict:
    return {"execution_contract_version": 1, "scenarios": []}


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _strings(value: Any, *, empty: bool = False) -> bool:
    return (isinstance(value, list) and (empty or bool(value))
            and all(_text(item) for item in value) and len(value) == len(set(value)))


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _time(value: Any) -> datetime:
    if not _text(value):
        raise ValueError("timestamp is missing")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return result


def _root(manifest: dict) -> Path:
    raw = manifest.get("artifact_root")
    if not _text(raw) or not Path(raw).is_absolute():
        raise ValueError("manifest.artifact_root must be an absolute path")
    return Path(raw).resolve(strict=True)


def _file(record: Any, root: Path | None = None) -> Path:
    if not isinstance(record, dict) or not _text(record.get("path")):
        raise ValueError("file record needs path and sha256")
    raw = Path(record["path"])
    if not raw.is_absolute():
        raise ValueError("evidence path must be absolute")
    path = raw.resolve(strict=True)
    if root is not None and root not in path.parents:
        raise ValueError("evidence is outside artifact_root")
    if not path.is_file() or record.get("sha256") != _hash(path):
        raise ValueError("file is missing or sha256 is stale")
    return path


def _json(record: Any, root: Path, record_type: str) -> dict:
    path = _file(record, root)
    def reject_constant(value: str) -> None:
        raise ValueError(f"non-finite JSON value: {value}")
    value = json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)
    if (not isinstance(value, dict) or type(value.get("schema_version")) is not int
            or value["schema_version"] != 1 or value.get("record_type") != record_type):
        raise ValueError(f"expected schema 1 {record_type} JSON, not a source file or summary")
    return value


def _snapshot(recorded: Any, current: Any) -> bool:
    keys = ("root", "branch", "head", "worktree_fingerprint")
    return (isinstance(recorded, dict) and isinstance(current, dict)
            and all(_text(current.get(key)) and recorded.get(key) == current.get(key) for key in keys))


def _scenario_map(scenarios: Any) -> dict:
    if isinstance(scenarios, dict):
        scenarios = scenarios.get("scenarios", [])
    return {item["id"]: item for item in scenarios
            if isinstance(item, dict) and _text(item.get("id"))} if isinstance(scenarios, list) else {}


def fixture_readiness(scenario: dict, manifest: dict) -> list[Issue]:
    """Empty issues means a real, hash-bound fixture is available for execution."""
    fixture = scenario.get("fixture") if isinstance(scenario, dict) else None
    if not isinstance(fixture, dict) or not _text(fixture.get("id")):
        return [("fixture_missing", "Scenario needs a named fixture")]
    if fixture.get("status") != "ready":
        return [("fixture_not_ready", f"{fixture['id']}: {fixture.get('reason') or 'fixture is unavailable'}")]
    try:
        data = _json(fixture.get("artifact"), _root(manifest), "harness_fixture")
        if data.get("fixture_id") != fixture["id"] or not isinstance(data.get("data"), dict):
            raise ValueError("fixture id or data does not match its scenario")
        if data.get("status") != "ready":
            raise ValueError("fixture artifact is not ready")
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return [("fixture_artifact_invalid", f"{fixture['id']}: {exc}")]
    return []


def validate_scenarios(parity: dict, evidence: dict, manifest: dict) -> list[Issue]:
    issues: list[Issue] = []
    if not isinstance(parity, dict) or not isinstance(evidence, dict) or not isinstance(manifest, dict):
        return [("scenario_contract_missing", "Scenario validation requires object ledgers")]
    scenarios = parity.get("scenarios")
    if (type(parity.get("execution_contract_version")) is not int
            or parity["execution_contract_version"] != 1 or not isinstance(scenarios, list)):
        return [("scenario_contract_missing", "Declare execution_contract_version=1 and atomic parity.scenarios")]
    if not isinstance(parity.get("items"), list) or not isinstance(evidence.get("items"), list):
        return [("scenario_mapping_invalid", "Parity and evidence items must be arrays")]
    if any(not isinstance(item, dict) or not isinstance(item.get("acceptance_ids"), list) for item in parity["items"]):
        return [("scenario_mapping_invalid", "Parity items need explicit acceptance id arrays")]
    required = {value for item in parity.get("items", []) if isinstance(item, dict)
                and item.get("strategy") != "defer" for value in item.get("acceptance_ids", []) if _text(value)}
    parity_ids = {item["id"] for item in parity["items"] if _text(item.get("id"))}
    evidence_ids = {item["id"] for item in evidence["items"] if isinstance(item, dict) and _text(item.get("id"))}
    covered: set[str] = set()
    seen: set[str] = set()
    all_assertions: set[str] = set()
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            issues.append(("scenario_invalid", "Each scenario must be an object"))
            continue
        sid = scenario.get("id")
        if not _text(sid) or sid in seen:
            issues.append(("scenario_id_invalid", "Scenario ids must be non-empty and unique"))
            continue
        seen.add(sid)
        for field, allowed in (("parity_ids", parity_ids), ("acceptance_ids", required),
                               ("source_evidence_ids", evidence_ids)):
            values = scenario.get(field)
            if not _strings(values) or not set(values) <= allowed:
                issues.append(("scenario_mapping_invalid", f"{sid}.{field} must reference existing required ids"))
            elif field == "acceptance_ids":
                covered.update(values)
        if _strings(scenario.get("parity_ids")) and _strings(scenario.get("acceptance_ids")):
            owned = {value for item in parity["items"] if item.get("id") in scenario["parity_ids"]
                     and item.get("strategy") != "defer" for value in item["acceptance_ids"] if _text(value)}
            if not set(scenario["acceptance_ids"]) <= owned:
                issues.append(("scenario_mapping_invalid", f"{sid}: acceptance ids must belong to the scenario's non-deferred parity ids"))
        if not _strings(scenario.get("preconditions")):
            issues.append(("scenario_preconditions_missing", f"{sid} needs explicit entry/cache/feature-state preconditions"))
        if not _text(scenario.get("required_execution_kind")) or scenario["required_execution_kind"] not in EXECUTION_KINDS:
            issues.append(("scenario_execution_kind_invalid", f"{sid} must require device_observed or contract_executed"))
        fixture = scenario.get("fixture")
        if (not isinstance(fixture, dict) or not _text(fixture.get("id"))
                or not _text(fixture.get("status")) or fixture["status"] not in {"ready", "blocked", "missing"}):
            issues.append(("scenario_fixture_invalid", f"{sid} needs fixture id/status and a materializable data artifact"))
        elif fixture["status"] != "ready" and not _text(fixture.get("reason")):
            issues.append(("scenario_fixture_reason_missing", f"{sid} needs the specific missing fixture requirement"))
        actions = scenario.get("actions")
        action_ids: set[str] = set()
        if not isinstance(actions, list) or not actions:
            issues.append(("scenario_actions_missing", f"{sid} needs atomic actions"))
        else:
            for action in actions:
                if (not isinstance(action, dict) or not _text(action.get("id"))
                        or action["id"] in action_ids or not _text(action.get("kind"))
                        or not _text(action.get("target"))):
                    issues.append(("scenario_action_invalid", f"{sid} action requires unique id, kind and concrete target"))
                else:
                    action_ids.add(action["id"])
        assertions = scenario.get("assertions")
        if not isinstance(assertions, list) or not assertions:
            issues.append(("scenario_assertions_missing", f"{sid} needs typed observable assertions"))
        else:
            for assertion in assertions:
                aid = assertion.get("id") if isinstance(assertion, dict) else None
                if (not isinstance(assertion, dict) or not _text(aid) or aid in all_assertions
                        or not _text(assertion.get("action_id")) or assertion["action_id"] not in action_ids
                        or not _text(assertion.get("type")) or assertion["type"] not in ASSERTION_TYPES
                        or not _text(assertion.get("observation_kind")) or assertion["observation_kind"] not in OBSERVATION_KINDS
                        or not _text(assertion.get("selector")) or "expected" not in assertion):
                    issues.append(("scenario_assertion_invalid", f"{sid}: assertion requires unique id, action, type, observation_kind, selector, expected"))
                else:
                    all_assertions.add(aid)
                    if assertion["type"] in {"count_equals", "distinct_count"} and (type(assertion["expected"]) is not int or assertion["expected"] < 0):
                        issues.append(("scenario_assertion_invalid", f"{aid}: count expected must be a non-negative integer"))
                    if assertion["type"] in {"exists", "json_valid"} and type(assertion["expected"]) is not bool:
                        issues.append(("scenario_assertion_invalid", f"{aid}: expected must be boolean"))
                    if assertion["type"] == "subset" and not isinstance(assertion["expected"], dict):
                        issues.append(("scenario_assertion_invalid", f"{aid}: subset expected must be an object"))
                    try:
                        _canonical(assertion["expected"])
                    except (ValueError, TypeError) as exc:
                        issues.append(("scenario_assertion_invalid", f"{aid}: expected must be finite JSON: {exc}"))
        files = scenario.get("source_files", [])
        if not isinstance(files, list):
            issues.append(("scenario_source_invalid", f"{sid}.source_files must contain path/sha256 records"))
        else:
            for record in files:
                try:
                    if not isinstance(record, dict) or not _text(record.get("path")) or not Path(record["path"]).is_absolute():
                        raise ValueError("source mapping needs an absolute path")
                    path = Path(record["path"]).resolve(strict=False)
                    recorded_hash = record.get("sha256")
                    if (path.is_dir() or not _text(recorded_hash) or len(recorded_hash) != 64
                            or any(char not in "0123456789abcdefABCDEF" for char in recorded_hash)):
                        raise ValueError("source mapping needs a file path and recorded hexadecimal sha256")
                    roots = [Path(manifest[side]["root"]).resolve() for side in ("android", "harmony")]
                    if not any(root in path.parents for root in roots):
                        raise ValueError("source mapping is outside Android/Harmony roots")
                    # This is an impact baseline, not a current source receipt.
                    # Edits/deletions trigger retesting, not scope reapproval;
                    # evidence source locators are validated separately.
                except (OSError, ValueError, TypeError, KeyError) as exc:
                    issues.append(("scenario_source_invalid", f"{sid}: {exc}"))
    if covered != required:
        issues.append(("scenario_acceptance_coverage", "Atomic scenarios must cover every non-deferred acceptance id"))
    return issues


_MISSING = object()


def _select(value: Any, selector: str) -> Any:
    for token in selector.split("."):
        if isinstance(value, dict) and token in value:
            value = value[token]
        elif isinstance(value, list) and token.isdecimal() and int(token) < len(value):
            value = value[int(token)]
        else:
            return _MISSING
    return value


def _matches(assertion: dict, actual: Any) -> bool:
    expected, kind = assertion.get("expected"), assertion.get("type")
    if kind == "exists":
        return type(expected) is bool and (actual is not _MISSING) == expected
    if actual is _MISSING:
        return False
    if kind in {"equals", "not_equals"}:
        equal = _canonical(actual) == _canonical(expected)
        return equal if kind == "equals" else not equal
    if kind == "contains":
        return ((isinstance(actual, list) and any(_canonical(item) == _canonical(expected) for item in actual))
                or (isinstance(actual, str) and isinstance(expected, str) and expected in actual))
    if kind == "count_equals":
        return type(expected) is int and isinstance(actual, (list, dict, str)) and len(actual) == expected
    if kind == "distinct_count":
        return type(expected) is int and isinstance(actual, list) and len({_canonical(item) for item in actual}) == expected
    if kind == "subset":
        return (isinstance(expected, dict) and isinstance(actual, dict)
                and all(key in actual and _canonical(actual[key]) == _canonical(value) for key, value in expected.items()))
    if kind == "json_valid":
        valid = False
        if isinstance(actual, str):
            try:
                json.loads(actual, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
                valid = True
            except ValueError:
                pass
        return type(expected) is bool and valid == expected
    return False


def validate_case(case: dict, scenarios: Any, manifest: dict, build: dict,
                  current_snapshot: dict, kind: str) -> list[Issue]:
    issues: list[Issue] = []
    if not all(isinstance(value, dict) for value in (case, manifest, build, current_snapshot)):
        return [("execution_case_invalid", "Execution validation requires object ledgers")]
    if case.get("status") != "passed":
        return [("execution_case_not_passed", "Only a passed case may satisfy executed acceptance")]
    sid = case.get("scenario_id")
    scenario = _scenario_map(scenarios).get(sid) if _text(sid) else None
    if not scenario:
        return [("execution_scenario_unbound", f"{case.get('id')}: scenario_id must identify an atomic scenario")]
    issues.extend(fixture_readiness(scenario, manifest))
    required_kind = "device_observed" if kind in {"device", "device_observed"} else scenario.get("required_execution_kind")
    if case.get("execution_kind") != required_kind or not _text(required_kind) or required_kind not in EXECUTION_KINDS:
        issues.append(("execution_kind_mismatch", f"{case.get('id')}: requires {required_kind}; static/regex checks do not satisfy device execution"))
    try:
        root = _root(manifest)
        raw = _json(case.get("execution"), root, "harness_execution")
        if (raw.get("run_id") != manifest.get("run_id") or raw.get("scenario_id") != sid
                or raw.get("execution_kind") != required_kind or raw.get("status") != "passed"
                or not _strings(raw.get("case_ids")) or case.get("id") not in raw["case_ids"]):
            raise ValueError("execution run/scenario/kind/case identity or terminal status does not match")
        if not _snapshot(raw.get("source_snapshot"), current_snapshot):
            raise ValueError("execution source snapshot is stale")
        package_hash = build.get("artifact_sha256")
        if not _text(package_hash) or raw.get("hap_sha256") != package_hash:
            raise ValueError("execution package hash does not match the current build")
        acceptance_ids = scenario.get("acceptance_ids", [])
        if not _strings(raw.get("acceptance_ids")) or set(raw["acceptance_ids"]) != set(acceptance_ids):
            raise ValueError("execution must cover all scenario acceptance ids")
        if kind == "functional":
            case_acceptance_ids = case.get("acceptance_ids", [case.get("id")])
            if not _strings(case_acceptance_ids) or not set(case_acceptance_ids) <= set(acceptance_ids):
                raise ValueError("functional acceptance ids must be owned by this scenario")
        if "acceptance_ids" in case and (not _strings(case["acceptance_ids"]) or not set(case["acceptance_ids"]) <= set(acceptance_ids)):
            raise ValueError("case acceptance ids disagree with its scenario")
        if kind in {"device", "device_observed"} and (not _strings(case.get("acceptance_ids")) or set(case["acceptance_ids"]) != set(acceptance_ids)):
            raise ValueError("device case must cover every acceptance id of its observed scenario")
        fixture = scenario.get("fixture", {})
        if raw.get("fixture") != {"id": fixture.get("id"), "sha256": fixture.get("artifact", {}).get("sha256")}:
            raise ValueError("execution fixture does not match the ready fixture artifact")
        session = raw.get("session", {})
        executor = _file(session.get("executor"))
        argv = session.get("argv")
        if (not _text(session.get("id")) or not os.access(executor, os.X_OK)
                or not isinstance(argv, list) or not argv or not all(_text(arg) for arg in argv)
                or Path(argv[0]).resolve() != executor
                or type(session.get("exit_code")) is not int or session["exit_code"] != 0):
            raise ValueError("execution needs a hash-bound executable argv and a successful exit code")
        cwd = Path(session.get("cwd", "")).resolve(strict=True)
        harmony_root = Path(manifest["harmony"]["root"]).resolve(strict=True)
        if not cwd.is_dir() or not any(cwd == allowed or allowed in cwd.parents for allowed in (root, harmony_root)):
            raise ValueError("executor cwd is outside the permitted execution roots")
        started, finished = _time(session.get("started_at")), _time(session.get("finished_at"))
        if finished < started:
            raise ValueError("execution end precedes its start")
        device = raw.get("device", {})
        if required_kind == "device_observed":
            bundle = manifest.get("application", {}).get("bundle_name")
            if not _text(bundle) or bundle in {"unknown", "待确认", "被测应用"}:
                raise ValueError("manifest.application.bundle_name is unresolved")
            if (not _text(device.get("target")) or device.get("bundle_name") != bundle
                    or device.get("foreground_bundle") != bundle):
                raise ValueError("device target or foreground application does not match the tested bundle")
            wanted_target = manifest.get("application", {}).get("target")
            if wanted_target and device["target"] != wanted_target:
                raise ValueError("device target differs from the selected target")
        actions = raw.get("actions")
        action_contracts = {item["id"]: item for item in scenario.get("actions", [])}
        if not isinstance(actions, list) or any(not isinstance(item, dict) for item in actions):
            raise ValueError("execution actions are missing")
        action_map = {item.get("id"): item for item in actions}
        if len(action_map) != len(actions) or set(action_map) != set(action_contracts):
            raise ValueError("execution actions must exactly cover the scenario")
        for action_id, action in action_map.items():
            if (action.get("status") != "completed" or action.get("target") != action_contracts[action_id]["target"]
                    or not isinstance(action.get("evidence"), list) or not action["evidence"]):
                raise ValueError(f"action {action_id} has no completed target and raw evidence")
            for record in action["evidence"]:
                observation = _json(record, root, "harness_action_observation")
                if (observation.get("session_id") != session["id"] or observation.get("scenario_id") != sid
                        or observation.get("action_id") != action_id
                        or observation.get("kind") not in OBSERVATION_KINDS
                        or not isinstance(observation.get("data"), dict)
                        or not started <= _time(observation.get("observed_at")) <= finished):
                    raise ValueError(f"{action_id}: raw action evidence has invalid identity, data or time")
                if required_kind == "device_observed" and (
                        observation["kind"] == "contract_result"
                        or observation.get("target") != device["target"]
                        or observation.get("foreground_bundle") != device["foreground_bundle"]):
                    raise ValueError(f"{action_id}: raw action evidence is not from the tested device/application")
        observations = raw.get("assertions")
        contracts = {item["id"]: item for item in scenario.get("assertions", [])}
        if not isinstance(observations, list) or any(not isinstance(item, dict) for item in observations):
            raise ValueError("typed assertion observations are missing")
        observed_map = {item.get("id"): item for item in observations}
        if len(observed_map) != len(observations) or set(observed_map) != set(contracts):
            raise ValueError("observations must exactly cover every scenario assertion")
        for assertion_id, contract in contracts.items():
            observed = observed_map[assertion_id]
            record = observed.get("observation")
            action = action_map[contract["action_id"]]
            if record not in action["evidence"]:
                raise ValueError(f"{assertion_id}: observation is not evidence from its action")
            observation = _json(record, root, "harness_action_observation")
            if (observation.get("session_id") != session["id"] or observation.get("scenario_id") != sid
                    or observation.get("action_id") != contract["action_id"]
                    or observation.get("kind") != contract.get("observation_kind")
                    or not isinstance(observation.get("data"), dict)
                    or not started <= _time(observation.get("observed_at")) <= finished):
                raise ValueError(f"{assertion_id}: raw observation identity, kind, data or time is invalid")
            if required_kind == "device_observed":
                if observation["kind"] == "contract_result":
                    raise ValueError(f"{assertion_id}: contract output cannot prove a device observation")
                if (observation.get("target") != device["target"]
                        or observation.get("foreground_bundle") != device["foreground_bundle"]):
                    raise ValueError(f"{assertion_id}: observation came from a different device/application")
            if not _matches(contract, _select(observation["data"], contract["selector"])):
                issues.append(("execution_assertion_failed", f"{sid}/{assertion_id}: observed value does not satisfy {contract['type']} expected={_canonical(contract['expected'])}"))
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        issues.append(("execution_evidence_invalid", f"{case.get('id')}: {exc}"))
    return issues


def validate_independent_review(verification: dict, parity: dict, manifest: dict,
                                current_snapshot: dict) -> list[Issue]:
    if not all(isinstance(value, dict) for value in (verification, parity, manifest, current_snapshot)):
        return [("independent_review_invalid", "Independent review requires object ledgers")]
    section = verification.get("independent_review", {})
    issues: list[Issue] = []
    try:
        if not isinstance(section, dict) or section.get("status") != "passed":
            raise ValueError("independent review is not passed")
        report = _json(section.get("report"), _root(manifest), "independent_review")
        implementer, reviewer = report.get("implementer_id"), report.get("reviewer_id")
        if (not _text(implementer) or not _text(reviewer)
                or implementer.strip().casefold() == reviewer.strip().casefold()):
            raise ValueError("implementer and reviewer must be distinct identified actors")
        if manifest.get("implementation_actor_id") and implementer != manifest["implementation_actor_id"]:
            raise ValueError("review implementer identity does not match the run")
        if report.get("run_id") != manifest.get("run_id") or not _snapshot(report.get("source_snapshot"), current_snapshot):
            raise ValueError("review run identity or source snapshot is stale")
        _time(report.get("reviewed_at"))
        cases = verification.get("functional", {}).get("cases", [])
        case_map = {case["id"]: case for case in cases if isinstance(case, dict) and _text(case.get("id"))}
        scenarios = _scenario_map(parity)
        if not case_map or len(case_map) != len(cases):
            raise ValueError("review needs uniquely identified functional executions")
        required_assertions: set[str] = set()
        for case in case_map.values():
            scenario = scenarios.get(case.get("scenario_id"))
            if scenario is None:
                raise ValueError("review case is not bound to an atomic scenario")
            required_assertions.update(item["id"] for item in scenario.get("assertions", []))
        if (not _strings(report.get("case_ids")) or set(report["case_ids"]) != set(case_map)
                or not _strings(report.get("assertion_ids")) or set(report["assertion_ids"]) != required_assertions):
            raise ValueError("review must cover the exact executed case and assertion ids")
        bindings = report.get("case_evidence")
        if not isinstance(bindings, list) or any(not isinstance(item, dict) for item in bindings):
            raise ValueError("review needs per-case execution bindings")
        bound = {item.get("case_id"): item for item in bindings}
        if len(bound) != len(bindings) or set(bound) != set(case_map):
            raise ValueError("review execution bindings do not exactly cover its cases")
        for cid, case in case_map.items():
            binding = bound[cid]
            _file(case.get("execution"), _root(manifest))
            assertion_ids = {item["id"] for item in scenarios[case["scenario_id"]]["assertions"]}
            if (case.get("status") != "passed" or binding.get("decision") != "passed"
                    or binding.get("scenario_id") != case["scenario_id"]
                    or binding.get("execution_sha256") != case["execution"]["sha256"]
                    or not _strings(binding.get("assertion_ids"))
                    or set(binding["assertion_ids"]) != assertion_ids):
                raise ValueError(f"review does not independently verify the current {cid} execution/assertions")
            case_issues = validate_case(case, parity.get("scenarios", []), manifest,
                                        verification.get("build", {}), current_snapshot, "functional")
            if case_issues:
                raise ValueError(f"review cannot promote unverified execution {cid}: {case_issues[0][1]}")
        findings = report.get("findings")
        if not isinstance(findings, list):
            raise ValueError("review findings must be an explicit list")
        ids: set[str] = set()
        for finding in findings:
            if not isinstance(finding, dict) or not _text(finding.get("id")) or finding["id"] in ids:
                raise ValueError("review finding ids must be unique")
            ids.add(finding["id"])
            state = finding.get("status")
            if state not in {"resolved", "blocked", "failed"}:
                raise ValueError("finding status must be resolved/blocked/failed; false_positive is not verification")
            finding_scenario = scenarios.get(finding.get("scenario_id"))
            if (finding_scenario is None or not _strings(finding.get("assertion_ids"))
                    or not set(finding["assertion_ids"]) <= {item["id"] for item in finding_scenario.get("assertions", [])}
                    or not set(finding["assertion_ids"]) <= required_assertions):
                raise ValueError("finding must bind reviewed scenario/assertion ids")
            if state != "resolved":
                issues.append(("independent_review_unresolved", f"{finding['id']}: {state}"))
                continue
            resolution = finding.get("resolution", {})
            case = case_map.get(resolution.get("case_id"))
            if (case is None or case.get("scenario_id") != finding["scenario_id"]
                    or resolution.get("execution_sha256") != case.get("execution", {}).get("sha256")
                    or not _text(resolution.get("basis"))):
                raise ValueError("resolved finding needs a current, verified re-execution of the affected scenario")
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        issues.append(("independent_review_invalid", str(exc)))
    return issues
