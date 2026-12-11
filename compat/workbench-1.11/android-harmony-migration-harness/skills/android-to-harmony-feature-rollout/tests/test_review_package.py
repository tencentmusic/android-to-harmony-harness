"""Offline counterexamples for review bindings and conservative recovery advice."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "harness_review.py"
SPEC = importlib.util.spec_from_file_location("review_package_under_test", MODULE_PATH)
REVIEW = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REVIEW)


class ReviewPackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.android = self.root / "android"
        self.harmony = self.root / "harmony"
        self.artifacts = self.root / "case"
        for path in (self.android, self.harmony, self.artifacts):
            path.mkdir()
        self.code_a = self.harmony / "A.ets"
        self.code_b = self.harmony / "B.ets"
        self.code_a.write_text("function featureA() {}\n")
        self.code_b.write_text("function featureB() {}\n")
        snapshot = lambda path: {"root": str(path), "branch": "feature", "head": "abc123", "worktree_fingerprint": "clean"}
        self.manifest = {"run_id": "run-1", "feature_id": "feature.example", "artifact_root": str(self.artifacts),
                         "android": snapshot(self.android), "harmony": snapshot(self.harmony)}
        self.evidence = {"items": [{"id": "E-1", "claim": "入口来自实际调用链", "confidence": "confirmed", "sources": []},
                                   {"id": "E-2", "claim": "参数由最终消费者读取", "confidence": "confirmed", "sources": []}],
                         "retrieval": {"local_attempts": []}, "review_package": REVIEW.template()}
        self.parity = {
            "items": [{"id": "P-1", "behavior": "feature A", "strategy": "equivalent", "evidence_ids": ["E-1"], "acceptance_ids": ["A-1"]},
                      {"id": "P-2", "behavior": "feature B", "strategy": "equivalent", "evidence_ids": ["E-2"], "acceptance_ids": ["A-2"]}],
            "ui_scope": {"status": "not_applicable", "states": []}, "scope_approval": {"status": "pending"},
            "scenarios": [{"id": "S-1", "parity_ids": ["P-1"], "acceptance_ids": ["A-1"], "source_files": [self.record(self.code_a)], "fixture": {"id": "F-1", "status": "ready"}},
                          {"id": "S-2", "parity_ids": ["P-2"], "acceptance_ids": ["A-2"], "source_files": [self.record(self.code_b)], "fixture": {"id": "F-2", "status": "ready"}}],
        }
        self.traceability = {"changes": []}
        self.verification = {key: {"status": "passed", "source_snapshot": copy.deepcopy(self.manifest["harmony"])}
                             for key in ("static", "build", "device", "visual", "functional")}
        self.verification["delivery"] = {"prepared_at": "2026-09-06", "source_snapshot": copy.deepcopy(self.manifest["harmony"])}
        self.current = {side: copy.deepcopy(self.manifest[side]) for side in ("android", "harmony")}
        self.api = {"fixture_readiness": lambda scenario, manifest: [] if scenario["fixture"]["status"] == "ready" else [("fixture_missing", "Need target fixture")],
                    "validate_independent_review": lambda verification, parity, manifest, current: [("independent_review_missing", "An independent reviewer has not reviewed the current cases")]}

    @staticmethod
    def record(path):
        return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def ready(self):
        self.evidence["review_package"].update({
            "id": "discovery-1", "status": "ready", "android_snapshot": copy.deepcopy(self.manifest["android"]),
            "input_refs": [{"kind": "user_input", "reference": "task-1/user-message-1"}], "evidence_ids": ["E-1", "E-2"],
        })

    def approve(self):
        self.ready()
        page = self.artifacts / "review.md"
        page.write_text(REVIEW.render_review_package(self.evidence, self.parity, self.manifest))
        digest = REVIEW.package_digest(self.evidence, self.parity, self.manifest)
        self.evidence["review_package"]["presentation"] = {
            "thread_reference": "task-1/assistant-message-2", "presented_at": "2026-09-06T10:00:00Z",
            "package_sha256": digest, "artifact": self.record(page),
        }
        decision = self.artifacts / "human-decision.txt"
        decision.write_text("TEST FIXTURE: Human explicitly approves the listed scope.\n")
        self.parity["scope_approval"] = {
            "status": "approved", "decision_scope": "scope", "reviewer_kind": "human", "reviewer": "fixture-human",
            "basis": "TEST FIXTURE ONLY", "approval_reference": "task-1/user-message-3", "approved_at": "2026-09-06T10:01:00Z",
            "approval_evidence": self.record(decision), "review_package_id": "discovery-1", "review_package_sha256": digest,
            "presented_artifact": self.record(page),
        }

    def codes(self, function=REVIEW.validate_package):
        return {code for code, _ in function(self.evidence, self.parity, self.manifest)}

    def plan(self):
        with mock.patch.object(REVIEW, "_execution_api", return_value=self.api):
            return REVIEW.recovery_plan(self.manifest, self.evidence, self.parity, self.traceability,
                                        self.verification, self.current, [])

    def test_template_is_pending_and_never_creates_approval(self):
        before = copy.deepcopy((self.evidence, self.parity, self.manifest))
        self.assertIn("review_package_pending", self.codes())
        self.assertEqual(before, (self.evidence, self.parity, self.manifest))
        self.assertNotIn("reviewer", REVIEW.template())

    def test_ready_package_and_exact_human_scope_approval(self):
        self.approve()
        self.assertEqual([], REVIEW.validate_scope_approval(self.evidence, self.parity, self.manifest))

    def test_recommendation_and_facts_only_acknowledgement_do_not_approve(self):
        self.approve()
        for field, value in (("decision_scope", "facts"), ("reviewer_kind", "agent"), ("approval_reference", "")):
            with self.subTest(field=field):
                saved = self.parity["scope_approval"][field]
                self.parity["scope_approval"][field] = value
                self.assertIn("review_scope_human_required", self.codes(REVIEW.validate_scope_approval))
                self.parity["scope_approval"][field] = saved

    def test_unrelated_notes_and_unreviewed_evidence_do_not_reopen_approval(self):
        self.approve()
        before = REVIEW.package_digest(self.evidence, self.parity, self.manifest)
        self.evidence["retrieval"]["local_attempts"].append({"note": "unrelated search"})
        self.evidence["notes"] = "unrelated progress"
        self.evidence["items"].append({"id": "E-extra", "claim": "not used by scope"})
        self.parity["scenarios"][0]["fixture"]["status"] = "blocked"
        self.parity["scenarios"][0]["source_files"][0]["sha256"] = "later implementation hash"
        self.assertEqual(before, REVIEW.package_digest(self.evidence, self.parity, self.manifest))
        self.assertEqual([], REVIEW.validate_scope_approval(self.evidence, self.parity, self.manifest))

    def test_changed_scope_acceptance_ui_or_reviewed_claim_invalidates_approval(self):
        self.approve()
        original = copy.deepcopy((self.evidence, self.parity))
        mutations = [lambda: self.parity["items"][0]["acceptance_ids"].append("A-new"),
                     lambda: self.parity["ui_scope"].update({"basis": "new visible behavior"}),
                     lambda: self.evidence["items"][0].update({"claim": "different behavior"}),
                     lambda: self.parity["scenarios"][0].update({"assertions": [{"id": "assert-new"}]})]
        for mutate in mutations:
            self.evidence, self.parity = copy.deepcopy(original)
            mutate()
            self.assertIn("review_scope_package_stale", self.codes(REVIEW.validate_scope_approval))

    def test_unknown_and_unreviewed_scope_evidence_rejected(self):
        self.ready()
        self.evidence["review_package"]["evidence_ids"].append("E-unknown")
        self.assertIn("review_package_evidence", self.codes())
        self.evidence["review_package"]["evidence_ids"] = ["E-1"]
        self.assertIn("review_package_scope_unreviewed", self.codes())

    def test_source_snapshot_and_effect_hash_or_type_rejected(self):
        self.ready()
        effect = self.artifacts / "prototype.html"
        effect.write_text("<html>Source-derived test prototype</html>")
        record = {"id": "effect-1", "kind": "source_derived", "description": "fixture prototype, not a capture",
                  "evidence_ids": ["E-1"], "artifact": self.record(effect)}
        self.evidence["review_package"]["effects"] = [record]
        self.assertEqual(set(), self.codes())
        record["kind"] = "screenshot_proves_everything"
        self.assertIn("review_package_effect_kind", self.codes())
        record["kind"] = "source_derived"
        effect.write_text("changed")
        self.assertIn("review_package_effect_file", self.codes())
        self.evidence["review_package"]["android_snapshot"]["head"] = "old-head"
        self.assertIn("review_package_source_stale", self.codes())

    def test_current_capture_needs_matching_snapshot_and_reference_classification(self):
        self.ready()
        image = self.artifacts / "effect.txt"
        image.write_text("fixture metadata, image validity belongs to capture validation")
        effect = {"id": "effect-1", "kind": "device_capture", "description": "unverified version",
                  "evidence_ids": ["E-1"], "artifact": self.record(image), "platform": "android"}
        self.evidence["review_package"]["effects"] = [effect]
        self.assertIn("review_package_effect_source", self.codes())
        effect["kind"] = "historical_reference"
        self.assertNotIn("review_package_effect_source", self.codes())

    def test_presentation_and_human_original_files_are_bound(self):
        self.approve()
        presentation = Path(self.evidence["review_package"]["presentation"]["artifact"]["path"])
        presentation.write_text("A different page was shown")
        self.assertIn("review_package_presentation", self.codes(REVIEW.validate_scope_approval))
        approval = Path(self.parity["scope_approval"]["approval_evidence"]["path"])
        approval.write_text("changed decision")
        self.assertIn("review_scope_approval_evidence", self.codes(REVIEW.validate_scope_approval))

    def test_question_needs_investigation_and_open_scope_decision_blocks(self):
        self.ready()
        question = {"id": "Q-1", "question": "How should the unsupported business branch behave?", "status": "open"}
        self.evidence["review_package"]["open_questions"] = [question]
        self.assertIn("review_package_question_investigation", self.codes())
        question["investigation"] = {"searched_paths": ["android/entry"], "queries": ["condition"], "candidates": [],
                                     "findings": "No server rule available", "remaining_gap": "Requires a business decision"}
        self.approve()
        self.assertIn("review_scope_question_open", self.codes(REVIEW.validate_scope_approval))

    def test_resolved_questions_are_not_asked_again_and_source_prototype_is_labeled(self):
        self.ready()
        self.evidence["review_package"]["open_questions"] = [
            {"id": "Q-resolved", "question": "Do not ask this again", "status": "resolved", "resolution": "Already explained"},
            {"id": "Q-later", "question": "Do not ask an unrelated later decision", "status": "open", "blocks_scope": False},
        ]
        prototype = self.artifacts / "source-prototype.html"
        prototype.write_text("<html>source-derived fixture</html>")
        self.evidence["review_package"]["effects"] = [{"id": "effect-1", "kind": "source_derived", "description": "inferred geometry",
                                                        "evidence_ids": ["E-1"], "artifact": self.record(prototype)}]
        rendered = REVIEW.render_review_package(self.evidence, self.parity, self.manifest)
        self.assertNotIn("Do not ask this again", rendered)
        self.assertNotIn("Do not ask an unrelated", rendered)
        self.assertIn("已解决事项沿用", rendered)
        self.assertIn("源码推导原型，非真机截图", rendered)
        self.assertIn("Agent 负责", rendered)

    def test_effect_symlink_cannot_escape_artifact_root(self):
        self.ready()
        outside = self.harmony / "not-a-case-evidence.txt"
        outside.write_text("outside the dedicated artifact directory")
        link = self.artifacts / "aliased-evidence.txt"
        try:
            link.symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"symlink unavailable in this environment: {exc}")
        self.evidence["review_package"]["effects"] = [{"id": "effect-1", "kind": "historical_reference", "description": "test alias",
                                                        "evidence_ids": ["E-1"], "artifact": self.record(link)}]
        self.assertIn("review_package_effect_file", self.codes())

    def test_recovery_uses_actual_fixture_and_independent_validators(self):
        self.ready()
        self.verification["functional"]["status"] = "not_run"
        plan = REVIEW.recovery_plan(self.manifest, self.evidence, self.parity, self.traceability,
                                    self.verification, self.current, [])
        self.assertTrue(plan["retest"]["blocked_fixtures"])
        self.assertEqual("not_verified", plan["independent_review"]["status"])
        self.assertTrue(plan["independent_review"]["issues"])

    def test_known_file_change_selects_impacted_and_mandatory_cases(self):
        self.ready()
        self.code_a.write_text("function featureA() { return 2 }\n")
        self.current["harmony"].update({"worktree_fingerprint": "new", "changed_files": [str(self.code_a)]})
        plan = self.plan()
        self.assertFalse(plan["retest"]["unknown_impact"])
        self.assertEqual(["A-1"], plan["retest"]["acceptance_ids"])
        self.assertEqual(["A-1"], plan["changed_file_acceptance"][0]["acceptance_ids"])
        self.parity["scenarios"][1]["mandatory_regression"] = True
        self.assertEqual(["A-1", "A-2"], self.plan()["retest"]["acceptance_ids"])

    def test_unknown_new_file_or_unbounded_snapshot_drift_runs_all_required(self):
        self.ready()
        self.current["harmony"].update({"worktree_fingerprint": "new"})
        self.assertTrue(self.plan()["retest"]["unknown_impact"])
        self.assertEqual(["A-1", "A-2"], self.plan()["retest"]["acceptance_ids"])
        self.current["harmony"]["changed_files"] = [str(self.harmony / "unmapped-new.ets")]
        self.assertTrue(self.plan()["retest"]["unknown_impact"])

    def test_missing_fixture_is_reported_without_claiming_execution_or_independent_pass(self):
        self.ready()
        self.verification["functional"]["status"] = "not_run"
        self.parity["scenarios"][0]["fixture"]["status"] = "missing"
        before = copy.deepcopy((self.manifest, self.evidence, self.parity, self.verification))
        plan = self.plan()
        self.assertEqual("S-1", plan["retest"]["blocked_fixtures"][0]["scenario_id"])
        self.assertEqual("not_verified", plan["independent_review"]["status"])
        self.assertTrue(plan["does_not_advance_gates"])
        self.assertEqual(before, (self.manifest, self.evidence, self.parity, self.verification))

    def test_source_branch_change_preserves_run_identity_and_requests_lineage_review(self):
        self.ready()
        self.current["android"]["head"] = "changed"
        plan = self.plan()
        self.assertEqual("run-1", plan["run_id"])
        self.assertTrue(plan["reuse_run_id"])
        self.assertEqual("review_rebaseline_or_explicit_child_run", plan["lineage"]["action"])
        self.assertFalse(plan["lineage"]["automatic_new_run"])
        self.assertIn("review_package", [item["item"] for item in plan["invalidated"]])

    def test_malformed_public_inputs_raise_value_error(self):
        with self.assertRaises(ValueError):
            REVIEW.validate_package([], self.parity, self.manifest)
        self.evidence["items"] = None
        with self.assertRaises(ValueError):
            REVIEW.validate_package(self.evidence, self.parity, self.manifest)


if __name__ == "__main__":
    unittest.main()
