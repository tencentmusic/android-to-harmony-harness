"""Platform adapters plus real cross-process behavior; native checks also ship in selftest.py."""
import errno,json,os,runpy,shutil,sys,tempfile,types,unittest
from pathlib import Path
from unittest import mock
import test_migration_harness as fixtures
H=fixtures.HARNESS
R=H.contract('runtime')

class WindowsPortabilityTests(unittest.TestCase):
    def test_build_cache_upgrade_accepts_only_complete_previous_engine_fingerprint(self):
        previous=H.BUILD_CACHE_PREDECESSOR
        receipt={'engine_files':dict(previous),'script_sha256':previous['migration_harness.py']}
        self.assertTrue(H.compatible_engine_receipt(receipt))
        receipt['engine_files']['harness_runtime.py']='0'*64
        self.assertFalse(H.compatible_engine_receipt(receipt))

    @unittest.skipUnless(os.name == 'nt', 'Windows long runtime receipt regression')
    def test_long_runtime_outcome_is_atomically_written_and_read(self):
        run=self.root/('task-'+'x'*70)/'artifacts'/'harness'
        H.filesystem_path(run).mkdir(parents=True)
        self.addCleanup(lambda: shutil.rmtree(H.filesystem_path(self.root/('task-'+'x'*70))))
        target=R.outcome_path(run,'approval-recovery')
        self.assertGreater(len(str(target))+38,260)
        R.write_json(target,{'receipt':'first'})
        R.write_json(target,{'receipt':'second'})
        self.assertEqual(R.load(target),{'receipt':'second'})
        self.assertEqual(R.file_hash(target),H.file_sha256(target))

    @unittest.skipUnless(os.name == 'nt', 'Windows extended path regression')
    def test_long_source_paths_preserve_identity_hash_and_scope(self):
        root=self.root/'source';root.mkdir()
        self.addCleanup(lambda: shutil.rmtree(H.filesystem_path(root)))
        deep=root/('segment_'*12)/('nested_'*12)/'Example.java'
        H.filesystem_path(deep.parent).mkdir(parents=True)
        H.filesystem_path(deep).write_text('class Example {}\n',encoding='utf-8')
        self.assertGreater(len(str(deep)),260)
        resolved=H.resolve_android_source(str(deep)+':1',str(root))
        self.assertEqual(resolved,deep)
        H.validate_locator_range(str(deep)+':1',resolved)
        with self.assertRaises(H.HarnessError):H.validate_locator_range(str(deep)+':2',resolved)
        source={'type':'android_source','path':str(deep),'locator':str(deep)+':1','sha256':H.file_sha256(deep)}
        self.assertEqual(H.validate_local_evidence_source(source,'android_source',str(root)),(True,''))
        source['sha256']='0'*64
        self.assertFalse(H.validate_local_evidence_source(source,'android_source',str(root))[0])
        outside=self.root/'outside.java';outside.write_text('outside',encoding='utf-8')
        with self.assertRaises(H.HarnessError):H.resolve_android_source(str(outside),str(root))
        with self.assertRaises(H.HarnessError):H.resolve_android_source('../outside.java',str(root))

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='windows-adaptation-');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()

    def test_windows_reader_writer_and_state_lock_use_same_nonblocking_byte_protocol(self):
        calls=[]
        msvcrt=types.SimpleNamespace(LK_NBLCK=2,LK_UNLCK=0)
        def locking(fd,mode,count):
            calls.append((os.lseek(fd,0,os.SEEK_CUR),mode,count))
        msvcrt.locking=locking
        # Replace this module's os binding, not the host's os.name/Path implementation.
        g=R.file_lock.__wrapped__.__globals__
        with mock.patch.dict(g,os=types.SimpleNamespace(name='nt')),mock.patch.dict(sys.modules,msvcrt=msvcrt):
            with R.inspection_lock(self.root) as acquired:self.assertTrue(acquired)
            with R.state_lock(self.root):pass
        self.assertEqual(calls,[(0,2,1),(0,0,1)]*2)
        self.assertEqual((self.root/'.harness.lock').read_bytes(),b'')

    def test_contention_is_bounded_and_unexpected_lock_error_propagates(self):
        g=R.file_lock.__wrapped__.__globals__
        with mock.patch.dict(g,_lock_byte=mock.Mock(side_effect=OSError(errno.EACCES,'busy'))):
            with R.inspection_lock(self.root) as acquired:self.assertFalse(acquired)
        with mock.patch.dict(g,_lock_byte=mock.Mock(side_effect=OSError(errno.EIO,'disk failure'))):
            with self.assertRaises(OSError):
                with R.inspection_lock(self.root):pass

    def test_windows_python_script_is_explicit_and_batch_wrapper_is_rejected(self):
        g=R.executable_argv.__globals__
        with mock.patch.dict(g,os=types.SimpleNamespace(name='nt')):
            self.assertEqual(R.executable_argv(['candidate.py','&literal']),[sys.executable,'candidate.py','&literal'])
            with self.assertRaisesRegex(ValueError,'native executable'):R.executable_argv(['tool.cmd','&calc'])

    def test_deveco_layout_handles_windows_and_macos_without_running_tools(self):
        for relative,node in [('tools','node/node.exe'),('Contents/tools','node/bin/node')]:
            home=self.root/relative.replace('/','_');tools=home/relative
            for path in (tools/node,tools/'hvigor/bin/hvigorw.js'):
                path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'synthetic tool')
            layout=R.deveco_layout(home)
            self.assertEqual(layout['build_argv_prefix'],[str(tools/node),str(tools/'hvigor/bin/hvigorw.js')])
        self.assertIsNone(R.deveco_layout(self.root/'missing'))

    def test_explicit_toolchain_keeps_hashes_and_rejects_repo_fake_tools(self):
        home=self.root/'installed DevEco';tools=home/'tools'
        for path in (tools/'node/node.exe',tools/'hvigor/bin/hvigorw.js'):
            path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'synthetic tool')
        harmony=self.root/'harmony';harmony.mkdir()
        argv=[str(tools/'node/node.exe'),str(tools/'hvigor/bin/hvigorw.js'),'--mode','module','-p','product=default','-p','buildMode=debug','assembleHap']
        with mock.patch.dict(os.environ,MIGRATION_HARNESS_DEVECO_TOOLS=json.dumps([str(tools)])):
            normalized,records=H.normalized_hvigor_command(argv,str(harmony))
            self.assertEqual(normalized,argv);self.assertEqual(len(records),2)
            self.assertTrue(all(r['sha256']==H.file_sha256(Path(r['path'])) for r in records))
            with self.assertRaises(H.HarnessError):H.normalized_hvigor_command(argv,str(self.root))
        with mock.patch.dict(os.environ,MIGRATION_HARNESS_DEVECO_TOOLS='["relative"]'):
            with self.assertRaises(H.HarnessError):H.normalized_hvigor_command(argv,str(harmony))

    def test_hdc_windows_executable_name_preserves_provenance_validation(self):
        exe=self.root/'hdc.exe';exe.write_bytes(b'synthetic executable');exe.chmod(0o755)
        self.assertEqual(H.contract('visual_provenance')._hdc(str(exe)),exe)
        renamed=self.root/'hdc.cmd';renamed.write_bytes(b'synthetic batch');renamed.chmod(0o755)
        with self.assertRaises(ValueError):H.contract('visual_provenance')._hdc(str(renamed))

    def test_unicode_archive_metadata_reads_with_explicit_utf8(self):
        path=self.root/'中文.json';R.write_json(path,{'reason':'恢复资料'})
        self.assertEqual(R.load(path),{'reason':'恢复资料'})

if __name__=='__main__':unittest.main()
