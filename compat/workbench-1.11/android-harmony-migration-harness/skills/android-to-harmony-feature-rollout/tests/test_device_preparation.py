"""Target-bound screen timeout preparation with readback and bounded failures."""
import tempfile
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_migration_harness as fixtures

H = fixtures.HARNESS
D, R = H.contract("device"), H.contract("runtime")


class ScreenTimeoutTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        hdc = self.root / "hdc"
        hdc.write_text("SYNTHETIC placeholder; never executed")
        self.device = {"hdc": str(hdc), "target": "test-target"}
        self.manifest = {"run_id": "screen-test", "application": {"target": "test-target"}}
        self.override = 10000
        self.calls = []

    def invoke(self, argv, **kwargs):
        self.calls.append(argv)
        self.assertEqual([self.device["hdc"], "-t", "test-target", "shell"], argv[:4])
        self.assertLessEqual(kwargs["timeout"], 5)
        if "hidumper" in argv:
            output = "ScreenOffTime: Timeout=600000ms  OverrideTimeout=" + str(self.override) + "ms\n"
        else:
            self.assertEqual(["power-shell", "timeout", "-o", "7200000"], argv[4:])
            self.override = 7200000
            output = ""
        return SimpleNamespace(returncode=0, stdout=output, stderr="")

    def prepare(self, operation="prepare", invoke=None, device=None):
        return D.prepare_screen_timeout(R, self.root, self.manifest, device or self.device,
                                        operation, invoke=invoke or self.invoke)

    def test_overrides_two_hours_preserves_original_and_verifies_readback(self):
        result = self.prepare()
        self.assertEqual("verified", result["receipt"]["status"])
        self.assertEqual(10000, result["receipt"]["before"]["override_timeout_ms"])
        self.assertEqual(7200000, result["receipt"]["after"]["override_timeout_ms"])
        self.assertEqual(3, len(self.calls))
        self.assertFalse(result["receipt"]["changes_quality_gates"])
        self.assertTrue(self.prepare()["idempotent"])
        self.assertEqual(3, len(self.calls))

    def test_new_batch_rechecks_without_rewriting_matching_timeout(self):
        self.prepare()
        result = self.prepare("new-batch")
        self.assertEqual("verified", result["receipt"]["status"])
        self.assertEqual(4, len(self.calls))
        self.assertEqual(1, sum("power-shell" in c for c in self.calls))

    def test_absent_override_uses_system_timeout_then_verifies_override(self):
        def without_initial_override(argv, **kwargs):
            if "hidumper" in argv and not self.calls:
                self.calls.append(argv)
                return SimpleNamespace(returncode=0, stdout="ScreenOffTime: Timeout=600000ms\n", stderr="")
            return self.invoke(argv, **kwargs)

        result = self.prepare(invoke=without_initial_override)
        self.assertEqual("verified", result["receipt"]["status"])
        self.assertEqual(600000, result["receipt"]["before"]["timeout_ms"])
        self.assertEqual(-1, result["receipt"]["before"]["override_timeout_ms"])
        self.assertEqual(7200000, result["receipt"]["after"]["override_timeout_ms"])
        self.assertEqual(3, len(self.calls))

    def test_malformed_override_is_not_treated_as_absent(self):
        for index, suffix in enumerate(("OverrideTimeout=unknown", "OverrideTimeout=7200000", "unexpected")):
            with self.subTest(suffix=suffix):
                invoke = mock.Mock(return_value=SimpleNamespace(returncode=0,
                    stdout="ScreenOffTime: Timeout=600000ms " + suffix + "\n", stderr=""))
                result = self.prepare(operation="malformed-" + str(index), invoke=invoke)
                self.assertEqual("warning", result["receipt"]["status"])
                self.assertEqual(1, invoke.call_count)

    def test_success_exit_without_actual_change_is_a_warning(self):
        def ignored_override(argv, **kwargs):
            if "power-shell" in argv:
                return SimpleNamespace(returncode=0, stdout="Permission denied", stderr="")
            return self.invoke(argv, **kwargs)
        result = self.prepare(invoke=ignored_override)
        self.assertEqual("warning", result["receipt"]["status"])
        self.assertIn("not confirmed", result["receipt"]["error"])

    def test_unsupported_readback_preserves_device_and_does_not_retry(self):
        invoke = mock.Mock(return_value=SimpleNamespace(returncode=0, stdout="Unknown service", stderr=""))
        result = self.prepare(invoke=invoke)
        self.assertEqual("warning", result["receipt"]["status"])
        self.assertEqual(1, invoke.call_count)
        self.prepare(invoke=invoke)
        self.assertEqual(1, invoke.call_count)

    def test_timeout_persists_warning_and_returns_without_looping(self):
        invoke = mock.Mock(side_effect=subprocess.TimeoutExpired("hdc", 5))
        result = self.prepare(invoke=invoke)
        self.assertEqual("warning", result["receipt"]["status"])
        self.assertEqual(1, invoke.call_count)
        self.assertEqual("warning", self.prepare()["receipt"]["status"])

    def test_wrong_target_and_operation_reuse_rejected_before_commands(self):
        invoke = mock.Mock()
        with self.assertRaisesRegex(ValueError, "target differs"):
            self.prepare(device={**self.device, "target": "other-device"}, invoke=invoke)
        invoke.assert_not_called()
        self.prepare()
        self.manifest["run_id"] = "other-run"
        with self.assertRaisesRegex(ValueError, "reused"):
            self.prepare(invoke=invoke)
        invoke.assert_not_called()
