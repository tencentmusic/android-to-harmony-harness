"""Keep the checked-out team package consistent with its release manifest."""
import sys
import unittest
from pathlib import Path


PACKAGE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PACKAGE / 'scripts'))

from common import integrity  # noqa: E402


class ReleaseIntegrityTests(unittest.TestCase):
    def test_tracked_release_files_match_manifest(self):
        self.assertEqual([], integrity(PACKAGE))


if __name__ == '__main__':
    unittest.main()
