"""Offline recovery regressions using typed synthetic execution fixtures.

These tests never run an app or tool from a receipt. They exercise the public
read-only recovery contract with actual fixture files and validators.
"""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import unittest
from unittest import mock

import test_execution_contracts as execution_fixtures

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('recovery_continuation_tested', ROOT / 'scripts/harness_review.py')
REVIEW = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REVIEW)


class RecoveryContinuationTests(unittest.TestCase):
    def setUp(self):
        self.fx = execution_fixtures.ExecutionContractTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.manifest = self.fx.manifest
        self.manifest['harmony'] = copy.deepcopy(self.fx.snapshot)
        self.manifest['android'].update(branch='android', head='d' * 40, worktree_fingerprint='e' * 64)
        self.current = {s: copy.deepcopy(self.manifest[s]) for s in ('android', 'harmony')}
        original = copy.deepcopy(self.fx.parity['scenarios'][0])
        self.fx.parity['scenarios'] = []
        self.fx.parity['items'] = []
        self.sources = []
        for i in range(16):
            sid, aid = f'S-{i:02}', f'A-{i:02}'
            scenario = copy.deepcopy(original)
            scenario.update(id=sid, parity_ids=['P-' + sid], acceptance_ids=[aid], mandatory_regression=False)
            source = self.fx.harmony / f'{sid}.ets'
            source.write_text(f'function feature{i}() {{}}\n')
            self.sources.append(source)
            scenario['source_files'] = [self.fx.record(source)]
            for action in scenario['actions']:
                action['id'] = sid + '-' + action['id']
            for assertion in scenario['assertions']:
                assertion['id'] = sid + '-' + assertion['id']
                assertion['action_id'] = sid + '-' + assertion['action_id']
            self.fx.parity['scenarios'].append(scenario)
            self.fx.parity['items'].append({'id': 'P-' + sid, 'strategy': 'equivalent', 'acceptance_ids': [aid], 'evidence_ids': ['E-SOURCE']})
        self.parity = self.fx.parity
        self.evidence = self.fx.evidence
        self.traceability = {'changes': []}
        self.verification = {name: {'status': 'passed', 'source_snapshot': copy.deepcopy(self.fx.snapshot)}
                             for name in ('static', 'build', 'device', 'visual', 'functional')}
        self.verification['delivery'] = {'prepared_at': '2026-09-06T02:00:00Z', 'source_snapshot': copy.deepcopy(self.fx.snapshot)}
        self.verification['build'].update(self.fx.build)
        devices, functionals = [], []
        for scenario in self.parity['scenarios']:
            device, _ = self.fx.make_case(scenario['id'], device=True)
            devices.append(device)
            functional = copy.deepcopy(device)
            functional.update(id=scenario['acceptance_ids'][0], device_case_id=device['id'])
            functionals.append(functional)
        self.verification['device']['cases'] = devices
        self.verification['functional']['cases'] = functionals
        report = {'schema_version': 1, 'record_type': 'independent_review', 'run_id': self.manifest['run_id'],
                  'source_snapshot': copy.deepcopy(self.fx.snapshot), 'implementer_id': 'implementer-agent', 'reviewer_id': 'review-agent',
                  'reviewed_at': '2026-09-06T02:00:00Z', 'case_ids': [c['id'] for c in functionals],
                  'assertion_ids': [a['id'] for s in self.parity['scenarios'] for a in s['assertions']],
                  'case_evidence': [{'case_id': c['id'], 'scenario_id': s['id'], 'execution_sha256': c['execution']['sha256'],
                                     'assertion_ids': [a['id'] for a in s['assertions']], 'decision': 'passed'}
                                    for s, c in zip(self.parity['scenarios'], functionals)], 'findings': []}
        self.verification['independent_review'] = {'status': 'passed', 'report': self.fx.save('independent.json', report)}
        self.evidence['review_package'] = {**REVIEW.template(), 'id': 'synthetic-review', 'status': 'ready',
                                          'android_snapshot': copy.deepcopy(self.manifest['android']), 'evidence_ids': ['E-SOURCE'],
                                          'input_refs': [{'kind': 'user_input', 'reference': 'offline-fixture/user'}]}
        page = self.fx.artifacts / 'review.md'
        page.write_text(REVIEW.render_review_package(self.evidence, self.parity, self.manifest))
        digest = REVIEW.package_digest(self.evidence, self.parity, self.manifest)
        self.evidence['review_package']['presentation'] = {'thread_reference': 'offline-fixture/presentation',
            'presented_at': '2026-09-06T00:00:00Z', 'package_sha256': digest, 'artifact': self.fx.record(page)}
        decision = self.fx.artifacts / 'scope-decision.txt'
        decision.write_text('SYNTHETIC TEST ONLY: approves bound scope.\n')
        self.parity['scope_approval'] = {'status': 'approved', 'decision_scope': 'scope', 'reviewer_kind': 'human',
            'reviewer': 'fixture-user', 'basis': 'Offline synthetic fixture', 'approval_reference': 'offline-fixture/approval',
            'approved_at': '2026-09-06T00:01:00Z', 'approval_evidence': self.fx.record(decision),
            'review_package_id': 'synthetic-review', 'review_package_sha256': digest, 'presented_artifact': self.fx.record(page)}
        self.gates = {'delivery_ready': False, 'scope_approved': True, 'ui_prototype_approved': True, 'four_documents_fresh': True}

    def plan(self, blockers=()):
        return REVIEW.recovery_plan(self.manifest, self.evidence, self.parity, self.traceability,
                                    self.verification, self.current, list(blockers), gate_state=self.gates)

    def test_current_sixteen_executions_survive_visual_failure_and_pending_review(self):
        self.verification['visual']['status'] = 'failed'
        self.verification['functional']['status'] = 'not_run'
        self.verification['independent_review']['status'] = 'not_run'
        plan = self.plan([{'code': 'visual_needs_rework'}, {'code': 'functional_execution_invalid'}])
        self.assertEqual([], plan['retest']['scenario_ids'])
        self.assertEqual([], plan['retest']['acceptance_ids'])
        self.assertEqual(16, len(plan['continuation']['reusable_scenario_ids']))
        self.assertEqual('must_continue', plan['continuation']['status'])
        self.assertFalse(plan['continuation']['can_end_turn'])
        self.assertIsNone(plan['continuation']['stop_reason'])
        self.assertIn('scope_approval', [r['item'] for r in plan['reusable']])
        self.assertTrue(plan['does_not_advance_gates'])

    def test_valid_build_tool_outside_case_root_is_reusable_but_tampering_is_not(self):
        tool = self.fx.root / 'runtime-tool'
        tool.write_text('SYNTHETIC executable identity; never executed\n')
        self.verification['build']['runner_receipt'] = {'tool_files': [self.fx.record(tool)]}
        plan = self.plan()
        self.assertIn('build', [r['item'] for r in plan['reusable']])
        tool.write_text('different tool\n')
        plan = self.plan()
        build = next(r for r in plan['invalidated'] if r['item'] == 'build')
        self.assertIn('evidence_file_stale_or_missing', build['reasons'])
        self.assertEqual([], plan['retest']['scenario_ids'])
        self.assertEqual('must_continue', plan['continuation']['status'])

    def test_runtime_exception_does_not_allow_external_approval_or_artifact(self):
        outside = self.fx.root / 'outside-evidence'
        outside.write_text('This is neither a case artifact nor a source.\n')
        self.verification['build']['evidence'] = self.fx.record(outside)
        plan = self.plan()
        self.assertIn('build', [r['item'] for r in plan['invalidated']])
        self.assertTrue(REVIEW._record_errors(self.fx.record(outside), self.manifest))

    def test_resuming_is_read_only_and_never_replays_saved_commands(self):
        self.verification['build']['command_argv'] = ['dangerous-fixture-command', '--publish']
        self.verification['device']['resume_command'] = ['hdc', 'install', 'old-package']
        values = (self.manifest, self.evidence, self.parity, self.traceability, self.verification, self.current)
        before = copy.deepcopy(values)
        files = {str(p): p.read_bytes() for p in self.fx.root.rglob('*') if p.is_file()}
        with mock.patch.object(subprocess, 'run', side_effect=AssertionError('Recovery must not run commands')), \
             mock.patch.object(subprocess, 'Popen', side_effect=AssertionError('Recovery must not launch a process')):
            first, second = self.plan(), self.plan()
        self.assertEqual(first, second)
        self.assertEqual(before, values)
        self.assertEqual(files, {str(p): p.read_bytes() for p in self.fx.root.rglob('*') if p.is_file()})
        self.assertFalse(first['continuation']['replay_saved_commands'])
        self.assertNotIn('dangerous-fixture-command', json.dumps(first))

    def test_unrelated_notes_and_fixture_metadata_do_not_reopen_scope_or_rerun(self):
        self.evidence['progress'] = 'Interruption after user accepted visual differences'
        self.parity['scenarios'][0]['fixture']['reason'] = 'Already prepared, recorder description clarified'
        (self.fx.artifacts / 'continued-report.md').write_text('New progress documentation\n')
        plan = self.plan()
        self.assertIn('scope_approval', [r['item'] for r in plan['reusable']])
        self.assertEqual([], plan['retest']['scenario_ids'])
        self.assertFalse(any(a['owner'] == 'user' for a in plan['continuation']['pending_actions']))

    def test_missing_functional_link_reuses_existing_device_execution(self):
        self.verification['functional']['cases'].pop(0)
        self.verification['functional']['status'] = 'not_run'
        plan = self.plan()
        self.assertEqual([], plan['retest']['scenario_ids'])
        self.assertEqual('record_functional', plan['executions'][0]['status'])
        pending = next(a for a in plan['continuation']['pending_actions'] if a['action'] == 'record_functional_from_current_device_evidence')
        self.assertEqual(['S-00'], pending['scenario_ids'])

    def test_one_corrupt_execution_requests_only_that_scenario(self):
        case = self.verification['functional']['cases'][0]
        Path(case['execution']['path']).write_text('broken frozen execution\n')
        plan = self.plan()
        self.assertEqual(['S-00'], plan['retest']['scenario_ids'])
        self.assertEqual(['A-00'], plan['retest']['acceptance_ids'])
        self.assertEqual(15, len(plan['continuation']['reusable_scenario_ids']))

    def test_shared_acceptance_does_not_repeat_a_valid_sibling_scenario(self):
        scenario = self.parity['scenarios'][1]
        scenario['acceptance_ids'] = ['A-00']
        self.parity['items'][1]['acceptance_ids'] = ['A-00']
        device = self.verification['device']['cases'][1]
        functional = self.verification['functional']['cases'][1]
        raw = json.loads(Path(device['execution']['path']).read_text())
        raw['acceptance_ids'] = ['A-00']
        raw['case_ids'].append('A-00')
        record = self.fx.save('shared-sibling-execution.json', raw)
        for case in (device, functional):
            case['acceptance_ids'] = ['A-00']
            case['execution'] = record
        Path(self.verification['device']['cases'][0]['execution']['path']).write_text('broken\n')
        plan = self.plan()
        self.assertEqual(['S-00'], plan['retest']['scenario_ids'])
        self.assertEqual('reusable', plan['executions'][1]['status'])

    def test_known_source_change_reports_impact_without_cross_package_pass(self):
        self.sources[0].write_text('function feature0() { return 2 }\n')
        self.current['harmony'].update(worktree_fingerprint='new-source', changed_files=[str(self.sources[0])])
        plan = self.plan()
        self.assertFalse(plan['retest']['unknown_impact'])
        self.assertEqual(['A-00'], plan['retest']['acceptance_ids'])
        self.assertEqual(['S-00'], plan['retest']['scenario_ids'])
        self.assertEqual(15, len(plan['retest']['unaffected_acceptance_ids']))
        self.assertEqual(16, len(plan['retest']['execution_rebind_required_scenario_ids']))
        self.assertEqual([], plan['continuation']['reusable_scenario_ids'])
        self.assertTrue(plan['retest']['impact_is_not_execution_revalidation'])
        self.assertIn('scope_approval', [r['item'] for r in plan['reusable']])

    def test_unknown_source_change_conservatively_requests_all(self):
        self.current['harmony'].update(worktree_fingerprint='new-source', changed_files=[str(self.fx.harmony / 'unmapped.ets')])
        plan = self.plan()
        self.assertTrue(plan['retest']['unknown_impact'])
        self.assertEqual(16, len(plan['retest']['scenario_ids']))

    def test_historical_impact_hash_does_not_repeat_an_already_tested_build(self):
        self.parity['scenarios'][0]['source_files'][0]['sha256'] = 'a' * 64
        plan = self.plan()
        self.assertEqual([], plan['changed_file_acceptance'])
        self.assertEqual([], plan['retest']['scenario_ids'])
        self.assertEqual(16, len(plan['continuation']['reusable_scenario_ids']))

    def test_missing_fixture_is_agent_preparation_not_generic_user_permission(self):
        self.verification['functional']['cases'].pop(0)
        self.verification['device']['cases'].pop(0)
        self.parity['scenarios'][0]['fixture']['status'] = 'missing'
        plan = self.plan()
        self.assertEqual(['S-00'], plan['retest']['scenario_ids'])
        self.assertTrue(plan['retest']['blocked_fixtures'])
        self.assertEqual('must_continue', plan['continuation']['status'])
        self.assertFalse(plan['continuation']['can_end_turn'])
        self.assertFalse(any(a['owner'] == 'user' for a in plan['continuation']['pending_actions']))

    def test_only_authoritative_delivery_gate_can_end_as_done(self):
        self.assertNotEqual('done', self.plan()['continuation']['status'])
        self.gates['delivery_ready'] = True
        plan = self.plan()
        self.assertEqual('done', plan['continuation']['status'])
        self.assertTrue(plan['continuation']['can_end_turn'])
        self.assertEqual([], plan['continuation']['pending_actions'])

    def test_invalid_saved_approval_is_agent_reconciliation_not_reapproval(self):
        self.parity['scope_approval']['review_package_sha256'] = '0' * 64
        plan = self.plan()
        self.assertEqual('must_continue', plan['continuation']['status'])
        self.assertIn('reconcile_existing_scope_approval', [a['action'] for a in plan['continuation']['pending_actions']])
        self.assertFalse(any(a['owner'] == 'user' for a in plan['continuation']['pending_actions']))

    def test_pending_ready_scope_requires_user_without_running_downstream_work(self):
        self.parity['scope_approval'] = {'status': 'pending'}
        self.verification['build']['status'] = 'not_run'
        self.gates['scope_approved'] = False
        plan = self.plan()
        self.assertEqual('needs_user', plan['continuation']['status'])
        self.assertTrue(plan['continuation']['can_end_turn'])
        self.assertEqual('request_scope_decision', plan['continuation']['next_action']['action'])
        self.assertIn('complete_build', [a['action'] for a in plan['continuation']['blocked_actions']])

    def test_unused_impact_mapping_cannot_invalidate_verified_current_executions(self):
        self.parity['scenarios'][0]['source_files'] = [{'path': '/not/a/harmony/source', 'sha256': '0' * 64}]
        plan = self.plan()
        self.assertFalse(plan['retest']['unknown_impact'])
        self.assertEqual([], plan['retest']['scenario_ids'])
        self.assertEqual(16, len(plan['continuation']['reusable_scenario_ids']))

    def test_legacy_positional_api_still_works_without_guessing_delivery(self):
        plan = REVIEW.recovery_plan(self.manifest, self.evidence, self.parity, self.traceability,
                                    self.verification, self.current, [])
        self.assertNotEqual('done', plan['continuation']['status'])
        self.assertEqual([], plan['retest']['scenario_ids'])


    def remove_observations(self, *ids):
        for kind in ('device', 'functional'):
            self.verification[kind]['cases'] = [c for c in self.verification[kind]['cases'] if c['scenario_id'] not in ids]
            self.verification[kind]['status'] = 'not_run'

    def fail_observation(self, sid='S-00'):
        for kind in ('device', 'functional'):
            self.verification[kind]['status'] = 'failed'
            next(c for c in self.verification[kind]['cases'] if c['scenario_id'] == sid)['status'] = 'failed'

    def test_failed_a_executes_independent_b_before_diagnosis_without_hook(self):
        self.fail_observation()
        self.remove_observations('S-01')
        before = copy.deepcopy(self.verification)
        continuation = self.plan()['continuation']
        self.assertEqual({'action': 'execute_required_scenarios', 'owner': 'agent', 'scenario_ids': ['S-01']}, continuation['next_action'])
        self.assertEqual(['S-00'], continuation['scenario_schedule']['diagnosis_scenario_ids'])
        self.assertFalse(continuation['can_end_turn'])
        self.assertEqual(before, self.verification)

    def test_after_b_passes_return_to_a_without_repeating_b(self):
        self.fail_observation()
        continuation = self.plan()['continuation']
        self.assertEqual('diagnose_failed_scenarios', continuation['next_action']['action'])
        self.assertEqual(['S-00'], continuation['next_action']['scenario_ids'])
        self.assertEqual(15, len(continuation['reusable_scenario_ids']))
        self.assertNotEqual('done', continuation['status'])

    def test_fixture_block_only_holds_a_while_b_executes(self):
        self.remove_observations('S-00', 'S-01')
        self.parity['scenarios'][0]['fixture'].update(status='blocked', reason='Variant unavailable')
        continuation = self.plan()['continuation']
        self.assertEqual(['S-01'], continuation['next_action']['scenario_ids'])
        self.assertEqual(['S-00'], [i['scenario_id'] for i in continuation['scenario_schedule']['blocked_scenarios']])
        self.assertIn('prepare_or_repair_fixtures', [i['action'] for i in continuation['pending_actions']])

    def test_c_depends_on_failed_a_but_independent_b_runs(self):
        self.fail_observation()
        self.remove_observations('S-01', 'S-02')
        self.parity['scenarios'][2]['depends_on_scenario_ids'] = ['S-00']
        plan = self.plan()
        continuation = plan['continuation']
        self.assertEqual(['S-01'], continuation['next_action']['scenario_ids'])
        self.assertEqual([{'scenario_id': 'S-02', 'reasons': ['predecessor_not_verified'], 'depends_on_scenario_ids': ['S-00']}], continuation['scenario_schedule']['blocked_scenarios'])
        self.assertIn('scope_approval', [i['item'] for i in plan['reusable']])

    def test_a_current_success_unblocks_c(self):
        self.remove_observations('S-02')
        self.parity['scenarios'][2]['depends_on_scenario_ids'] = ['S-00']
        continuation = self.plan()['continuation']
        self.assertEqual(['S-02'], continuation['next_action']['scenario_ids'])
        self.assertEqual([], continuation['scenario_schedule']['blocked_scenarios'])

    def test_transitive_dependency_waits_without_blocking_unrelated_branch(self):
        self.fail_observation()
        self.remove_observations('S-01', 'S-02', 'S-03')
        self.parity['scenarios'][2]['depends_on_scenario_ids'] = ['S-00']
        self.parity['scenarios'][3]['depends_on_scenario_ids'] = ['S-02']
        schedule = self.plan()['continuation']['scenario_schedule']
        self.assertEqual(['S-01'], schedule['ready_scenario_ids'])
        self.assertEqual(['S-02', 'S-03'], [i['scenario_id'] for i in schedule['blocked_scenarios']])

    def test_invalid_and_cyclic_dependency_metadata_do_not_block_other_branches(self):
        self.remove_observations('S-00', 'S-01', 'S-02', 'S-03', 'S-04')
        self.parity['scenarios'][0]['depends_on_scenario_ids'] = ['S-02']
        self.parity['scenarios'][2]['depends_on_scenario_ids'] = ['S-00']
        self.parity['scenarios'][3]['depends_on_scenario_ids'] = ['unknown']
        self.parity['scenarios'][4]['depends_on_scenario_ids'] = ['S-03']
        schedule = self.plan()['continuation']['scenario_schedule']
        self.assertEqual(['S-01'], schedule['ready_scenario_ids'])
        self.assertEqual(['S-00', 'S-02', 'S-03', 'S-04'], [i['scenario_id'] for i in schedule['blocked_scenarios']])

    def test_missing_shared_gate_prevents_execution_of_all_affected_scenarios(self):
        self.remove_observations('S-00', 'S-01')
        for gate in ('build_passed', 'ui_prototype_approved', 'implemented', 'wired'):
            with self.subTest(gate=gate):
                original = copy.deepcopy(self.gates)
                self.gates[gate] = False
                continuation = self.plan()['continuation']
                self.assertEqual([], continuation['scenario_schedule']['ready_scenario_ids'])
                self.assertNotIn('execute_required_scenarios', [a['action'] for a in continuation['pending_actions']])
                self.assertEqual(2, len(continuation['scenario_schedule']['blocked_scenarios']))
                self.gates = original

    def test_old_package_attempt_is_execution_need_not_current_failure(self):
        cases = [self.verification[k]['cases'][0] for k in ('device', 'functional')]
        raw = json.loads(Path(cases[0]['execution']['path']).read_text())
        raw['hap_sha256'] = '1' * 64
        record = self.fx.save('historical-execution.json', raw)
        for case in cases:
            case['execution'] = record
        continuation = self.plan()['continuation']
        self.assertEqual(['S-00'], continuation['scenario_schedule']['ready_scenario_ids'])
        self.assertEqual([], continuation['scenario_schedule']['diagnosis_scenario_ids'])

    def test_corrupt_current_evidence_is_diagnosed_after_independent_missing_case(self):
        Path(self.verification['device']['cases'][0]['execution']['path']).write_text('corrupt')
        self.remove_observations('S-01')
        continuation = self.plan()['continuation']
        self.assertEqual(['S-01'], continuation['next_action']['scenario_ids'])
        self.assertEqual(['S-00'], continuation['scenario_schedule']['diagnosis_scenario_ids'])



    def test_passed_mandatory_regression_does_not_starve_failed_scenario(self):
        self.fail_observation()
        self.parity['scenarios'][1]['mandatory_regression'] = True
        # The synthetic scope originally includes the mandatory requirement.
        page = self.fx.artifacts / 'review.md'
        page.write_text(REVIEW.render_review_package(self.evidence, self.parity, self.manifest))
        digest = REVIEW.package_digest(self.evidence, self.parity, self.manifest)
        self.evidence['review_package']['presentation'].update(package_sha256=digest, artifact=self.fx.record(page))
        self.parity['scope_approval'].update(review_package_sha256=digest, presented_artifact=self.fx.record(page))
        for _ in range(2):
            plan = self.plan()
            self.assertEqual(['S-00'], plan['retest']['scenario_ids'])
            self.assertEqual('diagnose_failed_scenarios', plan['continuation']['next_action']['action'])
            self.assertIn('S-01', plan['continuation']['reusable_scenario_ids'])

    def test_not_run_placeholder_is_ready_work_not_corrupt_execution(self):
        self.fail_observation()
        for kind in ('device', 'functional'):
            case = self.verification[kind]['cases'][1]
            case['status'] = 'not_run'
            case.pop('execution')
        continuation = self.plan()['continuation']
        self.assertEqual('execute_required_scenarios', continuation['next_action']['action'])
        self.assertEqual(['S-01'], continuation['next_action']['scenario_ids'])
        self.assertEqual(['S-00'], continuation['scenario_schedule']['diagnosis_scenario_ids'])

    def test_missing_device_blocks_device_work_and_requests_environment_recovery(self):
        self.remove_observations('S-00')
        self.verification['device']['status'] = 'blocked_no_device'
        continuation = self.plan()['continuation']
        self.assertEqual('restore_device_environment', continuation['next_action']['action'])
        self.assertEqual([], continuation['scenario_schedule']['ready_scenario_ids'])
        self.assertEqual([], continuation['scenario_schedule']['diagnosis_scenario_ids'])
        self.assertIn('device_unavailable', continuation['scenario_schedule']['blocked_scenarios'][0]['reasons'])

    def test_missing_device_does_not_block_independent_contract_execution(self):
        self.remove_observations('S-00', 'S-01')
        self.verification['device']['status'] = 'blocked_no_device'
        self.parity['scenarios'][1]['required_execution_kind'] = 'contract_executed'
        # This test exercises execution scheduling, independently of scope edits.
        api = REVIEW._execution_api()
        executions = REVIEW._current_executions(self.parity['scenarios'], self.verification,
                                               self.manifest, self.current['harmony'], api)
        schedule = REVIEW._scenario_schedule(self.parity, executions, ['S-00', 'S-01'], [], [])
        self.assertEqual(['S-01'], schedule['ready_scenario_ids'])
        self.assertEqual(['S-00'], [i['scenario_id'] for i in schedule['blocked_scenarios']])


if __name__ == '__main__':
    unittest.main()
