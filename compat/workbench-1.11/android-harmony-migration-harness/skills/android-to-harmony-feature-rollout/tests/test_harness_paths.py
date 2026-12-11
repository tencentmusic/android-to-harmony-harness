"""Portable paths for unit tests (DevEco/Hvigor stubs)."""
from __future__ import annotations

import json
import os
from pathlib import Path

_FIXTURES = Path(__file__).resolve().parent / "fixtures"
_HVIGORW_STUB = _FIXTURES / "hvigorw"


def ensure_hvigorw_stub() -> Path:
    _FIXTURES.mkdir(exist_ok=True)
    if not _HVIGORW_STUB.is_file():
        _HVIGORW_STUB.write_text("harness-test-hvigorw-stub\n", encoding="utf-8")
    return _HVIGORW_STUB.resolve()


def _register_fixture_tools_root() -> None:
    """Allow synthetic build receipts to reference tests/fixtures/hvigorw."""
    root = str(_FIXTURES.resolve())
    raw = os.environ.get("MIGRATION_HARNESS_DEVECO_TOOLS", "").strip()
    if not raw:
        os.environ["MIGRATION_HARNESS_DEVECO_TOOLS"] = json.dumps([root])
        return
    try:
        paths = json.loads(raw)
    except json.JSONDecodeError:
        return
    if not isinstance(paths, list) or root in paths:
        return
    paths.append(root)
    os.environ["MIGRATION_HARNESS_DEVECO_TOOLS"] = json.dumps(paths)


def test_hvigorw_path() -> str:
    """Path passed to synthetic build receipts; override with HARNESS_TEST_HVIGORW."""
    override = os.environ.get("HARNESS_TEST_HVIGORW", "").strip()
    if override:
        path = Path(override).expanduser().resolve(strict=True)
        _register_fixture_tools_root()
        return str(path)
    stub = ensure_hvigorw_stub()
    _register_fixture_tools_root()
    return str(stub)


_register_fixture_tools_root()
ensure_hvigorw_stub()
