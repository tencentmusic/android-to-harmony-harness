"""Persistent acceptance budgets and self-review, separate from quality evidence."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import time
from pathlib import Path

VERSION = 1
FILENAME = "acceptance.json"
FAILURE_KINDS = ("product_bug", "evidence_missing", "fixture_missing", "tool_error", "environment")
DEFAULT_POLICY = {"max_attempts": 5, "max_no_progress": 2, "issue_seconds": 1800,
                  "run_seconds": 14400, "max_spend": 0, "score_threshold": 80}
DIMENSIONS = {"layout": 30, "content_resources": 25, "visual_style": 25, "state_feedback": 20}
ACTION_LANES = {
    "complete_build": "gate:build", "complete_static_checks": "gate:static",
    "complete_implementation": "gate:implementation", "complete_reachability": "gate:implementation",
    "complete_visual_comparison_or_record_existing_decision": "gate:visual",
    "complete_independent_review": "gate:review",
    "refresh_delivery_documents_and_finalize": "gate:delivery",
    "restore_device_environment": "gate:environment",
}
CLOSEOUT_ITEMS = ("knowledge", "normal_start", "configuration", "git_delivery", "acceptance_report")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def number(value, name, minimum=0):
    require(type(value) in (int, float) and math.isfinite(value) and value >= minimum,
            f"{name} must be a finite number >= {minimum}")
    return value


def evidence_records(records, root):
    require(isinstance(records, list) and bool(records), "Nonempty evidence records required")
    for record in records:
        require(isinstance(record, dict) and text(record.get("path")), "Invalid evidence record")
        path = Path(record["path"])
        require(path.is_absolute() and path.is_file() and path.stat().st_size > 0,
                "Evidence must be a nonempty absolute file")
        require(Path(root).resolve() in path.resolve().parents, "Evidence escapes artifact_root")
        require(hashlib.sha256(path.read_bytes()).hexdigest() == record.get("sha256"), "Evidence hash mismatch")


def initial(run_id):
    return {"version": VERSION, "run_id": run_id, "events": []}


def load_state(runtime, run_dir, manifest):
    value = runtime.load(runtime.sidecar(run_dir, FILENAME))
    if value is None:
        return None
    require(isinstance(value, dict) and value.get("version") == VERSION
            and value.get("run_id") == manifest["run_id"] and isinstance(value.get("events"), list),
            "Acceptance state belongs to another run or is malformed")
    previous, operations = None, set()
    for event in value["events"]:
        require(isinstance(event, dict), "Invalid acceptance event")
        body = {k: v for k, v in event.items() if k != "sha256"}
        require(event.get("previous") == previous and event.get("sha256") == digest(body),
                "Acceptance event chain is corrupt")
        require(text(event.get("operation_id")) and event["operation_id"] not in operations,
                "Duplicate acceptance operation")
        operations.add(event["operation_id"])
        previous = event["sha256"]
    derive(value)
    return value


def derive(value, now=None):
    now = time.time() if now is None else now
    state = {"policy": dict(DEFAULT_POLICY), "issues": {}, "scores": {}, "closeout": {},
             "configured": False, "closed": None, "phase_seconds": {}, "clock_state": "active"}
    pauses, paused_at = [], None
    for event in value["events"]:
        p, at = event["payload"], event["at"]
        kind = p["kind"]
        if kind == "configure":
            require(not state["configured"], "Acceptance policy is immutable after configuration")
            state.update(policy=p["policy"], configured=True)
            continue
        require(state["configured"], "Configure acceptance before recording work")
        if kind == "clock":
            if p["state"] in {"pause", "wait"} and paused_at is None:
                paused_at = at
            elif p["state"] == "active" and paused_at is not None:
                pauses.append((paused_at, at))
                paused_at = None
            state["clock_state"] = p["state"]
            continue
        if kind == "score":
            state["scores"][p["state_id"]] = {**p, "at": at, "context": event["context"]}
            continue
        if kind == "closeout":
            state["closeout"][p["item"]] = {**p, "at": at, "context": event["context"]}
            continue
        if kind in {"close", "resume"}:
            state["closed"] = {**p, "at": at} if kind == "close" else None
            continue
        issue_id = p["issue_id"]
        issue = state["issues"].setdefault(issue_id, {"issue_id": issue_id, "attempts": [],
                "no_progress": 0, "blocked": None})
        if kind == "start":
            require(not issue["attempts"] or issue["attempts"][-1].get("finished_at") is not None,
                    "Unresolved attempt must be reconciled before retry")
            issue["attempts"].append({**p, "attempt_id": event["operation_id"], "started_at": at,
                                      "context": event["context"]})
        elif kind == "timing_reconciliation":
            attempt = next(a for a in issue["attempts"] if a["attempt_id"] == p["attempt_id"])
            attempt.setdefault("excluded_intervals", []).extend(p["excluded_intervals"])
        elif kind == "finish":
            require(bool(issue["attempts"]), "No attempt to finish")
            attempt = issue["attempts"][-1]
            require(attempt["attempt_id"] == p["attempt_id"] and "finished_at" not in attempt,
                    "Attempt identity mismatch or already finished")
            attempt.update(finished_at=at, result=p, result_context=event["context"])
            issue["no_progress"] = 0 if p["progress"] else issue["no_progress"] + 1
        elif kind == "block":
            issue["blocked"] = {**p, "at": at}
        elif kind == "reopen":
            issue["blocked"] = None
            issue["no_progress"] = 0
        else:
            raise ValueError("Unknown acceptance event kind")
    if paused_at is not None:
        pauses.append((paused_at, now))
    elapsed, spend, pending, excluded = 0, 0, [], 0
    for issue in state["issues"].values():
        seconds, cost = 0, 0
        for attempt in issue["attempts"]:
            end, start = attempt.get("finished_at", now), attempt["started_at"]
            intervals = sorted((max(start, a), min(end, b)) for a, b in
                               pauses + attempt.get("excluded_intervals", []) if min(end, b) > max(start, a))
            merged = []
            for a, b in intervals:
                if merged and a <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
                else:
                    merged.append((a, b))
            inactive = sum(b - a for a, b in merged)
            if attempt["phase"] == "wait":
                inactive = max(0, end - start)
            duration = max(0, end - start - inactive)
            excluded += inactive
            seconds += duration
            result = attempt.get("result")
            cost += result["spent"] if result else attempt["reserved_spend"]
            phase = attempt["phase"]
            state["phase_seconds"][phase] = state["phase_seconds"].get(phase, 0) + duration
            if result is None:
                pending.append(issue["issue_id"])
        reasons = []
        if issue["blocked"]:
            reasons.append("external_condition")
        if issue["issue_id"] in pending:
            reasons.append("attempt_in_doubt")
        if len(issue["attempts"]) >= state["policy"]["max_attempts"]:
            reasons.append("attempt_budget")
        if issue["no_progress"] >= state["policy"]["max_no_progress"]:
            reasons.append("no_progress_budget")
        if seconds >= state["policy"]["issue_seconds"]:
            reasons.append("issue_time_budget")
        issue.update(elapsed_seconds=seconds, spent=cost, hold_reasons=reasons)
        elapsed += seconds
        spend += cost
    state.update(elapsed_seconds=elapsed, spent_or_reserved=spend, pending_issue_ids=pending,
                 excluded_wait_seconds=excluded, run_budget_exhausted=elapsed >= state["policy"]["run_seconds"])
    return state


def context_digest(manifest, verification, snapshots, parity=None):
    # Finalize only binds documents; it must not invalidate a closeout just recorded.
    return digest({"run_id": manifest["run_id"], "source": snapshots.get("harmony"),
                   "build": verification.get("build"), "package_set": verification.get("package_set"),
                   "ui_scope": (parity or {}).get("ui_scope"), "scenarios": (parity or {}).get("scenarios")})


def record(runtime, run_dir, manifest, parity, payload, operation_id, context, now=None):
    # Pause must remain available during a long build; serialize only this short event append.
    with runtime.file_lock(runtime.sidecar(run_dir, "acceptance.lock"), timeout=2) as acquired:
        require(acquired, "Acceptance recording busy; retry the same event ID")
        return _record(runtime, run_dir, manifest, parity, payload, operation_id, context, now)


def _record(runtime, run_dir, manifest, parity, payload, operation_id, context, now=None):
    require(text(operation_id) and isinstance(payload, dict), "operation-id and JSON object required")
    path = runtime.sidecar(run_dir, FILENAME)
    value = load_state(runtime, run_dir, manifest) or initial(manifest["run_id"])
    request = digest(payload)
    prior = next((e for e in value["events"] if e["operation_id"] == operation_id), None)
    if prior:
        require(prior["request_sha256"] == request, "Operation ID reused with different payload")
        return {"idempotent": True, "event": prior, "state": derive(value)}
    state = derive(value, now)
    p = copy.deepcopy(payload)
    kind = p.get("kind")
    at = time.time() if now is None else number(now, "time")
    require(not value["events"] or at >= value["events"][-1]["at"], "Clock moved backwards")
    require(kind in {"configure", "start", "finish", "block", "reopen", "score", "closeout", "close", "resume", "clock", "timing_reconciliation"},
            "Unknown acceptance event kind")
    root = manifest.get("artifact_root", run_dir)
    if kind == "configure":
        require(not state["configured"], "Acceptance already configured; budgets cannot be reset")
        policy = p.get("policy", {})
        require(isinstance(policy, dict) and not set(policy) - set(DEFAULT_POLICY), "Unknown budget setting")
        policy = {**DEFAULT_POLICY, **policy}
        for name, val in policy.items():
            number(val, name, 0 if name == "max_spend" else 1)
        require(type(policy["max_attempts"]) is int and 1 <= policy["max_attempts"] <= 5,
                "max_attempts must be an integer from 1 to 5")
        require(type(policy["max_no_progress"]) is int and 1 <= policy["max_no_progress"] <= 2,
                "max_no_progress must be 1 or 2")
        require(policy["score_threshold"] <= 100, "Score threshold exceeds 100")
        if policy["max_spend"]:
            require(text(p.get("spend_authorization")), "Explicit cumulative spending authorization required")
            evidence_records(p.get("authorization_evidence"), root)
        p["policy"] = policy
    else:
        require(state["configured"], "Configure acceptance first")
        require(not state["closed"] or kind in {"resume", "clock"}, "Acceptance closed; explicit resume required")
    if kind == "clock":
        require(p.get("state") in {"active", "pause", "wait"} and text(p.get("reason")), "Clock state and reason required")
    if kind in {"start", "finish", "block", "reopen", "timing_reconciliation"}:
        ids = {s["id"] for s in parity.get("scenarios", [])}
        require(p.get("issue_id") in ids | set(ACTION_LANES.values()),
                "Issue must use an existing scenario ID or a published gate lane; no renamed retry counters")
        issue = state["issues"].get(p["issue_id"], {"attempts": [], "hold_reasons": []})
    if kind == "start":
        require(state["clock_state"] == "active", "Resume the execution clock before starting work")
        require(not issue["hold_reasons"] and not state["run_budget_exhausted"], "Acceptance budget/condition holds this issue")
        require(not state["pending_issue_ids"], "Reconcile the previous attempt before starting another")
        require(p.get("failure_kind") in FAILURE_KINDS, "Classify the failure before an attempt")
        require(all(text(p.get(k)) for k in ("hypothesis", "next_action", "strategy")), "Hypothesis, strategy and next_action required")
        require(p.get("phase") in {"prepare", "execute", "diagnose", "repair", "retest", "wait", "closeout"}, "Unknown timing phase")
        reserved = number(p.get("reserved_spend", 0), "reserved_spend")
        p["reserved_spend"] = reserved
        require(reserved == 0 or state["spent_or_reserved"] + reserved <= state["policy"]["max_spend"], "Cumulative spend budget exceeded")
        if issue["attempts"] and issue["attempts"][-1].get("result", {}).get("progress") is False:
            require(p["strategy"] != issue["attempts"][-1]["strategy"], "Change diagnosis strategy after no progress")
    elif kind == "timing_reconciliation":
        attempt = next((a for a in issue["attempts"] if a["attempt_id"] == p.get("attempt_id")), None)
        require(attempt is not None and text(p.get("reason")), "Timing reconciliation needs an existing attempt and reason")
        evidence_records(p.get("evidence"), root)
        intervals = p.get("excluded_intervals")
        require(isinstance(intervals, list) and bool(intervals), "Explicit inactive intervals required")
        for interval in intervals:
            require(isinstance(interval, list) and len(interval) == 2, "Invalid inactive interval")
            a, b = (number(x, "interval") for x in interval)
            require(attempt["started_at"] <= a < b <= attempt.get("finished_at", at), "Inactive interval outside the attempt")
    elif kind == "finish":
        require(type(p.get("progress")) is bool and text(p.get("finding")), "Finding and boolean progress required")
        require(p.get("outcome") in {"improved", "unchanged", "candidate_fixed", "blocked", "tool_failed", "interrupted"}, "Invalid attempt outcome")
        require(not p["progress"] or p["outcome"] in {"improved", "candidate_fixed"}, "Progress requires an observed improvement")
        number(p.get("spent"), "spent")
        evidence_records(p.get("evidence"), root)
        uncertain = [r["operation_id"] for file in path.parent.glob("device-step-*.json")
                     if (r := runtime.load(file, {})).get("attempt_id") == p.get("attempt_id")
                     and r.get("status") in {"started", "in_doubt"}]
        require(not uncertain or (isinstance(p.get("reconciled_step_ids"), list)
                and set(uncertain) <= set(p["reconciled_step_ids"])),
                "Explicitly reconcile unfinished device steps with outcome evidence")
        # Record actual overspend rather than rejecting the receipt and losing the fact.
    elif kind in {"block", "reopen"}:
        require(text(p.get("reason")) and text(p.get("condition")), "Reason and concrete recovery condition required")
        require(not issue["attempts"] or "finished_at" in issue["attempts"][-1], "Reconcile attempt first")
        evidence_records(p.get("evidence"), root)
    elif kind == "score":
        states = {s["id"] for s in parity.get("ui_scope", {}).get("states", [])}
        require(p.get("state_id") in states, "Score must bind a canonical UI state")
        require(p.get("rubric_version") == VERSION, "Unknown self-review rubric")
        require(text(p.get("reviewer")) and text(p.get("region")), "Reviewer and business region required")
        require(p.get("confidence") in {"high", "medium", "low"}, "Confidence required")
        require(p.get("functional_status") in {"passed", "failed", "unverified"}, "Separate functional status required")
        require(isinstance(p.get("critical_findings"), list), "Critical findings must be listed")
        require(isinstance(p.get("dimensions"), dict) and set(p["dimensions"]) == set(DIMENSIONS), "All rubric dimensions required")
        total = 0
        for key, weight in DIMENSIONS.items():
            row = p["dimensions"][key]
            require(isinstance(row, dict) and text(row.get("reason")), "Each dimension needs a concrete reason")
            score = number(row.get("score"), key)
            require(score <= weight, "Dimension score exceeds its maximum")
            evidence_records(row.get("evidence"), root)
            total += score
        p["total"] = total
        p["candidate_meets_target"] = (total >= state["policy"]["score_threshold"]
            and p["functional_status"] == "passed" and not p["critical_findings"] and p["confidence"] == "high")
        p["grants_acceptance"] = False
    elif kind == "closeout":
        require(p.get("item") in CLOSEOUT_ITEMS, "Unknown closeout item")
        require(p.get("status") in {"done", "not_applicable", "pending"} and text(p.get("reason")), "Closeout status and reason required")
        evidence_records(p.get("evidence"), root)
        if p["item"] == "git_delivery":
            require(all(text(p.get(k)) for k in ("branch", "head", "commit_status", "merge_status")), "Git delivery facts required")
        if p["item"] == "configuration":
            require(all(text(p.get(k)) for k in ("location", "default_value", "normal_entry")), "Configuration and normal entry facts required")
        if p["item"] == "normal_start" and p["status"] == "done":
            require(p.get("debug_override") is False, "Normal startup cannot rely on a debug override")
    elif kind in {"close", "resume"}:
        require(text(p.get("reason")), "Explicit user intent required")
        evidence_records(p.get("evidence"), root)
        if kind == "close":
            require(p.get("disposition") == "closed_with_gaps", "Full completion is computed by finalize")
            require(not state["pending_issue_ids"], "Reconcile pending attempts before closing")
    event = {"operation_id": operation_id, "request_sha256": request, "payload": p, "at": at,
             "context": context, "previous": value["events"][-1]["sha256"] if value["events"] else None}
    event["sha256"] = digest(event)
    value["events"].append(event)
    updated = derive(value, at)
    runtime.write_json(path, value)
    return {"idempotent": False, "event": event, "state": updated}


def apply(result, state, context, root):
    """Only restrict scheduling/claims; never promote a quality gate."""
    if not state or not state["configured"]:
        return result
    continuation = result.recovery.setdefault("continuation", {})
    reusable = set(continuation.get("reusable_scenario_ids", []))
    active_lanes = {ACTION_LANES.get(a["action"]) for a in continuation.get("pending_actions", [])
                    + continuation.get("blocked_actions", [])}
    reusable.update(lane for lane in ACTION_LANES.values() if lane not in active_lanes)
    for lane, gate in {"gate:build": "build_passed", "gate:static": "static_passed",
                       "gate:implementation": "wired", "gate:visual": "visual_parity_passed",
                       "gate:review": "functional_parity_passed", "gate:delivery": "four_documents_fresh"}.items():
        if result.gates.get(gate):
            reusable.add(lane)
    holds = {key: row["hold_reasons"] for key, row in state["issues"].items()
             if row["hold_reasons"] and (key not in reusable or "attempt_in_doubt" in row["hold_reasons"])}
    closeout_missing, closeout_unrecorded = [], []
    for key in CLOSEOUT_ITEMS:
        row = state["closeout"].get(key)
        try:
            require(row is not None and row["context"] == context, "Closeout missing or stale")
            evidence_records(row["evidence"], root)
            if row["status"] == "pending":
                closeout_missing.append(key)
        except (ValueError, OSError):
            closeout_missing.append(key)
            closeout_unrecorded.append(key)
    state["closeout_missing"] = closeout_missing
    state["closeout_unrecorded"] = closeout_unrecorded
    state["scores_are_advisory"] = True
    for row in state["scores"].values():
        row["fresh"] = row["context"] == context
        try:
            for dimension in row["dimensions"].values():
                evidence_records(dimension["evidence"], root)
        except (ValueError, OSError):
            row["fresh"] = False
    result.recovery["acceptance"] = state
    pending, blocked = [], list(continuation.get("blocked_actions", []))
    for action in continuation.get("pending_actions", []):
        action = copy.deepcopy(action)
        lane = ACTION_LANES.get(action["action"])
        if action.get("owner") == "agent" and (lane in holds or state["run_budget_exhausted"]):
            blocked.append({**action, "reasons": holds.get(lane, ["run_time_budget"])})
            continue
        ids = action.get("scenario_ids")
        if ids:
            held = [sid for sid in ids if sid in holds]
            if held:
                blocked.append({**action, "scenario_ids": held, "reasons": ["acceptance_issue_held"]})
            action["scenario_ids"] = [sid for sid in ids if sid not in holds]
            if not action["scenario_ids"]:
                continue
        pending.append(action)
    schedule = continuation.get("scenario_schedule", {})
    for key in ("ready_scenario_ids", "diagnosis_scenario_ids"):
        schedule[key] = [sid for sid in schedule.get(key, []) if sid not in holds and not state["run_budget_exhausted"]]
    schedule["parked_issues"] = [{"issue_id": sid, "reasons": reasons} for sid, reasons in holds.items()]
    unresolved = state["pending_issue_ids"]
    if unresolved:
        pending.insert(0, {"action": "reconcile_acceptance_attempt", "owner": "agent", "issue_ids": unresolved,
                           "retry_policy": "inspect_outcome_then_finish; never_replay_unknown_side_effects"})
    actionable_closeout = closeout_unrecorded if holds or state["run_budget_exhausted"] else closeout_missing
    if actionable_closeout and not unresolved:
        pending = [a for a in pending if a["action"] != "refresh_delivery_documents_and_finalize"]
        pending.append({"action": "complete_acceptance_closeout", "owner": "agent", "items": actionable_closeout})
    if holds and not unresolved:
        # Review/finalization cannot resolve held prerequisite scenarios by repeating.
        dependent = {"evaluate_current_gates", "complete_independent_review", "reconcile_functional_receipt",
                     "refresh_delivery_documents_and_finalize"}
        blocked.extend(a for a in pending if a["action"] in dependent)
        pending = [a for a in pending if a["action"] not in dependent]
    if holds or unresolved or closeout_missing or state["closed"]:
        result.gates.update(delivery_ready=False, no_open_blocker=False)
        if result.phase == "delivery_ready":
            result.phase = "functional_parity_passed"
            result.claim_level = "functional_parity_passed"
        result.blockers.append({"code": "acceptance_unfinished", "message": "Acceptance work or closeout remains; scores never waive quality gates"})
        result.disposition = "needs_rework"
    if state["closed"]:
        blocked.extend(pending)
        pending = []
        status, reason = "closed_with_gaps", state["closed"]["reason"]
    elif pending:
        status = "must_continue" if any(a["owner"] == "agent" for a in pending) else "needs_user"
        reason = None
    elif result.gates.get("delivery_ready"):
        status, reason = "done", "authoritative_delivery_gate_passed"
    elif holds or state["run_budget_exhausted"]:
        status, reason = "blocked_with_gaps", "Remaining issues require a new condition or budget decision"
    else:
        status, reason = continuation.get("status", "must_continue"), continuation.get("stop_reason")
    continuation.update(status=status, can_end_turn=status in {"done", "needs_user", "blocked_with_gaps", "closed_with_gaps"},
                        stop_reason=reason, pending_actions=pending, blocked_actions=blocked,
                        next_action=next((a for a in pending if a["owner"] == "agent"), pending[0] if pending else None))
    if status in {"blocked_with_gaps", "closed_with_gaps"}:
        result.disposition = status
    result.next_actions = [a["action"] for a in pending]
    return result
