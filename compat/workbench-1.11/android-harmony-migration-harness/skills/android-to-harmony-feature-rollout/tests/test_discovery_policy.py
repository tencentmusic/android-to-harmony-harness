"""Discovery policy routing/guardrails; behavioral cases are evaluated separately."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class DiscoveryPolicyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        cls.runtime = (ROOT / "references/harness-runtime.md").read_text(encoding="utf-8")
        cls.policy = (ROOT / "references/evidence-first-discovery.md").read_text(encoding="utf-8")

    def test_policy_is_routed_without_new_cli(self):
        self.assertIn("references/evidence-first-discovery.md", self.skill)
        self.assertIn("references/fxwiki-integration.md", self.skill)
        self.assertIn("evidence-first-discovery.md", self.runtime)
        self.assertIn("fxwiki-integration.md", self.runtime)
        for name in ("discover-android", "prepare-confirmation"):
            self.assertNotIn(name, self.skill + self.runtime + self.policy)

    def test_existing_input_and_start_contract_are_preserved(self):
        for text in ("用户提供信息", "必填项", "Harness 启动合同", "收到用户提供"):
            self.assertIn(text, self.policy)

    def test_agent_investigates_before_escalation(self):
        for text in ("入口与调用链", "资源与渲染链", "状态与开关", "矛盾与反证", "本地 HEAD"):
            self.assertIn(text, self.policy)
        self.assertIn("不直接请用户找类名", self.policy)
        self.assertIn("没有命中", self.policy)

    def test_current_task_review_distinguishes_visual_evidence(self):
        for text in ("当前任务", "已确认事实", "证据与效果", "仍需人工决策", "建议与下一步",
                     "源码推导原型，非真机截图", "版本未核对"):
            self.assertIn(text, self.policy)

    def test_confirmation_cannot_automatically_advance(self):
        for text in ("人工明确审核", "不写业务代码", "不调用转换执行器", "不是批准依据",
                     "不重复询问", "受影响的审核项", "不新增独立 Harness Gate",
                     "不在 Scope 前强制增加一轮审批", "不再重复询问",
                     "后续 UI 原型或实现视觉审批不能提前批准"):
            self.assertIn(text, self.policy)


if __name__ == "__main__":
    unittest.main()
