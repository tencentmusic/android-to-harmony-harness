#!/usr/bin/env python3
"""Run the unchanged core from an extracted or installed team package."""
import subprocess,sys
from common import ROOT,python_path,configure_runtime_environment
if __name__=='__main__':
    configure_runtime_environment()
    raise SystemExit(subprocess.call([python_path(),str(ROOT/'skills/android-to-harmony-feature-rollout/scripts/migration_harness.py'),*sys.argv[1:]]))
