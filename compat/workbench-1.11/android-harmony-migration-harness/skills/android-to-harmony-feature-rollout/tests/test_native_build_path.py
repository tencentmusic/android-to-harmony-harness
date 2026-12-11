"""Opt-in real SDK regression: set CLOUD_NATIVE_SDK to the installed SDK root."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
import test_migration_harness as fixtures

R = fixtures.HARNESS.contract('runtime')


@unittest.skipUnless(os.name == 'nt' and os.environ.get('CLOUD_NATIVE_SDK'), 'Requires Windows and an explicit real SDK')
class NativeBuildPathTests(unittest.TestCase):
    def test_real_cmake_ninja_compiles_with_short_cache_and_unchanged_source(self):
        root = Path(tempfile.mkdtemp(prefix='native-build-path-')).resolve()
        try:
            cwd = root / 'workbench-runtime' / 'worktrees' / ('task-' + 'x' * 40) / 'harmony'
            cwd.mkdir(parents=True)
            (cwd / 'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(PathProbe C)\nadd_library(probe SHARED probe.c)\n', encoding='utf-8')
            (cwd / 'probe.c').write_text('int probe(void) { return 1; }\n', encoding='utf-8')
            sdk = Path(os.environ['CLOUD_NATIVE_SDK']) / 'default'
            native = sdk / 'openharmony/native'
            cmake = native / 'build-tools/cmake/bin/cmake.exe'
            ninja = native / 'build-tools/cmake/bin/ninja.exe'
            toolchain = sdk / 'hms/native/build/cmake/hmos.toolchain.cmake'
            base = 'component/fanxingallinone/.cxx/default/default/debug/arm64-v8a'
            results = []
            short_output = root / 'short'
            for name, destination in [('long', cwd / base / 'long'), ('short', short_output)]:
                argv = [str(cmake), '-S', str(cwd), '-B', str(destination), '-G', 'Ninja',
                        '-DCMAKE_MAKE_PROGRAM=' + str(ninja), '-DCMAKE_TOOLCHAIN_FILE=' + str(toolchain),
                        '-DOHOS_ARCH=arm64-v8a', '-DCMAKE_BUILD_TYPE=Debug',
                        '-DOHOS_SDK_NATIVE=' + str(native), '-DHMOS_SDK_NATIVE=' + str(sdk / 'hms/native')]
                log = root / (name + '.log')
                receipt = R.run_process(argv, cwd=cwd, log_path=log, progress_path=root / (name + '.json'),
                                        timeout_seconds=90)
                output = log.read_text(encoding='utf-8', errors='replace')
                results.append((receipt, output))
            self.assertNotEqual(results[0][0]['exit_code'], 0, results[0][1])
            self.assertIn('CMAKE_OBJECT_PATH_MAX', results[0][1])
            self.assertEqual(results[1][0]['exit_code'], 0, results[1][1])
            built = R.run_process([str(cmake), '--build', str(short_output)], cwd=cwd,
                log_path=root / 'compile.log', progress_path=root / 'compile.json',
                timeout_seconds=90)
            self.assertEqual(built['exit_code'], 0, (root / 'compile.log').read_text(errors='replace'))
            print('Real CMake/Ninja: long output fails; short cache configures and compiles successfully without moving source', flush=True)
        finally:
            shutil.rmtree(R.filesystem_path(root))


if __name__ == '__main__':
    unittest.main()
