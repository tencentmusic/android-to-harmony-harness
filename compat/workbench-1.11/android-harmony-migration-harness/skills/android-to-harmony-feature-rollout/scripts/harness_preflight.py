"""Persistent execution dependencies and bounded alternatives; never grant a gate."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

KINDS = ("device", "unlock", "login", "permission", "account_role", "data", "network",
         "service", "toolchain", "signing", "resource", "tool_error", "evidence", "approval")
EFFECTS = ("read_only", "navigation", "account_write", "publish", "delete", "paid")
COVERAGE = ("protocol", "data_state", "controls", "hit_testing", "rendering", "lifecycle", "native_sdk")
NATIVE = {"controls", "hit_testing", "rendering", "lifecycle", "native_sdk"}
SHARED_ACTIONS = ("complete_build", "complete_static_checks", "complete_implementation", "complete_reachability",
                  "complete_visual_comparison_or_record_existing_decision")
FILENAME = "execution-plan.json"


def capabilities():
    return {"version": 1, "dependency_kinds": list(KINDS), "effects": list(EFFECTS),
            "coverage": list(COVERAGE), "actions": ["execution-plan", "prepare-fixtures", "android-reference"],
            "approval_collection": "with_scope_and_solution", "missing_data": "prepare_isolated_mock",
            "android_reference": "adb_screenshot_hierarchy_actions_package_identity",
            "wait_policy": "only_after_independent_work", "changes_quality_gates": False,
            "spend_unit": "integer_smallest_currency_unit", "background_wakeup": False}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def text(value):
    return isinstance(value, str) and bool(value.strip())


def strings(value, allowed=None, empty=False):
    return (isinstance(value, list) and (empty or bool(value)) and all(text(x) for x in value)
            and len(value) == len(set(value)) and (allowed is None or set(value) <= set(allowed)))


def file_record(value, root):
    require(isinstance(value, dict) and text(value.get("path")), "File record required")
    path = Path(value["path"])
    require(path.is_absolute() and Path(root).resolve() in path.resolve().parents,
            "Plan evidence must be inside artifact_root")
    require(path.is_file() and path.stat().st_size > 0 and
            hashlib.sha256(path.read_bytes()).hexdigest() == value.get("sha256"), "Plan evidence missing or stale")
    return path


def scenario_digest(parity):
    return digest([{k: v for k, v in s.items() if k not in {"fixture", "source_files"}}
                   for s in parity.get("scenarios", [])])


def validate(plan, manifest, parity):
    require(isinstance(plan, dict) and plan.get("version") == 1 and plan.get("run_id") == manifest["run_id"],
            "Execution plan version/run mismatch")
    scenarios = {s["id"]: s for s in parity.get("scenarios", [])}
    root = manifest.get("artifact_root")
    rows = plan.get("scenarios")
    require(isinstance(rows, list) and all(isinstance(r, dict) for r in rows), "Scenario plan rows required")
    require(len(rows) == len({r.get("scenario_id") for r in rows}) and
            {r.get("scenario_id") for r in rows} == set(scenarios), "Plan must cover every canonical scenario exactly once")
    for row in rows:
        sid = row["scenario_id"]
        require(strings(row.get("effects"), EFFECTS) and strings(row.get("coverage"), COVERAGE), "Effects and coverage required")
        if set(row["coverage"]) & NATIVE:
            require(scenarios[sid].get("required_execution_kind") == "device_observed",
                    "Native controls/rendering/lifecycle need a device scenario, not a contract mock")
        if row.get("mock_fixture"):
            if scenarios[sid].get("required_execution_kind") == "device_observed":
                require(row.get("injection_recipe") is not None, "Mock fallback cannot downgrade a required device scenario; provide a test-only injection recipe")
                recipe = json.loads(file_record(row["injection_recipe"], root).read_text(encoding="utf-8"))
                require(recipe.get("test_only") is True and recipe.get("release_injection") is False and
                        strings(recipe.get("steps")) and strings(recipe.get("cleanup")), "Native mock requires isolated injection and cleanup steps")
                smoke = scenarios.get(row.get("production_smoke_scenario_id"), {})
                require(smoke.get("id") != sid and smoke.get("required_execution_kind") == "device_observed" and
                        smoke.get("mandatory_regression") is True, "Native mock requires separate mandatory normal-start device smoke")
                smoke_row = next((r for r in rows if r.get("scenario_id") == smoke.get("id")), {})
                require(not smoke_row.get("mock_fixture"), "Normal-start smoke cannot use injected data")
            path = file_record(row["mock_fixture"], root)
            fixture = json.loads(path.read_text(encoding="utf-8"))
            require(fixture.get("record_type") == "harness_fixture" and fixture.get("schema_version") == 1
                    and fixture.get("status") == "ready" and fixture.get("fixture_id") == scenarios[sid].get("fixture", {}).get("id")
                    and isinstance(fixture.get("data"), dict) and fixture.get("synthetic") is True,
                    "Mock must be a ready, explicitly synthetic fixture for the same scenario")
            require(text(row.get("mock_boundary")), "State what the mock does not verify")
    dependencies = plan.get("dependencies", [])
    require(isinstance(dependencies, list) and all(isinstance(d, dict) for d in dependencies), "Dependencies must be objects")
    require(len(dependencies) == len({d.get("id") for d in dependencies}), "Dependency IDs must be stable and unique")
    for dep in dependencies:
        require(text(dep.get("id")) and dep.get("kind") in KINDS and
                dep.get("status") in {"ready", "repairable", "human", "unavailable"} and
                strings(dep.get("scenario_ids"), scenarios) and text(dep.get("reason")), "Invalid execution dependency")
        require(type(dep.get("attempts", 0)) is int and dep.get("attempts", 0) >= 0 and
                type(dep.get("max_attempts", 2)) is int and 1 <= dep.get("max_attempts", 2) <= 3,
                "Dependency recovery requires a bounded attempt count")
        if dep["status"] == "repairable":
            require(text(dep.get("recovery_action")), "Repairable dependency needs a concrete next action")
        if dep["status"] in {"human", "unavailable"}:
            require(text(dep.get("condition")), "External dependency needs a recovery condition")
        require(strings(dep.get("blocked_actions", []), SHARED_ACTIONS, empty=True),
                "Dependency blocked_actions must name supported shared tasks")
    grants = plan.get("authorizations", [])
    require(isinstance(grants, list) and all(isinstance(g, dict) for g in grants), "Authorizations must be objects")
    require(len(grants) == len({g.get("id") for g in grants}), "Unique authorization IDs required")
    for grant in grants:
        require(text(grant.get("id")) and strings(grant.get("scenario_ids"), scenarios) and
                strings(grant.get("effects"), EFFECTS) and text(grant.get("account_ref")) and
                text(grant.get("target_ref")), "Authorization needs exact scenarios/account/target/effects")
        require(type(grant.get("max_spend", 0)) is int and grant.get("max_spend", 0) >= 0, "Spend cap must use integer units")
        if "paid" in grant["effects"]:
            require(grant.get("max_spend", 0) > 0 and text(grant.get("currency")), "Paid authorization requires currency and total cap")
        file_record(grant.get("evidence"), root)
    probes = plan.get("android_probes", [])
    require(isinstance(probes, list) and all(isinstance(p, dict) for p in probes), "Android probes must be objects")
    require(len(probes) == len({p.get("id") for p in probes}), "Android probe IDs must be unique")
    for probe in probes:
        require(text(probe.get("id")) and strings(probe.get("scenario_ids"), scenarios) and
                probe.get("trigger") in {"source_runtime_conflict", "unclear_interaction", "native_lifecycle", "repeated_no_progress"}
                and isinstance(probe.get("request"), dict), "Android probe requires a concrete trigger and request")
        require(all(text(probe["request"].get(k)) for k in ("question", "expected", "state_id", "account_state")),
                "Android probe needs a reproducible question")
        require(probe.get("status", "pending") in {"pending", "resolved", "blocked"}, "Invalid probe status")
        if probe.get("status") in {"resolved", "blocked"}:
            require(text(probe.get("reason")), "Probe disposition needs a finding or recovery condition")
            file_record(probe.get("resolution_evidence"), root)
    return plan


def load(runtime, run_dir, manifest, parity=None):
    value = runtime.load(runtime.sidecar(run_dir, FILENAME))
    if value is None:
        return None
    require(value.get("run_id") == manifest["run_id"] and isinstance(value.get("events"), list)
            and value["events"], "Execution plan history invalid")
    previous, ids = None, set()
    for event in value["events"]:
        require(event.get("previous") == previous and event.get("sha256") == digest({k: v for k, v in event.items() if k != "sha256"})
                and event.get("operation_id") not in ids, "Execution plan chain invalid")
        previous = event["sha256"]
        ids.add(event["operation_id"])
    plan = value["events"][-1]["plan"]
    if parity is not None:
        validate(plan, manifest, parity)
        require(value["events"][-1]["scenario_sha256"] == scenario_digest(parity), "Plan scenario contracts changed; refresh only affected decisions")
    return value


def record(runtime, run_dir, manifest, parity, plan, operation_id):
    validate(plan, manifest, parity)
    require(text(operation_id), "operation-id required")
    value = load(runtime, run_dir, manifest) or {"run_id": manifest["run_id"], "events": []}
    request = digest(plan)
    for event in value["events"]:
        if event["operation_id"] == operation_id:
            require(event["request_sha256"] == request, "Plan operation ID reused with different input")
            return {"idempotent": True, "plan_sha256": event["sha256"]}
    if value["events"]:
        prior = {d["id"]: d for d in value["events"][-1]["plan"].get("dependencies", [])}
        for dep in plan.get("dependencies", []):
            if dep["id"] in prior:
                require(dep.get("attempts", 0) >= prior[dep["id"]].get("attempts", 0), "Recovery attempts cannot be reset")
    event = {"operation_id": operation_id, "request_sha256": request, "plan": copy.deepcopy(plan),
             "scenario_sha256": scenario_digest(parity), "previous": value["events"][-1]["sha256"] if value["events"] else None}
    event["sha256"] = digest(event)
    value["events"].append(event)
    runtime.write_json(runtime.sidecar(run_dir, FILENAME), value)
    return {"idempotent": False, "plan_sha256": event["sha256"], "approval_granted": False}


def decisions(plan, parity, reusable=()):
    rows = {r["scenario_id"]: r for r in plan["scenarios"]}
    result = []
    for scenario in parity.get("scenarios", []):
        sid = scenario["id"]
        if sid in reusable and not any(sid in d["scenario_ids"] and d.get("blocked_actions") and d["status"] != "ready"
                                      for d in plan.get("dependencies", [])):
            continue
        row = rows[sid]
        deps = [d for d in plan.get("dependencies", []) if sid in d["scenario_ids"] and d["status"] != "ready"]
        fixture_missing = scenario.get("fixture", {}).get("status") != "ready"
        # Mock bypasses missing account/data/service conditions, never tool or evidence defects.
        mockable = all(d["kind"] in {"login", "account_role", "data", "network", "service", "approval"}
                       and not d.get("blocked_actions") for d in deps)
        prepared = (not fixture_missing and row.get("mock_fixture") is not None and
                    scenario.get("fixture", {}).get("artifact") == row["mock_fixture"])
        if prepared and mockable:
            continue
        if row.get("mock_fixture") and mockable and (fixture_missing or deps):
            result.append({"scenario_id": sid, "action": "prepare_mock_fixture", "owner": "agent", "boundary": row["mock_boundary"]})
        elif deps:
            repair = next((d for d in deps if d["status"] == "repairable" and d.get("attempts", 0) < d.get("max_attempts", 2)), None)
            exhausted = any(d["status"] == "repairable" for d in deps)
            action = "repair_dependency" if repair else "revise_dependency_strategy" if exhausted else "wait_for_dependency"
            result.append({"scenario_id": sid, "action": action,
                           "owner": "agent" if repair or exhausted else "external", "dependencies": deps,
                           "next_step": repair["recovery_action"] if repair else
                               "Inspect evidence and choose an alternative or document a real external recovery condition; do not reset attempts or replay" if exhausted else
                               "Continue independent scenarios before waiting"})
        elif fixture_missing:
            result.append({"scenario_id": sid, "action": "prepare_fixture", "owner": "agent"})
    return result


def prepare(runtime, run_dir, manifest, parity, request, operation_id):
    saved = load(runtime, run_dir, manifest, parity)
    require(saved is not None, "Record the execution plan first")
    selected = request.get("scenario_ids")
    require(strings(selected), "Explicit scenario IDs required")
    plan = saved["events"][-1]["plan"]
    rows = {r["scenario_id"]: r for r in plan["scenarios"]}
    scenarios = {s["id"]: s for s in parity.get("scenarios", [])}
    require(set(selected) <= set(scenarios), "Unknown scenario")
    path = runtime.sidecar(run_dir, "fixture-preparation-" + digest(operation_id) + ".json")
    previous = runtime.load(path)
    binding = digest({"request": request, "plan": saved["events"][-1]["sha256"]})
    if previous:
        require(previous["binding"] == binding, "Fixture operation ID belongs to another plan/request")
    updated = copy.deepcopy(parity)
    for scenario in updated["scenarios"]:
        if scenario["id"] not in selected:
            continue
        row = rows[scenario["id"]]
        require(row.get("mock_fixture") is not None, "Only declared isolated mocks can be prepared")
        scenario["fixture"].update(status="ready", artifact=row["mock_fixture"],
                                   reason="Isolated synthetic fixture; " + row["mock_boundary"])
    # Only fixture metadata changes. Original scenario expectations and old receipts stay intact.
    runtime.write_json(Path(run_dir) / "parity-matrix.json", updated)
    receipt = {"binding": binding, "scenario_ids": selected, "synthetic": True,
               "changes_quality_gates": False, "next": "Execute production code with the isolated fixture and record typed observations"}
    runtime.write_json(path, receipt)
    return {"idempotent": previous is not None, "preparation": receipt}


def authorize_step(runtime, run_dir, manifest, parity, request, operation_id=None):
    effect = request.get("effect")
    require(effect in EFFECTS or effect == "interaction", "Explicit device action effect required")
    if effect in {"read_only", "navigation"}:
        require(request.get("reserved_spend", 0) == 0, "Navigation cannot reserve money")
        return None
    saved = load(runtime, run_dir, manifest, parity)
    require(saved is not None, "Record write/paid authorization during solution confirmation")
    sid = request.get("issue_id")
    plan = saved["events"][-1]["plan"]
    grant = next((g for g in plan.get("authorizations", []) if g["id"] == request.get("authorization_id")), None)
    require(grant is not None and sid in grant["scenario_ids"] and effect in grant["effects"] and
            request.get("account_ref") == grant["account_ref"] and request.get("target_ref") == grant["target_ref"],
            "Action exceeds authorized account/target/scenario/effect")
    cost = request.get("reserved_spend", 0)
    require(type(cost) is int and cost >= 0 and (cost > 0 if effect == "paid" else cost == 0), "Invalid action spend reservation")
    if effect == "paid":
        require(request.get("currency") == grant["currency"], "Spend currency mismatch")
        spent = 0
        for pattern in ("device-step-*.json", "android-reference-*.json"):
            for path in runtime.sidecar(run_dir, "state.json").parent.glob(pattern):
                old = runtime.load(path, {})
                if operation_id is not None and old.get("operation_id") == operation_id:
                    continue
                if old.get("account_ref") == grant["account_ref"] and old.get("currency") == grant["currency"]:
                    # Unknown outcomes retain their reservation. Plan revisions cannot reset spending.
                    spent += old.get("reserved_spend", 0)
        require(spent + cost <= grant["max_spend"], "Cumulative spending cap exceeded; use mock or reconcile")
    return grant["id"]


def apply(result, runtime, run_dir, manifest, parity, verification):
    saved = load(runtime, run_dir, manifest)
    plan_error = None
    if saved:
        try:
            validate(saved["events"][-1]["plan"], manifest, parity)
            require(saved["events"][-1]["scenario_sha256"] == scenario_digest(parity),
                    "Plan scenario contracts changed; refresh only affected decisions")
        except (ValueError, OSError) as exc:
            plan_error = str(exc)
    continuation = result.recovery.setdefault("continuation", {})
    visual_states = verification.get("visual", {}).get("states", [])
    if isinstance(visual_states, dict):
        visual_states = [{"id": key, **row} for key, row in visual_states.items() if isinstance(row, dict)]
    summary = {"planned_device_scenarios": [], "planned_contract_scenarios": [],
               "verified_device_scenarios": [], "verified_contract_scenarios": [], "synthetic_scenarios": [], "not_verified": [],
               "visual_gate_status": verification.get("visual", {}).get("status"),
               "visual_decisions": [{"state_id": s.get("id"), "automatic_status": (s.get("automatic") or {}).get("status"),
                                     "human_decision": (s.get("human_review") or {}).get("decision"), "acceptance_mode": s.get("acceptance_mode")}
                                    for s in visual_states if isinstance(s, dict)],
               "delivery_ready": result.gates.get("delivery_ready", False)}
    reusable = set(continuation.get("reusable_scenario_ids", []))
    for scenario in parity.get("scenarios", []):
        field = "device_scenarios" if scenario.get("required_execution_kind") == "device_observed" else "contract_scenarios"
        summary["planned_" + field].append(scenario["id"])
        if scenario["id"] not in reusable:
            summary["not_verified"].append(scenario["id"])
        else:
            summary["verified_" + field].append(scenario["id"])
        artifact = scenario.get("fixture", {}).get("artifact")
        if artifact:
            try:
                if json.loads(file_record(artifact, manifest["artifact_root"]).read_text(encoding="utf-8")).get("synthetic") is True:
                    summary["synthetic_scenarios"].append(scenario["id"])
            except (ValueError, OSError):
                pass  # The normal fixture validator reports stale or missing evidence.
    result.recovery["verification_boundary"] = summary
    if saved is None:
        result.recovery["execution_preflight"] = {"configured": False, "recommendation": "Collect dependencies and alternatives with the solution"}
        return result
    choices = ([{"action": "repair_execution_plan", "owner": "agent", "reason": plan_error,
                 "scenario_ids": [s["id"] for s in parity.get("scenarios", [])],
                 "next_step": "Restore original evidence or append a corrected plan revision; retain approvals and historical receipts"}]
               if plan_error else decisions(saved["events"][-1]["plan"], parity, reusable))
    probes = [] if plan_error else saved["events"][-1]["plan"].get("android_probes", [])
    for probe in probes:
        if probe.get("status") == "resolved":
            continue
        if probe.get("status") == "blocked":
            choices.append({"action": "wait_for_android_reference", "owner": "external", "scenario_ids": probe["scenario_ids"],
                            "operation_id": probe["id"], "reason": probe["reason"]})
            continue
        receipt_path = runtime.sidecar(run_dir, "android-reference-" + digest(probe["id"]) + ".json")
        receipt = runtime.load(receipt_path)
        if receipt and receipt.get("request_sha256") != digest(probe["request"]):
            choices.append({"action": "repair_android_probe_identity", "owner": "agent", "scenario_ids": probe["scenario_ids"],
                            "operation_id": probe["id"], "reason": "Changed probe request needs a new operation ID; retain old observation"})
            continue
        if receipt is None:
            choices.append({"action": "collect_android_reference", "owner": "agent",
                            "scenario_ids": probe["scenario_ids"], "operation_id": probe["id"], "request": probe["request"]})
        else:
            resolution = runtime.load(runtime.sidecar(run_dir, "android-resolution-" + digest(probe["id"]) + ".json"))
            reconciled = False
            if resolution and resolution.get("original_sha256") == runtime.file_hash(receipt_path):
                try:
                    file_record(resolution["request"]["evidence"], manifest["artifact_root"])
                    reconciled = True
                except (KeyError, ValueError, OSError):
                    pass
            ready = receipt.get("status") == "completed" or reconciled
            choices.append({"action": "analyze_android_reference" if ready else "inspect_android_reference_failure", "owner": "agent",
                            "scenario_ids": probe["scenario_ids"], "operation_id": probe["id"],
                            "reason": "Compare observations with source and Harmony; record resolved finding or a concrete blocked condition" if ready else
                                      receipt.get("error", "Probe outcome unresolved; inspect before retry")})
    if choices and result.gates.get("delivery_ready"):
        result.gates.update(delivery_ready=False, no_open_blocker=False)
        result.phase = "functional_parity_passed"
        result.claim_level = "功能对齐已验证，执行计划尚未收尾"
        result.blockers.append({"code": "execution_plan_unfinished", "message": "Declared source probes or execution dependencies remain"})
    summary["delivery_ready"] = result.gates.get("delivery_ready", False)
    result.recovery["execution_preflight"] = {"configured": True, "choices": choices,
        "plan_sha256": saved["events"][-1]["sha256"], "android_probe_triggers": ["source_runtime_conflict", "unclear_interaction", "native_lifecycle", "repeated_no_progress"]}
    acceptance = result.recovery.get("acceptance", {})
    if acceptance.get("run_budget_exhausted") or acceptance.get("closed"):
        return result
    actions = [{**c, "scenario_ids": c.get("scenario_ids", [c.get("scenario_id")])} for c in choices if c["owner"] == "agent"]
    acceptance_holds = {row["issue_id"] for row in continuation.get("scenario_schedule", {}).get("parked_issues", [])}
    parked = [a for a in actions if a["action"] != "repair_execution_plan" and set(a["scenario_ids"]) & acceptance_holds]
    continuation.setdefault("blocked_actions", []).extend({**a, "reason": "Acceptance issue remains held"} for a in parked)
    actions = [a for a in actions if a not in parked]
    held = {sid for c in choices for sid in c.get("scenario_ids", [c.get("scenario_id")]) if sid}
    # A pending source finding also holds scenarios that rely on that behavior.
    while True:
        downstream = {s["id"] for s in parity.get("scenarios", [])
                      if set(s.get("depends_on_scenario_ids", [])) & held}
        if downstream <= held:
            break
        held.update(downstream)
    schedule = continuation.get("scenario_schedule", {})
    for key in ("ready_scenario_ids", "diagnosis_scenario_ids"):
        if key in schedule:
            schedule[key] = [sid for sid in schedule[key] if sid not in held]
    for action in continuation.get("pending_actions", []):
        if action.get("scenario_ids"):
            parked = [sid for sid in action["scenario_ids"] if sid in held]
            if parked:
                continuation.setdefault("blocked_actions", []).append(
                    {**action, "scenario_ids": parked, "reason": "Declared execution prerequisite remains"})
            action["scenario_ids"] = [sid for sid in action.get("scenario_ids", []) if sid not in held]
    continuation["pending_actions"] = [a for a in continuation.get("pending_actions", [])
        if "scenario_ids" not in a or a["scenario_ids"]]
    shared = {name for dep in saved["events"][-1]["plan"].get("dependencies", [])
              if not plan_error and dep["status"] != "ready" for name in dep.get("blocked_actions", [])}
    if shared:
        continuation.setdefault("blocked_actions", []).extend(
            {**a, "reason": "Declared shared prerequisite remains"} for a in continuation["pending_actions"] if a["action"] in shared)
        continuation["pending_actions"] = [a for a in continuation["pending_actions"] if a["action"] not in shared]
    if choices:
        dependent = {"complete_independent_review", "reconcile_functional_receipt",
                     "refresh_delivery_documents_and_finalize", "evaluate_current_gates"}
        acceptance = result.recovery.get("acceptance", {})
        if acceptance.get("configured") and not acceptance.get("closeout_unrecorded"):
            dependent.add("complete_acceptance_closeout")
        blocked = continuation.setdefault("blocked_actions", [])
        blocked.extend({**a, "reason": "Declared execution prerequisite remains"}
                       for a in continuation["pending_actions"] if a["action"] in dependent)
        continuation["pending_actions"] = [a for a in continuation["pending_actions"] if a["action"] not in dependent]
    remaining = continuation["pending_actions"]
    if not actions and choices and not remaining and not result.gates.get("delivery_ready"):
        external = [c for c in choices if c["owner"] == "external"]
        continuation.update(status="external_block" if external else "blocked_with_gaps", can_end_turn=True,
                            next_action=external[0] if external else None,
                            stop_reason="Independent work exhausted; listed dependencies remain",
                            blocked_actions=continuation.get("blocked_actions", []) + choices)
    elif remaining:
        runnable = any(a.get("owner") == "agent" for a in remaining)
        continuation.update(status="must_continue" if runnable else "needs_user", can_end_turn=not runnable,
                            next_action=next((a for a in remaining if a.get("owner") == "agent"), remaining[0]))
    # Existing quality blockers remain authoritative; supplement their recovery with concrete local work.
    if actions and not result.gates.get("delivery_ready"):
        existing = continuation.get("pending_actions", [])
        if not any(a.get("action") == "reconcile_acceptance_attempt" for a in existing):
            continuation.update(status="must_continue", can_end_turn=False,
                                pending_actions=actions + existing, next_action=actions[0], stop_reason=None)
    result.next_actions = [a["action"] for a in continuation.get("pending_actions", [])]
    if not result.next_actions and choices and continuation.get("next_action"):
        result.next_actions = [continuation["next_action"]["action"]]
    return result
