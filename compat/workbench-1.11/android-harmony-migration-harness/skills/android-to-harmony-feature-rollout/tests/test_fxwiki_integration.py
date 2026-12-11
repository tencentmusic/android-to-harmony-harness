"""fxwiki bridge, catalog identity, and wiki-first retrieval policy."""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "migration_harness", ROOT / "scripts" / "migration_harness.py"
)
assert SPEC is not None and SPEC.loader is not None
HARNESS = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = HARNESS
SPEC.loader.exec_module(HARNESS)

FX = HARNESS.fxwiki_api()

DRESSUP = {
    "feature_id": "abs_dressup",
    "aliases": ["虚拟装扮"],
    "title": "虚拟装扮",
    "breadcrumb": ["我的", "虚拟装扮"],
    "canonical_entry": "wiki/features/我的/虚拟装扮/README.md",
    "canonical_readme": "wiki/features/我的/虚拟装扮/README.md",
    "route_owner_readme": "wiki/features/我的/虚拟装扮/README.md",
}
RANK = {
    "feature_id": "live_room_rank",
    "aliases": ["榜单"],
    "title": "榜单",
    "breadcrumb": ["直播间", "榜单"],
    "canonical_entry": "wiki/features/直播间/榜单/README.md",
    "canonical_readme": "wiki/features/直播间/榜单/README.md",
    "route_owner_readme": "wiki/features/直播间/榜单/README.md",
}


def catalog(*features: dict) -> dict:
    return {"features": list(features)}


def write_wiki(root: Path, features: list[dict] | None = None) -> Path:
    wiki = root / "fxwiki"
    index = wiki / "android_wiki" / "index.md"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text("# index\n", encoding="utf-8")
    if features is not None:
        catalog_path = wiki / "android_wiki" / "wiki" / "indexes" / "manifest" / "catalog.json"
        catalog_path.parent.mkdir(parents=True, exist_ok=True)
        catalog_path.write_text(json.dumps(catalog(*features), ensure_ascii=False), encoding="utf-8")
    return wiki


class FxwikiBridgeTests(unittest.TestCase):
    def test_capability_pattern(self) -> None:
        FX.validate_capability("live_room_rank")
        with self.assertRaises(ValueError):
            FX.validate_capability("LiveRoom")

    def test_package_relpath(self) -> None:
        FX.validate_package_relpath("wiki/features/直播间/榜单/")
        with self.assertRaises(ValueError):
            FX.validate_package_relpath("features/foo")

    def test_discover_wiki_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = root / "fxwiki" / "android_wiki" / "index.md"
            index.parent.mkdir(parents=True)
            index.write_text("# index\n", encoding="utf-8")
            self.assertEqual(FX.discover_wiki_root(root), (root / "fxwiki").resolve())

    def test_discover_wiki_root_honors_configured_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            custom = write_wiki(root / "external")
            self.assertIsNone(FX.discover_wiki_root(root))
            self.assertEqual(FX.discover_wiki_root(root, configured=custom), custom.resolve())

    def test_bridge_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            artifact = Path(tmp)
            bridge = FX.bridge_template(
                capability="live_guard_open",
                feature_id="live_guard_open-2026-09",
                wiki_root=str(artifact / "fxwiki"),
                package_relpath="wiki/features/直播间/守护/开通/",
                run_id="00000000-0000-4000-8000-000000000001",
                harness_run_dir=str(artifact / "harness"),
                android_head="a" * 40,
                harmony_head="b" * 40,
            )
            path = FX.write_bridge(artifact, bridge)
            loaded = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(loaded["capability"], "live_guard_open")
            self.assertFalse(loaded["feature_id_maps_to_capability"])


