"""Human-authorized test reductions preserve the original scope binding."""
import copy
import json
from test_review_package import ReviewPackageTests, REVIEW


class TestExclusionTests(ReviewPackageTests):
    def exclusion(self):
        scenario = self.parity["scenarios"][0]
        scenario.update({"actions": [{"id": "normal", "kind": "wait", "target": "cover"},
                                     {"id": "failure", "kind": "network_change", "target": "offline"}],
                         "assertions": [{"id": "playing", "action_id": "normal"},
                                        {"id": "fallback", "action_id": "failure"}]})
        self.approve()
        previous = self.artifacts / "previous-parity.json"
        previous.write_text(json.dumps(self.parity))
        original = copy.deepcopy(scenario)
        evidence = self.artifacts / "test-decision.txt"
        evidence.write_text("TEST ONLY: user excludes failure testing; retain normal playback")
        decision = {"schema_version": 1, "record_type": "harness_test_exclusion",
                    "run_id": self.manifest["run_id"], "scenario_id": scenario["id"],
                    "original_contract": REVIEW.scenario_contract(original),
                    "previous_parity": self.record(previous),
                    "excluded_action_ids": ["failure"], "reviewer_kind": "human", "reviewer": "test-owner",
                    "approved_at": "2026-10-14T14:00:00+08:00", "basis": "Failure test excluded by owner",
                    "approval_reference": "test:user:2", "approval_evidence": self.record(evidence)}
        file = self.artifacts / "test-exclusion.json"
        file.write_text(json.dumps(decision))
        self.parity["test_exclusions"] = [self.record(file)]
        scenario["actions"] = scenario["actions"][:1]
        scenario["assertions"] = scenario["assertions"][:1]
        return file, decision

    def test_valid_exclusion_preserves_scope_and_remaining_contract(self):
        self.exclusion()
        self.assertEqual([], REVIEW.validate_scope_approval(self.evidence, self.parity, self.manifest))

    def test_exclusion_rejects_additional_changes(self):
        self.exclusion()
        self.parity["scenarios"][0]["actions"][0]["target"] = "different"
        with self.assertRaises(ValueError):
            REVIEW.package_digest(self.evidence, self.parity, self.manifest)

    def test_exclusion_requires_current_human_record(self):
        file, decision = self.exclusion()
        for field, value in [("reviewer_kind", "agent"), ("run_id", "other"),
                             ("approval_reference", ""), ("excluded_action_ids", ["normal", "failure"]),
                             ("excluded_action_ids", ["unknown"]), ("approved_at", "yesterday")]:
            with self.subTest(field=field, value=value):
                invalid = {**decision, field: value}
                file.write_text(json.dumps(invalid))
                self.parity["test_exclusions"] = [self.record(file)]
                with self.assertRaises(ValueError):
                    REVIEW.package_digest(self.evidence, self.parity, self.manifest)

    def test_changed_or_missing_human_evidence_rejected(self):
        file, decision = self.exclusion()
        from pathlib import Path
        Path(decision["approval_evidence"]["path"]).write_text("changed")
        with self.assertRaises(ValueError):
            REVIEW.package_digest(self.evidence, self.parity, self.manifest)

    def test_duplicate_exclusion_rejected(self):
        self.exclusion()
        self.parity["test_exclusions"] *= 2
        with self.assertRaises(ValueError):
            REVIEW.package_digest(self.evidence, self.parity, self.manifest)

    def test_review_reuse_only_for_exact_exclusion_and_fixture_preparation(self):
        _, decision = self.exclusion()
        self.parity["scenarios"][0]["fixture"] = {"status": "ready"}
        self.assertEqual([decision["previous_parity"]["sha256"]],
                         REVIEW.test_exclusion_predecessor_hashes(self.parity, self.manifest))
        self.parity["items"][0]["notes"] = "changed business facts"
        self.assertEqual([], REVIEW.test_exclusion_predecessor_hashes(self.parity, self.manifest))

    def test_review_reuse_rejects_changed_previous_file(self):
        _, decision = self.exclusion()
        from pathlib import Path
        Path(decision["previous_parity"]["path"]).write_text("{}")
        self.assertEqual([], REVIEW.test_exclusion_predecessor_hashes(self.parity, self.manifest))
