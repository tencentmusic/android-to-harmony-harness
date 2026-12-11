import runpy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from test_device_smoke import video_bytes, H, R

V = SimpleNamespace(**runpy.run_path(str(Path(H.__file__).with_name('harness_recording.py'))))


class RecordingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.record = {}
        self.calls = []
        self.active = False
        self.now = 0
        self.authorized = True
        self.stop_fails = False
        self.transfer_fails = False
        self.media_recv_fails = False
        self.media_size = len(video_bytes())

    def sleep(self, seconds):
        self.now += seconds

    def command(self, argv, cleanup=False):
        self.calls.append(argv)
        if 'bm' in argv:
            return V.ABILITY
        if 'hidumper' in argv:
            return '--ScreenCaptureServer--\n' + ('-----#0: pid = 123-----\n' if self.active else '') + '------------------XCollieDfx'
        if 'pidof' in argv:
            return '123'
        if argv[:3] == ['shell', 'aa', 'start']:
            if '--ps' in argv:
                self.active = self.authorized
            elif self.stop_fails:
                raise OSError('stop transport lost')
            else:
                self.active = False
            return 'start ability successfully.'
        if argv[:3] == ['shell', 'mediatool', 'query']:
            if not any('CustomizedFileName' in row for row in self.calls):
                return 'find 0 result\n'
            if '-p' in argv:
                return 'find 1 result\npath\n/storage/cloud/100/files/Photo/12/VID_123.mp4\n'
            return 'find 1 result\nuri\n"file://media/Photo/12/VID_123/harness-' + 'a' * 32 + '.mp4"\n'
        if argv[:3] == ['shell', 'mediatool', 'recv'] and self.media_recv_fails:
            raise ValueError('Device command reported an error; inspect recorded output')
        if argv[:3] == ['shell', 'stat', '-c']:
            return str(self.media_size) + '\n'
        if argv[:3] == ['shell', 'hilog', '-x']:
            return 'Screen capture failed. StartRecording AVRecorder Prepare failed. error code: 5400103'
        if argv[:2] == ['file', 'recv']:
            if self.transfer_fails:
                raise OSError('permission denied')
            Path(argv[-1]).write_bytes(video_bytes())
        return ''

    def execute(self):
        V.record_video(R, self.record, self.root, 'a' * 64, 5, self.command, lambda: None, self.sleep, lambda: self.now)
        return self.record['video']

    def starts(self):
        return [row for row in self.calls if row[:3] == ['shell', 'aa', 'start']]

    def test_service_start_stop_export_and_video_validation(self):
        result = self.execute()
        self.assertEqual('recorded', result['status'])
        self.assertEqual(5, result['duration_seconds'])
        self.assertTrue(result['stop_confirmed'])
        self.assertEqual(2, len(self.starts()))
        self.assertTrue(any(row[:3] == ['shell', 'mediatool', 'recv'] for row in self.calls))

    def test_existing_recording_never_toggled(self):
        self.active = True
        self.assertEqual('busy', self.execute()['status'])
        self.assertFalse(self.starts())

    def test_phone_permission_wait_does_not_toggle_or_claim_video(self):
        self.authorized = False
        self.assertEqual('awaiting_authorization', self.execute()['status'])
        self.assertTrue(self.record['recording_uncertain'])
        self.assertEqual(1, len(self.starts()))
        self.assertNotIn('path', self.record['video'])

    def test_stop_transport_failure_never_toggled_twice(self):
        self.stop_fails = True
        self.assertEqual('in_doubt', self.execute()['status'])
        self.assertTrue(self.record['recording_uncertain'])
        self.assertEqual(2, len(self.starts()))

    def test_transfer_failure_after_confirmed_stop_is_not_in_doubt(self):
        self.transfer_fails = True
        self.assertEqual('failed', self.execute()['status'])
        self.assertFalse(self.record.get('recording_uncertain'))

    def test_empty_media_reports_recorder_failure_without_restarting(self):
        self.media_recv_fails = True
        self.media_size = 0
        result = self.execute()
        self.assertEqual('failed', result['status'])
        self.assertIn('0 bytes', result['reason'])
        self.assertIn('AVRecorder Prepare failed', result['reason'])
        self.assertEqual(2, len(self.starts()))
        self.assertFalse(any(row[:2] == ['file', 'recv'] for row in self.calls))

    def test_nonempty_media_uses_read_only_path_fallback(self):
        self.media_recv_fails = True
        result = self.execute()
        self.assertEqual('recorded', result['status'])
        self.assertEqual('direct_path', result['export_backend'])
        self.assertEqual(2, len(self.starts()))
        self.assertTrue(any(row[:2] == ['file', 'recv'] and row[2].startswith('/storage/cloud/') for row in self.calls))

    def test_user_stopped_recording_must_not_start_another(self):
        original = self.sleep
        def stopped(seconds):
            original(seconds)
            if seconds == 5:
                self.active = False
        self.sleep = stopped
        self.assertEqual('recorded', self.execute()['status'])
        self.assertEqual(1, len(self.starts()))

    def test_unknown_capture_state_is_not_idle(self):
        for dump in ('', '--ScreenCaptureServer--unknown------------------XCollieDfx',
                     '--ScreenCaptureServer--:unknown------------------XCollieDfx'):
            with self.assertRaises(ValueError):
                V.capture_pids(dump)

    def test_colon_delimited_hidumper_capture_state(self):
        prefix = '--ScreenCaptureServer--:'
        suffix = '------------------XCollieDfx'
        self.assertEqual(set(), V.capture_pids(prefix + suffix))
        self.assertEqual({'123'}, V.capture_pids(prefix + '-----#0: pid = 123-----' + suffix))

    def test_delayed_cleanup_does_not_repeat_stop(self):
        original = self.command
        def delayed(argv, cleanup=False):
            result = original(argv, cleanup)
            if 'hidumper' in argv and len(self.starts()) == 2 and self.now < 40:
                return '--ScreenCaptureServer--\n-----#0: pid = 123-----\n------------------XCollieDfx'
            return result
        self.command = delayed
        self.assertEqual('recorded', self.execute()['status'])
        self.assertEqual(2, len(self.starts()))

    def test_recovery_exports_existing_video_without_replaying_action(self):
        self.stop_fails = True
        self.execute()
        self.active = False
        count = len(self.starts())
        result = V.recover_video(R, self.record, self.root, self.command)
        self.assertEqual('recorded', result['status'])
        self.assertEqual(count, len(self.starts()))
        self.active = True
        with self.assertRaisesRegex(ValueError, 'still active'):
            V.recover_video(R, self.record, self.root, self.command)
