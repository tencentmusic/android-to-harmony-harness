"""Offline continuation, synthetic-data boundaries and Android device contracts."""
import copy
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image
import test_acceptance_runtime as acceptance_tests
import test_migration_harness as fixtures
import test_core_runtime as core_tests

H = fixtures.HARNESS
P, R, A, D = (H.contract(name) for name in ("preflight", "runtime", "acceptance", "device"))


class PreflightTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = self.root / "harness"
        self.run.mkdir()
        self.manifest = {"run_id": "offline", "artifact_root": str(self.root), "android": {"head": "fixture"}}
        self.parity = {"scenarios": [
            {"id": "DATA", "required_execution_kind": "contract_executed", "fixture": {"id": "data", "status": "missing"}},
            {"id": "UI", "required_execution_kind": "device_observed", "fixture": {"id": "ui", "status": "ready"}}]}
        self.mock = self.save("fixture.json", {"schema_version": 1, "record_type": "harness_fixture", "fixture_id": "data",
            "status": "ready", "synthetic": True, "data": {"items": [{"id": "fixture-1"}], "next_page": 2}})
        self.proof = self.save("authorization.json", {"user_text": "SYNTHETIC TEST ONLY: permit capped account actions"})
        self.plan = {"version": 1, "run_id": "offline", "scenarios": [
            {"scenario_id": "DATA", "coverage": ["protocol", "data_state"], "effects": ["read_only"],
             "mock_fixture": self.mock, "mock_boundary": "No real service or native rendering proof"},
            {"scenario_id": "UI", "coverage": ["controls", "lifecycle"], "effects": ["navigation"]}],
            "dependencies": [{"id": "account-data", "kind": "data", "status": "unavailable", "scenario_ids": ["DATA"],
                              "reason": "No populated account", "condition": "Use an isolated synthetic fixture"}],
            "authorizations": []}
        R.write_json(self.run / "parity-matrix.json", self.parity)

    def save(self, name, data):
        path = self.root / name
        R.write_json(path, data)
        return {"path": str(path), "sha256": R.file_hash(path)}

    def record(self, operation="plan"):
        return P.record(R, self.run, self.manifest, self.parity, self.plan, operation)

    def grant(self):
        self.plan["authorizations"] = [{"id": "spend", "scenario_ids": ["UI"], "effects": ["paid", "account_write"],
            "account_ref": "test-account", "target_ref": "test-recipient", "max_spend": 100, "currency": "CNY",
            "evidence": self.proof}]
        self.record()
        return {"issue_id": "UI", "effect": "paid", "authorization_id": "spend", "account_ref": "test-account",
                "target_ref": "test-recipient", "reserved_spend": 60, "currency": "CNY"}

    def result(self):
        return SimpleNamespace(recovery={"continuation": {"reusable_scenario_ids": [], "pending_actions": [],
            "scenario_schedule": {"ready_scenario_ids": ["UI"]}, "can_end_turn": True}},
            gates={"delivery_ready": False}, next_actions=[])

    def test_missing_account_data_prepares_mock_without_granting_pass(self):
        self.record()
        signature = P.scenario_digest(self.parity)
        self.assertEqual("prepare_mock_fixture", P.decisions(self.plan, self.parity)[0]["action"])
        receipt = P.prepare(R, self.run, self.manifest, self.parity, {"scenario_ids": ["DATA"]}, "prepare")
        updated = R.load(self.run / "parity-matrix.json")
        self.assertEqual(signature, P.scenario_digest(updated))
        self.assertEqual([], H.contract("execution").fixture_readiness(updated["scenarios"][0], self.manifest))
        self.assertFalse(receipt["preparation"]["changes_quality_gates"])
        self.assertEqual([], P.decisions(self.plan, updated))
        self.assertTrue(P.prepare(R, self.run, self.manifest, updated, {"scenario_ids": ["DATA"]}, "prepare")["idempotent"])

    def test_native_ui_cannot_be_relabelled_contract_mock(self):
        self.plan["scenarios"][1]["mock_fixture"] = self.mock
        with self.assertRaisesRegex(ValueError, "downgrade"):
            self.record()
        self.plan["scenarios"][1].pop("mock_fixture")
        self.parity["scenarios"][1]["required_execution_kind"] = "contract_executed"
        with self.assertRaisesRegex(ValueError, "Native"):
            self.record()

    def test_synthetic_label_and_current_fixture_hash_required(self):
        raw = R.load(Path(self.mock["path"]))
        raw["synthetic"] = False
        self.plan["scenarios"][0]["mock_fixture"] = self.save("fixture.json", raw)
        with self.assertRaisesRegex(ValueError, "synthetic"):
            self.record()

    def test_native_test_data_requires_cleanup_and_uninjected_normal_start(self):
        self.parity["scenarios"].append({"id": "NORMAL", "required_execution_kind": "device_observed",
                                       "mandatory_regression": True, "fixture": {"id": "normal", "status": "ready"}})
        self.plan["scenarios"].append({"scenario_id": "NORMAL", "coverage": ["native_sdk"], "effects": ["navigation"]})
        row = self.plan["scenarios"][1]
        row.update(mock_fixture=self.save("ui-data.json", {"schema_version": 1, "record_type": "harness_fixture",
            "fixture_id": "ui", "status": "ready", "synthetic": True, "data": {"items": [1, 2]}}),
            injection_recipe=self.save("recipe.json", {"test_only": True, "release_injection": False,
                "steps": ["Use fixture repository in isolated test build"], "cleanup": ["Restore normal configuration"]}),
            production_smoke_scenario_id="NORMAL", mock_boundary="UI only; no server compatibility claim")
        self.record()
        P.prepare(R, self.run, self.manifest, self.parity, {"scenario_ids": ["UI"]}, "ui-fixture")
        updated = R.load(self.run / "parity-matrix.json")
        self.assertEqual("device_observed", updated["scenarios"][1]["required_execution_kind"])
        self.parity["scenarios"][-1]["mandatory_regression"] = False
        with self.assertRaisesRegex(ValueError, "normal-start"):
            self.record("invalid")

    def test_visual_summary_distinguishes_automatic_failure_and_human_acceptance(self):
        result = P.apply(self.result(), R, self.run, self.manifest, self.parity, {"visual": {"status": "passed", "states": [
            {"id": "gift", "automatic": {"status": "failed"}, "human_review": {"decision": "accepted_with_differences"}},
            {"id": "loading", "automatic": None, "human_review": None}]}})
        summary = result.recovery["verification_boundary"]
        self.assertEqual("failed", summary["visual_decisions"][0]["automatic_status"])
        self.assertEqual("accepted_with_differences", summary["visual_decisions"][0]["human_decision"])
        self.assertIsNone(summary["visual_decisions"][1]["automatic_status"])
        self.assertEqual([], summary["verified_device_scenarios"])

    def test_waiting_device_keeps_independent_mock_work_running(self):
        self.plan["dependencies"].append({"id": "unlock", "kind": "unlock", "status": "human", "scenario_ids": ["UI"],
            "reason": "Password screen", "condition": "Owner unlocks device"})
        self.record()
        result = P.apply(self.result(), R, self.run, self.manifest, self.parity, {})
        continuation = result.recovery["continuation"]
        self.assertFalse(continuation["can_end_turn"])
        self.assertEqual("prepare_mock_fixture", continuation["next_action"]["action"])
        self.assertEqual([], continuation["scenario_schedule"]["ready_scenario_ids"])
        self.assertFalse(result.gates["delivery_ready"])

    def test_tool_error_requires_repair_not_mock_bypass(self):
        self.plan["dependencies"][0].update(kind="tool_error", status="repairable", recovery_action="Fix parser and reuse capture")
        self.record()
        self.assertEqual("repair_dependency", P.decisions(self.plan, self.parity)[0]["action"])
        self.plan["dependencies"][0]["attempts"] = 2
        self.record("changed")
        choice = P.decisions(self.plan, self.parity)[0]
        self.assertEqual("agent", choice["owner"])
        self.assertEqual("revise_dependency_strategy", choice["action"])
        self.plan["dependencies"][0]["attempts"] = 0
        with self.assertRaisesRegex(ValueError, "reset"):
            self.record("reset")

    def test_external_dependency_parks_finalization_but_keeps_independent_work(self):
        self.plan["dependencies"] = [{"id": "locked", "kind": "unlock", "status": "human", "scenario_ids": ["UI"],
            "reason": "System password", "condition": "Owner unlocks device"}]
        self.parity["scenarios"][0]["fixture"]["status"] = "ready"
        self.record()
        value = self.result()
        value.recovery["continuation"]["pending_actions"] = [
            {"action": "execute_required_scenarios", "owner": "agent", "scenario_ids": ["UI"]},
            {"action": "complete_independent_review", "owner": "agent"},
            {"action": "refresh_delivery_documents_and_finalize", "owner": "agent"}]
        independent = copy.deepcopy(value)
        independent.recovery["continuation"]["pending_actions"][0]["scenario_ids"].append("DATA")
        result = P.apply(independent, R, self.run, self.manifest, self.parity, {})
        self.assertEqual(["DATA"], result.recovery["continuation"]["next_action"]["scenario_ids"])
        self.assertFalse(result.recovery["continuation"]["can_end_turn"])
        self.assertEqual(["execute_required_scenarios"], result.next_actions)
        result = P.apply(value, R, self.run, self.manifest, self.parity, {})
        self.assertEqual("external_block", result.recovery["continuation"]["status"])
        self.assertTrue(result.recovery["continuation"]["can_end_turn"])
        self.assertEqual([], result.recovery["continuation"]["pending_actions"])
        self.assertEqual(["wait_for_dependency"], result.next_actions)
        self.assertFalse(result.gates["delivery_ready"])

    def test_approved_effect_account_target_and_budget_reused(self):
        request = self.grant()
        self.assertEqual("spend", P.authorize_step(R, self.run, self.manifest, self.parity, request))
        R.write_json(R.sidecar(self.run, "device-step-paid.json"), {**request, "operation_id": "payment", "status": "in_doubt"})
        with self.assertRaisesRegex(ValueError, "cap"):
            P.authorize_step(R, self.run, self.manifest, self.parity, request)
        self.assertEqual("spend", P.authorize_step(R, self.run, self.manifest, self.parity, request, "payment"))
        for key, value in (("account_ref", "other"), ("target_ref", "other"), ("effect", "delete"), ("currency", "USD")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                P.authorize_step(R, self.run, self.manifest, self.parity, {**request, key: value})
        P.authorize_step(R, self.run, self.manifest, self.parity, {"effect": "navigation"})

    def test_plan_revision_cannot_reset_spending_or_erase_history(self):
        request = self.grant()
        R.write_json(R.sidecar(self.run, "android-reference-paid.json"), {**request, "operation_id": "payment", "status": "in_doubt"})
        before = copy.deepcopy(P.load(R, self.run, self.manifest)["events"])
        self.plan["authorizations"][0]["id"] = "new-name"
        self.record("revision")
        self.assertEqual(before, P.load(R, self.run, self.manifest)["events"][:1])
        with self.assertRaisesRegex(ValueError, "cap"):
            P.authorize_step(R, self.run, self.manifest, self.parity, {**request, "authorization_id": "new-name"})

    def test_plan_tampering_and_changed_scenario_contract_rejected(self):
        self.record()
        self.parity["scenarios"][0]["actions"] = [{"id": "new-action"}]
        with self.assertRaisesRegex(ValueError, "contracts changed"):
            P.load(R, self.run, self.manifest, self.parity)
        value = P.load(R, self.run, self.manifest)
        value["events"][0]["plan"]["authorizations"] = [{"id": "forged"}]
        R.write_json(R.sidecar(self.run, P.FILENAME), value)
        with self.assertRaisesRegex(ValueError, "chain"):
            P.load(R, self.run, self.manifest)

    def test_android_probe_is_scheduled_and_read_only_status_does_not_execute_it(self):
        self.plan["android_probes"] = [{"id": "reference", "scenario_ids": ["UI"], "trigger": "unclear_interaction",
            "request": {"question": "Gift quantity", "expected": "100", "state_id": "gift", "account_state": "guest"}}]
        self.record()
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("Read-only planning")):
            result = P.apply(self.result(), R, self.run, self.manifest, self.parity, {})
        self.assertIn("collect_android_reference", [a["action"] for a in result.recovery["continuation"]["pending_actions"]])

    def probe(self, **extra):
        self.parity["scenarios"][0]["fixture"]["status"] = "ready"
        self.plan["dependencies"] = []
        probe = {"id": "reference", "scenario_ids": ["UI"], "trigger": "unclear_interaction",
                 "request": {"question": "Gift quantity", "expected": "100", "state_id": "gift", "account_state": "guest"}, **extra}
        self.plan["android_probes"] = [probe]
        return probe

    def test_blocked_probe_holds_only_related_scenarios_and_transitive_successors(self):
        self.probe(status="blocked", reason="Owner unlocks Android", resolution_evidence=self.proof)
        self.parity["scenarios"].append({"id": "NEXT", "required_execution_kind": "contract_executed",
            "fixture": {"status": "ready"}, "depends_on_scenario_ids": ["UI"]})
        self.plan["scenarios"].append({"scenario_id": "NEXT", "effects": ["read_only"], "coverage": ["protocol"]})
        self.record()
        value = self.result()
        value.recovery["continuation"]["scenario_schedule"]["ready_scenario_ids"] = ["DATA", "UI", "NEXT"]
        value.recovery["continuation"]["pending_actions"] = [
            {"action": "execute_required_scenarios", "owner": "agent", "scenario_ids": ["DATA", "UI", "NEXT"]}]
        result = P.apply(value, R, self.run, self.manifest, self.parity, {})
        continuation = result.recovery["continuation"]
        self.assertEqual(["DATA"], continuation["scenario_schedule"]["ready_scenario_ids"])
        self.assertEqual(["DATA"], continuation["next_action"]["scenario_ids"])
        self.assertFalse(continuation["can_end_turn"])

    def test_completed_probe_requires_analysis_before_delivery(self):
        probe = self.probe()
        self.record()
        R.write_json(R.sidecar(self.run, "android-reference-" + P.digest(probe["id"]) + ".json"),
                     {"request_sha256": P.digest(probe["request"]), "status": "completed"})
        value = self.result()
        value.gates["delivery_ready"] = True
        value.blockers = []
        result = P.apply(value, R, self.run, self.manifest, self.parity, {})
        self.assertFalse(result.gates["delivery_ready"])
        self.assertEqual("analyze_android_reference", result.recovery["continuation"]["next_action"]["action"])
        self.assertFalse(result.recovery["continuation"]["can_end_turn"])

    def test_reconciled_probe_advances_to_analysis_without_replaying(self):
        probe = self.probe()
        self.record()
        path = R.sidecar(self.run, "android-reference-" + P.digest(probe["id"]) + ".json")
        R.write_json(path, {"request_sha256": P.digest(probe["request"]), "status": "in_doubt"})
        R.write_json(R.sidecar(self.run, "android-resolution-" + P.digest(probe["id"]) + ".json"),
                     {"original_sha256": R.file_hash(path), "request": {"evidence": self.proof}})
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("No replay")):
            result = P.apply(self.result(), R, self.run, self.manifest, self.parity, {})
        self.assertEqual("analyze_android_reference", result.recovery["continuation"]["next_action"]["action"])
        self.assertEqual("in_doubt", R.load(path)["status"])

    def test_stale_plan_schedules_repair_and_keeps_independent_build(self):
        self.record()
        Path(self.mock["path"]).unlink()
        value = self.result()
        value.recovery["continuation"]["pending_actions"] = [
            {"action": "complete_build", "owner": "agent"},
            {"action": "execute_required_scenarios", "owner": "agent", "scenario_ids": ["UI"]}]
        result = P.apply(value, R, self.run, self.manifest, self.parity, {})
        self.assertEqual(["repair_execution_plan", "complete_build"], result.next_actions)
        self.assertFalse(result.recovery["continuation"]["can_end_turn"])
        with self.assertRaisesRegex(ValueError, "missing or stale"):
            P.prepare(R, self.run, self.manifest, self.parity, {"scenario_ids": ["DATA"]}, "stale")

    def test_shared_signing_dependency_parks_build_but_keeps_static_checks(self):
        self.parity["scenarios"][0]["fixture"]["status"] = "ready"
        self.plan["dependencies"] = [{"id": "signing", "kind": "signing", "status": "human",
            "scenario_ids": ["UI"], "blocked_actions": ["complete_build"], "reason": "Certificate permission required",
            "condition": "Owner provisions test certificate"}]
        self.record()
        value = self.result()
        value.recovery["continuation"]["pending_actions"] = [
            {"action": "complete_build", "owner": "agent"}, {"action": "complete_static_checks", "owner": "agent"}]
        result = P.apply(value, R, self.run, self.manifest, self.parity, {})
        self.assertEqual(["complete_static_checks"], result.next_actions)
        self.assertFalse(result.recovery["continuation"]["can_end_turn"])
        result.recovery["continuation"]["pending_actions"] = [{"action": "complete_build", "owner": "agent"}]
        result = P.apply(result, R, self.run, self.manifest, self.parity, {})
        self.assertEqual("external_block", result.recovery["continuation"]["status"])
        self.assertEqual(["wait_for_dependency"], result.next_actions)

    def test_preflight_does_not_restart_an_acceptance_held_issue(self):
        self.record()
        value = self.result()
        value.recovery["continuation"]["scenario_schedule"]["parked_issues"] = [
            {"issue_id": "DATA", "reasons": ["attempt_limit"]}]
        value.recovery["continuation"]["pending_actions"] = [
            {"action": "execute_required_scenarios", "owner": "agent", "scenario_ids": ["UI"]}]
        result = P.apply(value, R, self.run, self.manifest, self.parity, {})
        self.assertEqual(["execute_required_scenarios"], result.next_actions)
        self.assertFalse(result.recovery["continuation"]["can_end_turn"])
        result.recovery["continuation"]["pending_actions"] = []
        result = P.apply(result, R, self.run, self.manifest, self.parity, {})
        self.assertEqual("blocked_with_gaps", result.recovery["continuation"]["status"])
        self.assertEqual([], result.next_actions)


