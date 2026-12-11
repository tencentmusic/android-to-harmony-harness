"""Missing scope fields must be actionable, never a silent phase shortfall."""
import unittest
import test_migration_harness as fixtures


class ScopeDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.MigrationHarnessTests()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)

    def test_missing_scope_text_has_field_specific_blockers(self):
        case = self.case
        case.mark_context()
        case.mark_evidence()
        case.mark_scope()
        parity = case.read("parity")
        item = parity["items"][0]
        item["description"] = item["behavior"]
        for key in ("behavior", "android_behavior", "harmony_current"):
            item.pop(key)
        case.write("parity", parity)
        result = fixtures.HARNESS.evaluate(str(case.run_dir))
        issues = [i for i in result.blockers if i["code"] == "parity_required_field_missing"]
        self.assertEqual(3, len(issues))
        for key in ("behavior", "android_behavior", "harmony_current"):
            self.assertTrue(any(key in i["message"] and item["id"] in i["message"] for i in issues))
        self.assertLess(fixtures.HARNESS.PHASES.index(result.phase), fixtures.HARNESS.PHASES.index("scope_approved"))


if __name__ == "__main__":
    unittest.main()
