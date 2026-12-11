"""Human acceptance retains failed metrics and never waives source/evidence checks."""
import argparse
import contextlib
import copy
import io
import json
import subprocess
from pathlib import Path
import unittest
from unittest import mock

import test_migration_harness as fixtures
H = fixtures.HARNESS

class VisualAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.c = fixtures.MigrationHarnessTests(); self.c.setUp()
        self.addCleanup(self.c.tearDown)
        self.c.mark_context(); self.c.mark_evidence(); self.c.mark_scope(); self.c.mark_ui_approved()
        self.c.mark_implemented(); self.c.mark_wired()
        self.c.mark_build(); self.c.mark_device()

    def comparison(self):
        capture=self.c.run_dir/'evidence/different.png'
        self.c.register_capture_fixture(capture, color=(10,40,90))
        report=self.c.run_dir/'evidence/different.json'
        with contextlib.redirect_stdout(io.StringIO()):
            H.compare_visual_run(argparse.Namespace(run_dir=str(self.c.run_dir),state_id='live',harmony_capture=str(capture),comparison_report=str(report)))
        self.assertEqual('failed', H.read_json(report)['status'])
        return report

    def args(self, report, decision='accepted_with_differences', reason='Human accepts shown dynamic imagery and platform rendering'):
        approval=self.c.evidence_file('real-human-acceptance.txt', 'User: I reviewed these current screenshots; visual is OK.\n')
        return argparse.Namespace(run_dir=str(self.c.run_dir),state_id='live',decision=decision,reviewer='Human Reviewer',basis='Presented Android/prototype/current device comparison',approval_reference='User message after shown report',approval_evidence=approval['path'],comparison_report=str(report),difference_reason=reason)

    def approve(self, report):
        with contextlib.redirect_stdout(io.StringIO()): H.review_visual_run(self.args(report))

    def test_comparison_before_all_device_cases_preserves_approval_gates(self):
        verification = self.c.read('verification')
        verification['device']['status'] = 'not_run'
        verification['device']['cases'] = []
        self.c.write('verification', verification)
        report = self.comparison()
        result = H.evaluate(str(self.c.run_dir))
        self.assertTrue(result.gates['build_passed'])
        for gate in ['device_smoke_passed', 'visual_parity_passed', 'functional_parity_passed', 'delivery_ready']:
            self.assertFalse(result.gates[gate], gate)
        self.assertEqual(verification['device'], self.c.read('verification')['device'])
        retained = self.c.read('verification')
        capture = retained['visual']['states'][0]['harmony_device_capture']
        issues = H.validate_capture_environment(capture, 'live', self.c.read('manifest'),
                                                 retained, result.snapshots['harmony'],
                                                 require_device_execution=False)
        self.assertEqual([], issues)
        self.approve(report)
        approved = H.evaluate(str(self.c.run_dir))
        self.assertTrue(approved.gates['visual_parity_passed'], approved.blockers)
        self.assertFalse(approved.gates['device_smoke_passed'])
        self.assertFalse(approved.gates['delivery_ready'])

    def test_early_comparison_still_rejects_mixed_device_environment(self):
        capture = self.c.run_dir / 'evidence/mixed-device.png'
        self.c.register_capture_fixture(capture)
        verification = self.c.read('verification')
        verification['device']['status'] = 'not_run'
        case = verification['device']['cases'][0]
        execution = Path(case['execution']['path'])
        raw = H.read_json(execution)
        raw['device']['target'] = 'another-device'
        H.atomic_json_write(execution, raw)
        case['execution']['sha256'] = H.file_sha256(execution)
        self.c.write('verification', verification)
        args = argparse.Namespace(run_dir=str(self.c.run_dir), state_id='live',
                                  harmony_capture=str(capture),
                                  comparison_report=str(self.c.run_dir / 'evidence/mixed.json'))
        with self.assertRaisesRegex(H.HarnessError, 'same observed execution target'):
            H.compare_visual_run(args)

    def test_plain_capture_keeps_existing_acceptance_and_visual_states(self):
        report = self.comparison()
        self.approve(report)
        self.c.mark_functional()
        before = self.c.read('verification')
        hdc = (self.c.root / 'hdc').resolve()
        real_run = subprocess.run
        bundle = self.c.read('manifest')['application']['bundle_name']

        def fake_hdc(argv, *args, **kwargs):
            if argv[0] != str(hdc):
                return real_run(argv, *args, **kwargs)
            if argv[1:] == ['list', 'targets']:
                output = 'device-test\n'
            elif argv[3:] == ['shell', 'aa', 'dump', '-a']:
                output = json.dumps({'bundleName': bundle, 'state': 'FOREGROUND'})
            elif argv[3:] == ['shell', 'snapshot_display']:
                output = 'capture saved to /data/local/tmp/fresh.png\n'
            elif argv[3:5] == ['file', 'recv']:
                fixtures.write_test_png(Path(argv[-1]), (10, 40, 90))
                output = 'File recv finish\n'
            else:
                self.fail(f'Unexpected device mutation: {argv}')
            return subprocess.CompletedProcess(argv, 0, stdout=output)

        args = argparse.Namespace(run_dir=str(self.c.run_dir), state_id='live',
                                  hdc=str(hdc), target='device-test',
                                  output=str(self.c.run_dir / 'evidence/recapture.png'))
        with mock.patch.object(subprocess, 'run', side_effect=fake_hdc), contextlib.redirect_stdout(io.StringIO()):
            H.capture_screen_run(args)
        after = self.c.read('verification')
        self.assertEqual(len(before['captures']) + 1, len(after['captures']))
        for section in ['device', 'visual', 'functional', 'independent_review', 'delivery']:
            self.assertEqual(before[section], after[section], section)
        self.assertTrue(H.evaluate(str(self.c.run_dir)).gates['functional_parity_passed'])

    def test_early_comparison_rejects_invalid_build_and_unregistered_capture(self):
        capture = self.c.run_dir / 'evidence/early.png'
        self.c.register_capture_fixture(capture)
        report = self.c.run_dir / 'evidence/early.json'
        args = argparse.Namespace(run_dir=str(self.c.run_dir), state_id='live',
                                  harmony_capture=str(capture), comparison_report=str(report))
        verification = self.c.read('verification')
        verification['device']['status'] = 'not_run'
        verification['device']['cases'] = []
        invalid = copy.deepcopy(verification)
        invalid['build']['status'] = 'failed'
        self.c.write('verification', invalid)
        with self.assertRaisesRegex(H.HarnessError, 'passed build'):
            H.compare_visual_run(args)
        self.assertFalse(report.exists())
        verification['captures'] = []
        self.c.write('verification', verification)
        with self.assertRaisesRegex(H.HarnessError, 'capture'):
            H.compare_visual_run(args)
        self.assertFalse(report.exists())

    def test_acceptance_keeps_failed_metrics_and_original_report_bytes(self):
        report=self.comparison(); before=report.read_bytes();self.approve(report)
        self.assertEqual(before,report.read_bytes())
        v=self.c.read('verification');state=v['visual']['states'][0]
        self.assertEqual('passed',state['status']);self.assertEqual('failed',state['automatic_check']['status'])
        self.assertEqual('human_accepted_differences',state['acceptance_mode'])
        self.assertEqual(H.visual_difference_ids(H.read_json(report)),state['human_review']['accepted_difference_ids'])
        self.assertTrue(H.evaluate(str(self.c.run_dir)).gates['visual_parity_passed'])

    def test_visual_gate_accepts_approved_files_outside_nested_ledger_directory(self):
        report = self.comparison()
        self.approve(report)
        verification, parity = self.c.read('verification'), self.c.read('parity')
        manifest = self.c.read('manifest')
        nested = self.c.run_dir / 'nested-ledger'
        nested.mkdir()
        valid, issues = H.validate_visual_receipt(
            verification['visual'], parity['ui_review'], verification['build']['source_snapshot'],
            str(self.c.harmony), str(nested), str(self.c.run_dir),
            verification['build'], verification['device'], manifest['schema_version'],
            manifest=manifest, verification=verification, ui_scope=parity['ui_scope'],
        )
        self.assertTrue(valid, issues)

    def test_explicit_difference_acceptance_can_finish_without_reexecuting_device_cases(self):
        report=self.comparison(); before=self.c.read('verification')['device']
        self.approve(report);self.c.mark_functional()
        with contextlib.redirect_stdout(io.StringIO()): self.assertEqual(0,self.c.finalize())
        result=H.evaluate(str(self.c.run_dir))
        self.assertTrue(result.gates['delivery_ready'],result.delivery_blockers)
        self.assertTrue(result.recovery['continuation']['can_end_turn'])
        self.assertEqual('done',result.recovery['continuation']['status'])
        self.assertEqual(before,self.c.read('verification')['device'])
        self.assertEqual('failed',H.read_json(report)['status'])

    def test_strict_approval_and_unexplained_acceptance_still_reject(self):
        report=self.comparison()
        for args in [self.args(report,decision='approved'),self.args(report,reason='')]:
            with self.subTest(decision=args.decision,reason=args.difference_reason):
                with self.assertRaises(H.HarnessError): H.review_visual_run(args)

    def test_acceptance_cannot_waive_missing_human_evidence_or_wrong_capture(self):
        report=self.comparison(); args=self.args(report);Path(args.approval_evidence).unlink()
        with self.assertRaises((H.HarnessError,FileNotFoundError)): H.review_visual_run(args)
        self.approve(report);v=self.c.read('verification')
        v['visual']['states'][0]['hap_sha256']='0'*64;self.c.write('verification',v)
        self.assertFalse(H.evaluate(str(self.c.run_dir)).gates['visual_parity_passed'])

    def test_acceptance_cannot_hide_tampered_difference_binding(self):
        report=self.comparison();self.approve(report);v=self.c.read('verification')
        v['visual']['states'][0]['human_review']['accepted_difference_ids']=[];self.c.write('verification',v)
        result=H.evaluate(str(self.c.run_dir))
        self.assertFalse(result.gates['visual_parity_passed'])
        self.assertIn('visual_difference_acceptance_invalid',{x['code'] for x in result.delivery_blockers})

    def test_acceptance_cannot_hide_modified_report_even_with_new_file_hash(self):
        report=self.comparison();self.approve(report);v=self.c.read('verification');d=H.read_json(report)
        d['comparisons'][0]['score']=1.0;H.atomic_json_write(report,d)
        state=v['visual']['states'][0];state['automatic_check']['evidence']['sha256']=H.file_sha256(report)
        state['human_review']['comparison_evidence']['sha256']=H.file_sha256(report)
        self.c.write('verification',v)
        self.assertFalse(H.evaluate(str(self.c.run_dir)).gates['visual_parity_passed'])

    def test_narrow_roi_is_unresolved_and_does_not_abort_remaining_comparisons(self):
        self.comparison();v=self.c.read('verification');s=v['visual']['states'][0]
        p=self.c.read('parity');region=copy.deepcopy(p['ui_review']['visual_regions']['states']['live'])
        region['required_rois'][0]['width']=2
        d=H.compute_visual_comparison_report(state_id='live',android_baseline=s['android_baseline'],prototype_render=s['prototype_render'],harmony_capture=s['harmony_device_capture'],hap_sha256=s['hap_sha256'],device_environment_sha256=s['device_environment_sha256'],region_state=region,generated_at='2026-09-07T00:00:00Z',ui_state=p['ui_scope']['states'][0])
        self.assertEqual(2,len(d['comparisons'])); self.assertEqual('failed',d['status'])
        for pair in d['comparisons']:
            roi=pair['required_rois'][0];self.assertEqual('unresolved',roi['status']);self.assertIsNone(roi['score']);self.assertGreaterEqual(roi['normalized_mae'],0)

    def test_known_engine_receipt_reuses_unchanged_build_but_unknown_or_changed_artifact_fails(self):
        v=self.c.read('verification');old=copy.deepcopy(H.COMPATIBLE_ENGINE_RELEASES[0])
        v['build']['runner_receipt'].update(engine_files=old,script_sha256=old['migration_harness.py'])
        self.c.write('verification',v)
        self.assertTrue(H.evaluate(str(self.c.run_dir)).gates['build_passed'])
        original=copy.deepcopy(v)
        v['build']['runner_receipt']['engine_files']['harness_review.py']='0'*64;self.c.write('verification',v)
        self.assertFalse(H.evaluate(str(self.c.run_dir)).gates['build_passed'])
        self.c.write('verification',original);Path(original['build']['artifact_path']).write_bytes(b'changed')
        self.assertFalse(H.evaluate(str(self.c.run_dir)).gates['build_passed'])

    def test_known_engine_fingerprint_cannot_launder_tool_identity_or_metric_version(self):
        report=self.comparison();current=H.read_json(report)
        for key,value in [('name','fake-tool'),('version','999'),('extra-field','ignored')]:
            d=copy.deepcopy(current);old=copy.deepcopy(H.COMPATIBLE_ENGINE_RELEASES[0])
            d['tool'].update(engine_files=old,script_sha256=old['migration_harness.py'])
            d['tool'][key]=value;H.atomic_json_write(report,d)
            with self.subTest(field=key):
                with self.assertRaises(H.HarnessError): H.read_visual_comparison_report(report,current)

    def test_retained_reports_lead_to_human_decision_not_repeated_comparison(self):
        self.comparison();result=H.evaluate(str(self.c.run_dir))
        self.assertIn('record_functional_from_current_device_evidence',result.next_actions[0])
        device_before = self.c.read('verification')['device']
        self.c.mark_functional()
        result = H.evaluate(str(self.c.run_dir))
        self.assertEqual(device_before, self.c.read('verification')['device'])
        self.assertIn('record existing human decisions',result.next_actions[0])
        self.assertEqual([],result.recovery['retest']['scenario_ids'])
        self.assertFalse(result.recovery['continuation']['can_end_turn'])

    def test_compatible_old_comparison_requires_identical_recomputed_metrics(self):
        report=self.comparison();d=H.read_json(report);current=copy.deepcopy(d)
        d['tool']['engine_files']=copy.deepcopy(H.COMPATIBLE_ENGINE_RELEASES[0]);d['tool']['script_sha256']=d['tool']['engine_files']['migration_harness.py']
        H.atomic_json_write(report,d)
        self.assertEqual(d,H.read_visual_comparison_report(report,current))
        d['comparisons'][0]['normalized_mae']=0;H.atomic_json_write(report,d)
        with self.assertRaises(H.HarnessError):H.read_visual_comparison_report(report,current)

if __name__=='__main__': unittest.main()
