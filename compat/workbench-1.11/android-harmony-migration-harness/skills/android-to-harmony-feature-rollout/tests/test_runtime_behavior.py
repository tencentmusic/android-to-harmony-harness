"""Offline behavior tests: real short-lived processes and isolated synthetic ledgers."""
import argparse
import contextlib
import copy
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import unittest
from unittest import mock
import zipfile

import test_migration_harness as fixtures
H = fixtures.HARNESS
R = H.contract('runtime')


class RuntimeBehaviorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='harness-runtime-test-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.run = self.root/'docs/migration-cases/example/harness'
        self.run.mkdir(parents=True)
        for key, filename in H.ARTIFACTS.items():
            H.atomic_json_write(self.run/filename, {'run_id':'fixture-run'} if key=='manifest' else {})




    def test_build_log_is_visible_before_process_finishes_and_timeout_is_bounded(self):
        with ThreadPoolExecutor() as pool:
            future=pool.submit(R.run_process,[sys.executable,'-u','-c','import time; print("started", flush=True); time.sleep(5)'],
                cwd=self.root,log_path=self.root/'build.log',progress_path=self.root/'progress.json',
                timeout_seconds=.6,idle_timeout_seconds=3)
            deadline=time.monotonic()+.4
            while time.monotonic()<deadline and not (self.root/'build.log').exists(): time.sleep(.01)
            while time.monotonic()<deadline and 'started' not in (self.root/'build.log').read_text(): time.sleep(.01)
            self.assertIn('started',(self.root/'build.log').read_text())
            self.assertFalse(future.done())
            result=future.result(timeout=4)
        self.assertEqual(result['status'],'timed_out')
        self.assertEqual(result['exit_code'],124)
        self.assertLess(result['elapsed_seconds'],4)

    def test_idle_timeout_has_distinct_reason_and_preserves_output(self):
        result=R.run_process([sys.executable,'-u','-c','import time; print("ready"); time.sleep(5)'],
            cwd=self.root,log_path=self.root/'idle.log',progress_path=self.root/'idle.json',
            timeout_seconds=3,idle_timeout_seconds=.2)
        self.assertEqual(result['status'],'idle_timeout')
        self.assertIn('ready',(self.root/'idle.log').read_text())

    def test_nonzero_exit_is_not_timeout(self):
        result=R.run_process([sys.executable,'-c','raise SystemExit(7)'],cwd=self.root,
            log_path=self.root/'bad.log',progress_path=self.root/'bad.json',timeout_seconds=2,idle_timeout_seconds=2)
        self.assertEqual((result['status'],result['exit_code']),('exited',7))

    def test_timeout_kills_spawned_child_in_its_own_group(self):
        if os.name!='posix': self.skipTest('POSIX build host')
        marker=self.root/'leaked-child'
        child=f'import time; from pathlib import Path; time.sleep(1); Path({str(marker)!r}).write_text("bad")'
        parent=f'import subprocess,sys,time; subprocess.Popen([sys.executable,"-c",{child!r}]); time.sleep(5)'
        R.run_process([sys.executable,'-c',parent],cwd=self.root,log_path=self.root/'group.log',
            progress_path=self.root/'group.json',timeout_seconds=.2,idle_timeout_seconds=2)
        time.sleep(1.1)
        self.assertFalse(marker.exists())

    def test_quick_status_is_non_authoritative_even_with_completed_checkpoint(self):
        R.checkpoint(self.run,H.ARTIFACTS,H.engine_fingerprint(),{'phase':'delivery_ready'})
        with mock.patch.object(H,'evaluate',side_effect=AssertionError('quick must not evaluate')):
            result=R.quick_status(self.run,H.ARTIFACTS,H.engine_fingerprint())
        self.assertEqual(result['last_verified_phase'],'delivery_ready')
        self.assertFalse(result['authoritative']);self.assertFalse(result['verified'])
        self.assertFalse(result['continuation']['can_end_turn'])
        H.atomic_json_write(self.run/H.ARTIFACTS['evidence'],{'changed':True})
        self.assertEqual(R.quick_status(self.run,H.ARTIFACTS,H.engine_fingerprint())['status'],'checkpoint_missing_or_stale')

    def test_saved_outcome_recovers_without_repeating_delegate(self):
        args=argparse.Namespace(command='finalize',run_dir=str(self.run),operation_id='fixture-op',delegate=mock.Mock(return_value=0))
        args.delegate.side_effect=lambda a: print('original result') or 0
        real_append=H.append_journal_event
        def crash_commit(run,event):
            if event['status']=='committed': raise KeyboardInterrupt('after outcome before journal commit')
            return real_append(run,event)
        with mock.patch.object(H,'append_journal_event',side_effect=crash_commit), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(KeyboardInterrupt): H.journaled_mutation_run(args)
        result=mock.Mock(phase='build_passed',next_actions=['verify'])
        with mock.patch.object(H,'evaluate',return_value=result), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(H.journaled_mutation_run(args),0)
        self.assertEqual(args.delegate.call_count,1)
        self.assertTrue(H.read_journal(self.run)[-1]['recovered'])

    def test_changed_ledger_rejects_saved_outcome(self):
        R.save_outcome(self.run,'a','finalize','request',H.ARTIFACTS,H.engine_fingerprint(),'ok',0)
        H.atomic_json_write(self.run/H.ARTIFACTS['verification'],{'changed':True})
        with self.assertRaisesRegex(ValueError,'no longer matches'):
            R.recover_outcome(self.run,'a','finalize','request',H.ARTIFACTS,H.engine_fingerprint())

    def test_tail_repair_preserves_original_and_validates_prefix(self):
        H.append_journal_event(self.run,{'operation_id':'a','command':'record-evidence','status':'started'})
        path=self.run/H.JOURNAL_FILENAME
        original=path.read_bytes()+b'{"journal_version":1,'
        path.write_bytes(original)
        receipt=R.repair_journal_tail(self.run,H.JOURNAL_FILENAME,H.read_journal)
        self.assertEqual(Path(receipt['backup']).read_bytes(),original)
        self.assertEqual(len(H.read_journal(self.run)),1)

    def test_tail_repair_refuses_corrupt_committed_prefix(self):
        path=self.run/H.JOURNAL_FILENAME
        original=b'{"journal_version":1,"sequence":1}\n{"tail":'
        path.write_bytes(original)
        with self.assertRaises(H.HarnessError): R.repair_journal_tail(self.run,H.JOURNAL_FILENAME,H.read_journal)
        self.assertEqual(path.read_bytes(),original)









    def test_runtime_pause_during_build_lock_is_immediate_without_binding(self):
        args=argparse.Namespace(run_dir=str(self.run),action='pause',reason='User paused',condition=None)
        start=time.monotonic()
        with H.locked_run(self.run),contextlib.redirect_stdout(io.StringIO()):
            H.runtime_run(args)
        self.assertLess(time.monotonic()-start,1)
        self.assertEqual(R.load(R.sidecar(self.run,'state.json'))['status'],'paused')
        self.assertFalse(R.sidecar(self.run,'session.json').exists())


class BuildInputAndDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.fx=fixtures.MigrationHarnessTests()
        self.fx.setUp();self.addCleanup(self.fx.doCleanups);self.addCleanup(self.fx.tearDown)
        self.fx.reach_scope();self.fx.mark_implemented();self.fx.mark_wired();self.fx.mark_static()

    def test_build_input_changes_fail_even_when_compiler_exits_zero(self):
        f=self.fx
        out=f.harmony/'build/new.hap'
        args=argparse.Namespace(run_dir=str(f.run_dir),artifact=str(out),artifact_copy=str(f.run_dir/'artifacts/new.hap'),
            log=str(f.run_dir/'changed-build.log'),command=[fixtures.HVIGORW,'assembleHap','--mode','module','-p','product=default','-p','buildMode=debug'])
        def fake_process(argv,**kwargs):
            out.parent.mkdir(exist_ok=True)
            with zipfile.ZipFile(out,'w') as z:z.writestr('module.json','{}')
            (f.harmony/'entry.ets').write_text((f.harmony/'entry.ets').read_text()+'\n// changed during build\n')
            Path(kwargs['log_path']).write_text('compiler finished\n')
            return {'status':'exited','exit_code':0,'log_sha256':H.file_sha256(Path(kwargs['log_path']))}
        with mock.patch.object(R,'run_process',side_effect=fake_process),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(H.run_build_run(args),4)
        build=f.read('verification')['build']
        self.assertEqual(build['status'],'failed')
        self.assertEqual(build['failure_reason'],'source_changed_during_build')
        self.assertFalse(Path(args.artifact_copy).exists())

    def test_current_engine_cannot_strip_build_input_guard(self):
        f=self.fx;f.mark_build();v=f.read('verification');v['build']['runner_receipt'].pop('runner_version')
        v['build']['runner_receipt'].pop('source_guard');f.write('verification',v)
        result=H.evaluate(str(f.run_dir))
        self.assertIn('build_runner_version',[i['code'] for i in result.blockers+result.delivery_blockers])

    def test_render_preserves_manual_prose_and_is_idempotent(self):
        f=self.fx;target=f.run_dir/'generated-docs';target.mkdir()
        document=target/'鸿蒙技术方案.md'
        document.write_text('# 鸿蒙技术方案\n\n人工方案必须保留。\n', encoding='utf-8')
        args=argparse.Namespace(run_dir=str(f.run_dir),output_dir=str(target))
        before=R.ledger_hashes(f.run_dir,H.ARTIFACTS)
        with contextlib.redirect_stdout(io.StringIO()):H.render_docs_run(args)
        text=document.read_text(encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):H.render_docs_run(args)
        self.assertEqual(text,document.read_text(encoding='utf-8'));self.assertIn('人工方案必须保留。',text)
        self.assertEqual(len(list(target.glob('*.md'))),4)
        self.assertEqual(before,R.ledger_hashes(f.run_dir,H.ARTIFACTS))
        acceptance=(target/'迁移验收用例.md').read_text(encoding='utf-8')
        v=f.read('verification');v['delivery']={'documents':[{'path':'self-reference-should-not-grow'}]};f.write('verification',v)
        with contextlib.redirect_stdout(io.StringIO()):H.render_docs_run(args)
        self.assertEqual(acceptance,(target/'迁移验收用例.md').read_text(encoding='utf-8'))


    def test_visual_preflight_catches_bad_frame_inventory_and_too_narrow_region(self):
        f=self.fx
        f.mark_scope()
        raw=fixtures.visual_regions_payload(['live'])
        state=raw['states']['live']
        parity=f.read('parity')
        wanted=parity['ui_scope']['states'][0]
        self.assertEqual(wanted['id'],'live')
        baseline=f.run_dir/'preflight.png';fixtures.write_test_png(baseline)
        regions=f.run_dir/'preflight.json'
        args=argparse.Namespace(run_dir=str(f.run_dir),visual_regions=str(regions),
            baseline=[f'live={baseline}'],prototype_render=[f'live={baseline}'])
        before=R.ledger_hashes(f.run_dir,H.ARTIFACTS)
        for change,expected in ((None,None),('frame','frame_metadata_mismatch'),('roi','roi_inventory_mismatch'),('width','ssim_window_unmeasurable')):
            payload=copy.deepcopy(raw)
            if change=='frame':payload['states']['live']['frame_metadata']['theme']='light'
            if change=='roi':payload['states']['live']['required_rois'][0]['id']='wrong'
            if change=='width':payload['states']['live']['required_rois'][0]['width']=2
            H.atomic_json_write(regions,payload)
            output=io.StringIO()
            with contextlib.redirect_stdout(output):code=H.visual_preflight_run(args)
            result=json.loads(output.getvalue())
            if expected:
                self.assertEqual(code,2);self.assertIn(expected,[issue['code'] for issue in result['issues']])
            else:self.assertEqual((code,result['status']),(0,'ready'))
            self.assertFalse(result['approval_granted'])
        self.assertEqual(before,R.ledger_hashes(f.run_dir,H.ARTIFACTS))


if __name__=='__main__':unittest.main()