class TimingTests(acceptance_tests.AcceptanceFixture):
    def test_pause_and_external_wait_do_not_spend_active_budget(self):
        attempt = self.start()
        self.now += 10
        self.record({"kind": "clock", "state": "pause", "reason": "User pause"})
        self.now += 50000
        self.assertEqual(10, self.state()["elapsed_seconds"])
        self.record({"kind": "clock", "state": "wait", "reason": "Device unlock"})
        self.now += 50000
        self.record({"kind": "clock", "state": "active", "reason": "User resumed"})
        self.finish(attempt)
        self.assertEqual(20, self.state()["elapsed_seconds"])
        self.assertEqual(100000, self.state()["excluded_wait_seconds"])
        self.assertFalse(self.state()["run_budget_exhausted"])

    def test_append_only_historical_timing_reconciliation_merges_overlaps(self):
        attempt = self.start()
        self.now += 50000
        self.finish(attempt)
        before = copy.deepcopy(A.load_state(R, self.root, self.manifest)["events"])
        payload = {"kind": "timing_reconciliation", "issue_id": "A", "attempt_id": attempt,
                   "excluded_intervals": [[1010, 51000], [1020, 30000]], "reason": "Recorded pause interval", "evidence": self.evidence}
        self.record(payload)
        self.assertEqual(20, self.state()["elapsed_seconds"])
        self.assertEqual(before, A.load_state(R, self.root, self.manifest)["events"][:len(before)])
        with self.assertRaisesRegex(ValueError, "outside"):
            self.record({**payload, "excluded_intervals": [[0, 90000]]})


