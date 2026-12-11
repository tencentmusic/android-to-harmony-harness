import json
import os
from pathlib import Path
import runpy
import shutil
import tempfile
import unittest
import test_migration_harness as fixtures

H = fixtures.HARNESS
MOVE = runpy.run_path(str(fixtures.ROOT / 'scripts/relocate_worktree.py'))['relocate']


class WorktreeRelocationTests(unittest.TestCase):
    def test_move_preserves_dirty_snapshot_and_rejects_alias_tampering(self):
        with tempfile.TemporaryDirectory(prefix='relocation-') as temp:
            root = Path(temp).resolve()
            repo, old, new, run = (root / name for name in ['repo', 'old', 'short', 'evidence'])
            repo.mkdir(); run.mkdir()
            fixtures.git(repo, 'init', '-q')
            fixtures.git(repo, 'config', 'user.email', 'test@example.invalid')
            fixtures.git(repo, 'config', 'user.name', 'Test')
            (repo / 'source.txt').write_text('base\n')
            fixtures.git(repo, 'add', '.')
            fixtures.git(repo, 'commit', '-qm', 'base')
            fixtures.git(repo, 'worktree', 'add', '--lock', '-b', 'feature/test', str(old))
            (old / 'source.txt').write_text('dirty\n')
            (old / 'new.txt').write_text('untracked\n')
            before = H.repo_snapshot(str(old), str(run))
            for name in H.ARTIFACTS.values():
                (run / name).write_text(json.dumps({'harmony': {'root': str(old)}, 'artifact_root': str(run)}))
            (run / H.JOURNAL_FILENAME).write_text('')
            try:
                state = MOVE(run, new, shutil.which('node'))
                self.assertEqual(state['status'], 'completed')
                self.assertEqual(H.repo_snapshot(str(new), str(run)), before)
                self.assertEqual(H.repo_snapshot(str(old), str(run)), before)
                self.assertEqual(MOVE(run, new, shutil.which('node')), state)
                (new / 'source.txt').write_text('changed after move\n')
                self.assertFalse(H.snapshot_matches(before, H.repo_snapshot(str(new), str(run))))
                admin = Path(fixtures.git(new, 'rev-parse', '--absolute-git-dir'))
                receipt = admin / 'migration-harness-source-location.json'
                data = json.loads(receipt.read_text())
                data['physical_root'] = str(repo)
                receipt.write_text(json.dumps(data))
                with self.assertRaises(H.HarnessError):
                    H.repo_snapshot(str(new), str(run))
            finally:
                if old.exists() and old.resolve() == new:
                    if os.name == 'nt': os.rmdir(old)
                    else: old.unlink()

    def test_scope_ui_and_static_receipts_survive_real_relocation_without_rewriting(self):
        case = fixtures.MigrationHarnessTests()
        case.setUp()
        new = case.root / 'short-source'
        try:
            branch = fixtures.git(case.harmony, 'branch', '--show-current')
            donor = case.root / 'donor'
            case.harmony.rename(donor)
            fixtures.git(donor, 'branch', '-m', 'relocation-donor')
            fixtures.git(donor, 'worktree', 'add', '--lock', '-b', branch, str(case.harmony))
            case.reach_scope(); case.mark_implemented(); case.mark_wired(); case.mark_static()
            before = {name: H.file_sha256(case.run_dir / name) for name in H.ARTIFACTS.values()}
            original = H.evaluate(str(case.run_dir))
            MOVE(case.run_dir, new.resolve(), shutil.which('node'))
            after = H.evaluate(str(case.run_dir))
            self.assertEqual(after.phase, original.phase)
            self.assertEqual(after.snapshots, original.snapshots)
            self.assertEqual(before, {name: H.file_sha256(case.run_dir / name) for name in before})
        finally:
            if case.harmony.exists() and case.harmony.resolve() == new.resolve():
                if os.name == 'nt': os.rmdir(case.harmony)
                else: case.harmony.unlink()
            case.tearDown()
