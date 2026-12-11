from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


class SkillContractTests(unittest.TestCase):
    def test_main_skill_routes_complete_features_through_harness(self) -> None:
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        for required in (
            "## 启动或恢复 Harness",
            "references/harness-runtime.md",
            "继续完整范围",
            "审定时才补齐至 `evidence_ready`",
            "仅资料查证/事实审核请求可在当前可证阶段结束本轮",
            "无需为交付查证结果取得 Scope 批准",
            "Harness 达到 `scope_approved`",
            "hmos-design-visual-mobile",
            "ui-spec-and-visual-review.md",
            "人工批准",
            "原型批准不等于实现后视觉通过",
            "blocked_no_device",
            "needs_rework",
            "delivery_ready",
        ):
            self.assertIn(required, skill)
        for command in (
            "capabilities", "adapter-capabilities", "start", "resume", "record-*",
            "adapter-*", "run-adapter", "review-ui", "run-build", "capture-screen",
            "compare-visual", "review-visual", "status", "verify", "finalize",
        ):
            self.assertIn(command, skill)

    def test_hometrans_adapter_is_documented_as_candidate_only(self) -> None:
        reference = (ROOT / "references" / "hometrans-adapter.md").read_text(
            encoding="utf-8"
        )
        for required in (
            "@buaa_smat/hometrans@0.1.20",
            "codex login status",
            "HOMETRANS_MODEL_API_KEY",
            "HOMETRANS_MODEL_NAME",
            "HOMETRANS_MODEL_BASE_URL",
            "adapter-capabilities --adapter hometrans",
            "run-adapter",
            "candidate_only",
            "run-build",
        ):
            self.assertIn(required, reference)

    def test_co_build_interface_is_discoverable_and_fail_closed(self) -> None:
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        runtime = (ROOT / "references" / "harness-runtime.md").read_text(
            encoding="utf-8"
        )
        co_build = (ROOT / "references" / "co-build-interface.md").read_text(
            encoding="utf-8"
        )
        adapter_spi = (ROOT / "references" / "adapter-spi.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("references/co-build-interface.md", skill)
        self.assertIn("references/adapter-spi.md", skill)
        self.assertIn("## 共建与工具接入模式", skill)
        self.assertIn("不执行 `start`", skill)
        for required in (
            "capabilities",
            "protocol_version",
            "artifact_schema.readable",
            "artifact_schema.writable",
            "fail closed",
            "Acceptance ID",
            "Adapter SPI",
            "exactly-once",
            "record-evidence",
            "harness-events.jsonl",
            "environment_allowlist",
            "in-doubt",
        ):
            self.assertIn(required, runtime + co_build + adapter_spi)

    def test_harness_reference_keeps_codegraph_as_candidate_evidence(self) -> None:
        reference = (ROOT / "references" / "harness-runtime.md").read_text(encoding="utf-8")
        for required in (
            "index_revision",
            "critical_claims_require_local_confirmation",
            "截断结果未被接受",
            "device_smoke_passed",
            "visual_parity_passed",
            "functional_parity_passed",
            "delivery_ready",
            "ui_review=2",
            "schema_version=3",
            "SHA-256",
            "legacy_delivery_gate_not_enforced",
            "finalize",
            "不是自动提交、发布或后台调度平台",
        ):
            self.assertIn(required, reference)

    def test_eval_set_covers_harness_failure_modes(self) -> None:
        evals = json.loads((ROOT / "evals" / "evals.json").read_text(encoding="utf-8"))["evals"]
        corpus = "\n".join(
            text
            for case in evals
            for text in [case["prompt"], *case.get("expectations", [])]
        )
        for phrase in (
            "CodeGraph",
            "没有 commit",
            "断点",
            "截断",
            "blocked_no_device",
            "needs_rework",
            "四份",
            "delivery_ready",
        ):
            self.assertIn(phrase, corpus)

    def test_ui_contract_requires_android_render_chain_and_three_way_review(self) -> None:
        reference = (ROOT / "references" / "ui-spec-and-visual-review.md").read_text(
            encoding="utf-8"
        )
        for required in (
            "Activity/Fragment/Controller",
            "XML/ViewBinding/Compose",
            "Adapter/ViewHolder",
            "drawable",
            "dimen",
            "color",
            "string",
            "element_source_map",
            "android_baseline",
            "approved_prototype",
            "harmony_device_capture",
            "automatic_check",
            "human_review",
        ):
            self.assertIn(required, reference)

    def test_delivery_contract_is_exactly_four_fresh_documents(self) -> None:
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        docs = (ROOT / "references" / "evidence-and-docs.md").read_text(encoding="utf-8")
        runtime = (ROOT / "references" / "harness-runtime.md").read_text(encoding="utf-8")
        for name in (
            "迁移范围.md",
            "鸿蒙迁移需求说明.md",
            "鸿蒙技术方案.md",
            "迁移验收用例.md",
        ):
            self.assertIn(name, skill)
        self.assertIn("技术可行性核查", docs)
        self.assertIn("four_documents_fresh", skill)
        self.assertIn("scope / requirements / technical_plan / acceptance_report", runtime)
        self.assertIn("只有 `delivery_ready`", skill)

    def test_receipts_are_versioned_and_cross_bound(self) -> None:
        runtime = (ROOT / "references" / "harness-runtime.md").read_text(encoding="utf-8")
        visual = (ROOT / "references" / "ui-spec-and-visual-review.md").read_text(
            encoding="utf-8"
        )
        docs = (ROOT / "references" / "evidence-and-docs.md").read_text(encoding="utf-8")
        for required in (
            "--android-source-evidence",
            "Evidence ID",
            "device_environment_sha256",
            "acceptance_ids",
            "device_case_id",
            "artifact_root",
            "Feature ID:",
        ):
            self.assertIn(required, runtime + visual + docs)
        for required in (
            '"metric": "masked-windowed-ssim+mae"',
            '"threshold": 0.85',
            '"maximum_normalized_mae": 0.12',
            '"status":"passed"',
            "`NaN`",
        ):
            self.assertIn(required, visual)


if __name__ == "__main__":
    unittest.main()
