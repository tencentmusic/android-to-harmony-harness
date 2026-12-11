import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_migration_harness as fixtures

H = fixtures.HARNESS


class BaselineEvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='baseline-evidence-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.git('init')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'core.autocrlf', 'false')
        self.file = self.root / 'app' / 'Card.ets'
        self.file.parent.mkdir()
        self.original = b'one\ntwo\nthree\n'
        self.file.write_bytes(self.original)
        self.git('add', '.')
        self.git('commit', '-m', 'baseline')
        self.commit = self.git('rev-parse', 'HEAD')

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.root), *args], stderr=subprocess.PIPE).decode().strip()

    def source(self, crlf=True):
        return {'type': 'harmony_source', 'path': str(self.file), 'locator': str(self.file) + ':2-3',
                'sha256': hashlib.sha256(self.original.replace(b'\n', b'\r\n') if crlf else self.original).hexdigest()}

    def check(self, source, root=None, baseline=None):
        return H.validate_local_evidence_source(source, source['type'], str(root or self.root), baseline or self.commit)

    def test_edited_crlf_checkout_keeps_approved_baseline(self):
        self.file.write_bytes(b'changed\r\ntwo\r\nthree\r\n')
        self.assertEqual(self.check(self.source()), (True, ''))

    def test_shortened_or_deleted_working_file_uses_historical_lines(self):
        self.file.write_bytes(b'short\n')
        self.assertEqual(self.check(self.source(False)), (True, ''))
        self.file.unlink()
        self.assertEqual(self.check(self.source()), (True, ''))

    def test_source_root_can_be_git_subdirectory(self):
        self.file.write_bytes(b'short\n')
        source = self.source()
        source.update(path='Card.ets', locator='Card.ets:2-3')
        self.assertEqual(self.check(source, self.file.parent), (True, ''))

    def test_rejects_forged_hash_range_path_and_unpinned_changes(self):
        self.file.write_bytes(b'changed\n')
        source = self.source()
        for patch in [{'sha256': '0' * 64}, {'locator': str(self.file) + ':8'},
                      {'path': '../outside.ets'}, {'locator': 'app/Other.ets:1'}]:
            with self.subTest(patch=patch):
                self.assertFalse(self.check({**source, **patch})[0])
        self.assertFalse(H.validate_local_evidence_source(source, 'harmony_source', str(self.root))[0])
        self.assertFalse(self.check({**source, 'type': 'android_source'})[0])

    def test_matching_current_hash_does_not_bypass_range_check(self):
        source = self.source(False)
        source['locator'] = str(self.file) + ':10'
        self.assertFalse(self.check(source)[0])

    def test_real_scope_ui_gates_survive_editing_reviewed_crlf_file(self):
        c = fixtures.MigrationHarnessTests()
        c.setUp()
        self.addCleanup(c.tearDown)
        c.mark_context()
        c.mark_evidence()
        target = c.harmony / 'BaselineCard.ets'
        target.write_bytes(b'card\nstatic\n')
        H.run_git(c.harmony, 'add', 'BaselineCard.ets')
        H.run_git(c.harmony, 'commit', '-m', 'synthetic baseline card')
        H.run_git(c.harmony, 'config', 'core.autocrlf', 'true')
        target.write_bytes(b'card\r\nstatic\r\n')
        manifest = c.read('manifest')
        manifest['harmony'] = H.repo_snapshot(str(c.harmony), manifest['artifact_root'])
        manifest['comparison_base'] = manifest['harmony']['head']
        manifest['comparison_base_commit'] = manifest['harmony']['head']
        c.write('manifest', manifest)
        evidence = c.read('evidence')
        evidence['items'].append({'id': 'E-HARMONY-BASELINE', 'claim': 'Synthetic static card before coding', 'confidence': 'confirmed', 'critical': True,
            'sources': [{'type': 'harmony_source', 'path': str(target), 'locator': str(target) + ':1-2', 'sha256': H.file_sha256(target)}]})
        c.write('evidence', evidence)
        c.mark_scope()
        c.mark_ui_approved()
        before = c.read('parity')['scope_approval']
        target.write_bytes(b'video implementation\r\n')
        result = H.evaluate(str(c.run_dir))
        self.assertTrue(result.gates['scope_approved'], result.blockers)
        self.assertTrue(result.gates['ui_prototype_approved'], result.blockers)
        self.assertEqual(c.read('parity')['scope_approval'], before)
        self.assertFalse(result.gates['implemented'])


if __name__ == '__main__':
    unittest.main()
