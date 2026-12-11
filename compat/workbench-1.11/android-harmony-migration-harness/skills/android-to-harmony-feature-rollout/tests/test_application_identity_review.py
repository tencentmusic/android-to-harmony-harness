"""Bundle corrections may preserve exact review inputs, never unrelated changes."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import test_migration_harness as fixtures

H = fixtures.HARNESS


class ApplicationReviewTests(unittest.TestCase):
    def test_only_verified_journaled_bundle_correction_reconstructs_original_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            previous = {"application": {"bundle_name": "com.old"}, "harmony_target": "target", "harmony": {"root": "repo"}, "artifact_root": str(root), "goal": "original"}
            current = {**previous, "application": {"bundle_name": "com.current"}}
            original = root / "old.json"
            H.atomic_json_write(original, previous)
            old_hash = H.file_sha256(original)
            receipt = root / "install.json"
            H.atomic_json_write(receipt, {"bundle": "com.old"})
            # The production validator independently checks all install/package hashes.
            api = SimpleNamespace(validate_install=lambda *args: [], _file=lambda *args: receipt, package_bundle=lambda p: "com.current")
            events = [{"status": "started", "operation_id": "fix", "target": "manifest.application", "before_sha256": H.canonical_sha256(previous["application"]), "after_sha256": H.canonical_sha256(current["application"])}, {"status": "committed", "operation_id": "fix"}]
            H.atomic_json_write(root / "verification-report.json", {"install_sessions": [{"reconciled_from": {"path": str(receipt)}, "packages": [{"sha256": "p"}], "build_artifact_sha256": "p"}]})
            with mock.patch.dict(H.application_predecessor_hashes.__globals__, {"contract": lambda name: api, "read_journal": lambda _: events, "discover_bundle_name": lambda *args: "com.current"}):
                self.assertIn(old_hash, H.application_predecessor_hashes(root, current, {}))
                self.assertNotIn(old_hash, H.application_predecessor_hashes(root, {**current, "goal": "different"}, {}))
                self.assertEqual([], H.application_predecessor_hashes(root, {**current, "application": {"bundle_name": "com.current", "target": "other-device"}}, {}))
                events.pop()
                self.assertEqual([], H.application_predecessor_hashes(root, current, {}))