class PublicRuntimeTests(unittest.TestCase):
    setUp = core_tests.CoreRuntimeTests.setUp
    cli = core_tests.CoreRuntimeTests.cli

    def event(self, payload, operation):
        path = self.run / (operation + ".json")
        R.write_json(path, payload)
        return self.cli("runtime", "--action", "acceptance", "--input", str(path), "--operation-id", operation)

    def test_device_preparation_available_before_build_but_respects_pause(self):
        path = self.run / "device-prepare.json"
        device = {"hdc": "/synthetic/hdc", "target": "test-target"}
        R.write_json(path, {"device": device})
        with mock.patch.object(D, "prepare_screen_timeout", return_value={"receipt": {"status": "verified"}}) as prepare:
            code, result = self.cli("runtime", "--action", "device-prepare", "--input", str(path), "--operation-id", "prepare")
            self.assertEqual(0, code)
            self.assertFalse(result["changes_quality_gates"])
            self.assertEqual(device, prepare.call_args.args[3])
            self.cli("runtime", "--action", "pause", "--reason", "Explicit user pause")
            with self.assertRaisesRegex(H.HarnessError, "paused"):
                self.cli("runtime", "--action", "device-prepare", "--input", str(path), "--operation-id", "paused-prepare")
            self.assertEqual(1, prepare.call_count)

    def test_global_wait_rejects_independent_non_scenario_work_without_preflight(self):
        before = R.run_state(self.run, self.fx.read("manifest"))
        for action in ("complete_build", "complete_static_checks", "diagnose_failed_scenarios",
                       "complete_acceptance_closeout", "reconcile_pending_operations"):
            with self.subTest(action=action):
                current = SimpleNamespace(recovery={"continuation": {"can_end_turn": False,
                    "pending_actions": [{"action": action, "owner": "agent"}], "scenario_schedule": {}}})
                with mock.patch.object(H, "evaluate", return_value=current):
                    with self.assertRaisesRegex(H.HarnessError, "Independent work remains"):
                        self.cli("runtime", "--action", "wait", "--reason", "Locked device", "--condition", "Owner unlocks")
        self.assertEqual(before, R.run_state(self.run, self.fx.read("manifest")))

    def test_global_wait_allowed_after_all_independent_work_is_exhausted(self):
        current = SimpleNamespace(recovery={"continuation": {"can_end_turn": True,
            "pending_actions": [], "scenario_schedule": {}, "status": "external_block"}})
        with mock.patch.object(H, "evaluate", return_value=current):
            code, result = self.cli("runtime", "--action", "wait", "--reason", "Locked device", "--condition", "Owner unlocks")
        self.assertEqual(0, code)
        self.assertEqual("waiting", result["runtime"]["status"])

    def test_public_pause_resume_records_clock_without_changing_quality_ledgers(self):
        before = R.ledger_hashes(self.run, H.ARTIFACTS)
        self.event({"kind": "configure"}, "configure")
        with H.locked_run(self.run):
            self.cli("runtime", "--action", "pause", "--reason", "Explicit user pause")
        saved = A.load_state(R, self.run, self.fx.read("manifest"))
        self.assertEqual("pause", A.derive(saved)["clock_state"])
        self.cli("runtime", "--action", "resume")
        saved = A.load_state(R, self.run, self.fx.read("manifest"))
        self.assertEqual("active", A.derive(saved)["clock_state"])
        self.assertEqual(before, R.ledger_hashes(self.run, H.ARTIFACTS))

    def test_public_plan_is_reused_after_restore_and_does_not_reapprove_scope(self):
        parity, manifest = self.fx.read("parity"), self.fx.read("manifest")
        before = R.ledger_hashes(self.run, H.ARTIFACTS)
        plan = {"version": 1, "run_id": manifest["run_id"], "dependencies": [], "authorizations": [],
                "scenarios": [{"scenario_id": s["id"], "coverage": ["rendering" if s["required_execution_kind"] == "device_observed" else "protocol"],
                               "effects": ["navigation"]} for s in parity["scenarios"]]}
        path = self.run / "preflight-request.json"
        R.write_json(path, plan)
        code, first = self.cli("runtime", "--action", "execution-plan", "--input", str(path), "--operation-id", "plan")
        self.assertEqual(0, code)
        _, second = self.cli("runtime", "--action", "execution-plan", "--input", str(path), "--operation-id", "plan")
        self.assertTrue(second["idempotent"])
        _, resumed = self.cli("resume", "--json")
        self.assertEqual(first["plan_sha256"], resumed["recovery"]["execution_preflight"]["plan_sha256"])
        self.assertTrue(resumed["gates"]["scope_approved"])
        self.assertFalse(resumed["gates"]["delivery_ready"])
        self.assertEqual(before, R.ledger_hashes(self.run, H.ARTIFACTS))


