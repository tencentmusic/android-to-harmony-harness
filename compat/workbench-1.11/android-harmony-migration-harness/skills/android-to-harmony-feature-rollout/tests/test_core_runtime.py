"""Core continuation through public commands, using isolated synthetic evidence."""
import argparse
import contextlib
from concurrent.futures import ThreadPoolExecutor
import io
import json
import unittest
from unittest import mock

import test_migration_harness as fixtures
H=fixtures.HARNESS
R=H.contract('runtime')

class CoreRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.fx=fixtures.MigrationHarnessTests()
        self.fx.setUp();self.addCleanup(self.fx.doCleanups);self.addCleanup(self.fx.tearDown)
        self.fx.reach_scope()
        self.run=self.fx.run_dir

    def cli(self,*tokens):
        args=H.build_parser().parse_args([*tokens,'--run-dir',str(self.run)])
        output=io.StringIO()
        with contextlib.redirect_stdout(output):code=args.handler(args)
        return code,json.loads(output.getvalue())

    def complete(self):
        self.fx.mark_implemented();self.fx.mark_wired();self.fx.mark_build()
        self.fx.mark_device();self.fx.mark_functional()
        self.assertEqual(self.fx.finalize(),0)

    def pending(self):
        H.append_journal_event(self.run,{'operation_id':'uncertain-op','command':'capture-screen','status':'started'})

    def test_wait_is_visible_in_status_resume_verify_without_session_binding(self):
        before=R.ledger_hashes(self.run,H.ARTIFACTS)
        current=H.evaluate(str(self.run))
        current.recovery['continuation'].update(pending_actions=[],can_end_turn=True,scenario_schedule={})
        with mock.patch.object(H,'evaluate',return_value=current):
            self.cli('runtime','--action','wait','--reason','Device offline','--condition','Same target connected')
        for command in ('status','resume','verify'):
            with self.subTest(command=command):
                _,result=self.cli(command,'--json')
                continuation=result['recovery']['continuation']
                self.assertEqual(continuation['status'],'external_block')
                self.assertTrue(continuation['can_end_turn'])
                self.assertEqual(continuation['next_action']['action'],'wait_for_condition')
                self.assertFalse(result['gates']['delivery_ready'])
        self.assertFalse(R.sidecar(self.run,'session.json').exists())
        self.assertEqual(before,R.ledger_hashes(self.run,H.ARTIFACTS))
        self.cli('runtime','--action','resume')
        self.assertEqual(R.run_state(self.run,self.fx.read('manifest'))['status'],'active')
        self.assertNotEqual(H.evaluate(str(self.run)).recovery['continuation']['status'],'external_block')

    def test_wait_requires_condition_without_writing_runtime_state(self):
        with self.assertRaisesRegex(H.HarnessError,'condition'):
            self.cli('runtime','--action','wait','--reason','Unavailable')
        self.assertFalse(R.sidecar(self.run,'state.json').exists())

    def test_old_pause_remains_readable_without_host_binding(self):
        path=R.sidecar(self.run,'session.json')
        old={'run_id':self.fx.read('manifest')['run_id'],'run_dir':str(self.run),'status':'paused',
             'session_id':'historical-session','reason':'User paused'}
        R.write_json(path,old);before=path.read_bytes()
        _,result=self.cli('resume','--json')
        self.assertEqual(result['recovery']['continuation']['status'],'paused')
        self.assertEqual(path.read_bytes(),before)
        self.assertFalse(R.sidecar(self.run,'state.json').exists())

    def test_unresolved_operation_blocks_current_completion_and_new_side_effects(self):
        self.complete();self.pending()
        code,result=self.cli('verify','--json')
        self.assertEqual(code,2);self.assertFalse(result['verified'])
        self.assertEqual(result['recovery']['continuation']['next_action']['action'],'reconcile_pending_operations')
        delegate=mock.Mock(return_value=0)
        args=argparse.Namespace(command='run-build',run_dir=str(self.run),operation_id='new-build',delegate=delegate)
        with self.assertRaisesRegex(H.HarnessError,'Unresolved operations'):
            H.journaled_mutation_run(args)
        delegate.assert_not_called()
        with self.assertRaisesRegex(H.HarnessError,'Unresolved operations'):
            self.cli('finalize','--scope','unused','--requirements','unused','--technical-plan','unused',
                     '--acceptance-report','unused','--prepared-by','fixture','--basis','synthetic')

    def test_own_journaled_finalization_succeeds_but_replay_rechecks_current_facts(self):
        self.complete()
        delegate=mock.Mock(side_effect=lambda args:self.fx.finalize())
        args=argparse.Namespace(command='finalize',run_dir=str(self.run),operation_id='finish',delegate=delegate)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(H.journaled_mutation_run(args),0)
        self.assertEqual(H.read_journal(self.run)[-1]['status'],'committed')
        self.pending();output=io.StringIO()
        with contextlib.redirect_stdout(output):self.assertEqual(H.journaled_mutation_run(args),2)
        self.assertFalse(json.loads(output.getvalue())['verified'])
        self.assertEqual(delegate.call_count,1)

    def test_wait_and_pending_operation_keep_pause_authority(self):
        self.pending()
        self.cli('runtime','--action','pause','--reason','User paused')
        continuation=H.evaluate(str(self.run)).recovery['continuation']
        self.assertTrue(continuation['can_end_turn'])
        self.assertEqual(continuation['next_action']['action'],'respect_user_pause')
        self.assertEqual(continuation['pending_actions'],[])
        self.assertIn('reconcile_pending_operations',[x['action'] for x in continuation['blocked_actions']])

    def test_concurrent_reader_returns_busy_without_reading_partial_ledgers(self):
        with H.locked_run(self.run),ThreadPoolExecutor(max_workers=1) as pool:
            with mock.patch.object(H,'read_json',side_effect=AssertionError('Must not read mixed ledgers')):
                result=pool.submit(H.evaluate,str(self.run)).result(timeout=2)
        self.assertFalse(result.gates['delivery_ready'])
        self.assertEqual(result.recovery['continuation']['next_action']['action'],'inspect_running_operation')

    def test_wrong_run_state_and_corruption_cannot_claim_completion(self):
        self.complete()
        path=R.sidecar(self.run,'state.json')
        for raw in ('{"run_id":"someone-else","status":"active"}', '{"version":'):
            with self.subTest(raw=raw):
                path.parent.mkdir(exist_ok=True);path.write_text(raw)
                code,result=self.cli('verify','--json')
                self.assertEqual(code,2);self.assertFalse(result['verified'])
                self.assertIn('runtime_inspection_failed',[i['code'] for i in result['blockers']])

    def test_legacy_completion_is_revalidated_and_cannot_waive_pending_operation(self):
        self.complete()
        R.write_json(R.sidecar(self.run,'session.json'),{'run_id':self.fx.read('manifest')['run_id'],
            'run_dir':str(self.run),'status':'complete'})
        self.assertEqual(H.evaluate(str(self.run)).phase,'delivery_ready')
        self.pending()
        self.assertNotEqual(H.evaluate(str(self.run)).phase,'delivery_ready')

    def test_abandon_after_inspection_preserves_failure_evidence_and_never_grants_quality(self):
        self.pending();before=R.ledger_hashes(self.run,H.ARTIFACTS)
        report=self.run/'operation-inspection.txt'
        report.write_text('SYNTHETIC: operation stopped before delegate; no device/source change; discard request.')
        args=('runtime','--action','abandon-operation','--operation-id','uncertain-op','--reason','Inspected, discard incomplete attempt',
              '--evidence',str(report),'--reviewed-by','fixture-inspector')
        _,result=self.cli(*args)
        self.assertFalse(result['changes_quality_gates'])
        event=H.read_journal(self.run)[-1]
        self.assertEqual(event['status'],'failed')
        self.assertEqual(event['reconciliation']['evidence']['sha256'],H.file_sha256(report))
        self.assertEqual(before,R.ledger_hashes(self.run,H.ARTIFACTS))
        self.assertFalse(H.evaluate(str(self.run)).gates['delivery_ready'])
        self.assertEqual(H.evaluate(str(self.run)).runtime['pending_operations'],[])
        count=len(H.read_journal(self.run));self.cli(*args)
        self.assertEqual(count,len(H.read_journal(self.run)))

    def test_abandon_without_inspection_is_rejected_and_preserves_pending(self):
        self.pending();before=H.read_journal(self.run)
        with self.assertRaisesRegex(H.HarnessError,'evidence'):
            self.cli('runtime','--action','abandon-operation','--operation-id','uncertain-op','--reason','Missing evidence')
        self.assertEqual(before,H.read_journal(self.run))

if __name__=='__main__':unittest.main()
