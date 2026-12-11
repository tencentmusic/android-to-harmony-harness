"""Optional visual output cannot create a new acceptance or recovery dependency."""
import argparse
import contextlib
import copy
import io
import json
import runpy
import shutil
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image
import test_migration_harness as fixtures

H = fixtures.HARNESS
RENDERER_PATH = fixtures.ROOT / "scripts" / "harness_visual_report.py"
R = runpy.run_path(str(RENDERER_PATH))


class VisualReportTests(unittest.TestCase):
    def setUp(self):
        self.c = fixtures.MigrationHarnessTests()
        self.c.setUp()
        self.addCleanup(self.c.tearDown)
        self.c.mark_context(); self.c.mark_evidence(); self.c.mark_scope(); self.c.mark_ui_approved()
        self.c.mark_implemented(); self.c.mark_wired(); self.c.mark_build(); self.c.mark_device()
        self.capture = self.c.run_dir / "evidence" / "report-capture.png"
        self.c.register_capture_fixture(self.capture)
        self.report = self.c.run_dir / "evidence" / "visual.json"

    def compare(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = H.compare_visual_run(argparse.Namespace(
                run_dir=str(self.c.run_dir), state_id="live", harmony_capture=str(self.capture),
                comparison_report=str(self.report)))
        self.assertEqual(0, code)
        return json.loads(output.getvalue())

    def test_report_uses_current_inputs_and_can_be_deleted_without_reopening_gates(self):
        result = self.compare()
        self.assertEqual("passed", result["automatic_status"])
        artifacts = result["visual_artifacts"]
        self.assertEqual("generated", artifacts["status"])
        metadata = H.read_json(Path(artifacts["metadata"]))
        report = H.read_json(self.report)
        self.assertEqual(report["inputs"], metadata["inputs"])
        self.assertEqual(H.file_sha256(self.report), metadata["comparison_report_sha256"])
        self.assertEqual(2, len(metadata["pairs"]))
        for pair in metadata["pairs"]:
            for key in ("heatmap", "comparison", "reference"):
                with Image.open(Path(artifacts["directory"]) / pair[key]) as image:
                    image.verify()
        approval = self.c.evidence_file("visual-approval.txt", "Human approved current comparison")
        with contextlib.redirect_stdout(io.StringIO()):
            H.review_visual_run(argparse.Namespace(
                run_dir=str(self.c.run_dir), state_id="live", decision="approved", reviewer="Human",
                basis="Reviewed current screenshots", approval_reference="USER-REPORT-TEST",
                approval_evidence=approval["path"], comparison_report=str(self.report), difference_reason=""))
        before = H.evaluate(str(self.c.run_dir))
        ledger = self.c.read("verification")
        self.assertTrue(before.gates["visual_parity_passed"])
        shutil.rmtree(artifacts["directory"])
        with mock.patch.object(H, "optional_visual_artifacts", side_effect=AssertionError("must not render on evaluation")):
            after = H.evaluate(str(self.c.run_dir))
        self.assertEqual(before.gates, after.gates)
        self.assertEqual(before.recovery, after.recovery)
        self.assertEqual(ledger, self.c.read("verification"))

    def test_renderer_errors_leave_same_comparison_phase_and_continuation(self):
        success = self.compare()
        report_before = H.read_json(self.report)
        before = H.evaluate(str(self.c.run_dir))
        device_before = self.c.read("verification")["device"]
        original_loader = H.runpy.run_path
        for error in (OSError("disk full"), ImportError("renderer unavailable"), RuntimeError("render failed")):
            with self.subTest(error=type(error).__name__):
                self.report = self.report.with_name(type(error).__name__ + ".json")
                def load(path, *args, **kwargs):
                    if Path(path) == RENDERER_PATH:
                        if isinstance(error, ImportError):
                            raise error
                        return {"write_report": mock.Mock(side_effect=error)}
                    return original_loader(path, *args, **kwargs)
                with mock.patch.object(H.runpy, "run_path", side_effect=load):
                    result = self.compare()
                self.assertEqual("unavailable", result["visual_artifacts"]["status"])
                self.assertIn(str(error), result["visual_artifacts"]["warning"])
                for key in ("automatic_status", "phase", "workflow_status", "next"):
                    self.assertEqual(success[key], result[key])
                report_after = H.read_json(self.report)
                report_before.pop("generated_at", None); report_after.pop("generated_at", None)
                self.assertEqual(report_before, report_after)
                after = H.evaluate(str(self.c.run_dir))
                self.assertEqual(before.gates, after.gates)
                self.assertEqual(before.recovery, after.recovery)
                self.assertEqual(device_before, self.c.read("verification")["device"])

    def test_previous_engine_receipts_keep_valid_metrics_without_rewriting_history(self):
        self.compare()
        report = H.read_json(self.report)
        current = copy.deepcopy(report)
        old = H.VISUAL_REPORT_PREDECESSOR
        report["tool"].update(engine_files=old, script_sha256=old["migration_harness.py"])
        H.atomic_json_write(self.report, report)
        original = self.report.read_bytes()
        self.assertEqual(report, H.read_visual_comparison_report(self.report, current))
        verification = self.c.read("verification")
        verification["build"]["runner_receipt"].update(engine_files=old, script_sha256=old["migration_harness.py"])
        self.c.write("verification", verification)
        self.assertTrue(H.evaluate(str(self.c.run_dir)).gates["build_passed"])
        self.assertEqual(original, self.report.read_bytes())

    def test_typed_reference_without_prototype_and_failed_roi_are_rendered(self):
        self.capture = self.capture.with_name("different-capture.png")
        self.c.register_capture_fixture(self.capture, color=(10, 40, 90))
        self.compare()
        report = H.read_json(self.report)
        state = self.c.read("verification")["visual"]["states"][0]
        region = self.c.read("parity")["ui_review"]["visual_regions"]["states"]["live"]
        report["state_id"] = "live <script>bad()</script>"
        report["comparisons"] = [report["comparisons"][0]]
        report["comparisons"][0]["pair"] = "reference_to_harmony"
        H.atomic_json_write(self.report, report)
        sources = {"reference": state["android_baseline"], "harmony": state["harmony_device_capture"]}
        result = R["write_report"](report_path=self.report, report=report, sources=sources, region_state=region)
        document = Path(result["index"]).read_text(encoding="utf-8")
        self.assertIn("reference_to_harmony: failed", document)
        self.assertIn("&lt;script&gt;", document)
        self.assertNotIn("<script>", document)
        self.assertEqual(1, len(H.read_json(Path(result["metadata"]))["pairs"]))
        sources["harmony"] = {**sources["harmony"], "sha256": "0" * 64}
        with self.assertRaisesRegex(ValueError, "input changed"):
            R["write_report"](report_path=self.report, report=report, sources=sources, region_state=region)

    def test_heatmap_masks_dynamic_pixels_and_localizes_unmasked_difference(self):
        reference = Image.new("RGB", (20, 20), (100, 100, 100))
        candidate = reference.copy()
        candidate.putpixel((1, 1), (255, 255, 255))
        candidate.putpixel((15, 15), (255, 255, 255))
        heatmap = R["make_heatmap"](reference, candidate, [{"x": 0, "y": 0, "width": 5, "height": 5}])
        self.assertEqual((160, 160, 160), heatmap.getpixel((1, 1)))
        self.assertEqual((100, 100, 100), heatmap.getpixel((10, 10)))
        red, green, blue = heatmap.getpixel((15, 15))
        self.assertGreater(red, green)
        self.assertEqual(green, blue)


if __name__ == "__main__":
    unittest.main()
