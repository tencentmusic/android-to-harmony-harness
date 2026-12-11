"""End-to-end gate regressions using synthetic repositories, never real devices."""
import contextlib
import copy
import io
import json
from pathlib import Path
import unittest

import test_migration_harness as fixtures

HARNESS = fixtures.HARNESS


class QualityIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.MigrationHarnessTests()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)

    def built(self):
        self.case.reach_scope()
        self.case.mark_implemented()
        self.case.mark_wired()
        self.case.mark_build()

    def invoke_record(self, command, candidate, operation, section=None):
        record = self.case.evidence_file(f"writer-{operation}-{section}.json", json.dumps(candidate))
        argv = [command, "--run-dir", str(self.case.run_dir), "--operation-id", operation,
                "--input", record["path"]]
        if section:
            argv += ["--section", section]
        args = HARNESS.build_parser().parse_args(argv)
        with contextlib.redirect_stdout(io.StringIO()):
            return args.handler(args)

    def test_initial_review_is_pending_and_status_is_read_only(self):
        before = {key: HARNESS.file_sha256(self.case.run_dir / name) for key, name in HARNESS.ARTIFACTS.items()}
        result = HARNESS.evaluate(str(self.case.run_dir))
        self.assertIn("查证审核包", result.review_package)
        self.assertEqual(result.recovery["run_id"], self.case.read("manifest")["run_id"])
        self.assertFalse(result.gates["scope_approved"])
        self.assertEqual(before, {key: HARNESS.file_sha256(self.case.run_dir / name) for key, name in HARNESS.ARTIFACTS.items()})

    def test_optional_application_writer_preserves_code_intelligence(self):
        original = self.case.read("manifest")["code_intelligence"]
        application = {"bundle_name": "example.locally.verified", "target": "test-device"}
        self.assertEqual(0, self.invoke_record("record-context", application, "application", "application"))
        manifest = self.case.read("manifest")
        self.assertEqual(application, manifest["application"])
        self.assertEqual(original, manifest["code_intelligence"])

    def test_independent_review_writer_is_scoped_and_idempotent(self):
        original = self.case.read("verification")["functional"]
        pending = {"status": "pending", "report": None}
        self.assertEqual(0, self.invoke_record("record-functional", pending, "review", "independent-review"))
        self.assertEqual(0, self.invoke_record("record-functional", pending, "review", "independent-review"))
        verification = self.case.read("verification")
        self.assertEqual(original, verification["functional"])
        self.assertEqual(pending, verification["independent_review"])
        with self.assertRaises(HARNESS.HarnessError):
            self.invoke_record("record-functional", pending, "review")

    def test_nested_default_payload_cannot_collide_with_alternate_section_replay(self):
        application = {"bundle_name": "example.target"}
        original = self.case.read("manifest")["application"]
        self.invoke_record("record-context", {"section": "application", "candidate": application}, "collision")
        with self.assertRaises(HARNESS.HarnessError):
            self.invoke_record("record-context", application, "collision", "application")
        self.assertEqual(original, self.case.read("manifest")["application"])

    def test_static_pass_cannot_satisfy_device_gate(self):
        self.built()
        self.case.mark_device()
        self.assertTrue(HARNESS.evaluate(str(self.case.run_dir)).gates["device_smoke_passed"])
        verification = self.case.read("verification")
        verification["device"]["cases"][0]["execution_kind"] = "static_checked"
        self.case.write("verification", verification)
        result = HARNESS.evaluate(str(self.case.run_dir))
        self.assertFalse(result.gates["device_smoke_passed"])
        self.assertIn("execution_kind_mismatch", {item["code"] for item in result.delivery_blockers})
        self.assertIn("device", {item["item"] for item in result.recovery["invalidated"]})

    def test_wrong_observation_stays_failed_after_hash_is_updated(self):
        self.built()
        self.case.mark_device()
        verification = self.case.read("verification")
        case = verification["device"]["cases"][0]
        execution = HARNESS.read_json(Path(case["execution"]["path"]))
        record = execution["assertions"][0]["observation"]
        observed = HARNESS.read_json(Path(record["path"]))
        observed["data"]["action_count"] = 0
        HARNESS.atomic_json_write(Path(record["path"]), observed)
        record["sha256"] = HARNESS.file_sha256(Path(record["path"]))
        execution["actions"][0]["evidence"] = [record]
        HARNESS.atomic_json_write(Path(case["execution"]["path"]), execution)
        case["execution"]["sha256"] = HARNESS.file_sha256(Path(case["execution"]["path"]))
        self.case.write("verification", verification)
        result = HARNESS.evaluate(str(self.case.run_dir))
        self.assertFalse(result.gates["device_smoke_passed"])
        self.assertIn("execution_assertion_failed", {item["code"] for item in result.delivery_blockers})

    def test_same_acceptance_does_not_hide_an_unexecuted_second_scenario(self):
        self.built()
        self.case.mark_device()
        parity = self.case.read("parity")
        second = copy.deepcopy(parity["scenarios"][0])
        second["id"] = "S-SECOND-ENTRY"
        second["assertions"][0]["id"] = "ASSERT-SECOND"
        parity["scenarios"].append(second)
        verification = self.case.read("verification")
        issues = HARNESS.validate_typed_cases(verification["device"], parity,
                                            self.case.read("manifest"), verification["build"],
                                            self.case.current_harmony_snapshot(), "device")
        self.assertIn("execution_scenario_coverage", {code for code, _ in issues})

    def test_old_metadata_is_readable_but_never_silently_upgraded(self):
        self.built()
        manifest = self.case.read("manifest")
        manifest.pop("harness_quality_version")
        self.case.write("manifest", manifest)
        evidence = self.case.read("evidence")
        evidence.pop("review_package")
        self.case.write("evidence", evidence)
        before = {key: HARNESS.file_sha256(self.case.run_dir / name) for key, name in HARNESS.ARTIFACTS.items()}
        result = HARNESS.evaluate(str(self.case.run_dir))
        self.assertIn("quality_contract_missing", {item["code"] for item in result.delivery_blockers})
        self.assertFalse(result.gates["delivery_ready"])
        self.assertEqual(before, {key: HARNESS.file_sha256(self.case.run_dir / name) for key, name in HARNESS.ARTIFACTS.items()})

    def test_helper_fingerprint_is_part_of_build_gate(self):
        self.built()
        verification = self.case.read("verification")
        verification["build"]["runner_receipt"]["engine_files"]["harness_execution.py"] = "0" * 64
        self.case.write("verification", verification)
        result = HARNESS.evaluate(str(self.case.run_dir))
        self.assertFalse(result.gates["build_passed"])
        self.assertIn("build_engine_stale", {item["code"] for item in result.delivery_blockers})

    def test_bundle_is_discovered_from_the_requested_project(self):
        app_scope = self.case.harmony / "AppScope"
        app_scope.mkdir()
        (app_scope / "app.json5").write_text('{"app":{"bundleName":"example.autodiscovered"}}')
        self.assertEqual("example.autodiscovered", HARNESS.discover_bundle_name("entry.ets", str(self.case.harmony)))
        self.assertEqual("", HARNESS.discover_bundle_name(str(self.case.root / "outside"), str(self.case.harmony)))

    def test_shared_acceptance_has_two_independent_functional_executions(self):
        self.built()
        self.case.mark_device()
        self.case.mark_functional()
        manifest, parity = self.case.read("manifest"), self.case.read("parity")
        verification = self.case.read("verification")
        source_execution = HARNESS.read_json(Path(verification["functional"]["cases"][0]["execution"]["path"]))
        first_case = verification["functional"]["cases"][0]
        second_scenario = copy.deepcopy(parity["scenarios"][0])
        second_scenario["id"] = "S-CACHED"
        second_scenario["assertions"][0]["id"] = "ASSERT-CACHED"
        parity["scenarios"].append(second_scenario)
        functional_cases, device_cases = [], []
        for index, scenario in enumerate(parity["scenarios"], 1):
            raw = copy.deepcopy(source_execution)
            raw["scenario_id"] = scenario["id"]
            raw["case_ids"] = [f"FC-{index}", f"D-{index}"]
            raw["session"]["id"] = f"SESSION-{index}"
            observation = HARNESS.read_json(Path(source_execution["assertions"][0]["observation"]["path"]))
            observation.update({"session_id": raw["session"]["id"], "scenario_id": scenario["id"]})
            observed_record = self.case.evidence_file(f"shared-observation-{index}.json", json.dumps(observation))
            raw["actions"][0]["evidence"] = [observed_record]
            raw["assertions"] = [{"id": scenario["assertions"][0]["id"], "observation": observed_record}]
            execution_record = self.case.evidence_file(f"shared-execution-{index}.json", json.dumps(raw))
            functional_cases.append({**copy.deepcopy(first_case), "id": f"FC-{index}", "acceptance_ids": ["A-001"],
                                     "scenario_id": scenario["id"], "execution": execution_record, "device_case_id": f"D-{index}"})
            device_cases.append({**copy.deepcopy(verification["device"]["cases"][0]), "id": f"D-{index}",
                                 "scenario_id": scenario["id"], "execution": execution_record})
        verification["functional"]["cases"] = functional_cases
        verification["device"]["cases"] = device_cases
        valid, issues = HARNESS.validate_functional_receipt(
            verification["functional"], {"A-001"}, verification["build"], verification["device"],
            self.case.current_harmony_snapshot(), str(self.case.harmony), str(self.case.run_dir),
            str(self.case.run_dir), 3, scenarios=parity["scenarios"],
        )
        self.assertTrue(valid, issues)
        self.assertEqual([], HARNESS.validate_typed_cases(verification["functional"], parity, manifest,
                                                        verification["build"], self.case.current_harmony_snapshot(), "functional"))
        verification["functional"]["cases"].pop()
        self.assertIn("execution_scenario_coverage", {code for code, _ in HARNESS.validate_typed_cases(
            verification["functional"], parity, manifest, verification["build"], self.case.current_harmony_snapshot(), "functional")})

    def test_executed_contract_needs_no_fake_device_case_link(self):
        self.built()
        self.case.mark_device()
        self.case.mark_functional()
        manifest, parity, verification = (self.case.read(key) for key in ("manifest", "parity", "verification"))
        parity["scenarios"][0]["required_execution_kind"] = "contract_executed"
        case = verification["functional"]["cases"][0]
        case["execution_kind"] = "contract_executed"
        case.pop("device_case_id")
        raw = HARNESS.read_json(Path(case["execution"]["path"]))
        raw["execution_kind"] = "contract_executed"
        case["execution"] = self.case.evidence_file("contract-executed.json", json.dumps(raw))
        valid, issues = HARNESS.validate_functional_receipt(
            verification["functional"], {"A-001"}, verification["build"], verification["device"],
            self.case.current_harmony_snapshot(), str(self.case.harmony), str(self.case.run_dir),
            str(self.case.run_dir), 3, scenarios=parity["scenarios"],
        )
        self.assertTrue(valid, issues)
        self.assertEqual([], HARNESS.validate_typed_cases(verification["functional"], parity, manifest,
                                                        verification["build"], self.case.current_harmony_snapshot(), "functional"))


if __name__ == "__main__":
    unittest.main()
