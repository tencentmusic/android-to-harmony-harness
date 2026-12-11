"""Verify the standalone compatibility archive, not the newer repository runtime."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE / 'scripts'))
from common import integrity, read
from export_release import export_release


class WorkbenchPackageTests(unittest.TestCase):
    def test_export_is_self_contained_and_reports_the_legacy_contract(self):
        with tempfile.TemporaryDirectory(prefix='workbench-package-') as directory:
            root = Path(directory)
            receipt = export_release(root / 'release.zip')
            self.assertEqual(receipt['version'], '1.6.1')
            with zipfile.ZipFile(receipt['archive']) as archive:
                archive.extractall(root / 'extracted')
            package = root / 'extracted/android-harmony-migration-harness'
            self.assertEqual(integrity(package), [])
            manifest = read(package / 'release-files.json')
            for name in ('LICENSE', 'NOTICE.md', 'release-capabilities.json', 'START_HERE.md'):
                self.assertIn(name, manifest)
            result = subprocess.run([sys.executable, str(package / 'scripts/harness.py'), 'capabilities'],
                                    cwd=root, capture_output=True, encoding='utf-8', timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            capability = json.loads(result.stdout)
            self.assertEqual(capability['implementation_id'], 'unified-harness-v2')
            self.assertEqual(capability, read(package / 'release-capabilities.json'))
            self.assertIn('record-evidence', capability['commands'])
            self.assertIn('migration_harness.py', capability['quality_contract']['engine_files'])


if __name__ == '__main__':
    unittest.main()
