from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


class AcceptanceWorkflowDocumentationTests(unittest.TestCase):
    def test_continuation_is_discoverable_at_resume_and_execution(self) -> None:
        for path in (
            "SKILL.md",
            "references/harness-runtime.md",
            "references/execution-contracts.md",
            "references/execution-evidence-contract.md",
        ):
            with self.subTest(path=path):
                content = (ROOT / path).read_text(encoding="utf-8")
                self.assertIn("acceptance-continuation.md", content)
                self.assertIn("can_end_turn=false", content)

    def test_reuse_does_not_forge_new_package_evidence(self) -> None:
        content = (ROOT / "references/acceptance-continuation.md").read_text(encoding="utf-8")
        for required in (
            "源码变更必须新构建",
            "mandatory_regression",
            "source_snapshot",
            "hap_sha256",
            "不能修改旧执行",
            "不合并原子场景",
            "不能代替 Gate 校验",
        ):
            self.assertIn(required, content)

    def test_continuation_keeps_user_pause_and_no_scheduler_boundary(self) -> None:
        content = (ROOT / "references/acceptance-continuation.md").read_text(encoding="utf-8")
        for required in (
            "只有当前请求已完成、用户明确暂停",
            "工具技术错误不能直接推导为需要用户手测",
            "不是后台调度器",
            "不会自行唤醒已经",
            "用户已经给出的有效批准继续使用",
            "delivery_ready",
        ):
            self.assertIn(required, content)

    def test_offline_evaluations_cover_repetition_resume_and_tool_failure(self) -> None:
        content = (ROOT / "references/acceptance-continuation.md").read_text(encoding="utf-8")
        for required in (
            "维护评估场景（离线，不启用设备）",
            "同一包 16 个场景",
            "14 项有效、2 项缺观察",
            "刚修了分页",
            "报告生成报错",
            "先暂停",
            "26 个命令和 12 个阶段",
            "不为每个 case 复制引擎",
        ):
            self.assertIn(required, content)

    def test_visual_modes_are_documented_without_overwriting_metrics(self) -> None:
        for path in (
            "SKILL.md",
            "references/harness-runtime.md",
            "references/ui-spec-and-visual-review.md",
            "references/execution-quality-gates.md",
        ):
            with self.subTest(path=path):
                content = (ROOT / path).read_text(encoding="utf-8")
                for required in (
                    "approved", "accepted_with_differences", "--difference-reason",
                    "human_accepted_differences", "unresolved",
                ):
                    self.assertIn(required, content)
                self.assertRegex(content, r"(?:不能|不)[^\n。]*豁免")

    def test_visual_approval_binds_all_differences_and_real_human_evidence(self) -> None:
        content = (ROOT / "references/ui-spec-and-visual-review.md").read_text(encoding="utf-8")
        for required in (
            "--decision approved` 仍严格要求自动报告 passed",
            "accepted_difference_ids", "comparison_evidence", "--approval-evidence",
            "不能自选子集", "分数和阈值保持不变", "不重复审批",
            "2px 宽 ROI", "不伪造 SSIM 分数",
        ):
            self.assertIn(required, content)

    def test_audited_compatibility_keeps_unknown_versions_and_original_hashes(self) -> None:
        content = (ROOT / "references/single-source.md").read_text(encoding="utf-8")
        for required in (
            "旧四/五模块完整指纹", "整组精确匹配", "未知版本仍判 stale",
            "不改变原始自动", "任何旧收据哈希", "原源码、包、日志和截图哈希",
            "不能用当前哈希替换旧值", "兼容不是跨包复用许可",
        ):
            self.assertIn(required, content)

    def test_no_conflicting_blanket_visual_or_engine_rules_remain(self) -> None:
        paths = [ROOT / "SKILL.md", *sorted((ROOT / "references").glob("*.md"))]
        for path in paths:
            with self.subTest(path=path.name):
                content = path.read_text(encoding="utf-8")
                for obsolete in (
                    "人工不能覆盖自动失败",
                    "人工也不能覆盖自动失败",
                    "只有报告通过且获得持久人工证据后",
                    "构建/视觉的引擎校验码变化会被判为 stale",
                    "旧收据仍因引擎文件变更而 stale",
                ):
                    self.assertNotIn(obsolete, content)


if __name__ == "__main__":
    unittest.main()
