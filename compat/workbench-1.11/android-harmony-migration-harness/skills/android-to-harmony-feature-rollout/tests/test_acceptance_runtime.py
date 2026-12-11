"""Offline budget, scheduling, self-review and replay regressions. No real devices."""
import copy
import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_migration_harness as fixtures
import test_recovery_continuation as recovery

H = fixtures.HARNESS
A = H.contract("acceptance")
R = H.contract("runtime")
D = H.contract("device")


class AcceptanceFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest = {"run_id": "offline-acceptance", "artifact_root": str(self.root),
                         "application": {"bundle_name": "com.test.app"}}
        self.parity = {"scenarios": [{"id": "A"}, {"id": "B"}], "ui_scope": {"states": [{"id": "default"}]}}
        self.context = "current-package"
        self.now, self.sequence = 1000, 0
        proof = self.root / "evidence.txt"
        proof.write_text("SYNTHETIC offline observation only")
        self.evidence = [{"path": str(proof), "sha256": R.file_hash(proof)}]
        self.record({"kind": "configure"}, "configure")

    def record(self, payload, operation=None):
        self.sequence += 1
        return A.record(R, self.root, self.manifest, self.parity, payload,
                        operation or str(self.sequence), self.context, now=self.now)

    def state(self):
        return A.derive(A.load_state(R, self.root, self.manifest), now=self.now)

    def start(self, issue="A", **extra):
        payload = {"kind": "start", "issue_id": issue, "failure_kind": "product_bug",
                   "hypothesis": "Overlay intercepts touch", "next_action": "Inspect hit testing",
                   "strategy": "strategy-" + str(self.sequence), "phase": "repair", "reserved_spend": 0, **extra}
        return self.record(payload)["event"]["operation_id"]

    def finish(self, attempt, issue="A", progress=True, **extra):
        self.now += 10
        return self.record({"kind": "finish", "issue_id": issue, "attempt_id": attempt,
                            "outcome": "improved" if progress else "unchanged", "progress": progress,
                            "finding": "Verified observation", "spent": 0, "evidence": self.evidence, **extra})

    def result(self, actions=None, ready=None):
        return SimpleNamespace(recovery={"continuation": {"status": "must_continue", "can_end_turn": False,
            "pending_actions": actions or [{"action": "execute_required_scenarios", "owner": "agent", "scenario_ids": ["A", "B"]}],
            "blocked_actions": [], "reusable_scenario_ids": [],
            "scenario_schedule": {"ready_scenario_ids": ready or ["A", "B"], "diagnosis_scenario_ids": []}}},
            gates={"delivery_ready": False}, phase="build_passed", claim_level="build_passed", blockers=[], next_actions=[])

    def closeout(self):
        for item in A.CLOSEOUT_ITEMS:
            self.record({"kind": "closeout", "item": item, "status": "done", "reason": "Observed offline fixture",
                         "evidence": self.evidence, "branch": "fixture", "head": "1" * 40,
                         "commit_status": "uncommitted", "merge_status": "not_merged", "location": "Config.ets",
                         "default_value": "true", "normal_entry": "home", "debug_override": False})


