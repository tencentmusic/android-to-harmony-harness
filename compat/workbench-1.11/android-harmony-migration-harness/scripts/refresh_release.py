#!/usr/bin/env python3
"""Refresh the reviewable package manifest from this Git checkout; never install it."""
import json
import subprocess
import sys
from pathlib import Path

from common import ROOT, read, sha, write


def write_release(path, value, newline="\n"):
    pending = path.with_suffix(path.suffix + ".refresh-tmp")
    try:
        with pending.open("w", encoding="utf-8", newline=newline) as stream:
            stream.write(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def refresh(root=ROOT):
    root = Path(root).resolve()
    repository = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], cwd=root, text=True).strip())
    relative = root.relative_to(repository)
    core = root / "skills/android-to-harmony-feature-rollout/scripts/migration_harness.py"
    result = subprocess.run([sys.executable, str(core), "capabilities"], capture_output=True, encoding="utf-8", check=True)
    capabilities = json.loads(result.stdout)
    write_release(root / "release-capabilities.json", capabilities)
    provenance = read(root / "source-provenance.json")
    provenance.update(core_engine_modified=True, maintenance_source="compat/workbench-1.11 in android-to-harmony-harness",
                      legacy_source_commit="52251032e501ffc572fdc02b9aff51b6e0c756ad",
                      workbench_source_commit="b6d3ca378707893070394999a8e7ec65aad1d913",
                      maintenance_contract="Local fix branch -> tests -> PR to main -> consumer pull/install",
                      current_engine_files=capabilities["quality_contract"]["engine_files"])
    write(root / "source-provenance.json", provenance)
    listed = subprocess.check_output(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", str(relative)], cwd=repository)
    paths = sorted({Path(p.decode("utf-8")).relative_to(relative) for p in listed.split(b"\0") if p})
    paths = [p for p in paths if p.name != "release-files.json" and p.suffix != ".pyc"
             and not set(p.parts) & {".venv", ".local", "__pycache__"} and (root / p).is_file()]
    if any((root / p).is_symlink() for p in paths):
        raise ValueError("Release cannot contain symlinks")
    manifest = {p.as_posix(): sha(root / p) for p in paths}
    write_release(root / "release-files.json", manifest, newline="\r\n")
    return {"files": len(manifest), "engine_modules": len(capabilities["quality_contract"]["engine_files"]),
            "commands": len(capabilities["commands"]), "installed": False}


if __name__ == "__main__":
    print(json.dumps(refresh(), ensure_ascii=False, indent=2))
