"""All device interactions are mocked; no installed application is touched."""
import copy
import io
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest import mock
import zipfile

from PIL import Image, ImageDraw


API = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/harness_visual_provenance.py"))


class VisualProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="visual-provenance-offline-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.hdc = self.root / "hdc"
        self.hdc.write_text("mock only\n", encoding="utf-8")
        self.hdc.chmod(0o700)
        self.packages = []
        for name in ("entry.hap", "shared.hsp"):
            path = self.root / name
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("module.json", json.dumps({"name": name}))
            self.packages.append(API["_record"](path))
        self.snapshot = {"root": str(self.root / "source"), "head": "abc123", "branch": "test", "worktree_fingerprint": "source-digest"}
        self.manifest = {"artifact_root": str(self.root), "application": {"bundle_name": "com.example.target"}}
        self.verification = {
            "build": {"status": "passed", "source_snapshot": self.snapshot, "artifact_sha256": self.packages[0]["sha256"]},
            "package_set": {"packages": self.packages}, "install_sessions": [], "captures": [],
        }
        self.foreground = '{"bundleName":"com.example.target","state":"FOREGROUND"}'
        self.install_output = "App install path success\n"
        self.install_exit = 0
        self.image = Image.new("RGB", (160, 120), "white")
        draw = ImageDraw.Draw(self.image)
        draw.rectangle((8, 8, 64, 20), fill="black")
        draw.rectangle((8, 32, 150, 112), fill="#74d9c6", outline="black", width=2)
        draw.rectangle((20, 55, 66, 104), fill="#694de0", outline="black", width=2)
        draw.rectangle((84, 55, 130, 104), fill="#ef658a", outline="black", width=2)
        self.baseline = self.root / "baseline.png"
        self.image.save(self.baseline)
        self.device_calls = []
        patcher = mock.patch.object(subprocess, "run", side_effect=self.device)
        self.mock_run = patcher.start()
        self.addCleanup(patcher.stop)

    def device(self, argv, **kwargs):
        self.device_calls.append(argv)
        self.assertEqual(argv[0], str(self.hdc))
        self.assertFalse(kwargs.get("shell", False))
        output, code = "", 0
        if argv[1:] == ["list", "targets"]:
            output = "device-A\n"
        else:
            self.assertEqual(argv[1:3], ["-t", "device-A"])
            if argv[3] == "install":
                output, code = self.install_output, self.install_exit
            elif argv[3:7] == ["shell", "bm", "dump", "-n"]:
                output = 'bundle information:\n{"name":"com.example.target","versionCode":5}'
            elif argv[3:] == ["shell", "aa", "dump", "-a"]:
                output = self.foreground
            elif argv[3:] == ["shell", "snapshot_display"]:
                output = "capture saved to /data/local/tmp/fresh-screen.png\n"
            elif argv[3:5] == ["file", "recv"]:
                self.image.save(argv[-1], format="PNG")
                output = "File recv finish\n"
            else:
                self.fail(f"Unexpected attempted device operation: {argv}")
        return subprocess.CompletedProcess(argv, code, stdout=output)

    def install(self):
        session = API["install_session"](
            str(self.hdc), "device-A", self.packages, "com.example.target", self.root / "installation",
            source_snapshot=self.snapshot, build_artifact_sha256=self.packages[0]["sha256"],
        )
        self.verification["install_sessions"].append(session)
        return session

    def capture(self):
        session = self.install()
        capture = API["capture_session"](
            str(self.hdc), "device-A", "content", session, self.root / "device.png",
            source_snapshot=self.snapshot, build_artifact_sha256=self.packages[0]["sha256"],
        )
        self.verification["captures"].append(capture)
        return capture

    def issues(self, record):
        return API["validate_capture"](record, "content", self.manifest, self.verification, self.snapshot)

    def rewrite_receipt(self, entry):
        path = Path(entry["receipt"]["path"])
        path.write_text(json.dumps({k: v for k, v in entry.items() if k != "receipt"}), encoding="utf-8")
        entry["receipt"] = API["_record"](path)

    def contract(self):
        components = [
            {"id": "title", "bounds": {"x": 4, "y": 4, "width": 64, "height": 21},
             "critical": True, "source_locator": "renderer.java#bindTitle", "assertions": [{"id": "title-pixels", "kind": "pixel_match"}]},
            {"id": "cards", "bounds": {"x": 4, "y": 28, "width": 152, "height": 88},
             "critical": True, "source_locator": "renderer.java#bindCards", "assertions": [{"id": "cards-edges", "kind": "edge_match"}, {"id": "cards-pixels", "kind": "pixel_match"}]},
        ]
        rois = [{"id": c["id"] + "-roi", "component_id": c["id"], "assertion_ids": [a["id"] for a in c["assertions"]], **c["bounds"]} for c in components]
        return {"viewport": {"width": 160, "height": 120}, "required_rois": rois, "masks": []}, {"id": "content", "components": components}

    def test_reconcile_wrong_bundle_preserves_successful_install_without_reinstall(self):
        with zipfile.ZipFile(self.packages[0]["path"], "w") as archive:
            archive.writestr("module.json", json.dumps({"app": {"bundleName": "com.example.target"}}))
        self.packages[0] = API["_record"](self.packages[0]["path"])
        self.verification["build"]["artifact_sha256"] = self.packages[0]["sha256"]
        session = API["install_session"](self.hdc, "device-A", self.packages, "com.example.wrong", self.root / "failed",
            source_snapshot=self.snapshot, build_artifact_sha256=self.packages[0]["sha256"])
        self.assertEqual("failed", session["status"])
        original = Path(session["receipt"]["path"]).read_bytes()
        count = sum(c[3:4] == ["install"] for c in self.device_calls)
        recovered = API["reconcile_install"](session, self.manifest, self.verification, self.snapshot, self.root / "rechecked")
        self.assertEqual("passed", recovered["status"])
        self.assertEqual([], API["validate_install"](recovered, self.manifest, self.verification, self.snapshot))
        self.assertEqual(count, sum(c[3:4] == ["install"] for c in self.device_calls))
        self.assertEqual(original, Path(session["receipt"]["path"]).read_bytes())
        self.manifest["application"]["bundle_name"] = "com.example.other"
        with self.assertRaisesRegex(ValueError, "package"):
            API["reconcile_install"](session, self.manifest, self.verification, self.snapshot, self.root / "wrong")

    def test_reconcile_cannot_relabel_failed_install_as_success(self):
        session = self.install()
        session["commands"]["install"]["exit_code"] = 1
        self.rewrite_receipt(session)
        with self.assertRaises(ValueError):
            API["reconcile_install"](session, self.manifest, self.verification, self.snapshot, self.root / "wrong")

    def test_install_and_capture_producers_create_verifiable_chain(self):
        capture = self.capture()
        self.assertEqual(self.issues(capture["image"]), [])
        self.assertEqual(len(self.device_calls), 7)
        self.assertEqual(self.device_calls[1], [str(self.hdc), "-t", "device-A", "install", "-r", *[p["path"] for p in self.packages]])
        self.assertEqual(self.verification["install_sessions"][0]["status"], "passed")
        self.assertTrue(Path(capture["receipt"]["path"]).is_file())

    def test_unregistered_old_image_cannot_receive_current_build_metadata(self):
        self.capture()
        record = {**API["_record"](self.baseline), "build_artifact_sha256": self.packages[0]["sha256"], "source_snapshot": self.snapshot}
        self.assertEqual(self.issues(record)[0][0], "visual_capture_unregistered")

    def test_changing_only_ledger_metadata_breaks_capture_receipt(self):
        capture = self.capture()
        capture["source_snapshot"] = {**self.snapshot, "head": "different"}
        self.assertEqual(self.issues(capture["image"])[0][0], "visual_receipt_mismatch")

    def test_old_install_cannot_validate_current_source(self):
        capture = self.capture()
        self.snapshot = {**self.snapshot, "head": "new"}
        self.assertEqual(self.issues(capture["image"])[0][0], "visual_install_snapshot_stale")

    def test_wrong_app_cannot_pass_even_when_install_and_foreground_agree(self):
        capture = self.capture()
        self.manifest["application"]["bundle_name"] = "com.example.intended"
        self.assertEqual(self.issues(capture["image"])[0][0], "visual_install_application_mismatch")

    def test_public_install_validation_is_read_only(self):
        session = self.install()
        count = len(self.device_calls)
        before = copy.deepcopy(session)
        self.assertEqual(API["validate_install"](session, self.manifest, self.verification, self.snapshot), [])
        self.assertEqual(len(self.device_calls), count)
        self.assertEqual(session, before)
        self.verification["build"]["status"] = "failed"
        self.assertEqual(API["validate_install"](session, self.manifest, self.verification, self.snapshot)[0][0], "visual_install_build_unverified")

    def test_current_hap_does_not_excuse_missing_hsp_from_installation(self):
        capture = self.capture()
        other = self.root / "extra.hsp"
        with zipfile.ZipFile(other, "w") as archive:
            archive.writestr("module.json", "extra")
        self.verification["package_set"]["packages"] = self.packages + [API["_record"](other)]
        self.assertEqual(self.issues(capture["image"])[0][0], "visual_install_package_set_mismatch")

    def test_failed_install_is_recorded_and_does_not_query_bundle(self):
        self.install_exit = 1
        self.install_output = "install failed\n"
        session = self.install()
        self.assertEqual(session["status"], "failed")
        self.assertEqual(len(self.device_calls), 2)
        self.assertTrue(Path(session["receipt"]["path"]).is_file())

    def test_exit_zero_with_failure_text_is_not_successful_installation(self):
        self.install_output = "error: install failed\n"
        self.assertEqual(self.install()["status"], "failed")

    def test_claimed_session_kind_without_commands_is_rejected(self):
        capture = self.capture()
        session = self.verification["install_sessions"][0]
        session["commands"] = {}
        session["kind"] = "device_observed"
        self.rewrite_receipt(session)
        self.assertEqual(self.issues(capture["image"])[0][0], "visual_command_mismatch")

    def test_bundle_in_background_is_not_foreground_evidence(self):
        self.foreground = '[{"bundleName":"com.example.target","state":"BACKGROUND"},{"bundleName":"com.other.app","state":"FOREGROUND"}]'
        with self.assertRaisesRegex(ValueError, "foreground"):
            self.capture()
        self.assertFalse((self.root / "device.png").exists())

    def test_unrecognized_foreground_dump_fails_closed(self):
        self.foreground = "com.example.target is installed\n"
        with self.assertRaisesRegex(ValueError, "foreground"):
            self.capture()

    def test_plain_foreground_parser_requires_same_bundle_state_block(self):
        parse = API["_foreground_observed"]
        self.assertTrue(parse("bundle name [com.example.target]\nstate [FOREGROUND]", "com.example.target"))
        self.assertFalse(parse("bundle name [com.example.target]\nstate [BACKGROUND]\nbundle name [com.other.app]\nstate [FOREGROUND]", "com.example.target"))

    def test_recorded_command_cannot_switch_target(self):
        capture = self.capture()
        capture["commands"]["recv"]["argv"][2] = "another-device"
        self.rewrite_receipt(capture)
        self.assertEqual(self.issues(capture["image"])[0][0], "visual_command_mismatch")

    def test_raw_image_hash_changes_are_detected(self):
        capture = self.capture()
        Image.new("RGB", self.image.size, "black").save(capture["image"]["path"])
        self.assertEqual(self.issues(capture["image"])[0][0], "visual_file_hash_mismatch")

    def test_capture_cannot_predate_current_installation(self):
        capture = self.capture()
        capture["commands"]["foreground_before"]["started_at"] = "2000-01-01T00:00:00+00:00"
        capture["commands"]["foreground_before"]["completed_at"] = "2000-01-01T00:00:01+00:00"
        self.rewrite_receipt(capture)
        self.assertEqual(self.issues(capture["image"])[0][0], "visual_capture_predates_install")

    def test_approved_crop_resize_recomputes_exact_output(self):
        capture = self.capture()
        operations = [{"op": "crop", "x": 0, "y": 0, "width": 160, "height": 100},
                      {"op": "resize", "width": 80, "height": 50, "resample": "lanczos"}]
        derived = API["derive_image"](capture, operations, self.root / "derived.png")
        self.assertEqual(self.issues(derived), [])
        self.assertEqual(derived["provenance"]["capture_id"], capture["id"])

    def test_replacing_derived_pixels_and_rehashing_still_fails(self):
        capture = self.capture()
        derived = API["derive_image"](capture, [{"op": "resize", "width": 80, "height": 60, "resample": "nearest"}], self.root / "derived.png")
        Image.new("RGB", (80, 60), "black").save(derived["path"])
        derived.update(API["_record"](derived["path"]))
        self.assertEqual(self.issues(derived)[0][0], "visual_transform_output_mismatch")

    def test_arbitrary_image_edit_is_outside_transform_allowlist(self):
        capture = self.capture()
        with self.assertRaisesRegex(ValueError, "Only crop and resize"):
            API["derive_image"](capture, [{"op": "paint", "color": "white"}], self.root / "derived.png")

    def test_existing_capture_path_is_not_overwritten(self):
        session = self.install()
        previous = self.baseline.read_bytes()
        calls = len(self.device_calls)
        with self.assertRaisesRegex(ValueError, "must be new"):
            API["capture_session"](str(self.hdc), "device-A", "content", session, self.baseline,
                                   source_snapshot=self.snapshot, build_artifact_sha256=self.packages[0]["sha256"])
        self.assertEqual(self.baseline.read_bytes(), previous)
        self.assertEqual(len(self.device_calls), calls)

    def test_component_contract_and_identical_image_pass(self):
        regions, state = self.contract()
        self.assertEqual(API["validate_components"](regions, state, self.baseline), [])
        result = API["compare_components"](regions, state, self.baseline, self.baseline)
        self.assertEqual(result["status"], "passed")
        self.assertEqual(len(result["checks"]), 3)
        self.assertTrue(result["limitations"])

    def test_tiny_background_strip_cannot_claim_card_component(self):
        regions, state = self.contract()
        regions["required_rois"][1].update(x=1, y=1, width=12, height=9)
        issues = API["validate_components"](regions, state, self.baseline)
        self.assertEqual(issues[0][0], "visual_component_coverage_insufficient")

    def test_distinct_card_and_grid_labels_cannot_reuse_same_geometry(self):
        regions, state = self.contract()
        grid = copy.deepcopy(state["components"][1])
        grid["id"] = "grid"
        state["components"].append(grid)
        roi = copy.deepcopy(regions["required_rois"][1])
        roi.update(id="grid-roi", component_id="grid")
        regions["required_rois"].append(roi)
        self.assertEqual(API["validate_components"](regions, state, self.baseline)[0][0], "visual_duplicate_component_roi")

    def test_required_component_masking_fails(self):
        regions, state = self.contract()
        regions["masks"] = [{"x": 8, "y": 8, "width": 12, "height": 8}]
        self.assertEqual(API["validate_components"](regions, state, self.baseline)[0][0], "visual_component_masked")

    def test_background_only_component_is_not_a_semantic_title_check(self):
        regions, state = self.contract()
        state["components"][0]["bounds"] = {"x": 80, "y": 4, "width": 64, "height": 21}
        regions["required_rois"][0].update(state["components"][0]["bounds"])
        self.assertEqual(API["validate_components"](regions, state, self.baseline)[0][0], "visual_component_background_only")

    def test_missing_critical_component_assertion_fails(self):
        regions, state = self.contract()
        regions["required_rois"].pop(0)
        self.assertEqual(API["validate_components"](regions, state, self.baseline)[0][0], "visual_component_uncovered")

    def test_deleted_title_is_detected_from_pixels_even_with_self_reported_pass(self):
        regions, state = self.contract()
        state["components"][0]["assertions"][0]["status"] = "passed"
        mutated = self.image.copy()
        ImageDraw.Draw(mutated).rectangle((8, 8, 64, 20), fill="white")
        path = self.root / "missing-title.png"
        mutated.save(path)
        result = API["compare_components"](regions, state, self.baseline, path)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["checks"][0]["status"], "failed")

    def test_removed_subimage_and_added_titlebar_are_detected(self):
        regions, state = self.contract()
        for name in ("removed-subimage", "added-titlebar"):
            with self.subTest(name=name):
                mutated = self.image.copy()
                draw = ImageDraw.Draw(mutated)
                if name == "removed-subimage":
                    draw.rectangle((84, 55, 130, 104), fill="#74d9c6")
                else:
                    draw.rectangle((8, 85, 150, 112), fill="black")
                path = self.root / (name + ".png")
                mutated.save(path)
                result = API["compare_components"](regions, state, self.baseline, path)
                self.assertEqual(result["status"], "failed")

    def test_unknown_semantic_assertion_stays_unresolved(self):
        regions, state = self.contract()
        state["components"][0]["assertions"][0].update(kind="text_meaning", status="passed", actual="correct")
        result = API["compare_components"](regions, state, self.baseline, self.baseline)
        self.assertEqual(result["status"], "unresolved")
        self.assertEqual(result["checks"][0]["status"], "unresolved")


if __name__ == "__main__":
    unittest.main()