class CatalogIdentityTests(unittest.TestCase):
    def test_alias_and_spacing_variants_reuse_canonical_feature(self) -> None:
        data = catalog(DRESSUP, RANK)
        for raw in ("虚拟装扮", "虚拟 装扮", "虚拟-装扮"):
            with self.subTest(raw=raw):
                resolved = FX.resolve_catalog_binding(
                    data, "virtual_dressup", f"wiki/features/直播间/{raw}/"
                )
                self.assertEqual(resolved["status"], "bound")
                self.assertEqual(resolved["capability"], "abs_dressup")
                self.assertEqual(resolved["package_relpath"], "wiki/features/我的/虚拟装扮/")
                self.assertTrue(resolved["remapped"])

    def test_existing_package_path_remaps_invented_capability(self) -> None:
        resolved = FX.resolve_catalog_binding(
            catalog(DRESSUP),
            "virtual_dressup",
            "wiki/features/我的/虚拟装扮/",
        )
        self.assertEqual(resolved["capability"], "abs_dressup")
        self.assertEqual(resolved["match_by"], "package_dir")
        self.assertTrue(resolved["remapped"])

    def test_exact_feature_id_is_bound(self) -> None:
        resolved = FX.resolve_catalog_binding(
            catalog(DRESSUP),
            "abs_dressup",
            "wiki/features/我的/虚拟装扮/",
        )
        self.assertEqual(resolved["status"], "bound")
        self.assertFalse(resolved["remapped"])
        self.assertEqual(resolved["match_by"], "feature_id")

    def test_unknown_identity_is_new_capability(self) -> None:
        resolved = FX.resolve_catalog_binding(
            catalog(DRESSUP),
            "brand_new_gift",
            "wiki/features/直播间/全新礼物/",
        )
        self.assertEqual(resolved["status"], "new_capability")
        self.assertFalse(resolved["remapped"])

    def test_capability_and_package_conflict(self) -> None:
        with self.assertRaisesRegex(ValueError, "refuse to create"):
            FX.resolve_catalog_binding(
                catalog(DRESSUP, RANK),
                "abs_dressup",
                "wiki/features/直播间/榜单/",
            )

    def test_duplicate_alias_is_ambiguous(self) -> None:
        clash = dict(RANK)
        clash["feature_id"] = "other_rank"
        clash["canonical_readme"] = "wiki/features/直播间/其他榜单/README.md"
        clash["canonical_entry"] = clash["canonical_readme"]
        clash["route_owner_readme"] = clash["canonical_readme"]
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            FX.resolve_catalog_binding(
                catalog(RANK, clash),
                "new_rank",
                "wiki/features/其他模块/榜单/",
            )

    def test_catalog_file_missing_is_not_bound(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wiki = write_wiki(Path(tmp), features=None)
            binding = FX.fxwiki_binding_for_manifest(
                wiki,
                "brand_new_gift",
                "wiki/features/直播间/全新礼物/",
                "fxwiki-bridge.json",
                FX.WIKI_PUBLISH_TWO_PHASE,
            )
            self.assertEqual(binding["binding_status"], "catalog_missing")


class WikiFirstPolicyTests(unittest.TestCase):
    def test_default_mcp_policy(self) -> None:
        self.assertEqual(
            HARNESS.DEFAULT_MCP_POLICY,
            "wiki_first_then_codegraph_then_targeted_local",
        )
        self.assertIn(
            HARNESS.MCP_POLICY_LEGACY,
            HARNESS.ACCEPTED_MCP_POLICIES,
        )

    def test_wiki_read_must_be_linked_on_first_graph_query(self) -> None:
        attempts = [{"id": "WIKI-001", "tool": "wiki_read", "question": "q", "result": "none"}]
        queries = [
            {"tool": "kb_codegraph_status"},
            {"tool": "kb_codegraph_search", "local_attempt_ids": ["WIKI-001"]},
        ]
        self.assertTrue(FX.wiki_read_precedes_codegraph(attempts, queries))
        queries[1]["local_attempt_ids"] = ["RG-001"]
        self.assertFalse(FX.wiki_read_precedes_codegraph(attempts, queries))
        self.assertFalse(FX.wiki_read_precedes_codegraph([], queries))


class FxwikiStartTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = __import__("test_migration_harness")
        self.case = self.fx.MigrationHarnessTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)

    def _fresh_args(self) -> argparse.Namespace:
        args = argparse.Namespace(**vars(self.case.args))
        artifact = self.case.root / "fresh-case"
        artifact.mkdir()
        args.artifact_root = str(artifact)
        args.run_dir = str(artifact / "harness")
        return args

    def test_start_requires_capability_and_package_together(self) -> None:
        args = self._fresh_args()
        args.fxwiki_capability = "abs_dressup"
        args.fxwiki_package_relpath = None
        with self.assertRaisesRegex(HARNESS.HarnessError, "together"):
            HARNESS.start_run(args)

    def test_start_remaps_alias_path_to_canonical_package(self) -> None:
        write_wiki(self.case.harmony, [DRESSUP, RANK])
        args = self._fresh_args()
        args.fxwiki_capability = "virtual_dressup"
        args.fxwiki_package_relpath = "wiki/features/直播间/虚拟装扮/"
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(HARNESS.start_run(args), 0)
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["fxwiki"]["binding_status"], "bound")
        self.assertEqual(payload["fxwiki"]["capability"], "abs_dressup")
        self.assertEqual(payload["fxwiki"]["package_relpath"], "wiki/features/我的/虚拟装扮/")
        self.assertTrue(payload["fxwiki"]["catalog_match"]["remapped"])
        self.assertIn("fxwiki_identity_remapped", {item["code"] for item in payload["warnings"]})
        bridge = json.loads((Path(args.artifact_root) / "fxwiki-bridge.json").read_text(encoding="utf-8"))
        self.assertEqual(bridge["capability"], "abs_dressup")
        self.assertEqual(bridge["package_relpath"], "wiki/features/我的/虚拟装扮/")

    def test_start_warns_when_wiki_exists_but_unbound(self) -> None:
        write_wiki(self.case.harmony, [DRESSUP])
        args = self._fresh_args()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(HARNESS.start_run(args), 0)
        payload = json.loads(output.getvalue())
        self.assertEqual(payload["fxwiki"]["binding_status"], "missing")
        self.assertIn("fxwiki_unbound", {item["code"] for item in payload["warnings"]})

    def test_evaluate_warns_greenfield_when_android_code_map_missing(self) -> None:
        write_wiki(self.case.harmony, [])
        manifest = self.case.read("manifest")
        manifest["code_intelligence"]["fxwiki"] = {
            "binding_status": "new_capability",
            "wiki_root": str((self.case.harmony / "fxwiki").resolve()),
            "capability": "brand_new_gift",
            "package_relpath": "wiki/features/直播间/全新礼物/",
            "wiki_publish_policy": "scope_draft_and_delivery",
        }
        self.case.write("manifest", manifest)
        result = HARNESS.evaluate(str(self.case.run_dir))
        self.assertIn("fxwiki_greenfield_incomplete", {item["code"] for item in result.warnings})

    def test_evaluate_requires_linked_wiki_read_before_codegraph(self) -> None:
        manifest = self.case.read("manifest")
        manifest["code_intelligence"]["android"]["status"] = "available"
        manifest["code_intelligence"]["android"]["status_checked_at"] = "2026-09-17T00:00:00+00:00"
        manifest["code_intelligence"]["android"]["revision_verified"] = False
        manifest["code_intelligence"]["fxwiki"] = {
            "binding_status": "bound",
            "wiki_root": "/tmp/fxwiki",
            "capability": "abs_dressup",
            "package_relpath": "wiki/features/我的/虚拟装扮/",
        }
        self.case.write("manifest", manifest)
        evidence = self.case.read("evidence")
        evidence["retrieval"]["policy"] = HARNESS.DEFAULT_MCP_POLICY
        evidence["retrieval"]["local_attempts"] = [
            {"id": "WIKI-001", "tool": "wiki_read", "question": "catalog", "result": "missing"},
        ]
        evidence["retrieval"]["queries"] = [
            {"tool": "kb_codegraph_status", "project_id": "kugou-live"},
            {
                "tool": "kb_codegraph_search",
                "project_id": "kugou-live",
                "reason": "find entry",
                "local_attempt_ids": ["WIKI-001"],
                "limit": 20,
            },
        ]
        self.case.write("evidence", evidence)
        ok = HARNESS.evaluate(str(self.case.run_dir))
        self.assertNotIn("fxwiki_read_required", {item["code"] for item in ok.blockers})
        evidence["retrieval"]["queries"][1]["local_attempt_ids"] = ["RG-001"]
        evidence["retrieval"]["local_attempts"].append(
            {"id": "RG-001", "tool": "rg", "question": "later", "result": "x"}
        )
        self.case.write("evidence", evidence)
        failed = HARNESS.evaluate(str(self.case.run_dir))
        self.assertIn("fxwiki_read_required", {item["code"] for item in failed.blockers})


if __name__ == "__main__":
    unittest.main()
