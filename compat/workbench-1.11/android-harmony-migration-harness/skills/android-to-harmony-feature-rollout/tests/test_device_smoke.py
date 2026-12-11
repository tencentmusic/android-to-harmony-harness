"""Synthetic observations test smoke isolation, not real business acceptance."""
import json
import struct
import runpy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import test_migration_harness as fixtures

H = fixtures.HARNESS
D, R, A = H.contract("device"), H.contract("runtime"), H.contract("acceptance")


def video_bytes():
    def box(kind, data):
        return struct.pack('>I', len(data) + 8) + kind + data
    return (box(b'ftyp', b'isom' + bytes(12)) +
            box(b'moov', box(b'mvhd', bytes(12) + struct.pack('>II', 1000, 5000)) +
                box(b'trak', box(b'mdia', box(b'hdlr', bytes(8) + b'vide')))) +
            box(b'mdat', bytes(100)))


class DeviceSmokeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        hdc = self.root / "hdc"
        hdc.write_text("synthetic")
        self.device = {"hdc": str(hdc), "target": "test", "bundle": "com.test.app", "ability": "EntryAbility"}
        self.manifest = {"run_id": "test", "application": {"bundle_name": "com.test.app"}}
        self.current = SimpleNamespace(gates={key: True for key in ["scope_approved", "ui_prototype_approved", "implemented", "wired", "build_passed"]}, recovery={"continuation": {"scenario_schedule": {"blocked_scenarios": [{"scenario_id": "missing-fixture"}]}}})
        self.request = {"device": self.device, "action": {"kind": "launch"}, "effect": "navigation", "screen_timeout_policy": "preserve"}
        self.calls = []

    def invoke(self, argv, **kwargs):
        self.calls.append(argv)
        output = ""
        if "pidof" in argv:
            output = "123"
        if argv[3:5] == ["file", "recv"]:
            path = Path(argv[-1])
            if path.suffix == ".json":
                path.write_text(json.dumps({"attributes": {"visible": True, "bundleName": "com.test.app"}}))
            else:
                path.write_bytes(b"synthetic-image")
        return SimpleNamespace(returncode=0, stdout=output, stderr="")

    def run_smoke(self, request=None, operation="smoke"):
        return D.execute(R, A, self.root, self.manifest, {"build": {"artifact_sha256": "package"}}, self.current, None,
                         request or self.request, operation, "context", invoke=self.invoke, diagnostic=True)

    def test_launch_without_business_attempt_keeps_candidate_only_and_idempotency(self):
        result = self.run_smoke()
        self.assertEqual("completed", result["receipt"]["status"])
        self.assertTrue(result["candidate_only"])
        self.assertTrue(result["receipt"]["observations"])
        count = len(self.calls)
        self.assertTrue(self.run_smoke()["idempotent"])
        self.assertEqual(count, len(self.calls))

    def test_missing_gate_and_interaction_rejected(self):
        self.current.gates["build_passed"] = False
        with self.assertRaisesRegex(ValueError, "build_passed"):
            self.run_smoke()
        self.current.gates["build_passed"] = True
        with self.assertRaisesRegex(ValueError, "diagnostic"):
            self.run_smoke({**self.request, "action": {"kind": "tap", "points": [1, 2]}})
        self.assertFalse(self.calls)

    def dismissal(self, label='', node_type='Image'):
        self.node = {"visible": True, "enabled": True, "clickable": True, "bundleName": "com.test.app",
                     "hierarchy": "ROOT,0,1", "type": node_type, "bounds": "[80,10][100,30]", "text": label}
        original = self.invoke
        def layout(argv, **kwargs):
            result = original(argv, **kwargs)
            if argv[3:5] == ["file", "recv"] and argv[-1].endswith('.json'):
                Path(argv[-1]).write_text(json.dumps({"attributes": {"visible": True, "bundleName": "com.test.app"},
                                                     "children": [{"attributes": self.node}]}))
            return result
        self.invoke = layout
        self.run_smoke({**self.request, "action": {"kind": "observe"}, "effect": "read_only"}, 'observe')
        return {**self.request, "action": {"kind": "dismiss", "observation_operation_id": "observe",
                "hierarchy": "ROOT,0,1", "reason": "Screenshot shows the " + (label or "close X") + " dismissal control"}}

    def test_dismiss_without_fixture_reobserves_and_does_not_replay(self):
        request = self.dismissal()
        result = self.run_smoke(request, 'dismiss')
        self.assertEqual('completed', result['receipt']['status'])
        self.assertTrue(result['candidate_only'])
        self.assertGreaterEqual(len(result['receipt']['observations']), 2)
        self.assertTrue(any('click' in a and a[-2:] == ['90', '20'] for a in self.calls))
        count = len(self.calls)
        self.assertTrue(self.run_smoke(request, 'dismiss')['idempotent'])
        self.assertEqual(count, len(self.calls))

    def test_dismiss_rejects_changed_target_before_click(self):
        request = self.dismissal()
        self.node['bounds'] = '[0,0][30,30]'
        result = self.run_smoke(request, 'changed')
        self.assertEqual('failed', result['receipt']['status'])
        self.assertFalse(any('click' in a for a in self.calls))

    def test_dismiss_rejects_other_apps_and_disabled_targets(self):
        request = self.dismissal()
        for name, changes in [('disabled', {'enabled': False}),
                              ('permission', {'enabled': True, 'bundleName': 'com.system.permission'})]:
            self.node.update(changes)
            self.run_smoke({**self.request, 'action': {'kind': 'observe'}, 'effect': 'read_only'}, name)
            with self.assertRaises(ValueError):
                self.run_smoke({**request, 'action': {**request['action'], 'observation_operation_id': name}}, 'dismiss-' + name)
        self.assertFalse(any('click' in a for a in self.calls))

    def test_dismiss_informational_acknowledgement_without_business_context(self):
        request = self.dismissal('我知道了', 'Button')
        result = self.run_smoke(request, 'acknowledgement-dismiss')
        self.assertEqual('completed', result['receipt']['status'])
        self.assertTrue(any('click' in a and a[-2:] == ['90', '20'] for a in self.calls))

    def test_dismiss_does_not_filter_business_labels(self):
        for label in ('我知道了', '同意', '登录', '进入未成年人模式 >', 'Got it'):
            node = {'hierarchy': 'ROOT,0,1', 'bundleName': 'com.test.app', 'enabled': True,
                    'clickable': True, 'type': 'Button', 'bounds': '[80,10][100,30]', 'text': label}
            self.assertEqual(node, D.dismiss_target(A.require, [node], 'ROOT,0,1', 'com.test.app')[0])

    def test_dismiss_stale_observation_or_changed_evidence_is_rejected(self):
        request = self.dismissal()
        with mock.patch('time.time', return_value=10**12):
            with self.assertRaisesRegex(ValueError, 'stale'):
                self.run_smoke(request, 'stale')
        source = R.load(R.sidecar(self.root, 'device-smoke-' + R.digest('observe') + '.json'))
        Path(source['observations'][-1]['screenshot']['path']).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'evidence changed'):
            self.run_smoke(request, 'changed-evidence')
        self.assertFalse(any('click' in a for a in self.calls))

    def test_dismiss_cannot_replay_by_changing_operation_id(self):
        request = self.dismissal()
        self.run_smoke(request, 'dismiss')
        count = len(self.calls)
        with self.assertRaisesRegex(ValueError, 'Device changed'):
            self.run_smoke(request, 'different-id')
        self.assertEqual(count, len(self.calls))

    def test_dismiss_device_failure_is_uncertain_not_retried(self):
        request = self.dismissal()
        original = self.invoke
        def disconnect(argv, **kwargs):
            if 'click' in argv:
                raise OSError('connection lost after dispatch')
            return original(argv, **kwargs)
        self.invoke = disconnect
        self.assertEqual('in_doubt', self.run_smoke(request, 'dismiss')['receipt']['status'])
        with self.assertRaisesRegex(ValueError, 'Reconcile'):
            self.run_smoke(request, 'different-id')

    def test_unknown_launch_outcome_cannot_be_replayed(self):
        original = self.invoke
        def fails(argv, **kwargs):
            if argv[3:6] == ["shell", "aa", "start"]:
                raise OSError("device disconnected")
            return original(argv, **kwargs)
        self.invoke = fails
        self.assertEqual("in_doubt", self.run_smoke()["receipt"]["status"])
        with self.assertRaisesRegex(ValueError, "in doubt"):
            self.run_smoke()
        with self.assertRaisesRegex(ValueError, "Reconcile"):
            self.run_smoke(operation="new-id")

    def test_unavailable_video_keeps_screenshot_and_does_not_claim_recording(self):
        result = self.run_smoke({**self.request, "record_seconds": 5})
        self.assertEqual("unsupported", result["receipt"]["video"]["status"])
        self.assertTrue(result["receipt"]["observations"])
        self.assertNotIn("path", result["receipt"]["video"])

    def test_summary_does_not_inline_device_tree(self):
        result = self.run_smoke()
        result["receipt"]["observations"][-1]["nodes"] = [{"text": "x" * 1_000_000}]
        summary = D.observation_summary(result["receipt"])
        self.assertLess(len(json.dumps(summary)), 10000)
        self.assertIn("screenshot", summary["observations"][-1])

    def test_diagnostic_logs_are_hash_bound_and_visible_in_summary(self):
        original = self.invoke

        def logged(argv, **kwargs):
            if "hilog" in argv:
                self.calls.append(argv)
                return SimpleNamespace(returncode=0, stdout="HomeCover: start room=123\n", stderr="")
            return original(argv, **kwargs)

        self.invoke = logged
        request = {**self.request, "action": {"kind": "observe"}, "effect": "read_only", "log_tag": "HomeCover"}
        result = self.run_smoke(request, "with-logs")
        logs = D.observation_summary(result["receipt"])["observations"][-1]["logs"]
        self.assertEqual("HomeCover", logs["tag"])
        self.assertEqual(logs["sha256"], R.file_hash(logs["path"]))
        self.assertEqual("HomeCover: start room=123\n", Path(logs["path"]).read_text(encoding="utf-8"))
        self.assertTrue(any("hilog" in call and "HomeCover" in call for call in self.calls))

    def test_historical_resolution_reads_exact_request_without_current_build(self):
        request = {**self.request, 'action': {'kind': 'swipe', 'points': [10, 20, 10, 5]}}
        operation = 'historical-swipe'
        path = R.sidecar(self.root, 'device-step-' + R.digest(operation) + '.json')
        original = {'status': 'in_doubt', 'record_type': 'device_observation', 'operation_id': operation,
                    'request_sha256': R.digest(request), 'context': 'old-package', 'action': request['action'],
                    'effect': 'navigation'}
        R.write_json(path, original)
        settled = {**original, 'status': 'failed',
                   'action_outcome': 'command_confirmed_post_observation_missing'}
        R.write_json(path.with_name(path.stem + '-resolution.json'),
                     {'original_sha256': R.file_hash(path), 'receipt': settled})
        result = D.historical_resolution(R, self.root, request, operation)
        self.assertEqual('failed', result['receipt']['status'])
        self.assertTrue(result['idempotent'])
        with self.assertRaisesRegex(ValueError, 'different request'):
            D.historical_resolution(R, self.root, {**request, 'capture_count': 1}, operation)
        self.assertIsNone(D.historical_resolution(R, self.root, request, 'new-operation'))
        self.assertFalse(self.calls)

    def test_expired_recording_reconciles_failed_without_replay_or_mutating_original(self):
        request = {**self.request, 'action': {'kind': 'observe'}, 'effect': 'read_only', 'record_seconds': 5}
        file = R.sidecar(self.root, 'device-smoke-' + R.digest('expired') + '.json')
        receipt = {'status': 'in_doubt', 'operation_id': 'expired', 'context': 'context',
                   'request_sha256': R.digest(request), 'device': self.device,
                   'action': request['action'], 'effect': 'read_only', 'record_type': 'device_smoke',
                   'recording_uncertain': True, 'candidate_only': True,
                   'video': {'status': 'awaiting_authorization', 'backend': 'huawei_service',
                             'display_name': 'harness-' + 'a' * 32 + '.mp4', 'requested_seconds': 5}}
        R.write_json(file, receipt)
        original = file.read_bytes()
        original_invoke = self.invoke
        def idle(argv, **kwargs):
            if 'hidumper' in argv:
                value = '--ScreenCaptureServer--\n------------------XCollieDfx'
            elif 'pidof' in argv:
                value = ''
            elif 'mediatool' in argv:
                value = 'find 0 result\n'
            else:
                return original_invoke(argv, **kwargs)
            self.calls.append(argv)
            return SimpleNamespace(returncode=0, stdout=value, stderr='')
        self.invoke = idle
        result = self.run_smoke(request, 'expired')
        self.assertEqual('failed', result['receipt']['status'])
        self.assertEqual('not_recorded', result['receipt']['video']['status'])
        self.assertNotIn('path', result['receipt']['video'])
        self.assertEqual(original, file.read_bytes())
        self.assertFalse(any('start' in row or 'click' in row for row in self.calls))
        count = len(self.calls)
        self.assertEqual('failed', self.run_smoke(request, 'expired')['receipt']['status'])
        self.assertEqual(count, len(self.calls))
        self.invoke = original_invoke
        self.assertEqual('completed', self.run_smoke(operation='next')['receipt']['status'])

    def test_stopped_failed_video_can_export_later_without_replaying_recording(self):
        request = {**self.request, 'action': {'kind': 'observe'}, 'effect': 'read_only', 'record_seconds': 5}
        file = R.sidecar(self.root, 'device-smoke-' + R.digest('failed-export') + '.json')
        filename = 'harness-' + 'a' * 32 + '.mp4'
        receipt = {'status': 'completed', 'operation_id': 'failed-export', 'context': 'context',
                   'request_sha256': R.digest(request), 'device': self.device,
                   'action': request['action'], 'effect': 'read_only', 'record_type': 'device_smoke',
                   'candidate_only': True, 'video': {'status': 'failed', 'backend': 'huawei_service',
                   'stop_confirmed': True, 'display_name': filename, 'requested_seconds': 5}}
        R.write_json(file, receipt)
        original = file.read_bytes()
        R.sidecar(self.root, 'device-' + R.digest('failed-export')).mkdir(parents=True)
        def finalized(argv, **kwargs):
            self.calls.append(argv)
            value = ''
            if 'hidumper' in argv:
                value = '--ScreenCaptureServer--:------------------XCollieDfx'
            elif 'mediatool' in argv and 'query' in argv:
                value = ('find 1 result\npath\n/storage/cloud/100/files/Photo/12/VID_123.mp4\n' if '-p' in argv else
                         'find 1 result\nuri\n"file://media/Photo/12/VID_123/' + filename + '"\n')
            elif 'mediatool' in argv and 'recv' in argv:
                value = '[FAIL] open source media file failed.'
            elif 'stat' in argv:
                value = str(len(video_bytes()))
            elif argv[3:5] == ['file', 'recv']:
                Path(argv[-1]).write_bytes(video_bytes())
            return SimpleNamespace(returncode=0, stdout=value, stderr='')
        self.invoke = finalized
        result = self.run_smoke(request, 'failed-export')
        self.assertEqual('recorded', result['receipt']['video']['status'])
        self.assertEqual('direct_path', result['receipt']['video']['export_backend'])
        self.assertEqual(original, file.read_bytes())
        self.assertFalse(any('start' in row or 'click' in row for row in self.calls))
        count = len(self.calls)
        self.assertEqual('recorded', self.run_smoke(request, 'failed-export')['receipt']['video']['status'])
        self.assertEqual(count, len(self.calls))

    def test_stopped_empty_video_preserves_original_and_settles_diagnosis(self):
        request = {**self.request, 'action': {'kind': 'observe'}, 'effect': 'read_only', 'record_seconds': 5}
        file = R.sidecar(self.root, 'device-smoke-' + R.digest('empty-export') + '.json')
        filename = 'harness-' + 'a' * 32 + '.mp4'
        R.write_json(file, {'status': 'completed', 'operation_id': 'empty-export', 'context': 'context',
                            'request_sha256': R.digest(request), 'device': self.device,
                            'action': request['action'], 'effect': 'read_only', 'record_type': 'device_smoke',
                            'candidate_only': True, 'video': {'status': 'failed', 'backend': 'huawei_service',
                            'stop_confirmed': True, 'display_name': filename, 'requested_seconds': 5}})
        original = file.read_bytes()
        def empty_media(argv, **kwargs):
            self.calls.append(argv)
            value = ''
            if 'hidumper' in argv:
                value = '--ScreenCaptureServer--:------------------XCollieDfx'
            elif 'mediatool' in argv and 'query' in argv:
                value = ('find 1 result\npath\n/storage/cloud/100/files/Photo/12/VID_123.mp4\n' if '-p' in argv else
                         'find 1 result\nuri\n"file://media/Photo/12/VID_123/' + filename + '"\n')
            elif 'mediatool' in argv and 'recv' in argv:
                value = '[FAIL] open source media file failed.'
            elif 'stat' in argv:
                value = '0'
            return SimpleNamespace(returncode=0, stdout=value, stderr='')
        self.invoke = empty_media
        result = self.run_smoke(request, 'empty-export')
        self.assertEqual('completed', result['receipt']['status'])
        self.assertEqual('failed', result['receipt']['video']['status'])
        self.assertTrue(result['receipt']['video']['empty_media'])
        self.assertIn('0 bytes', result['receipt']['video']['reason'])
        self.assertEqual(original, file.read_bytes())
        count = len(self.calls)
        self.assertEqual(result['receipt'], self.run_smoke(request, 'empty-export')['receipt'])
        self.assertEqual(count, len(self.calls))
        self.assertFalse(any('start' in row for row in self.calls))

    def test_timed_out_post_swipe_layout_settles_without_replaying_action(self):
        request = {**self.request, 'action': {'kind': 'swipe', 'points': [640, 2100, 640, 1100]}}
        key = R.digest('swipe-timeout')
        file = R.sidecar(self.root, 'device-step-' + key + '.json')
        capture = self.root / 'post-swipe.jpeg'
        capture.write_bytes(b'captured-after-action')
        receipt = {'status': 'in_doubt', 'operation_id': 'swipe-timeout', 'context': 'context',
                   'request_sha256': R.digest(request), 'device': self.device,
                   'action': request['action'], 'effect': 'navigation', 'record_type': 'device_observation',
                   'action_dispatched': True, 'error': "uitest dumpLayout timed out after 2 seconds",
                   'commands': [{'argv': [self.device['hdc'], '-t', 'test', 'shell', 'uitest', 'uiInput',
                                          'swipe', '640', '2100', '640', '1100'],
                                 'exit_code': 0, 'stdout': 'No Error', 'stderr': ''}],
                   'transient_captures': [{'path': str(capture), 'sha256': R.file_hash(capture)}]}
        R.write_json(file, receipt)
        original = file.read_bytes()
        result = D.execute(R, A, self.root, self.manifest, {}, self.current, None, request,
                           'swipe-timeout', 'context', invoke=self.invoke)
        self.assertEqual('failed', result['receipt']['status'])
        self.assertEqual('command_confirmed_post_observation_missing', result['receipt']['action_outcome'])
        self.assertEqual(original, file.read_bytes())
        self.assertFalse(self.calls)
        self.assertEqual('failed', D.execute(R, A, self.root, self.manifest, {}, self.current, None,
                         request, 'swipe-timeout', 'context', invoke=self.invoke)['receipt']['status'])
        self.assertFalse(self.calls)
        self.assertEqual('completed', self.run_smoke({**self.request, 'action': {'kind': 'observe'},
                         'effect': 'read_only'}, 'observe-after-swipe')['receipt']['status'])

    def test_unconfirmed_navigation_keeps_device_locked(self):
        request = {**self.request, 'action': {'kind': 'swipe', 'points': [640, 2100, 640, 1100]}}
        file = R.sidecar(self.root, 'device-step-' + R.digest('unknown-swipe') + '.json')
        R.write_json(file, {'status': 'in_doubt', 'operation_id': 'unknown-swipe', 'context': 'context',
                            'request_sha256': R.digest(request), 'device': self.device,
                            'action': request['action'], 'effect': 'navigation', 'record_type': 'device_observation',
                            'action_dispatched': True, 'error': 'uitest dumpLayout timed out',
                            'commands': [], 'transient_captures': []})
        with self.assertRaisesRegex(ValueError, 'in doubt'):
            D.execute(R, A, self.root, self.manifest, {}, self.current, None, request,
                      'unknown-swipe', 'context', invoke=self.invoke)

    def test_post_swipe_resolution_requires_unchanged_capture(self):
        request = {**self.request, 'action': {'kind': 'swipe', 'points': [640, 2100, 640, 1100]}}
        file = R.sidecar(self.root, 'device-step-' + R.digest('changed-screenshot') + '.json')
        capture = self.root / 'changed-screenshot.jpeg'
        capture.write_bytes(b'changed')
        R.write_json(file, {'status': 'in_doubt', 'record_type': 'device_observation',
                            'operation_id': 'changed-screenshot', 'context': 'context',
                            'request_sha256': R.digest(request), 'device': self.device,
                            'action': request['action'], 'effect': 'navigation', 'action_dispatched': True,
                            'error': 'uitest dumpLayout timed out',
                            'commands': [{'argv': [self.device['hdc'], '-t', 'test', 'shell', 'uitest',
                                                   'uiInput', 'swipe', '640', '2100', '640', '1100'],
                                          'exit_code': 0, 'stdout': 'No Error'}],
                            'transient_captures': [{'path': str(capture), 'sha256': R.digest('old')}]})
        with self.assertRaisesRegex(ValueError, 'in doubt'):
            D.execute(R, A, self.root, self.manifest, {}, self.current, None, request,
                      'changed-screenshot', 'context', invoke=self.invoke)
        self.assertFalse(self.calls)

    def test_pending_recording_recovery_refuses_live_recorder(self):
        recorder = SimpleNamespace(**runpy.run_path(str(Path(H.__file__).with_name('harness_recording.py'))))
        video = {'status': 'awaiting_authorization', 'backend': 'huawei_service',
                 'display_name': 'harness-' + 'a' * 32 + '.mp4'}
        for active, pid, media in [(True, '', 'find 0 result'), (False, '123', 'find 0 result'),
                                   (False, '', 'find 1 result'), (False, '', 'unknown')]:
            def probe(argv):
                if 'hidumper' in argv:
                    return '--ScreenCaptureServer--\n' + ('-----#0: pid = 123-----\n' if active else '') + '------------------XCollieDfx'
                return pid if 'pidof' in argv else media
            with self.subTest(active=active, pid=pid, media=media), self.assertRaises(ValueError):
                recorder.reconcile_expired_authorization(video, probe)

    def test_supported_recording_requires_real_mp4_and_bounds(self):
        original = self.invoke
        def recorder(argv, **kwargs):
            if "command -v screenrecord || true" in argv:
                return SimpleNamespace(returncode=0, stdout="/system/bin/screenrecord\n", stderr="")
            if argv[3:5] == ["file", "recv"] and argv[-1].endswith(".mp4"):
                Path(argv[-1]).write_bytes(video_bytes())
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            return original(argv, **kwargs)
        self.invoke = recorder
        result = self.run_smoke({**self.request, "record_seconds": 5})
        self.assertEqual("recorded", result["receipt"]["video"]["status"])
        self.assertTrue(Path(result["receipt"]["video"]["path"]).is_file())
        with self.assertRaisesRegex(ValueError, "0..30"):
            self.run_smoke({**self.request, "record_seconds": 31}, operation="too-long")

    def test_mp4_requires_finalized_video_track_and_duration(self):
        file = self.root / 'video.mp4'
        file.write_bytes(video_bytes())
        metadata = runpy.run_path(str(Path(H.__file__).with_name('harness_recording.py')))['mp4_metadata']
        self.assertEqual(5, metadata(file)['duration_seconds'])
        for data in (b'\x00\x00\x00\x18ftypisom' + bytes(100),
                     video_bytes().replace(b'vide', b'soun'), video_bytes()[:-5]):
            file.write_bytes(data)
            with self.assertRaises(ValueError):
                metadata(file)
