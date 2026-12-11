import argparse
import contextlib
import io
import unittest
import zipfile
from pathlib import Path
from unittest import mock
import test_migration_harness as fixtures

H = fixtures.HARNESS


class BuildCacheTests(unittest.TestCase):
    def test_external_cache_keeps_source_scope_and_rejects_stale_artifacts(self):
        self.check_output(False)

    def test_cache_can_keep_signed_packages_inside_worktree(self):
        self.check_output(True)

    def check_output(self, in_worktree):
        case = fixtures.MigrationHarnessTests()
        case.setUp()
        try:
            case.reach_scope()
            case.mark_implemented()
            case.mark_wired()
            case.mark_static()
            cache = case.harmony.parent / 'task-build-cache'
            cache.mkdir()
            output = (case.harmony / 'build' if in_worktree else cache) / 'entry.hap'
            output.parent.mkdir(exist_ok=True)
            args = argparse.Namespace(
                run_dir=str(case.run_dir), build_cache_root=str(cache.resolve()),
                artifact=str(output), artifact_copy=str(case.run_dir / 'artifacts/cache.hap'),
                log=str(case.run_dir / 'evidence/cache.log'),
                command=[fixtures.HVIGORW, 'assembleHap', '--mode', 'module', '-p', 'product=default', '-p', 'buildMode=debug'])

            def runner(argv, **kwargs):
                self.assertEqual(kwargs['env']['CI'], 'true')
                self.assertEqual(Path(kwargs['cwd']), case.harmony.resolve())
                self.assertIn('build-cache-dir=' + str(cache.resolve()), argv)
                self.assertIn('--no-daemon', argv)
                with zipfile.ZipFile(output, 'w') as package:
                    package.writestr('module.json', '{"module":{"name":"entry"}}')
                Path(kwargs['log_path']).write_text('BUILD SUCCESSFUL\n')
                return {'status': 'exited', 'exit_code': 0, 'log_sha256': H.file_sha256(Path(kwargs['log_path']))}

            with mock.patch.object(H.contract('runtime'), 'run_process', side_effect=runner), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(H.run_build_run(args), 0)
            build = case.read('verification')['build']
            self.assertEqual(build['runner_receipt']['build_cache_root'], str(cache.resolve()))
            self.assertEqual(H.evaluate(str(case.run_dir)).phase, 'build_passed')
            self.assertTrue(zipfile.is_zipfile(build['artifact_path']))

            verification = case.read('verification')
            verification['build']['runner_receipt']['build_cache_root'] = str(cache / 'other')
            case.write('verification', verification)
            valid, issues = H.validate_build_receipt(verification['build'], build['source_snapshot'], str(case.harmony), str(case.run_dir), 3)
            self.assertFalse(valid)
            self.assertIn('build_cache_invalid', {code for code, message in issues})
            verification['build']['runner_receipt']['build_cache_root'] = str(cache.resolve())
            case.write('verification', verification)

            original_hash = H.file_sha256(output)
            args.log = str(case.run_dir / 'evidence/cache-stale.log')
            def stale_runner(argv, **kwargs):
                Path(kwargs['log_path']).write_text('No new output\n')
                return {'status': 'exited', 'exit_code': 0, 'log_sha256': H.file_sha256(Path(kwargs['log_path']))}
            with mock.patch.object(H.contract('runtime'), 'run_process', side_effect=stale_runner), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(H.run_build_run(args), 4)
            failure = case.read('verification')['build']
            self.assertEqual(failure['status'], 'failed')
            self.assertEqual(failure['exit_code'], 0)
            self.assertIn('did not regenerate', failure['failure_reason'])
            self.assertEqual(failure['evidence']['path'], str(Path(args.log).resolve()))
            self.assertFalse(failure['runner_receipt']['artifact_regenerated'])
            self.assertEqual(H.file_sha256(output), original_hash)

            for invalid in [str(case.harmony), str(case.harmony.parent), 'relative-cache']:
                args.build_cache_root = invalid
                with self.assertRaises(H.HarnessError):
                    H.run_build_run(args)
            args.build_cache_root = str(cache.resolve())
            args.log = str(case.run_dir / 'evidence/cache-outside.log')
            args.artifact = str(case.harmony.parent / 'outside.hap')
            with self.assertRaisesRegex(H.HarnessError, 'declared build output'):
                H.run_build_run(args)
        finally:
            case.tearDown()
            case.doCleanups()
