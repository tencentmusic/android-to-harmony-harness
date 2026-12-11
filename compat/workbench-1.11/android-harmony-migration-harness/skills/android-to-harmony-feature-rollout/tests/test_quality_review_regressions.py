"""Independent integration-review regressions; all records are synthetic fixtures."""
import contextlib
import argparse
import io
import json
from pathlib import Path
import unittest

import test_migration_harness as fixtures


HARNESS = fixtures.HARNESS


class QualityReviewRegressions(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.MigrationHarnessTests()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)

    def test_contract_only_scope_can_complete_with_valid_typed_device_smoke(self):
        """A contract scenario may also be observed on-device for the run's smoke gate.

        This uses synthetic typed observations only to exercise validators. It
        does not run an application, install a package or establish device PASS.
        """
        case = self.case
        case.mark_context()
        case.mark_evidence()
        case.mark_scope()
        parity = case.read("parity")
        parity["scenarios"][0]["required_execution_kind"] = "contract_executed"
        case.write("parity", parity)
        # The test's explicit synthetic scope decision is made before any work.
        case.mark_ui_not_applicable()
        case.mark_implemented()
        case.mark_wired()
        case.mark_build()
        case.mark_device()
        case.mark_functional()

        verification = case.read("verification")
        functional = verification["functional"]["cases"][0]
        execution = HARNESS.read_json(Path(functional["execution"]["path"]))
        execution["execution_kind"] = "contract_executed"
        execution.pop("device")
        execution["session"]["id"] = "SYNTHETIC-CONTRACT-SESSION"
        observation = HARNESS.read_json(Path(execution["assertions"][0]["observation"]["path"]))
        observation["session_id"] = execution["session"]["id"]
        observation.pop("target")
        observation.pop("foreground_bundle")
        record = case.evidence_file("contract-observation.json", json.dumps(observation))
        execution["actions"][0]["evidence"] = [record]
        execution["assertions"][0]["observation"] = record
        functional["execution_kind"] = "contract_executed"
        functional.pop("device_case_id")
        functional["execution"] = case.evidence_file("contract-execution.json", json.dumps(execution))
        case.write("verification", verification)
        case.independent_review_fixture()

        manifest, parity, verification = (case.read(key) for key in ("manifest", "parity", "verification"))
        for kind in ("device", "functional"):
            self.assertEqual([], HARNESS.validate_typed_cases(
                verification[kind], parity, manifest, verification["build"],
                case.current_harmony_snapshot(), kind,
            ))
        result = HARNESS.evaluate(str(case.run_dir))
        self.assertTrue(result.gates["scope_approved"])
        self.assertTrue(result.gates["device_smoke_passed"], result.delivery_blockers)
        self.assertTrue(result.gates["functional_parity_passed"], result.delivery_blockers)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, case.finalize())
        self.assertTrue(HARNESS.evaluate(str(case.run_dir)).gates["delivery_ready"])

    def test_cross_device_capture_cannot_borrow_smoke_environment(self):
        case = self.case
        case.mark_context()
        case.mark_evidence()
        case.mark_scope()
        case.mark_ui_approved()
        case.mark_implemented()
        case.mark_wired()
        case.mark_build()
        case.mark_device()
        case.mark_visual()
        self.assertTrue(HARNESS.evaluate(str(case.run_dir)).gates["visual_parity_passed"])
        self.assertNotIn("target", case.read("manifest")["application"])

        # Both records remain internally valid, but they describe different
        # physical targets and cannot share one claimed device environment.
        verification = case.read("verification")
        device_case = verification["device"]["cases"][0]
        execution = HARNESS.read_json(Path(device_case["execution"]["path"]))
        execution["device"]["target"] = "different-physical-device"
        observed_record = execution["assertions"][0]["observation"]
        observation = HARNESS.read_json(Path(observed_record["path"]))
        observation["target"] = "different-physical-device"
        HARNESS.atomic_json_write(Path(observed_record["path"]), observation)
        observed_record["sha256"] = HARNESS.file_sha256(Path(observed_record["path"]))
        execution["actions"][0]["evidence"] = [observed_record]
        HARNESS.atomic_json_write(Path(device_case["execution"]["path"]), execution)
        device_case["execution"]["sha256"] = HARNESS.file_sha256(Path(device_case["execution"]["path"]))
        case.write("verification", verification)
        result = HARNESS.evaluate(str(case.run_dir))
        self.assertTrue(result.gates["device_smoke_passed"], result.delivery_blockers)
        self.assertFalse(result.gates["visual_parity_passed"])

        capture = verification["captures"][-1]["image"]["path"]
        new_report = case.run_dir / "evidence" / "cross-device-report.json"
        args = argparse.Namespace(run_dir=str(case.run_dir), state_id="live",
                                  harmony_capture=capture, comparison_report=str(new_report))
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(HARNESS.HarnessError):
            HARNESS.compare_visual_run(args)
        self.assertFalse(new_report.exists())

        reviewed_state = verification["visual"]["states"][0]
        previous_report = reviewed_state["automatic_check"]["evidence"]["path"]
        approval = case.evidence_file("cross-device-review.txt", "TEST FIXTURE: review cannot override wrong target")
        args = argparse.Namespace(run_dir=str(case.run_dir), state_id="live", decision="approved",
                                  reviewer="Synthetic reviewer", basis="Synthetic negative-case review",
                                  approval_reference="test-case/negative-review", approval_evidence=approval["path"],
                                  comparison_report=previous_report)
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(HARNESS.HarnessError):
            HARNESS.review_visual_run(args)


if __name__ == "__main__":
    unittest.main()
