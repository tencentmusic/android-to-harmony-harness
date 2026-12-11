#!/usr/bin/env python3
"""Persistent quality gates for Android-to-Harmony feature migrations.

The harness never decides product semantics. It derives the highest defensible
migration phase from a small set of evidence artifacts and the current Git
snapshots. Agents and developers fill the artifacts; this module validates them.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import re
import runpy
import shlex
import shutil
import subprocess
import time
import sys
import uuid
import zipfile
from contextlib import contextmanager, redirect_stdout
from contextvars import ContextVar
from functools import wraps
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from types import SimpleNamespace
from urllib.parse import urlparse



HARNESS_PROTOCOL_VERSION = 1
HARNESS_IMPLEMENTATION_ID = "unified-harness-v2"
HARNESS_QUALITY_VERSION = 1
MCP_POLICY_WIKI_FIRST = "wiki_first_then_codegraph_then_targeted_local"
MCP_POLICY_LEGACY = "local_first_then_targeted_remote"
ACCEPTED_MCP_POLICIES = frozenset({MCP_POLICY_WIKI_FIRST, MCP_POLICY_LEGACY})
DEFAULT_MCP_POLICY = MCP_POLICY_WIKI_FIRST
_FXWIKI_MODULE: Any = None
ENGINE_FILES = (
    "migration_harness.py", "harness_review.py", "harness_execution.py",
    "harness_visual_provenance.py", "harness_runtime.py", "harness_delivery.py",
    "harness_acceptance.py", "harness_device.py", "harness_preflight.py", "harness_recording.py",
)
_CONTRACT_MODULES: dict[str, Any] = {}
_OWNED_RUN_LOCKS = ContextVar("harness_owned_run_locks", default=())
_CURRENT_OPERATION = ContextVar("harness_current_operation", default=None)


def fxwiki_api() -> Any:
    global _FXWIKI_MODULE
    if _FXWIKI_MODULE is None:
        _FXWIKI_MODULE = SimpleNamespace(
            **runpy.run_path(str(Path(__file__).resolve().with_name("harness_fxwiki.py")))
        )
    return _FXWIKI_MODULE


def contract(name: str) -> Any:
    """Load siblings by canonical path, including through the legacy runpy shim."""
    if name not in {"review", "execution", "visual_provenance", "runtime", "delivery", "acceptance", "device", "preflight"}:
        raise ValueError(f"Unknown Harness contract: {name}")
    if name not in _CONTRACT_MODULES:
        path = Path(__file__).resolve().with_name(f"harness_{name}.py")
        _CONTRACT_MODULES[name] = SimpleNamespace(**runpy.run_path(str(path)))
    return _CONTRACT_MODULES[name]


def engine_fingerprint() -> dict[str, str]:
    root = Path(__file__).resolve().parent
    return {name: file_sha256(root / name) for name in ENGINE_FILES}
# Audited release compatibility: the full four-module fingerprint must match.
# Receipt contents, source/package/tool/image hashes and current validators still apply.
# Never add task-specific hashes or mutate historical receipts to obtain a pass.
COMPATIBLE_ENGINE_RELEASES = ({'migration_harness.py': '5473217c8db26001d41021a8994bd2ee19b9577d9776ee929bde1cb9de3aa2f0', 'harness_visual_provenance.py': 'ce01cb37e455cc6105da15d16c5d9e85bd5025453a9929511a81f8881d380c10', 'harness_execution.py': '44a8b35d70d3a496b37ebf22ed048479f368a5f06a17f332a7a4a1a62567e5f7', 'harness_review.py': '9f992cbec33a5e1a806999343254bfde5327bb950ea5afa2813935f7f889dc1f'},)

COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, {'migration_harness.py': '4844342285cc475874980eb4136f28c7f04a5915180fca52d21c330b3b453a54', 'harness_review.py': '1ddf8dc1531d32d5ecffcaccbbe0d05d5be4d46897fc9a93bb3db52f42edff98', 'harness_execution.py': '44a8b35d70d3a496b37ebf22ed048479f368a5f06a17f332a7a4a1a62567e5f7', 'harness_visual_provenance.py': 'ce01cb37e455cc6105da15d16c5d9e85bd5025453a9929511a81f8881d380c10'})


# Scheduling-only upgrade: preserve the complete audited bounded-runner release.
BOUNDED_RUNNER_RELEASE = {'migration_harness.py': '48ad0649222d2743f0b2d9fa3e0333eb42655c4c4d5b8e38373b85be6f44b593', 'harness_review.py': '5aed3943bce8f161929f0b71da43d4082bcf52131be6707a0ac48b306265d40f', 'harness_execution.py': '44a8b35d70d3a496b37ebf22ed048479f368a5f06a17f332a7a4a1a62567e5f7', 'harness_visual_provenance.py': 'ce01cb37e455cc6105da15d16c5d9e85bd5025453a9929511a81f8881d380c10', 'harness_runtime.py': 'ecb266655cfcc183038b5d55975a26439636e237a8daa038eb736175f75ed73e'}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, BOUNDED_RUNNER_RELEASE)

# Runtime coordination changed; the audited evidence validators remain strict.
CORE_PREDECESSOR_RELEASE = {'migration_harness.py': '0ac03af10929418ccdc6947fb6c2a3a818019a8bcc4e98fed0792740026af24e', 'harness_review.py': '86e782a286fc279f05c4e5e827a9ecd22070a5f09554eafde28a563609d6f04f', 'harness_execution.py': '44a8b35d70d3a496b37ebf22ed048479f368a5f06a17f332a7a4a1a62567e5f7', 'harness_visual_provenance.py': 'ce01cb37e455cc6105da15d16c5d9e85bd5025453a9929511a81f8881d380c10', 'harness_runtime.py': 'ecb266655cfcc183038b5d55975a26439636e237a8daa038eb736175f75ed73e'}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, CORE_PREDECESSOR_RELEASE)

# 存量流程回归通过后，保留上一版完整引擎指纹；不改写历史收据。
FEATURE_DELIVERY_PREDECESSOR = {'migration_harness.py': '608b571a29a35fcc7be134fdf56ef8a74799f20c301a0d34b6089a2fc72af99a', 'harness_review.py': '61b047075d89a6f3b0a8edce4a1d8f1beb520e6eaa24f58c235da427c41cbc1a', 'harness_execution.py': '44a8b35d70d3a496b37ebf22ed048479f368a5f06a17f332a7a4a1a62567e5f7', 'harness_visual_provenance.py': 'ce01cb37e455cc6105da15d16c5d9e85bd5025453a9929511a81f8881d380c10', 'harness_runtime.py': '205aa76cf18e9c7112a7e8672012701b2e24bf891ce687f27792bdcd3ca2654f'}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, FEATURE_DELIVERY_PREDECESSOR)
# 1.4.0 完整六模块指纹；保留原收据，范围与原始来源继续按当前规则复核。
FEATURE_DELIVERY_140_RELEASE = {'migration_harness.py': '82c44252eb6e4ecec29007043957076c571d5737f3ab5232a0317ed54ea4a9fd', 'harness_review.py': 'a596e4d975a8ad2739b34b33f66cc253928210a5e97e38ab1a9ef5367a0ca660', 'harness_execution.py': '44a8b35d70d3a496b37ebf22ed048479f368a5f06a17f332a7a4a1a62567e5f7', 'harness_visual_provenance.py': 'ce01cb37e455cc6105da15d16c5d9e85bd5025453a9929511a81f8881d380c10', 'harness_runtime.py': '205aa76cf18e9c7112a7e8672012701b2e24bf891ce687f27792bdcd3ca2654f', 'harness_delivery.py': '2bee54a6a36759997d4a9e0d3eb02029238594eecf6485c9c1f33fc50faef606'}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, FEATURE_DELIVERY_140_RELEASE)

# 1.4.1 receipts retain their original bytes; all current evidence checks still apply.
WINDOWS_PREDECESSOR_RELEASE = {'migration_harness.py': '591319f13eed5cc6675214ceb7583f49cb61b8b957eaf13cfdc1e444a1f515f5', 'harness_review.py': 'a596e4d975a8ad2739b34b33f66cc253928210a5e97e38ab1a9ef5367a0ca660', 'harness_execution.py': '44a8b35d70d3a496b37ebf22ed048479f368a5f06a17f332a7a4a1a62567e5f7', 'harness_visual_provenance.py': 'ce01cb37e455cc6105da15d16c5d9e85bd5025453a9929511a81f8881d380c10', 'harness_runtime.py': '205aa76cf18e9c7112a7e8672012701b2e24bf891ce687f27792bdcd3ca2654f', 'harness_delivery.py': '2f548f37cab1e3ca9974d02d8ddc2715fdf58f9d82ecc48bd7777d601160dbd3'}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, WINDOWS_PREDECESSOR_RELEASE)

# Pre-portability maintenance snapshot, independently revalidated with unchanged historical bytes.
WINDOWS_MAINTENANCE_PREDECESSOR = {'migration_harness.py': '076f5acf2d58bfe3a92d3213123566d9e1ccd119dea77fadc43a4d32ac92b5ca', 'harness_review.py': '2578f8fcf1fd4743f04fdabf8e1c6c6ebc5d7714893108120b63a3e40258bfd4', 'harness_execution.py': '44a8b35d70d3a496b37ebf22ed048479f368a5f06a17f332a7a4a1a62567e5f7', 'harness_visual_provenance.py': 'ce01cb37e455cc6105da15d16c5d9e85bd5025453a9929511a81f8881d380c10', 'harness_runtime.py': '205aa76cf18e9c7112a7e8672012701b2e24bf891ce687f27792bdcd3ca2654f', 'harness_delivery.py': '4702a411863c2f18d91ccfc49f86e7ba89b9cf9cfdd7eb0b1312ce9b0be1612d'}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, WINDOWS_MAINTENANCE_PREDECESSOR)

# Team 1.5.0: additive scheduling only; historical source/package validators still run.
PREFLIGHT_PREDECESSOR = {
    "migration_harness.py": "7c4b5d110c8b58aee42ff1c6706bf978a7f60f87b4a94efa1f5360cec19c4df5",
    "harness_review.py": "593b144d9dc0472d452ccd61b5f8c11ccdba4971d7de934457b96856aa8e17eb",
    "harness_execution.py": "44a8b35d70d3a496b37ebf22ed048479f368a5f06a17f332a7a4a1a62567e5f7",
    "harness_visual_provenance.py": "124ed617b012e1c8048fd27beb61bdfa8cd12ccf5f04c6031e3e3d72835b8499",
    "harness_runtime.py": "473f77aae578d4c269de85125ee16ca7bfd885e6248d086ac260f7b89a44ef9a",
    "harness_delivery.py": "1b838a084be5df85c4a9c83fa1b6f972eb54d45fbb24ff2e9d85fd6622e96852",
}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, PREFLIGHT_PREDECESSOR)

# Presentation-only upgrade; preserve preceding receipts and recheck their metrics.
VISUAL_REPORT_PREDECESSOR = {
    "migration_harness.py": "b9ef1917d60579d4e5db60bf251b6102e079aa460e3d8b30fe72230d1e8b2755",
    "harness_review.py": "593b144d9dc0472d452ccd61b5f8c11ccdba4971d7de934457b96856aa8e17eb",
    "harness_execution.py": "44a8b35d70d3a496b37ebf22ed048479f368a5f06a17f332a7a4a1a62567e5f7",
    "harness_visual_provenance.py": "124ed617b012e1c8048fd27beb61bdfa8cd12ccf5f04c6031e3e3d72835b8499",
    "harness_runtime.py": "473f77aae578d4c269de85125ee16ca7bfd885e6248d086ac260f7b89a44ef9a",
    "harness_delivery.py": "1b838a084be5df85c4a9c83fa1b6f972eb54d45fbb24ff2e9d85fd6622e96852",
    "harness_acceptance.py": "0564e62f96a8b0b3d0f6dc040892b343db0a79f7598a20fac52727df3d27377d",
    "harness_device.py": "c157969a2513408e9faf038eac1ac84c0d8664c81087559c3e8ed728215c8ee6",
    "harness_preflight.py": "27aed7484dd3362e0d8b59b06f5b695ee4874d46a6579b615c4fd795a6927b76",
}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, VISUAL_REPORT_PREDECESSOR)

# External build-cache support; historical evidence bytes and validators are unchanged.
BUILD_CACHE_PREDECESSOR = {
    "migration_harness.py": "b2251b9d224cb6a8c05ea3e64fd3dc2a677a731c1014ca285ab5a4deb0889a0c",
    "harness_review.py": "593b144d9dc0472d452ccd61b5f8c11ccdba4971d7de934457b96856aa8e17eb",
    "harness_execution.py": "44a8b35d70d3a496b37ebf22ed048479f368a5f06a17f332a7a4a1a62567e5f7",
    "harness_visual_provenance.py": "124ed617b012e1c8048fd27beb61bdfa8cd12ccf5f04c6031e3e3d72835b8499",
    "harness_runtime.py": "8980b69ea81f617bef4f1906ee7883d083ab0218860380f1e3bcba288b1ba324",
    "harness_delivery.py": "1b838a084be5df85c4a9c83fa1b6f972eb54d45fbb24ff2e9d85fd6622e96852",
    "harness_acceptance.py": "0564e62f96a8b0b3d0f6dc040892b343db0a79f7598a20fac52727df3d27377d",
    "harness_device.py": "c157969a2513408e9faf038eac1ac84c0d8664c81087559c3e8ed728215c8ee6",
    "harness_preflight.py": "27aed7484dd3362e0d8b59b06f5b695ee4874d46a6579b615c4fd795a6927b76",
}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, BUILD_CACHE_PREDECESSOR)

# Location-only upgrade: preserve existing evidence, not task-specific approval hashes.
RELOCATION_PREDECESSOR = {**BUILD_CACHE_PREDECESSOR,
    "migration_harness.py": "0ee09edcb73602dbf060b61da248b717dcfed9f43a4c03ad8f16e30b9d581633",
    "harness_runtime.py": "3c03f8a150c9f0faf0039f7b2ca04e15e364ee7420ff8b9042611863a337d52a"}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, RELOCATION_PREDECESSOR)

# Output-location and failure-reporting upgrade; approval validators are unchanged.
BUILD_OUTPUT_PREDECESSOR = {**RELOCATION_PREDECESSOR,
    "migration_harness.py": "ff6df3060ba82ea49a6c8cd02eebc9beda75535461d00bf31e34d969c1a9ef60"}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, BUILD_OUTPUT_PREDECESSOR)

# Additive diagnostic observations do not replace any formal quality validator.
DEVICE_SMOKE_PREDECESSOR = {**BUILD_OUTPUT_PREDECESSOR,
    "migration_harness.py": "cca9f4d813a2b331eda8656bd5b205704a50b5f2bbd5bb172b7b8b7f3ea2da43"}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, DEVICE_SMOKE_PREDECESSOR)

# Recording-only adapter upgrade; prior approvals still undergo current validators.
SYSTEM_RECORDING_PREDECESSOR = {**DEVICE_SMOKE_PREDECESSOR,
    "migration_harness.py": "cc8e190435f05952a3c290a3ac58b82167e61510183fed8abc9a30b5525b64a8",
    "harness_device.py": "98e8135955770b64d62767ff85b44827dde0c674842dc77d4fac4a9e29219be8",
    "harness_visual_provenance.py": "fb0a7bbe9f9786cc8d54df467286fb0c15334224861ce1dade948be182dd3e84"}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, SYSTEM_RECORDING_PREDECESSOR)

# Additive diagnostic dismissal; historical quality validators and receipts are unchanged.
DEVICE_DISMISS_PREDECESSOR = {**SYSTEM_RECORDING_PREDECESSOR,
    "migration_harness.py": "557211fa3717d0a1153647861a22b3ce6585625d24e69c46b8870dd454f4dd7e",
    "harness_device.py": "29395ae5ce4a6357cf1ff63b087898ef0e8c3fb2e0bee16555494660b980ab86",
    "harness_recording.py": "fa76b716b3b22bbb5ccbd5be13bd82b19de26ca653441e9bca80d9acd3d32f13"}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, DEVICE_DISMISS_PREDECESSOR)

# Read-only expired recording reconciliation; no quality validator or receipt is changed.
RECORDING_RECOVERY_PREDECESSOR = {**DEVICE_DISMISS_PREDECESSOR,
    "migration_harness.py": "26539d4b7134bb54c42d7aa22268af74597f8564711fdffbd1aa8072dd91ffee",
    "harness_device.py": "61e004a91271fff5c2544bab20192aef2da34b7e15452f14e41bcacc08800911"}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, RECORDING_RECOVERY_PREDECESSOR)

# Report scheduling and read-only capture preservation; evidence validators stay strict.
INDEPENDENT_VISUAL_PREDECESSOR = {**RECORDING_RECOVERY_PREDECESSOR,
    "migration_harness.py": "0935ea261a3e1a485e3b6abfe5c830ead4328207a4a891dc68dacbef85d7c176",
    "harness_device.py": "c78817c56712c7f2bd08df75289ede5da7a493831c2b468fb45e2aeec86b00df",
    "harness_recording.py": "67d66d7981efcb477c5ab261634a92bad3ac9fc6cfb042805330bd2f00e3cc6e"}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, INDEPENDENT_VISUAL_PREDECESSOR)

# Screen timeout readback compatibility only; acceptance evidence remains unchanged.
SCREEN_TIMEOUT_PREDECESSOR = {**INDEPENDENT_VISUAL_PREDECESSOR,
    "migration_harness.py": "cd75df85f9fd0df067272cfeac4cbf0d473361532730faeaa7f676e78ac2b9c6"}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, SCREEN_TIMEOUT_PREDECESSOR)

# Test-scope exclusions are explicit human records; existing evidence is still validated.
TEST_EXCLUSION_PREDECESSOR = {**SCREEN_TIMEOUT_PREDECESSOR,
    "migration_harness.py": "14f3ca421d2b6c828eefe77ba0562af07aad488786fdca4309e60e557d0dc856",
    "harness_device.py": "0a8159f36d376398ab9e66bee45f5eb05e4d782a7d8bdcec548b74ee0039ee48"}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, TEST_EXCLUSION_PREDECESSOR)

# Only declared artifact-root resolution changed; retain prior bytes and validate hashes.
VISUAL_ARTIFACT_ROOT_PREDECESSOR = {**TEST_EXCLUSION_PREDECESSOR,
    "migration_harness.py": "a646502cc6c9898a5d8999aab6640313f823272d8d25a8bf28185badea6407e2",
    "harness_review.py": "942ce23b30397f7fff52419a75abe7261d85bb22ffdf36c0448a1b9b2353d421"}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, VISUAL_ARTIFACT_ROOT_PREDECESSOR)

# Preserve current-build receipts while the visual review order is relaxed;
# every existing artifact is still validated by the current rules.
PRE_VISUAL_REVIEW_RELEASE = {**VISUAL_ARTIFACT_ROOT_PREDECESSOR,
    "migration_harness.py": "0da5712da3d667fb3254614c6ced95173667ef423fb473bb37d4a19c432a17e1",
    "harness_device.py": "51d784c98318d28d48f27fa66ae73802b3deebc713bdc8179c2a11f661fb7d53",
    "harness_recording.py": "f4ae9216f02b642d075c45cd52410e32bb238c4e96db2cf59792981bf26d9cd8"}
COMPATIBLE_ENGINE_RELEASES = (*COMPATIBLE_ENGINE_RELEASES, PRE_VISUAL_REVIEW_RELEASE)

def compatible_engine_receipt(receipt: Any) -> bool:
    if not isinstance(receipt, dict):
        return False
    fingerprint = receipt.get("engine_files")
    return (isinstance(fingerprint, dict)
            and receipt.get("script_sha256") == fingerprint.get("migration_harness.py")
            and (fingerprint == engine_fingerprint() or fingerprint in COMPATIBLE_ENGINE_RELEASES))


SUPPORTED_PROTOCOL_VERSIONS = {HARNESS_PROTOCOL_VERSION}
SCHEMA_VERSION = 3
READABLE_SCHEMA_VERSIONS = {1, 2, SCHEMA_VERSION, 4}
WRITABLE_SCHEMA_VERSIONS = {SCHEMA_VERSION, 4}
PHASES = (
    "initialized",
    "context_ready",
    "evidence_ready",
    "scope_approved",
    "ui_prototype_approved",
    "implemented",
    "wired",
    "build_passed",
    "device_smoke_passed",
    "visual_parity_passed",
    "functional_parity_passed",
    "delivery_ready",
)
PHASE_ALIASES = {
    "device_verified": "device_smoke_passed",
    "android_equivalent": "functional_parity_passed",
}
CLAIM_LEVEL = {
    "initialized": "未开始",
    "context_ready": "已建立上下文",
    "evidence_ready": "已分析",
    "scope_approved": "范围已批准",
    "ui_prototype_approved": "UI 原型已批准或不适用",
    "implemented": "已编码",
    "wired": "路径可达",
    "build_passed": "构建通过",
    "device_smoke_passed": "设备冒烟通过",
    "visual_parity_passed": "实现后视觉通过",
    "functional_parity_passed": "功能对齐验证通过",
    "delivery_ready": "迁移交付就绪",
}
ARTIFACTS = {
    "manifest": "manifest.json",
    "evidence": "evidence-ledger.json",
    "parity": "parity-matrix.json",
    "traceability": "traceability-map.json",
    "verification": "verification-report.json",
}
JOURNAL_FILENAME = "harness-events.jsonl"
JOURNAL_VERSION = 1
ADAPTER_PROTOCOL_VERSION = 1
PACKAGE_SET_SCHEMA_VERSION = 1
EVIDENCE_COVERAGE = (
    "center_condition_and_callers",
    "entry_and_ui_states",
    "interaction_and_gesture_semantics",
    "api_socket_and_state",
    "dynamic_edges_and_lifecycle",
    "resources_and_routes",
    "harmony_current_capability",
    "recording_or_screenshot_states",
)
ALLOWED_STRATEGIES = {"equivalent", "degrade", "forbid", "defer"}
UI_REVIEW_STATUSES = {"pending", "approved", "rejected", "not_applicable"}
UI_SOURCE_ROLES = {
    "controller",
    "layout",
    "renderer",
    "resources_drawable",
    "resources_values",
}
DELIVERY_ROLES = {
    "scope",
    "requirements",
    "technical_plan",
    "acceptance_report",
}
VISUAL_POLICY_VERSION = 2
VISUAL_METRIC_POLICIES = {
    "masked-windowed-ssim+mae": {
        "minimum_ssim": 0.85,
        "maximum_normalized_mae": 0.12,
    },
}
VISUAL_METRICS = set(VISUAL_METRIC_POLICIES)
GATE_VERSIONS = {
    "ui_review": 2,
    "post_implementation_visual": 1,
    "visual_comparison_policy": VISUAL_POLICY_VERSION,
    "change_scope": 1,
    "interaction_contract": 1,
    "execution_discipline": 1,
    "delivery": 1,
}
PUBLIC_COMMANDS = (
    "capabilities",
    "runtime",
    "render-docs",
    "visual-preflight",
    "adapter-capabilities",
    "run-adapter",
    "capture-screen",
    "start",
    "resume",
    "review-ui",
    "run-build",
    "compare-visual",
    "review-visual",
    "status",
    "verify",
    "finalize",
    "record-context",
    "record-evidence",
    "record-parity",
    "record-change",
    "record-static",
    "record-device",
    "record-functional",
    "record-package-set",
    "adapter-validate",
    "adapter-run",
)
RECORD_COMMANDS = {
    "record-context": ("manifest", "code_intelligence"),
    "record-evidence": ("evidence", None),
    "record-parity": ("parity", None),
    "record-change": ("traceability", None),
    "record-static": ("verification", "static"),
    "record-device": ("verification", "device"),
    "record-functional": ("verification", "functional"),
    "record-package-set": ("verification", "package_set"),
}
JOURNALED_MUTATION_COMMANDS = {
    "run-adapter",
    "capture-screen",
    "review-ui",
    "run-build",
    "compare-visual",
    "review-visual",
    "finalize",
}
ADAPTER_CAPABILITIES = {
    "android-discovery",
    "resource-conversion",
    "ui-generation",
    "code-generation",
    "build",
    "device-test",
    "functional-test",
}
IMPLEMENTATION_ADAPTER_CAPABILITIES = {
    "resource-conversion", "ui-generation", "code-generation",
}
AUTOMATIC_OPERATION_ID_COMMANDS = {"run-adapter", "capture-screen", "run-build"}
DEFAULT_MAX_CHANGED_FILES = 80
HOMETRANS_ADAPTER_PROTOCOL_VERSION = 1
HOMETRANS_REQUEST_SCHEMA_VERSION = 1
HOMETRANS_MINIMUM_VERSION = (0, 1, 20)
HOMETRANS_ACTION = "convert-pipeline"
HOMETRANS_REQUIRED_INPUTS = (
    "android_project_dir",
    "harmony_project_dir",
    "spec_file_path",
)
HOMETRANS_OPTIONAL_INPUTS = (
    "assets_output_path",
    "test_case_path",
    "pre_test_case_path",
    "max_rounds_review",
    "max_rounds_test",
    "skip_test",
)
FAILED_STATUSES = {"failed", "rejected"}
TRUSTED_DEVECO_TOOLS_ROOTS = (
    Path("/Applications/DevEco-Studio.app/Contents/tools"),
)
_TOOL_HASH_CACHE: dict[tuple[str, int, int], str] = {}


class HarnessError(RuntimeError):
    pass


@dataclass
class GateResult:
    phase: str
    claim_level: str
    blockers: list[dict[str, str]]
    delivery_blockers: list[dict[str, str]]
    warnings: list[dict[str, str]]
    next_actions: list[str]
    snapshots: dict[str, dict[str, Any]]
    disposition: str
    gates: dict[str, Any]
    review_package: str = ""
    recovery: dict[str, Any] = field(default_factory=dict)
    runtime: dict[str, Any] = field(default_factory=dict)
    schema_version: int = SCHEMA_VERSION

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "phase": self.phase,
            "claim_level": self.claim_level,
            "blockers": self.blockers,
            "delivery_blockers": self.delivery_blockers,
            "warnings": self.warnings,
            "next_actions": self.next_actions,
            "next": self.next_actions[0] if self.next_actions else None,
            "execution_discipline": {
                "must_follow_next": True,
                "checkpoint_after_each_batch": True,
                "resume_after_interruption_or_compaction": True,
            },
            "current_snapshots": self.snapshots,
            "workflow_status": self.disposition,
            "gates": self.gates,
            "review_package": self.review_package,
            "recovery": self.recovery,
            "runtime": self.runtime,
        }


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def run_git(root: Path, *args: str, binary: bool = False) -> str | bytes:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise HarnessError(f"Git snapshot failed for {root}: {detail}")
    return result.stdout if binary else result.stdout.decode("utf-8", errors="replace").strip()


def git_is_ancestor(root: Path, ancestor: str, descendant: str) -> bool:
    if not nonempty(ancestor) or not nonempty(descendant):
        return False
    result = subprocess.run(
        ["git", "-C", str(root), "merge-base", "--is-ancestor", ancestor, descendant],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def pathspec_excluding(root: Path, excluded_root: str | None) -> tuple[str, ...]:
    if not excluded_root:
        return ("--", ".")
    excluded = Path(excluded_root).expanduser().resolve(strict=False)
    try:
        relative = excluded.relative_to(root).as_posix()
    except ValueError:
        return ("--", ".")
    return (
        "--", ".",
        f":(exclude,top){relative}",
        f":(exclude,top){relative}/**",
    )


def worktree_fingerprint(root: Path, excluded_root: str | None = None) -> str:
    digest = hashlib.sha256()
    pathspec = pathspec_excluding(root, excluded_root)
    digest.update(run_git(
        root, "status", "--porcelain=v1", "-z", "--untracked-files=all", *pathspec, binary=True
    ))
    digest.update(run_git(
        root, "diff", "--binary", "--no-ext-diff", "HEAD", *pathspec, binary=True
    ))
    untracked = run_git(
        root, "ls-files", "--others", "--exclude-standard", "-z", *pathspec, binary=True
    )
    assert isinstance(untracked, bytes)
    for raw_name in sorted(name for name in untracked.split(b"\0") if name):
        digest.update(raw_name)
        candidate = root / raw_name.decode("utf-8", errors="surrogateescape")
        if candidate.is_symlink():
            digest.update(os.readlink(candidate).encode("utf-8", errors="surrogateescape"))
        elif candidate.is_file():
            with candidate.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
    return digest.hexdigest()


def logical_source_root(top: Path) -> str:
    admin = Path(str(run_git(top, "rev-parse", "--absolute-git-dir"))).resolve()
    receipt = admin / "migration-harness-source-location.json"
    if not receipt.exists():
        return str(top)
    if receipt.is_symlink() or receipt.stat().st_nlink != 1:
        raise HarnessError("Source relocation receipt must be a regular private Git metadata file")
    data = read_json(receipt)
    if not isinstance(data, dict):
        raise HarnessError("Invalid source relocation receipt")
    unsigned = {key: value for key, value in data.items() if key != "sha256"}
    try:
        logical = Path(data["logical_root"])
        physical = Path(data["physical_root"])
        common = Path(str(run_git(top, "rev-parse", "--path-format=absolute", "--git-common-dir"))).resolve()
        valid = (data.get("schema_version") == 1 and data.get("sha256") == canonical_sha256(unsigned)
                 and logical.is_absolute() and physical.is_absolute()
                 and logical.resolve(strict=True) == top and physical.resolve(strict=True) == top
                 and data.get("git_dir") == str(admin) and data.get("common_dir") == str(common))
    except (KeyError, TypeError, OSError, ValueError):
        valid = False
    if not valid:
        raise HarnessError("Source relocation identity or historical path changed; operator recovery required")
    return str(logical)


def repo_snapshot(root_value: str, excluded_root: str | None = None) -> dict[str, Any]:
    root = Path(root_value).expanduser().resolve(strict=True)
    top = Path(str(run_git(root, "rev-parse", "--show-toplevel"))).resolve()
    branch = str(run_git(top, "branch", "--show-current")) or "DETACHED"
    pathspec = pathspec_excluding(top, excluded_root)
    status = str(run_git(top, "status", "--short", "--untracked-files=all", *pathspec))
    return {
        "root": logical_source_root(top),
        "branch": branch,
        "head": str(run_git(top, "rev-parse", "HEAD")),
        "worktree_dirty": bool(status),
        "worktree_fingerprint": worktree_fingerprint(top, excluded_root),
    }


def validate_artifact_root(
    harmony_root_value: str,
    artifact_root_value: str,
    run_dir_value: str,
    harmony_target_value: str,
    android_root_value: str | None = None,
) -> Path:
    harmony_root = Path(harmony_root_value).expanduser().resolve(strict=True)
    artifact_root = Path(artifact_root_value).expanduser().resolve(strict=False)
    run_dir = Path(run_dir_value).expanduser().resolve(strict=False)
    raw_harmony_target = Path(harmony_target_value).expanduser()
    if not raw_harmony_target.is_absolute():
        raise HarnessError("Harmony target must be an absolute path")
    harmony_target = raw_harmony_target.resolve(strict=False)
    android_root = (
        Path(android_root_value).expanduser().resolve(strict=True)
        if android_root_value
        else None
    )
    if artifact_root.exists() and not artifact_root.is_dir():
        raise HarnessError("manifest.artifact_root must be a directory")
    if artifact_root == harmony_root:
        raise HarnessError("manifest.artifact_root cannot equal the Harmony repository root")
    if harmony_target != harmony_root and harmony_root not in harmony_target.parents:
        raise HarnessError("Harmony target must live inside the Harmony repository")
    if run_dir != artifact_root and artifact_root not in run_dir.parents:
        raise HarnessError("Harness run_dir must live under manifest.artifact_root")
    for source_root, label in ((harmony_root, "Harmony"), (android_root, "Android")):
        if source_root is None:
            continue
        if artifact_root == source_root or artifact_root in source_root.parents:
            raise HarnessError(
                f"manifest.artifact_root cannot equal or contain the {label} repository root"
            )
    if android_root is not None and (
        artifact_root == android_root or android_root in artifact_root.parents
    ):
        raise HarnessError("manifest.artifact_root cannot live inside the Android repository")
    try:
        relative = artifact_root.relative_to(harmony_root)
    except ValueError:
        relative = None
    if relative is not None:
        if not any(part in {"migration-cases", ".migration-cases"} for part in relative.parts):
            raise HarnessError(
                "An in-repository artifact_root must be a dedicated migration-cases directory"
            )
        if (
            harmony_target == artifact_root
            or artifact_root in harmony_target.parents
            or harmony_target in artifact_root.parents
        ):
            raise HarnessError(
                "manifest.artifact_root cannot contain or live inside the Harmony business target"
            )
    return artifact_root


def atomic_json_write(path: Path, value: Any) -> None:
    contract("runtime").write_json(path, value)


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise HarnessError(f"Missing harness artifact: {path}") from exc
    except json.JSONDecodeError as exc:
        raise HarnessError(f"Invalid JSON in {path}: {exc}") from exc


@contextmanager
def locked_run(run_dir: Path) -> Iterable[None]:
    """Serialize Harness mutations for one run without claiming distributed locking."""
    run_dir = run_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    with contract("runtime").file_lock(run_dir / ".harness.lock", timeout=5) as acquired:
        if not acquired:
            raise HarnessError("run_busy: another operation owns this run; use status --quick or runtime inspect for live progress")
        token = _OWNED_RUN_LOCKS.set((*_OWNED_RUN_LOCKS.get(), str(run_dir)))
        try:
            yield
        finally:
            _OWNED_RUN_LOCKS.reset(token)


def read_journal(run_dir: Path) -> list[dict[str, Any]]:
    path = run_dir / JOURNAL_FILENAME
    if not path.exists():
        return []
    events: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise HarnessError(
                f"Invalid Harness journal JSON at {path}:{line_number}: {exc}"
            ) from exc
        if not isinstance(event, dict) or event.get("journal_version") != JOURNAL_VERSION:
            raise HarnessError(f"Unsupported Harness journal event at {path}:{line_number}")
        if event.get("sequence") != len(events) + 1:
            raise HarnessError(f"Harness journal sequence is not contiguous at {path}:{line_number}")
        expected_previous = events[-1]["event_sha256"] if events else None
        if event.get("previous_event_sha256") != expected_previous:
            raise HarnessError(f"Harness journal hash chain is invalid at {path}:{line_number}")
        unsigned_event = {key: value for key, value in event.items() if key != "event_sha256"}
        if event.get("event_sha256") != canonical_sha256(unsigned_event):
            raise HarnessError(f"Harness journal event hash is invalid at {path}:{line_number}")
        events.append(event)
    return events


def append_journal_event(run_dir: Path, event: dict[str, Any]) -> dict[str, Any]:
    events = read_journal(run_dir)
    payload = {
        "journal_version": JOURNAL_VERSION,
        "sequence": len(events) + 1,
        "recorded_at": utc_now(),
        "previous_event_sha256": events[-1]["event_sha256"] if events else None,
        **event,
    }
    payload["event_sha256"] = canonical_sha256(payload)
    path = run_dir / JOURNAL_FILENAME
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return payload


def operation_events(
    events: list[dict[str, Any]], operation_id: str
) -> list[dict[str, Any]]:
    return [event for event in events if event.get("operation_id") == operation_id]


def assert_writable_run(manifest: dict[str, Any], artifacts: Iterable[dict[str, Any]]) -> None:
    protocol = manifest.get("harness_protocol_version")
    if type(protocol) is not int or protocol not in SUPPORTED_PROTOCOL_VERSIONS:
        raise HarnessError("record commands require a supported, versioned Harness run")
    versions = [artifact.get("schema_version") for artifact in artifacts]
    if any(type(version) is not int or version not in WRITABLE_SCHEMA_VERSIONS for version in versions):
        raise HarnessError(
            "record commands only write artifact schemas advertised by capabilities.artifact_schema.writable"
        )


def feature_delivery(manifest: dict[str, Any]) -> bool:
    return manifest.get("schema_version") == 4


def delivery_api() -> Any:
    return SimpleNamespace(**globals())


def run_gate_versions(manifest: dict[str, Any]) -> dict[str, int]:
    return {**GATE_VERSIONS, **({"feature_delivery": 1} if feature_delivery(manifest) else {})}


def require_current_gate_contract(manifest: dict[str, Any]) -> None:
    markers = manifest.get("gate_versions", {})
    incompatible = [
        name for name, version in run_gate_versions(manifest).items()
        if not isinstance(markers, dict) or markers.get(name) != version
    ]
    if manifest.get("harness_quality_version") != HARNESS_QUALITY_VERSION:
        incompatible.append("harness_quality_version")
    if incompatible:
        raise HarnessError(
            "This run has an incompatible gate contract: " + ", ".join(incompatible)
            + ". Inspect capabilities and status, reconcile the actual evidence and scope through "
            "existing explicit upgrade commands under their receipt preconditions. "
            "Do not synthesize approval, copy gate markers, or rewrite old build receipts."
        )


def validate_record_candidate(
    command: str,
    candidate: Any,
    manifest: dict[str, Any],
    artifacts: dict[str, dict[str, Any]],
) -> None:
    if not isinstance(candidate, dict):
        raise HarnessError(f"{command} input must be a JSON object")
    if command in {"record-evidence", "record-parity", "record-change"}:
        if candidate.get("schema_version") != manifest.get("schema_version"):
            raise HarnessError(f"{command} input must match run schema_version={manifest.get('schema_version')}")
    elif command == "record-package-set":
        validate_package_set(candidate, manifest, artifacts["verification"])


def target_value(artifact: dict[str, Any], section: str | None) -> Any:
    return artifact if section is None else artifact.get(section)


def record_payload_run(args: argparse.Namespace) -> int:
    command = str(args.command)
    artifact_key, section = RECORD_COMMANDS[command]
    selected_section = getattr(args, "section", None)
    if command == "record-context" and selected_section == "delivery-input":
        try:
            return contract("delivery").record_inputs(args, delivery_api())
        except (ValueError, KeyError, TypeError) as exc:
            raise HarnessError(str(exc)) from exc
    if getattr(args, "invalidate_downstream", False):
        raise HarnessError("--invalidate-downstream 仅用于同期需求资料修订")
    if selected_section:
        allowed = {"record-context": {"application": "application", "delivery-input": "delivery_input"},
                   "record-functional": {"independent-review": "independent_review"}}
        if selected_section not in allowed.get(command, {}):
            raise HarnessError(f"Invalid section for {command}: {selected_section}")
        section = allowed[command][selected_section]
    run_dir = Path(args.run_dir).expanduser().resolve(strict=False)
    input_path = Path(args.input).expanduser().resolve(strict=True)
    operation_id = str(args.operation_id).strip()
    if not operation_id:
        raise HarnessError("--operation-id must be non-empty")
    candidate = read_json(input_path)
    payload_sha256 = canonical_sha256({"section": section, "candidate": candidate} if selected_section else candidate)

    with locked_run(run_dir):
        artifacts = {key: read_json(run_dir / filename) for key, filename in ARTIFACTS.items()}
        manifest = artifacts["manifest"]
        assert_writable_run(manifest, artifacts.values())
        if command == "record-context" and selected_section == "application":
            actual = discover_bundle_name(manifest["harmony_target"], manifest["harmony"]["root"])
            if actual and candidate.get("bundle_name") != actual:
                raise HarnessError(f"Application bundle must match target AppScope/app.json5: {actual}")
        validate_record_candidate(command, candidate, manifest, artifacts)
        target_name = f"{artifact_key}.{section}" if section else artifact_key
        prior_events = operation_events(read_journal(run_dir), operation_id)
        for event in prior_events:
            if (event.get("command") != command or event.get("payload_sha256") != payload_sha256
                    or event.get("target") != target_name):
                raise HarnessError(
                    f"operation_id {operation_id!r} was already used for a different command, target, or payload"
                )
        committed = next(
            (event for event in reversed(prior_events) if event.get("status") == "committed"),
            None,
        )
        if committed is not None:
            print(json.dumps({
                "status": "already_committed",
                "operation_id": operation_id,
                "command": command,
                "idempotent": True,
                "event_sequence": committed["sequence"],
            }, ensure_ascii=False, indent=2))
            return 0

        artifact = artifacts[artifact_key]
        before = target_value(artifact, section)
        before_sha256 = canonical_sha256(before)
        after_sha256 = canonical_sha256(candidate)
        started = next(
            (event for event in reversed(prior_events) if event.get("status") == "started"),
            None,
        )
        if started is not None:
            current_sha256 = canonical_sha256(target_value(artifact, section))
            if current_sha256 == after_sha256:
                event = append_journal_event(run_dir, {
                    "operation_id": operation_id,
                    "command": command,
                    "status": "committed",
                    "payload_sha256": payload_sha256,
                    "target": f"{artifact_key}.{section}" if section else artifact_key,
                    "before_sha256": started.get("before_sha256"),
                    "after_sha256": after_sha256,
                    "recovered": True,
                })
                result = evaluate_operation(run_dir, operation_id)
                print(json.dumps({
                    "status": "recovered_commit",
                    "operation_id": operation_id,
                    "event_sequence": event["sequence"],
                    "phase": result.phase,
                    "workflow_status": result.disposition,
                }, ensure_ascii=False, indent=2))
                return 0
            if current_sha256 != started.get("before_sha256"):
                raise HarnessError(
                    f"operation_id {operation_id!r} is in doubt because its target changed after start"
                )
        else:
            append_journal_event(run_dir, {
                "operation_id": operation_id,
                "command": command,
                "status": "started",
                "payload_sha256": payload_sha256,
                "target": f"{artifact_key}.{section}" if section else artifact_key,
                "before_sha256": before_sha256,
                "after_sha256": after_sha256,
            })

        original_artifact = json.loads(json.dumps(artifact))
        if section is None:
            artifacts[artifact_key] = candidate
        else:
            artifact[section] = candidate
        output_path = run_dir / ARTIFACTS[artifact_key]
        atomic_json_write(output_path, artifacts[artifact_key])
        try:
            result = evaluate_operation(run_dir, operation_id)
        except Exception:
            atomic_json_write(output_path, original_artifact)
            append_journal_event(run_dir, {
                "operation_id": operation_id,
                "command": command,
                "status": "rolled_back",
                "payload_sha256": payload_sha256,
                "target": f"{artifact_key}.{section}" if section else artifact_key,
                "before_sha256": before_sha256,
                "after_sha256": after_sha256,
            })
            raise
        event = append_journal_event(run_dir, {
            "operation_id": operation_id,
            "command": command,
            "status": "committed",
            "payload_sha256": payload_sha256,
            "target": f"{artifact_key}.{section}" if section else artifact_key,
            "before_sha256": before_sha256,
            "after_sha256": after_sha256,
            "recovered": started is not None,
        })
    print(json.dumps({
        "status": "committed",
        "operation_id": operation_id,
        "command": command,
        "event_sequence": event["sequence"],
        "phase": result.phase,
        "workflow_status": result.disposition,
        "next": result.next_actions[0] if result.next_actions else None,
    }, ensure_ascii=False, indent=2))
    return 0


def journaled_mutation_run(args: argparse.Namespace) -> int:
    """Add replay-safe CLI semantics around existing receipt-producing commands."""
    operation_id = str(getattr(args, "operation_id", "") or "").strip()
    delegate = args.delegate
    run_dir = Path(args.run_dir).expanduser().resolve(strict=False)
    command = str(getattr(args, "command_name", args.command))
    request = {
        key: value
        for key, value in vars(args).items()
        if key not in {"handler", "delegate", "operation_id", "command_name"}
    }
    if command == "run-adapter":
        request["request_file_sha256"] = file_sha256(
            Path(args.request).expanduser().resolve(strict=True)
        )
    if command == "run-build":
        manifest = read_json(run_dir / ARTIFACTS["manifest"])
        request["build_input_snapshot"] = repo_snapshot(manifest["harmony"]["root"], manifest.get("artifact_root"))
    payload_sha256 = canonical_sha256(request)
    if not operation_id and command in AUTOMATIC_OPERATION_ID_COMMANDS:
        operation_id = f"auto:{command}:{payload_sha256}"
    with locked_run(run_dir):
        if not operation_id:
            assert_execution_allowed(run_dir)
            return int(delegate(args))
        prior = operation_events(read_journal(run_dir), operation_id)
        for event in prior:
            if event.get("command") != command or event.get("payload_sha256") != payload_sha256:
                raise HarnessError(
                    f"operation_id {operation_id!r} was already used for a different command or request"
                )
        terminal = next(
            (
                event for event in reversed(prior)
                if event.get("status") in {"committed", "failed"}
            ),
            None,
        )
        if terminal is not None:
            # A delivery claim is current state, not replayable historical stdout.
            if command == "finalize" and terminal.get("status") == "committed":
                current = evaluate(str(run_dir))
                payload = current.as_dict()
                payload.update(replayed_operation_id=operation_id,
                               verified=current.phase == "delivery_ready" and not current.blockers and not current.delivery_blockers)
                print(json.dumps(payload, ensure_ascii=False, indent=2))
                return 0 if payload["verified"] else 2
            if terminal.get("stdout"):
                print(terminal["stdout"], end="")
            if terminal.get("status") == "failed":
                raise HarnessError(
                    f"operation_id {operation_id!r} previously failed: {terminal.get('error', 'unknown error')}"
                )
            return int(terminal.get("exit_code", 0))
        if any(event.get("status") == "started" for event in prior):
            recovered = contract("runtime").recover_outcome(
                run_dir, operation_id, command, payload_sha256, ARTIFACTS, engine_fingerprint())
            if recovered is None and command == "review-ui":
                recovered = recover_ui_review_outcome(args, run_dir, operation_id, payload_sha256)
            if recovered is not None:
                # Recheck current facts; a recovered operation never implies a fresh PASS.
                current = evaluate_operation(run_dir, operation_id)
                output = json.dumps({"status": "recovered_commit", "operation_id": operation_id,
                                     "phase": current.phase, "next": current.next_actions,
                                     "original_exit_code": recovered["exit_code"]}, ensure_ascii=False) + "\n"
                append_journal_event(run_dir, {"operation_id": operation_id, "command": command,
                    "status": "committed", "payload_sha256": payload_sha256, "target": "command",
                    "stdout": output, "exit_code": recovered["exit_code"], "recovered": True})
                print(output, end="")
                return recovered["exit_code"]
            raise HarnessError(
                f"operation_id {operation_id!r} is in doubt; inspect its receipts before choosing a new operation id"
            )
        assert_execution_allowed(run_dir, operation_id)
        append_journal_event(run_dir, {
            "operation_id": operation_id,
            "command": command,
            "status": "started",
            "payload_sha256": payload_sha256,
            "target": "command",
        })
        output = io.StringIO()
        try:
            with operation_context(run_dir, operation_id), redirect_stdout(output):
                exit_code = int(delegate(args))
        except Exception as exc:
            captured = output.getvalue()
            append_journal_event(run_dir, {
                "operation_id": operation_id,
                "command": command,
                "status": "failed",
                "payload_sha256": payload_sha256,
                "target": "command",
                "stdout": captured,
                "error": str(exc),
            })
            if captured:
                print(captured, end="")
            raise
        captured = output.getvalue()
        contract("runtime").save_outcome(run_dir, operation_id, command, payload_sha256,
                                          ARTIFACTS, engine_fingerprint(), captured, exit_code)
        append_journal_event(run_dir, {
            "operation_id": operation_id,
            "command": command,
            "status": "committed",
            "payload_sha256": payload_sha256,
            "target": "command",
            "stdout": captured,
            "exit_code": exit_code,
        })
    if captured:
        print(captured, end="")
    return exit_code


def discover_bundle_name(target: str, root: str) -> str:
    """Read project identity locally; an ambiguous/missing identity stays unknown."""
    root_path = Path(root).resolve()
    target_path = Path(target).expanduser()
    if not target_path.is_absolute():
        target_path = root_path / target_path
    target_path = target_path.resolve(strict=False)
    if target_path != root_path and root_path not in target_path.parents:
        return ""
    for parent in (target_path, *target_path.parents):
        candidate = parent / "AppScope" / "app.json5"
        if candidate.is_file():
            values = set(re.findall(r'"bundleName"\s*:\s*"([^"\n]+)"', candidate.read_text(encoding="utf-8")))
            return next(iter(values)) if len(values) == 1 else ""
        if parent == root_path:
            break
    return ""


def application_predecessor_hashes(run_dir: Path, manifest: dict, snapshot: dict) -> list[str]:
    """Reconstruct only journaled bundle corrections; all other review inputs stay bound."""
    verification = read_json(run_dir / ARTIFACTS["verification"])
    application = manifest.get("application", {})
    actual = discover_bundle_name(manifest["harmony_target"], manifest["harmony"]["root"])
    if not actual or actual != application.get("bundle_name"):
        return []
    events = read_journal(run_dir)
    changes = [e for e in events if e.get("status") == "started" and e.get("target") == "manifest.application"
               and e.get("after_sha256") == canonical_sha256(application)
               and any(c.get("status") == "committed" and c.get("operation_id") == e.get("operation_id") for c in events)]
    api, hashes = contract("visual_provenance"), []
    for session in verification.get("install_sessions", []):
        if not session.get("reconciled_from") or api.validate_install(session, manifest, verification, snapshot):
            continue
        prior_path = api._file(session["reconciled_from"], manifest["artifact_root"])
        prior = read_json(prior_path)
        previous = {**application, "bundle_name": prior.get("bundle")}
        if not any(e.get("before_sha256") == canonical_sha256(previous) for e in changes):
            continue
        if api.package_bundle(next(p for p in session["packages"] if p["sha256"] == session["build_artifact_sha256"])) != actual:
            continue
        restored = {**manifest, "application": previous}
        text = json.dumps(restored, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        # Exact prior byte hashes must match the original independent review digest.
        hashes.extend(hashlib.sha256(text.replace("\n", newline).encode("utf-8")).hexdigest() for newline in ("\n", "\r\n"))
    return list(dict.fromkeys(hashes))


def manifest_template(args: argparse.Namespace, android: dict[str, Any], harmony: dict[str, Any]) -> dict[str, Any]:
    primary = "kb-mcp-for-zc" if args.android_project_id else "local-rg-git"
    manifest = {
        "harness_protocol_version": HARNESS_PROTOCOL_VERSION,
        "harness_implementation_id": HARNESS_IMPLEMENTATION_ID,
        "harness_quality_version": HARNESS_QUALITY_VERSION,
        "schema_version": SCHEMA_VERSION,
        "run_id": str(uuid.uuid4()),
        "created_at": utc_now(),
        "feature_id": args.feature_id,
        "goal": args.goal,
        "mode": args.mode,
        "harness_run_dir": str(Path(args.run_dir).expanduser().resolve(strict=False)),
        "artifact_root": str(Path(args.artifact_root).expanduser().resolve(strict=False)),
        "profile": str(Path(args.profile).expanduser().resolve(strict=False)),
        "profile_sha256": args.profile_sha256,
        "comparison_base": args.comparison_base,
        "comparison_base_commit": args.comparison_base_commit,
        "android": android,
        "harmony": harmony,
        "android_entry": args.android_entry,
        "harmony_target": args.harmony_target,
        "application": {
            "bundle_name": getattr(args, "bundle_name", None) or discover_bundle_name(
                args.harmony_target, harmony["root"]
            ),
        },
        "code_intelligence": {
            "android": {
                "primary_adapter": primary,
                "mcp_server": "kb-mcp-for-zc" if args.android_project_id else None,
                "project_id": args.android_project_id,
                "status": "pending" if args.android_project_id else "local_only",
                "status_checked_at": None,
                "index_revision": None,
                "revision_verified": False,
                "fallback_adapter": "local-rg-git-source",
                "critical_claims_require_local_confirmation": True,
            },
            "harmony": {
                "primary_adapter": "local-rg-git-source",
                "reason": "kb-mcp-for-zc has no HarmonyOS CodeGraph or .ets source read",
            },
        },
        "execution_policy": {
            "mode": "strict",
            "status_heartbeat": "after_each_evidence_scope_or_code_batch",
            "max_changed_files": getattr(
                args, "max_changed_files", DEFAULT_MAX_CHANGED_FILES
            ),
            "mcp_policy": DEFAULT_MCP_POLICY,
        },
        "gate_versions": dict(GATE_VERSIONS),
    }
    fx = fxwiki_api()
    capability = getattr(args, "fxwiki_capability", None)
    package_relpath = getattr(args, "fxwiki_package_relpath", None)
    wiki_root_path = fx.discover_wiki_root(Path(args.harmony_root).expanduser().resolve(strict=True))
    publish_policy = getattr(args, "wiki_publish_policy", None) or fx.WIKI_PUBLISH_TWO_PHASE
    manifest["code_intelligence"]["fxwiki"] = fx.fxwiki_binding_for_manifest(
        wiki_root_path,
        str(capability).strip() if capability else None,
        str(package_relpath).strip() if package_relpath else None,
        fx.BRIDGE_FILENAME,
        publish_policy,
    )
    return manifest


def evidence_template() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "review_package": contract("review").template(),
        "retrieval": {
            "policy": DEFAULT_MCP_POLICY,
            "local_attempts": [],
            "budget": {
                "max_remote_calls": 20,
                "max_seed_queries": 3,
                "max_graph_expansions": 8,
                "max_source_reads": 6,
                "max_source_greps": 4,
            },
            "queries": [],
        },
        "coverage": [
            {"area": area, "status": "pending", "evidence_ids": [], "note": ""}
            for area in EVIDENCE_COVERAGE
        ],
        "items": [],
        "conflicts": [],
    }


def parity_template() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        **contract("execution").template(),
        "scope_approval": {"status": "pending", "basis": "", "approved_at": None},
        "ui_scope": {
            "status": "pending",
            "basis": "",
            "states": [],
        },
        "ui_review": {
            "status": "pending",
            "reviewer_kind": "",
            "reviewer": "",
            "basis": "",
            "reviewed_at": None,
            "approval_reference": "",
            "approval_evidence": None,
            "scope_sha256": "",
            "artifacts": [],
            "android_sources": [],
            "required_states": [],
        },
        "items": [],
    }


def traceability_template() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "change_scope": {
            "excluded_paths": [],
            "large_change_approval": None,
        },
        "changes": [],
        "reachability": [],
        "skeleton_audit": {
            "status": "pending",
            "zero_callers": [],
            "zero_consumers": [],
            "write_only_fields": [],
            "notes": "",
        },
    }


def verification_template() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "external_executions": [],
        "install_sessions": [],
        "independent_review": {"status": "pending", "report": None},
        "static": {
            "status": "pending",
            "checks": [],
            "evidence": None,
            "source_snapshot": None,
        },
        "build": {
            "status": "pending",
            "command": "",
            "command_argv": [],
            "exit_code": None,
            "evidence": None,
            "source_snapshot": None,
            "artifact_path": "",
            "artifact_sha256": "",
            "runner_receipt": None,
        },
        "device": {
            "status": "not_run",
            "source_snapshot": None,
            "environment": {
                "device_model": "",
                "os_version": "",
                "hap_sha256": "",
                "account": "",
                "room": "",
                "tested_at": "",
            },
            "cases": [],
        },
        "visual": {
            "status": "not_run",
            "source_snapshot": None,
            "states": [],
            "not_applicable_receipt": None,
        },
        "captures": [],
        "functional": {
            "status": "not_run",
            "source_snapshot": None,
            "hap_sha256": "",
            "device_environment_sha256": "",
            "cases": [],
        },
        "delivery": {
            "prepared_at": None,
            "prepared_by": "",
            "basis": "",
            "facts_sha256": "",
            "source_snapshot": None,
            "documents": [],
        },
    }


def capabilities_payload() -> dict[str, Any]:
    """Return the stable, side-effect-free integration handshake."""
    return {
        "name": "android-to-harmony-feature-rollout-harness",
        "implementation_id": HARNESS_IMPLEMENTATION_ID,
        "execution_preflight": contract("preflight").capabilities(),
        "device_diagnostics": {"command": "runtime --action device-smoke --input REQUEST.json --operation-id ID",
                               "actions": ["observe", "launch", "dismiss"], "requires_fixture": False,
                               "requires_controlled_installation": True, "candidate_only": True,
                               "dismiss_action_fields": ["observation_operation_id", "hierarchy", "reason"],
                               "observation_max_age_seconds": 180, "arbitrary_coordinates": False,
                               "human_consent_automatic": False},
        "device_preparation": {"command": "runtime --action device-prepare --input REQUEST.json --operation-id ID",
                               "screen_off_timeout_ms": contract("device").SCREEN_OFF_TIMEOUT_MS,
                               "failure_policy": "warning_continue_independent_work", "lifecycle_override": "screen_timeout_policy=preserve"},
        "acceptance": {"version": 1, "command": "runtime --action acceptance --input EVENT.json --operation-id ID",
                       "default_policy": contract("acceptance").DEFAULT_POLICY,
                       "failure_kinds": list(contract("acceptance").FAILURE_KINDS),
                       "score_dimensions": contract("acceptance").DIMENSIONS,
                       "gate_lanes": sorted(set(contract("acceptance").ACTION_LANES.values())),
                       "closeout_items": list(contract("acceptance").CLOSEOUT_ITEMS),
                       "scores_grant_acceptance": False, "background_wakeup": False},
        "runtime": {"version": 1, "quick_status_authoritative": False,
                    "build_runner_version": 2, "default_timeout_seconds": 1800,
                    "default_idle_timeout_seconds": 600, "log_mode": "live_file",
                    "decision_owner": "core", "state_scope": "run", "host_integration": "none",
                    "pending_operations_block_delivery": True, "saved_wait_respected": True,
                    "background_wakeup": False},
        "quality_contract": {
            "version": HARNESS_QUALITY_VERSION,
            "engine_files": engine_fingerprint(),
            "receipt_compatibility": {"policy": "audited_full_engine_fingerprint_then_current_validation",
                                      "compatible_releases": list(COMPATIBLE_ENGINE_RELEASES)},
            "visual_acceptance": {"version": 1, "decisions": ["approved", "accepted_with_differences", "rejected"],
                                  "automatic_scores_immutable": True, "human_evidence_required": True},
            "legacy_policy": "readable, but missing review/execution/provenance evidence is not silently upgraded or passed",
            "review_boundary": "user inputs -> local source investigation -> current-task review package -> human scope approval",
        },
        "protocol_version": HARNESS_PROTOCOL_VERSION,
        "supported_protocol_versions": sorted(SUPPORTED_PROTOCOL_VERSIONS),
        "artifact_schema": {
            "current": SCHEMA_VERSION,
            "by_workflow": {"legacy_migration": 3, "feature_delivery": 4},
            "readable": sorted(READABLE_SCHEMA_VERSIONS),
            "writable": sorted(WRITABLE_SCHEMA_VERSIONS),
        },
        "commands": list(PUBLIC_COMMANDS),
        "phases": list(PHASES),
        "phase_aliases": dict(PHASE_ALIASES),
        "workflows": {
            "legacy_migration": {"schema_version": 3, "verified_against": "android_behavior"},
            "feature_delivery": {"schema_version": 4, "contract_version": 1,
                "gate_versions": {**GATE_VERSIONS, "feature_delivery": 1},
                "input_schema": "schemas/delivery-input.schema.json",
                "scope_schema": "schemas/delivery-scope.schema.json",
                "baseline_kinds": ["design_frame", "android_capture"],
                "prototype_required": False, "same_android_repository": False,
                "multiple_android_repositories": True, "android_repository_limit": None,
                "multiple_mrs": True, "remote_fetch_owner": "agent_or_connector",
                "verified_against": "approved_requirement_scope",
                "unsupported_aliases": ["android_equivalent"]}},
        "artifacts": dict(ARTIFACTS),
        "schemas": {
            "draft": "https://json-schema.org/draft/2020-12/schema",
            "directory": "schemas",
            "artifacts": {key: f"schemas/{key}.schema.json" for key in ARTIFACTS},
            "adapter_descriptor": "schemas/adapter-descriptor.schema.json",
            "adapter_receipt": "schemas/adapter-receipt.schema.json",
            "package_set": "schemas/package-set.schema.json",
            "acceptance_event": "schemas/acceptance-event.schema.json",
            "device_step": "schemas/device-step.schema.json",
            "execution_plan": "schemas/execution-plan.schema.json",
        },
        "record_commands": {
            command: {"artifact": artifact, "section": section}
            for command, (artifact, section) in RECORD_COMMANDS.items()
        },
        "record_sections": {
            "record-context --section application": "manifest.application",
            "record-context --section delivery-input": "manifest.delivery_input",
            "record-functional --section independent-review": "verification.independent_review",
        },
        "journal": {
            "version": JOURNAL_VERSION,
            "path": JOURNAL_FILENAME,
            "operation_idempotency": "same operation_id + command + payload reuses committed execution; finalize always rechecks current delivery facts",
            "operation_id_required_for_idempotency": True,
            "automatic_request_id_commands": sorted(AUTOMATIC_OPERATION_ID_COMMANDS),
            "automatic_request_id_policy": "When --operation-id is omitted, derive it from the command arguments and HomeTrans request hash; an in-doubt execution is never replayed",
            "in_doubt_adapter_policy": "do not rerun when a started adapter operation has no valid receipt",
            "journaled_mutation_commands": sorted(
                {*RECORD_COMMANDS, *JOURNALED_MUTATION_COMMANDS, "adapter-run", "start"}
            ),
        },
        "adapter_spi": {
            "protocol_version": ADAPTER_PROTOCOL_VERSION,
            "capabilities": sorted(ADAPTER_CAPABILITIES),
            "candidate_only": True,
            "minimum_phase_by_capability": {
                capability: "ui_prototype_approved"
                for capability in sorted(IMPLEMENTATION_ADAPTER_CAPABILITIES)
            },
            "invocation": [
                "<executable>",
                "--harness-adapter-request", "<request.json>",
                "--harness-adapter-output", "<receipt.json>",
            ],
        },
        "package_set": {
            "schema_version": PACKAGE_SET_SCHEMA_VERSION,
            "optional_for_single_package_runs": True,
            "bound_into_delivery_facts": True,
        },
        "strategies": sorted(ALLOWED_STRATEGIES),
        "gate_versions": dict(GATE_VERSIONS),
        "visual_metric_policies": VISUAL_METRIC_POLICIES,
        "compatibility": {
            "negotiation": "Check implementation_id, commands, gate_versions, and adapter protocols; artifact schema version alone does not imply gate compatibility",
            "legacy_runs": "Readable through status/resume; missing strict gate contracts remain blockers. Reconcile evidence, scope, and human UI review explicitly before implementation; do not copy gate markers to claim approval",
            "build_receipts": "Build receipts require current validation and a complete current or audited-compatible engine fingerprint; unknown or mixed versions remain stale; never rewrite recorded SHA",
        },
        "execution_policy": {
            "mode": "strict",
            "status_heartbeat": "after_each_evidence_scope_or_code_batch",
            "mcp_policy": DEFAULT_MCP_POLICY,
            "accepted_mcp_policies": sorted(ACCEPTED_MCP_POLICIES),
            "default_max_changed_files": DEFAULT_MAX_CHANGED_FILES,
        },
        "adapters": {
            "hometrans": {
                "protocol_version": HOMETRANS_ADAPTER_PROTOCOL_VERSION,
                "capabilities_command": "adapter-capabilities --adapter hometrans",
                "run_command": "run-adapter --adapter hometrans",
                "optional": True,
                "candidate_only": True,
            },
        },
        "exit_codes": {
            "0": "command completed or requested verification level passed",
            "2": "artifacts are readable but the requested gate is not satisfied",
            "3": "contract, schema, path, snapshot, or argument error",
            "4": "run-build executed Hvigor and it returned a non-zero exit code",
            "5": "an external adapter completed with a non-zero exit code or failed receipt",
        },
        "integration_boundary": {
            "external_tools": "produce candidate evidence, code, captures, and reports",
            "harness": "validates receipts and derives the highest defensible phase",
            "delivery_claim": "delivery_ready",
        },
    }


@dataclass(frozen=True)
class HomeTransInvocation:
    request: dict[str, Any]
    command_argv: list[str]
    prompt: str
    output_dir: Path
    last_message_path: Path
    skill_path: Path
    hometrans_version: str
    auth: dict[str, Any]
    sensitive_values: tuple[str, ...]

def hometrans_adapter_capabilities_payload() -> dict[str, Any]:
    """Describe the pinned HomeTrans editor-skill integration contract."""
    return {
        "name": "hometrans",
        "adapter_protocol_version": HOMETRANS_ADAPTER_PROTOCOL_VERSION,
        "request_schema_version": HOMETRANS_REQUEST_SCHEMA_VERSION,
        "upstream": {
            "package": "@buaa_smat/hometrans",
            "repository": "https://gitcode.com/SMAT/HomeTrans",
            "minimum_version": ".".join(map(str, HOMETRANS_MINIMUM_VERSION)),
            "installer_commands": [
                ["npm", "install", "-g", "@buaa_smat/hometrans"],
                ["ht", "init"],
            ],
        },
        "driver": {
            "kind": "codex",
            "command": "codex exec",
            "authentication": "codex login status",
            "skill": "hmos-convert-pipeline",
        },
        "actions": {
            HOMETRANS_ACTION: {
                "mutates_harmony_source": True,
                "minimum_harness_phase": "ui_prototype_approved",
                "required_inputs": list(HOMETRANS_REQUIRED_INPUTS),
                "optional_inputs": {
                    "assets_output_path": "persistent directory under manifest.artifact_root",
                    "test_case_path": "readable file",
                    "pre_test_case_path": "readable file",
                    "max_rounds_review": {"type": "integer", "default": 2, "minimum": 1, "maximum": 20},
                    "max_rounds_test": {"type": "integer", "default": 2, "minimum": 1, "maximum": 20},
                    "skip_test": {"type": "boolean", "default": False},
                },
                "upstream_positional_order": [
                    "android_project_dir",
                    "harmony_project_dir",
                    "spec_file_path",
                    "assets_output_path",
                    "test_case_path",
                    "pre_test_case_path",
                    "max_rounds_review",
                    "max_rounds_test",
                    "skip_test",
                ],
            },
        },
        "model_authentication": {
            "required_when": "skip_test=false",
            "resolution_order": ["process environment", "~/.hometrans/config.json env object"],
            "fields": [
                "HOMETRANS_MODEL_API_KEY",
                "HOMETRANS_MODEL_NAME",
                "HOMETRANS_MODEL_BASE_URL",
            ],
            "receipt_policy": "record readiness and source only; never persist credential values",
        },
        "receipt": {
            "schema_version": 1,
            "candidate_only": True,
            "does_not_advance_harness_phase": True,
        },
    }

def adapter_capabilities_run(args: argparse.Namespace) -> int:
    if args.adapter != "hometrans":
        raise HarnessError(f"Unknown adapter: {args.adapter}")
    print(json.dumps(hometrans_adapter_capabilities_payload(), ensure_ascii=False, indent=2))
    return 0

def _is_within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents

def _resolve_scoped_path(
    value: Any,
    label: str,
    allowed_root: Path,
    *,
    kind: str,
) -> Path:
    if not nonempty(value):
        raise HarnessError(f"HomeTrans input {label} must be a non-empty absolute path")
    raw = Path(str(value)).expanduser()
    if not raw.is_absolute():
        raise HarnessError(f"HomeTrans input {label} must be an absolute path")
    try:
        path = raw.resolve(strict=True)
    except (FileNotFoundError, OSError) as exc:
        raise HarnessError(f"HomeTrans input {label} does not exist: {raw}") from exc
    if not _is_within(path, allowed_root):
        raise HarnessError(f"HomeTrans input {label} must live under {allowed_root}")
    if kind == "file" and not path.is_file():
        raise HarnessError(f"HomeTrans input {label} must be a readable file: {path}")
    if kind == "directory" and not path.is_dir():
        raise HarnessError(f"HomeTrans input {label} must be a directory: {path}")
    return path

def _new_scoped_file(value: str, label: str, artifact_root: Path) -> Path:
    raw = Path(value).expanduser()
    path = raw if raw.is_absolute() else artifact_root / raw
    path = path.resolve(strict=False)
    if path == artifact_root or not _is_within(path, artifact_root):
        raise HarnessError(f"{label} must live under manifest.artifact_root")
    if path.exists():
        raise HarnessError(f"{label} already exists; use a new versioned path: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path

def _hometrans_config_env() -> tuple[dict[str, str], Path]:
    config_path = Path.home() / ".hometrans" / "config.json"
    if not config_path.is_file():
        return {}, config_path
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HarnessError(f"Invalid HomeTrans config JSON: {config_path}: {exc}") from exc
    env = payload.get("env", {}) if isinstance(payload, dict) else {}
    if not isinstance(env, dict):
        raise HarnessError(f"HomeTrans config env must be an object: {config_path}")
    return {
        str(key): str(value)
        for key, value in env.items()
        if isinstance(key, str) and isinstance(value, str)
    }, config_path

def _resolve_hometrans_model_auth(skip_test: bool) -> tuple[dict[str, Any], tuple[str, ...]]:
    if skip_test:
        return ({"status": "not_required", "reason": "skip_test=true", "fields": {}}, ())
    config_env, config_path = _hometrans_config_env()
    field_status: dict[str, dict[str, str]] = {}
    sensitive: list[str] = []
    resolved: dict[str, str] = {}
    for name in (
        "HOMETRANS_MODEL_API_KEY",
        "HOMETRANS_MODEL_NAME",
        "HOMETRANS_MODEL_BASE_URL",
    ):
        environment_value = os.environ.get(name, "").strip()
        config_value = config_env.get(name, "").strip()
        value = environment_value or config_value
        source = "environment" if environment_value else "config.json" if config_value else "missing"
        if name == "HOMETRANS_MODEL_API_KEY" and value == "YOUR_API_KEY_HERE":
            value = ""
            source = "missing"
        resolved[name] = value
        field_status[name] = {"status": "ready" if value else "missing", "source": source}
        if name == "HOMETRANS_MODEL_API_KEY" and value:
            sensitive.append(value)
    missing = [name for name, value in resolved.items() if not value]
    if missing:
        raise HarnessError(
            "HomeTrans model authentication is incomplete for skip_test=false: "
            + ", ".join(missing)
            + f". Configure them with ht init or {config_path}"
        )
    parsed = urlparse(resolved["HOMETRANS_MODEL_BASE_URL"])
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HarnessError("HOMETRANS_MODEL_BASE_URL must be an absolute http(s) URL")
    return ({"status": "ready", "fields": field_status}, tuple(sensitive))

def _parse_semver(value: str) -> tuple[int, int, int]:
    match = re.search(r"(?<!\d)(\d+)\.(\d+)\.(\d+)(?!\d)", value)
    if not match:
        raise HarnessError(f"Cannot parse HomeTrans semantic version from: {value!r}")
    return tuple(int(part) for part in match.groups())

def _resolve_hometrans_runtime() -> tuple[Path, str, Path, Path, dict[str, str]]:
    hometrans_cli_value = shutil.which("ht") or shutil.which("hometrans")
    if not hometrans_cli_value:
        raise HarnessError(
            "HomeTrans CLI is not installed; run `npm install -g @buaa_smat/hometrans` and `ht init`"
        )
    hometrans_cli = Path(hometrans_cli_value).expanduser().resolve(strict=True)
    if os.name == "nt" and hometrans_cli.suffix.lower() in {".bat", ".cmd"}:
        raise HarnessError("The optional HomeTrans npm batch adapter is not validated on Windows; use a native Adapter SPI executable or the core workflow")
    version_result = subprocess.run(
        [str(hometrans_cli), "--version"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
     encoding="utf-8", errors="replace")
    version_text = (version_result.stdout or "").strip()
    if version_result.returncode != 0:
        raise HarnessError(f"HomeTrans version check failed: {version_text}")
    version_tuple = _parse_semver(version_text)
    if version_tuple < HOMETRANS_MINIMUM_VERSION:
        minimum = ".".join(map(str, HOMETRANS_MINIMUM_VERSION))
        raise HarnessError(f"HomeTrans {version_text} is older than required {minimum}")

    codex_value = shutil.which("codex")
    if not codex_value:
        raise HarnessError("Codex CLI is required by the HomeTrans Adapter but was not found")
    codex = Path(codex_value).expanduser().resolve(strict=True)
    login_result = subprocess.run(
        [str(codex), "login", "status"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
     encoding="utf-8", errors="replace")
    login_text = (login_result.stdout or "").strip()
    if login_result.returncode != 0 or "logged in" not in login_text.lower():
        raise HarnessError("Codex is not authenticated; run `codex login` before HomeTrans execution")
    method_match = re.search(r"logged in using\s+(.+)", login_text, flags=re.IGNORECASE)
    codex_auth = {
        "status": "ready",
        "method": method_match.group(1).strip() if method_match else "configured",
    }

    codex_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
    skill_path = (codex_home / "skills" / "hmos-convert-pipeline" / "SKILL.md").resolve(strict=False)
    if not skill_path.is_file():
        raise HarnessError(
            f"HomeTrans skill is not installed for Codex: {skill_path}. Run `ht init` and select Codex"
        )
    skill_text = skill_path.read_text(encoding="utf-8-sig")
    if not re.search(r"^name:\s*hmos-convert-pipeline\s*$", skill_text, flags=re.MULTILINE):
        raise HarnessError(f"Installed HomeTrans pipeline skill has an invalid name: {skill_path}")
    return hometrans_cli, version_text, codex, skill_path, codex_auth

def _read_hometrans_request(path: Path) -> dict[str, Any]:
    try:
        request = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HarnessError(f"Invalid HomeTrans Adapter request JSON: {path}: {exc}") from exc
    if not isinstance(request, dict):
        raise HarnessError("HomeTrans Adapter request must be a JSON object")
    unknown = set(request) - {"schema_version", "adapter", "action", "inputs", "driver"}
    if unknown:
        raise HarnessError("Unknown HomeTrans request fields: " + ", ".join(sorted(unknown)))
    if request.get("schema_version") != HOMETRANS_REQUEST_SCHEMA_VERSION:
        raise HarnessError(
            f"HomeTrans request schema_version must be {HOMETRANS_REQUEST_SCHEMA_VERSION}"
        )
    if request.get("adapter") != "hometrans":
        raise HarnessError("HomeTrans request adapter must be 'hometrans'")
    if request.get("action") != HOMETRANS_ACTION:
        raise HarnessError(f"HomeTrans request action must be {HOMETRANS_ACTION!r}")
    inputs = request.get("inputs")
    if not isinstance(inputs, dict):
        raise HarnessError("HomeTrans request inputs must be an object")
    unknown_inputs = set(inputs) - set(HOMETRANS_REQUIRED_INPUTS) - set(HOMETRANS_OPTIONAL_INPUTS)
    if unknown_inputs:
        raise HarnessError("Unknown HomeTrans input fields: " + ", ".join(sorted(unknown_inputs)))
    missing = [name for name in HOMETRANS_REQUIRED_INPUTS if not nonempty(inputs.get(name))]
    if missing:
        raise HarnessError("Missing HomeTrans input fields: " + ", ".join(missing))
    driver = request.get("driver", {})
    if not isinstance(driver, dict):
        raise HarnessError("HomeTrans request driver must be an object")
    unknown_driver = set(driver) - {"kind", "model", "timeout_seconds"}
    if unknown_driver:
        raise HarnessError("Unknown HomeTrans driver fields: " + ", ".join(sorted(unknown_driver)))
    if driver.get("kind", "codex") != "codex":
        raise HarnessError("HomeTrans Adapter currently supports only the Codex driver")
    if "model" in driver and not nonempty(driver.get("model")):
        raise HarnessError("HomeTrans driver model must be a non-empty string")
    timeout = driver.get("timeout_seconds", 14400)
    if type(timeout) is not int or not 60 <= timeout <= 86400:
        raise HarnessError("HomeTrans driver timeout_seconds must be an integer from 60 to 86400")
    return request

def _git_status_paths(root: Path, excluded_root: str) -> list[str]:
    output = run_git(
        root,
        "status",
        "--porcelain=v1",
        "-z",
        "--untracked-files=all",
        *pathspec_excluding(root, excluded_root),
        binary=True,
    )
    assert isinstance(output, bytes)
    entries = [entry for entry in output.split(b"\0") if entry]
    paths: set[str] = set()
    index = 0
    while index < len(entries):
        text = entries[index].decode("utf-8", errors="surrogateescape")
        if len(text) >= 4:
            paths.add(text[3:])
        if text[:2] in {"R ", "C ", "RM", "CM"} and index + 1 < len(entries):
            index += 1
            paths.add(entries[index].decode("utf-8", errors="surrogateescape"))
        index += 1
    return sorted(paths)

def _hometrans_output_records(output_dir: Path) -> list[dict[str, Any]]:
    preferred = [
        output_dir / "pipeline-manifest.md",
        output_dir / "commit-info.md",
        output_dir / "self-test-report.md",
        output_dir / "app-metadata.json",
        output_dir / "testcases.json",
    ]
    package_dir = output_dir / "package-set"
    if package_dir.is_dir():
        preferred.extend(sorted(
            path for path in package_dir.iterdir()
            if path.is_file() and path.suffix.lower() in {".hap", ".hsp", ".app"}
        ))
    records: list[dict[str, Any]] = []
    for path in preferred:
        if path.is_file() and _is_within(path.resolve(strict=True), output_dir.resolve(strict=True)):
            records.append({
                "path": str(path.resolve(strict=True)),
                "sha256": file_sha256(path),
                "size": path.stat().st_size,
            })
    return records

def prepare_hometrans_invocation(
    request_path: Path,
    manifest: dict[str, Any],
    artifact_root: Path,
    output_dir: Path,
) -> HomeTransInvocation:
    request = _read_hometrans_request(request_path)
    inputs = request["inputs"]
    android_root = Path(manifest["android"]["root"]).expanduser().resolve(strict=True)
    harmony_root = Path(manifest["harmony"]["root"]).expanduser().resolve(strict=True)
    android_project = _resolve_scoped_path(
        inputs["android_project_dir"], "android_project_dir", android_root, kind="directory"
    )
    harmony_project = _resolve_scoped_path(
        inputs["harmony_project_dir"], "harmony_project_dir", harmony_root, kind="directory"
    )
    if not (harmony_project / "build-profile.json5").is_file() or not (
        harmony_project / "hvigorfile.ts"
    ).is_file():
        raise HarnessError(
            "HomeTrans harmony_project_dir must contain build-profile.json5 and hvigorfile.ts"
        )
    try:
        spec_file = _resolve_scoped_path(
            inputs["spec_file_path"], "spec_file_path", harmony_root, kind="file"
        )
    except HarnessError:
        spec_file = _resolve_scoped_path(
            inputs["spec_file_path"], "spec_file_path", artifact_root, kind="file"
        )
    max_review = inputs.get("max_rounds_review", 2)
    max_test = inputs.get("max_rounds_test", 2)
    for name, value in (("max_rounds_review", max_review), ("max_rounds_test", max_test)):
        if type(value) is not int or not 1 <= value <= 20:
            raise HarnessError(f"HomeTrans input {name} must be an integer from 1 to 20")
    skip_test = inputs.get("skip_test", False)
    if type(skip_test) is not bool:
        raise HarnessError("HomeTrans input skip_test must be a boolean")
    model_auth, sensitive = _resolve_hometrans_model_auth(skip_test)
    _, hometrans_version, codex, skill_path, codex_auth = _resolve_hometrans_runtime()

    test_case_value = inputs.get("test_case_path")
    pre_test_case_value = inputs.get("pre_test_case_path")
    if test_case_value is not None:
        test_case = _resolve_scoped_path(
            test_case_value, "test_case_path", artifact_root, kind="file"
        )
    else:
        test_case = output_dir / "test_case.md"
    if pre_test_case_value is not None:
        pre_test_case = _resolve_scoped_path(
            pre_test_case_value, "pre_test_case_path", artifact_root, kind="file"
        )
    else:
        pre_test_case = output_dir / "pre_test_case.md"

    positional = [
        str(android_project),
        str(harmony_project),
        str(spec_file),
        str(output_dir),
        str(test_case),
        str(pre_test_case),
        str(max_review),
        str(max_test),
        "true" if skip_test else "false",
    ]
    invocation_text = f"/hmos-convert-pipeline {shlex.join(positional)}"
    prompt = (
        "Use $hmos-convert-pipeline from the installed HomeTrans package. "
        "Execute this exact positional invocation:\n"
        f"{invocation_text}\n\n"
        "Treat HomeTrans outputs as candidate implementation artifacts. Do not edit the Migration "
        "Harness JSON files and do not claim that Harness gates passed; the parent Harness validates "
        "all receipts separately."
    )
    last_message = output_dir / "adapter-last-message.md"
    command = [
        str(codex),
        "exec",
        "--ephemeral",
        "--json",
        "--output-last-message",
        str(last_message),
        "--sandbox",
        "workspace-write",
        "--approve-for-me",
        "--cd",
        str(harmony_project),
        "--add-dir",
        str(android_project),
        "--add-dir",
        str(artifact_root),
    ]
    model = request.get("driver", {}).get("model")
    if model:
        command.extend(["--model", str(model)])
    command.append(prompt)
    return HomeTransInvocation(
        request=request,
        command_argv=command,
        prompt=prompt,
        output_dir=output_dir,
        last_message_path=last_message,
        skill_path=skill_path,
        hometrans_version=hometrans_version,
        auth={"codex": codex_auth, "hometrans_model": model_auth},
        sensitive_values=sensitive,
    )

def run_adapter_run(args: argparse.Namespace) -> int:
    if args.adapter != "hometrans":
        raise HarnessError(f"Unknown adapter: {args.adapter}")
    run_dir = Path(args.run_dir).expanduser().resolve(strict=True)
    manifest = read_json(run_dir / ARTIFACTS["manifest"])
    assert_writable_run(
        manifest, [read_json(run_dir / filename) for filename in ARTIFACTS.values()]
    )
    result_before = evaluate(str(run_dir))
    minimum_phase = "ui_prototype_approved"
    if (
        PHASES.index(result_before.phase) < PHASES.index(minimum_phase)
        or not result_before.gates.get("ui_prototype_approved")
    ):
        raise HarnessError(
            f"HomeTrans {HOMETRANS_ACTION} mutates Harmony source and requires Harness phase "
            f"{minimum_phase}; current phase is {result_before.phase}"
        )
    require_current_gate_contract(manifest)
    artifact_root = Path(manifest.get("artifact_root", str(run_dir))).expanduser().resolve(strict=True)
    request_path = Path(args.request).expanduser().resolve(strict=True)
    if not request_path.is_file() or not _is_within(request_path, artifact_root):
        raise HarnessError("HomeTrans Adapter request must be a persistent file under artifact_root")
    receipt_path = _new_scoped_file(args.receipt, "HomeTrans receipt", artifact_root)
    log_path = _new_scoped_file(args.log, "HomeTrans log", artifact_root)

    raw_request = _read_hometrans_request(request_path)
    requested_output = raw_request.get("inputs", {}).get("assets_output_path")
    if requested_output:
        output_dir = Path(str(requested_output)).expanduser()
        if not output_dir.is_absolute():
            raise HarnessError("HomeTrans assets_output_path must be an absolute path")
        output_dir = output_dir.resolve(strict=False)
        if output_dir == artifact_root or not _is_within(output_dir, artifact_root):
            raise HarnessError("HomeTrans assets_output_path must live under manifest.artifact_root")
        if output_dir.exists() and (not output_dir.is_dir() or any(output_dir.iterdir())):
            raise HarnessError("HomeTrans assets_output_path must be absent or an empty directory")
    else:
        output_dir = artifact_root / "hometrans" / str(uuid.uuid4())
    output_dir.mkdir(parents=True, exist_ok=True)

    invocation = prepare_hometrans_invocation(request_path, manifest, artifact_root, output_dir)
    harmony_root = Path(manifest["harmony"]["root"]).expanduser().resolve(strict=True)
    source_before = repo_snapshot(str(harmony_root), str(artifact_root))
    dirty_before = _git_status_paths(harmony_root, str(artifact_root))
    started_at = utc_now()
    timeout = invocation.request.get("driver", {}).get("timeout_seconds", 14400)
    exit_code: int | None = None
    execution_status = "failed"
    output = ""
    try:
        completed = subprocess.run(
            invocation.command_argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
            timeout=timeout,
         encoding="utf-8", errors="replace")
        exit_code = completed.returncode
        output = completed.stdout or ""
        execution_status = "succeeded" if exit_code == 0 else "failed"
    except subprocess.TimeoutExpired as exc:
        execution_status = "timed_out"
        captured = exc.stdout or ""
        output = captured.decode("utf-8", errors="replace") if isinstance(captured, bytes) else str(captured)
    for secret in invocation.sensitive_values:
        if secret:
            output = output.replace(secret, "[REDACTED]")
    log_path.write_text(output, encoding="utf-8")
    finished_at = utc_now()
    source_after = repo_snapshot(str(harmony_root), str(artifact_root))
    dirty_after = _git_status_paths(harmony_root, str(artifact_root))
    result_after = evaluate(str(run_dir))
    receipt = {
        "schema_version": 1,
        "adapter": "hometrans",
        "adapter_protocol_version": HOMETRANS_ADAPTER_PROTOCOL_VERSION,
        "upstream": {
            "package": "@buaa_smat/hometrans",
            "version": invocation.hometrans_version,
            "repository": "https://gitcode.com/SMAT/HomeTrans",
            "skill": {
                "path": str(invocation.skill_path),
                "sha256": file_sha256(invocation.skill_path),
            },
        },
        "action": HOMETRANS_ACTION,
        "candidate_only": True,
        "request": {
            "path": str(request_path),
            "sha256": file_sha256(request_path),
            "schema_version": invocation.request["schema_version"],
        },
        "command_argv": invocation.command_argv,
        "auth": invocation.auth,
        "started_at": started_at,
        "finished_at": finished_at,
        "status": execution_status,
        "exit_code": exit_code,
        "timeout_seconds": timeout,
        "log": {"path": str(log_path), "sha256": file_sha256(log_path)},
        "output_dir": str(output_dir),
        "outputs": _hometrans_output_records(output_dir),
        "source_snapshot_before": source_before,
        "source_snapshot_after": source_after,
        "worktree": {
            "dirty_paths_before": dirty_before,
            "dirty_paths_after": dirty_after,
            "new_dirty_paths": sorted(set(dirty_after) - set(dirty_before)),
            "preexisting_dirty_paths": sorted(set(dirty_after) & set(dirty_before)),
        },
        "harness": {
            "phase_before": result_before.phase,
            "phase_after": result_after.phase,
            "phase_advanced_by_adapter": False,
            "next": result_after.next_actions[0] if result_after.next_actions else None,
        },
    }
    atomic_json_write(receipt_path, receipt)
    verification = read_json(run_dir / ARTIFACTS["verification"])
    external_executions = verification.setdefault("external_executions", [])
    if not isinstance(external_executions, list):
        raise HarnessError("verification.external_executions must be an array")
    external_executions.append({
        "adapter": "hometrans",
        "action": HOMETRANS_ACTION,
        "status": execution_status,
        "candidate_only": True,
        "receipt": {
            "path": str(receipt_path),
            "sha256": file_sha256(receipt_path),
        },
    })
    atomic_json_write(run_dir / ARTIFACTS["verification"], verification)
    registered_result = evaluate(str(run_dir))
    print(json.dumps({
        "status": execution_status,
        "adapter": "hometrans",
        "candidate_only": True,
        "receipt": str(receipt_path),
        "log": str(log_path),
        "output_dir": str(output_dir),
        "exit_code": exit_code,
        "harness_phase": registered_result.phase,
        "next": registered_result.next_actions[0] if registered_result.next_actions else None,
    }, ensure_ascii=False, indent=2))
    return 0 if execution_status == "succeeded" else 5

def capture_screen_run(args: argparse.Namespace) -> int:
    """Explicit installation preparation or capture of an already installed build."""
    run_dir = Path(args.run_dir).expanduser().resolve(strict=False)
    artifacts = {name: read_json(run_dir / filename) for name, filename in ARTIFACTS.items()}
    manifest, parity, verification = (artifacts[name] for name in ("manifest", "parity", "verification"))
    current = evaluate(str(run_dir))
    if PHASES.index(current.phase) < PHASES.index("build_passed"):
        raise HarnessError("capture-screen requires a current successful Harness run-build receipt")
    reconcile = getattr(args, "reconcile_installation", False)
    prepare = getattr(args, "prepare_installation", False) or reconcile
    state_id = getattr(args, "state_id", None)
    if not prepare:
        states = {item.get("id") for item in parity.get("ui_scope", {}).get("states", []) if isinstance(item, dict)}
        if not nonempty(state_id) or state_id not in states:
            raise HarnessError("capture-screen requires an approved --state-id")
    hdc = Path(args.hdc).expanduser().resolve(strict=True)
    if not hdc.is_file() or not os.access(hdc, os.X_OK) or hdc.name.lower() not in {"hdc", "hdc.exe"}:
        raise HarnessError("--hdc must resolve to an executable hdc binary")
    connected = subprocess.run([str(hdc), "list", "targets"], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, check=False, text=True, timeout=60, encoding="utf-8", errors="replace")
    if connected.returncode != 0:
        raise HarnessError(f"hdc list targets failed: {connected.stdout.strip()}")
    targets = [line.strip().split()[0] for line in connected.stdout.splitlines()
               if line.strip() and line.strip() not in {"[Empty]", "Empty"}]
    target = args.target.strip() if nonempty(args.target) else ""
    if not target:
        if len(targets) != 1:
            raise HarnessError("capture-screen needs exactly one connected device or an explicit --target")
        target = targets[0]
    if target not in targets:
        raise HarnessError(f"Requested hdc target is not connected: {target}")
    selected_target = manifest.get("application", {}).get("target")
    if selected_target and selected_target != target:
        raise HarnessError("Requested device differs from manifest.application.target")
    artifact_root = manifest.get("artifact_root", str(run_dir))
    output = case_output_path(args.output, artifact_root)
    build = verification.get("build", {})
    api = contract("visual_provenance")
    if prepare:
        bundle = manifest.get("application", {}).get("bundle_name", "")
        if not nonempty(bundle):
            raise HarnessError("Application bundle is unresolved; inspect project AppScope/app.json5 before installation")
        packages = verification.get("package_set", {}).get("packages")
        if packages is not None:
            validate_package_set(verification["package_set"], manifest, verification)
        else:
            packages = [{"path": build.get("artifact_path"), "sha256": build.get("artifact_sha256")}]
        primary = {"path": build.get("artifact_path"), "sha256": build.get("artifact_sha256")}
        actual_bundle = api.package_bundle(primary)
        source_bundle = discover_bundle_name(manifest["harmony_target"], manifest["harmony"]["root"])
        if actual_bundle != bundle or source_bundle and source_bundle != bundle:
            raise HarnessError(f"Application identity mismatch: manifest={bundle}, built package={actual_bundle}, source={source_bundle}; verify then record-context --section application. Do not reinstall or change business code.")
        device_preparation = contract("device").prepare_screen_timeout(contract("runtime"), run_dir, manifest,
            {"hdc": str(hdc), "target": target},
            "installation-screen-timeout:" + target + ":" + str(len(verification.get("install_sessions", []))))
        if reconcile:
            sessions = [s for s in verification.get("install_sessions", []) if s.get("target") == target]
            if not sessions or sessions[-1].get("hdc", {}).get("path") != str(hdc):
                raise HarnessError("Reconciliation needs the latest controlled installation on this device/tool")
            entry = api.reconcile_install(sessions[-1], manifest, verification, current.snapshots["harmony"], output)
        else:
            entry = api.install_session(
                hdc, target, packages, bundle, output,
                source_snapshot=current.snapshots["harmony"],
                build_artifact_sha256=build.get("artifact_sha256"),
            )
        verification.setdefault("install_sessions", []).append(entry)
        payload = {"status": "installation_recorded", "installation_status": entry.get("status"),
                   "device_preparation": device_preparation,
                   "target": target, "installation_session_id": entry.get("id"),
                   "receipt": entry.get("receipt"),
                   "next": "Inspect installation result, navigate to the approved state, then capture-screen without --prepare-installation."}
    else:
        session_id = getattr(args, "installation_session_id", None)
        sessions = [item for item in verification.get("install_sessions", [])
                    if isinstance(item, dict) and item.get("target") == target
                    and (not session_id or item.get("id") == session_id)]
        if not sessions:
            raise HarnessError("No controlled installation session; use capture-screen --prepare-installation only with device-installation authorization")
        entry = sessions[-1]
        issues = api.validate_install(entry, manifest, verification, current.snapshots["harmony"])
        if issues:
            raise HarnessError("; ".join(message for _, message in issues))
        entry = api.capture_session(
            hdc, target, state_id, entry, output,
            source_snapshot=current.snapshots["harmony"],
            build_artifact_sha256=build.get("artifact_sha256"),
        )
        verification.setdefault("captures", []).append(entry)
        issues = api.validate_capture(entry["image"], state_id, manifest, verification, current.snapshots["harmony"])
        if issues:
            raise HarnessError("; ".join(message for _, message in issues))
        payload = {"status": "screen_captured", "state_id": state_id, "target": target,
                   "image": entry["image"], "receipt": entry["receipt"],
                   "next": "Run compare-visual with this registered raw Harmony capture."}
    if prepare:
        for name in ("device", "visual", "functional", "delivery", "independent_review"):
            verification[name] = verification_template()[name]
    upgrade_artifacts_to_v3(*(artifacts[name] for name in ARTIFACTS))
    for name, artifact in artifacts.items():
        atomic_json_write(run_dir / ARTIFACTS[name], artifact)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if not prepare or entry.get("status") == "passed" else 4


def capabilities_run(_args: argparse.Namespace) -> int:
    print(json.dumps(capabilities_payload(), ensure_ascii=False, indent=2))
    return 0


def start_run(args: argparse.Namespace) -> int:
    required_values = {
        "run_dir": args.run_dir,
        "feature_id": args.feature_id,
        "goal": args.goal,
        "mode": args.mode,
        "profile": args.profile,
        "android_root": args.android_root,
        "harmony_root": args.harmony_root,
        "comparison_base": args.comparison_base,
        "android_entry": args.android_entry,
        "harmony_target": args.harmony_target,
    }
    empty = sorted(key for key, value in required_values.items() if not nonempty(value))
    if empty:
        raise HarnessError(f"start arguments cannot be empty: {', '.join(empty)}")
    max_changed_files = getattr(args, "max_changed_files", DEFAULT_MAX_CHANGED_FILES)
    if type(max_changed_files) is not int or not 1 <= max_changed_files <= 10000:
        raise HarnessError("--max-changed-files must be an integer from 1 to 10000")
    args.max_changed_files = max_changed_files
    run_dir = Path(args.run_dir).expanduser().resolve(strict=False)
    if (
        any((run_dir / name).exists() for name in ARTIFACTS.values())
        or (run_dir / JOURNAL_FILENAME).exists()
    ):
        raise HarnessError(f"Harness run already exists at {run_dir}; use resume/status instead")
    default_artifact_root = run_dir.parent if run_dir.name == "harness" else run_dir
    args.artifact_root = str(
        Path(getattr(args, "artifact_root", None) or default_artifact_root)
        .expanduser()
        .resolve(strict=False)
    )
    validate_artifact_root(
        args.harmony_root,
        args.artifact_root,
        str(run_dir),
        args.harmony_target,
        args.android_root,
    )
    profile_path = Path(args.profile).expanduser().resolve(strict=True)
    if not profile_path.is_file() or profile_path.stat().st_size == 0:
        raise HarnessError("Migration profile must be a non-empty persistent file")
    args.profile = str(profile_path)
    args.profile_sha256 = file_sha256(profile_path)
    harmony_root_path = Path(args.harmony_root).expanduser().resolve(strict=True)
    args.comparison_base_commit = str(run_git(
        harmony_root_path,
        "rev-parse",
        "--verify",
        f"{args.comparison_base}^{{commit}}",
    ))
    android = repo_snapshot(args.android_root, args.artifact_root)
    harmony = repo_snapshot(args.harmony_root, args.artifact_root)
    manifest = manifest_template(args, android, harmony)
    fx = fxwiki_api()
    capability = str(getattr(args, "fxwiki_capability", None) or "").strip() or None
    package_relpath = str(getattr(args, "fxwiki_package_relpath", None) or "").strip() or None
    if bool(capability) != bool(package_relpath):
        raise HarnessError(
            "--fxwiki-capability and --fxwiki-package-relpath must be provided together"
        )
    explicit_wiki_root = getattr(args, "fxwiki_root", None)
    configured_wiki = explicit_wiki_root or os.environ.get("FXWIKI_ROOT")
    start_warnings: list[dict[str, str]] = []
    if capability and package_relpath:
        fx.validate_capability(capability)
        fx.validate_package_relpath(package_relpath)
        wiki_root_path = fx.discover_wiki_root(harmony_root_path, configured=configured_wiki)
        if not wiki_root_path:
            raise HarnessError(
                "fxwiki root not found; expected harmony-root/fxwiki/android_wiki/index.md "
                "or --fxwiki-root / FXWIKI_ROOT"
            )
        publish_policy = getattr(args, "wiki_publish_policy", None) or fx.WIKI_PUBLISH_TWO_PHASE
        catalog = fx.load_catalog(wiki_root_path)
        resolution = None
        if catalog is not None:
            try:
                resolution = fx.resolve_catalog_binding(catalog, capability, package_relpath)
            except ValueError as exc:
                raise HarnessError(str(exc)) from exc
            capability = resolution["capability"]
            package_relpath = resolution["package_relpath"]
            if resolution.get("remapped"):
                start_warnings.append({
                    "code": "fxwiki_identity_remapped",
                    "message": (
                        f"Reused catalog {capability} via {resolution.get('match_by')} "
                        f"(requested {resolution.get('requested_capability')} / "
                        f"{resolution.get('requested_package_relpath')}); will not create a duplicate package"
                    ),
                })
        catalog_match = None
        if resolution:
            catalog_match = {
                "match_by": resolution.get("match_by"),
                "requested_capability": resolution.get("requested_capability"),
                "requested_package_relpath": resolution.get("requested_package_relpath"),
                "remapped": bool(resolution.get("remapped")),
            }
        bridge = fx.bridge_template(
            capability=capability,
            feature_id=manifest["feature_id"],
            wiki_root=str(wiki_root_path),
            package_relpath=package_relpath,
            run_id=manifest["run_id"],
            harness_run_dir=manifest["harness_run_dir"],
            android_head=manifest["android"]["head"],
            harmony_head=manifest["harmony"]["head"],
            wiki_publish_policy=publish_policy,
            catalog_match=catalog_match,
        )
        fx.write_bridge(Path(manifest["artifact_root"]), bridge)
        manifest["code_intelligence"]["fxwiki"] = fx.fxwiki_binding_for_manifest(
            wiki_root_path,
            capability,
            package_relpath,
            fx.BRIDGE_FILENAME,
            publish_policy,
            resolution=resolution if catalog is not None else {
                "status": fx.BINDING_CATALOG_MISSING,
                "capability": capability,
                "package_relpath": package_relpath,
                "match_by": None,
                "requested_capability": capability,
                "requested_package_relpath": package_relpath,
                "remapped": False,
            },
        )
    else:
        wiki_root_path = fx.discover_wiki_root(harmony_root_path, configured=explicit_wiki_root)
        if wiki_root_path:
            start_warnings.append({
                "code": "fxwiki_unbound",
                "message": (
                    "fxwiki exists but start omitted --fxwiki-capability / "
                    "--fxwiki-package-relpath; catalog lookup and code_map publish are blocked"
                ),
            })
    workflow = getattr(args, "workflow", "legacy_migration")
    if workflow == "feature_delivery":
        manifest.update({"schema_version": 4, "workflow": workflow,
                         "delivery_input": read_json(Path(args.input).expanduser().resolve(strict=True))
                         if getattr(args, "input", None) else contract("delivery").input_template()})
        manifest["gate_versions"]["feature_delivery"] = 1
        if getattr(args, "input", None):
            issues = contract("delivery").validate_inputs(manifest, delivery_api())
            if issues:
                raise HarnessError("; ".join(message for _, message in issues))
    elif workflow != "legacy_migration" or getattr(args, "input", None):
        raise HarnessError("--input 仅适用于 feature_delivery 工作流")
    atomic_json_write(run_dir / ARTIFACTS["manifest"], manifest)
    for name, template in (("evidence", evidence_template), ("parity", parity_template),
                           ("traceability", traceability_template), ("verification", verification_template)):
        value = template()
        value["schema_version"] = manifest["schema_version"]
        if name == "parity" and feature_delivery(manifest):
            value["delivery_scope"] = contract("delivery").scope_template()
        atomic_json_write(run_dir / ARTIFACTS[name], value)
    append_journal_event(run_dir, {
        "operation_id": f"start:{manifest['run_id']}",
        "command": "start",
        "status": "committed",
        "payload_sha256": canonical_sha256({
            "feature_id": manifest["feature_id"],
            "goal": manifest["goal"],
            "mode": manifest["mode"],
            "android": manifest["android"],
            "harmony": manifest["harmony"],
        }),
        "target": "run",
        "before_sha256": None,
        "after_sha256": canonical_sha256(manifest),
    })
    started = {
        "status": "started",
        "run_dir": str(run_dir),
        "artifacts": {key: str(run_dir / name) for key, name in ARTIFACTS.items()},
        "next": "Update manifest code-intelligence status, then run status.",
        "fxwiki": manifest.get("code_intelligence", {}).get("fxwiki", {}),
    }
    if start_warnings:
        started["warnings"] = start_warnings
    print(json.dumps(started, ensure_ascii=False, indent=2))
    return 0


def add_issue(target: list[dict[str, str]], code: str, message: str) -> None:
    target.append({"code": code, "message": message})


def nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def normalized_score(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and 0.0 <= float(value) <= 1.0
    )


def read_visual_comparison_report(
    path: Path,
    expected: dict[str, Any],
) -> dict[str, Any]:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HarnessError(f"Visual comparison report must be valid JSON: {path}: {exc}") from exc
    if not isinstance(report, dict):
        raise HarnessError("Visual comparison report must be a JSON object")
    if not nonempty(report.get("generated_at")):
        raise HarnessError("Visual comparison report needs generated_at")
    # A known compatible engine's unchanged report remains valid after rechecking
    # every metric/input under this engine. Preserve its original tool fingerprint.
    if compatible_engine_receipt(report.get("tool")):
        expected = dict(expected)
        expected["tool"] = {**expected["tool"],
                            "script_sha256": report["tool"]["script_sha256"],
                            "engine_files": report["tool"]["engine_files"]}
    if report != expected:
        raise HarnessError(
            "Visual comparison report does not match the Harness-recomputed pair/ROI results"
        )
    return report


def all_passed_cases(section: dict[str, Any]) -> bool:
    """Legacy v1/v2 receipt validator."""
    cases = section.get("cases", [])
    return section.get("status") == "passed" and bool(cases) and all(
        case.get("status") == "passed" and nonempty(case.get("evidence")) for case in cases
    )


def IDs(items: Iterable[dict[str, Any]]) -> set[str]:
    return {str(item.get("id")) for item in items if nonempty(item.get("id"))}


def snapshot_matches(recorded: Any, current: dict[str, Any]) -> bool:
    if not isinstance(recorded, dict):
        return False
    return all(recorded.get(key) == current.get(key) for key in (
        "root", "branch", "head", "worktree_fingerprint"
    ))


def filesystem_path(path: Path) -> Path:
    """Use extended Windows paths for IO without changing persisted identities."""
    if os.name != "nt":
        return path
    value = str(path.absolute())
    if value.startswith("\\\\?\\"):
        return Path(value)
    return Path("\\\\?\\UNC\\" + value[2:] if value.startswith("\\\\") else "\\\\?\\" + value)


def resolved_source_path(path: Path, strict: bool = True) -> Path:
    value = str(filesystem_path(path).resolve(strict=strict))
    if os.name == "nt":
        if value.startswith("\\\\?\\UNC\\"):
            value = "\\\\" + value[8:]
        elif value.startswith("\\\\?\\"):
            value = value[4:]
    return Path(value)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with filesystem_path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def image_dimensions(path: Path) -> tuple[str, int, int]:
    """Return format and dimensions for a real PNG/JPEG evidence image."""
    try:
        from PIL import Image
        with Image.open(path) as image:
            image_format = str(image.format or "").lower()
            width, height = image.size
            image.verify()
    except (ImportError, OSError, ValueError) as exc:
        raise HarnessError(f"Visual evidence must be a fully decodable PNG or JPEG: {path}: {exc}") from exc
    if image_format not in {"png", "jpeg"} or width <= 0 or height <= 0:
        raise HarnessError(f"Visual evidence must be a valid PNG or JPEG image: {path}")
    return image_format, width, height


def canonical_sha256(value: Any) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def resolve_under_root(path_value: str, root_value: str, *, must_exist: bool) -> Path:
    root = Path(root_value).expanduser().resolve(strict=True)
    path = Path(path_value).expanduser()
    if not path.is_absolute():
        path = root / path
    path = path.resolve(strict=must_exist)
    if path == root or root not in path.parents:
        raise HarnessError(f"Path must live below {root}: {path}")
    return path


def validate_package_set(
    package_set: Any,
    manifest: dict[str, Any],
    verification: dict[str, Any],
) -> None:
    if not isinstance(package_set, dict):
        raise HarnessError("record-package-set input must be a JSON object")
    if package_set.get("schema_version") != PACKAGE_SET_SCHEMA_VERSION:
        raise HarnessError(
            f"package-set schema_version must be {PACKAGE_SET_SCHEMA_VERSION}"
        )
    if package_set.get("run_id") != manifest.get("run_id"):
        raise HarnessError("package-set run_id must match manifest.run_id")
    build = verification.get("build")
    if not isinstance(build, dict) or build.get("status") != "passed":
        raise HarnessError("package-set requires a passed Harness build receipt")
    if package_set.get("build_receipt_sha256") != canonical_sha256(build):
        raise HarnessError("package-set build_receipt_sha256 is stale or invalid")
    packages = package_set.get("packages")
    if not isinstance(packages, list) or not packages:
        raise HarnessError("package-set packages must be a non-empty list")
    ids: set[str] = set()
    primary_count = 0
    current_harmony = repo_snapshot(
        manifest["harmony"]["root"], manifest.get("artifact_root")
    )
    for package in packages:
        if not isinstance(package, dict):
            raise HarnessError("package-set package entries must be JSON objects")
        package_id = package.get("id")
        if not nonempty(package_id) or package_id in ids:
            raise HarnessError("package-set package ids must be non-empty and unique")
        ids.add(str(package_id))
        kind = package.get("kind")
        if kind not in {"hap", "hsp", "app", "feature_hap"}:
            raise HarnessError("package kind must be hap, hsp, app, or feature_hap")
        role = package.get("role")
        if role not in {"primary", "dependency", "test"}:
            raise HarnessError("package role must be primary, dependency, or test")
        primary_count += role == "primary"
        path = resolve_under_root(
            str(package.get("path", "")), manifest["artifact_root"], must_exist=True
        )
        expected_suffix = ".hap" if kind == "feature_hap" else f".{kind}"
        if path.suffix.lower() != expected_suffix:
            raise HarnessError(f"package {package_id} extension does not match kind={kind}")
        validate_hvigor_artifact(path)
        if package.get("sha256") != file_sha256(path):
            raise HarnessError(f"package {package_id} sha256 is stale or invalid")
        if not snapshot_matches(package.get("source_snapshot"), current_harmony):
            raise HarnessError(f"package {package_id} source_snapshot is stale")
        if role == "primary" and (
            str(path) != build.get("artifact_path")
            or package.get("sha256") != build.get("artifact_sha256")
        ):
            raise HarnessError("package-set primary must be the package produced by run-build")
    if primary_count != 1:
        raise HarnessError("package-set must contain exactly one primary package")


def validate_adapter_descriptor(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise HarnessError("Adapter descriptor must be a JSON object")
    allowed_keys = {
        "adapter_protocol_version", "id", "version", "capabilities",
        "executable", "environment_allowlist",
    }
    if set(value) - allowed_keys:
        raise HarnessError(f"Unknown Adapter descriptor fields: {sorted(set(value) - allowed_keys)}")
    if value.get("adapter_protocol_version") != ADAPTER_PROTOCOL_VERSION:
        raise HarnessError(
            f"Adapter protocol must be {ADAPTER_PROTOCOL_VERSION}"
        )
    adapter_id = value.get("id")
    if not isinstance(adapter_id, str) or re.fullmatch(
        r"[a-z0-9][a-z0-9._-]{1,63}", adapter_id
    ) is None:
        raise HarnessError("Adapter id must match [a-z0-9][a-z0-9._-]{1,63}")
    if not nonempty(value.get("version")):
        raise HarnessError("Adapter version must be non-empty")
    capabilities = value.get("capabilities")
    if (
        not isinstance(capabilities, list)
        or not capabilities
        or any(not isinstance(capability, str) for capability in capabilities)
        or len(set(capabilities)) != len(capabilities)
        or not set(capabilities) <= ADAPTER_CAPABILITIES
    ):
        raise HarnessError(
            f"Adapter capabilities must be a unique non-empty subset of {sorted(ADAPTER_CAPABILITIES)}"
        )
    executable = value.get("executable")
    if not isinstance(executable, dict):
        raise HarnessError("Adapter executable must be a path/sha256 object")
    if set(executable) != {"path", "sha256"}:
        raise HarnessError("Adapter executable must contain exactly path and sha256")
    path = Path(str(executable.get("path", ""))).expanduser().resolve(strict=True)
    if not path.is_file() or not os.access(path, os.X_OK):
        raise HarnessError("Adapter executable must be an executable file")
    try:
        contract("runtime").executable_argv([str(path)])
    except ValueError as exc:
        raise HarnessError(str(exc)) from exc
    if executable.get("sha256") != file_sha256(path):
        raise HarnessError("Adapter executable sha256 is stale or invalid")
    environment_allowlist = value.get("environment_allowlist", [])
    if (
        not isinstance(environment_allowlist, list)
        or any(
            not isinstance(name, str)
            or re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", name) is None
            for name in environment_allowlist
        )
        or len(environment_allowlist) != len(set(environment_allowlist))
    ):
        raise HarnessError("Adapter environment_allowlist must contain unique environment names")
    normalized = json.loads(json.dumps(value))
    normalized["executable"]["path"] = str(path)
    return normalized


def adapter_validate_run(args: argparse.Namespace) -> int:
    descriptor = validate_adapter_descriptor(
        read_json(Path(args.descriptor).expanduser().resolve(strict=True))
    )
    print(json.dumps({
        "status": "valid",
        "descriptor": descriptor,
        "descriptor_sha256": canonical_sha256(descriptor),
    }, ensure_ascii=False, indent=2))
    return 0


def validate_adapter_receipt(
    receipt: Any,
    descriptor: dict[str, Any],
    operation_id: str,
    capability: str,
    manifest: dict[str, Any],
) -> None:
    if not isinstance(receipt, dict):
        raise HarnessError("Adapter receipt must be a JSON object")
    expected = {
        "adapter_protocol_version": ADAPTER_PROTOCOL_VERSION,
        "operation_id": operation_id,
        "run_id": manifest.get("run_id"),
        "adapter_id": descriptor["id"],
        "adapter_version": descriptor["version"],
        "capability": capability,
    }
    for key, value in expected.items():
        if receipt.get(key) != value:
            raise HarnessError(f"Adapter receipt {key} does not match the request")
    if receipt.get("status") not in {"succeeded", "failed"}:
        raise HarnessError("Adapter receipt status must be succeeded or failed")
    outputs = receipt.get("outputs")
    if not isinstance(outputs, list):
        raise HarnessError("Adapter receipt outputs must be a list")
    allowed_roots = [
        Path(manifest["artifact_root"]).resolve(strict=True),
        Path(manifest["android"]["root"]).resolve(strict=True),
        Path(manifest["harmony"]["root"]).resolve(strict=True),
    ]
    seen: set[str] = set()
    for output in outputs:
        if not isinstance(output, dict) or not nonempty(output.get("path")):
            raise HarnessError("Adapter output must be a path/sha256 object")
        path = Path(str(output["path"])).expanduser().resolve(strict=True)
        if str(path) in seen:
            raise HarnessError("Adapter receipt output paths must be unique")
        seen.add(str(path))
        if not path.is_file() or not any(path == root or root in path.parents for root in allowed_roots):
            raise HarnessError(f"Adapter output is outside the migration roots: {path}")
        if output.get("sha256") != file_sha256(path):
            raise HarnessError(f"Adapter output sha256 is stale or invalid: {path}")


def adapter_run(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser().resolve(strict=False)
    operation_id = str(args.operation_id).strip()
    timeout_seconds = int(getattr(args, "timeout_seconds", 1800))
    if timeout_seconds <= 0:
        raise HarnessError("--timeout-seconds must be positive")
    if not operation_id:
        raise HarnessError("--operation-id must be non-empty")
    descriptor = validate_adapter_descriptor(
        read_json(Path(args.descriptor).expanduser().resolve(strict=True))
    )
    capability = str(args.capability)
    if capability not in descriptor["capabilities"]:
        raise HarnessError(f"Adapter {descriptor['id']} does not declare capability {capability}")
    input_payload = read_json(Path(args.input).expanduser().resolve(strict=True))
    manifest = read_json(run_dir / ARTIFACTS["manifest"])
    artifacts = [read_json(run_dir / filename) for filename in ARTIFACTS.values()]
    assert_writable_run(manifest, artifacts)
    artifact_root = manifest["artifact_root"]
    receipt_path = resolve_under_root(args.output, artifact_root, must_exist=False)
    log_path = resolve_under_root(args.log, artifact_root, must_exist=False)
    request = {
        "adapter_protocol_version": ADAPTER_PROTOCOL_VERSION,
        "operation_id": operation_id,
        "run_id": manifest["run_id"],
        "feature_id": manifest["feature_id"],
        "capability": capability,
        "payload": input_payload,
    }
    payload_sha256 = canonical_sha256({
        "descriptor": descriptor,
        "request": request,
        "output": str(receipt_path),
        "log": str(log_path),
        "timeout_seconds": timeout_seconds,
    })
    request_path = Path(artifact_root) / "adapter-requests" / f"{hashlib.sha256(operation_id.encode()).hexdigest()}.json"

    with locked_run(run_dir):
        prior = operation_events(read_journal(run_dir), operation_id)
        for event in prior:
            if event.get("command") != "adapter-run" or event.get("payload_sha256") != payload_sha256:
                raise HarnessError(
                    f"operation_id {operation_id!r} was already used for a different adapter request"
                )
        committed = next(
            (event for event in reversed(prior) if event.get("status") == "committed"), None
        )
        if committed is not None:
            print(json.dumps({
                "status": "already_committed",
                "operation_id": operation_id,
                "idempotent": True,
                "receipt": str(receipt_path),
            }, ensure_ascii=False, indent=2))
            return 0
        failed = next(
            (event for event in reversed(prior) if event.get("status") == "failed"), None
        )
        if failed is not None:
            # A candidate receipt cannot overturn a known failed execution.
            print(json.dumps({
                "status": "adapter_failed",
                "operation_id": operation_id,
                "idempotent": True,
                "exit_code": failed.get("exit_code"),
                "reason": failed.get("reason"),
                "log": str(log_path),
            }, ensure_ascii=False, indent=2))
            return 5
        started = next(
            (event for event in reversed(prior) if event.get("status") == "started"), None
        )
        if started is not None:
            if receipt_path.is_file():
                receipt = read_json(receipt_path)
                validate_adapter_receipt(
                    receipt, descriptor, operation_id, capability, manifest
                )
                if receipt.get("status") != "succeeded":
                    raise HarnessError("The in-doubt adapter receipt records failure")
                append_journal_event(run_dir, {
                    "operation_id": operation_id,
                    "command": "adapter-run",
                    "status": "committed",
                    "payload_sha256": payload_sha256,
                    "target": str(receipt_path),
                    "recovered": True,
                })
                print(json.dumps({
                    "status": "recovered_commit",
                    "operation_id": operation_id,
                    "receipt": str(receipt_path),
                }, ensure_ascii=False, indent=2))
                return 0
            raise HarnessError(
                f"adapter operation {operation_id!r} is in doubt; it will not be rerun without a valid receipt"
            )
        assert_execution_allowed(run_dir, operation_id)
        # Check the current dossier under the same lock as the execution. A candidate
        # resource or UI adapter still changes implementation and needs human review.
        current_artifacts = {
            key: read_json(run_dir / filename) for key, filename in ARTIFACTS.items()
        }
        manifest = current_artifacts["manifest"]
        assert_writable_run(manifest, current_artifacts.values())
        if capability in IMPLEMENTATION_ADAPTER_CAPABILITIES:
            require_current_gate_contract(manifest)
            current_gate = evaluate(str(run_dir))
            if not current_gate.gates.get("ui_prototype_approved"):
                raise HarnessError(
                    f"Adapter capability {capability} mutates Harmony implementation and requires "
                    f"Harness phase ui_prototype_approved; current phase is {current_gate.phase}"
                )
        if receipt_path.exists() or log_path.exists():
            raise HarnessError("Adapter output and log paths must not already exist")
        request_path.parent.mkdir(parents=True, exist_ok=True)
        if request_path.exists():
            existing_request = read_json(request_path)
            if existing_request != request:
                raise HarnessError("Adapter request path already contains different content")
        else:
            atomic_json_write(request_path, request)
        executable_path = Path(descriptor["executable"]["path"])
        if descriptor["executable"]["sha256"] != file_sha256(executable_path):
            raise HarnessError("Adapter executable changed after descriptor validation")
        append_journal_event(run_dir, {
            "operation_id": operation_id,
            "command": "adapter-run",
            "status": "started",
            "payload_sha256": payload_sha256,
            "target": str(receipt_path),
            "adapter_id": descriptor["id"],
            "capability": capability,
        })
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        argv = [
            descriptor["executable"]["path"],
            "--harness-adapter-request", str(request_path),
            "--harness-adapter-output", str(receipt_path),
        ]
        inherited_environment = {
            name: value
            for name, value in os.environ.items()
            if name.upper() in {"PATH", "LANG", "LC_ALL", "TMPDIR", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATHEXT", "PYTHONUTF8"}
            or name in descriptor.get("environment_allowlist", [])
        }
        try:
            completed = subprocess.run(
                contract("runtime").executable_argv(argv),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                text=True,
                timeout=timeout_seconds,
                env=inherited_environment,
             encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout if isinstance(exc.stdout, str) else ""
            stderr = exc.stderr if isinstance(exc.stderr, str) else ""
            log_path.write_text(
                "argv: " + shlex.join(argv) + "\n"
                + f"timeout_seconds: {timeout_seconds}\n"
                + "status: timed_out\nstdout:\n" + stdout
                + "\nstderr:\n" + stderr,
                encoding="utf-8",
            )
            append_journal_event(run_dir, {
                "operation_id": operation_id,
                "command": "adapter-run",
                "status": "failed",
                "payload_sha256": payload_sha256,
                "target": str(receipt_path),
                "reason": "timed_out",
            })
            print(json.dumps({
                "status": "adapter_timed_out",
                "operation_id": operation_id,
                "timeout_seconds": timeout_seconds,
                "log": str(log_path),
            }, ensure_ascii=False, indent=2))
            return 5
        log_path.write_text(
            "argv: " + shlex.join(argv) + "\n"
            + f"exit_code: {completed.returncode}\n"
            + "stdout:\n" + completed.stdout
            + "\nstderr:\n" + completed.stderr,
            encoding="utf-8",
        )
        if completed.returncode != 0:
            append_journal_event(run_dir, {
                "operation_id": operation_id,
                "command": "adapter-run",
                "status": "failed",
                "payload_sha256": payload_sha256,
                "target": str(receipt_path),
                "exit_code": completed.returncode,
            })
            print(json.dumps({
                "status": "adapter_failed",
                "operation_id": operation_id,
                "exit_code": completed.returncode,
                "log": str(log_path),
            }, ensure_ascii=False, indent=2))
            return 5
        if not receipt_path.is_file():
            raise HarnessError("Adapter exited 0 without producing its receipt")
        receipt_path = resolve_under_root(
            str(receipt_path), artifact_root, must_exist=True
        )
        receipt = read_json(receipt_path)
        validate_adapter_receipt(receipt, descriptor, operation_id, capability, manifest)
        if receipt.get("status") != "succeeded":
            append_journal_event(run_dir, {
                "operation_id": operation_id,
                "command": "adapter-run",
                "status": "failed",
                "payload_sha256": payload_sha256,
                "target": str(receipt_path),
                "exit_code": completed.returncode,
            })
            return 5
        append_journal_event(run_dir, {
            "operation_id": operation_id,
            "command": "adapter-run",
            "status": "committed",
            "payload_sha256": payload_sha256,
            "target": str(receipt_path),
            "receipt_sha256": file_sha256(receipt_path),
            "log_sha256": file_sha256(log_path),
            "recovered": False,
        })
    print(json.dumps({
        "status": "adapter_succeeded",
        "operation_id": operation_id,
        "receipt": str(receipt_path),
        "log": str(log_path),
    }, ensure_ascii=False, indent=2))
    return 0


def ui_review_scope_sha256(evidence: dict[str, Any], parity: dict[str, Any]) -> str:
    referenced = set(evidence.get("review_package", {}).get("evidence_ids", []))
    referenced.update(ref for item in parity.get("items", []) for ref in item.get("evidence_ids", []))
    referenced.update(ref for item in parity.get("ui_scope", {}).get("states", []) for ref in item.get("evidence_ids", []))
    payload = {
        "evidence": {
            "items": [item for item in evidence.get("items", []) if item.get("id") in referenced],
            "conflicts": [item for item in evidence.get("conflicts", []) if set(item.get("evidence_ids", [])) & referenced],
        },
        "scope_approval": parity.get("scope_approval", {}),
        "ui_scope": parity.get("ui_scope", {}),
        "parity_items": parity.get("items", []),
    }
    return canonical_sha256(payload)


def delivery_facts_sha256(
    manifest: dict[str, Any],
    evidence: dict[str, Any],
    parity: dict[str, Any],
    traceability: dict[str, Any],
    verification: dict[str, Any],
) -> str:
    verification_without_delivery = {
        key: value for key, value in verification.items() if key != "delivery"
    }
    return canonical_sha256({
        # Delivery documents describe the complete migration contract. Hash the
        # complete manifest so changing goals, entries, targets, profiles,
        # artifact boundaries, or gate versions always makes them stale.
        "manifest": manifest,
        "evidence": evidence,
        "parity": parity,
        "traceability": traceability,
        "verification": verification_without_delivery,
    })


def upgrade_artifacts_to_v3(
    manifest: dict[str, Any],
    evidence: dict[str, Any],
    parity: dict[str, Any],
    traceability: dict[str, Any],
    verification: dict[str, Any],
) -> None:
    artifacts = (manifest, evidence, parity, traceability, verification)
    protocol_version = manifest.get("harness_protocol_version")
    if (
        protocol_version is not None
        and (
            type(protocol_version) is not int
            or protocol_version not in SUPPORTED_PROTOCOL_VERSIONS
        )
    ):
        raise HarnessError(
            "Cannot upgrade artifacts written by unsupported Harness protocol "
            f"{protocol_version!r}; use a Harness version that explicitly supports it"
        )
    artifact_versions = [artifact.get("schema_version") for artifact in artifacts]
    if protocol_version is None:
        if any(
            type(version) is not int or version not in READABLE_SCHEMA_VERSIONS
            for version in artifact_versions
        ):
            raise HarnessError(
                "Cannot upgrade an unversioned run with an unreadable artifact schema"
            )
    elif any(
        type(version) is not int or version not in WRITABLE_SCHEMA_VERSIONS
        for version in artifact_versions
    ):
        raise HarnessError(
            "Cannot upgrade a protocol-versioned run that claims a legacy artifact schema; "
            "restore the original artifacts instead of downgrading them"
        )
    if feature_delivery(manifest):
        assert_writable_run(manifest, artifacts)
        require_current_gate_contract(manifest)
        if any(value.get("schema_version") != 4 for value in artifacts):
            raise HarnessError("同期需求五份档案必须保持 schema 4")
        return
    manifest["harness_protocol_version"] = HARNESS_PROTOCOL_VERSION
    manifest["harness_quality_version"] = HARNESS_QUALITY_VERSION
    manifest["harness_implementation_id"] = HARNESS_IMPLEMENTATION_ID
    for artifact in artifacts:
        artifact["schema_version"] = SCHEMA_VERSION
    markers = manifest.setdefault("gate_versions", {})
    markers["ui_review"] = 2
    markers["post_implementation_visual"] = 1
    markers["visual_comparison_policy"] = VISUAL_POLICY_VERSION
    markers["change_scope"] = 1
    markers["interaction_contract"] = 1
    markers["execution_discipline"] = 1
    markers["delivery"] = 1
    execution_policy = manifest.setdefault("execution_policy", {})
    execution_policy.setdefault("mode", "strict")
    execution_policy.setdefault(
        "status_heartbeat", "after_each_evidence_scope_or_code_batch"
    )
    execution_policy.setdefault("max_changed_files", DEFAULT_MAX_CHANGED_FILES)
    execution_policy.setdefault("mcp_policy", DEFAULT_MCP_POLICY)
    if not nonempty(manifest.get("profile_sha256")) and nonempty(manifest.get("profile")):
        try:
            profile_path = Path(str(manifest["profile"])).expanduser().resolve(strict=True)
            manifest["profile_sha256"] = file_sha256(profile_path)
        except (FileNotFoundError, OSError):
            manifest["profile_sha256"] = ""
    if (
        not nonempty(manifest.get("comparison_base_commit"))
        and nonempty(manifest.get("comparison_base"))
        and isinstance(manifest.get("harmony"), dict)
        and nonempty(manifest["harmony"].get("root"))
    ):
        try:
            manifest["comparison_base_commit"] = str(run_git(
                Path(manifest["harmony"]["root"]),
                "rev-parse",
                "--verify",
                f"{manifest['comparison_base']}^{{commit}}",
            ))
        except HarnessError:
            manifest["comparison_base_commit"] = ""
    review = parity.setdefault("ui_review", parity_template()["ui_review"])
    parity.setdefault("ui_scope", parity_template()["ui_scope"])
    retrieval = evidence.setdefault("retrieval", evidence_template()["retrieval"])
    retrieval.setdefault("policy", DEFAULT_MCP_POLICY)
    retrieval.setdefault("local_attempts", [])
    traceability.setdefault("change_scope", traceability_template()["change_scope"])
    review.setdefault("approval_reference", "")
    review.setdefault("approval_evidence", None)
    review.setdefault("android_sources", [])
    review.setdefault("required_states", [
        Path(str(item.get("path", ""))).stem
        for item in review.get("artifacts", [])
        if isinstance(item, dict) and item.get("role") == "prototype"
    ])
    template = verification_template()
    verification.setdefault("visual", template["visual"])
    verification.setdefault("captures", [])
    if "functional" not in verification:
        verification["functional"] = verification.pop("parity", template["functional"])
    else:
        verification.pop("parity", None)
    verification.setdefault("delivery", template["delivery"])
    device = verification.setdefault("device", template["device"])
    device.setdefault("source_snapshot", None)
    device.setdefault("environment", template["device"]["environment"])
    functional = verification.setdefault("functional", template["functional"])
    functional.setdefault("source_snapshot", None)
    functional.setdefault("hap_sha256", "")
    functional.setdefault("device_environment_sha256", "")
    visual = verification.setdefault("visual", template["visual"])
    visual.setdefault("source_snapshot", None)
    visual.setdefault("not_applicable_receipt", None)
    if review.get("status") == "not_applicable" and visual.get("status") == "not_run":
        visual["status"] = "not_applicable"
        visual["not_applicable_receipt"] = {
            "reviewer_kind": review.get("reviewer_kind"),
            "reviewer": review.get("reviewer"),
            "basis": review.get("basis"),
            "reviewed_at": review.get("reviewed_at"),
            "approval_reference": review.get("approval_reference"),
            "approval_evidence": review.get("approval_evidence"),
        }
    build = verification.setdefault("build", template["build"])
    build.setdefault("command_argv", [])
    build.setdefault("artifact_path", "")
    build.setdefault("artifact_sha256", "")
    build.setdefault("runner_receipt", None)
    static = verification.setdefault("static", template["static"])
    static.setdefault("source_snapshot", None)
    verification.setdefault("external_executions", [])


def resolve_review_artifact(path_value: str, harmony_root: str, run_dir: str | None = None, artifact_root: str | None = None) -> Path:
    path = Path(path_value).expanduser()
    allowed_roots = [Path(harmony_root).expanduser().resolve(strict=True)]
    if artifact_root:
        allowed_roots.append(Path(artifact_root).expanduser().resolve(strict=True))
    if run_dir:
        allowed_roots.append(Path(run_dir).expanduser().resolve(strict=True))
    candidates = [path]
    if not path.is_absolute():
        candidates = [root / path for root in reversed(allowed_roots)]
    resolved: Path | None = None
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=True)
            break
        except (FileNotFoundError, OSError):
            continue
    if resolved is None:
        raise FileNotFoundError(path_value)
    if not any(resolved == root or root in resolved.parents for root in allowed_roots):
        raise HarnessError(
            "UI review artifacts must live in the Harmony repository or the registered artifact directory"
        )
    return resolved


def review_artifact_record(
    role: str,
    path_value: str,
    harmony_root: str,
    run_dir: str,
    *,
    state_id: str | None = None,
    artifact_root: str | None = None,
) -> dict[str, str]:
    path = resolve_review_artifact(path_value, harmony_root, run_dir, artifact_root)
    if not path.is_file():
        raise HarnessError(f"UI review artifact is not a file: {path}")
    record = {"role": role, "path": str(path), "sha256": file_sha256(path)}
    if state_id is not None:
        record["state_id"] = state_id
    return record


def case_artifact_record(
    role: str,
    path_value: str,
    harmony_root: str,
    artifact_root: str,
    *,
    state_id: str | None = None,
) -> dict[str, str]:
    record = review_artifact_record(
        role,
        path_value,
        harmony_root,
        artifact_root,
        state_id=state_id,
    )
    path = Path(record["path"]).resolve(strict=True)
    root = Path(artifact_root).expanduser().resolve(strict=True)
    if path != root and root not in path.parents:
        raise HarnessError(
            "Post-build evidence and four delivery documents must live under manifest.artifact_root"
        )
    return record


def case_output_path(path_value: str, artifact_root: str) -> Path:
    root = Path(artifact_root).expanduser().resolve(strict=True)
    path = Path(path_value).expanduser()
    if not path.is_absolute():
        path = root / path
    path = path.resolve(strict=False)
    if path == root or root not in path.parents:
        raise HarnessError("Generated comparison report must live under manifest.artifact_root")
    if path.exists():
        raise HarnessError(
            f"Generated comparison report already exists; use a new versioned path: {path}"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def trusted_tool_record(path: Path) -> dict[str, str]:
    resolved = path.expanduser().resolve(strict=True)
    stat = resolved.stat()
    cache_key = (str(resolved), stat.st_mtime_ns, stat.st_size)
    digest = _TOOL_HASH_CACHE.get(cache_key)
    if digest is None:
        digest = file_sha256(resolved)
        _TOOL_HASH_CACHE[cache_key] = digest
    return {"path": str(resolved), "sha256": digest}


def is_trusted_deveco_tool(path: Path) -> bool:
    resolved = path.expanduser().resolve(strict=True)
    configured = os.environ.get("MIGRATION_HARNESS_DEVECO_TOOLS", "[]")
    try:
        extra = json.loads(configured)
        if not isinstance(extra, list) or any(not isinstance(p, str) or not Path(p).is_absolute() for p in extra):
            raise ValueError("Expected absolute tools roots")
    except (ValueError, TypeError) as exc:
        raise HarnessError("Invalid configured DevEco tools roots") from exc
    defaults = [layout["tools_root"] for home in contract("runtime").default_deveco_homes()
                if (layout := contract("runtime").deveco_layout(home))]
    for root_value in (*TRUSTED_DEVECO_TOOLS_ROOTS, *map(Path, extra + defaults)):
        try:
            root = root_value.expanduser().resolve(strict=True)
        except (FileNotFoundError, OSError):
            continue
        if resolved == root or root in resolved.parents:
            return True
    return False


def normalized_hvigor_command(
    values: Any,
    harmony_root: str,
) -> tuple[list[str], list[dict[str, str]]]:
    if not isinstance(values, list):
        raise HarnessError("Hvigor command must be an argv list, not a shell string")
    argv = [str(value) for value in values]
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv or not all(nonempty(value) for value in argv):
        raise HarnessError("Hvigor command argv cannot be empty")
    root = Path(harmony_root).expanduser().resolve(strict=True)
    executable_path = Path(argv[0]).expanduser()
    if not executable_path.is_absolute():
        executable_path = root / executable_path
    executable_path = executable_path.resolve(strict=True)
    executable = executable_path.name.lower()
    tool_paths = [executable_path]
    if executable in {"node", "node.exe"}:
        if len(argv) < 2:
            raise HarnessError("Node build commands must invoke hvigorw.js directly")
        script_path = Path(argv[1]).expanduser()
        if not script_path.is_absolute():
            script_path = root / script_path
        script_path = script_path.resolve(strict=True)
        if script_path.name.lower() != "hvigorw.js":
            raise HarnessError("Node build commands must invoke hvigorw.js directly")
        tool_paths.append(script_path)
        argv[1] = str(script_path)
    elif executable not in {"hvigorw", "hvigorw.bat", "hvigorw.exe"}:
        raise HarnessError("Build command must invoke the project's real hvigorw/hvigorw.js")
    if not all(is_trusted_deveco_tool(path) for path in tool_paths):
        raise HarnessError(
            "Hvigor executable and hvigorw.js must resolve inside an installed trusted DevEco Studio tools directory"
        )
    if root == executable_path or root in executable_path.parents:
        raise HarnessError("DevEco tools must be installed outside the Harmony source tree")
    if os.name == "nt" and executable_path.suffix.lower() in {".bat", ".cmd"}:
        raise HarnessError("On Windows use the configured node.exe + hvigorw.js argv prefix")
    argv[0] = str(executable_path)
    tasks = {"assemblehap", "assemblehsp", "assembleapp"}
    if not any(value.lower() in tasks for value in argv):
        raise HarnessError("Hvigor command must run assembleHap, assembleHsp, or assembleApp")
    if "--mode" not in argv:
        raise HarnessError("Hvigor command must declare --mode")
    property_values = [
        argv[index + 1]
        for index, value in enumerate(argv[:-1])
        if value == "-p"
    ]
    if not any(value.startswith("product=") for value in property_values):
        raise HarnessError("Hvigor command must declare -p product=...")
    if not any(value.startswith("buildMode=") for value in property_values):
        raise HarnessError("Hvigor command must declare -p buildMode=...")
    return argv, [trusted_tool_record(path) for path in tool_paths]


def validate_hvigor_artifact(path: Path) -> None:
    if path.suffix.lower() not in {".hap", ".hsp", ".app"}:
        raise HarnessError("Build artifact must be a .hap, .hsp, or .app package")
    if not path.is_file() or not zipfile.is_zipfile(path):
        raise HarnessError("Build artifact must be a non-empty ZIP-based Harmony package")


def validate_build_receipt(
    build: Any,
    current_harmony: dict[str, Any],
    harmony_root: str,
    artifact_root: str,
    schema_version: int,
) -> tuple[bool, list[tuple[str, str]]]:
    if not isinstance(build, dict):
        return False, [("build_receipt_missing", "Build receipt is missing")]
    if schema_version < 3:
        valid = all((
            build.get("status") == "passed",
            build.get("exit_code") == 0,
            nonempty(build.get("command")),
            nonempty(build.get("evidence")),
            snapshot_matches(build.get("source_snapshot"), current_harmony),
        ))
        return valid, [] if valid else [("build_not_passed", "Legacy build receipt is incomplete")]
    issues: list[tuple[str, str]] = []
    try:
        argv, tool_records = normalized_hvigor_command(
            build.get("command_argv"), harmony_root
        )
    except (HarnessError, FileNotFoundError, OSError) as exc:
        argv = []
        tool_records = []
        issues.append(("build_command_invalid", str(exc)))
    if argv and build.get("command") != shlex.join(argv):
        issues.append(("build_command_mismatch", "Build command string disagrees with executed argv"))
    if build.get("status") != "passed" or build.get("exit_code") != 0:
        issues.append(("build_not_passed", "Hvigor build did not exit successfully"))
    if not snapshot_matches(build.get("source_snapshot"), current_harmony):
        issues.append(("build_snapshot_stale", "Build receipt is not bound to current Harmony source"))
    valid, message = validate_file_record(
        build.get("evidence"), harmony_root, artifact_root, artifact_root
    )
    if not valid:
        issues.append(("build_log_invalid", message))
    receipt = build.get("runner_receipt")
    if not isinstance(receipt, dict):
        issues.append(("build_runner_receipt_missing", "Build must be executed by Harness run-build"))
    else:
        if (receipt.get("engine_files") == engine_fingerprint() or receipt.get("engine_files") in (BOUNDED_RUNNER_RELEASE, CORE_PREDECESSOR_RELEASE, PREFLIGHT_PREDECESSOR)) and receipt.get("runner_version") != 2:
            issues.append(("build_runner_version", "Current engine builds require bounded runner version 2"))
        if receipt.get("runner_version") == 2 or "source_guard" in receipt:
            guard = receipt.get("source_guard", {})
            process = receipt.get("process", {})
            if (guard.get("version") != 1 or guard.get("unchanged") is not True
                    or not snapshot_matches(guard.get("source_before"), current_harmony)
                    or not snapshot_matches(guard.get("source_after"), current_harmony)):
                issues.append(("build_input_changed", "Build input source changed while Hvigor was running"))
            if (process.get("status") != "exited" or process.get("exit_code") != 0
                    or process.get("log_sha256") != build.get("evidence", {}).get("sha256")):
                issues.append(("build_process_invalid", "Build needs a successful bounded process and matching log"))
        if receipt.get("runner") != "migration_harness.run-build":
            issues.append(("build_runner_invalid", "Build runner identity is invalid"))
        cache_root = receipt.get("build_cache_root")
        if cache_root is not None:
            command = build.get("command_argv", [])
            if (not isinstance(cache_root, str) or not Path(cache_root).is_absolute()
                    or command.count("build-cache-dir=" + cache_root) != 1
                    or "--no-daemon" not in command):
                issues.append(("build_cache_invalid", "Build cache receipt must match the executed Hvigor command"))
        if receipt.get("script_sha256") != file_sha256(Path(__file__).resolve()) and not compatible_engine_receipt(receipt):
            issues.append(("build_runner_stale", "Build runner version differs from current Harness"))
        if not compatible_engine_receipt(receipt):
            issues.append(("build_engine_stale", "Build receipt must bind all current Harness contract modules"))
        try:
            harmony_root_path = Path(harmony_root).expanduser().resolve(strict=True)
            build_cwd = Path(str(receipt.get("cwd", ""))).expanduser().resolve(strict=True)
            build_cwd_valid = (
                (build_cwd == harmony_root_path or harmony_root_path in build_cwd.parents)
                and (build_cwd / "build-profile.json5").is_file()
                and (build_cwd / "hvigorfile.ts").is_file()
            )
        except (FileNotFoundError, OSError):
            build_cwd_valid = False
        if not build_cwd_valid:
            issues.append((
                "build_cwd_invalid",
                "Hvigor cwd must be the Harmony root or a project directory under it containing build-profile.json5 and hvigorfile.ts",
            ))
        if not nonempty(receipt.get("executed_at")):
            issues.append(("build_execution_time_missing", "Build receipt needs executed_at"))
        if receipt.get("log") != build.get("evidence"):
            issues.append(("build_log_mismatch", "Runner log differs from build evidence"))
        if receipt.get("tool_files") != tool_records:
            issues.append((
                "build_tool_mismatch",
                "Build receipt does not bind the trusted DevEco executable/script hashes",
            ))
        if receipt.get("artifact_regenerated") is not True:
            issues.append((
                "build_artifact_not_regenerated",
                "Build receipt must prove the requested package was removed and regenerated by this Hvigor run",
            ))
    artifact_record = receipt.get("artifact") if isinstance(receipt, dict) else None
    valid, message = validate_file_record(
        artifact_record, harmony_root, artifact_root, artifact_root
    )
    if not valid:
        issues.append(("build_artifact_invalid", message))
    else:
        try:
            artifact_path = Path(str(artifact_record["path"])).resolve(strict=True)
            validate_hvigor_artifact(artifact_path)
            if (
                build.get("artifact_path") != str(artifact_path)
                or build.get("artifact_sha256") != artifact_record.get("sha256")
            ):
                issues.append(("build_artifact_mismatch", "Build artifact fields disagree with runner receipt"))
        except (HarnessError, KeyError, OSError) as exc:
            issues.append(("build_artifact_invalid", str(exc)))
    return not issues, issues


def validate_layout_spec(
    path: Path,
    required_states: list[str],
    android_sources: list[dict[str, Any]] | None = None,
) -> None:
    if path.suffix.lower() != ".md":
        raise HarnessError("UI Layout Spec must be a Markdown file")
    content = path.read_text(encoding="utf-8", errors="replace")
    required_tokens = (
        "element_source_map",
        "required_states",
        "frame_metadata",
        "viewport",
        "geometry",
        "masks",
    )
    missing = [token for token in required_tokens if token not in content]
    missing.extend(state for state in required_states if state not in content)
    for source in android_sources or []:
        role = str(source.get("role", ""))
        source_name = Path(str(source.get("path", ""))).name
        if role and role not in content:
            missing.append(role)
        if source_name and source_name not in content:
            missing.append(source_name)
    if missing or len(content.strip()) < 300 or content.count("|") < 14:
        raise HarnessError(
            "UI Layout Spec must contain required_states, frame/viewport/geometry/masks, "
            "a populated element_source_map table linked to the reviewed Android render chain, "
            "and every state id"
        )


def validate_prototype_artifact(path: Path, state_id: str) -> None:
    if path.suffix.lower() in {".png", ".jpg", ".jpeg"}:
        image_dimensions(path)
        return
    if path.suffix.lower() not in {".html", ".htm"}:
        raise HarnessError("Approved prototype must be HTML or a PNG/JPEG image")
    content = path.read_text(encoding="utf-8", errors="replace").lower()
    if (
        "<html" not in content
        or "</html>" not in content
        or f'data-state-id="{state_id.lower()}"' not in content
        or len(content.strip()) < 120
    ):
        raise HarnessError(
            f"HTML prototype for {state_id} needs a complete document and matching data-state-id"
        )


def rectangle_area(rect: dict[str, Any]) -> int:
    return int(rect["width"]) * int(rect["height"])


def rectangle_intersection_area(left: dict[str, Any], right: dict[str, Any]) -> int:
    x1 = max(int(left["x"]), int(right["x"]))
    y1 = max(int(left["y"]), int(right["y"]))
    x2 = min(int(left["x"]) + int(left["width"]), int(right["x"]) + int(right["width"]))
    y2 = min(int(left["y"]) + int(left["height"]), int(right["y"]) + int(right["height"]))
    return max(0, x2 - x1) * max(0, y2 - y1)


def normalized_region(
    value: Any,
    *,
    viewport_width: int,
    viewport_height: int,
    needs_id: bool,
    needs_reason: bool,
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise HarnessError("Visual region entries must be JSON objects")
    if needs_id and not nonempty(value.get("id")):
        raise HarnessError("Every required ROI needs a stable id")
    if needs_reason and not nonempty(value.get("reason")):
        raise HarnessError("Every visual mask needs a reason")
    geometry = {key: value.get(key) for key in ("x", "y", "width", "height")}
    if not all(
        isinstance(number, int) and not isinstance(number, bool)
        for number in geometry.values()
    ):
        raise HarnessError("Visual region geometry must use integer pixels")
    if (
        geometry["x"] < 0
        or geometry["y"] < 0
        or geometry["width"] <= 0
        or geometry["height"] <= 0
        or geometry["x"] + geometry["width"] > viewport_width
        or geometry["y"] + geometry["height"] > viewport_height
    ):
        raise HarnessError("Visual region geometry is outside the viewport")
    normalized = dict(geometry)
    if needs_id:
        normalized["id"] = value["id"].strip()
        for key in ("component_id", "assertion_ids"):
            if key in value:
                normalized[key] = value[key]
    if needs_reason:
        normalized["reason"] = value["reason"].strip()
    return normalized


def load_visual_regions(
    path: Path,
    required_states: list[str],
    baselines: dict[str, dict[str, Any]],
    prototype_renders: dict[str, dict[str, Any]],
    *, reference_mode: bool = False,
) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HarnessError(f"Visual regions must be valid JSON: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise HarnessError("Visual regions must use schema_version=1")
    states = payload.get("states")
    if not isinstance(states, dict) or set(states) != set(required_states):
        raise HarnessError("Visual regions must cover every required state exactly once")
    normalized_states: dict[str, Any] = {}
    for state_id in required_states:
        state = states.get(state_id)
        if not isinstance(state, dict):
            raise HarnessError(f"Visual regions state is invalid: {state_id}")
        viewport = state.get("viewport")
        if not isinstance(viewport, dict):
            raise HarnessError(f"Visual viewport is missing: {state_id}")
        width, height, density = viewport.get("width"), viewport.get("height"), viewport.get("density")
        if (
            not isinstance(width, int)
            or isinstance(width, bool)
            or width <= 0
            or not isinstance(height, int)
            or isinstance(height, bool)
            or height <= 0
            or not isinstance(density, (int, float))
            or isinstance(density, bool)
            or not math.isfinite(float(density))
            or float(density) <= 0
        ):
            raise HarnessError(f"Visual viewport is invalid: {state_id}")
        for record, label in (
            (baselines.get(state_id), "锁定视觉基准" if reference_mode else "Android baseline"),
            (prototype_renders.get(state_id), "prototype render"),
        ):
            if reference_mode and label == "prototype render" and record is None:
                continue
            if not isinstance(record, dict):
                raise HarnessError(f"{label} is missing for {state_id}")
            _, image_width, image_height = image_dimensions(Path(str(record["path"])))
            if (image_width, image_height) != (width, height):
                raise HarnessError(f"{label} viewport mismatch for {state_id}")
        frame = state.get("frame_metadata")
        if not isinstance(frame, dict) or not all(
            nonempty(frame.get(key)) for key in (("reference_id", "account_or_room", "theme") if reference_mode else ("android_timestamp", "account_or_room", "theme"))
        ):
            raise HarnessError(f"frame_metadata is incomplete for {state_id}")
        rois_raw = state.get("required_rois")
        masks_raw = state.get("masks")
        if not isinstance(rois_raw, list) or not rois_raw:
            raise HarnessError(f"At least one non-maskable required ROI is needed for {state_id}")
        if not isinstance(masks_raw, list):
            raise HarnessError(f"masks must be a list for {state_id}")
        rois = [
            normalized_region(
                item,
                viewport_width=width,
                viewport_height=height,
                needs_id=True,
                needs_reason=False,
            )
            for item in rois_raw
        ]
        if len({roi["id"] for roi in rois}) != len(rois):
            raise HarnessError(f"Required ROI ids must be unique for {state_id}")
        masks = [
            normalized_region(
                item,
                viewport_width=width,
                viewport_height=height,
                needs_id=False,
                needs_reason=True,
            )
            for item in masks_raw
        ]
        viewport_area = width * height
        include = visual_include_mask(width, height, masks)
        unmasked_area = int(include.sum())
        if unmasked_area < max(3, math.ceil(viewport_area * 0.05)):
            raise HarnessError(
                f"Visual masks leave less than 5% comparable UI area for {state_id}"
            )
        for roi in rois:
            masked_area = sum(rectangle_intersection_area(roi, mask) for mask in masks)
            if masked_area > 0:
                raise HarnessError(
                    f"Required UI ROI {roi['id']} cannot be masked for {state_id}"
                )
        normalized_states[state_id] = {
            "viewport": {"width": width, "height": height, "density": float(density)},
            "frame_metadata": frame,
            "required_rois": rois,
            "masks": masks,
        }
    return {"schema_version": 1, "states": normalized_states}


def load_rgb_pixels(path: Path) -> Any:
    try:
        import numpy as np
        from PIL import Image
        with Image.open(path) as image:
            image.load()
            return np.asarray(image.convert("RGB"), dtype=np.float64)
    except (ImportError, OSError, ValueError) as exc:
        raise HarnessError(f"Cannot decode visual evidence for comparison: {path}: {exc}") from exc


def masked_ssim(left: Any, right: Any, include: Any) -> float:
    try:
        import numpy as np
        from skimage.metrics import structural_similarity
    except ImportError as exc:
        raise HarnessError(
            "numpy and scikit-image are required for deterministic visual comparison"
        ) from exc
    if left.shape != right.shape or left.shape[:2] != include.shape:
        raise HarnessError("Visual comparison inputs and mask must have identical dimensions")
    if int(include.sum()) < 3:
        raise HarnessError("Visual comparison region contains too few unmasked pixels")
    included_y, included_x = np.where(include)
    y1, y2 = int(included_y.min()), int(included_y.max()) + 1
    x1, x2 = int(included_x.min()), int(included_x.max()) + 1
    cropped_include = include[y1:y2, x1:x2]
    cropped_left = left[y1:y2, x1:x2].copy()
    cropped_right = right[y1:y2, x1:x2].copy()
    # Pixels excluded by a dynamic-video mask are made identical before SSIM,
    # so a 7x7 window cannot leak masked motion into UI ROI scores.
    cropped_left[~cropped_include] = 0.0
    cropped_right[~cropped_include] = 0.0
    smallest_side = min(int(cropped_left.shape[0]), int(cropped_left.shape[1]))
    window_size = min(7, smallest_side if smallest_side % 2 else smallest_side - 1)
    if window_size < 3:
        raise HarnessError("Visual comparison images are too small for windowed SSIM")
    _, score_map = structural_similarity(
        cropped_left,
        cropped_right,
        data_range=255.0,
        channel_axis=2,
        win_size=window_size,
        full=True,
    )
    if score_map.ndim == 3:
        score_map = np.mean(score_map, axis=2)
    score = float(np.mean(score_map[cropped_include]))
    return max(0.0, min(1.0, score))


def masked_normalized_mae(left: Any, right: Any, include: Any) -> float:
    try:
        import numpy as np
    except ImportError as exc:
        raise HarnessError("numpy is required for deterministic visual comparison") from exc
    if left.shape != right.shape or left.shape[:2] != include.shape:
        raise HarnessError("Visual comparison inputs and mask must have identical dimensions")
    if int(include.sum()) < 1:
        raise HarnessError("Visual comparison region has no unmasked pixels")
    error_map = np.mean(np.abs(left - right), axis=2) / 255.0
    return max(0.0, min(1.0, float(np.mean(error_map[include]))))


def visual_include_mask(width: int, height: int, masks: list[dict[str, Any]]) -> Any:
    try:
        import numpy as np
    except ImportError as exc:
        raise HarnessError("numpy is required for deterministic visual comparison") from exc
    include = np.ones((height, width), dtype=bool)
    for mask in masks:
        include[
            mask["y"]:mask["y"] + mask["height"],
            mask["x"]:mask["x"] + mask["width"],
        ] = False
    return include


def compute_visual_comparison_report(
    *,
    state_id: str,
    android_baseline: dict[str, Any] | None = None,
    prototype_render: dict[str, Any] | None = None,
    reference_baseline: dict[str, Any] | None = None,
    harmony_capture: dict[str, Any],
    hap_sha256: str,
    device_environment_sha256: str,
    region_state: dict[str, Any],
    generated_at: str,
    ui_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        import numpy as np
    except ImportError as exc:
        raise HarnessError("numpy is required for deterministic visual comparison") from exc
    viewport = region_state["viewport"]
    width, height = int(viewport["width"]), int(viewport["height"])
    baseline = reference_baseline if reference_baseline is not None else android_baseline
    if not isinstance(baseline, dict):
        raise HarnessError("缺少已审视觉基准")
    baseline_name = "reference" if reference_baseline is not None else "android"
    images = {baseline_name: load_rgb_pixels(Path(baseline["path"])),
              "harmony": load_rgb_pixels(Path(harmony_capture["path"]))}
    if prototype_render is not None:
        images["prototype"] = load_rgb_pixels(Path(prototype_render["path"]))
    elif reference_baseline is None:
        raise HarnessError("存量流程仍需原型渲染基准")
    if reference_baseline is not None and reference_baseline.get("reference_kind") not in {"design_frame", "android_capture"}:
        raise HarnessError("未知视觉基准类型")
    pairs = [("reference_to_harmony", "reference")] if reference_baseline is not None else [("android_to_harmony", "android")]
    if prototype_render is not None:
        pairs.append(("prototype_to_harmony", "prototype"))
    expected_shape = (height, width, 3)
    if any(image.shape != expected_shape for image in images.values()):
        raise HarnessError(f"Visual images do not match approved viewport for state {state_id}")
    base_include = visual_include_mask(width, height, region_state["masks"])
    policy = VISUAL_METRIC_POLICIES["masked-windowed-ssim+mae"]
    threshold = float(policy["minimum_ssim"])
    maximum_normalized_mae = float(policy["maximum_normalized_mae"])
    comparisons: list[dict[str, Any]] = []
    for pair_id, left_name in pairs:
        full_score = masked_ssim(images[left_name], images["harmony"], base_include)
        full_mae = masked_normalized_mae(
            images[left_name], images["harmony"], base_include
        )
        roi_results = []
        for roi in region_state["required_rois"]:
            roi_include = np.zeros((height, width), dtype=bool)
            roi_include[
                roi["y"]:roi["y"] + roi["height"],
                roi["x"]:roi["x"] + roi["width"],
            ] = True
            roi_include &= base_include
            # Clipped 1/2-pixel ROIs have no valid SSIM window. Keep their MAE
            # and a visible unresolved result; do not invent 0/1 scores or crash
            # the entire state and strand an otherwise reviewable screenshot.
            too_small = min(roi["width"], roi["height"]) < 3
            roi_score = None if too_small else masked_ssim(images[left_name], images["harmony"], roi_include)
            roi_mae = masked_normalized_mae(
                images[left_name], images["harmony"], roi_include
            )
            roi_results.append({
                "id": roi["id"],
                "score": roi_score,
                "threshold": threshold,
                "normalized_mae": roi_mae,
                "maximum_normalized_mae": maximum_normalized_mae,
                "status": "unresolved" if too_small else ("passed" if (
                    roi_score >= threshold and roi_mae <= maximum_normalized_mae
                ) else "failed"),
                **({"reason": "ROI is narrower than the minimum 3-pixel SSIM window"} if too_small else {}),
            })
        pair_status = "passed" if (
            full_score >= threshold
            and full_mae <= maximum_normalized_mae
            and all(item["status"] == "passed" for item in roi_results)
        ) else "failed"
        comparisons.append({
            "pair": pair_id,
            "metric": "masked-windowed-ssim+mae",
            "score": full_score,
            "threshold": threshold,
            "normalized_mae": full_mae,
            "maximum_normalized_mae": maximum_normalized_mae,
            "status": pair_status,
            "required_rois": roi_results,
        })
    overall_status = "passed" if all(
        item["status"] == "passed" for item in comparisons
    ) else "failed"
    component_checks = contract("visual_provenance").compare_components(
        region_state, ui_state or {}, baseline["path"], harmony_capture["path"]
    )
    if component_checks.get("status") != "passed":
        overall_status = "failed"
    return {
        "schema_version": 2 if reference_baseline is not None else 1,
        "state_id": state_id,
        "metric_policy_version": VISUAL_POLICY_VERSION,
        "status": overall_status,
        "inputs": {
            **({"reference_baseline_sha256": baseline["sha256"],
                "reference_kind": baseline["reference_kind"], "reference_id": baseline["reference_id"]}
               if reference_baseline is not None else {"android_baseline_sha256": baseline["sha256"]}),
            **({"prototype_render_sha256": prototype_render["sha256"]} if prototype_render is not None else {}),
            "harmony_capture_sha256": harmony_capture["sha256"],
            "hap_sha256": hap_sha256,
            "device_environment_sha256": device_environment_sha256,
        },
        "viewport": viewport,
        "masks": region_state["masks"],
        "comparisons": comparisons,
        "component_checks": component_checks,
        "tool": {
            "name": "migration_harness.masked_windowed_ssim_mae",
            "version": str(VISUAL_POLICY_VERSION),
            "script_sha256": file_sha256(Path(__file__).resolve()),
            "engine_files": engine_fingerprint(),
        },
        "generated_at": generated_at,
    }


def resolve_android_source(locator: str, android_root: str, must_exist: bool = True) -> Path:
    """Resolve a file locator such as path/File.java:123 inside Android root."""
    if not nonempty(locator):
        raise HarnessError("Android render-chain locator cannot be empty")
    path_text = locator.strip()
    if "#L" in path_text:
        path_text = path_text.split("#L", 1)[0]
    head, separator, tail = path_text.rpartition(":")
    if separator and tail.replace("-", "").isdigit():
        path_text = head
    root = resolved_source_path(Path(android_root).expanduser())
    candidate = Path(path_text).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    path = resolved_source_path(candidate, strict=must_exist)
    if path != root and root not in path.parents:
        raise HarnessError(f"Android render-chain source is outside Android root: {path}")
    if (must_exist or filesystem_path(path).exists()) and not filesystem_path(path).is_file():
        raise HarnessError(f"Android render-chain source is not a file: {path}")
    return path


def validate_locator_range(locator: str, path: Path, historical: bytes | None = None) -> None:
    match = re.search(r"#L(\d+)(?:-L?(\d+))?$", locator)
    if match is None:
        match = re.search(r":(\d+)(?:-(\d+))?$", locator)
    if match is None:
        return
    start_line = int(match.group(1))
    end_line = int(match.group(2) or start_line)
    if historical is None:
        with filesystem_path(path).open("r", encoding="utf-8", errors="replace") as stream:
            line_count = sum(1 for _ in stream)
    else:
        text = historical.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        line_count = text.count("\n") + int(bool(text) and not text.endswith("\n"))
    if start_line < 1 or end_line < start_line or end_line > line_count:
        raise HarnessError(
            f"Source locator line range is outside {path}: {start_line}-{end_line}/{line_count}"
        )


def android_source_record(
    role: str,
    locator: str,
    linked_evidence_ids: list[str],
    android_root: str,
) -> dict[str, Any]:
    path = resolve_android_source(locator, android_root)
    validate_locator_range(locator, path)
    return {
        "role": role,
        "locator": locator,
        "path": str(path),
        "sha256": file_sha256(path),
        "evidence_ids": sorted(set(linked_evidence_ids)),
    }


def validate_local_evidence_source(
    source: Any,
    source_type: str,
    source_root: str,
    baseline_commit: str | None = None,
) -> tuple[bool, str]:
    if not isinstance(source, dict) or not all((
        source.get("type") == source_type,
        nonempty(source.get("locator")),
        nonempty(source.get("path")),
        nonempty(source.get("sha256")),
    )):
        return False, f"{source_type} needs locator, path, and sha256"
    historical = source_type == "harmony_source" and bool(baseline_commit)
    try:
        path = resolve_android_source(str(source["path"]), source_root, must_exist=not historical)
        locator_path = resolve_android_source(str(source["locator"]), source_root, must_exist=not historical)
        if path != locator_path:
            return False, f"{source_type} path does not match its locator"
        if filesystem_path(path).is_file() and file_sha256(path) == source["sha256"]:
            validate_locator_range(str(source["locator"]), path)
            return True, ""
        if historical:
            root = resolved_source_path(Path(source_root))
            prefix = run_git(root, "rev-parse", "--show-prefix")
            relative = str(prefix) + path.relative_to(root).as_posix()
            blob = run_git(root, "show", f"{baseline_commit}:{relative}", binary=True)
            assert isinstance(blob, bytes)
            representations = {blob}
            # Git blobs and Windows checkouts may differ only in text EOLs.
            # Never run repository filters or normalize whitespace/content.
            normalized = blob.replace(b"\r\n", b"\n")
            if b"\0" not in blob and b"\r" not in normalized:
                try:
                    normalized.decode("utf-8")
                    representations.update((normalized, normalized.replace(b"\n", b"\r\n")))
                except UnicodeDecodeError:
                    pass
            if any(hashlib.sha256(value).hexdigest() == source["sha256"] for value in representations):
                validate_locator_range(str(source["locator"]), path, historical=blob)
                return True, ""
        return False, f"{source_type} hash changed: {path}"
    except (HarnessError, OSError, ValueError) as exc:
        return False, str(exc)


def validate_ui_frame_evidence_source(
    source: Any,
    artifact_root: str,
) -> tuple[bool, str]:
    if not isinstance(source, dict) or not all((
        source.get("type") in {"recording_frame", "screenshot"},
        nonempty(source.get("locator")),
        nonempty(source.get("path")),
        nonempty(source.get("sha256")),
        nonempty(source.get("state_id")),
        nonempty(source.get("timestamp")),
    )):
        return False, "UI frame evidence needs type, locator, image path/hash, state_id, and timestamp"
    try:
        root = Path(artifact_root).expanduser().resolve(strict=True)
        path = Path(str(source["path"])).expanduser().resolve(strict=True)
        if root not in path.parents or not path.is_file():
            return False, "UI frame image must be a persistent file under artifact_root"
        if file_sha256(path) != source.get("sha256"):
            return False, f"UI frame evidence hash changed: {path}"
        image_dimensions(path)
    except (HarnessError, FileNotFoundError, OSError) as exc:
        return False, str(exc)
    return True, ""


def git_entry_path(path: Path) -> Path:
    """Identify a Git directory entry without following a leaf symlink.

    Parent directories still resolve so a path through an external directory
    symlink cannot be treated as an in-repository exclusion.
    """
    path = path.expanduser()
    if path.is_symlink():
        return path.parent.resolve(strict=False) / path.name
    return path.resolve(strict=False)


def harmony_changed_paths(
    harmony_root: str,
    comparison_base_commit: str,
    excluded_root: str | None = None,
) -> set[Path]:
    root = Path(harmony_root).expanduser().resolve(strict=True)
    changed: set[Path] = set()
    pathspec = pathspec_excluding(root, excluded_root)
    for args in (
        ("diff", "--name-only", "-z", f"{comparison_base_commit}..HEAD", *pathspec),
        ("diff", "--name-only", "-z", "HEAD", *pathspec),
        ("diff", "--name-only", "-z", "--cached", "HEAD", *pathspec),
        ("ls-files", "--others", "--exclude-standard", "-z", *pathspec),
    ):
        payload = run_git(root, *args, binary=True)
        assert isinstance(payload, bytes)
        for raw_path in payload.split(b"\0"):
            if raw_path:
                changed.add(git_entry_path(root / raw_path.decode(
                    "utf-8", errors="surrogateescape"
                )))
    return changed


def validate_harmony_locator_record(
    record: Any,
    harmony_root: str,
    artifact_root: str,
    *,
    require_code: bool = False,
) -> tuple[bool, str]:
    if not isinstance(record, dict) or not all((
        nonempty(record.get("path")),
        nonempty(record.get("sha256")),
        nonempty(record.get("locator")),
    )):
        return False, "proof needs path, sha256, and path#symbol locator"
    locator = str(record["locator"])
    locator_path_text, separator, symbol = locator.rpartition("#")
    if not separator or not locator_path_text.strip() or not symbol.strip():
        return False, "proof locator must use path#symbol"
    try:
        root = Path(harmony_root).expanduser().resolve(strict=True)
        excluded = Path(artifact_root).expanduser().resolve(strict=True)
        path = Path(str(record["path"])).expanduser().resolve(strict=True)
        locator_path = Path(locator_path_text).expanduser()
        if not locator_path.is_absolute():
            locator_path = root / locator_path
        locator_path = locator_path.resolve(strict=True)
    except (FileNotFoundError, OSError) as exc:
        return False, str(exc)
    if path != locator_path:
        return False, "proof path disagrees with locator path"
    if not path.is_file() or root not in path.parents:
        return False, "proof must point to an existing Harmony source/resource file"
    allowed_suffixes = {
        ".ets", ".ts", ".json", ".json5", ".xml", ".png", ".jpg", ".jpeg", ".webp", ".svg",
    }
    if path.suffix.lower() not in allowed_suffixes:
        return False, "proof must point to a Harmony source or resource file type"
    if require_code and path.suffix.lower() not in {".ets", ".ts"}:
        return False, "reachability stages must use ArkTS/TypeScript locator proofs"
    if excluded == path or excluded in path.parents:
        return False, "proof cannot point inside artifact_root"
    if file_sha256(path) != record.get("sha256"):
        return False, f"proof hash changed: {path}"
    content = path.read_text(encoding="utf-8", errors="replace")
    if symbol.strip() not in content:
        return False, f"proof symbol is absent from {path}: {symbol.strip()}"
    return True, ""


def validate_android_source_record(
    source: Any,
    android_root: str,
    evidence_items: dict[str, dict[str, Any]],
) -> tuple[bool, str]:
    if not isinstance(source, dict) or not all((
        source.get("role") in UI_SOURCE_ROLES,
        nonempty(source.get("locator")),
        nonempty(source.get("path")),
        nonempty(source.get("sha256")),
        isinstance(source.get("evidence_ids"), list),
        bool(source.get("evidence_ids")),
    )):
        return False, "source needs role, locator, path, sha256, and linked evidence ids"
    linked_values = source.get("evidence_ids", [])
    if not all(nonempty(item) for item in linked_values):
        return False, "source evidence ids must be non-empty strings"
    linked = set(linked_values)
    if len(linked_values) != len(linked) or not linked <= set(evidence_items):
        return False, "source evidence ids must be unique and exist in the evidence ledger"
    try:
        path = resolve_android_source(str(source["path"]), android_root)
        locator_path = resolve_android_source(str(source["locator"]), android_root)
        validate_locator_range(str(source["locator"]), locator_path)
    except (HarnessError, FileNotFoundError, OSError) as exc:
        return False, str(exc)
    if path != locator_path:
        return False, "source path no longer matches its reviewed locator"
    if file_sha256(path) != source.get("sha256"):
        return False, f"reviewed Android source changed: {path}"
    semantic_link = any(
        isinstance(evidence_source, dict)
        and evidence_source.get("type") == "android_source"
        and evidence_source.get("path") == str(path)
        and evidence_source.get("sha256") == source.get("sha256")
        for evidence_id in linked
        for evidence_source in evidence_items.get(evidence_id, {}).get("sources", [])
    )
    if not semantic_link:
        return False, "linked evidence does not bind this exact Android file and hash"
    suffix = path.suffix.lower()
    role = source.get("role")
    if role in {"controller", "renderer"} and suffix not in {".java", ".kt"}:
        return False, f"{role} must point to a Java/Kotlin source file"
    if role == "layout" and suffix not in {".xml", ".java", ".kt"}:
        return False, "layout must point to XML, Compose, or a custom View source"
    if role == "resources_drawable" and suffix not in {".xml", ".png", ".jpg", ".jpeg", ".webp"}:
        return False, "resources_drawable must point to a drawable/image resource"
    if role == "resources_values" and suffix != ".xml":
        return False, "resources_values must point to a values XML resource"
    return True, ""


def validate_ui_review(
    review: Any,
    harmony_root: str,
    run_dir: str,
    expected_scope_sha256: str,
    schema_version: int,
    android_root: str | None = None,
    evidence_items: dict[str, dict[str, Any]] | None = None,
    artifact_root: str | None = None,
    ui_scope: dict[str, Any] | None = None,
) -> tuple[bool, list[tuple[str, str]]]:
    issues: list[tuple[str, str]] = []
    if not isinstance(review, dict):
        return False, [("ui_review_missing", "UI review record is missing from a gate-enabled run")]
    status = review.get("status")
    if status not in UI_REVIEW_STATUSES:
        return False, [("ui_review_invalid", "UI review status is invalid")]
    if status == "pending":
        return False, [("ui_review_pending", "UI Layout Spec and visual prototype await human review")]
    if not all((
        nonempty(review.get("reviewer")),
        review.get("reviewer_kind") == "human",
        nonempty(review.get("basis")),
        nonempty(review.get("reviewed_at")),
    )):
        return False, [("ui_review_receipt", "UI review needs a human reviewer, basis, and reviewed_at")]
    if review.get("scope_sha256") != expected_scope_sha256:
        return False, [(
            "ui_review_scope_changed",
            "Evidence or approved scope changed after UI review; review the new scope again",
        )]
    if schema_version >= 3:
        if not nonempty(review.get("approval_reference")):
            issues.append((
                "ui_review_approval_reference_missing",
                "UI review needs the human approval/rejection message or ticket reference",
            ))
        valid, message = validate_file_record(
            review.get("approval_evidence"),
            harmony_root,
            artifact_root or run_dir,
            artifact_root,
        )
        if not valid:
            issues.append((
                "ui_review_approval_evidence_invalid",
                f"Human review evidence is invalid: {message}",
            ))
    if status == "rejected":
        issues.append((
            "ui_review_rejected",
            "Human review rejected the current UI specification or prototype",
        ))
        return False, issues
    if status == "not_applicable":
        if not isinstance(ui_scope, dict) or ui_scope.get("status") != "not_applicable":
            issues.append((
                "ui_review_scope_mismatch",
                "UI review cannot be not_applicable when the approved scope requires UI states",
            ))
        return not issues, issues
    if not isinstance(ui_scope, dict) or ui_scope.get("status") != "required":
        issues.append((
            "ui_review_scope_mismatch",
            "Approved UI review requires a canonical required-state inventory from scope approval",
        ))

    if schema_version == 4:
        issues.extend(contract("delivery").validate_ui(review, ui_scope, harmony_root, artifact_root or run_dir, delivery_api()))
        return not issues, issues
    artifacts = review.get("artifacts", [])
    if not isinstance(artifacts, list):
        return False, [("ui_review_artifacts", "UI review artifacts must be a list")]
    roles = {artifact.get("role") for artifact in artifacts if isinstance(artifact, dict)}
    if (
        not artifacts
        or not {"layout_spec", "prototype", "prototype_render", "visual_regions"} <= roles
    ):
        issues.append((
            "ui_review_artifacts",
            "Approved UI review needs Layout Spec, prototype, rendered prototype, and visual regions",
        ))
    if schema_version >= 3:
        if "android_baseline" not in roles:
            issues.append((
                "ui_review_android_baseline",
                "Approved UI review needs a persistent Android screenshot or recording baseline",
            ))
        android_sources = review.get("android_sources", [])
        if not isinstance(android_sources, list):
            android_sources = []
        source_roles = {
            source.get("role") for source in android_sources if isinstance(source, dict)
        }
        if source_roles != UI_SOURCE_ROLES or len(android_sources) != len(UI_SOURCE_ROLES):
            issues.append((
                "ui_review_android_sources",
                "Trace controller, layout/view, renderer, drawable resources, and values resources before UI approval",
            ))
        elif not android_root or evidence_items is None:
            issues.append((
                "ui_review_android_sources",
                "Android root and evidence ledger are required to verify the render chain",
            ))
        else:
            for source in android_sources:
                valid, message = validate_android_source_record(
                    source, android_root, evidence_items
                )
                if not valid:
                    issues.append((
                        "ui_review_android_source_invalid",
                        f"{source.get('role')}: {message}",
                    ))
            source_paths = [source.get("path") for source in android_sources]
            if len(set(source_paths)) < 4:
                issues.append((
                    "ui_review_android_sources_collapsed",
                    "Android render-chain roles must resolve to at least four distinct source/resource files",
                ))
        required_states = review.get("required_states", [])
        prototype_state_list = [
            artifact.get("state_id")
            for artifact in artifacts
            if isinstance(artifact, dict) and artifact.get("role") == "prototype"
        ]
        baseline_state_list = [
            artifact.get("state_id")
            for artifact in artifacts
            if isinstance(artifact, dict) and artifact.get("role") == "android_baseline"
        ]
        prototype_render_state_list = [
            artifact.get("state_id")
            for artifact in artifacts
            if isinstance(artifact, dict) and artifact.get("role") == "prototype_render"
        ]
        prototype_states = set(prototype_state_list)
        baseline_states = set(baseline_state_list)
        prototype_render_states = set(prototype_render_state_list)
        if (
            not required_states
            or len(required_states) != len(set(required_states))
            or len(prototype_state_list) != len(prototype_states)
            or len(baseline_state_list) != len(baseline_states)
            or len(prototype_render_state_list) != len(prototype_render_states)
            or set(required_states) != prototype_states
            or set(required_states) != baseline_states
            or set(required_states) != prototype_render_states
            or sum(
                isinstance(artifact, dict) and artifact.get("role") == "layout_spec"
                for artifact in artifacts
            ) != 1
            or sum(
                isinstance(artifact, dict) and artifact.get("role") == "visual_regions"
                for artifact in artifacts
            ) != 1
        ):
            issues.append((
                "ui_review_required_states",
                "Every approved prototype must have one unique required visual state id",
            ))
    for artifact in artifacts:
        if not isinstance(artifact, dict) or not all((
            artifact.get("role") in {
                "layout_spec", "prototype", "prototype_render", "android_baseline", "visual_regions"
            },
            nonempty(artifact.get("path")),
            nonempty(artifact.get("sha256")),
        )):
            issues.append(("ui_review_artifacts", "UI review artifact record is incomplete"))
            continue
        try:
            path = resolve_review_artifact(str(artifact["path"]), harmony_root, run_dir, artifact_root)
        except (HarnessError, FileNotFoundError, OSError):
            issues.append(("ui_review_artifact_missing", f"Reviewed UI artifact is missing: {artifact.get('path')}"))
            continue
        if not path.is_file() or file_sha256(path) != artifact.get("sha256"):
            issues.append(("ui_review_artifact_changed", f"Reviewed UI artifact changed: {path}"))
    if schema_version >= 3 and not any(
        code.startswith("ui_review_artifact") or code == "ui_review_required_states"
        for code, _ in issues
    ):
        try:
            required_states = list(review.get("required_states", []))
            layouts = [item for item in artifacts if item.get("role") == "layout_spec"]
            regions = [item for item in artifacts if item.get("role") == "visual_regions"]
            baselines = approved_ui_state_records(review, "android_baseline")
            prototype_renders = approved_ui_state_records(review, "prototype_render")
            prototypes = approved_ui_state_records(review, "prototype")
            validate_layout_spec(
                Path(layouts[0]["path"]), required_states, android_sources
            )
            for state_id in required_states:
                validate_prototype_artifact(Path(prototypes[state_id]["path"]), state_id)
                image_dimensions(Path(baselines[state_id]["path"]))
                image_dimensions(Path(prototype_renders[state_id]["path"]))
            loaded_regions = load_visual_regions(
                Path(regions[0]["path"]),
                required_states,
                baselines,
                prototype_renders,
            )
            if loaded_regions != review.get("visual_regions"):
                raise HarnessError("Reviewed visual region payload changed")
            expected_state_map = {
                str(item.get("id")): item
                for item in ui_scope.get("states", [])
                if isinstance(item, dict) and nonempty(item.get("id"))
            }
            if set(required_states) != set(expected_state_map):
                raise HarnessError(
                    "Reviewed UI states do not exactly match the approved Android state inventory"
                )
            for state_id, expected_state in expected_state_map.items():
                issues.extend(contract("visual_provenance").validate_components(
                    loaded_regions["states"][state_id], expected_state,
                    baselines[state_id]["path"],
                ))
                frame = loaded_regions["states"][state_id]["frame_metadata"]
                expected_frame = {
                    "android_timestamp": expected_state.get("android_timestamp"),
                    "account_or_room": expected_state.get("account_or_room"),
                    "theme": expected_state.get("theme"),
                }
                if frame != expected_frame:
                    raise HarnessError(
                        f"Visual frame metadata differs from the approved state inventory: {state_id}"
                    )
                actual_roi_ids = {
                    str(item.get("id"))
                    for item in loaded_regions["states"][state_id]["required_rois"]
                    if isinstance(item, dict) and nonempty(item.get("id"))
                }
                if actual_roi_ids != set(expected_state.get("required_roi_ids", [])):
                    raise HarnessError(
                        f"Required UI ROIs differ from the approved state inventory: {state_id}"
                    )
        except (HarnessError, KeyError, IndexError, OSError) as exc:
            issues.append(("ui_review_content_invalid", str(exc)))
    return not issues, issues


def validate_file_record(
    record: Any,
    harmony_root: str,
    run_dir: str,
    required_root: str | None = None,
    *, artifact_root: str | None = None,
) -> tuple[bool, str]:
    if not isinstance(record, dict) or not all((
        nonempty(record.get("path")),
        nonempty(record.get("sha256")),
    )):
        return False, "artifact record needs path and sha256"
    try:
        path = resolve_review_artifact(str(record["path"]), harmony_root, run_dir, artifact_root)
    except (HarnessError, FileNotFoundError, OSError):
        return False, f"artifact is missing: {record.get('path')}"
    if not path.is_file() or path.stat().st_size == 0:
        return False, f"artifact is empty or not a file: {path}"
    if required_root:
        root = Path(required_root).expanduser().resolve(strict=True)
        if path != root and root not in path.parents:
            return False, f"artifact must live under manifest.artifact_root: {path}"
    if file_sha256(path) != record.get("sha256"):
        return False, f"artifact hash changed: {path}"
    return True, ""


def validate_evidence_records(
    records: Any,
    harmony_root: str,
    run_dir: str,
    required_root: str,
) -> tuple[bool, str]:
    if not isinstance(records, list) or not records:
        return False, "at least one persistent evidence file is required"
    for record in records:
        valid, message = validate_file_record(
            record, harmony_root, run_dir, required_root
        )
        if not valid:
            return False, message
    return True, ""


def validate_device_receipt(
    section: Any,
    build: dict[str, Any],
    required_acceptance_ids: set[str],
    current_harmony: dict[str, Any],
    harmony_root: str,
    run_dir: str,
    artifact_root: str,
    schema_version: int,
) -> tuple[bool, list[tuple[str, str]]]:
    if not isinstance(section, dict):
        return False, [("device_receipt_missing", "Device verification receipt is missing")]
    if schema_version < 3:
        return all_passed_cases(section), []
    status = section.get("status")
    if status == "blocked_no_device":
        issues: list[tuple[str, str]] = [(
            "blocked_no_device",
            "Device verification is blocked; build success is not device validation or Android equivalence",
        )]
        if not snapshot_matches(section.get("source_snapshot"), current_harmony):
            issues.append((
                "device_plan_snapshot_stale",
                "Blocked device plan is not bound to the current Harmony source snapshot",
            ))
        environment = section.get("environment", {})
        for key in ("device_model", "os_version", "hap_sha256", "account", "room", "tested_at"):
            if not nonempty(environment.get(key)):
                issues.append((
                    "device_plan_environment_incomplete",
                    f"Blocked device plan is missing planned {key}",
                ))
        if environment.get("hap_sha256") != build.get("artifact_sha256"):
            issues.append((
                "device_plan_hap_mismatch",
                "Blocked device plan must name the exact build artifact awaiting installation",
            ))
        cases = section.get("cases", [])
        if not isinstance(cases, list) or not cases:
            issues.append((
                "device_plan_cases_missing",
                "Blocked device state still needs the exact cases to execute when a device is available",
            ))
            cases = []
        covered_acceptance_ids: set[str] = set()
        case_ids: list[str] = []
        for case in cases:
            if not isinstance(case, dict):
                issues.append(("device_plan_case_invalid", "Planned device cases must be objects"))
                continue
            case_ids.append(str(case.get("id", "")))
            acceptance_ids = case.get("acceptance_ids", [])
            requirements = case.get("evidence_requirements", [])
            if not all((
                nonempty(case.get("id")),
                case.get("status") == "not_run",
                nonempty(case.get("account_or_room")),
                isinstance(acceptance_ids, list),
                bool(acceptance_ids),
                len(acceptance_ids) == len(set(acceptance_ids)),
                set(acceptance_ids) <= required_acceptance_ids,
                isinstance(requirements, list),
                bool(requirements),
                all(nonempty(item) for item in requirements),
            )):
                issues.append((
                    "device_plan_case_invalid",
                    f"{case.get('id')} needs not_run status, acceptance ids, account/room, and evidence requirements",
                ))
            else:
                covered_acceptance_ids.update(acceptance_ids)
        if len(case_ids) != len(set(case_ids)):
            issues.append(("device_plan_case_duplicate", "Planned device case ids must be unique"))
        if not required_acceptance_ids or covered_acceptance_ids != required_acceptance_ids:
            issues.append((
                "device_plan_acceptance_coverage",
                "Planned device cases must cover every required acceptance id",
            ))
        return False, issues
    if status != "passed":
        return False, [("device_not_passed", f"Device verification status is {status or 'missing'}")]
    issues: list[tuple[str, str]] = []
    if not snapshot_matches(section.get("source_snapshot"), current_harmony):
        issues.append(("device_snapshot_stale", "Device receipt is not bound to the current Harmony source snapshot"))
    environment = section.get("environment", {})
    for key in ("device_model", "os_version", "hap_sha256", "account", "room", "tested_at"):
        if not nonempty(environment.get(key)):
            issues.append(("device_environment_incomplete", f"Device environment is missing {key}"))
    if not nonempty(build.get("artifact_sha256")):
        issues.append(("build_artifact_missing", "Build receipt needs the tested HAP/HSP SHA-256"))
    elif environment.get("hap_sha256") != build.get("artifact_sha256"):
        issues.append(("device_hap_mismatch", "Device cases did not use the recorded build artifact"))
    cases = section.get("cases", [])
    if not isinstance(cases, list) or not cases:
        issues.append(("device_cases_missing", "At least one required device case must be executed"))
        cases = []
    case_ids = [str(case.get("id")) for case in cases if isinstance(case, dict)]
    if len(case_ids) != len(set(case_ids)):
        issues.append(("device_case_duplicate", "Device case ids must be unique"))
    covered_acceptance_ids: set[str] = set()
    for case in cases if isinstance(cases, list) else []:
        if not all((
            nonempty(case.get("id")),
            case.get("status") == "passed",
            nonempty(case.get("account_or_room")),
        )):
            issues.append(("device_case_incomplete", "Every device case needs id, passed status, and account_or_room"))
            continue
        acceptance_ids = case.get("acceptance_ids", [])
        if (
            not isinstance(acceptance_ids, list)
            or not acceptance_ids
            or not all(nonempty(item) for item in acceptance_ids)
            or len(acceptance_ids) != len(set(acceptance_ids))
            or not set(acceptance_ids) <= required_acceptance_ids
        ):
            issues.append((
                "device_case_acceptance_invalid",
                f"{case.get('id')} must link unique required acceptance ids",
            ))
        else:
            covered_acceptance_ids.update(str(item) for item in acceptance_ids)
        valid, message = validate_evidence_records(
            case.get("evidence"), harmony_root, artifact_root, artifact_root
        )
        if not valid:
            issues.append(("device_case_evidence", f"{case.get('id')}: {message}"))
    if not required_acceptance_ids or covered_acceptance_ids != required_acceptance_ids:
        issues.append((
            "device_acceptance_coverage",
            "Device cases must cover every required acceptance id",
        ))
    return not issues, issues


def approved_ui_state_records(review: dict[str, Any], role: str) -> dict[str, dict[str, Any]]:
    return {
        str(item.get("state_id")): item
        for item in review.get("artifacts", [])
        if isinstance(item, dict)
        and item.get("role") == role
        and nonempty(item.get("state_id"))
    }


def validate_capture_environment(image_record: Any, state_id: str,
                                 manifest: dict[str, Any], verification: dict[str, Any],
                                 current: dict[str, Any], *, require_device_execution: bool = True) -> list[tuple[str, str]]:
    issues = contract("visual_provenance").validate_capture(image_record, state_id, manifest, verification, current)
    if issues:
        return issues
    targets: set[str] = set()
    artifact_root = manifest.get("artifact_root", "")
    for case in verification.get("device", {}).get("cases", []):
        if not isinstance(case, dict) or case.get("status") != "passed":
            continue
        record = case.get("execution")
        valid, message = validate_file_record(record, manifest["harmony"]["root"], artifact_root, artifact_root)
        if not valid:
            issues.append(("visual_device_execution_invalid", message))
            continue
        raw = read_json(Path(record["path"]))
        target = raw.get("device", {}).get("target") if isinstance(raw, dict) else None
        if not nonempty(target):
            issues.append(("visual_device_execution_invalid", "Device execution has no observed target"))
        else:
            targets.add(target)
    provenance = image_record.get("provenance", {})
    captures = [item for item in verification.get("captures", []) if isinstance(item, dict) and (
        item.get("id") == provenance.get("capture_id") if provenance else
        item.get("image", {}).get("path") == image_record.get("path")
        and item.get("image", {}).get("sha256") == image_record.get("sha256")
    )]
    capture_target = captures[0].get("target") if len(captures) == 1 else None
    if not capture_target or (targets != {capture_target} and (targets or require_device_execution)):
        issues.append(("visual_device_target_mismatch", "Capture and the global device environment must refer to the same observed execution target; mixed-device receipts need separately scoped environments"))
    return issues



def visual_difference_ids(report: dict[str, Any]) -> list[str]:
    result = []
    for pair in report.get("comparisons", []):
        if pair.get("score", 0) < pair.get("threshold", 1) or pair.get("normalized_mae", 1) > pair.get("maximum_normalized_mae", 0):
            result.append(f"{pair['pair']}/full")
        result.extend(f"{pair['pair']}/roi/{roi['id']}" for roi in pair.get("required_rois", []) if roi.get("status") != "passed")
    checks = report.get("component_checks", {})
    result.extend(f"component/{item.get('component_id')}/{item.get('assertion_id')}"
                  for item in checks.get("checks", []) if item.get("status") != "passed")
    if checks.get("issues"):
        result.append("component/unresolved")
    return sorted(set(result))


def accepted_visual_differences(human: Any, automatic: dict[str, Any], report: dict[str, Any]) -> bool:
    return (isinstance(human, dict)
            and human.get("decision") == "accepted_with_differences"
            and nonempty(human.get("difference_reason"))
            and human.get("comparison_evidence") == automatic.get("evidence")
            and bool(visual_difference_ids(report))
            and human.get("accepted_difference_ids") == visual_difference_ids(report))


def visual_source_arguments(state: dict[str, Any]) -> dict[str, Any]:
    if "reference_baseline" in state:
        return {"reference_baseline": state["reference_baseline"], "prototype_render": state.get("prototype_render")}
    return {"android_baseline": state.get("android_baseline"), "prototype_render": state.get("prototype_render")}


def validate_visual_receipt(
    section: Any,
    ui_review: dict[str, Any],
    current_harmony: dict[str, Any],
    harmony_root: str,
    run_dir: str,
    artifact_root: str,
    build: dict[str, Any],
    device: dict[str, Any],
    schema_version: int,
    *, manifest: dict[str, Any] | None = None,
    verification: dict[str, Any] | None = None,
    ui_scope: dict[str, Any] | None = None,
) -> tuple[bool, list[tuple[str, str]]]:
    if ui_review.get("status") == "not_applicable":
        if schema_version < 3:
            return True, []
        receipt = section.get("not_applicable_receipt") if isinstance(section, dict) else None
        valid = (
            isinstance(section, dict)
            and section.get("status") == "not_applicable"
            and isinstance(receipt, dict)
            and receipt.get("reviewer_kind") == "human"
            and all(nonempty(receipt.get(key)) for key in (
                "reviewer", "basis", "reviewed_at", "approval_reference"
            ))
        )
        if valid:
            evidence_valid, _ = validate_file_record(
                receipt.get("approval_evidence"),
                harmony_root,
                artifact_root,
                artifact_root,
            )
            valid = evidence_valid
        return valid, [] if valid else [(
            "visual_not_applicable_receipt",
            "A non-UI feature needs persistent evidence of the explicit human not-applicable decision",
        )]
    if not isinstance(section, dict):
        return False, [("visual_receipt_missing", "Post-implementation visual receipt is missing")]
    if section.get("status") != "passed":
        status = section.get("status")
        code = "visual_needs_rework" if status == "failed" else "visual_not_passed"
        return False, [(code, f"Post-implementation visual status is {status or 'missing'}")]
    issues: list[tuple[str, str]] = []
    if not snapshot_matches(section.get("source_snapshot"), current_harmony):
        issues.append(("visual_snapshot_stale", "Visual receipt is not bound to the current Harmony source snapshot"))
    required_states = set(ui_review.get("required_states", []))
    states = section.get("states", [])
    if not isinstance(states, list):
        states = []
    state_map = {
        str(state.get("id")): state
        for state in states
        if isinstance(state, dict) and nonempty(state.get("id"))
    }
    if (
        not required_states
        or len(states) != len(state_map)
        or set(state_map) != required_states
    ):
        issues.append(("visual_states_incomplete", "Visual receipt must cover every approved UI state exactly once"))
    baseline_key = "reference_baseline" if schema_version == 4 else "android_baseline"
    approved_baselines = approved_ui_state_records(ui_review, baseline_key)
    approved_prototypes = approved_ui_state_records(ui_review, "prototype")
    approved_prototype_renders = approved_ui_state_records(
        ui_review, "prototype_render"
    )
    visual_region_states = ui_review.get("visual_regions", {}).get("states", {})
    ui_states = {item.get("id"): item for item in (ui_scope or {}).get("states", []) if isinstance(item, dict)}
    for state_id in sorted(required_states):
        state = state_map.get(state_id, {})
        if manifest is None or verification is None:
            issues.append(("visual_provenance_context_missing", "Visual validation requires the run's installation and capture registry"))
        else:
            issues.extend(validate_capture_environment(
                state.get("harmony_device_capture"), state_id, manifest, verification, current_harmony,
                require_device_execution=False,
            ))
        if state.get("status") != "passed":
            issues.append(("visual_state_failed", f"{state_id} is not approved"))
            continue
        for key in (baseline_key, "approved_prototype", "prototype_render"):
            if schema_version == 4 and key != baseline_key and state.get(key) is None:
                continue
            valid, message = validate_file_record(
                state.get(key), harmony_root, run_dir, artifact_root=artifact_root
            )
            if not valid:
                issues.append(("visual_artifact_invalid", f"{state_id}/{key}: {message}"))
        valid, message = validate_file_record(
            state.get("harmony_device_capture"),
            harmony_root,
            artifact_root,
            artifact_root,
        )
        if not valid:
            issues.append((
                "visual_artifact_invalid",
                f"{state_id}/harmony_device_capture: {message}",
            ))
        else:
            try:
                image_dimensions(
                    resolve_review_artifact(
                        str(state["harmony_device_capture"]["path"]),
                        harmony_root,
                        artifact_root,
                    )
                )
            except (HarnessError, KeyError, OSError) as exc:
                issues.append((
                    "visual_capture_invalid",
                    f"{state_id}: {exc}",
                ))
        if not snapshot_matches(state.get("source_snapshot"), current_harmony):
            issues.append(("visual_state_snapshot_stale", f"{state_id} belongs to an older Harmony snapshot"))
        if state.get("hap_sha256") != build.get("artifact_sha256"):
            issues.append(("visual_state_hap_mismatch", f"{state_id} used a different build artifact"))
        expected_environment_sha256 = canonical_sha256(device.get("environment", {}))
        if state.get("device_environment_sha256") != expected_environment_sha256:
            issues.append((
                "visual_state_device_environment_mismatch",
                f"{state_id} was not reviewed in the recorded device environment",
            ))
        if state.get(baseline_key) != approved_baselines.get(state_id):
            issues.append(("visual_android_baseline_changed", f"{state_id} does not use its approved Android baseline"))
        if state.get("approved_prototype") != approved_prototypes.get(state_id):
            issues.append(("visual_prototype_changed", f"{state_id} does not use its approved prototype"))
        if state.get("prototype_render") != approved_prototype_renders.get(state_id):
            issues.append((
                "visual_prototype_render_changed",
                f"{state_id} does not use its approved rendered prototype",
            ))
        automatic = state.get("automatic_check", {})
        report_payload = {}
        valid, message = validate_file_record(
            automatic.get("evidence"),
            harmony_root,
            artifact_root,
            artifact_root,
        )
        if not valid:
            issues.append(("visual_comparison_evidence", f"{state_id}: {message}"))
        else:
            try:
                report_path = resolve_review_artifact(
                    str(automatic["evidence"]["path"]),
                    harmony_root,
                    artifact_root,
                )
                raw_report = read_json(report_path)
                generated_at = raw_report.get("generated_at") if isinstance(raw_report, dict) else None
                if not nonempty(generated_at):
                    raise HarnessError("Visual comparison report needs generated_at")
                region_state = visual_region_states.get(state_id)
                if not isinstance(region_state, dict):
                    raise HarnessError(f"Approved visual regions are missing for {state_id}")
                expected_report = compute_visual_comparison_report(
                    state_id=state_id,
                    **visual_source_arguments(state),
                    harmony_capture=state["harmony_device_capture"],
                    hap_sha256=state.get("hap_sha256", ""),
                    device_environment_sha256=state.get(
                        "device_environment_sha256", ""
                    ),
                    region_state=region_state,
                    generated_at=generated_at,
                    ui_state=ui_states.get(state_id, {}),
                )
                report_payload = read_visual_comparison_report(
                    report_path, expected_report
                )
                expected_automatic = {
                    "status": report_payload["status"],
                    "metric_policy_version": report_payload["metric_policy_version"],
                    "comparisons": report_payload["comparisons"],
                    "component_checks": report_payload["component_checks"],
                    "viewport": report_payload["viewport"],
                    "masks": report_payload["masks"],
                    "tool": report_payload["tool"],
                    "generated_at": report_payload["generated_at"],
                    "evidence": automatic.get("evidence"),
                }
                if automatic != expected_automatic:
                    issues.append((
                        "visual_comparison_report_mismatch",
                        f"{state_id} receipt disagrees with its comparison report",
                    ))
                if report_payload.get("status") != "passed" and not accepted_visual_differences(
                    state.get("human_review"), automatic, report_payload
                ):
                    issues.append((
                        "visual_automatic_check_failed",
                        f"{state_id} Harness-computed comparisons did not pass",
                    ))
            except (HarnessError, KeyError, TypeError, ValueError) as exc:
                issues.append((
                    "visual_comparison_report_invalid",
                    f"{state_id}: {exc}",
                ))
        human = state.get("human_review") or {}
        if human.get("decision") == "accepted_with_differences":
            if state.get("acceptance_mode") != "human_accepted_differences" or not accepted_visual_differences(
                human, automatic, report_payload
            ):
                issues.append(("visual_difference_acceptance_invalid", f"{state_id} needs exact reviewed difference/report bindings"))
        if not all((
            human.get("decision") in {"approved", "accepted_with_differences"},
            human.get("reviewer_kind") == "human",
            nonempty(human.get("reviewer")),
            nonempty(human.get("basis")),
            nonempty(human.get("reviewed_at")),
            nonempty(human.get("approval_reference")),
        )):
            issues.append(("visual_human_review_missing", f"{state_id} lacks explicit human approval"))
        else:
            valid, message = validate_file_record(
                human.get("approval_evidence"),
                harmony_root,
                artifact_root,
                artifact_root,
            )
            if not valid:
                issues.append((
                    "visual_human_review_evidence",
                    f"{state_id}: {message}",
                ))
    return not issues, issues


def validate_functional_receipt(
    section: Any,
    required_acceptance_ids: set[str],
    build: dict[str, Any],
    device: dict[str, Any],
    current_harmony: dict[str, Any],
    harmony_root: str,
    run_dir: str,
    artifact_root: str,
    schema_version: int,
    scenarios: list[dict[str, Any]] | None = None,
) -> tuple[bool, list[tuple[str, str]]]:
    if not isinstance(section, dict):
        return False, [("functional_receipt_missing", "Functional parity receipt is missing")]
    if schema_version < 3:
        return all_passed_cases(section), []
    if section.get("status") != "passed":
        return False, [(
            "functional_not_passed",
            f"Functional parity status is {section.get('status') or 'missing'}",
        )]
    issues: list[tuple[str, str]] = []
    if not snapshot_matches(section.get("source_snapshot"), current_harmony):
        issues.append(("functional_snapshot_stale", "Functional receipt is not bound to the current Harmony snapshot"))
    if section.get("hap_sha256") != build.get("artifact_sha256"):
        issues.append(("functional_hap_mismatch", "Functional cases did not use the recorded build artifact"))
    if section.get("device_environment_sha256") != canonical_sha256(device.get("environment", {})):
        issues.append((
            "functional_device_environment_mismatch",
            "Functional cases are not bound to the passed device environment",
        ))
    cases = section.get("cases", [])
    if not isinstance(cases, list):
        cases = []
    case_map = {
        str(case.get("id")): case
        for case in cases
        if isinstance(case, dict) and nonempty(case.get("id"))
    }
    covered = set().union(*(case_acceptance_ids(case) for case in case_map.values())) if case_map else set()
    if (
        not required_acceptance_ids
        or len(cases) != len(case_map)
        or not required_acceptance_ids <= covered
    ):
        issues.append(("functional_cases_incomplete", "Functional cases do not cover every required acceptance id"))
    device_cases = {
        str(case.get("id")): case
        for case in device.get("cases", [])
        if isinstance(case, dict) and nonempty(case.get("id"))
    }
    scenario_map = {item.get("id"): item for item in scenarios or [] if isinstance(item, dict)}
    for case_id, case in case_map.items():
        if case.get("status") != "passed":
            issues.append(("functional_case_failed", f"{case_id} is not passed"))
            continue
        device_case_id = case.get("device_case_id")
        device_case = device_cases.get(str(device_case_id), {})
        linked_acceptance_ids = device_case.get("acceptance_ids", [])
        accepted = case_acceptance_ids(case)
        if not accepted or not accepted <= required_acceptance_ids:
            issues.append(("functional_case_mapping_invalid", f"{case_id} has missing or unrelated acceptance ids"))
        scenario = scenario_map.get(case.get("scenario_id"), {})
        needs_device = scenario.get("required_execution_kind") != "contract_executed"
        if needs_device and (
            not nonempty(device_case_id)
            or device_case.get("status") != "passed"
            or not isinstance(linked_acceptance_ids, list)
            or not all(nonempty(item) for item in linked_acceptance_ids)
            or not accepted <= set(linked_acceptance_ids)
            or (scenarios is not None and device_case.get("scenario_id") != case.get("scenario_id"))
        ):
            issues.append((
                "functional_device_case_unbound",
                f"{case_id} must link a passed device case covering the same acceptance id",
            ))
        valid, message = validate_evidence_records(
            case.get("evidence"), harmony_root, artifact_root, artifact_root
        )
        if not valid:
            issues.append(("functional_case_evidence", f"{case_id}: {message}"))
    return not issues, issues


def case_acceptance_ids(case: dict[str, Any]) -> set[str]:
    values = case.get("acceptance_ids", [case.get("id")])
    return set(values) if isinstance(values, list) and all(nonempty(value) for value in values) else set()


def validate_delivery_receipt(
    section: Any,
    expected_facts_sha256: str,
    current_harmony: dict[str, Any],
    harmony_root: str,
    run_dir: str,
    artifact_root: str,
    feature_id: str,
    required_acceptance_ids: set[str],
    verification: dict[str, Any],
    manifest: dict[str, Any],
    parity_items: list[dict[str, Any]],
    traceability: dict[str, Any],
) -> tuple[bool, list[tuple[str, str]]]:
    if not isinstance(section, dict):
        return False, [("documents_missing", "Four-document delivery receipt is missing")]
    issues: list[tuple[str, str]] = []
    if not all(nonempty(section.get(key)) for key in ("prepared_by", "basis", "prepared_at")):
        issues.append(("documents_receipt_incomplete", "Document receipt needs preparer, basis, and timestamp"))
    if section.get("facts_sha256") != expected_facts_sha256:
        issues.append(("documents_stale", "Migration facts changed after the four documents were recorded"))
    if not snapshot_matches(section.get("source_snapshot"), current_harmony):
        issues.append(("documents_snapshot_stale", "Documents are not bound to the current Harmony snapshot"))
    documents = section.get("documents", [])
    roles = [document.get("role") for document in documents if isinstance(document, dict)]
    paths = [document.get("path") for document in documents if isinstance(document, dict)]
    if len(documents) != 4 or set(roles) != DELIVERY_ROLES or len(set(paths)) != 4:
        issues.append((
            "documents_contract",
            "Delivery requires exactly four distinct roles: scope, requirements, technical_plan, acceptance_report",
        ))
    for document in documents if isinstance(documents, list) else []:
        valid, message = validate_file_record(
            document, harmony_root, artifact_root, artifact_root
        )
        if not valid:
            issues.append(("document_invalid", f"{document.get('role')}: {message}"))
            continue
        path = resolve_review_artifact(str(document["path"]), harmony_root, artifact_root)
        content = path.read_text(encoding="utf-8", errors="replace")
        role = document.get("role")
        if len(content.strip()) < 180:
            issues.append((
                "document_content_too_thin",
                f"{role}: document is too small to contain the required migration evidence",
            ))
        if path.suffix.lower() != ".md":
            issues.append(("document_type_invalid", f"{role}: core delivery documents must be Markdown"))
        if f"Feature ID: {feature_id}" not in content:
            issues.append((
                "document_feature_id_missing",
                f"{role}: document must declare the exact Feature ID",
            ))
        required_heading = {
            "scope": "迁移范围",
            "requirements": "鸿蒙迁移需求说明",
            "technical_plan": "鸿蒙技术方案",
            "acceptance_report": "迁移验收用例",
        }.get(role)
        if required_heading and required_heading not in content:
            issues.append((
                "document_role_mismatch",
                f"{role}: missing required heading {required_heading}",
            ))
        if role == "scope":
            required_scope_lines = {
                f"Android 入口: {manifest.get('android_entry', '')}",
                f"Harmony 目标: {manifest.get('harmony_target', '')}",
                *{
                    f"{item.get('id')}: {item.get('strategy')}"
                    for item in parity_items
                    if isinstance(item, dict) and nonempty(item.get("id"))
                },
            }
            missing_scope = sorted(
                line for line in required_scope_lines if line not in content
            )
            if missing_scope:
                issues.append((
                    "scope_contract_missing",
                    f"迁移范围 is missing exact entry/target/parity strategy lines: {missing_scope}",
                ))
        if role == "requirements":
            required_requirement_ids = required_acceptance_ids | {
                str(item.get("id"))
                for item in parity_items
                if isinstance(item, dict) and nonempty(item.get("id"))
            }
            missing = sorted(
                item_id for item_id in required_requirement_ids if item_id not in content
            )
            if missing:
                issues.append((
                    "requirements_acceptance_ids_missing",
                    f"鸿蒙迁移需求说明 is missing parity/acceptance ids: {missing}",
                ))
        if role == "technical_plan":
            required_plan_tokens = {
                "Model", "ViewModel", "View/Page", "接口", "资源", "路由", "回流", "构建", "可行性",
            }
            for change in traceability.get("changes", []):
                if not isinstance(change, dict):
                    continue
                if nonempty(change.get("id")):
                    required_plan_tokens.add(str(change["id"]))
                for change_record in change.get("files", []):
                    if isinstance(change_record, dict):
                        for key in ("path", "locator"):
                            if nonempty(change_record.get(key)):
                                required_plan_tokens.add(str(change_record[key]))
                    elif nonempty(str(change_record)):
                        required_plan_tokens.add(str(change_record))
            missing_plan = sorted(
                token for token in required_plan_tokens if token not in content
            )
            if missing_plan:
                issues.append((
                    "technical_plan_contract_missing",
                    f"鸿蒙技术方案 is missing required layers/change locations: {missing_plan}",
                ))
        if role == "acceptance_report" and not (
            "执行结果" in content
            and any(status in content for status in (
                "not_run", "passed", "failed", "blocked_no_device"
            ))
        ):
            issues.append((
                "acceptance_report_has_no_results",
                "迁移验收用例 must include actual execution results using the gate status enums",
            ))
        if role == "acceptance_report":
            functional_cases: dict[str, str] = {}
            for case in verification.get("functional", {}).get("cases", []):
                if isinstance(case, dict):
                    for acceptance_id in case_acceptance_ids(case):
                        status = str(case.get("status", "not_run"))
                        previous = functional_cases.get(acceptance_id)
                        functional_cases[acceptance_id] = status if previous in {None, "passed"} else previous
            for acceptance_id in sorted(required_acceptance_ids):
                expected_line = f"{acceptance_id}: {functional_cases.get(acceptance_id, 'not_run')}"
                if expected_line not in content:
                    issues.append((
                        "acceptance_report_result_mismatch",
                        f"迁移验收用例 must contain actual result `{expected_line}`",
                    ))
            gate_statuses = {
                "build": verification.get("build", {}).get("status"),
                "device": verification.get("device", {}).get("status"),
                "visual": verification.get("visual", {}).get("status"),
                "functional": verification.get("functional", {}).get("status"),
            }
            for gate, status in gate_statuses.items():
                if f"{gate}: {status}" not in content:
                    issues.append((
                        "acceptance_report_gate_result_missing",
                        f"迁移验收用例 must record `{gate}: {status}`",
                    ))
            required_acceptance_evidence = {
                f"Build artifact SHA-256: {verification.get('build', {}).get('artifact_sha256', '')}",
            }
            build_log_record = verification.get("build", {}).get("evidence")
            if isinstance(build_log_record, dict) and nonempty(build_log_record.get("path")):
                required_acceptance_evidence.add(str(build_log_record["path"]))
            for case in verification.get("device", {}).get("cases", []):
                if not isinstance(case, dict):
                    continue
                if nonempty(case.get("id")):
                    required_acceptance_evidence.add(str(case["id"]))
                required_acceptance_evidence.update(
                    str(record.get("path"))
                    for record in case.get("evidence", [])
                    if isinstance(record, dict) and nonempty(record.get("path"))
                )
            for case in verification.get("functional", {}).get("cases", []):
                if not isinstance(case, dict):
                    continue
                required_acceptance_evidence.update(
                    str(record.get("path"))
                    for record in case.get("evidence", [])
                    if isinstance(record, dict) and nonempty(record.get("path"))
                )
            for state in verification.get("visual", {}).get("states", []):
                if not isinstance(state, dict):
                    continue
                if nonempty(state.get("id")):
                    required_acceptance_evidence.add(str(state["id"]))
                for record in (
                    state.get("harmony_device_capture"),
                    state.get("automatic_check", {}).get("evidence"),
                ):
                    if isinstance(record, dict) and nonempty(record.get("path")):
                        required_acceptance_evidence.add(str(record["path"]))
            missing_acceptance_evidence = sorted(
                value for value in required_acceptance_evidence if value not in content
            )
            if missing_acceptance_evidence:
                issues.append((
                    "acceptance_report_evidence_missing",
                    "迁移验收用例 is missing exact build/device/visual/functional evidence: "
                    f"{missing_acceptance_evidence}",
                ))
    return not issues, issues


def validate_typed_cases(section: dict[str, Any], parity: dict[str, Any],
                         manifest: dict[str, Any], build: dict[str, Any],
                         current: dict[str, Any], kind: str) -> list[tuple[str, str]]:
    scenarios = parity.get("scenarios", [])
    required = {
        item["id"] for item in scenarios if isinstance(item, dict) and nonempty(item.get("id"))
        and (kind != "device" or item.get("required_execution_kind") == "device_observed")
    }
    cases = section.get("cases", [])
    issues: list[tuple[str, str]] = []
    covered: set[str] = set()
    for case in cases:
        if not isinstance(case, dict):
            issues.append(("execution_case_invalid", "Execution case must be an object"))
            continue
        case_issues = contract("execution").validate_case(case, scenarios, manifest, build, current, kind)
        issues.extend(case_issues)
        if not case_issues and case.get("status") == "passed":
            covered.add(str(case.get("scenario_id")))
    if not required <= covered:
        issues.append(("execution_scenario_coverage", f"{kind} is missing successful atomic scenarios: {sorted(required - covered)}"))
    return issues



@contextmanager
def operation_context(run_dir: Path, operation_id: str):
    token = _CURRENT_OPERATION.set((str(run_dir.resolve()), operation_id))
    try:
        yield
    finally:
        _CURRENT_OPERATION.reset(token)


def evaluate_operation(run_dir: Path, operation_id: str) -> GateResult:
    with operation_context(run_dir, operation_id):
        return evaluate(str(run_dir))


def runtime_facts(run_dir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    current = _CURRENT_OPERATION.get()
    own = current[1] if current and current[0] == str(run_dir) and str(run_dir) in _OWNED_RUN_LOCKS.get() else None
    latest = {e["operation_id"]: e for e in read_journal(run_dir)}
    pending = [{"operation_id": key, "command": event.get("command")}
               for key, event in latest.items() if event.get("status") == "started" and key != own]
    return {"state": contract("runtime").run_state(run_dir, manifest),
            "pending_operations": pending, "current_operation": own}


def assert_execution_allowed(run_dir: Path, operation_id: str | None = None) -> None:
    manifest = read_json(run_dir / ARTIFACTS["manifest"])
    state = contract("runtime").run_state(run_dir, manifest)
    if state["status"] in {"paused", "waiting"}:
        raise HarnessError(f"Run is {state['status']}: {state.get('reason')}; explicitly resume after intent/condition is satisfied")
    current = _CURRENT_OPERATION.get()
    own = operation_id or (current[1] if current and current[0] == str(run_dir.resolve()) else None)
    latest = {e["operation_id"]: e for e in read_journal(run_dir)}
    pending = [key for key, event in latest.items() if event.get("status") == "started" and key != own]
    if pending:
        raise HarnessError("Unresolved operations require receipt reconciliation before a new side effect: " + ", ".join(pending))


def apply_runtime_decision(result: GateResult, facts: dict[str, Any]) -> GateResult:
    result.runtime = {**facts, "quality_phase": result.phase, "decision_owner": "core"}
    state = facts.get("state", {})
    pending = facts.get("pending_operations", [])
    code, action, status, owner, reason = None, None, "must_continue", "agent", None
    if facts.get("inspection_error"):
        code, action = "runtime_inspection_failed", "reconcile_runtime_state"
        reason = facts["inspection_error"]
    elif facts.get("busy"):
        code, action, reason = "run_busy", "inspect_running_operation", "Another process owns the run write lock"
    elif pending:
        code, action, reason = "operation_in_doubt", "reconcile_pending_operations", "Inspect receipts/outcomes before retrying the original operation; never replay unknown side effects"
    elif state.get("status") in {"paused", "waiting"}:
        paused = state["status"] == "paused"
        code, action = ("runtime_paused", "respect_user_pause") if paused else ("runtime_waiting", "wait_for_condition")
        status, owner = ("paused", "user") if paused else ("external_block", "external")
        reason = state.get("reason")
    if code is None:
        return result
    result.blockers.append({"code": code, "message": str(reason)})
    result.gates.update(delivery_ready=False, no_open_blocker=False)
    if result.phase == "delivery_ready":
        result.phase = "functional_parity_passed"
        result.claim_level = CLAIM_LEVEL[result.phase]
    result.disposition = status if owner != "agent" else "operation_pending"
    previous = result.recovery.get("continuation", {})
    next_action = {"action": action, "owner": owner, "reason": reason}
    if state.get("condition"):
        next_action["condition"] = state["condition"]
    if pending:
        next_action["operation_ids"] = [item["operation_id"] for item in pending]
    # Preserve pending-operation facts while respecting explicit pause/wait.
    additional_blocked = []
    can_end = owner != "agent" or state.get("status") in {"paused", "waiting"}
    if can_end and owner == "agent":
        additional_blocked.append(next_action)
        paused = state["status"] == "paused"
        status = "paused" if paused else "external_block"
        owner = "user" if paused else "external"
        action = "respect_user_pause" if paused else "wait_for_condition"
        reason = state.get("reason")
        next_action = {"action": action, "owner": owner, "reason": reason}
        if state.get("condition"):
            next_action["condition"] = state["condition"]
        result.disposition = status
    result.recovery["continuation"] = {**previous, "status": status, "can_end_turn": can_end,
        "stop_reason": state.get("reason") if can_end else None,
        "pending_actions": [] if can_end else [next_action],
        "blocked_actions": [*previous.get("blocked_actions", []), *previous.get("pending_actions", []), *additional_blocked],
        "next_action": next_action, "decision_owner": "core"}
    result.next_actions = [action + (": " + str(reason) if reason else "")]
    return result


def coordinated_evaluation(function):
    @wraps(function)
    def checked(run_dir_value):
        run_dir = Path(run_dir_value).expanduser().resolve()
        def assess():
            result = function(str(run_dir))
            try:
                manifest = read_json(run_dir / ARTIFACTS["manifest"])
                verification = read_json(run_dir / ARTIFACTS["verification"])
                parity = read_json(run_dir / ARTIFACTS["parity"])
                acceptance = contract("acceptance")
                saved = acceptance.load_state(contract("runtime"), run_dir, manifest)
                if saved:
                    result = acceptance.apply(result, acceptance.derive(saved),
                        acceptance.context_digest(manifest, verification, result.snapshots, parity),
                        manifest.get("artifact_root", run_dir))
                    result.claim_level = CLAIM_LEVEL[result.phase]
                result = contract("preflight").apply(result, contract("runtime"), run_dir, manifest, parity, verification)
                facts = runtime_facts(run_dir, manifest)
            except (HarnessError, OSError, ValueError, TypeError) as exc:
                facts = {"inspection_error": str(exc)}
            return apply_runtime_decision(result, facts)
        if str(run_dir) in _OWNED_RUN_LOCKS.get():
            return assess()
        with contract("runtime").inspection_lock(run_dir) as stable:
            if stable:
                return assess()
            # Never read a mixture of ledgers while a writer is changing them.
            result = GateResult("initialized", CLAIM_LEVEL["initialized"], [], [], [], [], {},
                                "operation_pending", {"delivery_ready": False}, recovery={})
            return apply_runtime_decision(result, {"busy": True})
    return checked


@coordinated_evaluation
def evaluate(run_dir_value: str) -> GateResult:
    run_dir = Path(run_dir_value).expanduser().resolve(strict=False)
    manifest = read_json(run_dir / ARTIFACTS["manifest"])
    evidence = read_json(run_dir / ARTIFACTS["evidence"])
    parity = read_json(run_dir / ARTIFACTS["parity"])
    traceability = read_json(run_dir / ARTIFACTS["traceability"])
    verification = read_json(run_dir / ARTIFACTS["verification"])
    blockers: list[dict[str, str]] = []
    delivery_blockers: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    next_actions: list[str] = []

    artifacts_by_name = {
        "manifest": manifest,
        "evidence": evidence,
        "parity": parity,
        "traceability": traceability,
        "verification": verification,
    }
    artifact_schema_versions: set[Any] = set()
    for name, value in artifacts_by_name.items():
        if not isinstance(value, dict):
            add_issue(blockers, "artifact_invalid", f"{name} must be a JSON object")
            artifact_schema_versions.add(None)
            continue
        version = value.get("schema_version")
        artifact_schema_versions.add(version)
        if type(version) is not int or version not in READABLE_SCHEMA_VERSIONS:
            add_issue(
                blockers,
                "schema_version",
                f"{name} schema_version must be one of {sorted(READABLE_SCHEMA_VERSIONS)}",
            )
    if len(artifact_schema_versions) != 1:
        add_issue(blockers, "schema_version_mismatch", "All harness artifacts must use the same schema_version")
    schema_version_value = next(iter(artifact_schema_versions)) if len(artifact_schema_versions) == 1 else 0
    schema_version = schema_version_value if type(schema_version_value) is int else 0
    legacy_schema_run = schema_version == 1
    quality_current = manifest.get("harness_quality_version") == HARNESS_QUALITY_VERSION
    if not quality_current:
        add_issue(delivery_blockers, "quality_contract_missing",
                  "Historical run is readable; current review, execution and capture contracts must be evidenced, not copied or relabeled")
    protocol_version = manifest.get("harness_protocol_version")
    if protocol_version is None:
        add_issue(
            delivery_blockers,
            "protocol_version_missing",
            "Unversioned legacy run is readable, but a current Harness mutating command must upgrade it before delivery_ready",
        )
    elif (
        type(protocol_version) is not int
        or protocol_version not in SUPPORTED_PROTOCOL_VERSIONS
    ):
        add_issue(
            blockers,
            "protocol_version_unsupported",
            "Harness protocol_version "
            f"{protocol_version!r} is unsupported; use a Harness version that explicitly supports it",
        )
    elif schema_version not in WRITABLE_SCHEMA_VERSIONS:
        add_issue(
            blockers,
            "protocol_schema_downgrade",
            "A protocol-versioned run cannot claim a legacy artifact schema; restore the original artifacts instead of downgrading them",
        )
    if schema_version in {1, 2}:
        add_issue(
            warnings,
            "legacy_delivery_gate_not_enforced",
            "Legacy run can be resumed, but it must be upgraded to schema v3 before delivery_ready",
        )

    package_set = verification.get("package_set") if isinstance(verification, dict) else None
    if package_set is not None:
        try:
            validate_package_set(package_set, manifest, verification)
        except (HarnessError, KeyError, OSError, TypeError, ValueError) as exc:
            add_issue(
                delivery_blockers,
                "package_set_invalid",
                str(exc),
            )

    excluded_run_dir = manifest.get(
        "artifact_root",
        manifest.get("harness_run_dir", str(run_dir)),
    )
    validate_artifact_root(
        manifest["harmony"]["root"],
        excluded_run_dir,
        str(run_dir),
        manifest["harmony_target"],
        manifest["android"]["root"],
    )
    current = {
        "android": repo_snapshot(manifest["android"]["root"], excluded_run_dir),
        "harmony": repo_snapshot(manifest["harmony"]["root"], excluded_run_dir),
    }
    source_snapshot_changed = False
    android_baseline = manifest["android"]
    if (
        current["android"]["branch"] != android_baseline.get("branch")
        or current["android"]["head"] != android_baseline.get("head")
    ):
        source_snapshot_changed = True
        add_issue(
            blockers,
            "source_snapshot_changed",
            "Android branch/HEAD changed since evidence baseline; re-baseline and re-check evidence",
        )
    harmony_baseline = manifest["harmony"]
    if current["harmony"]["branch"] != harmony_baseline.get("branch"):
        source_snapshot_changed = True
        add_issue(
            blockers,
            "source_snapshot_changed",
            "Harmony branch changed since start; confirm the target branch and comparison base",
        )
    elif current["harmony"]["head"] != harmony_baseline.get("head"):
        harmony_root = Path(current["harmony"]["root"])
        if git_is_ancestor(
            harmony_root,
            str(harmony_baseline.get("head", "")),
            str(current["harmony"]["head"]),
        ):
            add_issue(
                warnings,
                "harmony_head_advanced",
                "Harmony HEAD advanced on the same branch; prior build/device receipts still need current snapshots",
            )
        else:
            source_snapshot_changed = True
            add_issue(
                blockers,
                "source_snapshot_changed",
                "Harmony history no longer descends from the start baseline; re-confirm comparison scope",
            )
    if current["android"]["worktree_fingerprint"] != manifest["android"].get("worktree_fingerprint"):
        source_snapshot_changed = True
        add_issue(
            blockers,
            "android_source_changed",
            "Android source worktree changed since evidence baseline; re-baseline and re-check evidence",
        )

    delivery_input_issues = []
    if feature_delivery(manifest):
        delivery_input_issues = contract("delivery").validate_inputs(manifest, delivery_api())
        delivery_input_issues += contract("delivery").validate_current_repositories(manifest, delivery_api())
    elif manifest.get("workflow") not in {None, "legacy_migration"} or "delivery_input" in manifest:
        delivery_input_issues = [("delivery_workflow_downgrade", "同期需求必须使用 schema 4，不能删除工作流字段退回存量门禁")]
    for code, message in delivery_input_issues:
        add_issue(blockers, code, message)
    phase_index = 0
    ci = manifest.get("code_intelligence", {}).get("android", {})
    required_manifest = (
        manifest.get("feature_id"), manifest.get("goal"), manifest.get("mode"),
        manifest.get("profile"), manifest.get("comparison_base"),
        manifest.get("android_entry"), manifest.get("harmony_target"),
    )
    if schema_version >= 3:
        required_manifest = (
            *required_manifest,
            manifest.get("artifact_root"),
            manifest.get("profile_sha256"),
            manifest.get("comparison_base_commit"),
        )
    context_ok = all(nonempty(item) for item in required_manifest) and not source_snapshot_changed and not delivery_input_issues
    if schema_version >= 3:
        execution_policy = manifest.get("execution_policy", {})
        execution_policy_ok = all((
            isinstance(execution_policy, dict),
            execution_policy.get("mode") == "strict",
            execution_policy.get("status_heartbeat")
            == "after_each_evidence_scope_or_code_batch",
            execution_policy.get("mcp_policy") in ACCEPTED_MCP_POLICIES,
            type(execution_policy.get("max_changed_files")) is int,
            1 <= execution_policy.get("max_changed_files", 0) <= 10000,
        ))
        if not execution_policy_ok:
            context_ok = False
            add_issue(
                blockers,
                "execution_policy_invalid",
                "Strict mode, status heartbeat, supported MCP policy, and a bounded change budget are required",
            )
        try:
            profile_path = Path(str(manifest.get("profile", ""))).expanduser().resolve(strict=True)
            if (
                not profile_path.is_file()
                or file_sha256(profile_path) != manifest.get("profile_sha256")
            ):
                raise HarnessError("Migration profile hash changed")
        except (HarnessError, FileNotFoundError, OSError) as exc:
            context_ok = False
            add_issue(blockers, "profile_invalid", str(exc))
        try:
            resolved_base = str(run_git(
                Path(manifest["harmony"]["root"]),
                "rev-parse",
                "--verify",
                f"{manifest.get('comparison_base')}^{{commit}}",
            ))
            if resolved_base != manifest.get("comparison_base_commit"):
                raise HarnessError("Harmony comparison base resolves to a different commit")
        except (HarnessError, KeyError, OSError) as exc:
            context_ok = False
            add_issue(blockers, "comparison_base_invalid", str(exc))
    if ci.get("primary_adapter") == "kb-mcp-for-zc":
        context_ok = context_ok and ci.get("status") in {"available", "unavailable"}
        context_ok = context_ok and nonempty(ci.get("status_checked_at"))
        if ci.get("status") == "unavailable":
            add_issue(warnings, "codegraph_unavailable", "CodeGraph unavailable; use the local source fallback")
        if ci.get("status") == "available" and not ci.get("revision_verified"):
            add_issue(
                warnings,
                "index_revision_unverified",
                "CodeGraph exposes no verified revision; locally confirm every critical graph claim",
            )
        index_revision = ci.get("index_revision")
        if ci.get("revision_verified") and index_revision != manifest["android"].get("head"):
            add_issue(blockers, "stale_index", "Verified CodeGraph revision differs from Android HEAD")
            context_ok = False
    if context_ok:
        phase_index = 1
    else:
        next_actions.append("Complete manifest baseline and CodeGraph status/fallback fields")

    retrieval = evidence.get("retrieval", {})
    query_budget = retrieval.get("budget", {})
    queries = retrieval.get("queries", [])
    local_attempts = retrieval.get("local_attempts", [])
    local_attempt_ids = {
        str(item.get("id"))
        for item in local_attempts
        if isinstance(item, dict) and nonempty(item.get("id"))
    } if isinstance(local_attempts, list) else set()
    local_attempts_ok = all(
        isinstance(item, dict)
        and nonempty(item.get("id"))
        and item.get("tool") in fxwiki_api().LOCAL_ATTEMPT_TOOLS
        and nonempty(item.get("question"))
        and nonempty(item.get("result"))
        for item in local_attempts
    ) if isinstance(local_attempts, list) else False
    local_attempts_ok = (
        local_attempts_ok
        and len(local_attempt_ids) == len(local_attempts)
        and retrieval.get("policy") in ACCEPTED_MCP_POLICIES
    )
    retrieval_ok = local_attempts_ok
    fxwiki_ci = manifest.get("code_intelligence", {}).get("fxwiki", {})
    if (
        isinstance(fxwiki_ci, dict)
        and fxwiki_ci.get("binding_status") in {
            fxwiki_api().BINDING_BOUND,
            fxwiki_api().BINDING_NEW,
            fxwiki_api().BINDING_CATALOG_MISSING,
        }
        and ci.get("status") == "available"
        and queries
    ):
        if not fxwiki_api().wiki_read_precedes_codegraph(local_attempts, queries):
            retrieval_ok = False
            add_issue(
                blockers,
                "fxwiki_read_required",
                "Record wiki_read first and link that attempt id on the first CodeGraph query when fxwiki is bound",
            )
    if ci.get("status") == "available":
        retrieval_ok = retrieval_ok and bool(queries)
        max_remote = query_budget.get("max_remote_calls", 20)
        retrieval_ok = retrieval_ok and isinstance(max_remote, int) and len(queries) <= max_remote
        seed_tools = {"kb_codegraph_search", "kb_codegraph_explore"}
        expansion_tools = {
            "kb_codegraph_node", "kb_codegraph_callers", "kb_codegraph_callees", "kb_codegraph_impact",
        }
        source_read_tools = {"kb_source_read"}
        source_grep_tools = {"kb_source_grep"}
        counts = {
            "seed": sum(query.get("tool") in seed_tools for query in queries),
            "expansion": sum(query.get("tool") in expansion_tools for query in queries),
            "read": sum(query.get("tool") in source_read_tools for query in queries),
            "grep": sum(query.get("tool") in source_grep_tools for query in queries),
        }
        retrieval_ok = retrieval_ok and counts["seed"] <= query_budget.get("max_seed_queries", 3)
        retrieval_ok = retrieval_ok and counts["expansion"] <= query_budget.get("max_graph_expansions", 8)
        retrieval_ok = retrieval_ok and counts["read"] <= query_budget.get("max_source_reads", 6)
        retrieval_ok = retrieval_ok and counts["grep"] <= query_budget.get("max_source_greps", 4)
        status_positions = [index for index, query in enumerate(queries) if query.get("tool") == "kb_codegraph_status"]
        level2_positions = [index for index, query in enumerate(queries) if query.get("tool") in seed_tools | expansion_tools]
        level3_positions = [index for index, query in enumerate(queries) if query.get("tool") in source_read_tools | source_grep_tools]
        retrieval_ok = retrieval_ok and bool(status_positions) and status_positions[0] == 0
        if level3_positions:
            retrieval_ok = retrieval_ok and bool(level2_positions) and min(level3_positions) > min(level2_positions)
        for query in queries:
            retrieval_ok = retrieval_ok and query.get("project_id") == ci.get("project_id")
            if query.get("tool") != "kb_codegraph_status":
                linked_local_attempts = query.get("local_attempt_ids", [])
                retrieval_ok = retrieval_ok and all((
                    nonempty(query.get("reason")),
                    isinstance(linked_local_attempts, list),
                    bool(linked_local_attempts),
                    set(linked_local_attempts) <= local_attempt_ids,
                ))
            if query.get("truncated") and query.get("accepted"):
                retrieval_ok = False
                add_issue(blockers, "truncated_graph_accepted", "A truncated CodeGraph result was accepted as evidence")
            if query.get("tool") in seed_tools | expansion_tools and query.get("limit", 20) > 50:
                retrieval_ok = False
        if not retrieval_ok:
            add_issue(
                blockers,
                "retrieval_contract",
                "Follow wiki-first retrieval: wiki_read and targeted local reads before CodeGraph; every remote query needs reason, linked local_attempt_ids, valid order, scope, and budget",
            )
    elif not retrieval_ok:
        add_issue(
            blockers,
            "local_retrieval_missing",
            "Record the local rg/git/source reads used before concluding evidence coverage",
        )

    evidence_items = evidence.get("items", [])
    if not isinstance(evidence_items, list):
        evidence_items = []
    evidence_ids = IDs(evidence_items)
    coverage_ok = True
    coverage_entries = evidence.get("coverage", [])
    if not isinstance(coverage_entries, list):
        coverage_entries = []
    coverage_areas = {
        entry.get("area") for entry in coverage_entries if isinstance(entry, dict)
    }
    if coverage_areas != set(EVIDENCE_COVERAGE):
        coverage_ok = False
    for entry in coverage_entries:
        if not isinstance(entry, dict):
            coverage_ok = False
            continue
        status = entry.get("status")
        if status == "complete":
            linked_ids = entry.get("evidence_ids", [])
            coverage_ok = coverage_ok and all((
                isinstance(linked_ids, list),
                bool(linked_ids),
                len(linked_ids) == len(set(linked_ids)),
                set(linked_ids) <= evidence_ids,
            ))
        elif status == "not_applicable":
            coverage_ok = coverage_ok and nonempty(entry.get("note"))
        else:
            coverage_ok = False
    items_ok = bool(evidence_items)
    evidence_id_values = [
        str(item.get("id"))
        for item in evidence_items
        if isinstance(item, dict) and nonempty(item.get("id"))
    ]
    if len(evidence_id_values) != len(set(evidence_id_values)):
        items_ok = False
        add_issue(blockers, "duplicate_evidence_id", "Evidence item ids must be unique")
    for item in evidence_items:
        if not isinstance(item, dict):
            items_ok = False
            continue
        sources = item.get("sources", [])
        if not isinstance(sources, list):
            sources = []
        items_ok = items_ok and all((
            nonempty(item.get("id")), nonempty(item.get("claim")),
            item.get("confidence") in {"confirmed", "inferred", "unknown"},
            bool(sources), all(
                isinstance(source, dict) and nonempty(source.get("locator"))
                for source in sources
            ),
        ))
        if schema_version >= 3:
            for source in sources:
                if not isinstance(source, dict):
                    items_ok = False
                    continue
                source_type = source.get("type")
                if source_type == "android_source":
                    try:
                        root = (contract("delivery").evidence_root(source, manifest)
                                if feature_delivery(manifest) else manifest["android"]["root"])
                        valid, message = validate_local_evidence_source(source, "android_source", root)
                    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
                        valid, message = False, str(exc)
                elif source_type == "harmony_source":
                    valid, message = validate_local_evidence_source(
                        source, "harmony_source", manifest["harmony"]["root"],
                        manifest["harmony"].get("head"),
                    )
                elif source_type in {"recording_frame", "screenshot"}:
                    valid, message = validate_ui_frame_evidence_source(
                        source, excluded_run_dir
                    )
                else:
                    valid, message = True, ""
                if not valid:
                    items_ok = False
                    add_issue(
                        blockers,
                        "local_evidence_source_invalid",
                        f"Evidence {item.get('id')}: {message}",
                    )
        has_graph = any(source.get("type") == "codegraph" for source in sources)
        has_local = any(source.get("type") in {"android_source", "harmony_source", "git"} for source in sources)
        if item.get("critical") and has_graph and not ci.get("revision_verified") and not has_local:
            items_ok = False
            add_issue(
                blockers,
                "unconfirmed_graph_claim",
                f"Critical evidence {item.get('id')} relies on an unversioned graph without local source confirmation",
            )
    package_issues = contract("review").validate_package(evidence, parity, manifest)
    for code, message in package_issues:
        add_issue(warnings if code == "review_package_pending" else blockers, code, message)
    evidence_ok = phase_index >= 1 and retrieval_ok and coverage_ok and items_ok and not package_issues
    if evidence_ok:
        phase_index = 2
    elif phase_index >= 1:
        next_actions.append("Complete every evidence coverage area and locally confirm critical CodeGraph claims")

    conflicts = evidence.get("conflicts", [])
    unresolved_conflicts = []
    for conflict in conflicts:
        status = conflict.get("status")
        if status == "resolved":
            if not nonempty(conflict.get("resolution")) or not conflict.get("evidence_ids"):
                unresolved_conflicts.append(conflict)
        elif status != "accepted_unknown":
            unresolved_conflicts.append(conflict)
    if unresolved_conflicts:
        add_issue(blockers, "needs_decision", "Evidence conflicts remain unresolved; do not encode a product rule")

    parity_items = parity.get("items", [])
    parity_ok = bool(parity_items) and not unresolved_conflicts
    parity_id_values = [
        str(item.get("id"))
        for item in parity_items
        if isinstance(item, dict) and nonempty(item.get("id"))
    ]
    if len(parity_id_values) != len(set(parity_id_values)):
        parity_ok = False
        add_issue(blockers, "duplicate_parity_id", "Parity item ids must be unique")
    accepted_unknown_evidence = {
        evidence_id
        for conflict in conflicts
        if conflict.get("status") == "accepted_unknown"
        for evidence_id in conflict.get("evidence_ids", [])
    }
    acceptance_owner: dict[str, str] = {}
    duplicate_acceptance_ids: set[str] = set()
    for item in parity_items:
        for key in ("id", "behavior", "android_behavior", "harmony_current"):
            if not nonempty(item.get(key)):
                add_issue(
                    blockers,
                    "parity_required_field_missing",
                    f"{item.get('id') or '<unnamed>'}: parity.items 缺少必填字段 {key}；由 Agent 按已核实证据补齐后再提交范围审核",
                )
        linked = set(item.get("evidence_ids", []))
        acceptance_ids = item.get("acceptance_ids", [])
        behavior_contract = item.get("behavior_contract", {})
        behavior_contract_ok = item.get("strategy") == "defer" or (
            isinstance(behavior_contract, dict)
            and all(
                isinstance(behavior_contract.get(key), list)
                and bool(behavior_contract.get(key))
                and all(nonempty(str(value)) for value in behavior_contract.get(key, []))
                for key in (
                    "preconditions",
                    "inputs",
                    "state_transitions",
                    "side_effects",
                    "failure_and_retry",
                    "exit_and_reentry",
                )
            )
        )
        parity_ok = parity_ok and all((
            nonempty(item.get("id")), nonempty(item.get("behavior")),
            nonempty(item.get("android_behavior")), nonempty(item.get("harmony_current")),
            item.get("strategy") in ALLOWED_STRATEGIES,
            bool(linked), linked <= evidence_ids,
            isinstance(acceptance_ids, list),
            bool(acceptance_ids),
            all(nonempty(str(value)) for value in acceptance_ids),
            len(acceptance_ids) == len(set(str(value) for value in acceptance_ids)),
            behavior_contract_ok,
        ))
        if not behavior_contract_ok:
            add_issue(
                blockers,
                "android_behavior_contract_missing",
                f"{item.get('id')} must record Android preconditions, inputs, state transitions, side effects, failure/retry, and exit/re-entry semantics",
            )
        for acceptance_id in acceptance_ids if isinstance(acceptance_ids, list) else []:
            normalized_id = str(acceptance_id).strip()
            owner = acceptance_owner.setdefault(normalized_id, str(item.get("id", "")))
            if owner != str(item.get("id", "")):
                duplicate_acceptance_ids.add(normalized_id)
        if item.get("strategy") == "forbid":
            direct = any(
                evidence_item.get("id") in linked
                and evidence_item.get("confidence") == "confirmed"
                and evidence_item.get("direct") is True
                for evidence_item in evidence_items
            )
            if not direct:
                parity_ok = False
                add_issue(blockers, "forbid_without_direct_evidence", f"{item.get('id')} forbids behavior without direct evidence")
        if linked & accepted_unknown_evidence and item.get("strategy") != "defer":
            parity_ok = False
            add_issue(
                blockers,
                "accepted_unknown_not_deferred",
                f"{item.get('id')} uses unresolved evidence but is not explicitly deferred",
            )
    if duplicate_acceptance_ids:
        parity_ok = False
        add_issue(
            blockers,
            "duplicate_acceptance_id",
            "Acceptance ids must be globally unique across parity items: "
            f"{sorted(duplicate_acceptance_ids)}",
        )
    delivery_scope_issues = []
    if feature_delivery(manifest):
        delivery_scope_issues = contract("delivery").validate_scope(manifest, evidence, parity, delivery_api())
        for code, message in delivery_scope_issues:
            add_issue(blockers, code, message)
        parity_ok = parity_ok and not delivery_scope_issues
    ui_scope = parity.get("ui_scope", {})
    ui_scope_status = ui_scope.get("status") if isinstance(ui_scope, dict) else None
    ui_scope_states = ui_scope.get("states", []) if isinstance(ui_scope, dict) else []
    ui_scope_ok = (
        isinstance(ui_scope, dict)
        and ui_scope_status in {"required", "not_applicable"}
        and nonempty(ui_scope.get("basis"))
        and isinstance(ui_scope_states, list)
    )
    if ui_scope_status == "required":
        state_ids: list[str] = []
        all_acceptance_ids = set(acceptance_owner)
        for state in ui_scope_states if isinstance(ui_scope_states, list) else []:
            if not isinstance(state, dict):
                ui_scope_ok = False
                continue
            state_ids.append(str(state.get("id", "")))
            frame_evidence_ids = state.get("evidence_ids", [])
            state_acceptance_ids = state.get("acceptance_ids", [])
            required_roi_ids = state.get("required_roi_ids", [])
            interaction_contract = state.get("interaction_contract", {})
            interaction_contract_ok = (
                isinstance(interaction_contract, dict)
                and interaction_contract.get("surface_kind")
                in {"page", "dialog", "sheet", "overlay", "embedded"}
                and all(
                    nonempty(interaction_contract.get(key))
                    for key in ("content_tap", "outside_tap", "back_or_escape")
                )
                and isinstance(interaction_contract.get("primary_actions"), list)
                and bool(interaction_contract.get("primary_actions"))
                and all(
                    nonempty(str(value))
                    for value in interaction_contract.get("primary_actions", [])
                )
            )
            has_bound_frame_evidence = any(
                isinstance(evidence_item, dict)
                and evidence_item.get("id") in frame_evidence_ids
                and any(
                    isinstance(source, dict)
                    and source.get("type") in {"recording_frame", "screenshot"}
                    and source.get("state_id") == state.get("id")
                    and source.get("timestamp") == state.get("android_timestamp")
                    for source in evidence_item.get("sources", [])
                )
                for evidence_item in evidence_items
            )
            if feature_delivery(manifest):
                baseline_issues = contract("delivery").validate_baseline(state, manifest, evidence, delivery_api())
                has_bound_frame_evidence = not baseline_issues
                for code, message in baseline_issues:
                    add_issue(blockers, code, message)
            ui_scope_ok = ui_scope_ok and all((
                nonempty(state.get("id")),
                feature_delivery(manifest) or nonempty(state.get("android_timestamp")),
                nonempty(state.get("account_or_room")),
                nonempty(state.get("theme")),
                isinstance(frame_evidence_ids, list),
                bool(frame_evidence_ids),
                len(frame_evidence_ids) == len(set(frame_evidence_ids)),
                set(frame_evidence_ids) <= evidence_ids,
                isinstance(state_acceptance_ids, list),
                bool(state_acceptance_ids),
                len(state_acceptance_ids) == len(set(state_acceptance_ids)),
                set(state_acceptance_ids) <= all_acceptance_ids,
                isinstance(required_roi_ids, list),
                bool(required_roi_ids),
                all(nonempty(item) for item in required_roi_ids),
                len(required_roi_ids) == len(set(required_roi_ids)),
                has_bound_frame_evidence,
                interaction_contract_ok,
            ))
        ui_scope_ok = ui_scope_ok and bool(state_ids) and len(state_ids) == len(set(state_ids))
    elif ui_scope_status == "not_applicable":
        ui_scope_ok = ui_scope_ok and not ui_scope_states
    else:
        ui_scope_ok = False
    if not ui_scope_ok:
        parity_ok = False
        add_issue(
            blockers,
            "ui_state_inventory_invalid",
            ("范围确认须声明 UI 是否适用，逐状态绑定固定设计或 Android 帧、验收项、交互与区域清单"
             if feature_delivery(manifest) else "Scope approval must classify UI as required/not_applicable and bind every required state to Android frame evidence and acceptance ids"),
        )
    approval = parity.get("scope_approval", {})
    parity_ok = parity_ok and approval.get("status") == "approved" and nonempty(approval.get("basis"))
    scenario_issues = contract("execution").validate_scenarios(parity, evidence, manifest)
    approval_issues = contract("review").validate_scope_approval(evidence, parity, manifest)
    parity_ok = parity_ok and not scenario_issues and not approval_issues
    if evidence_ok or approval.get("status") == "approved":
        for code, message in [*scenario_issues, *approval_issues]:
            add_issue(blockers, code, message)
    if evidence_ok and parity_ok:
        phase_index = 3
    elif evidence_ok:
        next_actions.append("Resolve conflicts, complete the parity matrix, and record scope approval")

    ui_review_marker = manifest.get("gate_versions", {}).get("ui_review")
    ui_review_gate_enabled = not legacy_schema_run
    ui_review = parity.get("ui_review")
    if ui_review_gate_enabled:
        ui_review_ok, ui_review_issues = validate_ui_review(
            ui_review,
            manifest["harmony"]["root"],
            str(run_dir),
            ui_review_scope_sha256(evidence, parity),
            schema_version,
            manifest["android"]["root"],
            {
                str(item.get("id")): item
                for item in evidence.get("items", [])
                if isinstance(item, dict) and nonempty(item.get("id"))
            },
            excluded_run_dir,
            parity.get("ui_scope", {}),
        )
        expected_ui_marker = 2 if schema_version >= 3 else 1
        if ui_review_marker != expected_ui_marker:
            ui_review_ok = False
            ui_review_issues.append((
                "ui_review_gate_marker_invalid",
                "UI review record exists but manifest.gate_versions.ui_review is missing or invalid",
            ))
    else:
        ui_review_ok = True
        ui_review_issues = []
        add_issue(
            warnings,
            "legacy_ui_review_not_enforced",
            "Legacy run predates the UI review gate; resume is allowed but human visual approval is untracked",
        )
    if ui_review_gate_enabled and phase_index >= 3 and not ui_review_ok:
        for code, message in ui_review_issues:
            target = warnings if code == "ui_review_pending" else blockers
            add_issue(target, code, message)
        next_actions.append("Generate UI Layout Spec and visual prototype, then record explicit human review")
    if phase_index >= 3 and ui_review_ok:
        phase_index = 4

    post_visual_marker_ok = True
    visual_policy_marker_ok = True
    change_scope_marker_ok = True
    interaction_marker_ok = True
    execution_discipline_marker_ok = True
    delivery_marker_ok = True
    if schema_version >= 3:
        markers = manifest.get("gate_versions", {})
        post_visual_marker_ok = markers.get("post_implementation_visual") == 1
        visual_policy_marker_ok = (
            markers.get("visual_comparison_policy") == VISUAL_POLICY_VERSION
        )
        change_scope_marker_ok = markers.get("change_scope") == 1
        interaction_marker_ok = markers.get("interaction_contract") == 1
        execution_discipline_marker_ok = markers.get("execution_discipline") == 1
        delivery_marker_ok = markers.get("delivery") == 1
        if not post_visual_marker_ok:
            add_issue(
                blockers,
                "post_visual_gate_marker_invalid",
                "manifest.gate_versions.post_implementation_visual is missing or invalid",
            )
        if not delivery_marker_ok:
            add_issue(
                blockers,
                "delivery_gate_marker_invalid",
                "manifest.gate_versions.delivery is missing or invalid",
            )
        if not visual_policy_marker_ok:
            add_issue(
                blockers,
                "visual_comparison_policy_marker_invalid",
                "manifest.gate_versions.visual_comparison_policy is missing or invalid",
            )
        if not change_scope_marker_ok:
            add_issue(
                blockers,
                "change_scope_gate_marker_invalid",
                "manifest.gate_versions.change_scope is missing or invalid",
            )
        if not interaction_marker_ok:
            add_issue(
                blockers,
                "interaction_contract_gate_marker_invalid",
                "manifest.gate_versions.interaction_contract is missing or invalid",
            )
        if not execution_discipline_marker_ok:
            add_issue(
                blockers,
                "execution_discipline_gate_marker_invalid",
                "manifest.gate_versions.execution_discipline is missing or invalid",
            )
        if not all((change_scope_marker_ok, interaction_marker_ok, execution_discipline_marker_ok)):
            phase_index = min(phase_index, PHASES.index("scope_approved"))
            next_actions.insert(0,
                "Reconcile this older run with capabilities.gate_versions: complete strict execution, "
                "Android behavior/interaction, and change-scope contracts through existing explicit "
                "upgrade commands under their receipt preconditions; never synthesize approval, "
                "copy gate markers, or rewrite stale build receipt hashes"
            )

    parity_ids = IDs(parity_items)
    actionable = {item["id"] for item in parity_items if item.get("strategy") != "defer" and item.get("id")}
    changes = traceability.get("changes", [])
    if not isinstance(changes, list):
        changes = []
    change_id_values = [
        str(change.get("id"))
        for change in changes
        if isinstance(change, dict) and nonempty(change.get("id"))
    ]
    change_ids_unique = (
        len(change_id_values) == len(changes)
        and len(change_id_values) == len(set(change_id_values))
    )
    if not change_ids_unique and changes:
        add_issue(
            blockers,
            "duplicate_or_missing_change_id",
            "Every traceability change needs one globally unique id",
        )
    implemented_ids: set[str] = set()
    changed_harmony_paths = (
        harmony_changed_paths(
            manifest["harmony"]["root"],
            manifest.get("comparison_base_commit", manifest["harmony"].get("head", "")),
            excluded_run_dir,
        )
        if schema_version >= 3
        else set()
    )
    recorded_change_paths: set[Path] = set()
    for change in changes:
        change_files = change.get("files", []) if isinstance(change, dict) else []
        change_paths_valid = isinstance(change_files, list) and bool(change_files)
        if change_paths_valid and schema_version >= 3:
            for change_file in change_files:
                valid, _ = validate_harmony_locator_record(
                    change_file,
                    manifest["harmony"]["root"],
                    excluded_run_dir,
                )
                kind = change_file.get("kind") if isinstance(change_file, dict) else None
                if valid:
                    try:
                        recorded_change_paths.add(
                            Path(str(change_file["path"])).expanduser().resolve(strict=False)
                        )
                    except (KeyError, OSError):
                        valid = False
                if kind == "modified":
                    try:
                        valid = valid and (
                            Path(str(change_file["path"])).expanduser().resolve(strict=True)
                            in changed_harmony_paths
                        )
                    except (KeyError, FileNotFoundError, OSError):
                        valid = False
                elif kind == "preexisting_reuse":
                    valid = valid and nonempty(change_file.get("basis"))
                else:
                    valid = False
                change_paths_valid = change_paths_valid and valid
        elif change_paths_valid:
            change_paths_valid = all(nonempty(str(value)) for value in change_files)
        if isinstance(change, dict) and not change_paths_valid:
            add_issue(
                blockers,
                "traceability_change_file_invalid",
                f"Change {change.get('id')} needs hashed path#symbol records marked modified or justified preexisting_reuse",
            )
        if (
            isinstance(change, dict)
            and change.get("status") == "implemented"
            and change_paths_valid
            and isinstance(change.get("parity_ids"), list)
            and bool(change.get("parity_ids"))
            and set(change.get("parity_ids", [])) <= parity_ids
        ):
            implemented_ids.update(set(change.get("parity_ids", [])) & parity_ids)

    change_scope_ok = True
    if schema_version >= 3:
        change_scope = traceability.get("change_scope", {})
        exclusions = change_scope.get("excluded_paths", []) if isinstance(change_scope, dict) else []
        excluded_paths: set[Path] = set()
        exclusions_ok = isinstance(exclusions, list)
        if exclusions_ok:
            for exclusion in exclusions:
                if not isinstance(exclusion, dict):
                    exclusions_ok = False
                    continue
                raw_path = Path(str(exclusion.get("path", ""))).expanduser()
                root_path = Path(manifest["harmony"]["root"]).expanduser().resolve(strict=True)
                resolved_path = (
                    git_entry_path(raw_path)
                    if raw_path.is_absolute()
                    else git_entry_path(root_path / raw_path)
                )
                valid_exclusion = all((
                    nonempty(str(exclusion.get("path", ""))),
                    nonempty(exclusion.get("basis")),
                    exclusion.get("reviewer_kind") == "human",
                    nonempty(exclusion.get("approval_reference")),
                    resolved_path in changed_harmony_paths,
                    resolved_path == root_path or root_path in resolved_path.parents,
                ))
                exclusions_ok = exclusions_ok and valid_exclusion
                if valid_exclusion:
                    excluded_paths.add(resolved_path)
        unaccounted_paths = changed_harmony_paths - recorded_change_paths - excluded_paths
        stale_exclusions = excluded_paths - changed_harmony_paths
        max_changed_files = manifest.get("execution_policy", {}).get(
            "max_changed_files", DEFAULT_MAX_CHANGED_FILES
        )
        change_limit_ok = (
            type(max_changed_files) is int
            and 1 <= max_changed_files <= 10000
        )
        if change_limit_ok and len(changed_harmony_paths) > max_changed_files:
            approval = change_scope.get("large_change_approval") if isinstance(change_scope, dict) else None
            approval_evidence_ok, _ = validate_file_record(
                approval.get("approval_evidence") if isinstance(approval, dict) else None,
                manifest["harmony"]["root"],
                excluded_run_dir,
                excluded_run_dir,
            )
            change_limit_ok = bool(
                isinstance(approval, dict)
                and approval.get("reviewer_kind") == "human"
                and nonempty(approval.get("reviewer"))
                and nonempty(approval.get("basis"))
                and nonempty(approval.get("approval_reference"))
                and approval_evidence_ok
            )
            if not change_limit_ok:
                add_issue(
                    blockers,
                    "large_change_requires_approval",
                    f"{len(changed_harmony_paths)} changed files exceed the strict limit of {max_changed_files}; split the migration or bind explicit human approval",
                )
        change_scope_ok = all((
            isinstance(change_scope, dict),
            exclusions_ok,
            not unaccounted_paths,
            not stale_exclusions,
            change_limit_ok,
        ))
        if unaccounted_paths:
            preview = sorted(str(path) for path in unaccounted_paths)[:12]
            add_issue(
                blockers,
                "unaccounted_harmony_changes",
                "Every changed file must map to a parity change or a human-approved exclusion; first unaccounted paths: "
                + ", ".join(preview),
            )
        if not exclusions_ok or stale_exclusions:
            add_issue(
                blockers,
                "change_scope_exclusion_invalid",
                "Every excluded changed path needs a current path, concrete basis, human reviewer, and approval reference",
            )
    if ui_review_gate_enabled and phase_index >= 3 and not ui_review_ok and implemented_ids:
        add_issue(
            blockers,
            "ui_review_bypassed",
            "Implementation was recorded before the required human UI review passed",
        )
    implemented_ok = (
        phase_index >= 4
        and ui_review_ok
        and change_ids_unique
        and change_scope_ok
        and bool(actionable)
        and actionable <= implemented_ids
    )
    if manifest.get("mode") == "analysis":
        implemented_ok = False
    if implemented_ok:
        phase_index = 5
    elif phase_index >= 4 and manifest.get("mode") != "analysis":
        next_actions.append("Map every non-deferred parity item to an implemented change")

    reachability_values = traceability.get("reachability", [])
    if not isinstance(reachability_values, list):
        reachability_values = []
    reachability_ids = [
        str(item.get("parity_id"))
        for item in reachability_values
        if isinstance(item, dict) and nonempty(item.get("parity_id"))
    ]
    reachability = {
        str(item.get("parity_id")): item
        for item in reachability_values
        if isinstance(item, dict) and nonempty(item.get("parity_id"))
    }
    reachability_ok = implemented_ok
    if (
        len(reachability_ids) != len(reachability_values)
        or len(reachability_ids) != len(set(reachability_ids))
        or set(reachability_ids) != actionable
    ):
        reachability_ok = False
        if reachability_values:
            add_issue(
                blockers,
                "reachability_contract",
                "Reachability records must cover every actionable parity id exactly once",
            )
    required_stages = ("entry", "condition", "data_or_message", "coordinator", "final_action", "feedback", "cleanup")
    for parity_id in actionable:
        item = reachability.get(parity_id, {})
        reachability_ok = reachability_ok and item.get("status") == "passed"
        reachability_ok = reachability_ok and all(nonempty(item.get(stage)) for stage in required_stages)
        proof = item.get("proof", {})
        if schema_version >= 3:
            proof_valid = isinstance(proof, dict) and set(proof) == set(required_stages)
            for stage in required_stages:
                valid, _ = validate_harmony_locator_record(
                    proof.get(stage) if isinstance(proof, dict) else None,
                    manifest["harmony"]["root"],
                    excluded_run_dir,
                    require_code=True,
                )
                proof_valid = proof_valid and valid
        else:
            proof_valid = bool(proof)
        reachability_ok = reachability_ok and proof_valid
    audit = traceability.get("skeleton_audit", {})
    reachability_ok = reachability_ok and audit.get("status") == "passed"
    reachability_ok = reachability_ok and not any(
        audit.get(key) for key in ("zero_callers", "zero_consumers", "write_only_fields")
    )
    if reachability_ok:
        phase_index = 6
    elif implemented_ok:
        next_actions.append("Complete reachability proof and clear zero-caller/zero-consumer/write-only findings")

    static = verification.get("static", {})
    build = verification.get("build", {})
    if schema_version >= 3:
        static_evidence_valid, static_evidence_message = validate_file_record(
            static.get("evidence") if isinstance(static, dict) else None,
            manifest["harmony"]["root"],
            excluded_run_dir,
            excluded_run_dir,
        )
        static_checks = static.get("checks", []) if isinstance(static, dict) else []
        required_static_checks = {"reachability", "negative conclusions"}
        if ui_scope_status == "required":
            required_static_checks.add("ui interaction boundaries")
        static_ok = all((
            isinstance(static, dict),
            static.get("status") == "passed",
            isinstance(static_checks, list),
            bool(static_checks),
            len(static_checks) == len(set(static_checks)),
            required_static_checks <= set(static_checks),
            static_evidence_valid,
            snapshot_matches(static.get("source_snapshot"), current["harmony"]),
        ))
        if static.get("status") in {"passed", "failed"} and not static_ok:
            add_issue(
                delivery_blockers,
                "static_receipt_invalid",
                static_evidence_message or "Static receipt needs required checks and current source snapshot",
            )
    else:
        static_ok = all((
            static.get("status") == "passed",
            bool(static.get("checks")),
            nonempty(static.get("evidence")),
        ))
    build_receipt_valid, build_issues = validate_build_receipt(
        build,
        current["harmony"],
        manifest["harmony"]["root"],
        excluded_run_dir,
        schema_version,
    )
    build_ok = all((
        reachability_ok,
        static_ok,
        build_receipt_valid,
    ))
    if build_ok:
        phase_index = 7
    elif reachability_ok:
        next_actions.append("Run the exact target build and bind its evidence to the current Harmony snapshot")
    if not build_ok and build.get("status") in {"passed", "failed"}:
        for code, message in build_issues:
            add_issue(delivery_blockers, code, message)

    required_acceptance_ids = {
        str(acceptance_id)
        for item in parity_items
        if item.get("strategy") != "defer"
        for acceptance_id in item.get("acceptance_ids", [])
        if nonempty(str(acceptance_id))
    }
    device = verification.get("device", {})
    required_device_acceptance_ids = {
        str(ref) for scenario in parity.get("scenarios", []) if isinstance(scenario, dict)
        and scenario.get("required_execution_kind") == "device_observed"
        for ref in scenario.get("acceptance_ids", []) if nonempty(ref)
    }
    if not required_device_acceptance_ids:
        # Contract-only features still need a real device smoke receipt; an
        # empty required set must not make that receipt impossible to validate.
        required_device_acceptance_ids = set(required_acceptance_ids)
    device_valid, device_issues = validate_device_receipt(
        device,
        build,
        required_device_acceptance_ids,
        current["harmony"],
        manifest["harmony"]["root"],
        str(run_dir),
        excluded_run_dir,
        schema_version,
    )
    if device.get("status") == "passed":
        typed_issues = validate_typed_cases(device, parity, manifest, build, current["harmony"], "device")
        device_issues.extend(typed_issues)
        if typed_issues:
            device_issues.append(("device_execution_invalid", "Device evidence does not satisfy the current atomic scenario contracts"))
        device_valid = device_valid and not device_issues
    device_ok = build_ok and device_valid
    if device_ok:
        phase_index = 8
    elif build_ok:
        next_actions.append("Run required device smoke cases with the exact build artifact and persistent evidence")
    if not device_ok and device.get("status") in {"failed", "blocked_no_device", "passed"}:
        for code, message in device_issues:
            add_issue(delivery_blockers, code, message)

    visual = verification.get("visual", {})
    visual_valid, visual_issues = validate_visual_receipt(
        visual,
        ui_review if isinstance(ui_review, dict) else {},
        current["harmony"],
        manifest["harmony"]["root"],
        str(run_dir),
        excluded_run_dir,
        build,
        device,
        schema_version,
        manifest=manifest, verification=verification, ui_scope=parity.get("ui_scope", {}),
    )
    visual_ok = (
        build_ok
        and post_visual_marker_ok
        and visual_policy_marker_ok
        and visual_valid
    )
    if visual_ok and device_ok:
        phase_index = 9
    elif build_ok and not visual_ok:
        compared = {item.get("id") for item in visual.get("states", []) if isinstance(item, dict)
                    and isinstance(item.get("automatic_check"), dict) and item["automatic_check"].get("evidence")}
        missing_comparisons = set(ui_review.get("required_states", [])) - compared
        if missing_comparisons:
            next_actions.append("Compute only missing visual reports from registered current captures: " + ", ".join(sorted(missing_comparisons)))
        else:
            next_actions.append("Review retained reports and record existing human decisions; use accepted_with_differences only for explicitly accepted differences. Repair real UI defects or stale evidence without replaying unaffected device cases")
    if not visual_ok and visual.get("status") in {
        "failed", "blocked_no_device", "passed", "not_applicable"
    }:
        for code, message in visual_issues:
            add_issue(delivery_blockers, code, message)

    functional = verification.get("functional", verification.get("parity", {}))
    functional_valid, functional_issues = validate_functional_receipt(
        functional,
        required_acceptance_ids,
        build,
        device,
        current["harmony"],
        manifest["harmony"]["root"],
        str(run_dir),
        excluded_run_dir,
        schema_version,
        scenarios=parity.get("scenarios", []),
    )
    if functional.get("status") == "passed":
        typed_issues = validate_typed_cases(functional, parity, manifest, build, current["harmony"], "functional")
        independent_issues = contract("execution").validate_independent_review(verification, parity, manifest, current["harmony"])
        functional_issues.extend([*typed_issues, *independent_issues])
        if typed_issues or independent_issues:
            functional_issues.append(("functional_execution_invalid", "Functional executions or independent review are missing, stale, or incomplete"))
        functional_valid = functional_valid and not functional_issues
    functional_ok = visual_ok and functional_valid
    if functional_ok:
        phase_index = 10
    elif visual_ok:
        next_actions.append("Execute every required acceptance case, including failure and re-entry paths")
    if not functional_ok and functional.get("status") in {"failed", "blocked_no_device", "passed"}:
        for code, message in functional_issues:
            add_issue(delivery_blockers, code, message)

    expected_delivery_facts = delivery_facts_sha256(
        manifest, evidence, parity, traceability, verification
    )
    delivery = verification.get("delivery", {})
    documents_valid, document_issues = validate_delivery_receipt(
        delivery,
        expected_delivery_facts,
        current["harmony"],
        manifest["harmony"]["root"],
        str(run_dir),
        excluded_run_dir,
        manifest.get("feature_id", ""),
        required_acceptance_ids,
        verification,
        manifest,
        parity_items,
        traceability,
    )
    if delivery.get("documents") or delivery.get("prepared_at"):
        for code, message in document_issues:
            add_issue(delivery_blockers, code, message)
    delivery_ok = all((
        schema_version >= 3,
        quality_current,
        functional_ok,
        delivery_marker_ok,
        documents_valid,
        not blockers,
        not delivery_blockers,
    ))
    if delivery_ok:
        phase_index = 11
    elif functional_ok:
        next_actions.append("Refresh and register exactly four core migration documents, then run finalize")

    ui_status = ui_review.get("status") if isinstance(ui_review, dict) else None
    static_status = static.get("status")
    build_status = build.get("status")
    failed_gate_present = any((
        ui_status in FAILED_STATUSES,
        ui_status in {"approved", "not_applicable"} and not ui_review_ok,
        bool(implemented_ids) and not ui_review_ok,
        static_status in FAILED_STATUSES,
        build_status in FAILED_STATUSES,
        build_status == "passed" and not build_ok,
        device.get("status") == "passed" and not device_ok,
        visual.get("status") in {"passed", "not_applicable"} and not visual_ok,
        functional.get("status") == "passed" and not functional_ok,
        bool(delivery.get("documents") or delivery.get("prepared_at")) and not documents_valid,
    ))
    if failed_gate_present:
        add_issue(
            delivery_blockers,
            "gate_needs_rework",
            "A rejected, failed, stale, or invalid claimed gate receipt must be corrected before delivery",
        )

    phase = PHASES[phase_index]
    if device.get("status") == "blocked_no_device" or visual.get("status") == "blocked_no_device":
        disposition = "blocked_no_device"
    elif failed_gate_present or any(
        status in FAILED_STATUSES
        for status in (device.get("status"), visual.get("status"), functional.get("status"))
    ):
        disposition = "needs_rework"
    elif phase == "delivery_ready":
        disposition = "delivery_ready"
    else:
        disposition = "in_progress"
    gates = {
        "scope_approved": phase_index >= 3,
        "ui_prototype_approved": ui_review_ok and phase_index >= 4,
        "implemented": implemented_ok,
        "wired": reachability_ok,
        "build_passed": build_ok,
        "device_smoke_passed": device_ok,
        "visual_parity_passed": visual_ok,
        "functional_parity_passed": functional_ok,
        "four_documents_fresh": documents_valid,
        "no_open_blocker": not blockers and not delivery_blockers,
        "delivery_ready": delivery_ok,
    }
    recovery_snapshots = json.loads(json.dumps(current))
    previous_build = verification.get("build", {}).get("source_snapshot")
    if isinstance(previous_build, dict) and previous_build.get("root") == current["harmony"].get("root"):
        if snapshot_matches(previous_build, current["harmony"]):
            recovery_snapshots["harmony"]["changed_files"] = []
        elif previous_build.get("worktree_dirty") is False and nonempty(previous_build.get("head")):
            try:
                root = Path(manifest["harmony"]["root"])
                recovery_snapshots["harmony"]["changed_files"] = sorted(
                    str(path.relative_to(root)) for path in harmony_changed_paths(
                        str(root), previous_build["head"], excluded_run_dir
                    )
                )
            except (HarnessError, ValueError, OSError):
                pass  # Missing/ambiguous history keeps impact unknown and conservative.
    recovery = contract("review").recovery_plan(
        manifest, evidence, parity, traceability, verification, recovery_snapshots,
        [*blockers, *delivery_blockers], gate_state=gates,
    )
    action = recovery.get("continuation", {}).get("next_action")
    # Publish case-level work through ordinary status/resume, without a host callback.
    # Earlier gates and visual-specific guidance keep their existing next text.
    if action and action["action"] in {
            "execute_required_scenarios", "record_functional_from_current_device_evidence",
            "diagnose_failed_scenarios", "prepare_or_repair_fixtures", "repair_scenario_dependencies",
            "restore_device_environment"}:
        next_actions = [action["action"] + ": " + ", ".join(action.get("scenario_ids", []))]
    if feature_delivery(manifest):
        recovery["verified_against"] = "approved_requirement_scope"
        recovery["input_revision"] = manifest.get("delivery_input", {}).get("revision")
        if delivery_input_issues:
            next_actions = ["固定本次需求、设计与 MR 来源，并通过 record-context --section delivery-input 登记"]
        elif delivery_scope_issues:
            next_actions = ["完成三方覆盖与前置能力处置，纳入原范围审核"]
        elif phase_index == 3 and not ui_review_ok:
            next_actions = ["审查布局规格与锁定设计/Android 基准；原型按需补充，再登记 review-ui"]
    fx = fxwiki_api()
    if isinstance(fxwiki_ci, dict):
        fx_status = fxwiki_ci.get("binding_status")
        wiki_root_value = fxwiki_ci.get("wiki_root")
        package_value = fxwiki_ci.get("package_relpath")
        if fx_status == fx.BINDING_MISSING:
            discovered = fx.discover_wiki_root(
                Path(str(manifest.get("harmony", {}).get("root") or ".")),
            )
            if discovered or wiki_root_value:
                add_issue(
                    warnings,
                    "fxwiki_unbound",
                    "fxwiki is present but this run is not bound; do not publish code_map until start binds capability and package_relpath",
                )
        elif fx_status == fx.BINDING_CATALOG_MISSING:
            add_issue(
                warnings,
                "fxwiki_catalog_missing",
                "fxwiki catalog.json is missing; treat the package as unverified and do not assume a new capability is unique",
            )
        elif (
            fx_status in {fx.BINDING_BOUND, fx.BINDING_NEW}
            and wiki_root_value
            and package_value
        ):
            missing = fx.greenfield_missing_files(Path(str(wiki_root_value)), str(package_value))
            if "code_map_android" in missing or (fx_status == fx.BINDING_NEW and missing):
                add_issue(
                    warnings,
                    "fxwiki_greenfield_incomplete",
                    "Catalog has no reusable Android code_map or package files are missing; "
                    "publish must create the full feature package and both live_android.md and live_harmony.md",
                )
    return GateResult(
        phase=phase,
        claim_level=({"ui_prototype_approved": "UI 基线已确认或不适用",
                      "functional_parity_passed": "本次需求及前置能力验证通过",
                      "delivery_ready": "本次需求交付就绪"}.get(phase, CLAIM_LEVEL[phase])
                     if feature_delivery(manifest) else CLAIM_LEVEL[phase]),
        blockers=blockers,
        delivery_blockers=delivery_blockers,
        warnings=warnings,
        next_actions=next_actions[:1],
        snapshots=current,
        disposition=disposition,
        gates=gates,
        review_package=contract("review").render_review_package(evidence, parity, manifest)
        + (contract("delivery").review_summary(manifest, parity) if feature_delivery(manifest) else ""),
        recovery=recovery,
        schema_version=schema_version,
    )


def print_result(result: GateResult, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
        return
    print(f"phase: {result.phase}")
    print(f"claim ceiling: {result.claim_level}")
    print(f"workflow status: {result.disposition}")
    if result.blockers:
        print("blockers:")
        for item in result.blockers:
            print(f"- {item['code']}: {item['message']}")
    if result.delivery_blockers:
        print("delivery blockers:")
        for item in result.delivery_blockers:
            print(f"- {item['code']}: {item['message']}")
    if result.warnings:
        print("warnings:")
        for item in result.warnings:
            print(f"- {item['code']}: {item['message']}")
    if result.next_actions:
        print(f"next: {result.next_actions[0]}")
    if result.review_package:
        print("\n" + result.review_package)
    if result.recovery:
        print("\nRecovery / retest plan:")
        print(json.dumps(result.recovery, ensure_ascii=False, indent=2))


def default_minimum(run_dir: str) -> str:
    manifest = read_json(Path(run_dir).expanduser().resolve(strict=False) / ARTIFACTS["manifest"])
    return "scope_approved" if manifest.get("mode") == "analysis" else "delivery_ready"


def status_run(args: argparse.Namespace) -> int:
    if getattr(args, "quick", False):
        print(json.dumps(contract("runtime").quick_status(args.run_dir, ARTIFACTS, engine_fingerprint()),
                         ensure_ascii=False, indent=2))
    else:
        print_result(evaluate(args.run_dir), args.json)
    return 0


def verify_run(args: argparse.Namespace) -> int:
    result = evaluate(args.run_dir)
    minimum = args.minimum or default_minimum(args.run_dir)
    manifest = read_json(Path(args.run_dir) / ARTIFACTS["manifest"])
    if feature_delivery(manifest) and minimum == "android_equivalent":
        raise HarnessError("同期需求仅验证已审需求范围，请使用 functional_parity_passed 或 delivery_ready")
    minimum = PHASE_ALIASES.get(minimum, minimum)
    if minimum not in PHASES:
        raise HarnessError(f"Unknown minimum phase: {minimum}")
    payload = result.as_dict()
    contract("runtime").checkpoint(args.run_dir, ARTIFACTS, engine_fingerprint(), payload)
    payload["minimum_required"] = minimum
    delivery_required = minimum == "delivery_ready"
    payload["verified"] = (
        not result.blockers
        and (not delivery_required or not result.delivery_blockers)
        and PHASES.index(result.phase) >= PHASES.index(minimum)
    )
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print_result(result, False)
        print(f"minimum required: {minimum}")
        print(f"verified: {'yes' if payload['verified'] else 'no'}")
    return 0 if payload["verified"] else 2


def parse_state_paths(values: list[str], label: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in values:
        if "=" in value:
            state_id, path = value.split("=", 1)
        else:
            path = value
            state_id = Path(value).stem
        state_id = state_id.strip()
        path = path.strip()
        if not state_id or not path or state_id in result:
            raise HarnessError(f"{label} values need unique STATE_ID=PATH entries")
        result[state_id] = path
    return result


def parse_role_evidence(values: list[str]) -> dict[str, list[str]]:
    linked: dict[str, list[str]] = {}
    for value in values:
        if "=" not in value:
            raise HarnessError("--android-source-evidence needs ROLE=EVIDENCE_ID[,EVIDENCE_ID]")
        role, ids_value = value.split("=", 1)
        role = role.strip()
        evidence_ids = [item.strip() for item in ids_value.split(",") if item.strip()]
        if (
            role not in UI_SOURCE_ROLES
            or role in linked
            or not evidence_ids
            or len(evidence_ids) != len(set(evidence_ids))
        ):
            raise HarnessError(
                "--android-source-evidence roles must be unique and link non-empty evidence ids"
            )
        linked[role] = evidence_ids
    if set(linked) != UI_SOURCE_ROLES:
        raise HarnessError(
            "Every Android render-chain role must link to evidence-ledger ids"
        )
    return linked


def parse_android_sources(
    values: list[str],
    evidence_values: list[str],
    android_root: str,
    valid_evidence_ids: set[str],
) -> list[dict[str, Any]]:
    sources: dict[str, str] = {}
    for value in values:
        if "=" not in value:
            raise HarnessError("--android-source needs ROLE=LOCATOR")
        role, locator = value.split("=", 1)
        role = role.strip()
        locator = locator.strip()
        if role not in UI_SOURCE_ROLES or not locator or role in sources:
            raise HarnessError(
                "--android-source roles must be unique controller/layout/renderer/"
                "resources_drawable/resources_values"
            )
        sources[role] = locator
    if set(sources) != UI_SOURCE_ROLES:
        raise HarnessError(
            "Approved UI review must trace controller, layout, renderer, drawable, and values resources"
        )
    linked = parse_role_evidence(evidence_values)
    unknown = {
        evidence_id
        for role_ids in linked.values()
        for evidence_id in role_ids
        if evidence_id not in valid_evidence_ids
    }
    if unknown:
        raise HarnessError(
            f"Android render-chain evidence ids are absent from evidence-ledger: {sorted(unknown)}"
        )
    return [
        android_source_record(
            role,
            sources[role],
            linked[role],
            android_root,
        )
        for role in sorted(sources)
    ]


def recover_ui_review_outcome(args, run_dir, operation_id, payload_sha256):
    """Reconcile a persisted UI decision, never replay the approval mutation."""
    manifest = read_json(run_dir / ARTIFACTS["manifest"])
    evidence = read_json(run_dir / ARTIFACTS["evidence"])
    parity = read_json(run_dir / ARTIFACTS["parity"])
    review = parity.get("ui_review", {})
    if feature_delivery(manifest) or args.decision not in {"approved", "not_applicable"}:
        return None
    if any(review.get(key) != value for key, value in {
        "status": args.decision, "reviewer_kind": "human", "reviewer": args.reviewer,
        "basis": args.basis, "approval_reference": args.approval_reference,
    }.items()):
        raise HarnessError("Interrupted UI decision does not match the original human approval")
    root = manifest.get("artifact_root", str(run_dir))
    approval = case_artifact_record("human_approval_evidence", args.approval_evidence, manifest["harmony"]["root"], root)
    if approval != review.get("approval_evidence"):
        raise HarnessError("Interrupted UI approval evidence changed")
    if args.decision == "approved":
        expected = [review_artifact_record(role, value, manifest["harmony"]["root"], str(run_dir), artifact_root=root)
                    for role, value in [("layout_spec", args.layout_spec), ("visual_regions", args.visual_regions)]]
        for role, values in [("prototype", args.prototype), ("prototype_render", args.prototype_render), ("android_baseline", args.baseline)]:
            expected.extend(review_artifact_record(role, value, manifest["harmony"]["root"], str(run_dir), state_id=state, artifact_root=root)
                            for state, value in parse_state_paths(values, role).items())
        key = lambda item: (item["role"], item.get("state_id", ""))
        if sorted(expected, key=key) != sorted(review.get("artifacts", []), key=key):
            raise HarnessError("Interrupted UI artifacts differ from the original request")
        sources = parse_android_sources(args.android_source, args.android_source_evidence,
                                        manifest["android"]["root"], IDs(evidence.get("items", [])))
        if sources != review.get("android_sources"):
            raise HarnessError("Interrupted UI source evidence differs from the original request")
    valid, issues = validate_ui_review(review, manifest["harmony"]["root"], str(run_dir),
        ui_review_scope_sha256(evidence, parity), manifest["schema_version"], manifest["android"]["root"],
        {item["id"]: item for item in evidence.get("items", [])}, root, parity.get("ui_scope"))
    if not valid:
        raise HarnessError("Interrupted UI receipt is invalid: " + "; ".join(message for _, message in issues))
    result = evaluate_operation(run_dir, operation_id)
    if result.phase != "ui_prototype_approved" or result.blockers:
        raise HarnessError("Interrupted UI recovery requires unchanged scope and pre-implementation state")
    output = json.dumps({"status": "reconciled_ui_receipt", "approval_reference": args.approval_reference,
                         "phase": result.phase}, ensure_ascii=False) + "\n"
    contract("runtime").save_outcome(run_dir, operation_id, "review-ui", payload_sha256,
                                     ARTIFACTS, engine_fingerprint(), output, 0)
    return {"exit_code": 0}


def review_ui_run(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser().resolve(strict=False)
    manifest = read_json(run_dir / ARTIFACTS["manifest"])
    evidence = read_json(run_dir / ARTIFACTS["evidence"])
    parity = read_json(run_dir / ARTIFACTS["parity"])
    traceability = read_json(run_dir / ARTIFACTS["traceability"])
    verification = read_json(run_dir / ARTIFACTS["verification"])
    if not all((nonempty(args.reviewer), nonempty(args.basis))):
        raise HarnessError("UI review needs a non-empty human reviewer and basis")
    if not all((
        nonempty(getattr(args, "approval_reference", None)),
        nonempty(getattr(args, "approval_evidence", None)),
    )):
        raise HarnessError(
            "UI review needs --approval-reference and persistent --approval-evidence from the human decision"
        )
    artifact_root = manifest.get("artifact_root", str(run_dir))
    approval_evidence = case_artifact_record(
        "human_approval_evidence",
        args.approval_evidence,
        manifest["harmony"]["root"],
        artifact_root,
    )
    downstream_recorded = any((
        bool(traceability.get("changes")),
        bool(traceability.get("reachability")),
        traceability.get("skeleton_audit", {}).get("status") not in {None, "pending"},
        verification.get("static", {}).get("status") not in {None, "pending"},
        verification.get("build", {}).get("status") not in {None, "pending"},
        verification.get("device", {}).get("status") not in {None, "not_run"},
        verification.get("functional", verification.get("parity", {})).get("status")
        not in {None, "not_run"},
        bool(verification.get("delivery", {}).get("documents")),
    ))
    if downstream_recorded:
        raise HarnessError(
            "UI approval cannot be created or replaced after implementation or validation was recorded; "
            "start a fresh scoped run or explicitly invalidate all downstream work first"
        )
    current = evaluate(str(run_dir))
    if not snapshot_matches(manifest.get("harmony"), current.snapshots.get("harmony", {})):
        raise HarnessError(
            "Harmony source changed after Harness start and before UI approval; "
            "re-baseline the run before approval so pre-approval ArkUI edits cannot be retroactively accepted"
        )
    if PHASES.index(current.phase) < PHASES.index("scope_approved"):
        raise HarnessError("UI review requires resolved evidence and an approved migration scope")
    if any(item.get("code") == "ui_review_bypassed" for item in current.blockers):
        raise HarnessError("UI review cannot retroactively approve implementation recorded before the gate")
    artifact_versions = {
        artifact.get("schema_version")
        for artifact in (manifest, evidence, parity, traceability, verification)
        if isinstance(artifact, dict)
    }
    recoverable_schema_upgrade = (
        artifact_versions <= READABLE_SCHEMA_VERSIONS
        and len(artifact_versions) > 1
    )
    non_review_blockers = [
        item for item in current.blockers
        if not str(item.get("code", "")).startswith("ui_review_")
        and not (
            recoverable_schema_upgrade
            and item.get("code") == "schema_version_mismatch"
        )
    ]
    if non_review_blockers:
        raise HarnessError("Resolve non-UI migration blockers before recording UI review")
    decision = args.decision
    delivery_review = None
    if decision == "approved" and feature_delivery(manifest):
        try:
            delivery_review = contract("delivery").prepare_ui(args, manifest, parity, delivery_api())
            issues = contract("delivery").validate_ui(delivery_review, parity["ui_scope"],
                manifest["harmony"]["root"], artifact_root, delivery_api())
            if issues:
                raise ValueError("; ".join(message for _, message in issues))
        except ValueError as exc:
            raise HarnessError(str(exc)) from exc
        artifacts = delivery_review["artifacts"]
        android_sources = []
        required_states = delivery_review["required_states"]
        visual_regions = delivery_review["visual_regions"]
    elif decision == "approved":
        if (
            not args.layout_spec
            or not args.prototype
            or not args.baseline
            or not getattr(args, "prototype_render", [])
            or not getattr(args, "visual_regions", None)
        ):
            raise HarnessError(
                "Approved UI review requires Layout Spec, baselines, prototypes, prototype renders, and visual regions"
            )
        prototypes = parse_state_paths(args.prototype, "--prototype")
        baselines = parse_state_paths(args.baseline, "--baseline")
        prototype_renders = parse_state_paths(
            args.prototype_render, "--prototype-render"
        )
        if not (set(prototypes) == set(baselines) == set(prototype_renders)):
            raise HarnessError(
                "Every required state needs Android baseline, prototype, and rendered prototype image"
            )
        android_sources = parse_android_sources(
            args.android_source,
            getattr(args, "android_source_evidence", []),
            manifest["android"]["root"],
            IDs(evidence.get("items", [])),
        )
        evidence_item_map = {
            str(item.get("id")): item
            for item in evidence.get("items", [])
            if isinstance(item, dict) and nonempty(item.get("id"))
        }
        for source in android_sources:
            valid, message = validate_android_source_record(
                source, manifest["android"]["root"], evidence_item_map
            )
            if not valid:
                raise HarnessError(
                    f"Android render-chain evidence is invalid for {source.get('role')}: {message}"
                )
        artifacts = [
            review_artifact_record(
                "layout_spec",
                args.layout_spec,
                manifest["harmony"]["root"],
                str(run_dir),
                artifact_root=artifact_root,
            ),
            *[
                review_artifact_record(
                    "prototype",
                    path,
                    manifest["harmony"]["root"],
                    str(run_dir),
                    artifact_root=artifact_root,
                    state_id=state_id,
                )
                for state_id, path in prototypes.items()
            ],
            *[
                review_artifact_record(
                    "prototype_render",
                    path,
                    manifest["harmony"]["root"],
                    str(run_dir),
                    artifact_root=artifact_root,
                    state_id=state_id,
                )
                for state_id, path in prototype_renders.items()
            ],
            *[
                review_artifact_record(
                    "android_baseline",
                    path,
                    manifest["harmony"]["root"],
                    str(run_dir),
                    artifact_root=artifact_root,
                    state_id=state_id,
                )
                for state_id, path in baselines.items()
            ],
            review_artifact_record(
                "visual_regions",
                args.visual_regions,
                manifest["harmony"]["root"],
                str(run_dir),
                artifact_root=artifact_root,
            ),
        ]
        required_states = sorted(prototypes)
        artifact_map = {
            role: approved_ui_state_records({"artifacts": artifacts}, role)
            for role in ("android_baseline", "prototype_render")
        }
        validate_layout_spec(
            Path(artifacts[0]["path"]), required_states, android_sources
        )
        for state_id in required_states:
            validate_prototype_artifact(
                Path(next(
                    item["path"] for item in artifacts
                    if item.get("role") == "prototype" and item.get("state_id") == state_id
                )),
                state_id,
            )
            image_dimensions(Path(artifact_map["android_baseline"][state_id]["path"]))
            image_dimensions(Path(artifact_map["prototype_render"][state_id]["path"]))
        visual_regions = load_visual_regions(
            Path(next(
                item["path"] for item in artifacts if item.get("role") == "visual_regions"
            )),
            required_states,
            artifact_map["android_baseline"],
            artifact_map["prototype_render"],
        )
        expected_state_map = {
            str(item.get("id")): item
            for item in parity.get("ui_scope", {}).get("states", [])
            if isinstance(item, dict) and nonempty(item.get("id"))
        }
        if (
            parity.get("ui_scope", {}).get("status") != "required"
            or set(required_states) != set(expected_state_map)
        ):
            raise HarnessError(
                "Approved prototypes must cover the canonical Android UI state inventory exactly"
            )
        for state_id, expected_state in expected_state_map.items():
            component_issues = contract("visual_provenance").validate_components(
                visual_regions["states"][state_id], expected_state,
                artifact_map["android_baseline"][state_id]["path"],
            )
            if component_issues:
                raise HarnessError("; ".join(message for _, message in component_issues))
            expected_frame = {
                "android_timestamp": expected_state.get("android_timestamp"),
                "account_or_room": expected_state.get("account_or_room"),
                "theme": expected_state.get("theme"),
            }
            if visual_regions["states"][state_id]["frame_metadata"] != expected_frame:
                raise HarnessError(
                    f"Visual frame metadata differs from approved state inventory: {state_id}"
                )
            actual_roi_ids = {
                str(item.get("id"))
                for item in visual_regions["states"][state_id]["required_rois"]
                if isinstance(item, dict) and nonempty(item.get("id"))
            }
            if actual_roi_ids != set(expected_state.get("required_roi_ids", [])):
                raise HarnessError(
                    f"Visual ROIs differ from approved state inventory: {state_id}"
                )
    else:
        if (
            args.layout_spec
            or args.prototype
            or args.baseline
            or args.android_source
            or getattr(args, "android_source_evidence", [])
            or getattr(args, "prototype_render", [])
            or getattr(args, "visual_regions", None)
        ):
            raise HarnessError("Only an approved UI review may bind UI evidence artifacts")
        artifacts = []
        android_sources = []
        required_states = []
        visual_regions = None
        if (
            decision == "not_applicable"
            and parity.get("ui_scope", {}).get("status") != "not_applicable"
        ):
            raise HarnessError(
                "UI review cannot be not_applicable when scope approval requires UI states"
            )
    parity["ui_review"] = {
        "status": decision,
        "reviewer_kind": "human",
        "reviewer": args.reviewer,
        "basis": args.basis,
        "reviewed_at": utc_now(),
        "approval_reference": args.approval_reference,
        "approval_evidence": approval_evidence,
        "scope_sha256": ui_review_scope_sha256(evidence, parity),
        "artifacts": artifacts,
        "android_sources": android_sources,
        "required_states": required_states,
        "visual_regions": visual_regions,
    }
    if delivery_review is not None:
        parity["ui_review"]["baseline_contract_version"] = 1
    verification["visual"] = verification_template()["visual"]
    if feature_delivery(manifest) and decision == "not_applicable":
        verification["visual"].update({"status": "not_applicable", "not_applicable_receipt": {
            key: parity["ui_review"].get(key) for key in ("reviewer_kind", "reviewer", "basis", "reviewed_at", "approval_reference", "approval_evidence")}})
    upgrade_artifacts_to_v3(manifest, evidence, parity, traceability, verification)
    atomic_json_write(run_dir / ARTIFACTS["evidence"], evidence)
    atomic_json_write(run_dir / ARTIFACTS["traceability"], traceability)
    atomic_json_write(run_dir / ARTIFACTS["verification"], verification)
    atomic_json_write(run_dir / ARTIFACTS["parity"], parity)
    atomic_json_write(run_dir / ARTIFACTS["manifest"], manifest)
    print(json.dumps({
        "status": "ui_review_recorded",
        "decision": decision,
        "run_dir": str(run_dir),
        "artifacts": artifacts,
        "next": "Run status to derive the next migration action.",
    }, ensure_ascii=False, indent=2))
    return 0


def run_build_run(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser().resolve(strict=False)
    manifest = read_json(run_dir / ARTIFACTS["manifest"])
    evidence = read_json(run_dir / ARTIFACTS["evidence"])
    parity = read_json(run_dir / ARTIFACTS["parity"])
    traceability = read_json(run_dir / ARTIFACTS["traceability"])
    verification = read_json(run_dir / ARTIFACTS["verification"])
    current = evaluate(str(run_dir))
    if PHASES.index(current.phase) < PHASES.index("wired"):
        raise HarnessError("run-build requires implemented and proven-reachable Harmony code")
    artifact_root = manifest.get("artifact_root", str(run_dir))
    harmony_root = Path(manifest["harmony"]["root"]).expanduser().resolve(strict=True)
    requested_cwd = getattr(args, "cwd", None)
    build_cwd = (
        Path(requested_cwd).expanduser().resolve(strict=True)
        if nonempty(requested_cwd)
        else harmony_root
    )
    if not all((
        build_cwd == harmony_root or harmony_root in build_cwd.parents,
        (build_cwd / "build-profile.json5").is_file(),
        (build_cwd / "hvigorfile.ts").is_file(),
    )):
        raise HarnessError(
            "Build cwd must be the Harmony root or a project directory under it containing build-profile.json5 and hvigorfile.ts"
        )
    argv, tool_records = normalized_hvigor_command(args.command, str(harmony_root))
    cache_value = getattr(args, "build_cache_root", None)
    cache_root = None
    if cache_value:
        raw_cache = Path(cache_value).expanduser()
        if not raw_cache.is_absolute():
            raise HarnessError("Build cache root must be an absolute task-owned directory")
        cache_root = raw_cache.resolve(strict=True)
        if not cache_root.is_dir() or cache_root == harmony_root or cache_root in harmony_root.parents or harmony_root in cache_root.parents:
            raise HarnessError("Build cache root must be separate from the source worktree")
        if any("build-cache-dir" in value for value in argv):
            raise HarnessError("Build cache directory is controlled by --build-cache-root")
        argv += ["-p", "build-cache-dir=" + str(cache_root), "--no-daemon"]
    log_path = case_output_path(args.log, artifact_root)
    source_artifact = Path(args.artifact).expanduser().resolve(strict=False)
    output_roots = [harmony_root] + ([cache_root] if cache_root else [])
    if not any(root in source_artifact.parents for root in output_roots):
        raise HarnessError("Hvigor output artifact must originate inside the declared build output root")
    if source_artifact.suffix.lower() not in {".hap", ".hsp", ".app"}:
        raise HarnessError("Hvigor output must use a Harmony package extension")
    backup_path: Path | None = None
    if source_artifact.exists():
        if not source_artifact.is_file():
            raise HarnessError("Hvigor output target is not a regular file")
        backup_path = source_artifact.with_name(
            f".{source_artifact.name}.migration-harness-backup-{uuid.uuid4().hex}"
        )
        source_artifact.replace(backup_path)
    source_before = repo_snapshot(str(harmony_root), artifact_root)
    process_path = contract("runtime").sidecar(run_dir, "process-" + canonical_sha256(str(log_path)) + ".json")
    try:
        process_receipt = contract("runtime").run_process(
            argv, cwd=build_cwd, log_path=log_path, progress_path=process_path,
            env={**os.environ, "CI": "true"} if cache_root else None,
            timeout_seconds=getattr(args, "timeout_seconds", 1800),
            idle_timeout_seconds=getattr(args, "idle_timeout_seconds", 600))
        completed = SimpleNamespace(returncode=process_receipt["exit_code"])
    except BaseException:
        if backup_path is not None and backup_path.exists():
            backup_path.replace(source_artifact)
        raise
    log_record = case_artifact_record(
        "hvigor_build_log",
        str(log_path),
        str(harmony_root),
        artifact_root,
    )
    source_snapshot = repo_snapshot(str(harmony_root), artifact_root)
    source_unchanged = snapshot_matches(source_before, source_snapshot)
    source_guard = {"version": 1, "source_before": source_before,
                    "source_after": source_snapshot, "unchanged": source_unchanged}
    failure_reason = None if completed.returncode == 0 else process_receipt["status"]
    if not source_unchanged:
        failure_reason = "source_changed_during_build"
    artifact_record: dict[str, str] | None = None
    build_status = "failed"
    artifact_path_value = ""
    artifact_sha256_value = ""
    if completed.returncode == 0 and source_unchanged:
        try:
            if not source_artifact.is_file():
                raise HarnessError(
                    "Hvigor exited 0 but did not regenerate the requested package; stale artifacts are not accepted"
                )
            validate_hvigor_artifact(source_artifact)
            artifact_copy = case_output_path(args.artifact_copy, artifact_root)
            if artifact_copy.suffix.lower() != source_artifact.suffix.lower():
                raise HarnessError("Persistent artifact copy must keep the Hvigor package extension")
            shutil.copy2(source_artifact, artifact_copy)
            validate_hvigor_artifact(artifact_copy)
            artifact_record = case_artifact_record(
                "hvigor_build_artifact",
                str(artifact_copy),
                str(harmony_root),
                artifact_root,
            )
            artifact_path_value = artifact_record["path"]
            artifact_sha256_value = artifact_record["sha256"]
            build_status = "passed"
        except (HarnessError, FileNotFoundError, OSError, zipfile.BadZipFile) as error:
            if backup_path is not None and backup_path.exists():
                backup_path.replace(source_artifact)
            failure_reason = "artifact_invalid: " + str(error)
            artifact_record = None
            artifact_path_value = ""
            artifact_sha256_value = ""
    elif backup_path is not None and backup_path.exists():
        backup_path.replace(source_artifact)
    verification["build"] = {
        "status": build_status,
        "command": shlex.join(argv),
        "command_argv": argv,
        "exit_code": completed.returncode,
        "evidence": log_record,
        "source_snapshot": source_snapshot,
        "failure_reason": failure_reason,
        "artifact_path": artifact_path_value,
        "artifact_sha256": artifact_sha256_value,
        "runner_receipt": {
            "runner": "migration_harness.run-build",
            "runner_version": 2,
            "source_guard": source_guard,
            "process": process_receipt,
            "script_sha256": file_sha256(Path(__file__).resolve()),
            "engine_files": engine_fingerprint(),
            "cwd": str(build_cwd),
            "build_cache_root": str(cache_root) if cache_root else None,
            "executed_at": utc_now(),
            "tool_files": tool_records,
            "artifact_regenerated": build_status == "passed",
            "log": log_record,
            "artifact": artifact_record,
        },
    }
    verification["device"] = verification_template()["device"]
    verification["visual"] = verification_template()["visual"]
    verification["functional"] = verification_template()["functional"]
    verification["delivery"] = verification_template()["delivery"]
    upgrade_artifacts_to_v3(manifest, evidence, parity, traceability, verification)
    try:
        for key, artifact in (
            ("manifest", manifest),
            ("evidence", evidence),
            ("parity", parity),
            ("traceability", traceability),
            ("verification", verification),
        ):
            atomic_json_write(run_dir / ARTIFACTS[key], artifact)
    except (OSError, TypeError, ValueError):
        if backup_path is not None and backup_path.exists():
            backup_path.replace(source_artifact)
        raise
    if build_status == "passed" and backup_path is not None and backup_path.exists():
        backup_path.unlink()
    result = evaluate(str(run_dir))
    print(json.dumps({
        "status": "build_recorded",
        "build_status": build_status,
        "failure_reason": failure_reason,
        "exit_code": completed.returncode,
        "log": str(log_path),
        "artifact": artifact_path_value or None,
        "phase": result.phase,
        "workflow_status": result.disposition,
        "next": result.next_actions[0] if result.next_actions else None,
    }, ensure_ascii=False, indent=2))
    return 0 if build_status == "passed" else 4


def optional_visual_artifacts(**kwargs: Any) -> dict[str, Any]:
    # Presentation must never invalidate a recorded comparison or require recovery.
    try:
        renderer = runpy.run_path(str(Path(__file__).resolve().with_name("harness_visual_report.py")))
        return renderer["write_report"](**kwargs)
    except Exception as exc:
        return {"status": "unavailable", "warning": f"Optional visual report: {type(exc).__name__}: {exc}"}


def compare_visual_run(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser().resolve(strict=False)
    manifest = read_json(run_dir / ARTIFACTS["manifest"])
    evidence = read_json(run_dir / ARTIFACTS["evidence"])
    parity = read_json(run_dir / ARTIFACTS["parity"])
    traceability = read_json(run_dir / ARTIFACTS["traceability"])
    verification = read_json(run_dir / ARTIFACTS["verification"])
    if not nonempty(args.state_id):
        raise HarnessError("Visual comparison needs a non-empty state id")
    current_result = evaluate(str(run_dir))
    if not current_result.gates.get("build_passed"):
        raise HarnessError("Post-implementation visual comparison requires a current passed build")
    upgrade_artifacts_to_v3(manifest, evidence, parity, traceability, verification)
    ui_review = parity.get("ui_review", {})
    ui_valid, ui_issues = validate_ui_review(
        ui_review,
        manifest["harmony"]["root"],
        str(run_dir),
        ui_review_scope_sha256(evidence, parity),
        manifest["schema_version"],
        manifest["android"]["root"],
        {
            str(item.get("id")): item
            for item in evidence.get("items", [])
            if isinstance(item, dict) and nonempty(item.get("id"))
        },
        manifest.get("artifact_root", str(run_dir)),
        parity.get("ui_scope", {}),
    )
    if not ui_valid or ui_review.get("status") != "approved":
        detail = "; ".join(message for _, message in ui_issues)
        raise HarnessError(f"A schema-{manifest['schema_version']} approved UI evidence chain is required: {detail}")
    state_id = args.state_id
    if state_id not in set(ui_review.get("required_states", [])):
        raise HarnessError(f"Unknown visual state: {state_id}")
    baseline_key = "reference_baseline" if feature_delivery(manifest) else "android_baseline"
    baselines = approved_ui_state_records(ui_review, baseline_key)
    prototypes = approved_ui_state_records(ui_review, "prototype")
    prototype_renders = approved_ui_state_records(ui_review, "prototype_render")
    artifact_root = manifest.get("artifact_root", str(run_dir))
    capture = case_artifact_record(
        "harmony_device_capture",
        args.harmony_capture,
        manifest["harmony"]["root"],
        artifact_root,
    )
    image_dimensions(Path(capture["path"]))
    current_snapshot = current_result.snapshots["harmony"]
    provenance_issues = validate_capture_environment(
        capture, state_id, manifest, verification, current_snapshot, require_device_execution=False
    )
    if provenance_issues:
        raise HarnessError("; ".join(message for _, message in provenance_issues))
    transform_path = getattr(args, "capture_transform", None)
    if transform_path:
        operations = read_json(Path(transform_path).expanduser().resolve(strict=True))
        raw_entries = [item for item in verification.get("captures", [])
                       if item.get("image", {}).get("path") == capture["path"]
                       and item.get("image", {}).get("sha256") == capture["sha256"]]
        if len(raw_entries) != 1:
            raise HarnessError("Controlled transform requires exactly one registered raw capture")
        derived_path = case_output_path(str(Path(args.comparison_report).with_suffix(".normalized.png")), artifact_root)
        capture = contract("visual_provenance").derive_image(raw_entries[0], operations, derived_path)
        provenance_issues = validate_capture_environment(capture, state_id, manifest, verification, current_snapshot,
                                                        require_device_execution=False)
        if provenance_issues:
            raise HarnessError("; ".join(message for _, message in provenance_issues))
    build = verification.get("build", {})
    device_environment = verification.get("device", {}).get("environment", {})
    device_environment_sha256 = canonical_sha256(device_environment)
    region_state = ui_review.get("visual_regions", {}).get("states", {}).get(state_id)
    if not isinstance(region_state, dict):
        raise HarnessError(f"Approved visual regions are missing for {state_id}")
    report_payload = compute_visual_comparison_report(
        state_id=state_id,
        **visual_source_arguments({baseline_key: baselines[state_id], "prototype_render": prototype_renders.get(state_id)}),
        harmony_capture=capture,
        hap_sha256=build.get("artifact_sha256", ""),
        device_environment_sha256=device_environment_sha256,
        region_state=region_state,
        generated_at=utc_now(),
        ui_state=next((item for item in parity.get("ui_scope", {}).get("states", []) if item.get("id") == state_id), {}),
    )
    report_path = case_output_path(args.comparison_report, artifact_root)
    atomic_json_write(report_path, report_payload)
    report = case_artifact_record(
        "automatic_comparison",
        str(report_path),
        manifest["harmony"]["root"],
        artifact_root,
    )
    current_snapshot = repo_snapshot(
        manifest["harmony"]["root"],
        artifact_root,
    )
    state = {
        "id": state_id,
        "status": (
            "comparison_ready" if report_payload["status"] == "passed" else "failed"
        ),
        "source_snapshot": current_snapshot,
        "hap_sha256": build.get("artifact_sha256", ""),
        "device_environment_sha256": device_environment_sha256,
        baseline_key: baselines[state_id],
        **({"approved_prototype": prototypes[state_id], "prototype_render": prototype_renders[state_id]}
           if state_id in prototypes else {}),
        "harmony_device_capture": capture,
        "automatic_check": {
            "status": report_payload["status"],
            "metric_policy_version": report_payload["metric_policy_version"],
            "comparisons": report_payload["comparisons"],
            "component_checks": report_payload["component_checks"],
            "viewport": report_payload["viewport"],
            "masks": report_payload["masks"],
            "tool": report_payload["tool"],
            "generated_at": report_payload["generated_at"],
            "evidence": report,
        },
        "human_review": None,
    }
    visual = verification.setdefault("visual", verification_template()["visual"])
    states = [
        item for item in visual.get("states", [])
        if isinstance(item, dict) and item.get("id") != state_id
    ]
    states.append(state)
    visual["states"] = sorted(states, key=lambda item: str(item.get("id")))
    visual["source_snapshot"] = current_snapshot
    required_states = set(ui_review.get("required_states", []))
    state_map = {item.get("id"): item for item in visual["states"]}
    if any(item.get("status") == "failed" for item in visual["states"]):
        visual["status"] = "failed"
    else:
        visual["status"] = "pending"
    verification["visual"] = visual
    for key, artifact in (
        ("manifest", manifest),
        ("evidence", evidence),
        ("parity", parity),
        ("traceability", traceability),
        ("verification", verification),
    ):
        atomic_json_write(run_dir / ARTIFACTS[key], artifact)
    result = evaluate(str(run_dir))
    visual_artifacts = optional_visual_artifacts(
        report_path=report_path,
        report=report_payload,
        sources={
            ("reference" if feature_delivery(manifest) else "android"): baselines[state_id],
            "harmony": capture,
            **({"prototype": prototype_renders[state_id]} if state_id in prototype_renders else {}),
        },
        region_state=region_state,
    )
    print(json.dumps({
        "status": "implementation_visual_comparison_recorded",
        "state_id": state_id,
        "automatic_status": report_payload["status"],
        "comparison_report": str(report_path),
        "visual_artifacts": visual_artifacts,
        "phase": result.phase,
        "workflow_status": result.disposition,
        "next": (
            ("展示锁定基准、Harmony 截图、可选原型及比较报告，再登记实现视觉决定。" if feature_delivery(manifest) else "Show the three images, ROI results, and this report to a human; then run review-visual.")
            if report_payload["status"] == "passed"
            else "Show the retained images and report; repair real UI defects or record explicit human acceptance with accepted_with_differences and --difference-reason. Do not replay unaffected device cases."
        ),
    }, ensure_ascii=False, indent=2))
    return 0


def review_visual_run(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser().resolve(strict=False)
    manifest = read_json(run_dir / ARTIFACTS["manifest"])
    evidence = read_json(run_dir / ARTIFACTS["evidence"])
    parity = read_json(run_dir / ARTIFACTS["parity"])
    traceability = read_json(run_dir / ARTIFACTS["traceability"])
    verification = read_json(run_dir / ARTIFACTS["verification"])
    if not all((
        nonempty(args.state_id),
        nonempty(args.reviewer),
        nonempty(args.basis),
        nonempty(args.approval_reference),
        nonempty(args.approval_evidence),
    )):
        raise HarnessError(
            "Visual review needs state, reviewer, basis, approval reference, and persistent approval evidence"
        )
    current_result = evaluate(str(run_dir))
    if not current_result.gates["build_passed"]:
        raise HarnessError("Visual review requires a passed current build")
    upgrade_artifacts_to_v3(manifest, evidence, parity, traceability, verification)
    ui_review = parity.get("ui_review", {})
    ui_valid, ui_issues = validate_ui_review(
        ui_review,
        manifest["harmony"]["root"],
        str(run_dir),
        ui_review_scope_sha256(evidence, parity),
        manifest["schema_version"],
        manifest["android"]["root"],
        {
            str(item.get("id")): item
            for item in evidence.get("items", [])
            if isinstance(item, dict) and nonempty(item.get("id"))
        },
        manifest.get("artifact_root", str(run_dir)),
        parity.get("ui_scope", {}),
    )
    if not ui_valid or ui_review.get("status") != "approved":
        detail = "; ".join(message for _, message in ui_issues)
        raise HarnessError(f"A schema-{manifest['schema_version']} approved UI evidence chain is required: {detail}")
    state_id = args.state_id
    visual = verification.get("visual", {})
    state_values = visual.get("states", []) if isinstance(visual, dict) else []
    matching_states = [
        item for item in state_values
        if isinstance(item, dict) and item.get("id") == state_id
    ]
    if len(matching_states) != 1:
        raise HarnessError(
            f"Run compare-visual exactly once for state {state_id} before human review"
        )
    state = matching_states[0]
    artifact_root = manifest.get("artifact_root", str(run_dir))
    report = case_artifact_record(
        "automatic_comparison",
        args.comparison_report,
        manifest["harmony"]["root"],
        artifact_root,
    )
    automatic = state.get("automatic_check", {})
    if report != automatic.get("evidence"):
        raise HarnessError(
            "review-visual must consume the exact immutable report created for this state by compare-visual"
        )
    current_snapshot = repo_snapshot(
        manifest["harmony"]["root"], artifact_root
    )
    if not snapshot_matches(state.get("source_snapshot"), current_snapshot):
        raise HarnessError("Visual comparison belongs to an older Harmony source snapshot")
    provenance_issues = validate_capture_environment(
        state.get("harmony_device_capture"), state_id, manifest, verification, current_snapshot,
        require_device_execution=False,
    )
    if provenance_issues:
        raise HarnessError("; ".join(message for _, message in provenance_issues))
    build = verification.get("build", {})
    device = verification.get("device", {})
    expected_environment_sha256 = canonical_sha256(device.get("environment", {}))
    if state.get("hap_sha256") != build.get("artifact_sha256"):
        raise HarnessError("Visual comparison belongs to a different build artifact")
    if state.get("device_environment_sha256") != expected_environment_sha256:
        raise HarnessError("Visual comparison belongs to a different device environment")
    baseline_key = "reference_baseline" if feature_delivery(manifest) else "android_baseline"
    baselines = approved_ui_state_records(ui_review, baseline_key)
    prototypes = approved_ui_state_records(ui_review, "prototype")
    prototype_renders = approved_ui_state_records(ui_review, "prototype_render")
    if (
        state.get(baseline_key) != baselines.get(state_id)
        or state.get("approved_prototype") != prototypes.get(state_id)
        or state.get("prototype_render") != prototype_renders.get(state_id)
    ):
        raise HarnessError("Visual comparison no longer matches the approved UI evidence")
    raw_report = read_json(Path(report["path"]))
    generated_at = raw_report.get("generated_at") if isinstance(raw_report, dict) else None
    if not nonempty(generated_at):
        raise HarnessError("Visual comparison report needs generated_at")
    region_state = ui_review.get("visual_regions", {}).get("states", {}).get(state_id)
    if not isinstance(region_state, dict):
        raise HarnessError(f"Approved visual regions are missing for {state_id}")
    expected_report = compute_visual_comparison_report(
        state_id=state_id,
        **visual_source_arguments(state),
        harmony_capture=state["harmony_device_capture"],
        hap_sha256=state["hap_sha256"],
        device_environment_sha256=state["device_environment_sha256"],
        region_state=region_state,
        generated_at=generated_at,
        ui_state=next((item for item in parity.get("ui_scope", {}).get("states", []) if item.get("id") == state_id), {}),
    )
    report_payload = read_visual_comparison_report(Path(report["path"]), expected_report)
    expected_automatic = {
        "status": report_payload["status"],
        "metric_policy_version": report_payload["metric_policy_version"],
        "comparisons": report_payload["comparisons"],
        "component_checks": report_payload["component_checks"],
        "viewport": report_payload["viewport"],
        "masks": report_payload["masks"],
        "tool": report_payload["tool"],
        "generated_at": report_payload["generated_at"],
        "evidence": report,
    }
    if automatic != expected_automatic:
        raise HarnessError("Stored automatic receipt disagrees with the Harness report")
    if args.decision == "approved" and report_payload["status"] != "passed":
        raise HarnessError("Strict approval needs passed automatic metrics. After explicit human acceptance of the shown differences, use accepted_with_differences with --difference-reason; keep the report unchanged")
    difference_reason = getattr(args, "difference_reason", None)
    if args.decision == "accepted_with_differences" and (
        not nonempty(difference_reason) or not visual_difference_ids(report_payload)
    ):
        raise HarnessError("Accepting differences needs a concrete reason and an immutable report containing those differences")
    approval_evidence = case_artifact_record(
        "human_visual_approval_evidence",
        args.approval_evidence,
        manifest["harmony"]["root"],
        artifact_root,
    )
    state["status"] = "passed" if args.decision in {"approved", "accepted_with_differences"} else "failed"
    state["acceptance_mode"] = "human_accepted_differences" if args.decision == "accepted_with_differences" else "strict"
    state["human_review"] = {
        "decision": args.decision,
        "reviewer_kind": "human",
        "reviewer": args.reviewer,
        "basis": args.basis,
        "reviewed_at": utc_now(),
        "approval_reference": args.approval_reference,
        "approval_evidence": approval_evidence,
    }
    if args.decision == "accepted_with_differences":
        state["human_review"].update({
            "difference_reason": difference_reason,
            "accepted_difference_ids": visual_difference_ids(report_payload),
            "comparison_evidence": report,
        })
    state_map = {
        item.get("id"): item
        for item in state_values
        if isinstance(item, dict) and nonempty(item.get("id"))
    }
    required_states = set(ui_review.get("required_states", []))
    visual["source_snapshot"] = current_snapshot
    if any(item.get("status") == "failed" for item in state_values if isinstance(item, dict)):
        visual["status"] = "failed"
    elif required_states <= set(state_map) and all(
        state_map[state_name].get("status") == "passed"
        for state_name in required_states
    ):
        visual["status"] = "passed"
    else:
        visual["status"] = "pending"
    verification["visual"] = visual
    for key, artifact in (
        ("manifest", manifest),
        ("evidence", evidence),
        ("parity", parity),
        ("traceability", traceability),
        ("verification", verification),
    ):
        atomic_json_write(run_dir / ARTIFACTS[key], artifact)
    result = evaluate(str(run_dir))
    print(json.dumps({
        "status": "implementation_visual_review_recorded",
        "state_id": state_id,
        "decision": args.decision,
        "phase": result.phase,
        "workflow_status": result.disposition,
        "next": result.next_actions[0] if result.next_actions else None,
    }, ensure_ascii=False, indent=2))
    return 0


def finalize_run(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser().resolve(strict=False)
    assert_execution_allowed(run_dir)
    manifest = read_json(run_dir / ARTIFACTS["manifest"])
    evidence = read_json(run_dir / ARTIFACTS["evidence"])
    parity = read_json(run_dir / ARTIFACTS["parity"])
    traceability = read_json(run_dir / ARTIFACTS["traceability"])
    verification = read_json(run_dir / ARTIFACTS["verification"])
    if not all((nonempty(args.prepared_by), nonempty(args.basis))):
        raise HarnessError("finalize needs a non-empty preparer and basis")
    upgrade_artifacts_to_v3(manifest, evidence, parity, traceability, verification)
    document_paths = {
        "scope": args.scope,
        "requirements": args.requirements,
        "technical_plan": args.technical_plan,
        "acceptance_report": args.acceptance_report,
    }
    artifact_root = manifest.get("artifact_root", str(run_dir))
    documents = [
        case_artifact_record(
            role,
            path,
            manifest["harmony"]["root"],
            artifact_root,
        )
        for role, path in document_paths.items()
    ]
    current_harmony = repo_snapshot(
        manifest["harmony"]["root"],
        artifact_root,
    )
    verification["delivery"] = {
        "prepared_at": utc_now(),
        "prepared_by": args.prepared_by,
        "basis": args.basis,
        "facts_sha256": delivery_facts_sha256(
            manifest, evidence, parity, traceability, verification
        ),
        "source_snapshot": current_harmony,
        "documents": documents,
    }
    for key, artifact in (
        ("manifest", manifest),
        ("evidence", evidence),
        ("parity", parity),
        ("traceability", traceability),
        ("verification", verification),
    ):
        atomic_json_write(run_dir / ARTIFACTS[key], artifact)
    result = evaluate(str(run_dir))
    payload = result.as_dict()
    contract("runtime").checkpoint(run_dir, ARTIFACTS, engine_fingerprint(), payload)
    payload["verified"] = result.phase == "delivery_ready" and not result.blockers and not result.delivery_blockers
    payload["documents"] = documents
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if payload["verified"] else 2


def runtime_run(args: argparse.Namespace) -> int:
    runtime = contract("runtime")
    run_dir = Path(args.run_dir).resolve()
    manifest = read_json(run_dir / ARTIFACTS["manifest"])
    action = args.action
    if action == "device-context":
        verification = read_json(run_dir / ARTIFACTS["verification"])
        build = verification.get("build", {})
        bundle = contract("visual_provenance").package_bundle({"path": build.get("artifact_path"), "sha256": build.get("artifact_sha256")}) if build.get("status") == "passed" else None
        observations = [contract('device').resolved_observation(runtime, p, runtime.load(p)) for p in sorted(runtime.sidecar(run_dir, "state.json").parent.glob("device-smoke-*.json"), key=lambda p: p.stat().st_mtime) if not p.name.endswith('-resolution.json')]
        print(json.dumps({"application": manifest.get("application"), "source_bundle": discover_bundle_name(manifest["harmony_target"], manifest["harmony"]["root"]),
                          "built_bundle": bundle, "install_sessions": [{key: row[key] for key in ("id", "status", "target", "bundle", "receipt", "build_artifact_sha256") if key in row} for row in verification.get("install_sessions", [])[-3:]],
                          "smoke_observations": [contract("device").observation_summary(row) for row in observations[-3:]], "candidate_only": True}, ensure_ascii=False))
        return 0
    if action in {"acceptance", "device-step", "device-smoke", "device-prepare", "execution-plan", "prepare-fixtures", "android-reference"}:
        if not getattr(args, "input", None) or not args.operation_id:
            raise HarnessError("Execution actions require --input JSON and --operation-id")
        with locked_run(run_dir):
            payload = read_json(Path(args.input).expanduser().resolve())
            acceptance, preflight = contract("acceptance"), contract("preflight")
            verification = read_json(run_dir / ARTIFACTS["verification"])
            parity = read_json(run_dir / ARTIFACTS["parity"])
            if action == "device-step":
                historical = contract("device").historical_resolution(runtime, run_dir, payload, args.operation_id)
                if historical:
                    print(json.dumps({"changes_quality_gates": False, **historical}, ensure_ascii=False, indent=2))
                    return 2 if historical["receipt"]["status"] == "failed" else 0
            if action == "execution-plan":
                result = preflight.record(runtime, run_dir, manifest, parity, payload, args.operation_id)
            elif action == "device-prepare":
                assert_execution_allowed(run_dir)
                result = contract("device").prepare_screen_timeout(runtime, run_dir, manifest, payload.get("device", {}), args.operation_id)
            elif action == "prepare-fixtures":
                assert_execution_allowed(run_dir)
                result = preflight.prepare(runtime, run_dir, manifest, parity, payload, args.operation_id)
            elif action == "android-reference":
                assert_execution_allowed(run_dir)
                result = contract("device").android_reference(runtime, preflight, run_dir, manifest,
                    payload, args.operation_id, source_snapshot=repo_snapshot(manifest["android"]["root"], manifest.get("artifact_root")))
            else:
                if action in {"device-step", "device-smoke"} or payload.get("kind") == "start":
                    assert_execution_allowed(run_dir)
                current = evaluate(str(run_dir))
                context = acceptance.context_digest(manifest, verification, current.snapshots, parity)
                if action in {"device-step", "device-smoke"}:
                    device = payload.get("device", {})
                    sessions = [s for s in verification.get("install_sessions", []) if s.get("target") == device.get("target")]
                    if not sessions or sessions[-1].get("id") != payload.get("installation_session_id"):
                        raise HarnessError("device-step requires the latest controlled installation_session_id")
                    issues = contract("visual_provenance").validate_install(sessions[-1], manifest, verification, current.snapshots["harmony"])
                    if issues:
                        raise HarnessError("; ".join(message for _, message in issues))
                    if sessions[-1].get("hdc", {}).get("path") != str(Path(device.get("hdc", "")).resolve()):
                        raise HarnessError("device-step hdc differs from controlled installation")
                    preflight.authorize_step(runtime, run_dir, manifest, parity, payload, args.operation_id)
                    saved = acceptance.load_state(runtime, run_dir, manifest)
                    result = contract("device").execute(runtime, acceptance, run_dir, manifest, verification,
                        current, acceptance.derive(saved) if saved else None, payload, args.operation_id, context,
                        diagnostic=action == "device-smoke")
                else:
                    if payload.get("kind") == "closeout" and payload.get("item") == "git_delivery":
                        actual = current.snapshots.get("harmony", {})
                        if any(payload.get(key) != actual.get(key) for key in ("branch", "head")):
                            raise HarnessError("Git closeout branch/head must match current checkout")
                    result = acceptance.record(runtime, run_dir, manifest, parity, payload, args.operation_id, context)
            if action == "device-smoke":
                result = {**result, "receipt": contract("device").observation_summary(result["receipt"])}
            print(json.dumps({"changes_quality_gates": False, **result}, ensure_ascii=False, indent=2))
            return 2 if result.get("receipt", {}).get("status") in {"failed", "in_doubt"} else 0
    if action == "inspect":
        events = read_journal(run_dir)
        latest = {e.get("operation_id"): e for e in events}
        print(json.dumps({"runtime": runtime.run_state(run_dir, manifest),
            "pending_operations": [e for e in latest.values() if e.get("status") == "started"],
            "progress": runtime.quick_status(run_dir, ARTIFACTS, engine_fingerprint())}, ensure_ascii=False, indent=2))
        return 0
    if action == "abandon-operation":
        # An explicit reconciliation decision records failure, never success.
        # It does not execute the command, rewrite an outcome, or change ledgers.
        with locked_run(run_dir):
            if not all(nonempty(getattr(args, key, None)) for key in ("operation_id", "reason", "evidence", "reviewed_by")):
                raise HarnessError("Abandon requires operation-id, reason, evidence and reviewed-by after inspecting actual side effects")
            root = Path(manifest.get("artifact_root", run_dir)).resolve()
            path = Path(args.evidence).expanduser().resolve(strict=True)
            if not path.is_file() or not _is_within(path, root) or path.stat().st_size == 0:
                raise HarnessError("Reconciliation evidence must be a nonempty file under artifact_root")
            record = {"path": str(path), "sha256": file_sha256(path)}
            prior = operation_events(read_journal(run_dir), args.operation_id)
            decision = {"reason": args.reason, "evidence": record, "reviewed_by": args.reviewed_by}
            if prior and prior[-1].get("resolution") == "abandoned_after_inspection" and prior[-1].get("reconciliation") == decision:
                print(json.dumps({"status": "operation_abandoned", "operation_id": args.operation_id,
                                  "idempotent": True, "changes_quality_gates": False}, ensure_ascii=False))
                return 0
            if not prior or prior[-1].get("status") != "started":
                raise HarnessError("Only a currently unresolved started operation can be abandoned")
            event = prior[-1]
            append_journal_event(run_dir, {"operation_id": args.operation_id, "command": event["command"],
                "payload_sha256": event.get("payload_sha256"), "status": "failed",
                "resolution": "abandoned_after_inspection", "reconciliation": decision,
                "error": "Abandoned after inspection: " + args.reason, "exit_code": 3})
            print(json.dumps({"status": "operation_abandoned", "operation_id": args.operation_id,
                              "changes_quality_gates": False, "next": "resume to recompute current evidence; record any actual source/device changes before retrying"}, ensure_ascii=False))
            return 0
    if action == "repair-journal":
        with locked_run(run_dir):
            receipt = runtime.repair_journal_tail(run_dir, JOURNAL_FILENAME, read_journal)
            append_journal_event(run_dir, {"operation_id": "journal-repair:" + receipt["backup_sha256"],
                "command": "runtime", "status": "committed", "action": action, **receipt})
            print(json.dumps({"status": "journal_tail_recovered", **receipt}, ensure_ascii=False))
            return 0
    with runtime.state_lock(run_dir):
        state = runtime.run_state(run_dir, manifest)
        if action in {"pause", "wait"} and not nonempty(args.reason):
            raise HarnessError("Pause/wait requires the actual user intent or blocking reason")
        if action == "wait" and not nonempty(args.condition):
            raise HarnessError("Wait requires a concrete condition that allows resuming")
        if action == "wait":
            current = evaluate(str(run_dir))
            continuation = current.recovery.get("continuation", {})
            schedule = continuation.get("scenario_schedule", {})
            if (any(a.get("owner") == "agent" for a in continuation.get("pending_actions", [])) or
                    (not continuation.get("can_end_turn") and
                     (schedule.get("ready_scenario_ids") or schedule.get("diagnosis_scenario_ids")))):
                raise HarnessError("Independent work remains; park only the blocked scenarios before global wait")
        state.update(version=2, run_id=manifest["run_id"], run_dir=str(run_dir),
                     status={"pause": "paused", "wait": "waiting", "resume": "active"}[action],
                     reason=args.reason, condition=args.condition, updated_at=utc_now())
        acceptance = contract("acceptance")
        if acceptance.load_state(runtime, run_dir, manifest):
            acceptance.record(runtime, run_dir, manifest, {},
                {"kind": "clock", "state": "active" if action == "resume" else action,
                 "reason": args.reason or "Runtime resumed"}, "clock:" + uuid.uuid4().hex, "runtime-clock")
        runtime.write_json(runtime.sidecar(run_dir, "state.json"), state)
    print(json.dumps({"status": "runtime_updated", "runtime": state, "changes_quality_gates": False}, ensure_ascii=False))
    return 0


def render_docs_run(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).resolve()
    values = {key: read_json(run_dir / filename) for key, filename in ARTIFACTS.items()}
    manifest, parity, verification = values["manifest"], values["parity"], values["verification"]
    root = Path(manifest.get("artifact_root", str(run_dir))).resolve()
    output = Path(args.output_dir).resolve()
    if output != root and root not in output.parents:
        raise HarnessError("Rendered documents must remain under artifact_root")
    output.mkdir(parents=True, exist_ok=True)
    feature = manifest["feature_id"]
    items = parity.get("items", [])
    required = {ref for item in items if item.get("strategy") != "defer" for ref in item.get("acceptance_ids", [])}
    cases = verification.get("functional", {}).get("cases", [])
    results: dict[str, str] = {}
    for case in cases:
        for aid in case_acceptance_ids(case):
            if results.get(aid) in {None, "passed"}:
                results[aid] = str(case.get("status", "not_run"))
    scopes = [f"Android 入口: {manifest.get('android_entry', '')}", f"Harmony 目标: {manifest.get('harmony_target', '')}"]
    scopes.extend(f"{i.get('id')}: {i.get('strategy')}" for i in items)
    requirement_rows = [f"{i.get('id')}: {json.dumps(i,ensure_ascii=False)}" for i in items]
    if feature_delivery(manifest):
        scopes.append(contract("delivery").review_summary(manifest, parity))
        scopes.append(json.dumps(manifest.get("delivery_input", {}), ensure_ascii=False, indent=2))
        requirement_rows.append(json.dumps(parity.get("delivery_scope", {}), ensure_ascii=False, indent=2))
        scopes.append("声明范围：本次需求、必要前置补齐与约定回归。")
    plan_rows = ["Model / ViewModel / View/Page：以以下账本中的真实实现位置为准。",
                 "接口、资源、路由、回流、构建和可行性：人工方案说明保留在事实区之外；变更与可达性记录如下。",
                 json.dumps(values["traceability"], ensure_ascii=False, indent=2)]
    acceptance_rows = ["执行结果（账本记录；是否可交付仍由 verify/finalize 的当前校验决定）："]
    acceptance_rows.extend(f"{aid}: {results.get(aid, 'not_run')}" for aid in sorted(required))
    acceptance_rows.extend(f"{name}: {verification.get(name, {}).get('status')}" for name in ("build", "device", "visual", "functional"))
    acceptance_rows.append(f"Build artifact SHA-256: {verification.get('build', {}).get('artifact_sha256', '')}")
    acceptance_rows.append(json.dumps({key: value for key, value in verification.items() if key != "delivery"}, ensure_ascii=False, indent=2))
    roles = {"迁移范围": scopes, "鸿蒙迁移需求说明": requirement_rows,
             "鸿蒙技术方案": plan_rows, "迁移验收用例": acceptance_rows}
    begin, end = "<!-- harness:facts:start -->", "<!-- harness:facts:end -->"
    generated = []
    for title, rows in roles.items():
        path = output / (title + ".md")
        if path.is_symlink():
            raise HarnessError("Core document output must not be a symlink")
        if path.exists():
            raw = path.read_bytes()
            try:
                content = raw.decode("utf-8")
            except UnicodeDecodeError:
                content = raw.decode("gb18030")
            content = content.replace("\r\n", "\n").replace("\r", "\n")
        else:
            content = f"# {title}\n\n"
        if (content.count(begin), content.count(end)) not in {(0, 0), (1, 1)}:
            raise HarnessError(f"Malformed generated-facts markers: {path}")
        block = (begin + f"\nFeature ID: {feature}\n\n" + "\n\n".join(rows) + "\n\n"
                 "本区由当前结构化账本生成，用于保持来源、范围与执行结果一致；不代表新增审批，也不将未执行项目标为通过。\n" + end)
        if begin in content:
            if content.index(begin) > content.index(end):
                raise HarnessError(f"Reversed generated-facts markers: {path}")
            content = content[:content.index(begin)] + block + content[content.index(end)+len(end):]
        else:
            content = content.rstrip() + "\n\n" + block + "\n"
        temporary = path.with_name("." + path.name + "." + uuid.uuid4().hex)
        temporary.write_bytes(content.encode("utf-8"))
        temporary.replace(path)
        generated.append({"path": str(path), "sha256": file_sha256(path)})
    print(json.dumps({"status": "documents_rendered", "documents": generated, "approval_granted": False,
                      "next": "Review the preserved prose and generated facts, then finalize."}, ensure_ascii=False, indent=2))
    return 0


def visual_preflight_run(args: argparse.Namespace) -> int:
    manifest = read_json(Path(args.run_dir) / ARTIFACTS["manifest"])
    is_delivery = feature_delivery(manifest)
    parity = read_json(Path(args.run_dir) / ARTIFACTS["parity"])
    wanted = {s["id"]: s for s in parity.get("ui_scope", {}).get("states", [])}
    baselines = {sid: {"path": path} for sid, path in parse_state_paths(args.baseline, "baseline").items()}
    renders = {sid: {"path": path} for sid, path in parse_state_paths(args.prototype_render, "prototype-render").items()}
    issues = []
    try:
        if is_delivery:
            if args.baseline:
                raise HarnessError("同期需求直接读取已锁定的 UI 基准，请勿传 --baseline")
            baselines = contract("delivery").reference_records(parity.get("ui_scope", {}))
            if not set(renders) <= set(baselines):
                raise HarnessError("可选原型渲染必须属于已锁定 UI 状态")
        elif not baselines or not renders:
            raise HarnessError("存量迁移仍需要 --baseline 与 --prototype-render")
        states = load_visual_regions(Path(args.visual_regions), list(wanted), baselines, renders,
                                     reference_mode=is_delivery)["states"]
    except (KeyError, ValueError, TypeError, HarnessError) as exc:
        states = {}
        issues.append({"code": "invalid_visual_contract", "message": str(exc)})
    raw_states = read_json(Path(args.visual_regions)).get("states", {})
    for sid, state in states.items():
        frame_keys = ("reference_id" if is_delivery else "android_timestamp", "account_or_room", "theme")
        expected_frame = {key: wanted[sid].get(key) for key in frame_keys}
        if state["frame_metadata"] != expected_frame:
            issues.append({"state_id": sid, "code": "frame_metadata_mismatch"})
        if {roi["id"] for roi in state["required_rois"]} != set(wanted[sid].get("required_roi_ids", [])):
            issues.append({"state_id": sid, "code": "roi_inventory_mismatch"})
        for roi in state["required_rois"]:
            if min(roi["width"], roi["height"]) < 3:
                issues.append({"state_id": sid, "roi_id": roi["id"], "code": "ssim_window_unmeasurable"})
        for code, message in contract("visual_provenance").validate_components(raw_states[sid], wanted[sid], baselines[sid]["path"]):
            issues.append({"state_id": sid, "code": code, "message": message})
        for component in wanted[sid].get("components", []):
            for assertion in component.get("assertions", []):
                if assertion.get("kind") not in {"pixel_match", "edge_match", "presence"}:
                    issues.append({"state_id": sid, "code": "assertion_needs_evaluator", "assertion_id": assertion.get("id")})
    print(json.dumps({"status": "ready" if not issues else "needs_repair", "issues": issues,
        "approval_granted": False, "next": "Resolve unmeasurable regions and control dynamic imagery before review-ui."}, ensure_ascii=False, indent=2))
    return 0 if not issues else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    capabilities = subparsers.add_parser(
        "capabilities",
        help="Print the versioned machine-readable integration contract",
    )
    capabilities.set_defaults(handler=capabilities_run)

    adapter_capabilities = subparsers.add_parser(
        "adapter-capabilities",
        help="Print the machine-readable contract for an external execution Adapter",
    )
    adapter_capabilities.add_argument("--adapter", choices=("hometrans",), required=True)
    adapter_capabilities.set_defaults(handler=adapter_capabilities_run)

    start = subparsers.add_parser("start", help="Create a persistent migration dossier")
    start.add_argument("--run-dir", required=True)
    start.add_argument("--artifact-root")
    start.add_argument("--feature-id", required=True)
    start.add_argument("--goal", required=True)
    start.add_argument("--mode", choices=("analysis", "implementation", "end-to-end"), required=True)
    start.add_argument("--workflow", choices=("legacy_migration", "feature_delivery"), default="legacy_migration",
                       help="选择存量迁移或同期需求；共用既有阶段")
    start.add_argument("--input", help="同期需求 version=1 的固定资料 JSON；也可创建模板后登记")
    start.add_argument("--profile", required=True)
    start.add_argument("--android-root", required=True)
    start.add_argument("--harmony-root", required=True)
    start.add_argument("--comparison-base", required=True)
    start.add_argument("--android-entry", required=True)
    start.add_argument("--harmony-target", required=True, help="Absolute Harmony target file or directory path")
    start.add_argument("--bundle-name", help="Optional application identity override; otherwise read from local AppScope/app.json5")
    start.add_argument("--android-project-id")
    start.add_argument(
        "--fxwiki-capability",
        help="Stable fxwiki capability id (snake_case); catalog aliases/paths remap to the canonical package",
    )
    start.add_argument(
        "--fxwiki-package-relpath",
        help="Vault-relative feature package path, e.g. wiki/features/直播间/榜单/",
    )
    start.add_argument(
        "--fxwiki-root",
        help="Override fxwiki root; default FXWIKI_ROOT or harmony-root/fxwiki",
    )
    start.add_argument(
        "--wiki-publish-policy",
        choices=("delivery_ready_only", "scope_draft_and_delivery"),
        help="When Harness results may be written into fxwiki code_map pages",
    )
    start.add_argument(
        "--max-changed-files", type=int, default=DEFAULT_MAX_CHANGED_FILES,
        help="Strict change budget; larger migrations require explicit human approval",
    )
    start.set_defaults(handler=start_run)

    for name in ("status", "resume"):
        command = subparsers.add_parser(name, help="Derive current phase and next action")
        command.add_argument("--run-dir", required=True)
        command.add_argument("--json", action="store_true")
        command.set_defaults(handler=status_run)

    run_adapter = subparsers.add_parser(
        "run-adapter",
        help="Run the optional HomeTrans Adapter and persist a candidate-only receipt",
    )
    run_adapter.add_argument("--run-dir", required=True)
    run_adapter.add_argument("--adapter", choices=("hometrans",), required=True)
    run_adapter.add_argument("--request", required=True,
                             help="Persistent schema-v1 request JSON under artifact_root")
    run_adapter.add_argument("--receipt", required=True,
                             help="New candidate receipt JSON path under artifact_root")
    run_adapter.add_argument("--log", required=True,
                             help="New Adapter execution log path under artifact_root")
    run_adapter.add_argument("--operation-id")
    run_adapter.set_defaults(handler=journaled_mutation_run, delegate=run_adapter_run)

    capture_screen = subparsers.add_parser(
        "capture-screen", help="Capture the Harmony device screen through hdc and persist a receipt",
    )
    capture_screen.add_argument("--run-dir", required=True)
    capture_screen.add_argument("--state-id", help="Approved state id; required for capture, not installation preparation")
    capture_screen.add_argument("--prepare-installation", action="store_true", help="Explicitly install the recorded build/package set and persist a session under --output; does not capture or navigate")
    capture_screen.add_argument("--reconcile-installation", action="store_true", help="Recheck a prior successful install against the current built package identity; never reinstall")
    capture_screen.add_argument("--installation-session-id", help="Use this recorded installation session for capture; defaults to the latest matching target")
    capture_screen.add_argument("--output", required=True)
    capture_screen.add_argument("--hdc", required=True)
    capture_screen.add_argument("--target", help="Required when more than one hdc target is connected")
    capture_screen.add_argument("--operation-id")
    capture_screen.set_defaults(handler=journaled_mutation_run, delegate=capture_screen_run)

    verify = subparsers.add_parser("verify", help="Enforce the minimum defensible phase")
    verify.add_argument("--run-dir", required=True)
    verify.add_argument("--minimum", choices=(*PHASES, *PHASE_ALIASES))
    verify.add_argument("--json", action="store_true")
    verify.set_defaults(handler=verify_run)

    review_ui = subparsers.add_parser("review-ui", help="Record an explicit human UI review decision")
    review_ui.add_argument("--run-dir", required=True)
    review_ui.add_argument("--decision", choices=("approved", "rejected", "not_applicable"), required=True)
    review_ui.add_argument("--reviewer", required=True)
    review_ui.add_argument("--basis", required=True)
    review_ui.add_argument("--approval-reference", required=True)
    review_ui.add_argument("--approval-evidence", required=True)
    review_ui.add_argument("--operation-id")
    review_ui.add_argument("--layout-spec")
    review_ui.add_argument(
        "--prototype",
        action="append",
        default=[],
        help="Repeat STATE_ID=PATH for every approved HTML/image prototype",
    )
    review_ui.add_argument(
        "--prototype-render",
        action="append",
        default=[],
        help="Repeat STATE_ID=PNG_OR_JPEG rendered from each approved prototype",
    )
    review_ui.add_argument(
        "--visual-regions",
        help="Approved schema-v1 JSON with viewport, required ROIs, masks, and frame metadata",
    )
    review_ui.add_argument(
        "--baseline",
        action="append",
        default=[],
        help="Repeat STATE_ID=PATH for every Android screenshot/recording baseline",
    )
    review_ui.add_argument(
        "--android-source",
        action="append",
        default=[],
        help="Repeat ROLE=FILE[:LINE] for controller/layout/renderer/resources",
    )
    review_ui.add_argument(
        "--android-source-evidence",
        action="append",
        default=[],
        help="Repeat ROLE=EVIDENCE_ID[,EVIDENCE_ID] for every Android source role",
    )
    review_ui.set_defaults(handler=journaled_mutation_run, delegate=review_ui_run)

    run_build = subparsers.add_parser(
        "run-build",
        help="Execute the real project Hvigor command and persist its log/package receipt",
    )
    run_build.add_argument("--run-dir", required=True)
    run_build.add_argument("--artifact", required=True, help="Hvigor output .hap/.hsp/.app path")
    run_build.add_argument("--artifact-copy", required=True, help="New persistent package path under artifact_root")
    run_build.add_argument("--build-cache-root", help="Explicit separate task-owned Hvigor build cache; enables CI native-cache relocation")
    run_build.add_argument("--log", required=True, help="New persistent build log path under artifact_root")
    run_build.add_argument("--operation-id")
    run_build.add_argument("--timeout-seconds", type=float, default=1800)
    run_build.add_argument("--idle-timeout-seconds", type=float, default=600)
    run_build.add_argument(
        "--cwd",
        help="Harmony project directory containing build-profile.json5 and hvigorfile.ts; defaults to harmony root",
    )
    run_build.add_argument(
        "--command",
        nargs=argparse.REMAINDER,
        required=True,
        help="Exact hvigorw/hvigorw.js argv; this must be the final option",
    )
    run_build.set_defaults(handler=journaled_mutation_run, delegate=run_build_run)

    compare_visual = subparsers.add_parser(
        "compare-visual",
        help="Compute and persist Android/prototype/Harmony visual comparison for one state",
    )
    compare_visual.add_argument("--run-dir", required=True)
    compare_visual.add_argument("--state-id", required=True)
    compare_visual.add_argument("--harmony-capture", required=True)
    compare_visual.add_argument("--capture-transform", help="JSON crop/resize operations applied only to this registered raw capture")
    compare_visual.add_argument("--operation-id")
    compare_visual.add_argument(
        "--comparison-report",
        required=True,
        help="New output path under artifact_root; Harness computes and writes the report",
    )
    compare_visual.set_defaults(handler=journaled_mutation_run, delegate=compare_visual_run)

    review_visual = subparsers.add_parser(
        "review-visual",
        help="Record a human decision after inspecting a Harness-generated comparison",
    )
    review_visual.add_argument("--run-dir", required=True)
    review_visual.add_argument("--state-id", required=True)
    review_visual.add_argument("--decision", choices=("approved", "accepted_with_differences", "rejected"), required=True)
    review_visual.add_argument("--difference-reason", help="Concrete differences explicitly accepted by the human; does not alter automatic scores or waive evidence freshness")
    review_visual.add_argument("--reviewer", required=True)
    review_visual.add_argument("--basis", required=True)
    review_visual.add_argument("--approval-reference", required=True)
    review_visual.add_argument("--approval-evidence", required=True)
    review_visual.add_argument("--operation-id")
    review_visual.add_argument(
        "--comparison-report",
        required=True,
        help="Existing immutable report produced by compare-visual for this state",
    )
    review_visual.set_defaults(handler=journaled_mutation_run, delegate=review_visual_run)

    finalize = subparsers.add_parser(
        "finalize",
        help="Register exactly four fresh documents and enforce delivery_ready",
    )
    finalize.add_argument("--run-dir", required=True)
    finalize.add_argument("--prepared-by", required=True)
    finalize.add_argument("--basis", required=True)
    finalize.add_argument("--scope", required=True)
    finalize.add_argument("--requirements", required=True)
    finalize.add_argument("--technical-plan", required=True)
    finalize.add_argument("--acceptance-report", required=True)
    finalize.add_argument("--operation-id")
    finalize.set_defaults(handler=journaled_mutation_run, delegate=finalize_run)

    for command_name, (artifact_key, section) in RECORD_COMMANDS.items():
        record = subparsers.add_parser(
            command_name,
            help=(
                f"Atomically record {artifact_key}"
                + (f".{section}" if section else "")
                + " with an idempotent operation journal"
            ),
        )
        record.add_argument("--run-dir", required=True)
        record.add_argument("--operation-id", required=True)
        record.add_argument("--input", required=True, help="JSON payload file")
        if command_name == "record-functional":
            record.add_argument("--section", choices=("independent-review",), help="Record the existing independent_review section instead of functional cases")
        elif command_name == "record-context":
            record.add_argument("--section", choices=("application", "delivery-input"), help="Record locally verified bundle_name/target instead of code intelligence")
            record.add_argument("--invalidate-downstream", action="store_true", help="资料修订时归档五份旧档案并重开查证，保留原 run 与源码")
        record.set_defaults(handler=record_payload_run)

    adapter_validate = subparsers.add_parser(
        "adapter-validate",
        help="Validate a hash-bound external adapter descriptor",
    )
    adapter_validate.add_argument("--descriptor", required=True)
    adapter_validate.set_defaults(handler=adapter_validate_run)

    adapter_execute = subparsers.add_parser(
        "adapter-run",
        help="Invoke a protocol-v1 external adapter without a shell",
    )
    adapter_execute.add_argument("--run-dir", required=True)
    adapter_execute.add_argument("--descriptor", required=True)
    adapter_execute.add_argument("--operation-id", required=True)
    adapter_execute.add_argument(
        "--capability", choices=sorted(ADAPTER_CAPABILITIES), required=True
    )
    adapter_execute.add_argument("--input", required=True, help="Adapter payload JSON")
    adapter_execute.add_argument("--output", required=True, help="New adapter receipt under artifact_root")
    adapter_execute.add_argument("--log", required=True, help="New adapter log under artifact_root")
    adapter_execute.add_argument("--timeout-seconds", type=int, default=1800)
    adapter_execute.set_defaults(handler=adapter_run)
    for command_name in JOURNALED_MUTATION_COMMANDS:
        # run-build's --command argv shares argparse's subcommand destination.
        subparsers.choices[command_name].set_defaults(command_name=command_name)
    subparsers.choices["status"].add_argument("--quick", action="store_true",
        help="Read derived progress only; never grants a gate or authorizes completion")
    runtime = subparsers.add_parser("runtime", help="Manage run-level pause, waiting and recovery")
    runtime.add_argument("--run-dir", required=True)
    runtime.add_argument("--action", required=True, choices=("inspect", "pause", "resume", "wait", "repair-journal", "abandon-operation", "acceptance", "device-step", "device-smoke", "device-context", "device-prepare", "execution-plan", "prepare-fixtures", "android-reference"))
    runtime.add_argument("--input", help="Execution plan, acceptance event or device request JSON")
    runtime.add_argument("--reason")
    runtime.add_argument("--condition")
    runtime.add_argument("--operation-id")
    runtime.add_argument("--evidence")
    runtime.add_argument("--reviewed-by")
    runtime.set_defaults(handler=runtime_run)
    render = subparsers.add_parser("render-docs", help="Render current ledger facts into four Markdown documents")
    render.add_argument("--run-dir", required=True)
    render.add_argument("--output-dir", required=True)
    render.set_defaults(handler=render_docs_run)
    preflight = subparsers.add_parser("visual-preflight", help="Check visual testability before prototype approval")
    preflight.add_argument("--run-dir", required=True)
    preflight.add_argument("--visual-regions", required=True)
    preflight.add_argument("--baseline", action="append", default=[])
    preflight.add_argument("--prototype-render", action="append", default=[])
    preflight.set_defaults(handler=visual_preflight_run)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        return int(args.handler(args))
    except (HarnessError, KeyError, OSError, TypeError, AttributeError, ValueError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 3


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
