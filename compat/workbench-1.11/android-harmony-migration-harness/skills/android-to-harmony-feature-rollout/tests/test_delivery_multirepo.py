"""Offline synthetic repository tests; no business receipts or Android writes."""
import copy
import json
from pathlib import Path
import unittest
import test_feature_delivery as fixture

H = fixture.H
D = H.contract('delivery')
git = fixture.fixtures.git


class MultiRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture.FeatureDeliveryTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.case = self.fixture.feature()
        self.manifest = self.case.read('manifest')

    def add_repository(self, number):
        root = self.case.root / ('android-extra-' + str(number))
        root.mkdir()
        git(root, 'init')
        git(root, 'config', 'user.name', 'Offline test')
        git(root, 'config', 'user.email', 'fixture@example.invalid')
        p = root / ('Extra' + str(number) + '.java')
        p.write_text('class Extra {}\n')
        git(root, 'add', '.'); git(root, 'commit', '-m', 'base')
        base = git(root, 'rev-parse', 'HEAD')
        p.write_text('class Extra { int change; }\n')
        git(root, 'add', '.'); git(root, 'commit', '-m', 'feature')
        snapshot = H.repo_snapshot(str(root))
        head = snapshot['head']
        mr = copy.deepcopy(self.manifest['delivery_input']['sources'][1])
        mr.update(id='MR-' + str(number), repository=snapshot, base_commit=base,
                  start_commit=base, head_commit=head, reference_commit=head)
        mr['artifact'] = self.fixture.input_file('mr-' + str(number) + '.json',
            json.dumps({'diff_refs': {'base_sha': base, 'head_sha': head, 'start_sha': base}}))
        self.manifest['delivery_input']['sources'].append(mr)
        return mr, p

    def test_three_independent_repositories_compute_own_diffs(self):
        for number in (2, 3):
            mr, source = self.add_repository(number)
            self.assertEqual({source.name}, D.changed_paths(mr, self.manifest, H.delivery_api()))
        self.assertEqual([], D.validate_inputs(self.manifest, H.delivery_api()))
        self.assertEqual([], D.validate_current_repositories(self.manifest, H.delivery_api()))
        capability = H.capabilities_payload()['workflows']['feature_delivery']
        self.assertFalse(capability['same_android_repository'])
        self.assertIsNone(capability['android_repository_limit'])

    def test_legacy_single_repository_inputs_stay_valid(self):
        self.assertEqual([], D.validate_inputs(self.manifest, H.delivery_api()))

    def test_mr_cannot_borrow_commit_from_another_repository(self):
        mr, _ = self.add_repository(2)
        mr['repository'] = self.manifest['android']
        self.assertTrue(D.validate_inputs(self.manifest, H.delivery_api()))

    def test_reference_commit_must_match_its_repository(self):
        mr, _ = self.add_repository(2)
        mr['reference_commit'] = self.manifest['android']['head']
        self.assertTrue(D.validate_inputs(self.manifest, H.delivery_api()))

    def test_additional_dirty_source_blocks_current_run(self):
        _, source = self.add_repository(2)
        source.write_text('changed after baseline\n')
        self.assertEqual([], D.validate_inputs(self.manifest, H.delivery_api()))
        self.assertEqual('android_source_changed', D.validate_current_repositories(self.manifest, H.delivery_api())[0][0])

    def test_duplicate_repository_snapshots_must_agree(self):
        mr, _ = self.add_repository(2)
        other = copy.deepcopy(mr)
        other['id'] = 'MR-duplicate'
        other['repository']['head'] = other['base_commit']
        self.manifest['delivery_input']['sources'].append(other)
        self.assertTrue(D.validate_inputs(self.manifest, H.delivery_api()))

    def test_source_evidence_resolves_outside_primary_root(self):
        mr, source = self.add_repository(2)
        record = {'path': str(source), 'locator': str(source), 'sha256': H.file_sha256(source), 'type': 'android_source'}
        root = D.evidence_root(record, self.manifest)
        self.assertEqual(mr['repository']['root'], root)
        self.assertTrue(H.validate_local_evidence_source(record, 'android_source', root)[0])
        self.assertEqual([], H.contract('review')._record_errors(record, self.manifest, artifact_only=False))

    def test_unregistered_source_is_not_accepted(self):
        with self.assertRaises(ValueError):
            D.evidence_root({'path': str(self.case.root / 'unregistered.java')}, self.manifest)

    def test_gitlab_v3_raw_diff_version_metadata_is_supported(self):
        mr, _ = self.add_repository(2)
        mr['artifact'] = self.fixture.input_file('mr-v3.json', json.dumps({
            'id': 42, 'base_commit_sha': mr['base_commit'],
            'head_commit_sha': mr['head_commit'], 'start_commit_sha': mr['start_commit']}))
        self.assertEqual([], D.validate_inputs(self.manifest, H.delivery_api()))

    def test_gitlab_v3_mismatched_start_is_rejected(self):
        mr, _ = self.add_repository(2)
        mr['artifact'] = self.fixture.input_file('mr-v3-wrong.json', json.dumps({
            'base_commit_sha': mr['base_commit'], 'head_commit_sha': mr['head_commit'],
            'start_commit_sha': mr['head_commit']}))
        self.assertTrue(D.validate_inputs(self.manifest, H.delivery_api()))

    def test_raw_metadata_mismatch_still_fails(self):
        mr, _ = self.add_repository(2)
        mr['start_commit'] = mr['head_commit']
        self.assertTrue(D.validate_inputs(self.manifest, H.delivery_api()))


if __name__ == '__main__':
    unittest.main()