class AndroidReferenceTests(PreflightTests):
    def setUp(self):
        super().setUp()
        self.adb = self.root / "adb"
        self.adb.write_text("SYNTHETIC executable identity; fake subprocess only")
        buffer = io.BytesIO()
        Image.new("RGB", (8, 8), "red").save(buffer, format="PNG")
        self.png = buffer.getvalue()
        self.calls = []
        self.request = {"question": "Does the menu contain 100?", "expected": "100", "state_id": "gift",
            "account_state": "guest", "effect": "navigation", "device": {"adb": str(self.adb), "target": "test-serial", "package": "com.test.app"},
            "action": {"kind": "tap", "points": [10, 20]}, "capture_count": 2}

    def invoke(self, argv, **kwargs):
        self.calls.append(argv)
        if "screencap" in argv:
            out = self.png
        elif "get-state" in argv:
            out = b"device\n"
        elif "package" in argv:
            out = b"versionCode=1 versionName=fixture"
        elif "activities" in argv:
            out = b"mResumedActivity: com.test.app/.Main"
        elif "cat" in argv:
            out = b'<hierarchy><node text="100" bounds="[0,0][20,20]" /></hierarchy>'
        else:
            out = b"ok"
        return SimpleNamespace(returncode=0, stdout=out, stderr=b"")

    def execute(self, request=None, operation="probe", invoke=None):
        return D.android_reference(R, P, self.run, self.manifest, request or self.request, operation, invoke=invoke or self.invoke)

    def test_probe_captures_before_after_package_tree_and_is_idempotent(self):
        result = self.execute()
        self.assertEqual("completed", result["receipt"]["status"])
        self.assertTrue(result["candidate_only"])
        self.assertEqual(3, len(result["receipt"]["captures"]))
        click = next(i for i, args in enumerate(self.calls) if "tap" in args)
        self.assertIn("screencap", self.calls[click + 1])
        self.assertIn("screencap", self.calls[click + 2])
        self.assertIn("uiautomator", self.calls[click + 3])
        invoke = mock.Mock(side_effect=AssertionError("Must not repeat an action"))
        self.assertTrue(self.execute(invoke=invoke)["idempotent"])
        self.assertEqual("unverified", result["receipt"]["source_build_equivalence"])

    def test_timeout_after_click_preserves_uncertain_action_and_reconciliation(self):
        def invoke(argv, **kwargs):
            if "tap" in argv:
                raise subprocess.TimeoutExpired(argv, 1)
            return self.invoke(argv, **kwargs)
        result = self.execute(invoke=invoke)
        self.assertEqual("in_doubt", result["receipt"]["status"])
        with self.assertRaisesRegex(ValueError, "in doubt"):
            self.execute()
        before = copy.deepcopy(result["receipt"])
        resolution = self.execute({"reconcile_operation_id": "probe", "finding": "Inspected actual outcome", "evidence": self.proof}, "reconcile")
        self.assertIn("resolution", resolution)
        self.assertEqual(before, R.load(R.sidecar(self.run, "android-reference-" + R.digest("probe") + ".json")))

    def test_wrong_foreground_and_unauthorized_writes_do_not_click(self):
        def invoke(argv, **kwargs):
            if "activities" in argv:
                return SimpleNamespace(returncode=0, stdout=b"mResumedActivity: com.other/.Main", stderr=b"")
            return self.invoke(argv, **kwargs)
        result = self.execute(invoke=invoke)
        self.assertEqual("failed", result["receipt"]["status"])
        self.assertFalse(any("tap" in args for args in self.calls))
        with self.assertRaisesRegex(ValueError, "authorization"):
            self.execute({**self.request, "effect": "account_write"}, "write")


if __name__ == "__main__":
    unittest.main()
