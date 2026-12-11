from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
import test_migration_harness as fixture


class UiArtifactBoundaryTests(unittest.TestCase):
    def test_visual_file_record_uses_declared_root_and_keeps_hash_boundary(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            harmony, artifacts = root / 'harmony', root / 'artifacts'
            run = artifacts / 'harness'
            harmony.mkdir()
            run.mkdir(parents=True)
            (artifacts / 'candidates').mkdir()
            source = artifacts / 'candidates' / 'prototype.html'
            source.write_text('approved bytes', encoding='utf-8')
            record = {'path': str(source), 'sha256': fixture.HARNESS.file_sha256(source)}
            validate = fixture.HARNESS.validate_file_record
            self.assertFalse(validate(record, str(harmony), str(run))[0])
            self.assertTrue(validate(record, str(harmony), str(run), artifact_root=str(artifacts))[0])
            source.write_text('changed bytes', encoding='utf-8')
            self.assertIn('hash changed', validate(record, str(harmony), str(run), artifact_root=str(artifacts))[1])
            outside = root / 'other-task.html'
            outside.write_text('approved bytes', encoding='utf-8')
            record['path'] = str(outside)
            self.assertFalse(validate(record, str(harmony), str(run), artifact_root=str(artifacts))[0])

    def test_visual_path_fix_reuses_only_complete_predecessor_fingerprint(self):
        engine = fixture.HARNESS.VISUAL_ARTIFACT_ROOT_PREDECESSOR
        receipt = {'engine_files': engine, 'script_sha256': engine['migration_harness.py']}
        self.assertTrue(fixture.HARNESS.compatible_engine_receipt(receipt))
        changed = {**receipt, 'engine_files': {**engine, 'harness_review.py': '0' * 64}}
        self.assertFalse(fixture.HARNESS.compatible_engine_receipt(changed))

    def test_nested_run_retains_relative_path_resolution(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            harmony, artifacts = root / 'harmony', root / 'artifacts'
            run = artifacts / 'harness'
            harmony.mkdir()
            (run / 'ui').mkdir(parents=True)
            layout = run / 'ui' / 'layout.md'
            layout.write_text('fixture', encoding='utf-8')
            record = fixture.HARNESS.review_artifact_record('layout_spec', 'ui/layout.md',
                str(harmony), str(run), artifact_root=str(artifacts))
            self.assertEqual(record['path'], str(layout.resolve()))

    def test_registered_root_accepts_nested_artifacts_but_not_neighbor_or_symlink_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            harmony = base / "harmony"
            artifacts = base / "artifacts"
            harmony.mkdir()
            (artifacts / "harness").mkdir(parents=True)
            (artifacts / "candidates").mkdir()
            approved = artifacts / "candidates" / "prototype.html"
            approved.write_text("fixture", encoding="utf-8")
            outside = base / "other-task.html"
            outside.write_text("other task", encoding="utf-8")
            resolve = fixture.HARNESS.resolve_review_artifact
            self.assertEqual(resolve(str(approved), str(harmony), str(artifacts)), approved.resolve())
            for candidate in (str(outside), "../other-task.html"):
                with self.assertRaises(fixture.HARNESS.HarnessError):
                    resolve(candidate, str(harmony), str(artifacts))
            link = artifacts / "candidates" / "escaped.html"
            try:
                link.symlink_to(outside)
            except OSError:
                # Windows without Developer Mode cannot create symbolic links.
                return
            with self.assertRaises(fixture.HARNESS.HarnessError):
                resolve(str(link), str(harmony), str(artifacts))


if __name__ == "__main__":
    unittest.main()
