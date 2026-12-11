"""同期需求的离线行为测试；所有输入、批准和设备收据均为测试夹具。"""

import argparse
import contextlib
import copy
import io
import json
from pathlib import Path
import unittest
from unittest import mock

import test_migration_harness as fixtures

H = fixtures.HARNESS


class FeatureDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.MigrationHarnessTests()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)

    def input_file(self, name, content, revision=1):
        path = Path(self.case.read("manifest")["artifact_root"]) / "inputs" / str(revision) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return {"path": str(path), "sha256": H.file_sha256(path)}

    def feature(self, *, ui=False):
        c = self.case
        c.mark_context()
        c.mark_evidence()
        c.mark_scope()
        for key in H.ARTIFACTS:
            value = c.read(key)
            value["schema_version"] = 4
            c.write(key, value)
        manifest = c.read("manifest")
        manifest["workflow"] = "feature_delivery"
        manifest["gate_versions"]["feature_delivery"] = 1
        base = fixtures.git(c.android, "rev-parse", "HEAD^")
        head = manifest["android"]["head"]
        mr = {"id": "MR-1", "kind": "android_mr", "locator": "https://git.example.invalid/project/-/merge_requests/1",
              "revision": "diff-1", "captured_at": "2026-09-08T01:00:00Z", "base_commit": base,
              "head_commit": head, "start_commit": base, "reference_commit": head,
              "integration_basis": "测试仓库 MR head 即 Android 运行参考提交",
              "artifact": self.input_file("mr.json", json.dumps({"diff_refs": {"base_sha": base, "head_sha": head, "start_sha": base}}))}
        req = {"id": "REQ-1", "kind": "requirements", "locator": "document://fixture/1", "revision": "v1",
               "captured_at": "2026-09-08T01:00:00Z", "artifact": self.input_file("requirements.md", "# 测试需求\n点击入口执行一次动作。")}
        investigation = c.evidence_file("harmony-investigation.md", "TEST FIXTURE: 当前 Harmony 分支已检索入口、容器、协议和依赖，目标行为未完整实现。")
        evidence = c.read("evidence")
        evidence["items"].append({"id": "E-HARMONY", "claim": "目标分支调查", "confidence": "confirmed",
                                  "critical": False, "direct": True, "sources": [
                                      {"type": "git", "locator": "目标分支入口与依赖检索", **investigation}]})
        c.write("evidence", evidence)
        inputs = {"version": 1, "work_item_id": "WORK-1", "revision": 1, "sources": [req, mr]}
        parity = c.read("parity")
        scope = H.contract("delivery").scope_template()
        scope.update({"requirements": [{"id": "R-1", "source_id": "REQ-1", "locator": "#测试需求",
                      "acceptance_ids": ["A-001"], "disposition": "include"}],
                      "dependency_assessment": {"status": "complete", "evidence_ids": ["E-001", "E-HARMONY"],
                                                "basis": "测试源码入口到结果链已逐项核查，无额外前置能力"}})
        scope["changes"] = [{"source_id": "MR-1", "path": path, "disposition": "include", "parity_ids": ["P-001"]}
                            for path in H.contract("delivery").changed_paths(mr, manifest, H.delivery_api())]
        if ui:
            path = Path(manifest["artifact_root"]) / "inputs/1/design.png"
            fixtures.write_test_png(path)
            record = {"path": str(path), "sha256": H.file_sha256(path)}
            inputs["sources"].append({"id": "DESIGN-1", "kind": "design", "locator": "design://fixture/12:1",
                                      "revision": "v1", "node_id": "12:1", "captured_at": "2026-09-08T01:00:00Z", "artifact": record})
            state = parity["ui_scope"]["states"][0]
            state["baseline"] = {"kind": "design_frame", "source_id": "DESIGN-1", "node_id": "12:1", "artifact": record}
            state["reference_id"] = "DESIGN-1/v1/12:1"
            state.pop("android_timestamp")
            scope["designs"] = [{"id": "D-1", "source_id": "DESIGN-1", "locator": "12:1",
                                  "disposition": "include", "state_ids": ["live"]}]
        else:
            parity["ui_scope"] = {"status": "not_applicable", "basis": "仅合同执行的测试夹具", "states": []}
        manifest["delivery_input"] = inputs
        scope["input_sha256"] = H.contract("delivery").digest(inputs)
        parity["delivery_scope"] = scope
        c.write("manifest", manifest)
        c.write("parity", parity)
        c.approve_scope_fixture()
        return c

    def review_design(self):
        c = self.case
        regions = fixtures.visual_regions_payload(["live"])
        state = c.read("parity")["ui_scope"]["states"][0]
        regions["states"]["live"]["frame_metadata"] = {key: state[key] for key in ("reference_id", "account_or_room", "theme")}
        region_file = c.evidence_file("design-regions.json", json.dumps(regions))
        layout = c.evidence_file("design-layout.md", fixtures.layout_spec_text(["live"]))
        c.record_ui_review("approved", layout_spec=layout["path"], visual_regions=region_file["path"])

    def codes(self):
        result = H.evaluate(str(self.case.run_dir))
        return {item["code"] for item in [*result.blockers, *result.delivery_blockers]}

    def dependency(self, **overrides):
        return {"id": "DEP-1", "behavior": "旧面板入口", "required_behavior": "点击后打开完整面板并支持退出",
                "basis": "从 Android 旧代码核对目标端当前实现", "consumer_acceptance_ids": ["A-001"],
                "requires": [], "required": True, "android_evidence_ids": ["E-001"],
                "harmony_evidence_ids": ["E-HARMONY"], "coverage_status": "not_implemented", "action": "migrate",
                "prerequisite_acceptance_ids": ["A-PANEL"], **overrides}

    def add_dependency(self, dep):
        parity = self.case.read("parity")
        parity["delivery_scope"]["dependencies"] = [dep]
        self.case.write("parity", parity)
        return parity

    def test_new_start_is_schema4_pending_without_fabricated_input(self):
        args = copy.copy(self.case.args)
        args.run_dir = str(self.case.root / "new-feature")
        args.workflow = "feature_delivery"
        args.artifact_root = None
        with contextlib.redirect_stdout(io.StringIO()):
            H.start_run(args)
        for name in H.ARTIFACTS.values():
            self.assertEqual(4, H.read_json(Path(args.run_dir) / name)["schema_version"])
        result = H.evaluate(args.run_dir)
        self.assertEqual("initialized", result.phase)
        self.assertIn("delivery_inputs_invalid", {item["code"] for item in result.blockers})

    def test_requirement_and_mr_join_existing_scope_gate(self):
        c = self.feature()
        result = H.evaluate(str(c.run_dir))
        self.assertEqual("scope_approved", result.phase, result.as_dict())
        c.mark_ui_not_applicable()
        self.assertTrue(H.evaluate(str(c.run_dir)).gates["ui_prototype_approved"])
        self.assertEqual(4, c.read("manifest")["schema_version"])

    def test_missing_old_capability_cannot_be_omitted_from_acceptance(self):
        self.feature()
        self.add_dependency(self.dependency())
        self.assertIn("delivery_scope_invalid", self.codes())

    def test_prerequisite_acceptance_enters_same_scope(self):
        c = self.feature()
        parity = self.add_dependency(self.dependency())
        item = copy.deepcopy(parity["items"][0])
        item.update({"id": "P-PANEL", "acceptance_ids": ["A-PANEL"], "behavior": "补齐旧面板"})
        parity["items"].append(item)
        c.write("parity", parity)
        self.assertEqual([], H.contract("delivery").validate_scope(c.read("manifest"), c.read("evidence"), parity, H.delivery_api()))

    def test_deferred_required_dependency_blocks_live_requirement(self):
        self.feature()
        self.add_dependency(self.dependency(action="defer"))
        self.assertIn("delivery_scope_invalid", self.codes())

    def test_unknown_is_not_treated_as_missing_or_reusable(self):
        self.feature()
        self.add_dependency(self.dependency(coverage_status="unknown", action="reuse", required_behavior_available=True))
        self.assertIn("delivery_scope_invalid", self.codes())

    def test_missing_second_level_dependency_is_rejected(self):
        self.feature()
        self.add_dependency(self.dependency(requires=["DEP-SDK"]))
        self.assertIn("delivery_scope_invalid", self.codes())

    def test_all_mr_files_must_have_scope_or_exclusion(self):
        c = self.feature()
        parity = c.read("parity")
        parity["delivery_scope"]["changes"].pop()
        c.write("parity", parity)
        self.assertIn("delivery_scope_invalid", self.codes())

    def test_changed_document_invalidates_fixed_input(self):
        c = self.feature()
        source = c.read("manifest")["delivery_input"]["sources"][0]
        Path(source["artifact"]["path"]).write_text("已改变的需求")
        self.assertIn("delivery_inputs_invalid", self.codes())

    def test_mr_metadata_cannot_disagree_with_git_diff(self):
        c = self.feature()
        manifest = c.read("manifest")
        mr = manifest["delivery_input"]["sources"][1]
        mr["head_commit"] = mr["base_commit"]
        c.write("manifest", manifest)
        self.assertIn("delivery_inputs_invalid", self.codes())

    def test_workflow_marker_cannot_be_deleted_to_bypass_scope(self):
        c = self.feature()
        manifest = c.read("manifest")
        manifest.pop("workflow")
        c.write("manifest", manifest)
        self.assertIn("delivery_inputs_invalid", self.codes())

    def test_design_can_be_reviewed_without_android_frame_or_html(self):
        c = self.feature(ui=True)
        self.review_design()
        result = H.evaluate(str(c.run_dir))
        self.assertEqual("ui_prototype_approved", result.phase, result.as_dict())
        self.assertEqual("UI 基线已确认或不适用", result.claim_level)
        artifacts = c.read("parity")["ui_review"]["artifacts"]
        self.assertNotIn("android_baseline", {row["role"] for row in artifacts})
        self.assertNotIn("prototype", {row["role"] for row in artifacts})

    def test_design_cannot_be_relabeled_as_android_capture(self):
        c = self.feature(ui=True)
        parity = c.read("parity")
        parity["ui_scope"]["states"][0]["baseline"]["kind"] = "android_capture"
        c.write("parity", parity)
        self.assertIn("delivery_ui_baseline_invalid", self.codes())

    def test_design_change_invalidates_prior_ui_decision(self):
        c = self.feature(ui=True)
        self.review_design()
        parity = c.read("parity")
        parity["ui_scope"]["states"][0]["baseline"]["node_id"] = "12:2"
        c.write("parity", parity)
        self.assertFalse(H.evaluate(str(c.run_dir)).gates["ui_prototype_approved"])

    def test_feature_visual_report_uses_typed_reference_not_fake_android(self):
        c = self.feature(ui=True)
        self.review_design()
        parity = c.read("parity")
        ref = H.approved_ui_state_records(parity["ui_review"], "reference_baseline")["live"]
        report = H.compute_visual_comparison_report(state_id="live", reference_baseline=ref,
            harmony_capture=ref, hap_sha256="test-package", device_environment_sha256="test-env",
            region_state=parity["ui_review"]["visual_regions"]["states"]["live"],
            generated_at="2026-09-08T01:00:00Z", ui_state=parity["ui_scope"]["states"][0])
        self.assertEqual(["reference_to_harmony"], [row["pair"] for row in report["comparisons"]])
        self.assertEqual("design_frame", report["inputs"]["reference_kind"])
        self.assertNotIn("android_baseline_sha256", report["inputs"])

    def test_feature_cannot_claim_whole_android_equivalence(self):
        c = self.feature()
        with self.assertRaises(H.HarnessError):
            H.verify_run(argparse.Namespace(run_dir=str(c.run_dir), minimum="android_equivalent", json=True))

    def test_design_flows_through_real_core_build_capture_review_and_finalize(self):
        c = self.feature(ui=True)
        self.review_design()
        c.mark_implemented()
        c.mark_wired()
        c.mark_build()
        c.mark_device()
        c.mark_visual()
        c.mark_functional()
        result = H.evaluate(str(c.run_dir))
        self.assertTrue(result.gates["functional_parity_passed"], result.as_dict())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, c.finalize())
        result = H.evaluate(str(c.run_dir))
        self.assertEqual("delivery_ready", result.phase, result.as_dict())
        self.assertEqual("本次需求交付就绪", result.claim_level)
        self.assertEqual(4, result.as_dict()["schema_version"])

    def test_new_package_does_not_inherit_old_visual_execution(self):
        c = self.feature(ui=True)
        self.review_design()
        c.mark_implemented()
        c.mark_wired()
        c.mark_build()
        c.mark_device()
        c.mark_visual()
        verification = c.read("verification")
        verification["build"]["artifact_sha256"] = "0" * 64
        c.write("verification", verification)
        self.assertFalse(H.evaluate(str(c.run_dir)).gates["visual_parity_passed"])

    def record_input(self, candidate, operation="revise-1", invalidate=True):
        path = self.case.evidence_file(f"{operation}-input.json", json.dumps(candidate))
        argv = ["record-context", "--run-dir", str(self.case.run_dir), "--section", "delivery-input",
                "--operation-id", operation, "--input", path["path"]]
        if invalidate:
            argv.append("--invalidate-downstream")
        args = H.build_parser().parse_args(argv)
        with contextlib.redirect_stdout(io.StringIO()):
            return args.handler(args)

    def revised_input(self):
        value = copy.deepcopy(self.case.read("manifest")["delivery_input"])
        value["revision"] += 1
        value["sources"][0]["revision"] = "v2"
        for source in value["sources"]:
            old = Path(source["artifact"]["path"])
            path = Path(self.case.read("manifest")["artifact_root"]) / "inputs" / str(value["revision"]) / old.name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(old.read_bytes())
            source["artifact"] = {"path": str(path), "sha256": H.file_sha256(path)}
        value["sources"][0]["artifact"] = self.input_file("requirements-v2.md", "# 新修订\n需求交互已调整。", value["revision"])
        return value

    def test_input_revision_preserves_run_and_archives_old_decisions(self):
        c = self.feature()
        c.mark_ui_not_applicable()
        original = {key: c.read(key) for key in H.ARTIFACTS}
        candidate = self.revised_input()
        self.assertEqual(0, self.record_input(candidate))
        manifest = c.read("manifest")
        self.assertEqual(original["manifest"]["run_id"], manifest["run_id"])
        self.assertEqual(original["manifest"]["comparison_base_commit"], manifest["comparison_base_commit"])
        archive = Path(manifest["delivery_history"][0]["archive"])
        for key, filename in H.ARTIFACTS.items():
            self.assertEqual(original[key], H.read_json(archive / filename))
        self.assertEqual("pending", c.read("parity")["scope_approval"]["status"])
        self.assertFalse(H.evaluate(str(c.run_dir)).gates["ui_prototype_approved"])
        self.assertEqual(0, self.record_input(candidate))
        self.assertEqual(1, len(c.read("manifest")["delivery_history"]))

    def test_revision_requires_explicit_invalidation_and_stable_work_item(self):
        self.feature()
        candidate = self.revised_input()
        with self.assertRaises(H.HarnessError):
            self.record_input(candidate, invalidate=False)
        candidate["work_item_id"] = "UNRELATED-WORK"
        with self.assertRaises(H.HarnessError):
            self.record_input(candidate)

    def test_interrupted_revision_recovers_same_transaction(self):
        c = self.feature()
        candidate = self.revised_input()
        real_write = H.atomic_json_write
        def interrupted(path, value):
            if Path(path).resolve() == (c.run_dir / H.ARTIFACTS["parity"]).resolve():
                raise OSError("测试注入：更新第三份档案时中断")
            return real_write(path, value)
        with mock.patch.object(H, "atomic_json_write", side_effect=interrupted):
            with self.assertRaises(OSError):
                self.record_input(candidate)
        self.assertIn("operation_in_doubt", self.codes())
        self.assertEqual(0, self.record_input(candidate))
        self.assertNotIn("operation_in_doubt", self.codes())
        self.assertEqual(2, c.read("manifest")["delivery_input"]["revision"])
        self.assertEqual(1, len(c.read("manifest")["delivery_history"]))

    def test_investigation_cannot_only_use_android_evidence(self):
        c = self.feature()
        parity = c.read("parity")
        parity["delivery_scope"]["dependency_assessment"]["evidence_ids"] = ["E-001"]
        c.write("parity", parity)
        self.assertIn("delivery_scope_invalid", self.codes())

    def test_required_second_level_cannot_be_marked_optional(self):
        c = self.feature()
        parity = self.add_dependency(self.dependency(action="defer", required=False, fallback_behavior="隐藏入口", requires=["DEP-2"]))
        parity["delivery_scope"]["dependencies"].append(self.dependency(id="DEP-2", action="defer", required=False, fallback_behavior="隐藏入口"))
        issues = H.contract("delivery").validate_scope(c.read("manifest"), c.read("evidence"), parity, H.delivery_api())
        self.assertTrue(any("二级前置" in message for _, message in issues), issues)

    def test_malformed_metadata_becomes_blocker(self):
        c = self.feature()
        manifest = c.read("manifest")
        manifest["delivery_input"]["sources"][1]["artifact"] = self.input_file("bad-mr.json", "[]")
        c.write("manifest", manifest)
        self.assertIn("delivery_inputs_invalid", self.codes())

    def test_revision_cannot_pass_another_pending_operation(self):
        c = self.feature()
        H.append_journal_event(c.run_dir, {"operation_id": "other-op", "command": "run-build", "status": "started"})
        with self.assertRaisesRegex(H.HarnessError, "Unresolved operations"):
            self.record_input(self.revised_input())
        self.assertEqual(1, c.read("manifest")["delivery_input"]["revision"])

    def test_revision_rejects_symlink_archive_escape(self):
        c = self.feature()
        outside = c.root / "outside"
        outside.mkdir()
        try:
            (Path(c.read("manifest")["artifact_root"]) / "input-revisions").symlink_to(outside, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"symlink unavailable in this environment: {exc}")
        with self.assertRaisesRegex(H.HarnessError, "软链"):
            self.record_input(self.revised_input())
        self.assertEqual([], list(outside.iterdir()))

    def test_multiple_mrs_each_need_complete_mapping(self):
        c = self.feature()
        manifest, parity = c.read("manifest"), c.read("parity")
        mr = copy.deepcopy(manifest["delivery_input"]["sources"][1])
        mr["id"] = "MR-2"
        mr["locator"] += "2"
        manifest["delivery_input"]["sources"].append(mr)
        parity["delivery_scope"]["input_sha256"] = H.contract("delivery").digest(manifest["delivery_input"])
        self.assertTrue(H.contract("delivery").validate_scope(manifest, c.read("evidence"), parity, H.delivery_api()))
        parity["delivery_scope"]["changes"].extend({**row, "source_id": "MR-2"} for row in list(parity["delivery_scope"]["changes"]))
        self.assertEqual([], H.contract("delivery").validate_scope(manifest, c.read("evidence"), parity, H.delivery_api()))

    def test_old_ui_can_use_real_android_frame_in_same_workflow(self):
        c = self.feature(ui=True)
        parity, manifest, evidence = c.read("parity"), c.read("manifest"), c.read("evidence")
        old = copy.deepcopy(parity["ui_scope"]["states"][0])
        old.update({"id": "old-panel", "reference_id": "android/old-panel/1", "android_timestamp": "00:00:01"})
        frame = next(item for item in evidence["items"] if item["id"] == "E-FRAME-LIVE")["sources"][0]
        old_frame = {**frame, "state_id": "old-panel"}
        evidence["items"].append({"id": "E-OLD-FRAME", "sources": [old_frame]})
        old["evidence_ids"].append("E-OLD-FRAME")
        old["baseline"] = {"kind": "android_capture", "artifact": {key: frame[key] for key in ("path", "sha256")}}
        api = H.contract("delivery")
        self.assertEqual([], api.validate_baseline(parity["ui_scope"]["states"][0], manifest, evidence, H.delivery_api()))
        self.assertEqual([], api.validate_baseline(old, manifest, evidence, H.delivery_api()))
        old["android_timestamp"] = "00:00:02"
        self.assertTrue(api.validate_baseline(old, manifest, evidence, H.delivery_api()))

    def test_reuse_requires_mandatory_regression(self):
        c = self.feature()
        evidence = c.read("evidence")
        evidence["items"].append({"id": "E-HARMONY-SOURCE", "sources": [{"type": "harmony_source"}]})
        parity = self.add_dependency(self.dependency(action="reuse", coverage_status="partial",
            required_behavior_available=True, regression_acceptance_ids=["A-001"], harmony_evidence_ids=["E-HARMONY-SOURCE"]))
        self.assertTrue(H.contract("delivery").validate_scope(c.read("manifest"), evidence, parity, H.delivery_api()))
        parity["scenarios"][0]["mandatory_regression"] = True
        self.assertEqual([], H.contract("delivery").validate_scope(c.read("manifest"), evidence, parity, H.delivery_api()))

    def test_visual_preflight_supports_locked_design_without_prototype(self):
        c = self.feature(ui=True)
        self.review_design()
        region = next(row for row in c.read("parity")["ui_review"]["artifacts"] if row["role"] == "visual_regions")
        args = H.build_parser().parse_args(["visual-preflight", "--run-dir", str(c.run_dir), "--visual-regions", region["path"]])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, args.handler(args))

    def test_design_review_with_no_android_runtime_images_or_render_chain(self):
        c = self.feature(ui=True)
        evidence, parity = c.read("evidence"), c.read("parity")
        evidence["items"] = [row for row in evidence["items"] if row["id"] in {"E-001", "E-HARMONY"}]
        for coverage in evidence["coverage"]:
            coverage["evidence_ids"] = ["E-001", "E-HARMONY"]
        parity["ui_scope"]["states"][0]["evidence_ids"] = ["E-001"]
        c.write("evidence", evidence)
        c.write("parity", parity)
        c.approve_scope_fixture()
        self.review_design()
        result = H.evaluate(str(c.run_dir))
        self.assertTrue(result.gates["ui_prototype_approved"], result.as_dict())

    def test_revision_cannot_overwrite_original_input_archive(self):
        c = self.feature()
        original = c.read("manifest")["delivery_input"]["sources"][0]["artifact"]
        candidate = self.revised_input()
        Path(original["path"]).write_text("TEST FIXTURE: 错误覆盖历史需求")
        with self.assertRaisesRegex(H.HarnessError, "历史输入"):
            self.record_input(candidate)
        self.assertEqual(1, c.read("manifest")["delivery_input"]["revision"])

    def test_revision_requires_its_own_source_directory(self):
        c = self.feature()
        candidate = self.revised_input()
        candidate["sources"][1]["artifact"] = c.read("manifest")["delivery_input"]["sources"][1]["artifact"]
        with self.assertRaisesRegex(H.HarnessError, "inputs/2"):
            self.record_input(candidate)
        self.assertEqual(1, c.read("manifest")["delivery_input"]["revision"])

    def test_legacy_run_cannot_import_feature_input_through_record_context(self):
        with self.assertRaises(H.HarnessError):
            self.record_input({"version": 1, "work_item_id": "WORK-1", "revision": 1, "sources": []})


if __name__ == "__main__":
    unittest.main()