class AcceptanceTests(AcceptanceFixture):
    def test_five_attempts_hold_only_a_and_survive_reloading(self):
        for _ in range(5):
            self.finish(self.start())
        state = self.state()
        self.assertEqual(5, len(state["issues"]["A"]["attempts"]))
        self.assertIn("attempt_budget", state["issues"]["A"]["hold_reasons"])
        result = A.apply(self.result(), state, self.context, self.root)
        c = result.recovery["continuation"]
        self.assertEqual(["B"], c["next_action"]["scenario_ids"])
        self.assertFalse(c["can_end_turn"])
        with self.assertRaisesRegex(ValueError, "budget"):
            self.start()
        self.finish(self.start("B"), "B")
        with self.assertRaisesRegex(ValueError, "existing scenario"):
            self.start("renamed-A")

    def test_idempotent_start_does_not_increment_or_allow_payload_change(self):
        event = self.start()
        original = next(e["payload"] for e in A.load_state(R, self.root, self.manifest)["events"] if e["operation_id"] == event)
        self.assertTrue(self.record(original, event)["idempotent"])
        self.assertEqual(1, len(self.state()["issues"]["A"]["attempts"]))
        with self.assertRaisesRegex(ValueError, "different payload"):
            self.record({**original, "strategy": "changed"}, event)
        with self.assertRaisesRegex(ValueError, "previous attempt"):
            self.start("B")
        self.assertIn("attempt_in_doubt", self.state()["issues"]["A"]["hold_reasons"])

    def test_two_no_progress_attempts_park_and_same_strategy_is_rejected(self):
        self.finish(self.start(strategy="first"), progress=False)
        with self.assertRaisesRegex(ValueError, "Change diagnosis"):
            self.start(strategy="first")
        self.finish(self.start(strategy="second"), progress=False)
        self.assertIn("no_progress_budget", self.state()["issues"]["A"]["hold_reasons"])
        self.record({"kind": "reopen", "issue_id": "A", "reason": "New captured logs",
                     "condition": "Missing callback now observed", "evidence": self.evidence})
        self.assertEqual(2, len(self.state()["issues"]["A"]["attempts"]))

    def test_corruption_and_wrong_run_fail_closed(self):
        path = R.sidecar(self.root, A.FILENAME)
        raw = R.load(path)
        raw["events"][0]["payload"]["policy"]["max_attempts"] = 500
        R.write_json(path, raw)
        with self.assertRaisesRegex(ValueError, "corrupt"):
            self.state()
        raw["run_id"] = "other"
        R.write_json(path, raw)
        with self.assertRaisesRegex(ValueError, "another run"):
            self.state()

    def test_policy_is_not_resettable_and_nonfinite_numbers_rejected(self):
        with self.assertRaisesRegex(ValueError, "already configured"):
            self.record({"kind": "configure", "policy": {"max_attempts": 5}})
        for bad in (-1, float("inf"), True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.start(reserved_spend=bad)

    def test_paid_budget_requires_explicit_total_and_reserves_unknown_outcome(self):
        with self.assertRaisesRegex(ValueError, "spend budget"):
            self.start(reserved_spend=1)
        other = self.root / "paid"
        other.mkdir()
        with self.assertRaisesRegex(ValueError, "authorization"):
            A.record(R, other, self.manifest, self.parity, {"kind": "configure", "policy": {"max_spend": 500}}, "config", self.context, now=self.now)
        A.record(R, other, self.manifest, self.parity, {"kind": "configure", "policy": {"max_spend": 500},
                 "spend_authorization": "SYNTHETIC cumulative cap", "authorization_evidence": self.evidence}, "config", self.context, now=self.now)
        self.root = other
        self.finish(self.start(reserved_spend=400), spent=440)
        with self.assertRaisesRegex(ValueError, "spend budget"):
            self.start(reserved_spend=100)
        self.finish(self.start(reserved_spend=60), spent=60)
        self.finish(self.start(), progress=False)
        self.assertEqual(500, self.state()["spent_or_reserved"])

    def test_time_budget_survives_context_change(self):
        attempt = self.start()
        self.now += 1801
        state = self.state()
        self.assertIn("issue_time_budget", state["issues"]["A"]["hold_reasons"])
        self.finish(attempt)
        self.context = "new-package"
        with self.assertRaisesRegex(ValueError, "budget"):
            self.start()

    def test_external_block_keeps_independent_work_and_reopen_needs_evidence(self):
        self.record({"kind": "block", "issue_id": "A", "reason": "No active match", "condition": "Match starts",
                     "evidence": self.evidence})
        result = A.apply(self.result(), self.state(), self.context, self.root)
        self.assertEqual(["B"], result.recovery["continuation"]["next_action"]["scenario_ids"])
        with self.assertRaises(ValueError):
            self.record({"kind": "reopen", "issue_id": "A", "reason": "Ready", "condition": "Match starts"})

    def test_all_held_can_end_only_with_gaps_and_closeout_completed(self):
        self.closeout()
        for issue in ("A", "B"):
            self.record({"kind": "block", "issue_id": issue, "reason": "Fixture unavailable",
                         "condition": "Fixture available", "evidence": self.evidence})
        result = A.apply(self.result(), self.state(), self.context, self.root)
        c = result.recovery["continuation"]
        self.assertEqual("blocked_with_gaps", c["status"])
        self.assertTrue(c["can_end_turn"])
        self.assertFalse(result.gates["delivery_ready"])

    def test_closeout_missing_or_source_changed_prevents_done(self):
        result = self.result()
        result.gates["delivery_ready"] = True
        result.phase = "delivery_ready"
        result.recovery["continuation"]["pending_actions"] = []
        changed = A.apply(copy.deepcopy(result), self.state(), self.context, self.root)
        self.assertEqual("complete_acceptance_closeout", changed.recovery["continuation"]["next_action"]["action"])
        self.closeout()
        self.assertTrue(A.apply(copy.deepcopy(result), self.state(), self.context, self.root).gates["delivery_ready"])
        self.assertFalse(A.apply(copy.deepcopy(result), self.state(), "new", self.root).gates["delivery_ready"])
        Path(self.evidence[0]["path"]).write_text("changed")
        self.assertFalse(A.apply(copy.deepcopy(result), self.state(), self.context, self.root).gates["delivery_ready"])

    def test_documented_pending_closeout_does_not_loop_when_all_work_is_held(self):
        self.closeout()
        self.record({"kind": "closeout", "item": "normal_start", "status": "pending", "reason": "Blocked by product defect",
                     "evidence": self.evidence})
        for issue in ("A", "B"):
            self.record({"kind": "block", "issue_id": issue, "reason": "Fixture unavailable",
                         "condition": "Fixture available", "evidence": self.evidence})
        result = A.apply(self.result(), self.state(), self.context, self.root)
        self.assertEqual("blocked_with_gaps", result.recovery["continuation"]["status"])
        self.assertEqual(["normal_start"], result.recovery["acceptance"]["closeout_missing"])
        self.assertEqual([], result.recovery["acceptance"]["closeout_unrecorded"])
        self.assertFalse(result.gates["delivery_ready"])

    def test_perfect_self_score_does_not_grant_acceptance_or_mask_critical_bug(self):
        payload = {"kind": "score", "state_id": "default", "rubric_version": 1, "reviewer": "self-review",
                   "region": "skill toolbar", "confidence": "high", "functional_status": "failed",
                   "critical_findings": ["tap blocked"], "dimensions": {key: {"score": maximum,
                   "reason": "Verified fixture appearance", "evidence": self.evidence} for key, maximum in A.DIMENSIONS.items()}}
        recorded = self.record(payload)
        score = recorded["state"]["scores"]["default"]
        self.assertEqual(100, score["total"])
        self.assertFalse(score["candidate_meets_target"])
        self.assertFalse(score["grants_acceptance"])
        self.assertFalse(A.apply(self.result(), self.state(), self.context, self.root).gates["delivery_ready"])
        with self.assertRaisesRegex(ValueError, "canonical"):
            self.record({**payload, "state_id": "invented"})

    def test_explicit_close_and_resume_preserve_attempts(self):
        self.finish(self.start())
        self.record({"kind": "close", "disposition": "closed_with_gaps", "reason": "User requested closeout",
                     "evidence": self.evidence})
        result = A.apply(self.result(), self.state(), self.context, self.root)
        self.assertEqual("closed_with_gaps", result.recovery["continuation"]["status"])
        with self.assertRaisesRegex(ValueError, "closed"):
            self.start()
        self.record({"kind": "resume", "reason": "User resumed", "evidence": self.evidence})
        self.assertEqual(1, len(self.state()["issues"]["A"]["attempts"]))


class DeviceTests(AcceptanceFixture):
    def test_prepares_two_hour_timeout_before_first_action_and_reuses_receipt(self):
        request = self.request()
        calls, power = [], {"override": 10000}
        def invoke(argv, **kwargs):
            calls.append(argv)
            if "hidumper" in argv:
                return SimpleNamespace(returncode=0, stdout="ScreenOffTime: Timeout=600000ms OverrideTimeout=" + str(power["override"]) + "ms", stderr="")
            if "power-shell" in argv:
                power["override"] = 7200000
            return self.invoke(argv, **kwargs)
        result = self.execute(request, invoke=invoke)
        self.assertEqual("verified", result["receipt"]["device_preparation"]["receipt"]["status"])
        self.assertLess(next(i for i, c in enumerate(calls) if "power-shell" in c),
                        next(i for i, c in enumerate(calls) if "click" in c))
        self.execute(request, operation="second-step", invoke=invoke)
        self.assertEqual(1, sum("power-shell" in c for c in calls))

    def test_lifecycle_preserve_skips_timeout_changes(self):
        request = {**self.request(), "screen_timeout_policy": "preserve"}
        invoke = mock.Mock(side_effect=self.invoke)
        result = self.execute(request, invoke=invoke)
        self.assertEqual("completed", result["receipt"]["status"])
        self.assertNotIn("device_preparation", result["receipt"])
        self.assertFalse(any("power-shell" in c.args[0] or "hidumper" in c.args[0] for c in invoke.call_args_list))

    def test_unavailable_timeout_setting_does_not_block_observation(self):
        result = self.execute(self.request())
        self.assertEqual("warning", result["receipt"]["device_preparation"]["receipt"]["status"])
        self.assertEqual("completed", result["receipt"]["status"])

    def request(self):
        attempt = self.start()
        hdc = self.root / "synthetic-hdc"
        hdc.write_text("Offline stand-in, never executed")
        return {"issue_id": "A", "attempt_id": attempt, "device": {"hdc": str(hdc), "target": "offline",
                "bundle": "com.test.app", "ability": "EntryAbility"}, "action": {"kind": "text_tap", "text": "Skill"},
                "effect": "interaction"}

    def invoke(self, argv, **kwargs):
        if argv[3:5] == ["file", "recv"]:
            path = Path(argv[-1])
            if path.suffix == ".json":
                path.write_text(json.dumps({"attributes": {"bundleName": "com.test.app", "visible": "true",
                    "text": "Skill", "bounds": "[0,0][40,40]"}, "children": []}))
            else:
                path.write_bytes(b"SYNTHETIC screenshot stand-in")
        return SimpleNamespace(returncode=0, stdout="123\n" if "pidof" in argv else "", stderr="")

    def execute(self, request, operation="device-1", invoke=None):
        current = self.result()
        current.gates.update({k: True for k in ("scope_approved", "ui_prototype_approved", "implemented", "wired", "build_passed")})
        return D.execute(R, A, self.root, self.manifest, {}, current, self.state(), request, operation,
                         self.context, invoke=invoke or self.invoke)

    def test_click_capture_reused_without_replaying(self):
        request = self.request()
        invoke = mock.Mock(side_effect=self.invoke)
        result = self.execute(request, invoke=invoke)
        self.assertEqual("completed", result["receipt"]["status"])
        self.assertEqual(2, len(result["receipt"]["observations"]))
        count = invoke.call_count
        self.assertTrue(self.execute(request, invoke=invoke)["idempotent"])
        self.assertEqual(count, invoke.call_count)
        self.assertEqual(1, sum("click" in call.args[0] for call in invoke.call_args_list))

    def test_transient_frames_precede_slow_post_action_hierarchy_dump(self):
        request = self.request()
        request["capture_count"] = 3
        invoke = mock.Mock(side_effect=self.invoke)
        result = self.execute(request, invoke=invoke)
        self.assertEqual("completed", result["receipt"]["status"])
        self.assertEqual(3, len(result["receipt"]["transient_captures"]))
        calls = [call.args[0] for call in invoke.call_args_list]
        clicked = next(i for i, argv in enumerate(calls) if "click" in argv)
        self.assertIn("snapshot_display", calls[clicked + 1])
        self.assertFalse(any("dumpLayout" in argv for argv in calls[clicked + 1:clicked + 7]))

    def test_in_doubt_device_step_requires_reconciliation_and_never_replays(self):
        request = self.request()
        path = R.sidecar(self.root, "device-step-" + R.digest("device-1") + ".json")
        R.write_json(path, {"status": "started", "operation_id": "device-1", "request_sha256": R.digest(request),
                           "context": self.context, "attempt_id": request["attempt_id"]})
        invoke = mock.Mock()
        with self.assertRaisesRegex(ValueError, "in doubt"):
            self.execute(request, invoke=invoke)
        invoke.assert_not_called()
        with self.assertRaisesRegex(ValueError, "reconcile"):
            self.finish(request["attempt_id"])
        self.finish(request["attempt_id"], outcome="interrupted", progress=False, reconciled_step_ids=["device-1"])

    def test_paid_click_and_historical_package_replay_rejected_before_process(self):
        request = self.request()
        invoke = mock.Mock()
        with self.assertRaisesRegex(ValueError, "reservation"):
            self.execute({**request, "effect": "paid", "reserved_spend": 10}, invoke=invoke)
        self.execute(request)
        self.context = "new-package"
        with self.assertRaisesRegex(ValueError, "another source/package"):
            self.execute(request, invoke=invoke)
        invoke.assert_not_called()

    def test_retest_new_current_package_stays_in_same_repair_attempt(self):
        request = self.request()
        self.execute(request)
        self.context = "new-current-package"
        retest = self.execute(request, "retest")
        self.assertEqual("completed", retest["receipt"]["status"])
        self.assertEqual("current-package", retest["receipt"]["attempt_start_context"])
        self.assertEqual("new-current-package", retest["receipt"]["context"])
        self.finish(request["attempt_id"])
        self.assertEqual(1, len(self.state()["issues"]["A"]["attempts"]))

    def test_timeout_after_dispatch_stops_new_step_until_reconciled(self):
        request = self.request()

        def timed_out(argv, **kwargs):
            if "click" in argv:
                raise subprocess.TimeoutExpired(argv, 1)
            return self.invoke(argv, **kwargs)

        result = self.execute(request, invoke=timed_out)
        self.assertEqual("in_doubt", result["receipt"]["status"])
        invoke = mock.Mock()
        with self.assertRaisesRegex(ValueError, "previous device action"):
            self.execute(request, "different-id", invoke=invoke)
        invoke.assert_not_called()
        self.finish(request["attempt_id"], progress=False, outcome="interrupted", reconciled_step_ids=["device-1"])


class RecoveryIntegrationTests(unittest.TestCase):
    def test_castle_historical_inventory_keeps_failures_and_twenty_existing_results(self):
        path = Path(__file__).parent / "fixtures/castle-pk/acceptance-replay.json"
        inventory = json.loads(path.read_text())
        before = copy.deepcopy(inventory)
        ids = inventory["passed"] + inventory["failed"] + inventory["not_run"]
        parity = {"scenarios": [{"id": sid} for sid in ids]}
        executions = [{"scenario_id": sid, "status": "reusable" if sid in inventory["passed"] else "needs_execution",
                       "needs_diagnosis": sid in inventory["failed"], "execution_blockers": []} for sid in ids]
        schedule = recovery.REVIEW._scenario_schedule(parity, executions,
                    inventory["failed"] + inventory["not_run"], [], [])
        self.assertEqual(inventory["not_run"], schedule["ready_scenario_ids"])
        self.assertEqual(inventory["failed"], schedule["diagnosis_scenario_ids"])
        result = SimpleNamespace(recovery={"continuation": {"status": "must_continue",
            "reusable_scenario_ids": inventory["passed"], "scenario_schedule": schedule,
            "blocked_actions": [], "pending_actions": [
                {"action": "execute_required_scenarios", "owner": "agent", "scenario_ids": inventory["not_run"]},
                {"action": "diagnose_failed_scenarios", "owner": "agent", "scenario_ids": inventory["failed"]}]}},
            gates={"delivery_ready": False}, phase="build_passed", blockers=[], next_actions=[])
        state = {"configured": True, "policy": A.DEFAULT_POLICY,
                 "issues": {sid: {"hold_reasons": ["attempt_budget"]} for sid in inventory["failed"]},
                 "run_budget_exhausted": False, "pending_issue_ids": [], "scores": {}, "closeout": {}, "closed": None}
        A.apply(result, state, "offline", path.parent)
        c = result.recovery["continuation"]
        self.assertEqual(inventory["not_run"], c["next_action"]["scenario_ids"])
        self.assertEqual(20, len(c["reusable_scenario_ids"]))
        self.assertEqual(3, len(c["scenario_schedule"]["parked_issues"]))
        self.assertEqual(before, inventory)
        self.assertFalse(result.gates["delivery_ready"])

    def test_dependency_stays_blocked_when_a_exhausted_and_b_executes(self):
        fx = recovery.RecoveryContinuationTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        fx.fail_observation()
        fx.remove_observations("S-01", "S-02")
        fx.parity["scenarios"][2]["depends_on_scenario_ids"] = ["S-00"]
        base = SimpleNamespace(recovery=fx.plan(), gates=fx.gates, phase="build_passed", claim_level="", blockers=[], next_actions=[])
        state = {"configured": True, "policy": A.DEFAULT_POLICY, "issues": {"S-00": {"hold_reasons": ["attempt_budget"]}},
                 "run_budget_exhausted": False, "pending_issue_ids": [], "scores": {}, "closeout": {}, "closed": None}
        result = A.apply(base, state, "fixture", fx.fx.artifacts)
        c = result.recovery["continuation"]
        self.assertEqual(["S-01"], c["next_action"]["scenario_ids"])
        self.assertEqual(["S-02"], [s["scenario_id"] for s in c["scenario_schedule"]["blocked_scenarios"]])
        self.assertFalse(c["can_end_turn"])


class PublicAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.MigrationHarnessTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.addCleanup(self.fx.tearDown)
        self.fx.reach_scope()
        self.run = self.fx.run_dir
        self.sequence = 0

    def cli(self, *args):
        parsed = H.build_parser().parse_args([*args, "--run-dir", str(self.run)])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = parsed.handler(parsed)
        return code, json.loads(output.getvalue())

    def event(self, payload, operation=None):
        self.sequence += 1
        path = self.run / "acceptance-input.json"
        path.write_text(json.dumps(payload))
        return self.cli("runtime", "--action", "acceptance", "--input", str(path),
                        "--operation-id", operation or str(self.sequence))

    def test_public_event_idempotency_and_resume_is_read_only(self):
        before = R.ledger_hashes(self.run, H.ARTIFACTS)
        self.event({"kind": "configure"}, "config")
        self.assertTrue(self.event({"kind": "configure"}, "config")[1]["idempotent"])
        path = R.sidecar(self.run, A.FILENAME)
        frozen = path.read_bytes()
        for command in ("status", "resume", "verify"):
            _, result = self.cli(command, "--json")
            self.assertIn("acceptance", result["recovery"])
            self.assertFalse(result["gates"]["delivery_ready"])
        self.assertEqual(frozen, path.read_bytes())
        self.assertEqual(before, R.ledger_hashes(self.run, H.ARTIFACTS))

    def test_explicit_pause_still_wins_and_disallows_attempt_start(self):
        self.event({"kind": "configure"})
        self.cli("runtime", "--action", "pause", "--reason", "User paused")
        with self.assertRaisesRegex(H.HarnessError, "paused"):
            self.event({"kind": "start", "issue_id": "gate:build", "failure_kind": "tool_error",
                        "hypothesis": "Missing SDK", "strategy": "Inspect environment", "next_action": "Read log", "phase": "diagnose"})
        _, result = self.cli("resume", "--json")
        self.assertEqual("paused", result["recovery"]["continuation"]["status"])

    def test_closeout_blocks_otherwise_complete_delivery_until_records_are_bound(self):
        self.fx.mark_implemented()
        self.fx.mark_wired()
        self.fx.mark_build()
        self.fx.mark_device()
        self.fx.mark_functional()
        self.assertEqual(0, self.fx.finalize())
        self.event({"kind": "configure"})
        self.assertEqual(2, self.fx.finalize())
        proof = self.run / "closeout-proof.txt"
        proof.write_text("SYNTHETIC offline closeout, no real application or knowledge publication")
        actual = H.evaluate(str(self.run)).snapshots["harmony"]
        for item in A.CLOSEOUT_ITEMS:
            self.event({"kind": "closeout", "item": item, "status": "done", "reason": "Synthetic observation",
                        "evidence": [{"path": str(proof), "sha256": R.file_hash(proof)}], "branch": actual["branch"],
                        "head": actual["head"], "commit_status": "uncommitted", "merge_status": "not_merged",
                        "location": "Config.ets", "default_value": "true", "normal_entry": "home", "debug_override": False})
        self.assertEqual(0, self.fx.finalize())
        proof.write_text("changed")
        self.assertEqual(2, self.cli("verify", "--json")[0])

    def test_device_step_requires_current_controlled_installation_before_delegation(self):
        path = self.run / "step.json"
        path.write_text(json.dumps({"device": {"target": "offline"}}))
        with mock.patch.object(D, "execute") as execute:
            with self.assertRaisesRegex(H.HarnessError, "controlled installation"):
                self.cli("runtime", "--action", "device-step", "--input", str(path), "--operation-id", "step")
            execute.assert_not_called()

    def test_device_step_reads_settled_historical_result_before_install_validation(self):
        request = {"device": {"target": "offline"}, "action": {"kind": "swipe", "points": [10, 20, 10, 5]}}
        operation = "old-swipe"
        input_path = self.run / "step.json"
        input_path.write_text(json.dumps(request))
        receipt_path = R.sidecar(self.run, "device-step-" + R.digest(operation) + ".json")
        original = {"status": "in_doubt", "record_type": "device_observation", "operation_id": operation,
                    "request_sha256": R.digest(request), "context": "old-package", "action": request["action"],
                    "effect": "navigation"}
        R.write_json(receipt_path, original)
        settled = {**original, "status": "failed", "action_outcome": "command_confirmed_post_observation_missing"}
        R.write_json(receipt_path.with_name(receipt_path.stem + "-resolution.json"),
                     {"original_sha256": R.file_hash(receipt_path), "receipt": settled})
        with mock.patch.object(D, "execute") as execute:
            code, result = self.cli("runtime", "--action", "device-step", "--input", str(input_path),
                                    "--operation-id", operation)
            execute.assert_not_called()
        self.assertEqual(2, code)
        self.assertTrue(result["idempotent"])
        self.assertTrue(result["reconciled"])
        self.assertFalse(result["changes_quality_gates"])
        self.assertEqual("failed", result["receipt"]["status"])


if __name__ == "__main__":
    unittest.main()
