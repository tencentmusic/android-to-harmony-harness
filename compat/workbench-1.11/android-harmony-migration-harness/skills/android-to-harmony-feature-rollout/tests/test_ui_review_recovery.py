"""Recover interrupted UI receipts without repeating a human decision."""
import contextlib
import io
import unittest
from unittest import mock

import test_migration_harness as fixtures

H = fixtures.HARNESS
R = H.contract('runtime')


class UiReviewRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.MigrationHarnessTests()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        c = self.case
        c.mark_context()
        c.mark_evidence()
        c.mark_scope()
        with mock.patch.object(H, 'review_ui_run', wraps=H.review_ui_run) as capture:
            c.mark_ui_approved()
        self.args = capture.call_args.args[0]
        self.args.command = 'review-ui'
        self.args.operation_id = 'synthetic-interrupted-ui'
        self.args.delegate = H.review_ui_run
        parity = c.read('parity')
        parity['ui_review'] = H.parity_template()['ui_review']
        c.write('parity', parity)
        with mock.patch.object(R, 'save_outcome', side_effect=FileNotFoundError('synthetic long path')):
            with self.assertRaises(FileNotFoundError), contextlib.redirect_stdout(io.StringIO()):
                H.journaled_mutation_run(self.args)
        self.assertEqual(c.read('parity')['ui_review']['status'], 'approved')
        self.assertEqual(H.read_journal(c.run_dir)[-1]['status'], 'started')
        self.args.delegate = mock.Mock(side_effect=AssertionError('must not approve again'))

    def test_reconcile_same_operation_preserves_original_approval(self):
        c = self.case
        original = (c.run_dir / H.ARTIFACTS['parity']).read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(H.journaled_mutation_run(self.args), 0)
        self.args.delegate.assert_not_called()
        self.assertEqual((c.run_dir / H.ARTIFACTS['parity']).read_bytes(), original)
        tail = H.read_journal(c.run_dir)[-1]
        self.assertEqual(tail['status'], 'committed')
        self.assertTrue(tail['recovered'])
        self.assertEqual(H.evaluate(str(c.run_dir)).phase, 'ui_prototype_approved')

    def test_changed_file_or_receipt_cannot_be_reconciled(self):
        c = self.case
        layout = c.run_dir / 'ui' / 'LAYOUT_SPEC.md'
        original = layout.read_bytes()
        layout.write_bytes(original + b'\nchanged')
        with self.assertRaisesRegex(H.HarnessError, 'artifacts differ'):
            H.journaled_mutation_run(self.args)
        layout.write_bytes(original)
        parity = c.read('parity')
        parity['ui_review']['approval_reference'] = 'different-human-decision'
        c.write('parity', parity)
        with self.assertRaisesRegex(H.HarnessError, 'original human approval'):
            H.journaled_mutation_run(self.args)
        self.assertEqual(H.read_journal(c.run_dir)[-1]['status'], 'started')
        self.args.delegate.assert_not_called()

    def test_changed_request_and_other_pending_operation_are_rejected(self):
        c = self.case
        reference = self.args.approval_reference
        self.args.approval_reference = 'another-reference'
        with self.assertRaisesRegex(H.HarnessError, 'different command or request'):
            H.journaled_mutation_run(self.args)
        self.args.approval_reference = reference
        H.append_journal_event(c.run_dir, {'operation_id': 'unknown-write', 'command': 'review-ui',
            'status': 'started', 'payload_sha256': 'other', 'target': 'command'})
        with self.assertRaises(H.HarnessError):
            H.journaled_mutation_run(self.args)
        self.args.delegate.assert_not_called()


if __name__ == '__main__':
    unittest.main()
